---
name: revise-edit
description: Apply the user's feedback to an existing edit and re-render only what changed. Use when the user asks to change, fix, shorten, reorder or restyle a video that already has an EDL in a job folder. Argument is the job, followed by the feedback.
---

# Revise an existing edit

All commands are `uv run vx ...` from the repo root.

1. Read `<job>/project.md` (history), `<job>/edl/edl.json` and `<job>/edl/transcript_pack.md`. Do not re-ingest or re-transcribe; that work is cached.
2. Restate the requested changes as a short list and map each to an EDL edit. A timestamp the user gives ("at 0:42") is on the output timeline: find the segment that covers it by adding up segment durations.
3. Change only what was asked. Keep segment `id`s stable for segments you do not touch, so they come from cache.
   - Shorter or longer: trim or extend on word boundaries (`vx words <job> <file> --from A --to B`).
   - Reorder: move segments in the list.
   - Caption wording: `vx correct <job> <file> <index> "<text>"`, not an EDL edit.
   - Caption look: the `captions` block (size, position, colours, max_words, style, uppercase).
   - Framing: `reframe` on that segment.
   - Music level: `gain_db`.
4. `uv run vx validate <job>`, then `uv run vx render <job>`. Check the verify line and the cut sheet around the changed cuts.
5. Tell the user what changed and what did not, with the new length. Render `--final` and `vx export` only after they approve.
6. Append a dated line to `<job>/project.md` with the feedback and what you did.

If the feedback contradicts the brief or an earlier instruction, say so and ask which one wins.
