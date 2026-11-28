"""Offline speech cleanup: ffmpeg decode -> DeepFilterNet3 -> loudness normalize -> remux into video."""
import json, subprocess, sys, tempfile, types
from pathlib import Path

import numpy as np
import torch
from scipy.signal import lfilter, welch

# ponytail: deepfilternet 0.5.6 imports a torchaudio module removed in torchaudio 2.1+, only for a type hint.
# Stub it instead of pinning an old torch. Drop this once deepfilternet ships a fix.
_m = types.ModuleType("torchaudio.backend.common"); _m.AudioMetaData = object
sys.modules.setdefault("torchaudio.backend", types.ModuleType("torchaudio.backend"))
sys.modules.setdefault("torchaudio.backend.common", _m)
from df.enhance import enhance as df_enhance, init_df  # noqa: E402


# ponytail: resemble-enhance imports deepspeed (training-only, won't install on macOS) at module load.
# Inference never calls it, so stub the names it imports.
class _Stub(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return object


for _n in ("deepspeed", "deepspeed.accelerator", "deepspeed.runtime", "deepspeed.runtime.engine",
           "deepspeed.runtime.utils"):
    sys.modules.setdefault(_n, _Stub(_n))
try:  # librosa: only resemble-enhance's training-data code imports it; it needs numba, which Android lacks
    import librosa  # noqa: F401
except ImportError:
    sys.modules["librosa"] = _Stub("librosa")

SR = 48000
MODELS = Path(__file__).parent / "models"  # all three models ship with the app, nothing downloads
CHUNK, OVERLAP = 60 * SR, SR  # 60 s chunks, 1 s crossfade keeps memory flat on hour-long files
_model = None
# Auto mode = these. Manual mode overrides any of them (see app.py for the UI ranges).
# presence=None = auto clarity (measured per file). channel: auto|mix|left|right. fmt: output for audio-only files.
DEFAULTS = dict(strength=1.0, atten_db=None, music_level=1.0, highpass=70, warmth=0, presence=None, deess=0,
                compress=0, level=0, loudness=-16, gain=0, ceiling=-1.5, nfe=32, lambd=0.9, tau=0.5,
                channel="auto", fmt="wav")
FORMATS = {"wav": ["-c:a", "pcm_s16le"], "flac": ["-c:a", "flac", "-compression_level", "8"],
           "mp3": ["-c:a", "libmp3lame", "-b:a", "192k"], "opus": ["-c:a", "libopus", "-b:a", "96k"]}
CLARITY_TARGET = -14.0  # dB of 3-6 kHz vs 200-500 Hz energy in a clean studio voice (measured on reference speech)


def _df():
    global _model
    if _model is None:
        _model = init_df(str(MODELS / "DeepFilterNet3"), log_file=None)[:2]
    return _model


def has_video(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream_disposition=attached_pic",
         "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    # cover art in mp3/m4a shows up as a video stream; ignore it
    return any(not s.get("disposition", {}).get("attached_pic") for s in json.loads(out).get("streams", []))


def frame_db(x, n=SR // 10):
    """Level of each 0.1 s frame in dB."""
    f = x[:len(x) // n * n].reshape(-1, n)
    return 10 * np.log10((f.astype(np.float64) ** 2).mean(1) + 1e-12)


def snr(x):
    db = frame_db(x)
    return np.percentile(db, 95) - np.percentile(db, 10) if len(db) else 0.0


def decode(path, channel="auto", notes=None):
    """Mono float32 at SR. Stereo: 'auto' keeps only the cleaner channel when it's clearly cleaner (separate mics,
    e.g. lapel on one side and camera mic on the other) or when mixing would cancel (one side polarity-flipped)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "2", "-ar", str(SR),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout  # mono comes back as L=R
    if not raw:
        raise ValueError("No audio track found in this file.")
    lr = np.frombuffer(raw, np.float32).reshape(-1, 2)
    if channel in ("left", "right"):
        return lr[:, int(channel == "right")].copy()
    mix = lr.mean(1)
    if channel == "auto":
        s = [snr(lr[:, 0]), snr(lr[:, 1])]
        rms = np.sqrt((lr.astype(np.float64) ** 2).mean(0))
        cancels = np.sqrt((mix.astype(np.float64) ** 2).mean()) < 0.5 * rms.max()
        if abs(s[0] - s[1]) > 3 or cancels:
            best = int(s[1] > s[0])
            if notes is not None:
                notes.append(f"Used the {'right' if best else 'left'} channel only: "
                             + ("mixing the two would cancel the sound" if cancels and abs(s[0] - s[1]) <= 3
                                else f"it is {abs(s[0] - s[1]):.0f} dB cleaner than the other"))
            return lr[:, best].copy()
    return mix


def clarity(y):
    """Auto clarity: how many dB of 4 kHz presence boost the voice needs to sound as clear as a studio voice (0-6).
    Boost only, never cut. Half as much on already heavily compressed audio, where a boost turns harsh."""
    db = frame_db(y)
    if len(db) < 10 or np.percentile(db, 95) < -80:  # too short, or silent: nothing to judge
        return 0.0
    n = SR // 10
    act = y[:len(db) * n].reshape(-1, n)[db > np.percentile(db, 95) - 20].ravel()  # speech frames only
    fr, P = welch(act, SR, nperseg=4096)
    tilt = 10 * np.log10(P[(fr >= 3000) & (fr < 6000)].sum() / (P[(fr >= 200) & (fr < 500)].sum() + 1e-20) + 1e-20)
    if not np.isfinite(tilt):
        return 0.0
    g = np.clip((CLARITY_TARGET - tilt) / 0.85, 0, 6)  # a 4 kHz Q=1 peak lifts 3-6 kHz by ~0.85x its gain (measured on speech)
    if 20 * np.log10(np.abs(act).max() / (np.sqrt((act ** 2).mean()) + 1e-12) + 1e-12) < 8:
        g /= 2
    return round(float(g) * 2) / 2


def peak_eq(y, f0, g, q=1.0):
    """RBJ peaking EQ (same shape as ffmpeg's equalizer), applied in numpy so it can hit the voice before music mixes in."""
    A, w = 10 ** (g / 40), 2 * np.pi * f0 / SR
    al = np.sin(w) / (2 * q)
    b = [1 + al * A, -2 * np.cos(w), 1 - al * A]
    a = [1 + al / A, -2 * np.cos(w), 1 - al / A]
    return lfilter(b, a, y).astype(np.float32)


def denoise(x, progress=None, atten_db=None):
    model, state = _df()
    out = np.zeros_like(x)
    starts = list(range(0, len(x), CHUNK - OVERLAP)) or [0]
    for i, s in enumerate(starts):
        seg = x[s:s + CHUNK]
        y = df_enhance(model, state, torch.from_numpy(seg)[None], atten_lim_db=atten_db).squeeze(0).numpy()[:len(seg)]
        if s and len(y) > OVERLAP:  # crossfade into the previous chunk's tail
            fade = np.linspace(0, 1, OVERLAP, dtype=np.float32)
            y[:OVERLAP] = out[s:s + OVERLAP] * (1 - fade) + y[:OVERLAP] * fade
        out[s:s + len(y)] = y
        if progress:
            progress((i + 1) / len(starts), desc=f"Cleaning audio {i + 1}/{len(starts)}")
        if s + CHUNK >= len(x):
            break
    return out


def studio(x, progress=None, nfe=32, lambd=0.9, tau=0.5):
    """Resemble Enhance: denoise, then regenerate the voice with studio clarity. Generative and slower."""
    from resemble_enhance.enhancer.inference import enhance as re_enhance
    import resemble_enhance.enhancer.lcfm.cfm as cfm
    import scipy.optimize
    # numpy 2 (Android/Termux) refuses float() on the 1-element array fsolve returns; hand cfm a scalar instead
    cfm.scipy = types.SimpleNamespace(optimize=types.SimpleNamespace(fsolve=lambda *a, **k: scipy.optimize.fsolve(*a, **k)[0]))
    from torchaudio.functional import resample

    if progress:
        progress(0, desc="Studio enhancing (about 1.5x the audio length)…")
    device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    # lambd=0.9 = "denoise before enhancement" in Resemble's own UI, the right setting for noisy input
    y, sr = re_enhance(torch.from_numpy(x), SR, device, nfe=nfe, lambd=lambd, tau=tau,
                       run_dir=MODELS / "resemble-enhance" / "enhancer_stage2")
    y = resample(y.cpu(), sr, SR).numpy()
    return np.pad(y, (0, max(0, len(x) - len(y))))[:len(x)]


def separate(x, progress=None):
    """Demucs htdemucs: split into (vocals, everything else). Model is in models/demucs."""
    from demucs.apply import apply_model
    from demucs.pretrained import get_model
    from torchaudio.functional import resample

    if progress:
        progress(0, desc="Separating voice from music…")
    torch.hub.set_dir(str(MODELS / "demucs"))  # demucs' own loader finds the bundled checkpoint here, no download
    model = get_model("htdemucs").eval()
    device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    wav = resample(torch.from_numpy(x), SR, model.samplerate).expand(2, -1)  # model wants stereo
    with torch.no_grad():
        stems = apply_model(model, wav[None], device=device, split=True, overlap=0.25, progress=False)[0]
    y = resample(stems[model.sources.index("vocals")].mean(0).cpu(), model.samplerate, SR).numpy()
    y = np.pad(y, (0, max(0, len(x) - len(y))))[:len(x)]
    return y, x - y  # residual = exact complement, so voice + music rebuilds the input


def lufs(path):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "loudnorm=print_format=json",
                          "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    return float(json.loads(err[err.rindex("{"):err.rindex("}") + 1])["input_i"])  # -inf on silence


def filters(o, boost=0.0):
    """ffmpeg post chain: rumble cut -> EQ -> de-ess -> compress -> gain -> peak limiter. Zero skips a stage.
    boost = loudness-matching gain worked out by process()."""
    f = [f"highpass=f={o['highpass']}"] if o["highpass"] else []
    if o["warmth"]:
        f.append(f"bass=g={o['warmth']}:f=150")
    if o["presence"]:
        f.append(f"equalizer=f=4000:t=q:w=1:g={o['presence']}")
    if o["deess"]:
        f.append(f"deesser=i={o['deess']}")
    if o["compress"]:  # threshold -20 dB, ratio 1:1 .. 8:1
        f.append(f"acompressor=threshold=0.1:ratio={1 + o['compress'] * 7}:attack=5:release=100")
    gain = o["gain"] + boost
    if gain:
        f.append(f"volume={gain:.2f}dB")
    # hard peak ceiling so gain/EQ never clips. Run at 4x rate so it also catches peaks between samples
    # (heavy limiting of boosted speech otherwise overshoots ~1 dB); output is resampled back to 48 kHz.
    f.append(f"aresample={SR * 4},alimiter=limit={10 ** ((o['ceiling'] - 0.2) / 20):.4f}:level=false:latency=true")
    return ",".join(f) or "anull"


def tonality(b, n):
    """Per 0.1 s frame, 100 Hz-5 kHz: (flatness, peak share). Music is tonal on both: flatness < ~0.05 and
    > ~20% of the energy in peaks 10 dB above the local (~300 Hz) median, even with noise underneath.
    Rustle, cable rub, knob crackle and hiss fail at least one (measured on a real camera clip)."""
    from scipy.ndimage import median_filter
    hop = SR // 10
    w = np.hanning(hop).astype(np.float32)
    flat, peak = [], []
    for s in range(0, n, 600):  # 60 s at a time; 10 Hz bins: 10..500 = 100 Hz..5 kHz
        P = np.abs(np.fft.rfft(b[s * hop:min(n, s + 600) * hop].reshape(-1, hop) * w, axis=1))[:, 10:500] ** 2 + 1e-20
        flat.append(np.exp(np.log(P).mean(1)) / P.mean(1))
        peak.append((P * (P > 10 * median_filter(P, size=(1, 31), mode="nearest"))).sum(1) / P.sum(1))
    return np.concatenate(flat), np.concatenate(peak)


def music_gate(v, b, depth_db=30.0, open_db=6.0, hold_s=1.0, song_db=10.0):
    """From the voice stem v and music stem b, per sample:
    gain: mutes b where no music plays, so noise and handling sounds (camera clicks, cable rub, knob crackle)
          the separator put there don't come back in speech-only parts (under music they're masked anyway).
          Music = clearly above the noise floor, lasting (>60% of 2 s) and tonal (see tonality()).
    song: 1 where music is within song_db of the voice over ~3 s. There the raw voice stem is used, because the
          speech cleaner suppresses singing (~12 dB) and the music masks the noise.
    ponytail: one noise floor for the whole file (5th percentile of 0.1 s levels). A file that's all music can
    have its quietest passages dipped; per-section floors broke on sustained songs."""
    F = torch.nn.functional
    hop = SR // 10
    n = len(b) // hop
    if n < 3:
        return np.ones_like(b), np.zeros_like(b)

    def level(s, frames):  # dB per 0.1 s frame, smoothed over `frames`
        p = torch.from_numpy((s[:n * hop].reshape(n, hop) ** 2).mean(1).astype(np.float32))
        return 10 * torch.log10(F.avg_pool1d(p[None, None], frames, 1, frames // 2, count_include_pad=False)[0, 0] + 1e-12)

    lb = level(b, 5)
    live = lb[lb > -90].numpy()  # ignore digital silence (e.g. a clean intro)
    floor = np.percentile(live, 5) if len(live) else -90.0
    on = (lb > floor + open_db).float()
    # music keeps going; handling bumps, clicks and cable rubs don't: need >60% of the surrounding 2 s
    on = on * (F.avg_pool1d(on[None, None], 21, 1, 10, count_include_pad=False)[0, 0] > 0.6).float()
    # and music is tonal; handling noise, rustle and knob crackle are noise-like (mean over 2 s)
    flat, peak = (torch.from_numpy(a.astype(np.float32)) for a in tonality(b, n))
    pool2s = lambda z: F.avg_pool1d(z[None, None], 21, 1, 10, count_include_pad=False)[0, 0]
    tonal = ((pool2s(flat.log()) < np.log(0.05)) & (pool2s(peak) > 0.2)).float()
    on = on * F.max_pool1d(tonal[None, None], 61, 1, 30)[0, 0]  # ±3 s: stay open through drum fills/breaks
    h = int(hold_s * 10) | 1  # stay open through short dips between notes
    on = F.max_pool1d(on[None, None], h, 1, h // 2)[0, 0]
    song = on * (level(b, 31) > level(v, 31) - song_db).float()
    smooth = lambda z: F.avg_pool1d(z[None, None], 5, 1, 2, count_include_pad=False)[0, 0].numpy()  # 0.5 s fades
    t, at = np.arange(n) * hop + hop / 2, np.arange(len(b))
    gain = np.interp(at, t, 10 ** (smooth((on - 1) * depth_db) / 20)).astype(np.float32)
    return gain, np.interp(at, t, smooth(song)).astype(np.float32)


def level(y, amount=1.0, max_db=24.0):
    """Even out loudness between sections (quiet speech vs loud song): a slow gain toward the file's average
    level, measured over 3 s on active audio only, so pauses and noise aren't pumped up."""
    F = torch.nn.functional
    hop = SR // 10
    n = len(y) // hop
    if n < 30 or not amount:
        return y
    pool = lambda z, k: F.avg_pool1d(z[None, None], k, 1, k // 2, count_include_pad=False)[0, 0]
    p = torch.from_numpy((y[:n * hop].reshape(n, hop) ** 2).mean(1).astype(np.float32)) + 1e-12
    db = 10 * torch.log10(p)
    active = ((db > np.percentile(db.numpy(), 95) - 40) & (db > -70)).float()
    wa = pool(active, 31)
    win_db = 10 * torch.log10(pool(p * active, 31) / wa.clamp_min(1e-6) + 1e-12)
    target = 10 * torch.log10((p * active).sum() / active.sum().clamp_min(1))
    ok = (wa > 0.2).numpy()  # enough active audio in the window to judge it
    if not ok.any():
        return y
    g = (target - win_db).clamp(-max_db, max_db).numpy()
    g = torch.from_numpy(np.interp(np.arange(n), np.where(ok)[0], g[ok]).astype(np.float32))  # hold over pauses
    g = -F.max_pool1d(-g[None, None], 31, 1, 15)[0, 0]  # take the lowest gain within ±1.5 s: no bursts at loud entries
    g = pool(g, 21).numpy() * amount  # 2 s glide
    return (y * 10 ** (np.interp(np.arange(len(y)), np.arange(n) * hop + hop / 2, g) / 20)).astype(np.float32)


def process(src, out_dir, progress=None, mode="standard", music=None, notes=None, **opts):
    """Clean one file. music: None, "remove" or "keep" (clean only the voice, mix the music back at music_level).
    opts override DEFAULTS. notes: optional list that collects what auto features decided.
    Returns (cleaned_file, cleaned_preview_wav, original_preview_wav)."""
    o = {**DEFAULTS, **opts}
    src, out_dir = Path(src), Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    orig = x = decode(src, o["channel"], notes)
    if music:
        x, backing = separate(x, progress)
    voice = x
    if mode == "studio":  # generated voice isn't phase-aligned with the original, so no strength blend
        y = studio(x, progress, o["nfe"], o["lambd"], o["tau"])
    else:
        y = o["strength"] * denoise(x, progress, o["atten_db"]) + (1 - o["strength"]) * x
    song = None
    if music == "keep":  # music skips the speech cleaner; muted where none plays
        depth = (30 if o["atten_db"] is None else min(30, o["atten_db"])) * o["strength"]
        gain, song = music_gate(voice, backing, depth)
    if o["presence"] is None:  # auto clarity: judged on speech only, applied to the cleaned voice only,
        g = clarity(y if song is None else y[song < 0.5])  # so music and singing keep their own tone
        y = peak_eq(y, 4000, g) if g else y
        if notes is not None and g:
            notes.append(f"Added {g:g} dB of clarity: the voice sounded dull")
    if music == "keep":
        y = song * voice + (1 - song) * y  # singing: raw voice stem, not the speech cleaner
        y = y + o["music_level"] * backing * gain
    y = level(y, o["level"])
    x = orig  # "Before" preview should be the untouched original

    tmp = Path(tempfile.mkdtemp())
    raw = tmp / "clean_raw.f32"
    y.astype(np.float32).tofile(raw)
    clean_wav = tmp / f"{src.stem}_enhanced.wav"  # preview + remux source; the saved file is encoded below
    boost = 0.0
    for _ in range(4):  # render, measure, top up the gain. The limiter shaves loudness off peaky speech,
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(raw),
                        "-af", filters(o, boost), "-ar", str(SR), "-c:a", "pcm_s16le", str(clean_wav)], check=True)
        if o["loudness"] is None:  # so one fixed gain (or loudnorm, which won't cross TP) undershoots.
            break
        miss = o["loudness"] + o["gain"] - lufs(clean_wav)
        if not 0.3 < abs(miss) < 60:  # close enough, or silence (inf/nan)
            break
        boost += miss
    orig_wav = tmp / f"{src.stem}_original.wav"
    x.astype(np.float32).tofile(raw)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(raw),
                    "-c:a", "pcm_s16le", str(orig_wav)], check=True)
    raw.unlink()

    if not has_video(src):
        out = out_dir / f"{src.stem}_enhanced.{o['fmt']}"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clean_wav), *FORMATS[o["fmt"]], str(out)], check=True)
        return out, clean_wav, orig_wav
    ext = src.suffix.lower()
    acodec = ["-c:a", "libopus", "-b:a", "160k"] if ext == ".webm" else ["-c:a", "aac", "-b:a", "192k"]
    out_video = out_dir / f"{src.stem}_enhanced{ext if ext in ('.mp4', '.mov', '.mkv', '.webm', '.m4v') else '.mp4'}"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-i", str(clean_wav), "-map", "0:v:0",
                    "-map", "1:a:0", "-c:v", "copy", *acodec, "-shortest", str(out_video)], check=True)
    return out_video, clean_wav, orig_wav


if __name__ == "__main__":  # CLI: python enhance.py input [output_dir] [standard|studio] [wav|flac|mp3|opus]
    a = sys.argv[1:] + [".", "standard", "wav"][len(sys.argv) - 2:]
    notes = []
    print(process(a[0], a[1], mode=a[2], fmt=a[3], notes=notes)[0], *notes, sep="\n")
