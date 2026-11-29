import React from "react";
import { Composition } from "remotion";
import { StatCounter } from "./stat-counter";
import { DEFAULTS, metadata } from "./vx";

/** One composition per template; the id is the template's folder name in templates/. */
const TEMPLATES: Record<string, React.FC<any>> = {
  "stat-counter": StatCounter,
};

export const Root: React.FC = () => (
  <>
    {Object.entries(TEMPLATES).map(([id, component]) => (
      <Composition key={id} id={id} component={component} defaultProps={DEFAULTS} calculateMetadata={metadata}
        width={1080} height={1920} fps={30} durationInFrames={150} />
    ))}
  </>
);
