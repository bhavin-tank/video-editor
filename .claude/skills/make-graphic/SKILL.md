---
name: make-graphic
description: Make graphics from templates - a wedding invitation or save-the-date, festival greeting, quote or tip post, photo slideshow, animated number or milestone counter as a whole video, or a title card, lower third (name strap) or end card added over an existing edit. Use when the user asks for an invitation, greeting, quote post, slideshow, number counter, title, name strap, lower third, logo or end card, or for text on screen that is not captions. Argument is the job, then what is wanted.
---

# Graphics from templates

Templates are drawn by HyperFrames on this Mac. All commands are `uv run vx ...` from the repo root.

```bash
uv run vx templates                 # every template, what it is for, its fields
uv run vx templates wedding-invite  # one template's fields and defaults
```

Colours, fonts and logo come from the client's preset: `presets/<client folder name>.yaml`, or the preset named by `preset:` in the job's `job.yaml`, on top of `presets/default.yaml`. If the brief gives brand colours, a font or a logo and the client has no preset, copy `presets/default.yaml` to `presets/<client>.yaml` and fill it in before rendering. Do not put colours in the template data.

## A. A whole video (invitation, greeting, quote, slideshow)

1. Read `<job>/brief.md`. Take names, dates, venue, wording and language from the brief exactly. **Never invent or correct a name, date, time, venue or phone number.** If one is missing or two places disagree, ask.
2. Tell the user the wording you will put in each field and the shape, and wait for approval.
3. Write `<job>/edl/graphic_<name>.json`:

```json
{
  "template": "wedding-invite",
  "title": "riya-arjun-invite",
  "shape": "9:16",
  "duration": 12,
  "data": {"name1": "Riya", "name2": "Arjun", "date": "Saturday, 12 December 2026", "venue": "The Grand Bhagwati, Ahmedabad"},
  "music": "/full/path/licensed-track.mp3", "music_gain_db": -3
}
```

Fields left out keep the template's default text, so give every field, and give `""` for a line that should not appear. Photos are full paths. `shape` is 9:16, 4:5, 1:1 or 16:9. `photo-slideshow` shares its length equally between the photos: allow 2.5 to 4 seconds per photo.

```bash
uv run vx graphic <job> graphic_<name>.json
```

4. Read the frame sheet the command prints. Check: every word spelled as in the brief, nothing cut off or overlapping, text readable over a photo, Hindi and Gujarati letters joined correctly. Long text is shrunk to fit; if it became too small, shorten the wording or split it across fields.
5. Show the user the file path and the wording used. For other shapes, change `shape` and run again; the file gets the next version number, so use a `title` per shape (`..._1x1`).

Music: use only a track the client has licensed. Without `music` the video is silent.

## B. Over an existing edit (title card, lower third, end card)

Add to the EDL's `overlays` list; `at` is the time on the output timeline:

```json
"overlays": [
  {"id": "title", "template": "title-card", "at": 0.0, "duration": 3, "data": {"title": "Riya & Arjun", "subtitle": "12 December 2026"}},
  {"id": "name1", "template": "lower-third", "at": 6.4, "duration": 4, "data": {"name": "Riya Shah", "role": "Founder, Studio Nine"}},
  {"id": "end", "template": "end-card", "at": 27.5, "duration": 2.5, "data": {"line": "Book your shoot today", "contact": "@studionine"}}
]
```

- An overlay never changes the length of the cut and must end before the video does.
- **Lower third:** start it 0.3 to 0.5 s after the person begins speaking (`vx words`), keep it 3 to 5 s, once per person.
- **Title card:** over the first shot or at a chapter start. Use `"shade": "no"` when the picture behind is already dark.
- **End card** covers the picture: place it over the last 2 to 3 seconds, after the last spoken word, or extend the last segment to make room.
- Captions are drawn above overlays. The lower third sits just under the caption line in 9:16; if they touch in the draft, move `captions.position` up (for example `0.66`) for that edit.

Then `uv run vx validate <job> <edl>` and `uv run vx render <job> <edl>`. The first render draws each graphic (about 5 to 10 seconds of work per second of graphic); after that it is reused until its text changes. Look at a frame inside each overlay's window before showing the draft.

## Limits to tell the user about

- Overlays are burned into the MP4. `vx export` also puts each one on a graphics track of the Premiere timeline, as a transparent `.mov` copied to `<job>/renders/graphics/`. Those files must travel with the timeline.
- A new look needs a new template (a folder in `templates/` with `template.json` and `index.html`; copy the closest one. A template drawn by Remotion, like `stat-counter`, has its picture in `overlays/remotion/src/` instead: see the README there). Change an existing template only if the user wants the change for every client.
