# vx: local AI video editor

Claude Code is the editor. Scripts turn footage into text and images it can read; it writes an edit decision list; FFmpeg renders it; the result is measured before it is shown. Footage, analysis and rendering stay on the Mac.

How it works, every command and the current limits are in [CLAUDE.md](CLAUDE.md). The original plan is in [docs/PLAN.md](docs/PLAN.md). Rules learned from render bugs are in [LESSONS.md](LESSONS.md).

## Set up on a Mac

Needs an Apple Silicon Mac (built and tested with 16 GB of memory), [Homebrew](https://brew.sh), Google Chrome, and Claude Code signed in once (`claude`, then `/login`). It does not run on Windows or Linux.

```bash
git clone git@github.com:bhavin-tank/video-editor.git
cd video-editor
./setup.sh
```

`setup.sh` installs the tools (uv, Node, FFmpeg, whisper.cpp), the Python and Node packages, and checks the machine with `vx doctor`. It can be run again at any time.

The two speech models (3.1 GB) are not in the repository. Copy `~/.cache/vx/models/` from a Mac that has them, or download them with `./setup.sh --models`.

Then set `media_root` in `vx.toml` to the footage drive and start the UI:

```bash
uv run vx ui
```

## What does not come with a clone

- **Jobs and footage** live under the media root, usually on the SSD. Plug the SSD into the other Mac; it must have the same name there, because jobs remember footage by full path.
- **Brand fonts** used in client looks must be installed on each Mac.
- **Remotion** (one template uses it) is free only while the company is 3 people or fewer.

## Checks

```bash
uv run pytest
```

Tests generate their own footage and need FFmpeg. For the UI: `npx tsc --noEmit` and `npm run build` in `web/`.
