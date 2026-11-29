"""Burned-in captions from word timings, drawn by FFmpeg (libass + HarfBuzz).

Words are placed on the output timeline from the EDL, so captions always follow
the cut. Text is only ever styled per whole word: splitting inside a Devanagari
or Gujarati word breaks its conjuncts.
"""

from __future__ import annotations

from pathlib import Path

from .edl import EDL, Captions
from .job import Job
from .transcribe import get_transcript

GROUP_GAP = 0.6
FONTS = {"devanagari": "Kohinoor Devanagari", "gujarati": "Kohinoor Gujarati", "latin": "Avenir Next"}


def script_of(text: str) -> str:
    for ch in text:
        if "઀" <= ch <= "૿":
            return "gujarati"
        if "ऀ" <= ch <= "ॿ":
            return "devanagari"
    return "latin"


_EDGES = " \t.,!?;:'\"()[]{}-–—…।॥‘’“”"


def word_key(word: str) -> str:
    """A word reduced for comparing: no punctuation around it, lower case, and Gujarati and Devanagari spellings made equal."""
    core = word.strip(_EDGES).lower()
    return "".join(chr(ord(c) - 0x180) if 0x0A80 <= ord(c) <= 0x0AFF else c for c in core)


def emphasised(c: Captions) -> set[str]:
    return {word_key(w) for w in c.emphasis if word_key(w)}


def timeline_words(job: Job, edl: EDL) -> list[dict]:
    """Every spoken word of the cut, with times on the output timeline."""
    out: list[dict] = []
    cache: dict[str, dict | None] = {}
    for n, (seg, start, dur) in enumerate(edl.timeline()):
        if seg.mute or seg.ramp:  # no sound from this clip, so no words
            continue
        if seg.source not in cache:
            row = job.media(job.resolve_media(edl.sources[seg.source].path))
            cache[seg.source] = get_transcript(job, row, edl.captions.language)
        t = cache[seg.source]
        if not t:
            continue
        for w in t["words"]:
            mid = (w["s"] + w["e"]) / 2
            if seg.in_ <= mid < seg.out:
                s = start + max(0.0, w["s"] - seg.in_) / seg.speed
                e = start + min(seg.out - seg.in_, w["e"] - seg.in_) / seg.speed
                out.append({"w": w["w"], "s": round(s, 3), "e": round(min(max(e, s + 0.04), start + dur), 3), "seg": n,
                            "i": w["i"], "fp": row.fp})
    return out


def translated_words(job: Job, edl: EDL, words: list[dict]) -> tuple[list[dict], int]:
    """Caption words in the translation language, and how many spoken words have no translation.

    A translation is saved per line (a range of source words), not per word. Each
    line is shown over the time its source words take in the cut, its words spread
    by length. A line a cut splits is shown where most of it was kept.
    """
    language = edl.captions.translation
    by_file: dict[str, list[dict]] = {}
    for w in words:
        by_file.setdefault(w["fp"], []).append(w)
    out: list[dict] = []
    covered = 0
    for fp, spoken in by_file.items():
        for line in job.catalog.get(fp, f"translation:{language}") or []:
            per_seg: dict[int, list[dict]] = {}
            for w in spoken:
                if line["first"] <= w["i"] <= line["last"]:
                    per_seg.setdefault(w["seg"], []).append(w)
            if not per_seg:
                continue
            covered += sum(len(v) for v in per_seg.values())
            size = len({w["i"] for v in per_seg.values() for w in v})
            shown = [n for n, v in per_seg.items() if len(v) * 2 > size] or [max(per_seg, key=lambda n: len(per_seg[n]))]
            tokens = line["text"].split()
            weight = [len(t) + 1 for t in tokens]
            for n in shown:
                start, end = min(w["s"] for w in per_seg[n]), max(w["e"] for w in per_seg[n])
                t = start
                for tok, wt in zip(tokens, weight):
                    step = (end - start) * wt / sum(weight)
                    out.append({"w": tok, "s": round(t, 3), "e": round(t + step, 3), "seg": n})
                    t += step
    out.sort(key=lambda w: w["s"])
    return out, len(words) - covered


