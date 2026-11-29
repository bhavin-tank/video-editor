"""Bring mixed camera footage to one look: SDR Rec.709.

The same filters are used for proxies and for the final render from originals,
so a draft and its final match.
"""

from __future__ import annotations

from .ff import MediaInfo, esc
from .job import Camera

# iPhone HLG / Dolby Vision and other HDR sources, tone-mapped on the CPU.
HDR_TO_SDR = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)


def colour_filters(info: MediaInfo, camera: Camera | None) -> list[str]:
    if info.hdr:
        return [HDR_TO_SDR]
    if camera and camera.lut:
        return [f"lut3d=file='{esc(camera.lut)}'"]
    return []
