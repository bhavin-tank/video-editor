---
name: edit-wedding-film
description: Build the assembly cut of a long wedding or event film (20 to 90 minutes) from hours of multi-camera footage with a separate audio recorder - sync, event map, chapters, multicam cutting, one merged film and a Premiere timeline. Use when the user asks for a full wedding film, ceremony cut, long-form event film or multicam edit. Argument is the job (e.g. client/job).
---

# Edit a long wedding film

The result is an **assembly cut** for a human editor to finish in Premiere, not a finished film. Say so to the user at the start. You work chapter by chapter so the size of the wedding never matters. All commands are `uv run vx ...` from the repo root.

## 1. Log and sync (once)

Run the `log-footage` skill first if `<job>/edl/footage_log.md` is missing or has `UNLABELLED` shots. Then:

```bash
uv run vx sync <job>
```

Every clip is placed on one master clock by its sound. The master is the audio recorder, or the camera with the most footage if there is none (override with `sync: {master: <camera name>}` in `job.yaml`). Read the last JSON line:

- `matched`: placed by sound, accurate to a frame.
- `by_clock`: no usable sound (drone, slow motion); placed by the camera's clock, corrected using that camera's matched clips. Treat these positions as approximate.
- `unplaced`: could not be placed. Tell the user which clips; they can still be used as cutaways by hand.

After syncing, each line of the footage log carries `clock <seconds>`.

## 2. Event map: confirm with the user

```bash
uv run vx events <job>
```

Clips are grouped wherever there is a gap of 20 minutes or more (`--gap <minutes>` to change). Name each event from the shot labels inside its clock range, then save the names:

```bash
uv run vx events <job> --name 1=haldi --name 2=baraat --name 3=pheras
```

Show the list to the user and **wait for them to confirm or correct it** before going on. Wrong event names make everything after this wrong.

## 3. Story plan: get approval

Check the footage against the family's tradition first:

```bash
uv run vx rituals <job> --list gujarati      # or north-indian; lists are in rituals/, one per tradition
```

Each line is one expected moment: how many labelled shots hold it and its best shots. `MISS` on a starred moment means no labelled shot or event has it: tell the user before planning, it may be unlabelled, on a card not copied, or not filmed. Set `rituals: gujarati` in `job.yaml` so later checks need no flag. After the film EDL exists, run `uv run vx rituals <job> <film>.json` and fix every moment under `FILMED BUT NOT IN THIS CUT` unless the user asked to leave it out.

Propose a chapter list with target minutes. A common order for an Indian wedding film: opening montage, getting ready, haldi, mehndi, sangeet, baraat, varmala, pheras and the rituals around them, vidaai, reception, closing. Use only chapters the footage covers.

Moments that must not be cut, when present (check labels and the transcript if speeches were transcribed):

- Varmala: both garlands going on.
- Kanyadaan, the pheras (all rounds visible at least briefly), sindoor, mangalsutra.
- Vidaai: the farewell with parents.
- Any speech or vow, complete.

List any of these you cannot find in the footage. **Wait for approval of the plan.**

## 4. Build each chapter

**Ceremony chapters (multicam).** Write a small spec and let the engine cut between cameras:

```json
{"title": "pheras", "ranges": [[4120, 4410], [4480, 4700]], "min_hold": 5, "max_hold": 12,
 "width": 1920, "height": 1080, "fps": 25}
```

```bash
uv run vx multicam <job> <spec.json>
```

`ranges` are stretches of the master clock to keep; choose them from the `clock` values in the footage log, and leave out dead time (waiting, the pandit preparing, people walking in and out). The engine only uses a camera while its footage is sharp and steady, holds each angle between `min_hold` and `max_hold` seconds, takes sound from the recorder, and records the other usable angles for the editor. Read the notes it prints: a stretch with no usable camera is dropped, and a stretch the recorder missed uses camera sound.

Use the frame rate the cameras shot at (`vx files <job>`), normally 25 or 50 in India. All chapters must share one size and frame rate.

**Montage chapters (music-led):** build them with the `edit-highlight` skill's `picks.json` and `vx beatcut`, at the film's size and frame rate.

**Speech chapters:** transcribe, then cut on word boundaries as in the `edit-reel` skill.

Build and review one chapter at a time:

```bash
uv run vx render <job> ch_pheras.json
```

Check the verify line and the cut sheet. Look for an angle change between two near-identical frames, or a cut in the middle of an action. Adjust `ranges` or hold times and rebuild.

## 5. Join, review, deliver

```bash
uv run vx film <job> <title> ch_opening.json ch_haldi.json ch_pheras.json
uv run vx render <job> <title>.json
```

Chapters already rendered come from cache, so this is fast and a stopped render picks up where it left off. Give the user the draft with a chapter list and running times, and take notes per chapter. After approval:

```bash
uv run vx render <job> <title>.json --final
uv run vx export <job> <title>.json
```

The Premiere timeline has the chosen angle on V1, the other cameras on their own switched-off tracks at the same moments, recorder sound on its own tracks, and a marker at each chapter.

Append a dated line to `<job>/project.md` after each session: chapters done, feedback, what is left.

## What to tell the user plainly

- This is an assembly cut. Colour grading, titles, fine audio mixing and taste are the editor's job in Premiere. A simple cross-dissolve between two clips is `"dissolve": 0.8` on the later clip (centred on the cut, adds no length, carried into the Premiere timeline); use it between chapters or places, not inside a ritual.
- Angle choice is by footage quality and variety, not by who is speaking or where the action is. Expect to swap angles in Premiere; the alternates are there for that.
- People are not recognised by name yet. "Bride's father" comes only from your shot labels.
- Clips placed `by_clock` may be seconds off.
