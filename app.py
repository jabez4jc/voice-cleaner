import os
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"  # fully offline: no telemetry calls

import tempfile
from pathlib import Path

import gradio as gr

from enhance import process

OUT = Path(tempfile.gettempdir()) / "voice-cleaner"
OUT.mkdir(exist_ok=True)

MUSIC = {"No music": None, "Remove music": "remove", "Keep music, clean only the voice": "keep"}
MODES = {"Standard — fast noise removal": "standard", "Studio — rebuilds the voice (slower)": "studio"}
MIXED = "Auto — mixed speech & music"
# Auto modes use enhance.DEFAULTS plus these (enhance units). Mixed also turns on Keep music + leveling in the UI.
AUTO = {"Auto": {}, MIXED: dict(compress=0.2)}  # light compression glues speech, music and songs together
# Presets override the manual panel's defaults (UI units: %, dB, Hz, LUFS)
PRESETS = {
    "Podcast": dict(highpass=70, warmth=1, presence=1.5, deess=20, compress=30, loudness=-16, ceiling=-1),
    "YouTube": dict(highpass=80, warmth=0.5, presence=2.5, deess=30, compress=45, loudness=-14, ceiling=-1),
    # narration that gets mixed under music/video later: quieter, more headroom, warmer and tighter
    "Voiceover": dict(highpass=80, warmth=2, presence=1.5, deess=40, compress=40, loudness=-18, ceiling=-2),
}


def manual_opts(v):
    """UI values (percent / dB / Hz) -> enhance.process options."""
    return dict(strength=v["strength"] / 100, atten_db=None if v["atten"] >= 100 else v["atten"],
                music_level=v["music_level"] / 100, highpass=v["highpass"], warmth=v["warmth"],
                presence=v["presence"], deess=v["deess"] / 100, compress=v["compress"] / 100,
                loudness=v["loudness"] if v["normalize"] else None, gain=v["gain"], ceiling=v["ceiling"],
                level=v["level_amt"] / 100, nfe=int(v["nfe"]), lambd=v["lambd"] / 100, tau=v["tau"] / 100)