def caption_words(job: Job, edl: EDL) -> tuple[list[dict], int]:
    """The words to show, and how many spoken words are missing a translation (0 without one)."""
    words = timeline_words(job, edl)
    if not edl.captions.translation or not words:
        return words, 0
    shown, missing = translated_words(job, edl, words)
    if not shown:
        raise ValueError(f"No '{edl.captions.translation}' translation is saved for this cut. Run: vx translate <job> {edl.captions.translation} --edl <edl>")
    return shown, missing


def groups(words: list[dict], max_words: int) -> list[list[dict]]:
    out: list[list[dict]] = []
    for w in words:
        prev = out[-1][-1] if out else None
        if (prev is None or len(out[-1]) >= max_words or w["s"] - prev["e"] > GROUP_GAP
                or w["seg"] != prev["seg"] or prev["w"][-1:] in ".?!।"):
            out.append([])
        out[-1].append(w)
    return out


POP_MAX_SECONDS = 120  # animated captions are drawn frame by frame in a browser: minutes of drawing per minute of video


def pop_data(words: list[dict], c: Captions) -> dict:
    """Field values for the `caption-words` template: the same lines and times the plain captions would show."""
    script = next((s for s in (script_of(w["w"]) for w in words) if s != "latin"), "latin")
    lines = [[{"w": w["w"], "s": w["s"], "e": w["e"]} for w in g] for g in groups(words, c.max_words)]
    strong = emphasised(c)
    lines = [[{**w, "em": True} if word_key(w["w"]) in strong else w for w in g] for g in lines]
    return {"groups": lines, "color": c.color, "highlight": c.highlight, "outline": c.outline, "size": c.size, "position": c.position,
            "font": c.font or FONTS[script], "uppercase": c.uppercase, "emphasis_color": c.emphasis_color, "emphasis_scale": c.emphasis_scale}


def _ass_colour(hex_rgb: str, alpha: int = 0) -> str:
    h = hex_rgb.lstrip("#")
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _ts(t: float) -> str:
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _text(w: str, upper: bool) -> str:
    w = w.replace("{", "(").replace("}", ")").replace("\\", "/")
    return w.upper() if upper else w


def build_ass(words: list[dict], c: Captions, width: int, height: int) -> str:
    script = next((s for s in (script_of(w["w"]) for w in words) if s != "latin"), "latin")
    font = c.font or FONTS[script]
    size = round(height * c.size)
    margin_v = round(height * (1 - c.position))
    base, hi = _ass_colour(c.color), _ass_colour(c.highlight)
    head = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\nPlayResY: {height}\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        f"Style: cap,{font},{size},{base},{base},{_ass_colour(c.outline)},&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(2, size // 12)},{max(1, size // 30)},2,{round(width * 0.07)},{round(width * 0.07)},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = []
    strong, big = emphasised(c), round(c.emphasis_scale * 100)
    em = _ass_colour(c.emphasis_color)

    def show(w: dict, colour: str | None = None) -> str:
        """One word. An emphasised word is bigger and keeps its own colour whether or not it is the word being said."""
        text = _text(w["w"], c.uppercase)
        if word_key(w["w"]) in strong:
            return f"{{\\fscx{big}\\fscy{big}\\c{em}}}{text}{{\\fscx100\\fscy100\\c{base}}}"
        return f"{{\\c{colour}}}{text}{{\\c{base}}}" if colour else text

    for g in groups(words, c.max_words):
        if c.style == "plain":  # (a "pop" cut that is too long for animated captions falls through to highlight)
            text = " ".join(show(w) for w in g)
            lines.append(f"Dialogue: 0,{_ts(g[0]['s'])},{_ts(g[-1]['e'])},cap,,0,0,0,,{text}")
            continue
        for k, cur in enumerate(g):
            end = g[k + 1]["s"] if k + 1 < len(g) else cur["e"]
            if end <= cur["s"]:
                continue
            parts = [show(w, hi if j == k else None) for j, w in enumerate(g)]
            lines.append(f"Dialogue: 0,{_ts(cur['s'])},{_ts(end)},cap,,0,0,0,,{' '.join(parts)}")
    return head + "\n".join(lines) + "\n"


def write_ass(job: Job, edl: EDL, out: Path) -> Path | None:
    words, _ = caption_words(job, edl)
    if not words:
        return None
    out.write_text(build_ass(words, edl.captions, edl.output.width, edl.output.height), encoding="utf-8")
    return out
