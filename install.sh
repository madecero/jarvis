#!/bin/bash
# Gets Jarvis ready to run from this folder. Safe to run again: it only makes what is missing, and never touches your
# settings, voiceprint or conversations. It does not start anything; `jarvis on` does that.
set -u
CODE="$(cd "$(dirname "$0")" && pwd -P)"
export JARVIS_HOME="${JARVIS_HOME:-$HOME/.jarvis}"
BIN="$HOME/.local/bin"
die() { echo "STOPPED: $*" >&2; exit 1; }

[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || die "Jarvis needs a Mac with Apple silicon."
xcode-select -p >/dev/null 2>&1 || die "the Xcode command line tools are needed. Run: xcode-select --install"
command -v uv >/dev/null 2>&1 || die "uv is needed (it installs Python and the packages). Run: brew install uv, or see https://docs.astral.sh/uv"

mkdir -p "$JARVIS_HOME/logs" "$JARVIS_HOME/general" "$BIN" || die "could not make $JARVIS_HOME"
chmod 700 "$JARVIS_HOME"
if [ ! -e "$JARVIS_HOME/config.json" ]; then
  echo "No settings yet: making $JARVIS_HOME/config.json with the defaults. Put your name in it."
  printf '{\n  "owner": "the owner"\n}\n' > "$JARVIS_HOME/config.json"; chmod 600 "$JARVIS_HOME/config.json"
fi

echo "== Python packages"
[ -x "$CODE/.venv/bin/python" ] || uv venv --quiet --python 3.12 "$CODE/.venv" || die "could not make the Python environment"
uv pip install --quiet --python "$CODE/.venv/bin/python" -r "$CODE/requirements.txt" || die "the Python packages did not install"

echo "== Microphone helpers"
for pair in jarvis_audio:jarvis-audio jarvis_micwatch:jarvis-micwatch; do
  src="$CODE/audio/${pair%%:*}.swift"; out="$CODE/audio/${pair##*:}"
  if [ ! -x "$out" ] || [ "$src" -nt "$out" ]; then
    swiftc -O -swift-version 5 "$src" -o "$out" || die "${pair##*:} did not build"
  fi
done

echo "== Speech models (about 2 GB the first time)"
"$CODE/.venv/bin/python" "$CODE/setup_tools.py" models || die "a model did not download. Run this again to retry"

echo "== The jarvis command"
if [ ! -e "$BIN/jarvis" ] && [ ! -L "$BIN/jarvis" ]; then ln -s "$CODE/jarvis" "$BIN/jarvis"; echo "linked $BIN/jarvis"
elif [ "$(readlink "$BIN/jarvis")" != "$CODE/jarvis" ]; then echo "NOTE: $BIN/jarvis already exists and was left alone. Use $CODE/jarvis instead."; fi
case ":$PATH:" in *":$BIN:"*) ;; *) echo "NOTE: $BIN is not on your PATH. Add it, or use $CODE/jarvis." ;; esac

echo
echo "Ready. Next: jarvis doctor, then jarvis on. macOS will ask to let Python use the microphone."
