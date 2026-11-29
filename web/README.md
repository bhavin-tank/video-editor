# vx web UI

A local screen for the vx engine. Start it from the repo root:

```bash
uv run vx ui
```

Then open http://localhost:3210. It only answers on this Mac.

- **Projects**: jobs by client; create a job from a footage folder and a brief.
- **Job**: brief and footage preparation, the AI editor chat with the draft player and timeline, the shots found in the footage, caption proofreading, and files to deliver.
- **Styles**: measure a reference video and see saved styles.
- **Settings**: where jobs live and what this Mac has installed.

The AI editor uses Claude Code with your own sign-in. If it says it is not signed in, run `claude` in Terminal and type `/login` once.

How it is built is described in the "Web UI" section of `../CLAUDE.md`.