with gr.Blocks(title="Voice Cleaner", analytics_enabled=False) as ui:
    gr.Markdown("# 🎙️ Voice Cleaner\nRemove background noise, hum, hiss and music from speech in audio or video files. "
                "Everything runs on this computer.")
    with gr.Row():
        with gr.Column():
            files = gr.File(label="Drop audio or video files", file_count="multiple",
                            file_types=["audio", "video"])
            mode = gr.Radio(list(MODES), value=list(MODES)[0], label="Mode",
                            info="Studio fixes echo and muffled or thin voices too.")
            music = gr.Radio(list(MUSIC), value="No music", label="Music and songs",
                             info="For files with music: remove it, or keep it and clean only the voice. "
                                  "Speech-only files: leave on No music (faster).")
            even = gr.Checkbox(value=False, label="Even out speech and music levels",
                               info="Turns quiet talking up and loud songs down so everything plays at a similar volume")
            tuning = gr.Radio([*AUTO, *PRESETS, "Manual"], value="Auto", label="Tuning",
                              info="Auto uses recommended settings. 'Auto — mixed' is for files with talking, music "
                                   "and songs: it keeps the music, leaves singing untouched and evens out levels. "
                                   "A preset fills in the settings for that use, and you can still adjust them. "
                                   "Manual lets you set everything yourself.")
            with gr.Group(visible=False) as panel:
                c = {}  # every manual control, keyed by name
                with gr.Accordion("Noise", open=True):
                    c["strength"] = gr.Slider(0, 100, 100, step=5, label="Noise reduction (%)",
                                              info="Lower it if the voice starts to sound processed")
                    c["atten"] = gr.Slider(6, 100, 100, step=1, label="Max noise reduction (dB)",
                                           info="Below 100 keeps a little room tone so it sounds natural (try 20–40)")
                    c["music_level"] = gr.Slider(0, 150, 100, step=5, label="Music level (%)",
                                                 info="With 'Keep music': 100 = as in the original, lower = quieter")
                with gr.Accordion("Tone", open=False):
                    c["highpass"] = gr.Slider(0, 200, 70, step=5, label="Rumble cut (Hz)",
                                              info="Removes low thumps and traffic rumble. 0 turns it off")
                    c["warmth"] = gr.Slider(-6, 6, 0, step=0.5, label="Warmth (dB)", info="Bass around 150 Hz")
                    c["presence"] = gr.Slider(-6, 6, 0, step=0.5, label="Clarity (dB)", info="Presence around 4 kHz")
                    c["deess"] = gr.Slider(0, 100, 0, step=5, label="De-ess (%)", info="Tames harsh 's' sounds")
                with gr.Accordion("Volume", open=False):
                    c["compress"] = gr.Slider(0, 100, 0, step=5, label="Compression (%)",
                                              info="Evens out loud and quiet words")
                    c["normalize"] = gr.Checkbox(value=True, label="Normalize loudness")
                    c["loudness"] = gr.Slider(-24, -12, -16, step=1, label="Loudness target (LUFS)",
                                              info="Podcasts -16, YouTube -14, broadcast -23")
                    c["level_amt"] = gr.Slider(0, 100, 100, step=5, label="Leveling strength (%)",
                                               info="Used when 'Even out speech and music levels' is on")
                    c["gain"] = gr.Slider(-12, 12, 0, step=0.5, label="Output gain (dB)",
                                          info="Extra boost or cut after everything else")
                    c["ceiling"] = gr.Slider(-6, 0, -1.5, step=0.5, label="Peak ceiling (dB)",
                                             info="Loudest peaks never go above this, so nothing clips")
                with gr.Accordion("Studio mode", open=False):
                    c["nfe"] = gr.Slider(16, 128, 32, step=8, label="Quality steps", interactive=False,
                                         info="Higher is cleaner but slower")
                    c["lambd"] = gr.Slider(0, 100, 90, step=5, label="Denoise before rebuilding (%)", interactive=False)
                    c["tau"] = gr.Slider(0, 100, 50, step=5, label="Variation (%)", interactive=False,
                                         info="Lower stays closer to the original voice")
            go = gr.Button("Enhance", variant="primary", size="lg")
        with gr.Column():
            before = gr.Audio(label="Before (first file)", interactive=False)
            after = gr.Audio(label="After (first file)", interactive=False)
            downloads = gr.File(label="Download cleaned files", file_count="multiple")

    def run(v, progress=gr.Progress()):
        if not v[files]:
            raise gr.Error("Add an audio or video file first.")
        if v[tuning] in AUTO:
            opts = dict(AUTO[v[tuning]], level=1.0 if v[even] else 0)
        else:
            opts = manual_opts({k: v[comp] for k, comp in c.items()})
            opts["level"] = opts["level"] if v[even] else 0
        results, first = [], None
        for i, f in enumerate(v[files]):
            progress(0, desc=f"File {i + 1}/{len(v[files])}: {Path(f).name}")
            try:
                out, clean_wav, orig_wav = process(f, tempfile.mkdtemp(dir=OUT), progress, MODES[v[mode]],
                                                   MUSIC[v[music]], **opts)
            except Exception as e:  # one bad file shouldn't kill the batch
                gr.Warning(f"{Path(f).name}: {e}")
                continue
            results.append(str(out))
            first = first or (str(orig_wav), str(clean_wav))
        if not results:
            raise gr.Error("None of the files could be processed.")
        return *first, results

    base = {k: comp.value for k, comp in c.items()}  # the panel's starting values

    def pick(t):  # panel for presets/Manual; a preset resets every control to base + preset; mixed sets music+leveling
        p = {**base, **PRESETS[t]} if t in PRESETS else {}
        mixed = t == MIXED
        return ([gr.update(visible=t not in AUTO),
                 gr.update(value="Keep music, clean only the voice") if mixed else gr.update(),
                 gr.update(value=True) if mixed else gr.update()]
                + [gr.update(value=p[k]) if p else gr.update() for k in c])

    tuning.change(pick, tuning, [panel, music, even, *c.values()])
    mode.change(lambda m: [gr.update(interactive=MODES[m] == "standard")] * 2
                + [gr.update(interactive=MODES[m] == "studio")] * 3,
                mode, [c["strength"], c["atten"], c["nfe"], c["lambd"], c["tau"]])
    c["normalize"].change(lambda n: gr.update(interactive=n), c["normalize"], c["loudness"])
    go.click(run, {files, mode, music, even, tuning, *c.values()}, [before, after, downloads])

if __name__ == "__main__":
    ui.queue().launch(server_name="127.0.0.1", inbrowser=True, allowed_paths=[str(OUT)])
