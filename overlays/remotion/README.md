# Remotion templates

vx draws graphics with HyperFrames by default. A template whose `template.json` says `"renderer": "remotion"` is drawn by Remotion (React) from this folder instead.

**Licence.** Remotion is free only for individuals and companies of 3 people or fewer; total headcount counts, not the number of people using it. At 4 or more, buy a company licence before any client work (https://remotion.pro/license) or move the template to HyperFrames. The agency confirmed 3 or fewer on 2026-11-29.

## Set up

```bash
npm install
```

Installs Remotion 4.0.547 and React here (about 950 MB with the browser Remotion downloads on its first render). `vx doctor` shows whether it is installed.

## How a template is wired

1. `templates/<name>/template.json`: title, `"renderer": "remotion"`, kind, default length and the fields. Same as any other template.
2. `src/<name>.tsx`: the React component. Register it in `src/Root.tsx` under the same name.
3. The engine passes `{ data, preset, width, height, duration, fps, alpha }` as props. Size and length come from the props (`metadata` in `src/vx.ts`); `look(props)` gives the client's colours, fonts and logo, the same values HyperFrames templates get.
4. When `alpha` is true the background must stay transparent; the engine asks for ProRes 4444.
5. Picture fields and the preset's logo arrive as names in the public folder: load them with `staticFile(name)`.

The engine runs `node node_modules/@remotion/cli/remotion-cli.js render src/index.ts <name> out --props=<file> --public-dir=<dir>`. No licence key is passed, so no usage reports are sent. Check `render --help` here before changing flags.

In the UI's Templates page a Remotion template shows one drawn frame, not the motion.

Try the Studio (a live editor for these components) with `npx remotion studio src/index.ts`.
