#!/data/data/com.termux/files/usr/bin/bash
# Voice Cleaner for Android, inside Termux (install Termux from F-Droid or GitHub, not the Play Store).
# Run from the cloned folder:  bash install-android.sh      Then start any time with:  vc
# First run compiles a few Rust/C packages on the phone: expect 20-40 minutes. Keep the screen on and charging.
set -e
cd "$(dirname "$0")"
APP="$PWD"

# Heavy, prebuilt Termux packages: compiling torch on a phone isn't realistic, so take Termux's builds.
pkg update -y
pkg install -y python python-pip python-torch python-torchaudio python-numpy python-scipy python-pillow \
  python-pandas matplotlib ffmpeg git git-lfs rust build-essential binutils libsndfile

git lfs install --local && git lfs pull   # the models (about 920 MB)

# Venv on top of Termux's site-packages so pip reuses torch/numpy instead of trying to build them.
python -m venv --system-site-packages .venv-android
PIP=".venv-android/bin/pip"
export ANDROID_API_LEVEL="$(getprop ro.build.version.sdk)" PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1

# DeepFilterNet's Rust core has no Android wheel: build it from source.
$PIP install --no-binary deepfilterlib deepfilterlib==0.5.6
# --no-deps: these pin old numpy/torch or pull training-only packages (deepspeed, librosa->numba) Android can't install.
$PIP install --no-deps deepfilternet==0.5.6 demucs==4.0.1 resemble-enhance==0.0.1
$PIP install fastapi uvicorn python-multipart markdown-it-py loguru appdirs packaging requests julius einops openunmix dora-search pyyaml tqdm \
  omegaconf rich soundfile celluloid ptflops tabulate
# Whisper word check (tiktoken builds with Rust). numba has no Android build; enhance.py stubs it. Optional: Auto skips it if this fails.
$PIP install --no-deps openai-whisper && $PIP install tiktoken more-itertools regex || echo "Whisper check unavailable; continuing"

# 'vc' starts the server, keeps the phone awake while it works, and opens the app in Chrome.
cat > "$PREFIX/bin/vc" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$APP"
termux-wake-lock 2>/dev/null || true
VC_NO_BROWSER=1 .venv-android/bin/python app.py &
until curl -s http://127.0.0.1:7860/manifest.json >/dev/null; do sleep 1; done
termux-open-url http://127.0.0.1:7860
wait
EOF
chmod +x "$PREFIX/bin/vc"
echo
echo "Done. Start Voice Cleaner with:  vc"
echo "In Chrome: menu (⋮) > Add to home screen > Install, to get the Voice Cleaner app icon."
