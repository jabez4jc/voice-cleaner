#!/bin/zsh
# Double-click to start Voice Cleaner. First run installs everything (needs internet once).
cd "$(dirname "$0")"
command -v ffmpeg >/dev/null || { echo "Install ffmpeg first: brew install ffmpeg"; read; exit 1; }
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
[ -d .venv ] || uv venv --python 3.11 .venv
uv pip install -q --python .venv -r requirements.txt
# Studio model: its package pins deepspeed + an old torch that won't install on macOS; deps come from requirements.txt
uv pip install -q --python .venv --no-deps resemble-enhance==0.0.1
.venv/bin/python app.py
