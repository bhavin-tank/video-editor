"""Word-timed speech-to-text with whisper.cpp. Runs once per file and language."""

from __future__ import annotations

import json
import re
import tempfile
import wave
from pathlib import Path

from .catalog import FileRow
from .ff import FFError, ffmpeg, run
from .job import Job

TRANSCRIPT_VERSION = 4
REGION_PAD = 0.12  # seconds kept around each spoken stretch
REGION_JOIN = 0.30  # stretches closer than this are one
MODEL_DIR = Path.home() / ".cache/vx/models"
MODEL = MODEL_DIR / "ggml-large-v3.bin"
VAD_MODEL = MODEL_DIR / "ggml-silero-v5.1.2.bin"
_NON_SPEECH = re.compile(r"^[\[(*♪].*[\])*♪]$|^[♪\s]*$")


def _step(language: str) -> str:
    return f"transcript:{language}"


def _clean(text: str) -> str:
    return text.replace("�", "").strip()


def speech_regions(wav: Path, duration: float) -> list[tuple[float, float]]:
    """Stretches of speech, from the voice-activity model. Silences between them are real."""
    if not VAD_MODEL.exists():
        return [(0.0, duration)]
    proc = run(["whisper-vad-speech-segments", "-vm", VAD_MODEL, "-f", wav, "-np"], check=False)
    found = [(float(a) / 100, float(b) / 100) for a, b in re.findall(r"start = ([\d.]+), end = ([\d.]+)", proc.stdout + proc.stderr)]
    merged: list[list[float]] = []
    for s, e in found:
        s, e = max(0.0, s - REGION_PAD), min(duration, e + REGION_PAD)
        if merged and s - merged[-1][1] < REGION_JOIN:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged if e - s >= 0.15]


def _parse(json_path: Path, offset: float, limit: float) -> tuple[list[dict], str]:
    data = json.loads(json_path.read_text(errors="replace"))
    words: list[dict] = []
    for item in data.get("transcription", []):
        text = _clean(item.get("text", ""))
        if not text or _NON_SPEECH.match(text):
            continue
        if words and not any(ch.isalnum() for ch in text):
            words[-1]["w"] += text  # punctuation joins the previous word
            continue
        if offset + item["offsets"]["from"] / 1000 >= limit - 0.01:
            continue  # timed after the stretch has ended: Whisper carrying on the sentence by itself, not something that was said
        start = min(offset + item["offsets"]["from"] / 1000, limit - 0.04)
        end = min(offset + item["offsets"]["to"] / 1000, limit)
        words.append({"w": text, "s": round(start, 3), "e": round(max(end, start + 0.04), 3)})
    # Three or more words stamped at one instant were not spoken there. On real footage Whisper ended a stretch by
    # writing the start of the next sentence, all at the stretch's last moment; the next stretch then has those words properly.
    kept: list[dict] = []
    k = 0
    while k < len(words):
        run_end = k
        while run_end + 1 < len(words) and words[run_end + 1]["s"] == words[k]["s"]:
            run_end += 1
        if run_end - k + 1 < 3:
            kept += words[k:run_end + 1]
        k = run_end + 1
    return kept, (data.get("result") or {}).get("language", "")


MIN_WORDS_PER_SECOND = 0.6  # people say 2 to 4 words a second; far fewer over a stretch the voice model called speech means Whisper failed
RETRY_SHIFTS = (-0.2, 0.15, -0.45)  # seconds to move a stretch's start when trying it again
STALL_GAP = 2.0  # the voice model splits stretches at pauses of 0.3s, so this long without a word inside one means Whisper stopped writing
STALL_ROUNDS = 12


def _stalled(words: list[dict], end: float) -> int | None:
    """Index of the word after which Whisper went quiet although the stretch carried on, or None."""
    for i, w in enumerate(words):
        following = words[i + 1]["s"] if i + 1 < len(words) else end
        if following - min(w["e"], w["s"] + 1.0) > STALL_GAP:  # a last word's end is often stretched to the end of the stretch
            return i
    return None


def _cut(wav: Path, start: float, end: float, out: Path) -> None:
    with wave.open(str(wav), "rb") as src:
        rate = src.getframerate()
        src.setpos(max(0, int(start * rate)))
        with wave.open(str(out), "wb") as dst:
            dst.setparams(src.getparams())
            dst.writeframes(src.readframes(int((end - start) * rate)))


