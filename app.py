import os
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"  # fully offline: no telemetry calls

import tempfile
from pathlib import Path

import gradio as gr

from enhance import process

OUT = Path(tempfile.gettempdir()) / "voice-cleaner"
OUT.mkdir(exist_ok=True)

MUSIC = {"No music": None, "Remove music": "remove", "Keep music": "keep"}
MODES = {"Standard — fast": "standard", "Studio — rebuilds voice": "studio"}
MIXED = "Auto — mixed speech & music"
CHANNELS = {"Auto": "auto", "Mix both": "mix", "Left": "left", "Right": "right"}
# Auto modes use enhance.DEFAULTS plus these (enhance units). Mixed also turns on Keep music, leveling and click removal in the UI.
AUTO = {"Auto": {}, MIXED: dict(compress=0.2, soften=4)}  # light compression glues speech, music and songs; soften: 4 dB dip at 3.5 kHz on songs, picked by ear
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
                level=v["level_amt"] / 100, nfe=int(v["nfe"]), lambd=v["lambd"] / 100, tau=v["tau"] / 100,
                channel=CHANNELS[v["channel"]])


ICON = Path(__file__).parent / "assets" / "icon.png"
THEME = gr.themes.Base(
    primary_hue="violet", secondary_hue="blue", neutral_hue="slate", radius_size="lg",
    font=["system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],  # system fonts: works offline
).set(
    body_background_fill="#f5f6fb", body_background_fill_dark="#0b0d14",
    block_background_fill="#ffffff", block_background_fill_dark="#141824",
    block_border_width="0px", block_shadow="none", block_label_text_weight="600",
    button_primary_background_fill="linear-gradient(135deg, #7c3aed, #2563eb)",
    button_primary_background_fill_hover="linear-gradient(135deg, #6d28d9, #1d4ed8)",
    button_primary_text_color="#ffffff", button_large_radius="14px",
)
CSS = (Path(__file__).parent / "assets" / "style.css").read_text()
HEAD = ('<meta name="theme-color" content="#6d28d9">'
        '<meta name="mobile-web-app-capable" content="yes">'
        '<link rel="apple-touch-icon" href="/pwa_icon/192">')
step = lambda n, title, sub="": gr.HTML(f'<div class="step"><span class="num">{n}</span><div><b>{title}</b>'
                                       f'{f"<small>{sub}</small>" if sub else ""}</div></div>')

with gr.Blocks(title="Voice Cleaner", analytics_enabled=False) as ui:
    toggle_help = "() => document.querySelector('.helpsheet').classList.toggle('open')"  # pure client-side, no server round trip
    with gr.Row(elem_classes="appbar", equal_height=True):
        gr.HTML('<div class="brand"><img src="/pwa_icon/192" alt=""><div><h1>Voice Cleaner</h1>'
                '<p>Studio-quality speech from any recording</p></div>'
                '<span class="pill">● On-device · Private</span></div>')
        gr.Button("?", elem_id="help-btn", min_width=0, scale=0).click(None, js=toggle_help)
    with gr.Column(elem_classes="helpsheet"):  # hidden until ? is tapped (CSS)
        gr.Button("✕  Close guide", elem_id="help-close", size="sm").click(None, js=toggle_help)
        gr.Markdown((Path(__file__).parent / "USER_GUIDE.md").read_text(), elem_classes="guide")
    with gr.Row(elem_id="main", equal_height=False):
        with gr.Column(scale=6, min_width=320, elem_classes="card"):
            step(1, "Add files", "Audio or video. Several at once is fine.")
            files = gr.File(label="Audio or video files", file_count="multiple", file_types=["audio", "video"],
                            show_label=False, height=150)
            step(2, "How to clean")
            mode = gr.Radio(list(MODES), value=list(MODES)[0], label="Mode",
                            info="Standard removes noise fast. Studio also fixes echo and muffled or thin voices, but is slower.")
            music = gr.Radio(list(MUSIC), value="No music", label="Music and songs",
                             info="Keep music cleans only the voice and leaves music and singing as they are. Speech-only files: No music (faster).")
            even = gr.Checkbox(value=False, label="Even out speech and music levels",
                               info="Turns quiet talking up and loud songs down")
            declick = gr.Checkbox(value=False, label="Remove camera and tripod clicks during songs",
                                  info="With Keep music: repairs sharp clicks from handling the camera or tripod")
            step(3, "Tuning", "Auto suits most files. Presets and Manual open the settings.")
            tuning = gr.Radio([*AUTO, *PRESETS, "Manual"], value="Auto", show_label=False, container=False,
                              elem_classes="chips")
            with gr.Group(visible=False, elem_classes="panel") as panel:
                c = {}  # every manual control, keyed by name
                with gr.Accordion("Noise", open=True):
                    c["strength"] = gr.Slider(0, 100, 100, step=5, label="Noise reduction (%)",
                                              info="Lower it if the voice starts to sound processed")
                    c["atten"] = gr.Slider(6, 100, 100, step=1, label="Max noise reduction (dB)",
                                           info="Below 100 keeps a little room tone so it sounds natural (try 20–40)")
                    c["music_level"] = gr.Slider(0, 150, 100, step=5, label="Music level (%)",
                                                 info="With 'Keep music': 100 = as in the original, lower = quieter")
                    c["channel"] = gr.Radio(list(CHANNELS), value="Auto", label="Stereo channels",
                                            info="Auto uses only the cleaner side when the two mics differ")
                with gr.Accordion("Tone", open=False):
                    c["highpass"] = gr.Slider(0, 200, 70, step=5, label="Rumble cut (Hz)",
                                              info="Removes low thumps and traffic rumble. 0 turns it off")
                    c["warmth"] = gr.Slider(-6, 6, 0, step=0.5, label="Warmth (dB)", info="Bass around 150 Hz")
                    c["presence"] = gr.Slider(-6, 6, 0, step=0.5, label="Clarity (dB)", info="Presence around 4 kHz. Auto tuning measures each file and sets this itself")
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
            fmt = gr.Radio(["WAV", "FLAC", "MP3", "Opus"], value="WAV", label="Save audio as",
                           info="WAV and FLAC are lossless; FLAC is about a third of the size. MP3 and Opus are small. "
                                "Video files stay video.")
            go = gr.Button("✨ Enhance", variant="primary", size="lg", elem_id="go")
        with gr.Column(scale=5, min_width=320, elem_classes=["card", "results"]):
            step("✓", "Result", "Compare, then download. Players show the first file.")
            before = gr.Audio(label="Before", interactive=False)
            after = gr.Audio(label="After", interactive=False)
            downloads = gr.File(label="Download cleaned files", file_count="multiple")

    def run(v, progress=gr.Progress()):
        if not v[files]:
            raise gr.Error("Add an audio or video file first.")
        if v[tuning] in AUTO:
            opts = dict(AUTO[v[tuning]], level=1.0 if v[even] else 0)
        else:
            opts = manual_opts({k: v[comp] for k, comp in c.items()})
            opts["level"] = opts["level"] if v[even] else 0
        opts["fmt"], opts["declick"] = v[fmt].lower(), v[declick]
        results, first = [], None
        for i, f in enumerate(v[files]):
            progress(0, desc=f"File {i + 1}/{len(v[files])}: {Path(f).name}")
            notes = []
            try:
                out, clean_wav, orig_wav = process(f, tempfile.mkdtemp(dir=OUT), progress, MODES[v[mode]],
                                                   MUSIC[v[music]], notes, **opts)
            except Exception as e:  # one bad file shouldn't kill the batch
                gr.Warning(f"{Path(f).name}: {e}")
                continue
            for n in notes:  # what the auto features decided, e.g. which stereo channel was used
                gr.Info(f"{Path(f).name}: {n}")
            results.append(str(out))
            first = first or (str(orig_wav), str(clean_wav))
        if not results:
            raise gr.Error("None of the files could be processed.")
        return *first, results

    base = {k: comp.value for k, comp in c.items()}  # the panel's starting values

    def pick(t):  # panel for presets/Manual; a preset resets every control to base + preset; mixed sets music+leveling+declick
        p = {**base, **PRESETS[t]} if t in PRESETS else {}
        mixed = t == MIXED
        return ([gr.update(visible=t not in AUTO),
                 gr.update(value="Keep music") if mixed else gr.update(),
                 gr.update(value=True) if mixed else gr.update(),
                 gr.update(value=True) if mixed else gr.update()]
                + [gr.update(value=p[k]) if p else gr.update() for k in c])

    tuning.change(pick, tuning, [panel, music, even, declick, *c.values()])
    mode.change(lambda m: [gr.update(interactive=MODES[m] == "standard")] * 2
                + [gr.update(interactive=MODES[m] == "studio")] * 3,
                mode, [c["strength"], c["atten"], c["nfe"], c["lambd"], c["tau"]])
    c["normalize"].change(lambda n: gr.update(interactive=n), c["normalize"], c["loudness"])
    go.click(run, {files, mode, music, even, declick, tuning, fmt, *c.values()}, [before, after, downloads])

MANIFEST = dict(name="Voice Cleaner", short_name="Voice Cleaner", start_url="/", scope="/", display="standalone",
                description="Offline speech enhancer", theme_color="#6d28d9", background_color="#0b0d14",
                icons=[dict(src="/pwa_icon/192", sizes="192x192", type="image/png", purpose="any"),
                       dict(src="/pwa_icon/512", sizes="512x512", type="image/png", purpose="any"),
                       dict(src="/pwa_icon/512", sizes="512x512", type="image/png", purpose="maskable")])
# Service worker: never caches the app (it's local and always fresh); only shows a help page when the server is off.
SW = """const OFF = '/offline';
self.addEventListener('install', e => e.waitUntil(caches.open('vc').then(c => c.add(OFF)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') e.respondWith(fetch(e.request).catch(() => caches.match(OFF)));
});"""
OFFLINE = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><title>Voice Cleaner</title>
<body style="font:16px system-ui;background:#0b0d14;color:#e2e8f0;display:grid;place-items:center;min-height:90vh;
text-align:center;padding:24px"><div><h2>Voice Cleaner isn't running</h2><p style="opacity:.7">Start it first: open
Termux and run <code>vc</code> (or double-click start.command on a Mac), then reload.</p>
<button onclick="location.reload()" style="margin-top:12px;padding:12px 24px;border:0;border-radius:12px;color:#fff;
font-weight:700;background:linear-gradient(135deg,#7c3aed,#2563eb)">Reload</button></div>"""

if __name__ == "__main__":
    import threading, webbrowser
    import uvicorn
    from fastapi import FastAPI
    from fastapi.responses import HTMLResponse, JSONResponse, Response

    web = FastAPI()  # PWA routes registered before the Gradio mount, so they win over Gradio's own manifest
    web.get("/manifest.json")(lambda: JSONResponse(MANIFEST, media_type="application/manifest+json"))
    web.get("/sw.js")(lambda: Response(SW, media_type="text/javascript", headers={"Cache-Control": "no-cache"}))
    web.get("/offline")(lambda: HTMLResponse(OFFLINE))
    host, port = os.environ.get("VC_HOST", "127.0.0.1"), int(os.environ.get("VC_PORT", 7860))
    web = gr.mount_gradio_app(web, ui.queue(), "/", allowed_paths=[str(OUT)], theme=THEME, css=CSS, head=HEAD,
                              js="() => { navigator.serviceWorker && navigator.serviceWorker.register('/sw.js') }",
                              pwa=True, favicon_path=str(ICON), footer_links=[])
    if not os.environ.get("VC_NO_BROWSER"):
        threading.Timer(2, webbrowser.open, [f"http://127.0.0.1:{port}"]).start()
    print(f"Voice Cleaner running at http://127.0.0.1:{port}")
    uvicorn.run(web, host=host, port=port, log_level="warning")
