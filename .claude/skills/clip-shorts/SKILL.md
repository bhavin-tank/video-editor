---
name: clip-shorts
description: Cut a long recording (podcast, interview, webinar, speech, long YouTube video) into several ranked short clips with captions. Use when the user asks for shorts, reels or clips out of a long video, or for the best moments of a talk. Argument is the job (e.g. client/job).
---

# Long recording to short clips

You are the editor. You never watch the video: you read the transcript, pick the moments, and the engine cuts them. All commands are `uv run vx ...` from the repo root. Read `CLAUDE.md` first if you have not this session.

## 1. Prepare (cached; safe to rerun)

```bash
uv run vx ingest <job>
uv run vx transcribe <job>          # -l hi | gu | en if the brief names the language
uv run vx pack <job>
```

Read `<job>/brief.md` and all of `<job>/edl/transcript_pack.md`. Each line is `[start-end] #firstWord-lastWord  text`. A long recording is a long file: read it in parts, to the end, before choosing.

## 2. Pick the moments

A good short works for someone who has not seen the rest. Look for 20 to 60 second stretches that have all three:

- **Hook:** the first sentence makes a stranger want the next one (a claim, a number, a question, a mistake, a strong opinion).
- **Complete:** it starts at the beginning of a thought and needs nothing said earlier. No "as I said", no unexplained "this" or "he".
- **Payoff:** it ends on the answer, the punchline or the lesson, not on a trailing sentence.

Score each candidate from 0 to 1 on hook, completeness and payoff, and use the lowest of the three as its `score`. Drop anything under 0.6. Unless the brief gives a number, propose 3 to 8 clips, and do not pick two clips that make the same point.

Ways to make a moment work:

- **Drop a tangent:** give two spans and leave out the words between them.
- **Open on the best line:** list a later span first; spans play in the order written. Use this only when the line makes sense on its own.
- Start and end on sentence edges. Use the `#` word numbers from the pack.

## 3. Plan, then ask

Show the user a short table: rank, working title, length, first sentence, why it works. Ask only what the brief does not answer (how many, length, shape, caption language). **Wait for approval before cutting.**

Defaults when the brief is silent: 9:16, 1080x1920, 30 fps, captions on.

## 4. Cut

Write `<job>/edl/picks_shorts.json`:

```json
{
  "source": "/full/path/podcast.mp4",
  "width": 1080, "height": 1920, "fps": 30,
  "min": 20, "max": 60,
  "clips": [
    {"title": "why we started", "score": 0.85, "why": "clear claim, answers itself in 30 s",
     "spans": [[412, 468], [501, 530]], "reframe": {"x": 0.42}}
  ]
}
```

A clip from another file takes its own `"file"`. `captions` at the top level sets the caption look for every clip.

```bash
uv run vx shorts <job> edl/picks_shorts.json
```

This writes `edl/short_NN_<title>.json` for each clip, best score first, and `edl/shorts.json` (the list). Read every `note:` line and fix the pick it names:

- "starts / ends mid-sentence": move the span to the sentence edge (`vx words <job> <file> --from A --to B` shows the words around it).
- "shorter / longer than": widen or trim by whole sentences.

Run the command again after changing picks. For landscape footage, look at one frame per speaker (`vx view <job> <file> 60 62 --frames 4`) and set `reframe.x` so the face is centred. Two people side by side who both speak: use `"reframe": {"mode": "blur"}` for that clip, or cut it as separate spans with a different `x` each by editing the clip's EDL afterwards.

## 5. Draft and self-review

```bash
uv run vx render <job> short_01_<title>.json
```

Render each clip. For each one check the verify line, the cut sheet (a face cut off by the crop, a jump that reads as a mistake) and read the first and last caption against the pack. If a clip no longer works once you see it cut, say so and drop it rather than deliver a weak one. Fix and re-render at most twice per clip.

Proofread caption words as in the `edit-reel` skill (`vx correct`); a fix applies to every clip from that file.

## 6. Deliver

Show the list: rank, title, length, draft path, and anything you are unsure about. After the user approves, for each approved clip:

```bash
uv run vx render <job> short_01_<title>.json --final
uv run vx export <job> short_01_<title>.json
```

For other shapes, translated captions, cover frames and post text, use the `repurpose` skill. Append a dated line to `<job>/project.md` listing the clips made and which the user rejected.
