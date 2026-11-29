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

TRANSCRIPT_VERSION = 2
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
        start = min(offset + item["offsets"]["from"] / 1000, limit - 0.04)
        end = min(offset + item["offsets"]["to"] / 1000, limit)
        words.append({"w": text, "s": round(start, 3), "e": round(max(end, start + 0.04), 3)})
    return words, (data.get("result") or {}).get("language", "")


def run_whisper(wav: Path, language: str, prompt: str | None = None) -> dict:
    """Transcribe each spoken stretch on its own.

    One pass over a whole file lets Whisper skip repeated takes and drift across
    silences; per-stretch passes keep every word inside the stretch it was said in.
    """
    if not MODEL.exists():
        raise FFError(f"Whisper model missing: {MODEL}. Run `vx doctor`.")
    with wave.open(str(wav), "rb") as src:
        rate, total = src.getframerate(), src.getnframes()
        regions = speech_regions(wav, total / rate)
        chunks: list[tuple[Path, float, float]] = []
        for n, (s, e) in enumerate(regions):
            path = wav.with_name(f"chunk_{n:05d}.wav")
            src.setpos(int(s * rate))
            with wave.open(str(path), "wb") as dst:
                dst.setparams(src.getparams())
                dst.writeframes(src.readframes(int((e - s) * rate)))
            chunks.append((path, s, e))
    if not chunks:
        return {"language": language, "words": []}
    args = ["whisper-cli", "-m", MODEL, "-l", language, "-oj", "-ml", "1", "-sow", "-np", "-sns"]
    if prompt:
        args += ["--prompt", prompt]
    run(args + [c[0] for c in chunks])
    words: list[dict] = []
    detected = language
    for path, s, e in chunks:
        out = Path(str(path) + ".json")
        if not out.exists():
            continue
        got, lang = _parse(out, s, e)
        words += got
        detected = lang or detected
    return {"language": detected, "words": words}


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
        words.append({"i": i, "w": fixed if fixed is not None else w["w"], "s": w["s"], "e": w["e"]})
    return {"language": data["language"], "words": words}


def transcribe(job: Job, row: FileRow, language: str | None = None, force: bool = False) -> tuple[dict, bool]:
    """Returns (transcript, was_cached)."""
    language = language or job.config.get("language", "auto")
    if not row.info.has_audio:
        return {"language": language, "words": []}, True

    def compute() -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "audio.wav"
            ffmpeg("-i", row.path, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav)
            return run_whisper(wav, language, job.config.get("prompt"))

    _, cached = job.catalog.cached(row.fp, _step(language), TRANSCRIPT_VERSION, compute, force)
    return get_transcript(job, row, language), cached  # type: ignore[return-value]


def correct(job: Job, row: FileRow, index: int, text: str) -> None:
    """Fix one word for good. Empty text removes the word from captions."""
    fixes = job.catalog.get(row.fp, "corrections") or {}
    fixes[str(index)] = text
    job.catalog.put(row.fp, "corrections", fixes)
