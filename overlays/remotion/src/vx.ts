/* Shared by every Remotion template: the props the engine sends, and the client's look as CSS values.
   Mirrors templates/_shared/vx.js so both renderers read one preset. */
import type { CalculateMetadataFunction } from "remotion";
import { staticFile } from "remotion";

export type Preset = { accent?: string; text?: string; background?: string; background2?: string; font?: string; font_body?: string; logo?: string };
export type VxProps = { data: Record<string, any>; preset: Preset; width: number; height: number; duration: number; fps: number };

export const DEFAULTS: VxProps = { data: {}, preset: {}, width: 1080, height: 1920, duration: 5, fps: 30 };

/** Size and length come from the engine, not from the template. */
export const metadata: CalculateMetadataFunction<VxProps> = ({ props }) => ({
  width: props.width, height: props.height, fps: props.fps,
  durationInFrames: Math.max(1, Math.round(props.duration * props.fps)),
});

const FALLBACK = '"Avenir Next", "Kohinoor Devanagari", "Kohinoor Gujarati", "Helvetica Neue", sans-serif'; // Latin first; Indic letters fall through

export function look(p: VxProps) {
  const s = p.preset || {};
  return {
    u: Math.min(p.width, p.height) / 100, // 1u = 1% of the short side
    accent: s.accent || "#FFD400", ink: s.text || "#FFFFFF", bg: s.background || "#111418", bg2: s.background2 || s.accent || "#2A3340",
    font: (s.font ? `"${s.font}", ` : "") + FALLBACK, fontBody: (s.font_body ? `"${s.font_body}", ` : "") + FALLBACK,
    logo: s.logo ? staticFile(s.logo) : "",
    shape: p.width > p.height ? "wide" : p.width === p.height ? "square" : "tall",
  };
}
