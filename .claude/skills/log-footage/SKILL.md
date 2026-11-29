---
name: log-footage
description: Catalog a folder of raw footage once - measure every clip, reject unusable stretches, and describe each usable shot so later edits never need to look at the footage again. Use when the user adds new footage, asks to log, review, cull or analyse raw files, or before any music-led or wedding edit. Argument is the job (e.g. client/job).
---

# Log footage (done once per file)

Everything here is saved in the job's catalog. Rerunning is cheap: only new or changed files are measured, and only unlabelled shots need your eyes. All commands are `uv run vx ...` from the repo root.

## 1. Measure

```bash
uv run vx new <client/job> --footage <folder>     # only if the job does not exist
uv run vx log <job>
```

This builds proxies, measures sharpness, shake, exposure, loud moments and faces, and writes `<job>/edl/footage_log.md`. Blurred, shaky and dark stretches are already removed; they will never be shown to you. Read the last JSON line: `usable_shots` and `unlabelled`.

If a large share of footage was rejected for one reason, say so to the user before going on: the thresholds are general and may not suit this shoot. They can be changed under `thresholds:` in `<job>/job.yaml` (`blur_factor`, `shake`, `dark`, `bright`) without measuring again.

## 2. Label what is unlabelled

```bash
uv run vx sheets <job>
```

Each output line is an image path followed by the shot ids on it, top to bottom. Each row shows one shot at 15 %, 50 % and 85 %, with its id printed on the first frame. Read every sheet image and write one label per shot.

Label fields (short, factual, what is visible):

- `moment`: what is happening. For weddings use the ritual name when clear: haldi, mehndi, sangeet, baraat, varmala, pheras, kanyadaan, sindoor, vidaai, reception, portraits, decor, venue, getting ready.
- `people`: who is in frame: couple, bride, groom, bride's parents, guests, child, nobody.
- `shot`: wide, medium, close-up, detail, drone, moving, static.
- `emotion`: joyful, tearful, calm, energetic, formal, none.
- `use`: `hero` for a shot good enough to open or close a film, `ok`, or `weak` (usable but dull or awkward), with a few words on why if weak.

Do not guess identities or rituals you cannot see. Write `unclear` instead.

With many sheets, label in batches: write a JSON file per batch and save it, so nothing is lost if the session stops.

```bash
uv run vx label <job> <labels.json>
```

```json
{"80be51-1": {"moment": "varmala", "people": "couple", "shot": "medium", "emotion": "joyful", "use": "hero"}}
```

Run `uv run vx sheets <job>` again until it says every shot is labelled.

## 3. Report

Tell the user, in a few lines: clips found, minutes usable, what was rejected and why, the moments covered, and any expected moment that seems missing. The log at `<job>/edl/footage_log.md` now carries your labels and is what every later edit reads.

## Speech

If clips contain speech that matters (vows, speeches, interviews), also run `uv run vx transcribe <job> -l <hi|gu|en>` and `uv run vx pack <job>`.
