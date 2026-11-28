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
MODELS = Path(__file__).parent / "models"  # all models ship with the app, nothing downloads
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


_mos, WIN = None, int(9.01 * SR)  # DNSMOS judges 9.01 s clips


def mos(clips):
    """DNSMOS P.835 overall score (1-5: how listeners would rate it) per 48 kHz clip of WIN samples.
    No clean reference needed. Clips are level-matched first so a louder candidate doesn't win by volume."""
    global _mos
    if _mos is None:
        import onnxruntime as ort
        _mos = ort.InferenceSession(str(MODELS / "dnsmos" / "sig_bak_ovr.onnx"), providers=["CPUExecutionProvider"])
    from scipy.signal import resample_poly
    b = np.stack([resample_poly(c, 1, 3) for c in clips]).astype(np.float32)
    b *= 0.05 / (np.sqrt((b ** 2).mean(1, keepdims=True)) + 1e-9)  # -26 dBFS
    return np.poly1d([-0.06766283, 1.11546468, 0.04602535])(_mos.run(None, {"input_1": b})[0][:, 2])  # Microsoft's calibration


def tune(den, x, speech, studio_mode=False, rule_g=0.0):
    """Auto tuning by listening score: try clarity 0-6 dB x noise strength 100/85/70% on up to 8 speech windows of
    9 s, keep the best mean DNSMOS. Returns (strength, clarity_db, best, rule_score) or None (no scorer, < 9 s speech).
    ponytail: 15-point grid; a finer search if users report it lands between steps."""
    idx = np.flatnonzero(speech)
    if len(idx) < WIN:
        return None
    try:
        mos([np.zeros(WIN, np.float32) + 1e-3])
    except Exception:  # onnxruntime missing (e.g. Android): caller falls back to the clarity rule
        return None
    segs = [idx[p:p + WIN] for p in np.linspace(0, len(idx) - WIN, min(8, len(idx) // WIN)).astype(int)]
    d, o = [den[s] for s in segs], [x[s] for s in segs]
    score = lambda s, g: mos([peak_eq(s * a + (1 - s) * b, 4000, g) if g else s * a + (1 - s) * b
                              for a, b in zip(d, o)]).mean()
    grid = {(s, g): score(s, g) for s in ((1.0,) if studio_mode else (1.0, 0.85, 0.7)) for g in (0, 1.5, 3, 4.5, 6)}
    s, g = max(grid, key=grid.get)
    return s, g, grid[s, g], grid.get((1.0, rule_g)) or score(1.0, rule_g)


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


_tagger = None


def tags(x):
    """Per 0.1 s frame of 48 kHz audio: AudioSet "Music" probability from EfficientAT, a sound-event model trained
    on AudioSet's ~2M labelled clips. 4 s windows every 1 s; each window's label goes to its centre, so a song start lands where half the window is music.
    The model needs >= ~4 s of context: 1-2 s windows score every class near 1.0, and per-column outputs of one long
    pass came out inverted (both measured). ponytail: 4x overlapping windows; a smaller model (mn04) if speed matters."""
    global _tagger
    from scipy.signal import resample_poly
    if _tagger is None:
        from efficientat.model import get_model
        from efficientat.preprocess import AugmentMelSTFT
        m = get_model(width_mult=1.0, head_type="mlp")
        m.load_state_dict(torch.load(MODELS / "efficientat" / "mn10_as_mAP_471.pt", map_location="cpu"))
        dev = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
        _tagger = m.eval().to(dev), AugmentMelSTFT(n_mels=128, sr=32000, win_length=800, hopsize=320, fmax=15000).eval()
    m, mel = _tagger
    W, H = 128000, 32000  # at 32 kHz
    z = np.pad(resample_poly(x, 2, 3).astype(np.float32), W // 2)
    starts = range(0, max(1, len(z) - W + 1), H)
    out = []
    with torch.no_grad():
        for i in range(0, len(starts), 32):  # batches, so memory stays flat on long files
            seg = torch.from_numpy(np.stack([z[s:s + W] for s in starts[i:i + 32]]))
            out.append(torch.sigmoid(m(mel(seg).unsqueeze(1).to(next(m.parameters()).device))[0])[:, 137].cpu())  # AudioSet "Music"
    p = torch.cat(out).numpy()
    f = np.arange(len(x) // (SR // 10)) * 0.1 + 0.05
    return np.interp(f, np.arange(len(p)) * 1.0, p)


def music_gate(v, b, mix, depth_db=30.0, hold_s=1.0, song_db=10.0):
    """From the voice stem v, music stem b and the original mix, per sample:
    gain: mutes b where no music plays, so noise and handling sounds (camera clicks, cable rub, knob crackle)
          the separator put there don't come back in speech-only parts (under music they're masked anyway).
          Music = the sound-event model hears AudioSet "Music" (> 0.25 averaged over 1 s; speech-only sections
          stayed < 0.2 and songs 0.3-0.6 on a real event recording).
    song: 1 where music plays within song_db of the voice over ~3 s: likely singing (the model's "Singing" class
          stayed < 0.3 on real songs, so it isn't used). There the raw voice stem is used, because the speech cleaner
          suppresses singing (~12 dB).
    ponytail: fixed thresholds from one recording; expose them if other material misfires."""
    F = torch.nn.functional
    hop = SR // 10
    n = len(b) // hop
    if n < 3:
        return np.ones_like(b), np.zeros_like(b)

    def level(s, frames):  # dB per 0.1 s frame, smoothed over `frames`
        p = torch.from_numpy((s[:n * hop].reshape(n, hop) ** 2).mean(1).astype(np.float32))
        return 10 * torch.log10(F.avg_pool1d(p[None, None], frames, 1, frames // 2, count_include_pad=False)[0, 0] + 1e-12)

    pool = lambda z, k: F.avg_pool1d(torch.from_numpy(z[:n].astype(np.float32))[None, None], k, 1, k // 2,
                                     count_include_pad=False)[0, 0]
    music = tags(mix)
    on = (pool(music, 11) > 0.25).float()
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
    studio_mode = mode == "studio"
    if studio_mode:  # generated voice isn't phase-aligned with the original, so no strength blend
        den = studio(x, progress, o["nfe"], o["lambd"], o["tau"])
    else:
        den = denoise(x, progress, o["atten_db"])
    song = None
    if music == "keep":  # music skips the speech cleaner; muted where none plays
        depth = (30 if o["atten_db"] is None else min(30, o["atten_db"])) * o["strength"]
        gain, song = music_gate(voice, backing, orig, depth)
    g = 0
    if o["presence"] is None:  # auto: judged on speech only, applied to the cleaned voice only,
        speech = np.ones(len(den), bool) if song is None else song < 0.5  # so music and singing keep their tone
        rule = clarity(den[speech])
        if progress:
            progress(0.99, desc="Tuning by listening score")
        t = tune(den, x, speech, studio_mode, rule)
        if t:
            o["strength"], g, best, base = t
            if notes is not None:
                notes.append(f"Tuned by listening score: clarity +{g:g} dB, noise reduction {o['strength']:.0%} "
                             f"(predicted quality {best:.2f} of 5; the fixed rule's +{rule:g} dB scored {base:.2f})")
        else:
            g = rule
            if notes is not None and g:
                notes.append(f"Added {g:g} dB of clarity: the voice sounded dull")
    y = den if studio_mode else o["strength"] * den + (1 - o["strength"]) * x
    y = peak_eq(y, 4000, g) if g else y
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
