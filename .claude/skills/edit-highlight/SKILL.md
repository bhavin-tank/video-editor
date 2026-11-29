---
name: edit-highlight
description: Make a music-led video cut to the beat from logged footage - wedding highlight or teaser, pre-wedding film, event after-movie, product, food, fashion or property montage. Use when the user asks for a highlight, teaser, montage or any edit driven by a song rather than by speech. Argument is the job (e.g. client/job).
---

# Edit a music-led highlight

You choose the shots and their order; the engine places them exactly on the beat. All commands are `uv run vx ...` from the repo root.

## 1. Read, do not watch

- `<job>/brief.md`
- `<job>/edl/footage_log.md`. If it is missing or has `UNLABELLED` shots, run the `log-footage` skill first.
- The song:

```bash
uv run vx beats <job> <song file>
```

This prints tempo, beat count and one energy character per second (quiet `' '` to loud `'@'`). Find the intro, the build and the loud sections from it.

If the user has not supplied a song, ask for one. Do not pick copyrighted music for them.

## 2. Plan, then ask

Tell the user in plain language: length, aspect ratio, which part of the song you will use, the story order, and the opening and closing shots. **Wait for approval.**

Defaults when the brief is silent: teaser 30 to 45 s, highlight 2 to 4 min, 9:16 for reels and 16:9 for films, 30 fps.

Story order that works for a wedding highlight: a hero opening shot, venue and details, getting ready, arrivals and baraat, the main rituals in true order, emotion and family, celebration and dance, a closing shot of the couple. Do not put rituals out of order unless the brief asks for it.

## 3. Pick shots

Choose from the footage log by label, score and variety:

- Prefer `use: hero` and scores above 0.7. Never use the same shot twice.
- Vary shot size from one cut to the next (wide, then close), and do not place two near-identical shots together.
- Put calm, wide and detail shots on quiet parts of the song; faces, movement and loud-moment shots on the loud parts.
- A shot marked `loud +NdB` had cheering, music or clapping in it; those moments usually look lively.

Write `<job>/edl/picks.json`:

```json
{
  "title": "riya-arjun-highlight",
  "song": "/path/to/song.mp3",
  "song_start": 12.0,
  "length": 60,
  "width": 1080, "height": 1920, "fps": 30,
  "picks": [
    {"shot": "80be51-1", "chapter": "opening"},
    {"shot": "98568b-1", "beats": 4},
    {"shot": "4802ce-1", "from": 1.5, "speed": 0.5}
  ]
}
```

Per pick, all optional: `beats` (how many beats it holds; default is 2 on loud parts and 4 on quiet parts), `from` (seconds into the shot to start), `speed` (0.5 for slow motion; only slow footage shot at 50 fps or more, check with `vx files`), `reframe` (`{"x": 0.4}` to move the crop), `chapter`.

About one pick per 1.5 seconds of video is a good first count; extra picks are simply left unused.

## 4. Build, render, check

```bash
uv run vx beatcut <job> <job>/edl/picks.json
uv run vx render <job> highlight.json
```

`beatcut` prints the share of cuts on a beat (expect 100 %) and notes, such as a shot too short for its slot being slowed down. Fix the pick rather than accept a slowed shot that is not meant to be slow motion.

Then review before showing anyone:

1. The verify line: no problems, duration as planned.
2. The cut sheet: each pair is the frame before and after a cut. Look for two similar frames side by side (a jump cut), a cropped face, or a shot that does not belong.
3. Score brief adherence, pacing, visual quality and watchability from 0 to 1. Fix anything under 0.7 by changing picks. At most two retries.

## 5. Deliver

Show the draft and say what you chose and why, plus anything you were unsure about. After approval:

```bash
uv run vx render <job> highlight.json --final
uv run vx export <job> highlight.json
```

Append a dated line to `<job>/project.md` with what was made and the feedback given.

## Style

If the brief names a saved style (`uv run vx style show` lists them), add `"style": "<name>"` to `picks.json`: size, frame rate and beats per shot then come from the style. Order the picks to follow the style's `structure`. After rendering, run `uv run vx style match <draft.mp4> "<name>"` and mention any line marked OFF. To learn a new style from a reference video, use the `learn-style` skill.

## Limits to tell the user about

- Cuts are hard cuts on the beat by default. A cross-dissolve is one field on the later clip: `"dissolve": 0.5` (seconds, centred on the cut, adds no length, so the beat timing holds). Use it sparingly: slow sections, the last shot, a change of place or day. Never on a fast beat-cut run. Titles come from the `make-graphic` skill. A speed ramp is `"ramp": [[0, 1], [0.4, 0.3], [0.6, 0.3], [1, 1]]` on a clip: position along the clip (0 to 1) and the speed there, smooth in between; that example slows into the middle and back. A ramped clip is longer or shorter than its source span, so run `vx validate` and read the new length, and re-time the clips after it to the beat. Use a ramp only on a steady shot with real movement (an entry, a twirl, petals), and only where the footage is 50 or 60 fps if it slows below half speed. Premiere receives the clip at its average speed with a note.
- Shot quality scores come from general thresholds, not from this camera. A wrong rejection or a weak shot scoring high is possible.
