"""A job folder: brief, camera config, catalog, cache, EDLs and renders."""

from __future__ import annotations

import fnmatch
import os
import tomllib
from functools import cached_property
from pathlib import Path

import yaml
from pydantic import BaseModel

from .catalog import Catalog, FileRow, fingerprint
from .ff import probe

REPO = Path(__file__).resolve().parent.parent
ROLL_NAMES = {"a-roll": "a-roll", "a_roll": "a-roll", "aroll": "a-roll", "b-roll": "b-roll", "b_roll": "b-roll", "broll": "b-roll"}


def media_root() -> Path:
    env = os.environ.get("VX_MEDIA_ROOT")
    if env:
        return Path(env).expanduser()
    cfg = REPO / "vx.toml"
    root = "./projects"
    if cfg.exists():
        root = tomllib.loads(cfg.read_text()).get("media_root", root)
    path = Path(root).expanduser()
    return path if path.is_absolute() else (REPO / path).resolve()


def drive_problem() -> str | None:
    """A plain message when the media root is on an external drive that is not connected."""
    root = media_root()
    parts = root.parts
    if len(parts) > 2 and parts[1] == "Volumes" and not Path("/Volumes", parts[2]).exists():
        return f"The drive '{parts[2]}' is not connected (jobs live in {root}). Connect it and try again."
    return None


class Camera(BaseModel):
    match: str = "*"  # glob on the path relative to the footage folder
    lut: str | None = None  # .cube file converting this camera's log profile to Rec.709
    log: str | None = None  # label only, e.g. "slog3"


class Job:
    def __init__(self, root: Path):
        self.root = root.resolve()

    @classmethod
    def resolve(cls, ref: str | Path) -> "Job":
        p = Path(ref).expanduser()
        if not (p / "job.yaml").exists():
            p = media_root() / ref
        if not (p / "job.yaml").exists():
            if drive_problem():
                raise FileNotFoundError(drive_problem())
            raise FileNotFoundError(f"No job at '{ref}' (looked in {p}). Create it with: vx new {ref} --footage <folder>")
        return cls(p)

    @classmethod
    def create(cls, ref: str | Path, footage: list[Path]) -> "Job":
        p = Path(ref).expanduser()
        root = p if p.is_absolute() else media_root() / p
        root.mkdir(parents=True, exist_ok=True)
        job = cls(root)
        for d in ("cache/proxies", "cache/segments", "edl", "renders"):
            (root / d).mkdir(parents=True, exist_ok=True)
        if not job.config_path.exists():
            job.config_path.write_text(yaml.safe_dump({"footage": [str(f.resolve()) for f in footage]}))
        if not (root / "brief.md").exists():
            (root / "brief.md").write_text("# Brief\n\nDescribe in plain language what you want.\n")
        return job

    # paths -----------------------------------------------------------------
    @property
    def config_path(self) -> Path:
        return self.root / "job.yaml"

    @cached_property
    def config(self) -> dict:
        return yaml.safe_load(self.config_path.read_text()) or {}

    def update_config(self, **values) -> None:
        data = {**self.config, **values}
        self.config_path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        self.__dict__["config"] = data

    @property
    def footage_dirs(self) -> list[Path]:
        return [Path(p) for p in self.config.get("footage", [])]

    @cached_property
    def catalog(self) -> Catalog:
        return Catalog(self.root / "catalog.db")

    @cached_property
    def cameras(self) -> dict[str, Camera]:
        path = self.root / "cameras.yaml"
        if not path.exists():
            return {}
        raw = (yaml.safe_load(path.read_text()) or {}).get("cameras", {})
        return {name: Camera(**cfg) for name, cfg in raw.items()}

    def save_cameras(self, cameras: dict[str, dict]) -> dict[str, int]:
        """Write cameras.yaml and name every known file's camera again. Returns files per camera ("" = no camera)."""
        parsed = {name: Camera(**cfg) for name, cfg in cameras.items()}
        text = ("# One entry per camera: `match` is a pattern on the file's path inside the footage folder (A7S3/* or *_DJI_*),\n"
                "# `lut` a .cube file that turns the camera's log picture into normal colour, `log` a label for people.\n")
        data = {"cameras": {name: {k: v for k, v in cam.model_dump().items() if v} for name, cam in parsed.items()}}
        (self.root / "cameras.yaml").write_text(text + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.__dict__.pop("cameras", None)
        counts: dict[str, int] = {}
        for row in self.catalog.files():
            camera, roll = self.classify(row.path)
            if camera != row.camera or roll != row.roll:
                self.catalog.upsert_file(row.fp, row.path, row.info, camera, roll)
            counts[camera] = counts.get(camera, 0) + 1
        return counts

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)

    def resolve_media(self, ref: str) -> Path:
        p = Path(ref).expanduser()
        return p if p.is_absolute() else (self.root / p).resolve()

    # media -----------------------------------------------------------------
    def classify(self, path: Path) -> tuple[str, str]:
        """Camera name and roll type for a file, from cameras.yaml or folder names."""
        rel = path
        for d in self.footage_dirs:
            try:
                rel = path.relative_to(d)
                break
            except ValueError:
                continue
        camera = ""
        for name, cam in self.cameras.items():
            if fnmatch.fnmatch(str(rel), cam.match):
                camera = name
                break
        if not camera and len(rel.parts) > 1 and not rel.is_absolute():
            camera = rel.parts[0]
        roll = next((ROLL_NAMES[p.lower().replace(" ", "")] for p in path.parts if p.lower().replace(" ", "") in ROLL_NAMES), "")
        return camera, roll

    def media(self, path: Path) -> FileRow:
        """Catalog entry for a file, probing it only the first time it is seen."""
        path = path.resolve()
        row = self.catalog.file_by_path(path)
        if row and path.exists() and row.size == path.stat().st_size:
            return row
        if not path.exists():
            raise FileNotFoundError(path)
        fp = fingerprint(path)
        row = self.catalog.file(fp)
        camera, roll = self.classify(path)
        if row is None:
            self.catalog.upsert_file(fp, path, probe(path), camera, roll)
        elif row.path != path:
            self.catalog.upsert_file(fp, path, row.info, camera, roll)
        return self.catalog.file(fp)  # type: ignore[return-value]

    def camera_for(self, row: FileRow) -> Camera | None:
        return self.cameras.get(row.camera)
