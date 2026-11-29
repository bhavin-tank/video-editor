---
name: edit-reel
description: Edit a speech-led short video (talking-head reel, testimonial, UGC ad, promo) from raw clips and a plain-language brief. Use when the user asks to edit, cut or make a reel or short from footage where someone is speaking. Argument is the job (e.g. client/job).
---

# Edit a speech-led reel

You are the editor. You never watch the video: you read the transcript pack, look at a few images, write an EDL, render, and check the result. All commands are `uv run vx ...` from the repo root. Read `CLAUDE.md` and `LESSONS.md` first if you have not this session.

## 1. Prepare (cached; safe to rerun)

```bash
uv run vx ingest <job>
uv run vx transcribe <job>          # -l hi | gu | en if the brief names the language
uv run vx pack <job>
```

Read `<job>/brief.md` and `<job>/edl/transcript_pack.md`. If there is no job yet, create it with `vx new <client/job> --footage <folder>` and write the user's request into `brief.md`.

## 2. Plan, then ask

Tell the user in 4 to 8 plain sentences: the hook you will open on, what you keep and cut, target length, aspect ratio, caption language and style, music. Ask only what the brief and footage do not answer. **Wait for approval before cutting.**

Defaults when the brief is silent: 9:16, 1080x1920, 30 fps, 20 to 45 seconds, captions on, highlight style, four words per caption.

## 3. Cut

Start from the automatic cut, which keeps all speech and removes silences on word edges:

```bash
uv run vx autocut <job> --title "<name>"
```

Then edit `<job>/edl/edl.json`:

- **Hook first.** Open on the strongest line, even if it was said later. The first 3 seconds decide whether people stay.
- **Remove retakes.** When a line is said twice, keep the last complete take unless an earlier one is clearly better.
- **Remove filler** phrases and false starts where the cut will not be heard.
- **Never cut inside a word.** Take `in` / `out` from word times (`vx words <job> <file> --from 12 --to 20`), with 0.05 to 0.15 s of padding on each side.
- **Hit the length.** Cut whole sentences, not single words, to reach the target.
- **Structure for ads:** hook, problem, solution, proof, call to action.
- **Framing.** For landscape footage going to 9:16, look at one frame (`vx view <job> <file> 2 4 --frames 4`) and set `reframe.x` so the face is centred. Use `"mode": "blur"` only when cropping would lose something needed.
- **B-roll** goes in `broll` with `at` on the output timeline, placed over the words it illustrates. It never changes the length.
- **Music** goes in `music`; it ducks under speech by default. Around `-16` to `-20` dB under a voice.
- Put the spoken text in each segment's `note`, and a `chapter` on the first segment of each section.

Run `uv run vx validate <job>` until it passes.

## 4. Draft and self-review

```bash
uv run vx render <job>
```

Then check, before showing anyone:

1. The verify line: duration matches, loudness near target, no problems listed.
2. The cut sheet image: each pair is the frame before and after a cut. Look for a jump that reads as a mistake, a black frame, a face cut off by the crop.
3. Captions: look at two or three frames of the draft and compare the caption text with the pack.
4. Score the cut from 0 to 1 on brief adherence, pacing, visual quality and watchability. If any is under 0.7, name the exact timestamp and fix it.

Fix and re-render at most twice. Unchanged segments come from cache, so retries are fast.

## 5. Proofread captions

Hindi, Hinglish and Gujarati transcripts contain errors. List the words you believe are wrong and fix each one permanently:

```bash
uv run vx correct <job> <file> <word-index> "<right text>"
```

An empty text removes the word. Tell the user which caption words you were unsure about.

## 6. Deliver

Show the draft path and a short summary: length, what was cut, what you are unsure about. After the user approves:

```bash
uv run vx render <job> --final
uv run vx export <job>
```

Report the final MP4 and the Premiere timeline files. Append a dated line to `<job>/project.md` saying what was made and what the user asked to change, so the next session can continue.

## Style

If the brief names a saved style (`uv run vx style show "<name>"`), use its size and frame rate, copy its `captions` block into the EDL's `captions`, and follow its `structure` for the order and length of sections. After rendering, run `uv run vx style match <draft.mp4> "<name>"` and mention any line marked OFF. To learn a new style from a reference video, use the `learn-style` skill.

## Words that stand out, and shaky clips

- **Emphasised words:** `"captions": {"emphasis": ["ઓફર", "50%", "SS Food Hunt"]}` makes those words bigger and coloured in every caption they appear in. After the cut is agreed, propose candidates from the transcript (the brand or place name, prices and numbers, the offer, one superlative) and **ask the user to confirm the list**; which words carry the message is their call. Type each as it appears in the transcript. Three to six words for a 30-second reel; more and nothing stands out.
- **Stabilising:** `"stabilize": true` on a clip steadies hand-held footage. Use it where `vx shots` gives a low `steady` value or the user says a clip is shaky, not on every clip: it costs an extra pass and zooms the picture in a little, and it cannot tell a moving subject from a moving camera.

## Animated captions (optional)

`"captions": {"enabled": true, "style": "pop"}` makes each word pop in as it is spoken, in the same position, colours and size as the normal captions. Use it when the brief or the learned style asks for animated captions, on videos up to 2 minutes. It is drawn once per wording and timing (about a second of drawing per second of video), so proofread the words first; every word fix draws it again. `"highlight"` (the default) and `"plain"` are instant.

## If something breaks

A wrong render is a bug in the EDL or the engine, not something to work around. Fix the cause, and if it was a rendering rule, add it to `LESSONS.md`.
