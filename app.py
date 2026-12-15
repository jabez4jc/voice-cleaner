"""Voice Cleaner web app: a job queue over enhance.process, served to the page in assets/ (index.html, app.js, style.css).
Files come from uploads or from a file/folder path on this computer; one worker cleans them in order."""
import ipaddress
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

from enhance import process

ROOT = Path(__file__).parent
OUT = (Path(tempfile.gettempdir()) / "voice-cleaner").resolve()  # resolved: macOS temp sits behind the /var -> /private/var link
OUT.mkdir(exist_ok=True)

CHANNELS = {"Auto": "auto", "Mix both": "mix", "Left": "left", "Right": "right"}
# Auto tuning uses enhance.DEFAULTS plus these (enhance units)
AUTO = {"speech": {}, "mixed": dict(compress=0.2, soften=4)}  # mixed: light compression glues speech, music and songs; soften: 4 dB dip at 3.5 kHz on songs, picked by ear
# Presets override the manual defaults (UI units: %, dB, Hz, LUFS)
PRESETS = {
    "Podcast": dict(highpass=70, warmth=1, presence=1.5, deess=20, compress=30, loudness=-16, ceiling=-1),
    "YouTube": dict(highpass=80, warmth=0.5, presence=2.5, deess=30, compress=45, loudness=-14, ceiling=-1),
    # narration that gets mixed under music/video later: quieter, more headroom, warmer and tighter
    "Voiceover": dict(highpass=80, warmth=2, presence=1.5, deess=40, compress=40, loudness=-18, ceiling=-2),
}
# Manual controls: key, group, label, min, max, default, step, hint. The page draws these as sliders.
CONTROLS = [
    ("strength", "Noise", "Noise reduction (%)", 0, 100, 100, 5, "Lower it if the voice starts to sound processed"),
    ("atten", "Noise", "Max noise reduction (dB)", 6, 100, 100, 1, "Below 100 keeps a little room tone so it sounds natural (try 20–40)"),
    ("music_level", "Noise", "Music level (%)", 0, 150, 100, 5, "With Keep music: 100 = as in the original, lower = quieter"),
    ("highpass", "Tone", "Rumble cut (Hz)", 0, 200, 70, 5, "Removes low thumps and traffic rumble. 0 turns it off"),
    ("warmth", "Tone", "Warmth (dB)", -6, 6, 0, 0.5, "Bass around 150 Hz"),
    ("presence", "Tone", "Clarity (dB)", -6, 6, 0, 0.5, "Presence around 4 kHz. Auto measures each file and sets this itself"),
    ("deess", "Tone", "De-ess (%)", 0, 100, 0, 5, "Tames harsh 's' sounds"),
    ("compress", "Volume", "Compression (%)", 0, 100, 0, 5, "Evens out loud and quiet words"),
    ("loudness", "Volume", "Loudness target (LUFS)", -24, -12, -16, 1, "Podcasts -16, YouTube -14, broadcast -23"),
    ("level_amt", "Volume", "Leveling strength (%)", 0, 100, 100, 5, "Used when Even out levels is on"),
    ("gain", "Volume", "Output gain (dB)", -12, 12, 0, 0.5, "Extra boost or cut after everything else"),
    ("ceiling", "Volume", "Peak ceiling (dB)", -6, 0, -1.5, 0.5, "Loudest peaks never go above this, so nothing clips"),
    ("nfe", "Studio", "Quality steps", 16, 128, 32, 8, "Higher is cleaner but slower"),
    ("lambd", "Studio", "Denoise before rebuilding (%)", 0, 100, 90, 5, ""),
    ("tau", "Studio", "Variation (%)", 0, 100, 50, 5, "Lower stays closer to the original voice"),
]
BASE = {c[0]: c[5] for c in CONTROLS} | {"normalize": True, "channel": "Auto"}


def manual_opts(v):
    """UI values (percent / dB / Hz) -> enhance.process options."""
    return dict(strength=v["strength"] / 100, atten_db=None if v["atten"] >= 100 else v["atten"],
                music_level=v["music_level"] / 100, highpass=v["highpass"], warmth=v["warmth"],
                presence=v["presence"], deess=v["deess"] / 100, compress=v["compress"] / 100,
                loudness=v["loudness"] if v["normalize"] else None, gain=v["gain"], ceiling=v["ceiling"],
                level=v["level_amt"] / 100, nfe=int(v["nfe"]), lambd=v["lambd"] / 100, tau=v["tau"] / 100,
                channel=CHANNELS[v["channel"]])


