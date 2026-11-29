# Local AI Video Editor for the agency ("vx")

## Context

You run a digital agency and want AI to edit every kind of video you deliver, on your own Mac: give raw files, a reference video and a plain-language brief, and get an edited video back. The AI should also learn editing styles from reference videos and keep them as reusable skills.

Decisions so far:
- **Brain:** Claude Code. Footage, FFmpeg, Whisper and rendering stay on the Mac; only transcripts and small sampled frames go to Claude.
- **Languages:** Hindi / Hinglish, Gujarati, English.
- **Output:** finished MP4 plus an editable timeline for **Premiere Pro**.
- **Storage:** raw footage on an external SSD.
- **Weddings:** multiple cameras, separate audio recorder, drone / gimbal / phone clips, log colour profiles.

This Mac: M1 Pro, 16 GB RAM, 31 GB free internal disk, Node 24, Python 3.12, uv, Claude Code 2.1. FFmpeg 9.0.2 already has every filter needed (stabilise, HDR tone-map, LUT, denoise, loudness, hardware encode). Missing: Whisper model, Premiere Pro (not on this Mac), external SSD (not attached now). The project folder is empty.

### Remotion or HyperFrames?

**Recommendation: HyperFrames**, with the graphics layer kept swappable.

| | HyperFrames | Remotion |
|---|---|---|
| Cost | Free at any company size (Apache-2.0) | Free up to 3 people; then about $25 per seat per month, $100 minimum |
| How graphics are written | HTML / CSS, about 450 ready blocks | React components |
| Rendering | Headless Chrome + FFmpeg | Same |
| Transparent overlay export | Yes (ProRes 4444) | Yes |
| Maturity | Newer, very active (92k stars, HeyGen) | About 5 years, large example base |
| Watch out | Usage telemetry is on by default (we switch it off); paid cloud features are advertised | Licence audit once you pass 3 people |

