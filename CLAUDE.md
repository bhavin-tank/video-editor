# vx: local AI video editor for the agency

Claude Code is the editor. Scripts turn footage into text and images Claude can read; Claude writes an edit decision list (`edl.json`); FFmpeg renders it; Claude checks the result. The full plan and roadmap are in [docs/PLAN.md](docs/PLAN.md).

## Decisions

- Footage, analysis and rendering stay on this Mac. Only transcripts and small sampled frames go to Claude.
- Languages: Hindi / Hinglish, Gujarati, English.
- Delivery: MP4 plus a Premiere Pro timeline (`.otio` and Final Cut 7 XML).
- Raw footage lives on an external SSD. Set `media_root` in `vx.toml` (or `VX_MEDIA_ROOT`) to it.
- Graphics: HyperFrames by default, Remotion for templates that need it (free only for companies of 3 people or fewer; the agency is within that), plain captions by FFmpeg libass.
- Analyse once: every finding is stored per file fingerprint in the job's `catalog.db`. Never re-analyse a file that is already cataloged.

## Commands

Run with `uv run vx <command>`.

| Command | Does |
|---|---|
| `doctor` | Checks tools, models, fonts, disk, memory |
| `new <client/job> --footage <dir>` | Creates a job folder under the media root |
| `ingest <job>` | Inventory and 540p proxies; skips files already done |
| `status <job>` / `files <job>` | What is analysed; file facts as JSON lines |
| `transcribe <job> [-l hi]` | Word-timed speech to text; cached per file |
| `pack <job>` | Writes `edl/transcript_pack.md` for the editor to read |
| `words <job> <file> --from --to` | Word index and times, for placing cuts |
| `correct <job> <file> <index> "text"` | Fixes a caption word permanently |
| `view <job> <file> <start> <end>` | Filmstrip and waveform image of a moment |
| `autocut <job>` | Starting EDL: speech kept, silences removed |
| `log <job>` | Measures every clip once (sharpness, shake, exposure, loud moments, faces); writes `edl/footage_log.md` |
| `shots <job> [--json]` | The footage log: usable shots with scores and labels |
| `sheets <job>` | Contact sheets of shots still unlabelled |
| `rituals <job> [edl] [--list gujarati]` | Wedding checklist: expected moments found in the labelled footage, and in a cut. Lists are `rituals/*.yaml` |
| `search "words" [--client X]` | Finds footage in every job by shot label, spoken words or file name |
| `label <job> <file.json>` | Saves shot labels permanently |
| `beats <job> <song>` | Tempo, beats and energy curve; cached |
| `beatcut <job> <picks.json>` | EDL that cuts picked shots on the beat |
| `sync <job>` | Places every clip on one master clock by sound; measures drift |
| `events <job> [--name 1=haldi]` | Groups clips into events by time; saves names in `job.yaml` |
| `multicam <job> <spec.json>` | Chapter EDL cutting between synced cameras, recorder sound |
| `film <job> <title> <chapters...>` | Joins chapter EDLs into one film EDL |
| `shorts <job> <picks.json>` | One EDL per picked moment of a long recording (word ranges), ranked; notes on mid-sentence edges and length |
| `reshape <job> [edl] --to 1:1 ...` | Same cut in 9:16, 4:5, 1:1 or 16:9; reports how much picture a crop keeps |
| `translate <job> <lang> [--edl X] [--save sheet]` | Writes the sheet of lines to translate, or stores a filled sheet permanently |
| `srt <job> [edl]` | Subtitle file for a cut |
| `cover <job> [edl] [--at T]` | Sheet of candidate cover frames, or one full-size still from the original |
| `templates [name]` | Graphic templates and their fields |
| `graphic <job> <spec.json>` | A whole video from a template (invitation, greeting, quote, slideshow), with optional music |
| `explainer <job> <spec.json> [--plan]` | Template scenes in order as one video, each timed to its own voice recording, music kept under the voice |
| `style learn <video> --name X` | Measures a reference video and saves it as a style |
| `style show [X]` / `style look X <file>` | Shows a style; saves what was read from its frames |
| `style match <video> X` | Compares a render's numbers with a style |
| `validate <job> [edl]` | Checks an EDL against the real files |
| `render <job> [edl] [--final]` | Draft from proxies by default; final from originals. Verifies after. Refuses when the drive is nearly full |
| `batch <job> [edls...] [--all] [--final] [--export]` | Renders several EDLs one after another; a failure does not stop the rest; skips renders that are up to date |
| `verify <job> <video> [edl]` | Duration, loudness, black frames, cut sheet |
| `export <job> [edl]` | Premiere timeline, with dissolves and a graphics track (transparent files in `renders/graphics/`) |
| `cost <job> [--cap N] [--default]` | What the AI editor has spent on the job in the UI, and its cap in US dollars |
| `ui` | Starts the web UI at http://localhost:3210 |
| `api <name> [json]` | One JSON answer for the UI (jobs, job, files, edl, words, shots, styles, settings, presets, usage). A few calls save small settings (brief, preset, cap, usage record) |