def job_args(s):
    """Page settings -> (mode, music, opts) for enhance.process.
    s: content speech|mixed, tuning auto|<preset>|custom, music keep|remove (mixed only), even, declick, mode, fmt, manual."""
    mixed = s.get("content") == "mixed"
    even = s.get("even", mixed)
    if s.get("tuning", "auto") == "auto":
        opts = dict(AUTO["mixed" if mixed else "speech"], level=1.0 if even else 0)
    else:
        v = {**BASE, **PRESETS.get(s["tuning"], {}), **(s.get("manual") or {} if s["tuning"] == "custom" else {})}
        opts = manual_opts(v) | {"level": v["level_amt"] / 100 if even else 0}
    opts |= dict(fmt=s.get("fmt", "wav"), declick=bool(s.get("declick", mixed)))
    music = (s.get("music") or "keep") if mixed else None
    return s.get("mode", "standard"), music, opts


# --- job queue: one worker, jobs run in the order they were added -------------------------------------------------
JOBS, WAKE = {}, threading.Event()


def worker():
    while True:
        WAKE.wait(); WAKE.clear()
        while job := next((j for j in list(JOBS.values()) if j["status"] == "queued"), None):
            def progress(frac, desc=""):
                job.update(progress=min(max(frac, 0), 1), stage=desc)
            job.update(status="working", stage="Starting…", progress=0)
            try:
                mode, music, opts = job["args"]
                prev = Path(tempfile.mkdtemp(dir=OUT))  # previews for the before/after player, deleted on clear
                out_dir = prev if job["upload"] else Path(job["src"]).parent / ("Enhanced" if job["folder"] else "")
                out, clean, orig = process(job["src"], out_dir, progress, mode, music, job["notes"], **opts)
                tmp = clean.parent  # process() leaves its previews in a temp folder of its own: keep them with the job
                clean, orig = shutil.move(clean, prev / clean.name), shutil.move(orig, prev / orig.name)
                shutil.rmtree(tmp, ignore_errors=True)
                job.update(status="done", progress=1, stage="", output=str(out), clean=str(clean), orig=str(orig))
            except Exception as e:  # one bad file doesn't stop the queue
                job.update(status="failed", stage="", error=str(e))


def add_job(src, settings, upload=False, folder=False):  # folder: added as part of a folder -> save in its "Enhanced" subfolder
    j = dict(id=uuid.uuid4().hex[:10], name=Path(src).name, src=str(src), upload=upload, folder=folder, status="queued",
             progress=0, stage="", notes=[], output=None, error=None, args=job_args(settings), preset=settings)
    JOBS[j["id"]] = j
    return j


def media(p):
    return (mimetypes.guess_type(p.name)[0] or "").split("/")[0] in ("audio", "video") and "_enhanced" not in p.stem


def public(j):
    return {k: v for k, v in j.items() if k not in ("args", "clean", "orig", "src", "folder")} | {
        "folder": None if j["upload"] else str(Path(j["src"]).parent), "preview": bool(j.get("clean"))}


def guide_html():
    from markdown_it import MarkdownIt
    return MarkdownIt("commonmark").enable("table").render((ROOT / "USER_GUIDE.md").read_text())


MANIFEST = dict(name="Voice Cleaner", short_name="Voice Cleaner", start_url="/", scope="/", display="standalone",
                description="Offline speech enhancer", theme_color="#0e0f13", background_color="#0e0f13",
                icons=[dict(src="/icon.png", sizes="512x512", type="image/png", purpose="any"),
                       dict(src="/icon.png", sizes="512x512", type="image/png", purpose="maskable")])
# Service worker: never caches the app (it's local and always fresh); only shows a help page when the server is off.
SW = """const OFF = '/offline';
self.addEventListener('install', e => e.waitUntil(caches.open('vc').then(c => c.add(OFF)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') e.respondWith(fetch(e.request).catch(() => caches.match(OFF)));
});"""
OFFLINE = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><title>Voice Cleaner</title>
<body style="font:16px system-ui;background:#0e0f13;color:#e8e6e1;display:grid;place-items:center;min-height:90vh;
text-align:center;padding:24px"><div><h2>Voice Cleaner isn't running</h2><p style="opacity:.7">Start it first: open
Termux and run <code>vc</code> (or double-click start.command on a Mac), then reload.</p>
<button onclick="location.reload()" style="margin-top:12px;padding:12px 24px;border:0;border-radius:10px;
font-weight:650;background:#e9b44c;color:#17130a">Reload</button></div>"""


