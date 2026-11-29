#!/usr/bin/env bash
# Sets up vx on a Mac: tools, Python and Node packages, and (with --models) the speech models.
# Safe to run again: everything already in place is left alone.
#
#   ./setup.sh            tools and packages
#   ./setup.sh --models   also download the two speech models (about 3.1 GB) if they are missing
#
# It does not copy jobs or footage: those live under the media root (see vx.toml), usually on the SSD.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

want_models=0
[[ "${1:-}" == "--models" ]] && want_models=1

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "vx runs on a Mac only: it uses Apple's video encoder, Apple Vision and the Mac's Hindi and Gujarati fonts." >&2
  exit 1
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is not installed. Install it from https://brew.sh, then run this again." >&2
  exit 1
fi

need() { # need <command> <brew formula>
  if command -v "$1" >/dev/null 2>&1; then
    echo "    $1: $(command -v "$1")"
  else
    echo "==> Installing $2"
    brew install "$2"
  fi
}

echo "==> Tools"
need uv uv
need node node
need ffmpeg ffmpeg
need whisper-cli whisper-cpp

# Read the filter list once and search the saved text. Piping ffmpeg straight into `grep -q` under
# `pipefail` reported filters as missing: grep stops at the first match, ffmpeg is cut off mid-write,
# and its failure becomes the result. (Found in the first version of this project.)
filters="$(ffmpeg -hide_banner -filters 2>/dev/null || true)"
missing=""
for f in ass vidstabdetect vidstabtransform zscale loudnorm lut3d; do
  grep -q " $f " <<< "$filters" || missing="$missing $f"
done
if [[ -n "$missing" ]]; then
  echo "==> This ffmpeg lacks:$missing. Installing ffmpeg-full, which has them."
  brew install ffmpeg-full
  brew unlink ffmpeg 2>/dev/null || true
  brew link --overwrite ffmpeg-full
else
  echo "    ffmpeg has captions, stabilising, HDR and loudness filters"
fi

if [[ ! -d "/Applications/Google Chrome.app" ]]; then
  echo "    Google Chrome not found: graphics will download their own browser on first use (slower the first time)"
fi
if ! command -v claude >/dev/null 2>&1; then
  echo "    Claude Code not found: install it, then run 'claude' and type /login once. The AI editor needs it."
fi

echo "==> Python packages"
uv sync

echo "==> Node packages (graphics and the web UI)"
npm install --prefix overlays --no-fund --no-audit
npm install --prefix overlays/remotion --no-fund --no-audit   # Remotion: free only for companies of 3 people or fewer
npm install --prefix web --no-fund --no-audit

models="$HOME/.cache/vx/models"
speech="$models/ggml-large-v3.bin"
vad="$models/ggml-silero-v5.1.2.bin"
echo "==> Speech models in $models"
mkdir -p "$models"
if [[ -s "$speech" && -s "$vad" ]]; then
  echo "    both present"
elif [[ $want_models -eq 1 ]]; then
  fetch() { # fetch <file> <address>: download to a temporary name, so a broken download is never mistaken for the model
    if [[ ! -s "$1" ]]; then
      curl -L --fail --progress-bar -o "$1.part" "$2"
      mv "$1.part" "$1"
    fi
  }
  fetch "$speech" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3.bin"
  fetch "$vad" "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin"
else
  echo "    MISSING. Copy the two files from another Mac's $models folder (fastest),"
  echo "    or run:  ./setup.sh --models   to download them (about 3.1 GB)."
fi

echo "==> Check"
uv run vx doctor || true
echo
echo "Next: set media_root in vx.toml to the footage drive, then start the UI with:  uv run vx ui"