**Both are supported through one adapter.** Every graphic is a template that names its renderer. All renderers take the same input (a JSON file with words, timings, text and the client's brand preset) and return the same output (a transparent ProRes layer that FFmpeg lays over the cut footage).

| Job | Renderer |
|---|---|
| Reel captions, titles, lower-thirds, logo stings, festival and invitation templates | HyperFrames (default) |
| Plain captions on long films | FFmpeg libass (fastest) |
| Templates needing a live preview form in the UI, data-driven templates, bought or found Remotion templates | Remotion |

- Licence rule: Remotion is free only while the company is 3 people or fewer. At 4 or more, any Remotion use needs the paid licence, so HyperFrames then does everything unless a template justifies $100 a month.
- Fonts, colours and logos live in one shared client preset that both renderers read, so templates are not styled twice.
- Build order: HyperFrames adapter in phase 2, Remotion adapter in phase 8.

### What is realistic

- The AI never "watches" video. Scripts turn footage into text and images it can read; the AI writes an edit decision list (EDL); FFmpeg renders; the AI checks its own result.
- Reels and short promos: close to final after one or two revision rounds.
- Wedding highlights: a strong first cut that an editor polishes.
- Long wedding films: an **assembly cut** (footage culled, synced, ordered, trimmed into chapters) opened in Premiere for finishing. No tool, paid or free, delivers a client-ready 60-minute wedding film automatically. I found no independent editor reports of time saved, only vendor claims.
- Hinglish and Gujarati captions always need proofreading.

## Every job type the system covers

| Family | Jobs | AI delivers |
|---|---|---|
| **Speech-led** | Talking-head reels, testimonial and UGC ads, YouTube videos, podcast / interview multicam | Near-final video |
| **Long to short** | Podcast, webinar or speech cut into many reels | Ranked clips, near-final |
| **Music-led** | Wedding teaser and highlight, pre-wedding film, event after-movie, product / food / fashion / property montage | Strong first cut |
| **Long-form** | Full wedding film (20–90 min), ceremony multicam cut, event documentation | Assembly cut + Premiere timeline |
| **Graphics-led** | Wedding invitation, save-the-date, festival greetings, quote reels, photo slideshow, product promo from photos, logo sting, lower-thirds, explainer films | Final video from templates |
| **Repurpose** | 9:16 / 1:1 / 4:5 / 16:9 versions, caption translation between Hindi, Gujarati and English, hook variants, cover frames, post caption and hashtags | Final files |
| **Utilities** | Footage library search, multicam sync, audio clean-up, stabilise, log and HDR conversion, voiceover | Processed files |

All families share one engine. Each job type is a **recipe**: a skill file that says which engine steps to run and what the AI must decide.

## Architecture

```
footage ─► INGEST ─► SYNC ─► LOG (catalog) ─► PACK ─► AI plan ─► you approve ─► edl.json
                                                                                   │
  MP4 + Premiere timeline ◄─ FINAL ◄─ your notes ◄─ AI REVIEW (max 2 retries) ◄─ DRAFT ◄─ TRIM REFINE
```

- `edl.json` is the single source of truth. Renderer, Premiere export and UI all read it.
- A per-project **catalog** (SQLite) stores everything known about each clip, so highlight, teaser, reels and the long film all reuse one analysis.
- Analysis and drafts use small proxies; only the final render touches the originals.

### Analyse once, reuse every time

Raw footage is reviewed a single time. Every finding is saved, and no later edit, revision or new deliverable repeats the work.

- **What is saved per file:** technical details, proxy, sync offset, transcript, shot boundaries, quality scores, faces and named people, audio events, contact sheets, and Claude's labels and descriptions (ritual, people, shot type, emotion).
- **Where:** `catalog.db` plus a `cache/` folder on the SSD, next to the footage, so it travels with the drive and survives new sessions.
- **How a file is recognised:** by a fingerprint of its content (size, date and a hash of parts of the file), not its name. Renaming or moving a clip does not trigger re-analysis.
- **When work is redone:** only if the file itself changes, or you ask with `vx log --force`. Adding new clips to a folder analyses only the new ones.
- **Each step is cached separately.** If we later improve face grouping, only that step reruns; transcripts and scores stay.
- **Claude reads the saved catalog as text.** Images are sent to Claude once, during logging. Later edits (highlight, teaser, reels, revisions) work from the saved descriptions and only look at a few frames when checking a specific cut. This keeps cost and time low.
- **Client library.** A client's catalogs can be searched together, so old footage is reusable in new jobs.
- `vx status <job>` shows what is already analysed and what is pending.
- **Learned styles and lessons** are saved the same way (`styles/`, `LESSONS.md`), so reference videos are also studied once.

### Engine steps (Python package `engine/`, CLI `vx`)

| Step | What it does | Tool |
|---|---|---|
| `doctor` | Checks tools, models, fonts, disk, memory | own script |
| `ingest` | Inventory, per-camera grouping, 540p proxies on the SSD (about 9 GB per 10 hours) | ffprobe, FFmpeg hardware encode |
| `normalise` | Log to Rec.709 by per-camera LUT, iPhone HDR to SDR, variable to constant frame rate, rotation | FFmpeg `lut3d`, `libplacebo`, `zscale` |
| `sync` | Aligns cameras and the audio recorder by sound; measures and corrects drift; fixes wrong camera clocks | scipy cross-correlation, BBC audio-offset-finder as check |
| `transcribe` | Word-timed transcript, cached per file | whisper.cpp large-v3 + Silero VAD |
| `scenes` | Shot boundaries | PySceneDetect 0.7 |
| `score` | Blur, shake, exposure, frozen or black frames, camera repositioning, near-duplicates | FFmpeg `blurdetect` / `signalstats` / `freezedetect` / `vidstabdetect`, Apple Vision feature prints |
| `faces` | Face quality per shot; groups faces so you name bride, groom and family once | Apple Vision, OpenCV YuNet + SFace (Apache-2.0) |
| `audio-events` | Applause, cheering, laughter, music vs speech | YAMNet (Apache-2.0) |
| `beats` | Beats, downbeats, energy curve of the song | beat_this + librosa |
| `pack` | Transcript pack, contact sheets, timeline images for the AI | own script |
| `refine` | Close-up frames and waveform around each cut | own script |
| `render` | EDL to video: cuts, reframe, speed, LUT, stabilise, audio mix | FFmpeg |
| `overlays` | Captions, titles, lower-thirds, templates, through one renderer adapter | HyperFrames, Remotion, libass |
| `audio` | Voice denoise, music ducking, loudness to -14 LUFS, synthesised whoosh / impact | DeepFilterNet 3, FFmpeg |
| `verify` | Frames at each cut, duration, loudness, black or silent gaps | FFmpeg |
| `export` | Premiere timeline: OTIO (Premiere 26+) and FCP7 XML fallback, stacked camera tracks, chapter markers | OpenTimelineIO |
| `style` | Measures a reference video; style match report | own script |

## The long wedding film pipeline

For 3–10 hours of footage, 200–800 clips, several cameras and days.

1. **Ingest.** You fill `cameras.yaml` once per shoot (which folder is which camera, its log profile and LUT). Proxies are written to the SSD.
2. **Sync.** Every clip gets a true position on one master clock from its audio. The recorder becomes the master sound for ceremonies.
3. **Cull.** Out-of-focus, shaky, lens-cap, repositioning and duplicate shots are rejected locally. Rejects are never sent to Claude, which keeps cost and private footage down.
4. **Log.** Surviving shots get contact sheets; Claude labels each (ritual, people, shot type, emotion) in batches. Results go in the catalog.
5. **Event map.** Clips are grouped by time into events; Claude names them (haldi, mehndi, sangeet, baraat, varmala, pheras, vidaai, reception). **You confirm or correct the map.**
6. **Story plan.** Chapter list with target minutes, plus must-keep moments from an editable ritual checklist (`rituals/gujarati.yaml`, `rituals/north-indian.yaml`). **You approve.**
7. **Assemble per chapter.** One AI pass per chapter, seeing only that chapter's log, so the size of the wedding never overflows what the AI can hold. It chooses camera angles, keeps mantras, dhol and speeches as natural sound, and places music beds.
8. **Draft.** Each chapter renders at 540p from proxies; the AI reviews it; you leave notes per chapter.
9. **Final.** Chapters render from the originals one at a time at final quality, then join without re-encoding. A crashed render resumes at the failed chapter. This avoids huge intermediate files.
10. **Hand-off.** Premiere timeline with one track per camera, recorder audio on its own track, chapter markers and AI notes, linked to the original files.
11. **Derivatives.** Highlight, teaser and reels are cut from the same catalog without re-analysing.

## How you use it

Each job has a `brief.md` in plain language:

> Riya & Arjun wedding, footage on /Volumes/SSD/riya-arjun. Make a 45-minute film, a 4-minute highlight in "cinematic-wedding" style on song.mp3, and three 30-second reels. Gujarati captions only for the vows.

Run a skill in Claude Code (`/edit-wedding-film projects/riya-arjun`) or press **Generate** in the UI. Revisions are plain language too: "the baraat chapter is too long, cut it to 3 minutes and start on the drone shot".

### Skills (`.claude/skills/`)

| Skill | Job |
|---|---|
| `log-footage` | Ingest, sync, cull and catalog any footage folder |
| `edit-reel` | Speech-led reels and ads |
| `clip-shorts` | Long recording into ranked short clips |
| `edit-highlight` | Music-led cuts: wedding highlight, teaser, event and product montages |
| `edit-wedding-film` | The long-film pipeline above |
| `make-graphic` | Template videos: invitation, festival greeting, quote, slideshow, promo |
| `repurpose` | Aspect ratios, translations, hook variants, cover frames, post text |
| `learn-style` | Reference video into a saved style |
| `revise-edit` | Applies your feedback to an existing EDL and re-renders only what changed |

**Style learning.** `vx style` measures the reference: cut lengths, share of cuts on the beat, jump cuts and punch-ins, transitions (read from consecutive frames), aspect ratio, colour, speed ramps, loudness. Claude reads sampled frames for caption design, framing and structure (for example hook 3 s, problem 5 s, solution 10 s, proof 7 s, call to action 5 s). The result is `styles/<name>/style.json` plus notes, used by name in any brief. After rendering, a match report compares our numbers with the reference's.

### UI (Next.js, runs on `localhost`)

1. **Projects**: by client; new-job wizard with one card per job type.
2. **Job**: steps with live log, approval gates, draft player, timeline view of the EDL, review scores, revision box, caption proofreading table, downloads.
3. **Footage library**: search the catalog ("bride's father, smiling"), event map editor, name-the-faces screen.
4. **Styles and templates**: learned styles, graphic templates with a fill-in form.
5. **Settings**: media root, cameras and LUTs, client presets (fonts, logo, colours), export presets.

The UI runs the same `vx` commands and skills, so everything also works from the terminal. It starts Claude Code with your own login on this Mac; if several staff share one machine or server later, it switches to an API key (Anthropic's rule for shared tools).

## Borrowed from reference projects

All are MIT or Apache-2.0. We write our own code and borrow methods.

| Project | Verdict | What we take |
|---|---|---|
| `poseljacob/agentic-video-editor` (520 stars, two days of commits in April 2026) | Design only | Reviewer scores with timestamped fixes and capped retries, trim-refiner pass, style as segment structure, A-roll / B-roll folders, approval gate, lessons file, editor-style UI layout. Not its Gemini upload |
| `Moh4696/cinematic-skill` (1.1k stars, one-day repo) | Ideas + optional add-on | Effects timed to the spoken word, 30-second draft before full render, self-review checklist, sound finishing recipe, story shapes. Not a footage editor |
| `browser-use/video-use` (31.7k stars) | Main model | Captions last, cut segments separately then join, 30 ms audio fades, never cut inside a word, padded cut edges, cached transcripts, per-job memory file |
| `heygen-com/hyperframes` (92k stars) | Graphics renderer | Reference-analysis method, block catalog |
| `mutonby/openshorts`, ClipsAI | Method only | Scoring 20–60 s windows for hook, completeness and payoff |

## Folder layout

```
video-editor/
  CLAUDE.md  LESSONS.md
  engine/            Python package, one module per step above
  overlays/          HyperFrames compositions: captions, titles, templates
  .claude/skills/    the nine skills
  styles/  templates/  rituals/  presets/
  web/               Next.js UI
/Volumes/<SSD>/vx/<client>/<job>/   brief.md, cameras.yaml, catalog.db, proxies/, edl/, renders/
```

## Roadmap

| Phase | Delivers | Usable result |
|---|---|---|
| 0. Setup | git, uv project, dependencies, Whisper model, `vx doctor` | Machine ready |
| 1. Engine core | ingest, normalise, EDL schema, render, verify, Premiere export | A hand-written EDL renders and opens in Premiere |
| 2. Speech reels | transcribe, pack, Indic captions, `edit-reel`, `revise-edit` | First client reels |
| 3. Catalog and highlights | score, faces, audio events, beats, `log-footage`, `edit-highlight` | Wedding highlight and teaser |
| 4. Long wedding film | sync, event map, chapters, multicam, chunked render, `edit-wedding-film` | Assembly cut in Premiere |
| 5. Style learning | `vx style`, `learn-style`, match report | Styles from your references |
| 6. UI | Next.js app | Staff use it without the terminal |
| 7. Shorts and repurpose | `clip-shorts`, `repurpose`, translation | Podcast clips, multi-format delivery |
| 8. Graphics | `make-graphic`, template library, Remotion adapter with live preview | Invitations, festival posts, promos |
| 9. Hardening | Client presets, batch queue, cost cap per job, optional explainer add-on | Daily agency use |

Each phase ends with something you can use on real work.

## Constraints and risks

- **Disk.** Everything heavy lives on the SSD. Proxies are small; final chapters are written directly in the delivery codec.
- **RAM.** Whisper, analysis and rendering run one at a time. H.264 10-bit 4:2:2 camera files decode slowly on this Mac; proxies hide that until the final render.
- **Speed.** A 90-minute 4K final render is roughly an hour on an M1 Pro by one published benchmark; I have not measured it here.
- **Audio drift** over long recorder files is corrected by our own code; no library handles it well.
- **Premiere import** can lose speed ramps and sometimes needs relinking. Phase 1 tests this with a 10-clip sample before anything depends on it.
- **Licence traps avoided:** InsightFace models, RMBG-2.0 and MatAnyone are non-commercial, so they are not used.
- **Music.** Instagram business accounts cannot use the main licensed music library. Use licensed tracks per client or Meta Sound Collection; do not burn Bollywood songs into client reels.
- **Privacy.** Sampled frames of guests are sent to Claude. Culling locally first limits this; a per-job cap limits cost.
- **Voice cloning** is left out; voiceover uses stock voices (Indic Parler-TTS, Apache-2.0).

## Verification

- pytest for EDL validation, FFmpeg command building, sync offsets (synthetic shifted audio), Premiere export.
- Reel: one raw talking clip through `/edit-reel`; check 9:16, caption sync in Hindi and Gujarati, loudness, frames at each cut.
- Highlight: about 20 wedding clips and a song through `/edit-highlight`; check cuts land on beats and no rejected shot is used.
- Long film: a two-camera, 20-minute ceremony sample with recorder audio through `/edit-wedding-film`; check sync by clap or dhol hits, chapter order, resumed render after a forced stop.
- Open the exported timeline in Premiere Pro; confirm clips are linked, tracks are stacked per camera and cuts match the MP4.
- UI: run a job in the browser, approve a gate, submit a revision, confirm the draft updates.

**Needed from you:** the external SSD attached, one raw reel clip, a small multi-camera wedding sample with recorder audio and a song, the LUTs for your cameras, one or two reference videos, and access to a Mac with Premiere Pro for the import test.