def build():
    from fastapi import FastAPI, HTTPException, Request, UploadFile
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

    web = FastAPI()

    def local_only(req: Request):  # paths on this computer are only for this computer, even if VC_HOST opens the port
        if not ipaddress.ip_address(req.client.host).is_loopback:
            raise HTTPException(403, "Folder paths only work on the computer running Voice Cleaner")

    web.get("/")(lambda: FileResponse(ROOT / "assets" / "index.html", headers={"Cache-Control": "no-cache"}))
    for f in ("app.js", "style.css", "icon.png"):
        web.get(f"/{f}")(lambda f=f: FileResponse(ROOT / "assets" / f, headers={"Cache-Control": "no-cache"}))
    web.get("/manifest.json")(lambda: JSONResponse(MANIFEST, media_type="application/manifest+json"))
    web.get("/sw.js")(lambda: Response(SW, media_type="text/javascript", headers={"Cache-Control": "no-cache"}))
    web.get("/offline")(lambda: HTMLResponse(OFFLINE))
    web.get("/api/config")(lambda: dict(controls=CONTROLS, presets=PRESETS, channels=list(CHANNELS), base=BASE,
                                              home=str(Path.home())))
    web.get("/api/guide")(lambda: HTMLResponse(guide_html()))
    web.get("/api/jobs")(lambda: [public(j) for j in JOBS.values()])

    @web.post("/api/pick")
    def pick(req: Request):
        """Open the Mac's folder dialog on this computer; the browser can't see real paths."""
        local_only(req)
        if sys.platform != "darwin":
            raise HTTPException(501, "Type the folder's path, then click Add")
        r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Pick a folder to clean")'],
                           capture_output=True, text=True)
        return {"path": r.stdout.strip() or None}  # None: cancelled

    @web.post("/api/scan")
    async def scan(req: Request):
        """A file or folder path on this computer -> the audio/video files it holds (not earlier *_enhanced outputs)."""
        local_only(req)
        p = Path((await req.json())["path"].strip().strip("'\"")).expanduser()
        if p.is_file():
            return {"files": [str(p)], "folder": False}
        if not p.is_dir():
            raise HTTPException(404, f"Not found: {p}")
        return {"files": [str(f) for f in sorted(p.iterdir()) if f.is_file() and media(f)], "folder": True}

    @web.post("/api/jobs")
    async def queue(req: Request):
        b = await req.json()
        if b.get("paths"):
            local_only(req)
        jobs = [add_job(Path(p["path"]), b["settings"], folder=bool(p.get("folder"))) for p in b.get("paths", [])]
        jobs += [add_job(Path(p), b["settings"], upload=True) for p in b.get("uploads", [])
                 if Path(p).resolve().is_relative_to(OUT)]
        WAKE.set()
        return [public(j) for j in jobs]

    @web.post("/api/upload")
    async def upload(file: UploadFile):
        d = Path(tempfile.mkdtemp(dir=OUT)); dest = d / Path(file.filename).name
        with dest.open("wb") as f:
            shutil.copyfileobj(file.file, f, 1 << 20)
        return {"path": str(dest)}

    @web.delete("/api/jobs/{jid}")
    def remove(jid: str):
        """Drop a queued or finished job (a running one can't be stopped midway) and its preview files."""
        j = JOBS.get(jid)
        if not j or j["status"] == "working":
            raise HTTPException(409, "Still working on this file")
        del JOBS[jid]
        for k in ("clean", "orig") + (("src", "output") if j["upload"] else ()):  # uploads live in OUT; originals never touched
            if j.get(k) and Path(j[k]).resolve().is_relative_to(OUT):
                shutil.rmtree(Path(j[k]).parent, ignore_errors=True)
        return {}

    @web.get("/api/jobs/{jid}/{which}")
    def file(jid: str, which: str):
        """before / after preview audio, or the cleaned file as a download. Only files of known jobs are served."""
        j = JOBS.get(jid)
        path = j and {"before": j.get("orig"), "after": j.get("clean"), "download": j.get("output")}.get(which)
        if not path:
            raise HTTPException(404)
        return FileResponse(path, filename=Path(path).name if which == "download" else None)

    return web


if __name__ == "__main__":
    import webbrowser
    import uvicorn

    threading.Thread(target=worker, daemon=True).start()
    host, port = os.environ.get("VC_HOST", "127.0.0.1"), int(os.environ.get("VC_PORT", 7860))
    if not os.environ.get("VC_NO_BROWSER"):
        threading.Timer(2, webbrowser.open, [f"http://127.0.0.1:{port}"]).start()
    print(f"Voice Cleaner running at http://127.0.0.1:{port}")
    uvicorn.run(build(), host=host, port=port, log_level="warning")
