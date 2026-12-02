"""MCP server: lets an AI agent on this machine clean audio/video files by path.
Add to Claude Code:  claude mcp add voice-cleaner -- /path/to/voice-cleaner/.venv/bin/python /path/to/voice-cleaner/mcp_server.py"""
import mimetypes
from pathlib import Path
from typing import Literal

import anyio
from mcp.server.mcpserver import Context, MCPServer

from enhance import process

# Same as the app's Auto and "Auto — mixed speech & music" buttons
PRESETS = {"auto": dict(music=None, level=0),
           "mixed": dict(music="keep", level=1.0, declick=True, compress=0.2, soften=4)}

server = MCPServer("voice-cleaner")


def media(p):
    return (mimetypes.guess_type(p)[0] or "").split("/")[0] in ("audio", "video") and "_enhanced" not in p.stem


@server.tool()
async def clean_files(paths: list[str], preset: Literal["auto", "mixed"] = "auto", out_dir: str | None = None,
                      fmt: Literal["wav", "flac", "mp3", "opus"] = "wav", ctx: Context = None) -> dict:
    """Clean the speech in audio/video files on this machine, fully offline (~1-2 min per 10 min of media).
    paths: files and/or folders (a folder means every audio/video file directly in it, skipping *_enhanced outputs).
    preset: "auto" for talking only; "mixed" for talking + music + songs (keeps music and singing, cleans the
    voice, evens levels, removes camera clicks and softens harshness during songs). out_dir defaults to each input file's folder.
    fmt applies to audio-only inputs; videos keep their container.
    Returns per file the output path and what auto tuning chose, or the error; one bad file doesn't stop the rest."""
    files = []
    for p in map(lambda s: Path(s).expanduser().resolve(), paths):
        files += sorted(f for f in p.iterdir() if f.is_file() and media(f)) if p.is_dir() else [p]
    results, done = [], [0.0]
    for i, src in enumerate(files):
        def progress(frac, desc=""):  # worker thread; overall progress across files, never going back (MCP rule)
            done[0] = max(done[0], i + min(frac, 0.99))
            anyio.from_thread.run(ctx.report_progress, done[0], len(files), f"{src.name}: {desc}")

        p, notes = dict(PRESETS[preset]), []
        try:
            if not src.is_file():
                raise FileNotFoundError(f"No such file: {src}")
            out = await anyio.to_thread.run_sync(lambda: process(
                src, Path(out_dir).expanduser() if out_dir else src.parent, progress if ctx else None,
                "standard", p.pop("music"), notes, fmt=fmt, **p)[0])
            results.append({"input": str(src), "output": str(out), "notes": notes})
        except Exception as e:
            results.append({"input": str(src), "error": str(e)})
    return {"files": results}


if __name__ == "__main__":
    server.run()
