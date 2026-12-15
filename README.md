# 🎙️ Voice Cleaner

Offline speech enhancement for audio and video files. Voice Cleaner removes background noise, hum, hiss, room echo and handling noise, separates or keeps music, evens out levels and delivers loudness‑normalized output. It all happens on your own computer or Android phone, in a modern web app you can install to your home screen.

Nothing is uploaded and nothing is downloaded at run time. **All seven AI models are in this repository** (`models/`, stored with Git LFS).

## Features

- **Two cleaning engines**
  - **Standard**: [DeepFilterNet3](https://github.com/Rikorose/DeepFilterNet). It's fast (about 10× real time on Apple Silicon) and natural‑sounding.
  - **Studio**: [Resemble Enhance](https://github.com/resemble-ai/resemble-enhance). It's generative: it rebuilds muffled, thin or echoey voices with studio clarity. It's slower.
- **Music and songs** ([Demucs htdemucs](https://github.com/facebookresearch/demucs))
  - **Remove music:** only the voice is left.
  - **Keep music, clean only the voice:** for files that mix talking, background music and songs. The voice is cleaned, the music is kept at its original level, singing isn't touched, and camera clicks or handling noise that sit between words get muted. A sound‑event model ([EfficientAT](https://github.com/fschmid56/EfficientAT), trained on Google's AudioSet) decides where music is really playing, so the music track opens when the song starts, not seconds before. An optional **Remove camera and tripod clicks during songs** setting finds sharp mechanical clicks under the music and repairs only those few milliseconds.
- **Even out speech and music levels:** quiet talking is raised and loud songs are lowered. The leveler works section by section, ignores pauses and never pumps the noise floor.
- **Batch queue:** add files by upload, or by picking a folder (Mac) or typing a file or folder path on this computer (a folder's cleaned copies go in an `Enhanced` folder inside it, a single file's next to it; nothing is copied first). Files are cleaned one after another with live progress, and you can keep adding batches while it works.
- **Before/after on one player:** switch between the original and the cleaned sound while it plays, at the same moment, plus what auto tuning decided for each file.
- **Sound**
  - Auto, for "Talking only" or "Talking + music & songs".
  - Presets for Podcast, YouTube and Voiceover.
  - Custom sliders under Advanced: noise amount, rumble cut, warmth, clarity, de‑ess, compression, loudness target, output gain and true‑peak ceiling.
- **Automatic decisions per file**
  - **Stereo channel picking:** when the two sides are different mics, only the cleaner one is used. Polarity‑flipped stereo is caught too.
  - **Self‑tuning by three listening models**, on the speech only:
    - [DNSMOS](https://github.com/microsoft/DNS-Challenge/tree/master/DNSMOS) predicts how listeners would rate the speech and picks the noise‑reduction strength.
    - [Whisper](https://github.com/openai/whisper) (base) checks that the words stay clear. It transcribes the uncleaned voice and lowers the strength if cleaning makes those words less recognizable.
    - [NISQA](https://github.com/gabrielmittag/NISQA) rates tone naturalness ("coloration"). It picks how strongly to EQ the voice toward the standard speech spectrum (ANSI S3.5), which fixes boxy, hollow, boomy, shrill or muffled voices.
- **Broadcast‑safe output:** an exact LUFS target (−16 by default) and a true‑peak limiter, so nothing clips.
- **Choice of format:** audio is saved as WAV, FLAC, MP3 or Opus.
- **Video in, video out:** the picture is copied untouched and only the audio is replaced. Batch processing works for any number of files.
- **Works on every screen:** a responsive layout for phone, tablet and desktop, in light and dark mode. The built‑in guide is one tap away under **Guide**.
- **Installable app:** Chrome on Android installs it as a WebAPK with its own icon, and desktop Chrome and Edge install it as a PWA. The service worker shows a friendly "start the server" screen if the app is opened while the server is off.

## Quick start (macOS)

1. Install [Homebrew](https://brew.sh), then ffmpeg and Git LFS:
   ```bash
   brew install ffmpeg git-lfs
   ```
   ```bash
   git lfs install
   ```
2. Clone the repository. This pulls the models, about 920 MB:
   ```bash
   git clone https://github.com/jabez4jc/voice-cleaner.git
   ```
3. Double‑click **`start.command`** in the `voice-cleaner` folder.
   - The first run installs Python and the packages. This needs internet once and takes a few minutes.
   - After that, the app opens in your browser at http://127.0.0.1:7860 and works fully offline.

If macOS blocks `start.command`, right‑click it and choose **Open** once.

**Starting it again later:** double‑click `start.command` again. A Terminal window opens and the app appears in your browser. Keep that window open while you use the app; close it to quit.

To start it from Terminal instead (after the first run has installed everything):

```bash
cd voice-cleaner && .venv/bin/python app.py
```

Press **Ctrl+C** to stop it. Put `VC_PORT=8000` before the command to use another port, or `VC_NO_BROWSER=1` to stop the browser from opening on its own.

## Quick start (Android)

Voice Cleaner runs on the phone itself, inside [Termux](https://f-droid.org/packages/com.termux/). Install Termux from F‑Droid or GitHub; the Play Store version is outdated. Then, in Termux:

```bash
pkg install -y git git-lfs
```
```bash
git clone https://github.com/jabez4jc/voice-cleaner.git
```
```bash
bash voice-cleaner/install-android.sh
```

The first install compiles a few packages on the phone and takes 20–40 minutes. After that, start the app with `vc`. In Chrome, tap **⋮ → Add to home screen → Install** to get the app icon. Full steps are in the [user guide](USER_GUIDE.md#2-setting-it-up-on-android).

> **Status:** the Android installer hasn't been run on a real phone yet. Its steps were rehearsed on a Mac with the same Python (3.14), numpy (2.5), torch (2.15) and torchaudio (2.11) that Termux ships, and all modes passed. Please open an issue if a step fails on your device.

### Other platforms / manual install

These steps need Python 3.11 and ffmpeg on your PATH.

```bash
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
```
```bash
.venv/bin/pip install --no-deps resemble-enhance==0.0.1
```
```bash
.venv/bin/python app.py
```

Processing uses an NVIDIA GPU (CUDA) or Apple GPU (MPS) when one is available, and the CPU otherwise.

The app listens on http://127.0.0.1:7860 and opens your browser. Environment variables change that: `VC_PORT` for another port, `VC_HOST=0.0.0.0` to reach it from other devices on your network (uploads only; typed folder paths are refused from other devices), and `VC_NO_BROWSER=1` to skip opening the browser.

## Command line

```bash
.venv/bin/python enhance.py input.mp4 [output_dir] [standard|studio] [wav|flac|mp3|opus]
```

The output is written to `output_dir` (default: the current folder) as `<name>_enhanced.<ext>`. Video keeps its picture and gets AAC audio (Opus for `.webm`). Audio files come out in the chosen format (WAV by default).

## For AI agents (MCP)

`mcp_server.py` is an [MCP](https://modelcontextprotocol.io) server, so an AI agent on this machine (Claude Code, Codex, Claude Desktop, Cursor and others) can clean files by path, one or hundreds at a time, fully offline. It runs the same pipeline and settings as the app, and the app doesn't need to be open.

### Set it up

1. Install Voice Cleaner first (see Quick start above), so that the `.venv` folder exists.
2. Open a terminal **in the `voice-cleaner` folder** (the commands below use `$PWD` for its path):
   ```bash
   cd voice-cleaner
   ```
3. Add the server to your agent.

**Claude Code** (`-s user` makes it available in every project, not only this folder):

```bash
claude mcp add -s user voice-cleaner -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
```
```bash
claude mcp get voice-cleaner
```

The second command should say **Connected**.

**Codex:**

```bash
codex mcp add voice-cleaner -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
```

**Claude Desktop, Cursor and other clients:** add this to the client's MCP config file (for Claude Desktop, `claude_desktop_config.json`), with both paths replaced by the full path of your `voice-cleaner` folder:

```json
{
  "mcpServers": {
    "voice-cleaner": {
      "command": "/full/path/to/voice-cleaner/.venv/bin/python",
      "args": ["/full/path/to/voice-cleaner/mcp_server.py"]
    }
  }
}
```

If you move the `voice-cleaner` folder, remove the server and add it again from the new place (`claude mcp remove -s user voice-cleaner`, then the add command).

### Use it

Ask your agent in plain words. For example:

- "Clean the speech in ~/Movies/Sunday service with Voice Cleaner, mixed preset."
- "Use voice-cleaner on ~/Desktop/interview.m4a and save it as FLAC."
- "Clean every recording in ~/Podcasts/raw and tell me what auto tuning chose for each."

### The tool

It has one tool, `clean_files(paths, preset, out_dir, fmt)`:

- `paths`: files and/or folders, in bulk. A folder means every audio and video file directly in it (not subfolders); earlier `_enhanced` outputs are skipped.
- `preset`: `auto` (talking only, the default) or `mixed` (talking + music + songs). These match the app's Auto sound for "Talking only" and "Talking + music & songs", so `mixed` keeps music and singing, evens levels, removes camera clicks during songs and softens their harsh upper midrange by 4 dB.
- `out_dir`: where to write. By default a folder's files are saved in an `Enhanced` folder inside it, and a file given on its own is saved next to it, as `name_enhanced`. Originals are never changed.
- `fmt`: `wav` (default), `flac`, `mp3` or `opus`, for audio files. Videos stay videos with the cleaned sound.

It returns each output path with what auto tuning chose, or the error for that file; one bad file doesn't stop the rest. Files are cleaned one after another.

### Long batches and timeouts

A 10‑minute video takes about 1.5–2 minutes, and a whole folder can take an hour or more. The tool reports progress as it goes, but some agents still give up on long calls:

- **Claude Code:** raise `MCP_TOOL_TIMEOUT` (milliseconds), for example `MCP_TOOL_TIMEOUT=7200000 claude` for two hours.
- **Codex:** set `tool_timeout_sec` under `[mcp_servers.voice-cleaner]` in `~/.codex/config.toml`.
- **Any agent:** ask it to send a few files per call instead of the whole folder.

### If it doesn't connect

- Run `claude mcp get voice-cleaner`. If the command or path it shows is wrong (for example it points at your home folder), the add command was run from the wrong folder: remove it and add it again from inside `voice-cleaner`.
- Make sure the install finished: `.venv/bin/python test_enhance.py` should print "all checks passed".
- The server is pinned to `mcp` 2.3 and serves the classic MCP handshake only. Recent Claude Code versions first probe a newer protocol and then fall back to the handshake, which mcp 2.3's default mode refuses.

### Without MCP

An agent or script can also call the [command line](#command-line) directly. It runs the Standard or Studio engine on speech without the music handling, so for recordings with music or songs use the MCP server or the app.

## How it works

```
decode (ffmpeg, 48 kHz; stereo → cleaner channel or mix)
  └─ [music] Demucs → voice stem + music stem
        └─ DeepFilterNet3 (Standard) or Resemble Enhance (Studio) on the voice
              └─ [auto] DNSMOS picks noise strength → Whisper lowers it if the words blur
              └─ [auto] EQ toward the standard speech spectrum, strength picked by NISQA
              └─ [keep music] music gate (EfficientAT hears "Music") + untouched singing
                    └─ [optional] click repair during songs
                    └─ [even out] section leveler
                          └─ EQ / de‑ess / compressor → gain to LUFS target → 4× true‑peak limiter
                                └─ remux into the original video (picture copied)
```

## Project layout

| Path | What it is |
|---|---|
| `app.py` | Web server: job queue and API (FastAPI) |
| `enhance.py` | The processing pipeline, also usable from the command line |
| `mcp_server.py` | MCP server so AI agents on this machine can clean files in bulk |
| `start.command` | One‑click installer and launcher for macOS |
| `test_enhance.py` | Self‑check for channel picking, tone matching, formats, the scoring models, the music detector and the declicker: `.venv/bin/python test_enhance.py` |
| `install-android.sh` | Installer for Android (Termux); adds the `vc` command |
| `assets/` | The app's page (`index.html`, `app.js`, `style.css`) and icon |
| `models/DeepFilterNet3/` | Standard‑mode noise removal model (8 MB) |
| `models/demucs/` | Voice/music separation model, htdemucs (80 MB) |
| `models/resemble-enhance/` | Studio‑mode enhancer model (680 MB) |
| `models/efficientat/` | Music detector, EfficientAT mn10 trained on AudioSet (20 MB) |
| `efficientat/` | The detector's network code, from the EfficientAT repo (MIT) |
| `models/dnsmos/` | Listening‑score model for auto tuning, DNSMOS P.835 (1 MB) |
| `models/whisper/` | Speech recognizer for the word‑clarity check, Whisper base (140 MB) |
| `models/nisqa/` | Tone‑quality model for auto tone, NISQA (1 MB) |
| `nisqa/` | NISQA's network code, from the NISQA repo (MIT) |
| `USER_GUIDE.md` | How to use every option |

## Model licenses

The bundled models are redistributed under their original licenses:

| Model | License | Source |
|---|---|---|
| DeepFilterNet3 | MIT / Apache‑2.0 | https://github.com/Rikorose/DeepFilterNet |
| Demucs htdemucs | MIT | https://github.com/facebookresearch/demucs |
| Resemble Enhance | MIT | https://github.com/resemble-ai/resemble-enhance |
| EfficientAT mn10 | MIT | https://github.com/fschmid56/EfficientAT |
| DNSMOS P.835 (`sig_bak_ovr.onnx`) | CC‑BY‑4.0, © Microsoft | https://github.com/microsoft/DNS-Challenge |
| Whisper base | MIT | https://github.com/openai/whisper |
| NISQA (`nisqa.tar`) | **CC BY‑NC‑SA 4.0: non‑commercial use only**, © Gabriel Mittag, Quality and Usability Lab | https://github.com/gabrielmittag/NISQA |

> NISQA's weights forbid commercial use. To use Voice Cleaner commercially, delete `models/nisqa/`. Auto then uses the gentle tone correction without scoring.

## Documentation

See **[USER_GUIDE.md](USER_GUIDE.md)** for a walkthrough of every mode, preset and control, plus tips and troubleshooting.

## License

Voice Cleaner's code is released under the [MIT License](LICENSE). The bundled models keep their own licenses, listed above.
