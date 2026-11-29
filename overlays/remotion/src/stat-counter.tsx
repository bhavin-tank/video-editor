import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { look, type VxProps } from "./vx";

/** A number that counts up to its value, with a line above and below. Transparent when drawn as an overlay. */
export const StatCounter: React.FC<VxProps & { alpha?: boolean }> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const d = props.data || {};
  const s = look(props);
  const u = s.u;

  const target = Number(String(d.value ?? "0").replace(/[^0-9.]/g, "")) || 0;
  const decimals = (String(d.value ?? "").split(".")[1] || "").replace(/[^0-9]/g, "").length;
  const countEnd = Math.min(durationInFrames * 0.55, fps * 2.2);
  const shown = target * interpolate(frame, [fps * 0.3, countEnd], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) });
  const number = shown.toLocaleString(d.grouping === "international" ? "en-US" : "en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

  const rise = (delay: number) => {
    const k = spring({ frame: frame - delay * fps, fps, config: { damping: 200 } });
    return { opacity: k, transform: `translateY(${(1 - k) * u * 4}px)` };
  };
  const out = interpolate(frame, [durationInFrames - fps * 0.45, durationInFrames - 1], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const pop = spring({ frame: frame - countEnd, fps, config: { damping: 12, stiffness: 180 } });
  const text = `${d.prefix || ""}${number}${d.suffix || ""}`;
  const size = u * Math.min(30, 150 / Math.max(4, text.length)); // long numbers shrink to fit the width

  return (
    <AbsoluteFill style={{ background: props.alpha ? "transparent" : `radial-gradient(120% 90% at 50% 35%, ${s.bg2}55 0%, ${s.bg} 62%)`, fontFamily: s.font, opacity: out }}>
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", textAlign: "center", padding: u * 8 }}>
        {d.heading ? <div style={{ ...rise(0.1), color: s.ink, fontFamily: s.fontBody, fontWeight: 500, fontSize: u * 4.6, lineHeight: 1.35, letterSpacing: u * 0.12 }}>{d.heading}</div> : null}
        <div style={{ ...rise(0.25), color: s.accent, fontWeight: 800, fontSize: size, lineHeight: 1.15, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>
          <span style={{ display: "inline-block", transform: `scale(${1 + 0.06 * Math.sin(Math.min(1, pop) * Math.PI)})` }}>{text}</span>
        </div>
        <div style={{ width: u * 14 * rise(0.5).opacity, height: u * 0.7, borderRadius: u, background: s.accent, margin: `${u * 2}px 0 ${u * 3}px` }} />
        {d.label ? <div style={{ ...rise(0.6), color: s.ink, fontWeight: 700, fontSize: u * 6.4, lineHeight: 1.3, maxWidth: "90%" }}>{d.label}</div> : null}
        {d.note ? <div style={{ ...rise(0.8), color: s.ink, opacity: 0.75 * rise(0.8).opacity, fontFamily: s.fontBody, fontSize: u * 3.6, lineHeight: 1.4, marginTop: u * 2, maxWidth: "85%" }}>{d.note}</div> : null}
      </AbsoluteFill>
      {s.logo ? <Img src={s.logo} style={{ position: "absolute", left: "50%", bottom: u * 8, height: u * 9, transform: "translateX(-50%)", ...{ opacity: rise(1).opacity } }} /> : null}
    </AbsoluteFill>
  );
};
