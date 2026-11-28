"""Self-check for channel picking, auto clarity and output formats. Run: .venv/bin/python test_enhance.py"""
import json, subprocess, tempfile
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from enhance import SR, WIN, clarity, decode, mos, peak_eq, process, tags, tune

rng = np.random.default_rng(0)
t = np.arange(SR * 12) / SR
# speech-like: 150 Hz voice with harmonics falling 6 dB/octave, in 0.4 s syllables with pauses between
voice = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 40)) * (np.sin(2 * np.pi * 1.25 * t) > 0)
voice = (0.1 * voice / np.abs(voice).max()).astype(np.float32)
tmp = Path(tempfile.mkdtemp())


def wav(name, *chans):
    p = tmp / name
    data = np.stack(chans, 1).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", str(len(chans)),
                    "-i", "-", str(p)], input=data.tobytes(), check=True)
    return p


noise = lambda db: (rng.standard_normal(len(t)) * 10 ** (db / 20)).astype(np.float32)

# 1. separate mics: left is clean, right is buried in noise -> keep left only
notes = []
x = decode(wav("lr.wav", voice + noise(-60), voice + noise(-25)), "auto", notes)
assert np.corrcoef(x, voice)[0, 1] > 0.99 and "left" in notes[0], notes
# 2. right channel polarity-flipped: a plain mix would cancel to silence -> keep one side
x = decode(wav("flip.wav", voice, -voice), "auto", notes := [])
assert np.sqrt((x ** 2).mean()) > 0.5 * np.sqrt((voice ** 2).mean()) and "cancel" in notes[0], notes
# 3. same mic on both sides -> normal mix, no note
x = decode(wav("same.wav", voice, voice), "auto", notes := [])
assert not notes and np.allclose(x, voice, atol=1e-4)
assert np.std(decode(tmp / "lr.wav", "right") - voice) > 0.03 > np.std(decode(tmp / "lr.wav", "left") - voice)  # manual

# 4. clarity: a muffled voice gets a bigger boost than a bright one, never a cut, and the boost moves it the right way
muffled = sosfilt(butter(2, 2500, fs=SR, output="sos"), voice).astype(np.float32)
bright = (voice + 3 * sosfilt(butter(2, 3000, "high", fs=SR, output="sos"), voice)).astype(np.float32)
gm, gb = clarity(muffled), clarity(bright)
assert 0 <= gb < gm <= 6, (gm, gb)
assert clarity(peak_eq(muffled, 4000, gm)) < gm  # after boosting, it needs less
assert clarity(np.zeros(SR * 3, np.float32)) == 0  # silence: no boost, no crash

# 5. every output format encodes and is mono
src = wav("speech.wav", voice + noise(-40))
for fmt, codec in {"wav": "pcm_s16le", "flac": "flac", "mp3": "mp3", "opus": "opus"}.items():
    out = process(src, tmp / fmt, fmt=fmt)[0]
    s = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)],
                                  capture_output=True, text=True).stdout)["streams"][0]
    assert out.suffix == f".{fmt}" and s["codec_name"] == codec and s["channels"] == 1, (fmt, s["codec_name"])
# 6. listening score: clean beats noisy, and tuning returns a grid point (or None with too little speech)
v9 = voice[:WIN]
assert mos([v9])[0] > mos([v9 + noise(-25)[:WIN]])[0] + 0.3
s_, g_, best, base = tune(voice, voice + noise(-30), np.ones(len(voice), bool))
assert s_ in (1.0, 0.85, 0.7) and g_ in (0, 1.5, 3, 4.5, 6) and best >= base - 1e-6
assert tune(voice[:SR], voice[:SR], np.ones(SR, bool)) is None
# 7. sound-event tagger: a played melody reads as music, hiss doesn't
notes_hz = 440 * 2 ** (np.array([0, 4, 7, 12, 7, 4] * 4) / 12)
melody = np.concatenate([sum(np.sin(2 * np.pi * f * k * t[:SR // 2]) / k for k in (1, 2, 3)) * np.exp(-3 * t[:SR // 2])
                         for f in notes_hz]).astype(np.float32) * 0.2
m_mel, m_hiss = tags(melody).mean(), tags(noise(-20)[:len(melody)]).mean()
assert m_mel > 0.3 > m_hiss, (m_mel, m_hiss)
print("all checks passed")
