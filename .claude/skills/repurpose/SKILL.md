---
name: repurpose
description: Turn one finished edit into more deliverables - other shapes (9:16, 4:5, 1:1, 16:9), captions translated between Hindi, Gujarati and English, subtitle files, alternative opening hooks, a cover frame, and post caption with hashtags. Use when the user asks for versions, formats, sizes, translations, subtitles, a thumbnail or cover, or post text for a video that already has an EDL. Argument is the job, then what is wanted.
---

# Repurpose a finished edit

Start from an EDL the user has already approved (`<job>/edl/<name>.json`). Nothing here re-analyses footage. All commands are `uv run vx ...` from the repo root. Do only the parts the user asked for.

## Other shapes

```bash
uv run vx reshape <job> <name>.json --to 1:1 --to 4:5 --to 16:9
```

Writes `<title>_1x1.json` and so on. The cut, sound and caption words stay the same; caption size is adjusted to the new picture. Each line of output says how much of the source picture a fill crop keeps.

- Under about 50% kept and the subject is not centred: look at a frame (`vx view <job> <file> A B --frames 4`) and set `reframe.x` / `reframe.y` per segment in the new file.
- If cropping loses something needed (two people, on-screen text, a product), run again with `--mode blur`, or `--mode fit` for black bars.
- Captions sit at `captions.position` (0 top, 1 bottom). For 16:9 use about `0.86`; for 9:16 keep clear of the app buttons, about `0.74`.

Render each: `uv run vx render <job> <title>_1x1.json`. Look at the cut sheet for cut-off faces before showing anything.

## Translated captions

The speech stays as it is; the captions change language. Translations are saved per source file and reused by every later cut.

```bash
uv run vx translate <job> en --edl <name>.json
```

This writes `<job>/edl/translate_en.json`: one entry per spoken line the cut keeps, with `source` text and an empty `text`. Fill every empty `text`:

- Translate the meaning in natural, spoken language, not word by word. Hinglish speech into English keeps brand names and numbers as said.
- Keep each line about as long as the original; a caption is on screen only while the line is spoken.
- Gujarati in Gujarati script, Hindi in Devanagari, unless the user asks for Roman letters.
- Do not merge or split entries, and do not change `first` / `last`.

```bash
uv run vx translate <job> en --save edl/translate_en.json
```

Then copy the EDL to `<name>_en.json`, give it a new `title` (`<title>_en`), set `"captions": {"translation": "en"}` alongside the existing caption settings, and render it. If the render log says some spoken words have no translation, run `vx translate` again for that EDL and fill the new lines.

Translated captions highlight words at an even pace, not on the exact spoken word. If that looks wrong, set `"style": "plain"`.

Tell the user that translated captions need a reader of that language to check them before delivery.

## Subtitle file

```bash
uv run vx srt <job> <name>.json
```

Writes `renders/<name>_<language>.srt` for YouTube or a player. An EDL with `captions.translation` gives translated subtitles.

## Hook variants

Copy the EDL to `<name>_hookB.json` (and `_hookC`), change `title` to match, and change only the opening: move a different strong line to the front, or trim the first segment to start on a later sentence. Keep every other segment and its `id` unchanged so it comes from cache. State in one line what each variant opens on. Two or three variants are enough.

## Cover frame

```bash
uv run vx cover <job> <name>.json
```

Read the sheet it writes: evenly spaced frames with their times. Choose a frame with open eyes, a clear expression, sharp focus and room for a title. Then:

```bash
uv run vx cover <job> <name>.json --at 12.40
```

Writes `renders/<name>_cover.jpg` at full size from the original file, without captions. If no frame on the sheet is good, ask for more with `--count 24`.

## Post caption and hashtags

Write `<job>/renders/<name>_post.md` from the transcript of the cut and the brief:

- A first line that works as a hook on its own (under 125 characters, before "more").
- Two to four short lines of body in the client's voice and the language of the audience.
- One call to action taken from the brief. Do not invent offers, prices, dates or claims that are not in the brief or the video.
- 5 to 10 hashtags: a few broad, a few specific to the niche and city.

## Deliver

List every file made with its full path, size and length. Final renders and Premiere timelines only after the user approves the drafts:

```bash
uv run vx render <job> <file>.json --final
uv run vx export <job> <file>.json
```

Append a dated line to `<job>/project.md` saying which versions were made.
