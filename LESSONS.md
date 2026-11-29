# Rendering lessons

Rules that prevent silent failures. Each one exists because breaking it produced a wrong video somewhere. Add to this file whenever a render bug is found and fixed.

## Cutting

- Cut each segment on its own, then join with `-c copy`. Never build one giant filter graph for the whole edit.
- Segment intermediates use PCM audio in `.mov`. AAC adds padding at every join and drifts out of sync.
- Snap every segment to a whole number of output frames, and pad video (`tpad`) and audio (`apad`) before trimming with `-t`, so audio and video are exactly equal length.
- Put a 30 ms audio fade at both ends of every segment, or cuts click.
- Never cut inside a word. Snap cut points to word boundaries and pad each edge by 30–200 ms.

## Dissolves

- A dissolve must not change the length of the cut. It is drawn as its own short clip and laid over the cut point like b-roll, centred on the cut, so captions, music and beat timing stay where they are.
- Each side of a dissolve plays past its cut point for half the dissolve. Where the source has nothing there (a clip that starts on the file's first frame), hold the edge frame; starting the clip later instead makes the picture jump when the dissolve ends.
- Check a dissolve by measuring the whole ramp frame by frame against a hard-cut render. Sampling single frames after a seek gave misleading numbers.

## Speed ramps

- A ramped clip's length is the sum of source time divided by speed. For a straight-line change of speed that sum is a logarithm; work it out exactly and use the same pieces for the length and for the picture's timing, or sound and later clips drift.
- A dissolve next to a ramped clip uses the speed the clip has at the cut, not the ramp.

## Stabilising

- Measure a clip's shake on the same frames the stabiliser will later read: same file, same start, same colour filters before it. It runs before any change of speed, size or framing.
- Put `format=yuv420p` before the stabiliser. On 10-bit HDR phone footage, the stabiliser followed by a colour filter crashed FFmpeg (found in the first version of this project).

## Overlays

- B-roll and graphics overlays need `setpts=PTS-STARTPTS+<start>/TB` and `overlay=eof_action=pass`. Without the shift the overlay plays before its window opens and shows a frozen last frame.
- B-roll never adds to the timeline length. Only main-track segments count toward duration.
- Captions go last in the filter chain, after every overlay, or overlays hide them.
- Caption times are on the output timeline: `word.start - segment.in + segment.start`.

## Colour

- Proxies and the final render must use the same colour filters, or the draft will not match the final. A proxy records the LUT it was made with and is remade when the camera's LUT changes.
- HDR sources (HLG, PQ) are tone-mapped to SDR before anything else. Log sources get their camera LUT. Never both.

## Audio

- Measure loudness, then normalise with the measured values (two-pass). Single-pass `loudnorm` pumps.
- Skip normalising when the mix is silent.
- Music ducks under the main track by sidechain; if you can follow the melody under speech, it is too loud.

## Transcription

- Never transcribe a whole file in one Whisper pass. It skipped a repeated take and placed later words seconds away from where they were spoken. Split at real silences (voice-activity model) and transcribe each spoken stretch on its own, then offset the times.
- Whisper's word times inside a stretch touch each other, so a gap between words is not proof of silence. Only gaps between stretches are real.
- Set the job language (`language: hi` in `job.yaml`) when known; auto-detect is decided per stretch and can flip on short ones. A language given to `vx transcribe -l` is saved as the job's language: left unsaved, the pack and the captions looked for a transcript in another language and found none.
- Whisper can fail on a clean stretch for no visible reason. On real, noisy footage a 9-second Gujarati sentence came back as one made-up word ("Scientрет.com"), and came back complete when the stretch started 20 ms earlier or later. A stretch with far fewer words than its length allows (under 0.6 a second) is tried again from a shifted start, and reported if it is still wrong.
- Whisper sometimes ends a stretch by writing the start of the next sentence, every word stamped at the stretch's last instant. Three or more words at one instant, and any word timed after its stretch ends, are dropped; the next stretch has them properly.
- Whisper can write Gujarati speech in Devanagari letters. The two scripts sit in the same order in Unicode, so the letters are moved across when the transcript's language is Gujarati; the saved transcript keeps what the model wrote. (With whisper.cpp large-v3 and `-l gu` the three test clips came out in Gujarati script already.)
- Whisper can stop writing partway through a long stretch. Gujarati fills its limit of text per pass in about 8 seconds of speech: three of twelve real clips lost 8 to 20 seconds of words, the last word cut short with its end stretched to the end of the stretch (so measure a gap from a word's start, not its end). The voice model splits stretches at pauses of 0.3 s, so 2 seconds without a word inside one means Whisper stopped: the rest is heard again from the word it stopped at, as often as needed.
- Compare a new transcript with the number of words the speech length suggests before trusting it. A count of 4 words for 20 seconds was the only sign that anything was wrong.

## Text in Indic scripts

- Never split Devanagari or Gujarati text inside a word when styling captions; it breaks conjuncts. Highlight whole words only.

## Cutting to music

- Compute every cut as the beat time rounded to a frame, and each shot's length as the difference between two rounded cuts. Rounding each shot's length on its own drifts off the beat within seconds.
- Never extend a pick outside its usable shot range to fill a slot; the footage beyond it was rejected. Move the start or slow the shot instead.
- Store raw measurements, decide thresholds later. Changing what counts as blurry must not require measuring footage again.
- Apple Vision request handlers take `None` for options from Python; an empty dict raises.

## Sync and multicam

- Match sound in two steps: the pattern of loudness rises first (works across different microphones), then the raw waveform in a short window for sample accuracy.
- Measure long clips at both ends; the difference is clock drift. Convert clock time to clip time with the drift, per cut, never with one fixed offset.
- A multicam cut's video is muted and its sound comes from the recorder as a `main` track. Mixing camera sound with recorder sound of the same moment causes echo.
- Compute multicam cut lengths from rounded clock times, the same way as beat cuts, so sound and picture stay aligned over a long chapter.
- Chapters are joined as one EDL and rendered through the segment cache. Do not join separately encoded chapter files with AAC audio.

## Style learning

- Detect cuts on colour frames, not grey. Two shots of equal brightness and different colour show no change in grey.
- A hard cut is a one-frame spike; a dissolve is raised change over several frames between two calm stretches. Camera movement also raises change, so gradual transitions on handheld references are less certain than hard cuts.
- Measuring a style again must keep the hand-written `look` section.

## Shorts and translated captions

- A picked span's padding must stop at the neighbouring word the pick left out. Whisper's word times touch, so a fixed pad plays the tail of the previous word.
- Build file names from plain Latin letters only. Indic vowel signs are not "word characters" to a regular expression, so a Hindi title was broken into single letters.
- A translation has no word timings. Time each translated line over the span its source words take in the cut, and show a line that a cut splits only where most of it was kept, or it appears twice.

## Graphics

- Graphics overlays follow the b-roll rule (`setpts` shift, `eof_action=pass`) and go before captions.
- Draw an overlay once at full size and scale it for the draft; drawing per draft size doubles the slowest step.
- Text that shrinks to fit must allow for Indic fonts drawing taller than their line box. A strict height check shrank every title to its minimum size.
- The page must not depend on the network or the clock: libraries are written into the page, and "random" decoration uses fixed positions, so the same input always gives the same frames.
- A frame grabbed right after a seek can compare against a picture that is not decoded yet. When measuring a difference between two videos, read a few frames and take the settled value.
- In a HyperFrames page, a change that happens in an instant (`set`) placed exactly at the start of the timeline was not applied: the first caption word never got its highlight. Write instant changes as very short moves that start just after zero.
- Remotion's browser loads pages over a local web address, so it cannot open a file path. Copy pictures into a folder passed as `--public-dir` and load them with `staticFile()`.
- A Remotion template's cache key must cover `overlays/remotion/src`, not only the template folder: its picture is defined there.

## Running unattended

- Anything that queues work must write its state to disk on every change, and write it to a temporary file first, then rename. A queue held only in memory is lost with the window.
- A command cut off by a restart is run again, not marked failed: every engine step keeps what it finished, so running it again continues the work. Stop any leftover process from the old server first, or two renders run at once.
- In a batch, one bad edit must not stop the others. Catch per item, carry on, and list every result at the end with a failing exit code if any failed.
- Check free disk space before a render, not after it fails: a full disk half-way leaves broken cache files.
- A drive that is not connected must be named in the message. An empty job list looks like lost work.
- A spending cap has to be enforced twice: refuse to start when it is reached, and hand the remainder to the tool as its own budget so one long turn cannot pass it.

## Setting up a machine

- In a shell script with `pipefail`, never pipe a long listing into `grep -q`: grep stops at the first match, the listing command is cut off and its failure becomes the result, so a filter that exists is reported missing. Save the listing to a variable and search that.

## Caching

- Identify files by content fingerprint, not by name or path.
- A step reruns only when the file changes or the step's version number is raised. Raise the version when a step's output format or quality changes.