def run_whisper(wav: Path, language: str, prompt: str | None = None, log=None) -> dict:
    """Transcribe each spoken stretch on its own.

    One pass over a whole file lets Whisper skip repeated takes and drift across
    silences; per-stretch passes keep every word inside the stretch it was said in.

    A stretch that comes back with almost no words is tried again from a slightly different
    start: on real, noisy footage Whisper answered a 9-second Gujarati sentence with one made-up
    word, and gave the whole sentence when the stretch began 20 ms earlier or later.
    """
    if not MODEL.exists():
        raise FFError(f"Whisper model missing: {MODEL}. Run `vx doctor`.")
    with wave.open(str(wav), "rb") as src:
        duration = src.getnframes() / src.getframerate()
    regions = speech_regions(wav, duration)
    if not regions:
        return {"language": language, "words": []}
    args = ["whisper-cli", "-m", MODEL, "-l", language, "-oj", "-ml", "1", "-sow", "-np", "-sns"]
    if prompt:
        args += ["--prompt", prompt]

    def attempt(items: list[tuple[int, float, float]], tag: str) -> dict[int, tuple[list[dict], str]]:
        paths = []
        for n, s, e in items:
            path = wav.with_name(f"chunk_{n:05d}{tag}.wav")
            _cut(wav, s, e, path)
            paths.append(path)
        run(args + paths)
        out = {}
        for (n, s, e), path in zip(items, paths):
            result = Path(str(path) + ".json")
            out[n] = _parse(result, s, e) if result.exists() else ([], "")
        return out

    found = attempt([(n, s, e) for n, (s, e) in enumerate(regions)], "")
    weak = lambda n: regions[n][1] - regions[n][0] >= 2.0 and len(found[n][0]) < (regions[n][1] - regions[n][0]) * MIN_WORDS_PER_SECOND  # noqa: E731
    retried = 0
    for k, shift in enumerate(RETRY_SHIFTS):
        again = [(n, max(0.0, regions[n][0] + shift), regions[n][1]) for n in range(len(regions)) if weak(n)]
        if not again:
            break
        retried = max(retried, len(again))
        for n, got in attempt(again, f"_r{k}").items():
            if len(got[0]) > len(found[n][0]):
                found[n] = got
    still = sum(weak(n) for n in range(len(regions)))
    if log and retried:
        log(f"{retried} spoken stretch(es) came back nearly empty and were tried again" + (f"; {still} still look wrong: check those captions" if still else "; all fine now"))
    # Whisper can stop writing partway through a long stretch (Gujarati fills its limit of text per pass in about
    # 8 seconds), sometimes putting one last word at the very end. Carry on from the word it stopped at.
    continued, tried = set(), set()
    for k in range(STALL_ROUNDS):
        again = []
        for n in range(len(regions)):
            at = _stalled(found[n][0], regions[n][1])
            if at is None:
                continue
            start = found[n][0][at]["s"]  # the word it stopped at is often cut short: hear it again
            if (n, start) in tried:
                start = round(found[n][0][at]["s"] + 0.3, 3)
            if (n, start) in tried or regions[n][1] - start < 0.5:
                continue
            tried.add((n, start))
            again.append((n, start, regions[n][1]))
        if not again:
            break
        for (n, start, _), got in zip(again, attempt(again, f"_c{k}").values()):
            if got[0]:
                found[n] = ([w for w in found[n][0] if w["s"] < start - 0.001] + got[0], found[n][1])
                continued.add(n)
    if log and continued:
        log(f"{len(continued)} long stretch(es) stopped early and were carried on from where they stopped")
    still = sum(weak(n) for n in range(len(regions)))
    words: list[dict] = []
    detected = language
    for n in range(len(regions)):
        got, lang = found[n]
        words += got
        detected = lang or detected
    words.sort(key=lambda w: w["s"])
    return {"language": detected, "words": words, "weak_stretches": still}


_GUJARATI_OFFSET = 0x0A80 - 0x0900  # the two scripts' letters sit in the same order in Unicode


def to_gujarati(text: str) -> str:
    """Rewrite Devanagari letters as the matching Gujarati letters; everything else is left alone.

    Whisper recognises Gujarati speech but often writes it in Devanagari (Hindi's script). Found on real
    footage in the first version of this project. Punctuation (danda) and letters Gujarati does not have stay as they are.
    """
    import unicodedata

    out = []
    for ch in text:
        code = ord(ch)
        if 0x0900 <= code <= 0x097F and code not in (0x0964, 0x0965):
            target = chr(code + _GUJARATI_OFFSET)
            out.append(target if unicodedata.name(target, "") else ch)
        else:
            out.append(ch)
    return "".join(out)


def get_transcript(job: Job, row: FileRow, language: str | None = None) -> dict | None:
    """Cached transcript with the user's corrections applied, or None if not transcribed."""
    language = language or job.config.get("language", "auto")
    data = job.catalog.get(row.fp, _step(language), TRANSCRIPT_VERSION)
    if data is None:
        return None
    fixes = job.catalog.get(row.fp, "corrections") or {}
    words = []
    for i, w in enumerate(data["words"]):
        fixed = fixes.get(str(i))
        if fixed == "":
            continue  # word deleted by the proofreader
        text = fixed if fixed is not None else w["w"]
        if data["language"] == "gu" and fixed is None:  # the saved transcript keeps what the model wrote; a hand correction is kept as typed
            text = to_gujarati(text)
        words.append({"i": i, "w": text, "s": w["s"], "e": w["e"]})
    return {"language": data["language"], "words": words, "weak_stretches": data.get("weak_stretches", 0)}


def transcribe(job: Job, row: FileRow, language: str | None = None, force: bool = False) -> tuple[dict, bool]:
    """Returns (transcript, was_cached)."""
    language = language or job.config.get("language", "auto")
    if not row.info.has_audio:
        return {"language": language, "words": []}, True

    def compute() -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "audio.wav"
            ffmpeg("-i", row.path, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav)
            return run_whisper(wav, language, job.config.get("prompt"), log=lambda line: print(f"       {row.path.name}: {line}"))

    _, cached = job.catalog.cached(row.fp, _step(language), TRANSCRIPT_VERSION, compute, force)
    return get_transcript(job, row, language), cached  # type: ignore[return-value]


def correct(job: Job, row: FileRow, index: int, text: str) -> None:
    """Fix one word for good. Empty text removes the word from captions."""
    fixes = job.catalog.get(row.fp, "corrections") or {}
    fixes[str(index)] = text
    job.catalog.put(row.fp, "corrections", fixes)
