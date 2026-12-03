"""MCP server: lets an AI agent on this machine clean audio/video files by path.
Add to Claude Code:  claude mcp add voice-cleaner -- /path/to/voice-cleaner/.venv/bin/python /path/to/voice-cleaner/mcp_server.py"""
import shutil
from pathlib import Path
from typing import Literal

import anyio
from mcp.server.mcpserver import Context, MCPServer

from app import job_args, media  # same settings as the app's "Talking only" / "Talking + music & songs" with Auto
from enhance import process

server = MCPServer("voice-cleaner")


@server.tool()
async def clean_files(paths: list[str], preset: Literal["auto", "mixed"] = "auto", out_dir: str | None = None,
                      fmt: Literal["wav", "flac", "mp3", "opus"] = "wav", ctx: Context = None) -> dict:
    """Clean the speech in audio/video files on this machine, fully offline (~1-2 min per 10 min of media).
    paths: files and/or folders (a folder means every audio/video file directly in it, skipping *_enhanced outputs).
    preset: "auto" for talking only; "mixed" for talking + music + songs (keeps music and singing, cleans the
    voice, evens levels, removes camera clicks and softens harshness during songs). out_dir defaults to an "Enhanced" folder inside each given folder,
    or the file's own folder for a file given directly.
    fmt applies to audio-only inputs; videos keep their container.
    Returns per file the output path and what auto tuning chose, or the error; one bad file doesn't stop the rest."""
    files = []  # (source, default output folder)
    for p in map(lambda s: Path(s).expanduser().resolve(), paths):
        files += [(f, p / "Enhanced") for f in sorted(p.iterdir()) if f.is_file() and media(f)] if p.is_dir() else [(p, p.parent)]
    mode, music, opts = job_args(dict(content="speech" if preset == "auto" else "mixed", fmt=fmt))
    results, done = [], [0.0]
    for i, (src, dest) in enumerate(files):
        def progress(frac, desc=""):  # worker thread; overall progress across files, never going back (MCP rule)
            done[0] = max(done[0], i + min(frac, 0.99))
            anyio.from_thread.run(ctx.report_progress, done[0], len(files), f"{src.name}: {desc}")

        notes = []
        try:
            if not src.is_file():
                raise FileNotFoundError(f"No such file: {src}")
            out, clean, _ = await anyio.to_thread.run_sync(lambda: process(
                src, Path(out_dir).expanduser() if out_dir else dest, progress if ctx else None,
                mode, music, notes, **opts))
            shutil.rmtree(clean.parent, ignore_errors=True)  # before/after previews: only the app's player uses them
            results.append({"input": str(src), "output": str(out), "notes": notes})
        except Exception as e:
            results.append({"input": str(src), "error": str(e)})
    return {"files": results}


async def main():
    """server.run(), minus the 2026 protocol: Claude Code 2.1 probes it first, then falls back to the classic
    handshake, which mcp 2.3 refuses once a probe has picked the new protocol. Classic-only answers both."""
    from mcp.server.runner import serve_loop
    from mcp.server.stdio import stdio_server
    low = server._lowlevel_server
    async with stdio_server() as (read, write), low.lifespan(low) as state:
        await serve_loop(low, read, write, lifespan_state=state, init_options=low.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