Tests: `uv run pytest` (generates synthetic footage; needs ffmpeg).

## Job folder

`<media_root>/<client>/<job>/` holds `brief.md`, `job.yaml`, optional `cameras.yaml` (camera name, path glob, LUT), `catalog.db`, `cache/`, `edl/`, `renders/`, and `ui/` (the UI's chat history and Claude session id). Footage is read in place and never modified.

## Web UI (`web/`, Next.js)

The UI holds no state of its own: it reads through `vx api`, runs the same `vx` commands, and shows files from the job folder.

- `engine/api.py`: every JSON view. Add a view there, not in TypeScript.
- `engine/edit.py`: hand changes to a cut from the timeline (trim, move, remove, dissolve), each checked before saving, with the earlier cut kept in `edl/history/<name>/` for undo. Later b-roll, graphics, markers and music move with a trim or removal. A trim never lands inside a spoken word.
- Cameras and LUTs are edited on the job page (`api.save_cameras` writes `cameras.yaml` and names every file's camera again). A proxy remembers the LUT it was made with; after a LUT change `vx ingest` remakes only those proxies.
- `web/lib/vx.ts`: the engine bridge, the list of commands the UI may start (`COMMANDS`), and the queue that runs one at a time. The queue is saved in `.vx/queue.json` on every change of state; after a restart, waiting commands carry on and a command that was cut off runs again. A batch is checked whole before any of it is queued. The Mac is kept awake (`caffeinate`) while a command runs.
- `web/lib/claude.ts`: runs `claude -p` for a job with a fixed tool allowlist, resumes the job's session, writes `ui/chat.jsonl`. Before each turn it reads the job's spend (`engine/usage.py`, `ui/usage.jsonl`), refuses when the cap is reached, and passes what is left as `--max-budget-usd`. The cap is `cost_cap_usd` in `vx.toml` (default 10) or in the job's `job.yaml`; 0 means none. Sessions run in a terminal are not counted.
- `web/lib/files.ts`, `web/lib/guard.ts`: files are served only from the media root, the styles folder and the job's footage folders; requests from other sites or host names are refused. Keep both checks on every route.
- Next.js here is newer than most documentation: read `web/node_modules/next/dist/docs/` before changing routing or config.
- Check with `npx tsc --noEmit` and `npm run build` in `web/`. `VX_CLAUDE_BIN` points the chat at a stand-in script for testing: `tests/fake_claude.py`, started by the `vx-ui-standin` entry in `.claude/launch.json`.

## EDL

Schema in [engine/edl.py](engine/edl.py). Times are seconds; `in` / `out` are source positions, `at` is a timeline position. Segments play in list order. B-roll is video-only and never adds length. `dissolve: 0.5` on a segment is a cross-dissolve from the clip before it, centred on the cut; it adds no length and sound still cuts. `ramp: [[0, 1], [0.5, 0.3], [1, 1]]` on a segment is a speed ramp (position 0 to 1 along the clip, speed at each point, smooth between); the clip plays without its sound and its length is worked out exactly (`Segment.duration`). `stabilize: true` on a segment steadies a hand-held clip (its shake is measured once, then smoothed; the picture zooms in slightly). `captions.emphasis: ["ઓફર", "50%"]` makes those words bigger and in `emphasis_color` in every caption style; choose them with the user (names, prices, offers), never automatically. `captions.style: "pop"` draws animated word-by-word captions with HyperFrames (template `caption-words`), for cuts up to 120 seconds; longer cuts fall back to `highlight`. Unknown fields are rejected. `captions.translation: "en"` shows the saved translation of each spoken line instead of the spoken words; translations are stored per source file like transcripts.

## Graphics (`templates/`, `presets/`, `overlays/`)

- A template is `templates/<name>/template.json` (kind `overlay` or `video`, renderer, fields) plus `index.html`, a HyperFrames composition. `templates/_shared/vx.js` fills text, applies the preset and registers the GSAP timeline; the engine writes size, length, data and the libraries into the page (`engine/graphics.py`).
- EDL `overlays: [{id, template, at, duration, data}]` are drawn once as transparent ProRes 4444, cached by content in `cache/overlays/`, and laid over the cut before captions.
- `presets/<client>.yaml` over `presets/default.yaml` gives colours, fonts and logo. Never hard-code a client's colours in a template. The UI's Client looks page edits them through `graphics.save_preset`, which checks every value and keeps a copy of the logo in `presets/logos/`.
- An explainer (`graphics.story`) is a list of scenes `{template, data, duration, voice}`. A scene with a voice file lasts as long as the recording plus a short pause. Overlay templates used as scenes sit on the preset's background colour. Field type `lines` is a list of strings (`points` template).
- News-report look, four overlay templates used together over a speech cut: `news-sting` (full-screen "breaking news" card that wipes away, about 1.1 s at the start), `news-frame` (channel badge or the preset logo, LIVE tag, headline banner and ticker; `headlines` are lines of "seconds | tag | headline", and from `good_from` the look turns from alarm red to the preset accent), `news-list` (tick items, lines of "seconds | text") and `news-strip` (picture cards with names scrolling across the bottom). Times inside a template count from the overlay's own `at`. The banner sits at 57.5% of the height and the strip at 70.6%, above the part Instagram covers. `end-card` takes an optional `photos` grid (up to 6). `VX.ink(colour)` gives white or near-black text for a background colour; use it wherever text sits on the preset accent.
- Product ads from cut-out product photos (transparent PNG), two whole-video templates for `vx graphic`: `product-ad` (headline, hero product with specs as "value | what it is", the rest of the range in quick cuts, line-up, offer end card) and `product-parts` (one photo comes apart into sections, each shown with a name and a line, then snaps back; `parts` are lines of "name | spec | move x,y | outline points in % of the photo", marked by hand from a gridded copy of the photo; outside of the product only). Scene times are set for 15 seconds and scale with the length; text stays above 82% of the height. Both were made for the `nisha` look (Aimex tools) with a generated soundtrack and placeholder logo and offer; checked from still frames only.
- `pop-icons` (overlay): emoji or small pictures that pop in at set times over a speech cut, wobble and pop out. `items` are lines of "seconds | emoji or picture file | x,y in % of the frame | size in % of the width | seconds shown | gold" (the last part is optional and tints a grey icon gold). Times count from the overlay's own `at`; one overlay usually runs the whole cut. Emoji are drawn with the Mac's Apple Color Emoji font; for client work a supplied picture is safer. Made for the Rajkot street-interview reels (`question-and-answer/30-11-2026`), with generated sound effects placed as `music` entries with `duck: false`; checked from still frames only.
- HyperFrames and GSAP are installed in `overlays/` (`npm install` there). Telemetry is switched off on every call. Check `npx hyperframes render --help` there before changing flags; the tool changes often.
- Remotion is installed in `overlays/remotion` (`npm install` there) for templates with `"renderer": "remotion"`: the React source is `overlays/remotion/src/<name>.tsx`, registered in `Root.tsx`. It is free only for companies of 3 people or fewer (the agency confirmed 3 or fewer on 2026-11-29); at 4 or more it needs a paid licence. No licence key is passed, so it sends no usage reports. See `overlays/remotion/README.md`.

## Editing workflow

1. Read `brief.md` and the catalog (`vx files`, `vx status`). Do not open raw video.
2. Propose the plan in plain language and wait for approval.
3. Write `edl/edl.json`, run `vx validate`.
4. `vx render` (draft). Read the cut sheet and the verify report. Fix problems; at most two self-retries.
5. Show the draft. Apply feedback by editing the EDL; unchanged segments come from cache.
6. `vx render --final`, then `vx export`.

## Rules

- Read [LESSONS.md](LESSONS.md) before changing the renderer. Add a rule there whenever a render bug is found and fixed.
- Report measured results (`vx verify`), not assumptions.
- Do not add models or libraries with non-commercial licences (InsightFace models, RMBG-2.0, MatAnyone).

## Status

All nine phases are built: engine core; transcription and captions; footage log and beat cutting; audio sync, event map, multicam chapters and merged film; style learning and match report; the web UI; shorts from long recordings, other shapes, translated captions, subtitle files and cover frames; graphics from templates (sixteen templates, one of them drawn by Remotion, overlays in the EDL, whole-video graphics, client presets, a Templates page with live preview); hardening (a spending cap per job for the AI editor, a saved queue with batches and a Queue page, `vx batch`, a disk check before rendering, a clear message when the footage drive is unplugged, client looks editable in the UI, explainers from scenes). Skills: `edit-reel`, `revise-edit`, `log-footage`, `edit-highlight`, `edit-wedding-film`, `learn-style`, `clip-shorts`, `repurpose`, `make-graphic`, `make-explainer`.

Most of it is tested on synthetic material only (generated clips, system-voice speech, a click track, a noise "recorder", a generated reference reel). First real footage, on 2026-11-29: three iPhone clips of a Gujarati food reel (HEVC, 1080p HLG HDR and 4K, shot upright) went through ingest, Gujarati transcription, automatic cut, captions with emphasised words, stabilising and a draft render; that run found and fixed three transcription faults (see LESSONS.md). The same day all twelve clips of that shoot were run with the first version's edit decisions carried over (cuts and stabilising per clip, emphasised words chosen again by hand from the new transcripts; its colour gains and crop paths have no equivalent here and were left out): twelve drafts verified, and one final render from a 4K HDR original. That run found a fourth transcription fault (Whisper stopping partway through long stretches). The same footage's first-version project is `bhavin-tank/video-editor-v1`. Also that day, a news-style Instagram reel for Lagnya from five 4K HDR iPhone clips: every clip reframed so the speaker's face sits in the same place (measured with face detection), cuts trimmed to the exact start and end of speech, the news templates, the `lagnya` preset, two supplied music tracks and generated sound effects under the voice; final render verified at 33.6 s and −14.1 LUFS. The sound mix was checked by measurement only, not by ear. Not yet tested on: real room sound across microphones, a multi-camera shoot, real LUTs, cutting to the beat of real music, real reference reels, Premiere Pro import. Thresholds in `engine/shots.py`, `engine/sync.py` and `engine/style.py` are general defaults.

Deferred from the plan: naming people by face, sound-type detection (only loudness peaks exist), `beat_this` (beats use librosa), punch-in detection in style learning, a voice for explainers. Not in the UI yet: naming faces, the job-type wizard, dragging clips on the timeline (hand edits are buttons on a selected clip), changing b-roll or music by hand. Built after phase 9: speed ramps, animated captions, hand editing of a cut, camera and LUT settings, dissolves, ritual checklists, footage search across jobs (`/search`), a file and folder chooser (`web/components/Picker.tsx`, `api.browse`: home folder, connected drives and the media root only), graphics in the Premiere timeline. The UI's AI editor has only been run against a stand-in for Claude Code, not a signed-in one.

Phase 7 limits: shorts are picked by the editor from the transcript only (no local scoring of moments, no speaker detection, so framing two speakers is set by hand); a short comes from one source file; translated captions are timed per line, not per word; covers carry no title text (phase 8). Phase 8 limits: the one Remotion template (`stat-counter`) previews as a single frame in the UI, not as motion; templates were checked with system fonts only and one client logo (Lagnya), no brand font yet; search finds a shot only by its label, so unlabelled footage is found by file name alone.

Phase 9 limits: the spend figure is Claude Code's own estimate at API prices and has only been exercised with the stand-in script, not a signed-in Claude Code; only UI turns are counted. Nothing stops a `vx` command in a terminal from running beside the UI's queue. The disk check is a rough estimate. Explainers have no voice of their own (recordings are supplied), hard cuts between scenes, and no captions.

Known from real footage: transcription is slow (about 4 minutes for 46 seconds of speech in three files, because the 3 GB model is loaded for every call) and Gujarati words are often misheard, so captions always need proofreading (twelve clips, 4 minutes of footage, took 33 minutes to transcribe). A final render from 4K HDR phone footage with stabilising is very slow: 16 minutes for a 13.5-second cut, because the HDR conversion runs at full 4K and twice per clip (once to measure shake). Drafts of all twelve took 2.5 minutes.

Next: faster final renders from HDR originals, more real footage (a wedding sample), and the items listed above as deferred.
