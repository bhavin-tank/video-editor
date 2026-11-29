---
name: learn-style
description: Study a reference video once and save its editing style under a name, so later edits can be made "in that style". Use when the user gives a reference video or reel and asks to learn, copy, match or save its editing style, pacing or look. Arguments are the video file and a style name.
---

# Learn a style from a reference video

A style is **how** a video is cut: pacing, rhythm against the music, transitions, format, caption design, structure. It never includes the reference's footage, music, faces, logo or wording. Say this to the user if they ask to copy a video outright.

The user supplies the video as a local file. Do not download videos from links yourself; ask for the file.

## 1. Measure

```bash
uv run vx style learn <video file> --name "<style name>"
```

This prints the measured numbers and saves `styles/<name>/style.json` plus images in `styles/<name>/frames/`. Rerunning on the same name refreshes the numbers and keeps the look you wrote.

## 2. Read the look from the frames

Open every image listed in the output:

- `hook.jpg`: the first three seconds, four frames a second.
- `shots.jpg`: one frame from the middle of each shot, in order.
- `transition_*.jpg`: ten consecutive frames across a transition.

Write what you see, and only what you see, to a JSON file and save it:

```bash
uv run vx style look "<style name>" <look.json>
```

```json
{
  "summary": "Fast wedding teaser: hard cuts on every second beat, warm grade, no captions.",
  "captions": {"enabled": true, "style": "highlight", "max_words": 3, "uppercase": true,
               "size": 0.05, "position": 0.7, "color": "#FFFFFF", "highlight": "#FFD400"},
  "caption_notes": "Bold condensed sans, white with yellow current word, centre, lower third.",
  "framing": "Mostly close-ups of faces; subject centred; occasional wide establishing shot.",
  "transitions": "Hard cuts; one slow dissolve into the final shot.",
  "colour": "Warm, lifted blacks, moderate saturation.",
  "structure": [
    {"segment": "hook", "seconds": 3, "guidance": "Most striking shot first, text on screen in the first second."},
    {"segment": "build", "seconds": 12, "guidance": "Details and arrivals, shots getting shorter."},
    {"segment": "peak", "seconds": 10, "guidance": "Rituals and emotion on the loudest part of the song."},
    {"segment": "close", "seconds": 5, "guidance": "One long calm shot of the couple, fade out."}
  ],
  "text_on_screen": "Title card in the first second; names at the end.",
  "not_reproducible": ["speed ramps", "light-leak overlays"]
}
```

Rules for this file:

- `captions` uses the EDL caption fields exactly (`enabled`, `style`, `max_words`, `uppercase`, `size`, `position`, `color`, `highlight`, `outline`, `font`), so it can be applied directly. Set `"enabled": false` if the reference has none. Put anything those fields cannot express in `caption_notes`.
- `structure` seconds should add up to about the reference's length.
- List under `not_reproducible` every technique you see that the engine cannot do yet (split screens, masks, 3D moves, effects on the picture; dissolves, speed ramps, word-by-word animated captions and template titles can be done), so nobody expects it in the render.
- If the frames do not show something clearly, write `unclear`. Do not guess.

## 3. Report

```bash
uv run vx style show "<style name>"
```

Tell the user in plain language what the style is (pace, rhythm, look, structure), what can be reproduced and what cannot, and how to use it: name the style in a brief, for example "in the style fast-wedding-teaser".

## Using a style in an edit

- **Music-led edits:** add `"style": "<name>"` to `picks.json`. Size, frame rate and beats per shot come from the style. Follow `structure` when ordering picks.
- **Speech-led edits:** copy the style's `captions` block into the EDL's `captions`, use its format, and follow `structure`.
- **After rendering,** check the result against the style and report the lines marked OFF:

```bash
uv run vx style match <rendered video> "<style name>"
```

A loudness difference is normal: renders are normalised to the delivery level, whatever the reference used.
