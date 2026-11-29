"use client";
import { useEffect, useMemo, useState } from "react";
import { Picker } from "@/components/Picker";
import { send, useApi, vx } from "@/lib/client";

type Look = Record<string, string>;
type Preset = { name: string; values: Look; look: Look };
type Library = { presets: Preset[]; keys: string[]; clients: string[]; folder: string };
type TemplateList = { templates: { name: string; title: string }[] };

const COLOURS = [
  { id: "accent", label: "Highlight colour", hint: "Rules, buttons, small text" },
  { id: "text", label: "Text colour", hint: "Main text" },
  { id: "background", label: "Background", hint: "Full-screen graphics" },
  { id: "background2", label: "Second background", hint: "Gradients" },
];
const HEX = /^#[0-9A-Fa-f]{6}$/;

/** One look per client: colours, fonts and logo, read by every template. The client's folder name picks its look. */
export default function PresetsPage() {
  const { data: lib, error, reload } = useApi<Library>(vx("presets"));
  const { data: templates } = useApi<TemplateList>(vx("templates"));
  const [name, setName] = useState("default");
  const [edits, setEdits] = useState<Record<string, Look>>({});
  const [newName, setNewName] = useState("");
  const [sample, setSample] = useState("festival-greeting");
  const [preview, setPreview] = useState<{ html: string } | null>(null);
  const [state, setState] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);

  const saved = lib?.presets.find((p) => p.name === name);
  const fallback = lib?.presets.find((p) => p.name === "default")?.look || {};
  const values = useMemo(() => ({ ...(saved?.values || {}), ...(edits[name] || {}) }), [saved, edits, name]);
  const dirty = !!edits[name] && Object.keys(edits[name]).length > 0;
  const change = (id: string, v: string) => { setEdits((e) => ({ ...e, [name]: { ...e[name], [id]: v } })); setState(null); };
  const without = (lib?.clients || []).filter((c) => !lib!.presets.some((p) => p.name === c));
  const key = JSON.stringify([name, values, sample]);

  useEffect(() => {
    if (!lib) return;
    const timer = setTimeout(async () => { // wait for typing to pause before drawing again
      try {
        const look = Object.fromEntries(Object.entries(values).filter(([k, v]) => !COLOURS.some((c) => c.id === k) || HEX.test(v)));
        setPreview(await send("/api/vx", { action: "template-preview", name: sample, data: {}, shape: "9:16", look }));
      } catch {
        // a value still being typed; the last good preview stays
      }
    }, 400);
    return () => clearTimeout(timer);
  }, [key, !!lib]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    try {
      const got = await send<{ warnings: string[] }>("/api/vx", { action: "save-preset", name, values });
      setEdits((e) => ({ ...e, [name]: {} }));
      setState({ tone: got.warnings.length ? "bad" : "ok", text: got.warnings.join(" ") || "Saved. New renders use this look; graphics already drawn are kept as they are." });
      reload();
    } catch (e) {
      setState({ tone: "bad", text: e instanceof Error ? e.message : String(e) });
    }
  }

  function create(wanted: string) {
    const clean = wanted.trim();
    if (!clean) return;
    if (!/^[\w .-]+$/.test(clean)) return setState({ tone: "bad", text: "Use letters, numbers, spaces, dots and dashes only." });
    setName(clean);
    setEdits((e) => ({ ...e, [clean]: e[clean] || { accent: fallback.accent || "#FFD400" } }));
    setNewName("");
    setState(null);
  }

  if (error) return <p className="m-8 card p-5 text-bad">{error}</p>;
  if (!lib) return <p className="p-8 text-dim">Loading…</p>;
  const names = [...lib.presets.map((p) => p.name), ...(lib.presets.some((p) => p.name === name) ? [] : [name])];

  return (
    <div className="space-y-5 p-8">
      <header>
        <h1 className="text-xl font-semibold">Client looks</h1>
        <p className="mt-1 max-w-2xl text-[13px] text-dim">
          Colours, fonts and logo for each client. Every template reads them, so a client&apos;s graphics always match. A job uses the look named like its client folder;
          anything a client&apos;s look leaves empty comes from <span className="text-text">default</span>.
        </p>
      </header>
      <div className="flex flex-wrap items-center gap-2">
        {names.map((n) => (
          <button key={n} className={`btn ${n === name ? "btn-primary" : ""}`} onClick={() => { setName(n); setState(null); }}>{n}{edits[n] && Object.keys(edits[n]).length ? " •" : ""}</button>
        ))}
        <form className="ml-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); create(newName); }}>
          <input className="field w-44" placeholder="New client name" value={newName} onChange={(e) => setNewName(e.target.value)} />
          <button className="btn" disabled={!newName.trim()}>Add</button>
        </form>
      </div>
      {without.length > 0 && (
        <p className="text-xs text-dim">
          Clients using the default look:{" "}
          {without.map((c) => <button key={c} className="mr-2 underline hover:text-text" onClick={() => create(c)}>{c}</button>)}
        </p>
      )}
      <div className="grid gap-5 lg:grid-cols-[minmax(20rem,26rem)_1fr]">
        <section className="card space-y-4 p-5">
          <h2 className="h2">{name}{!saved && <span className="ml-2 text-xs font-normal text-dim">not saved yet</span>}</h2>
          {COLOURS.map((c) => {
            const shown = values[c.id] || "";
            const inherited = fallback[c.id] || "#000000";
            return (
              <label key={c.id} className="block">
                <span className="label">{c.label} <span className="font-normal text-dim">· {c.hint}</span></span>
                <span className="flex items-center gap-2">
                  <input type="color" className="h-9 w-12 shrink-0 cursor-pointer rounded border border-line bg-ink" value={HEX.test(shown) ? shown : inherited} onChange={(e) => change(c.id, e.target.value.toUpperCase())} />
                  <input className="field font-mono" value={shown} placeholder={name === "default" ? "#RRGGBB" : `${inherited} (from default)`} onChange={(e) => change(c.id, e.target.value.trim())} />
                </span>
              </label>
            );
          })}
          <label className="block"><span className="label">Headline font</span>
            <input className="field" value={values.font || ""} placeholder={fallback.font || "Name as shown in Font Book, e.g. Avenir Next"} onChange={(e) => change("font", e.target.value)} />
          </label>
          <label className="block"><span className="label">Font for smaller lines</span>
            <input className="field" value={values.font_body || ""} placeholder={fallback.font_body || "Leave empty to use the standard font"} onChange={(e) => change("font_body", e.target.value)} />
          </label>
          <label className="block"><span className="label">Logo</span>
            <span className="flex gap-2">
              <input className="field font-mono text-xs" value={values.logo || ""} placeholder="A PNG with a see-through background" onChange={(e) => change("logo", e.target.value)} />
              <Picker kind="image" onPick={(p) => change("logo", p)} />
            </span>
            <span className="mt-1 block text-xs text-dim">A copy is kept in {lib.folder}/logos, so the look still works when the client&apos;s drive is not connected.</span>
          </label>
          <div className="flex items-center gap-3 border-t border-line pt-4">
            <button className="btn btn-primary" disabled={!dirty && !!saved} onClick={save}>Save look</button>
            {dirty && saved && <button className="btn" onClick={() => setEdits((e) => ({ ...e, [name]: {} }))}>Undo changes</button>}
          </div>
          {state && <p className={`text-[13px] ${state.tone === "ok" ? "text-good" : "text-bad"}`}>{state.text}</p>}
        </section>
        <section className="space-y-3">
          <div className="flex items-center gap-3 text-[13px]">
            <span className="text-dim">Shown on</span>
            <select className="field w-56" value={sample} onChange={(e) => setSample(e.target.value)}>
              {(templates?.templates || []).map((t) => <option key={t.name} value={t.name}>{t.title}</option>)}
            </select>
          </div>
          <div className="card flex justify-center bg-black p-3">
            {preview && <iframe key={key} title="Preview" sandbox="allow-scripts" srcDoc={preview.html} className="max-h-[70vh] w-auto max-w-full border-0" style={{ aspectRatio: "9 / 16", height: "70vh" }} />}
          </div>
          <p className="text-xs text-dim">The preview uses the template&apos;s sample text and shows your changes before you save them.</p>
        </section>
      </div>
    </div>
  );
}
