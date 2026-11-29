---
name: make-explainer
description: Make an explainer video from a script - a run of graphic scenes (title, points, number, quote, end card) in the client's look, timed to voice recordings, with music kept under the voice. Use when the user asks for an explainer, a how-it-works or steps video, a service or product walkthrough, or a video made from a script or text rather than from footage. Argument is the job, then the topic or script.
---

# Explainer from a script

An explainer here is graphics only: template scenes played in order. There is no footage in it. For text over real footage use `make-graphic` (overlays); for a single graphic use `make-graphic` too. All commands are `uv run vx ...` from the repo root.

```bash
uv run vx templates          # every template and its fields
```

Useful scenes: `title-card` (opening), `points` (heading and up to six points that appear one by one), `stat-counter` (one number), `quote` (a line or testimonial, optional photo), `photo-slideshow`, `end-card` (call to action and contact). Colours, fonts and logo come from the client's look (the Client looks page, or `presets/<client>.yaml`); never put colours in the scene data.

## 1. Script first

Read `<job>/brief.md`. Write the script as a table: scene number, template, the words on screen, and the line the voice says. Rules:

- One idea per scene. On screen: a few words. The detail belongs in the voice line.
- 4 to 8 scenes, 30 to 60 seconds in total, unless the brief says otherwise. The first scene must say what the video is about in under 3 seconds.
- A `points` scene: 2 to 5 points, each under about 6 words. More than that becomes two scenes.
- Take names, prices, numbers, dates and contact details from the brief exactly. **Never invent a fact, offer, price or number.** If one is missing, ask.
- Write in the audience's language and script (Hindi in Devanagari, Gujarati in Gujarati script) unless told otherwise.

Show the table and **wait for approval** before making anything. Ask at the same time whether there will be a voice.

## 2. Voice

This system does not make voices. The voice is a recording: one sound file per scene (wav, mp3 or m4a), recorded by the client or the team. Give the user the list of lines to record, one file per scene, and where to put them (`<job>/voice/01.wav`, `02.wav`, ...). A scene with a voice lasts as long as its recording plus a short pause, so the script's timing follows the speaker.

With no voice, give each scene a `duration`: allow about 1 second per 3 words on screen, and at least 3 seconds.

## 3. Build

Write `<job>/edl/explainer_<name>.json`:

```json
{
  "title": "How we work",
  "shape": "9:16",
  "music": "/full/path/licensed-track.mp3",
  "scenes": [
    {"template": "title-card", "duration": 3, "data": {"title": "How we work", "subtitle": "Three simple steps"}},
    {"template": "points", "voice": "voice/02.wav", "data": {"kicker": "Step 1", "heading": "You send the footage", "points": ["Raw clips", "A short brief", "Your logo"], "marks": "ticks"}},
    {"template": "stat-counter", "duration": 4, "data": {"heading": "Delivered in", "value": "48", "suffix": " hrs", "label": "ready to post"}},
    {"template": "end-card", "duration": 3, "data": {"line": "Book your shoot today", "contact": "@studionine"}}
  ]
}
```

Give every field of each template, and `""` for a line that should not appear; a field left out shows the template's sample text. `voice` paths may be relative to the job folder. `music_gain_db` sets the music level (default -4 with a voice); the music drops by itself while the voice speaks.

```bash
uv run vx explainer <job> explainer_<name>.json --plan   # timing of every scene, nothing drawn
uv run vx explainer <job> explainer_<name>.json          # the video
```

Read every `note:` line of the plan and fix it before rendering: a voice longer than its scene needs the `duration` removed or raised; a scene under 1.5 seconds cannot be read.

## 4. Check, then show

The command prints the length, the loudness (about -14 LUFS when there is sound) and a frame sheet with one frame per scene. Look at the sheet: every line fits, no sample text is left ("Riya Shah", "Studio Nine", "98765 43210"), names and numbers match the brief letter for letter, the logo is there if the client has one. Fix and run again at most twice; scenes that did not change are not drawn again.

Tell the user the full path of the video, its length, and anything you are unsure about. Each run writes a new version (`_final_v2`, ...); say which is current.

Other shapes: change `shape` and run again. Append a dated line to `<job>/project.md` saying what was made.
