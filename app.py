from __future__ import annotations

import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from clipper.analyzer import analyze_stream
from clipper.captioner import transcribe_words, write_ass_captions
from clipper.downloader import download_segment, grab_preview_frame
from clipper.models import AnalyzeRequest, AnalyzeResponse, ExportClipRequest, JobStatus
from clipper.renderer import probe_duration, render_short

BASE_DIR = Path(__file__).resolve().parent
BIN_DIR = BASE_DIR / "bin"
STATIC_DIR = BASE_DIR / "static"
CACHE_DIR = BASE_DIR / "cache"
WORK_DIR = BASE_DIR / "work"
EXPORTS_DIR = BASE_DIR / "exports"

if BIN_DIR.exists():
    os.environ["PATH"] = f"{BIN_DIR}{os.pathsep}{os.environ.get('PATH', '')}"


def _ensure_ffmpeg() -> None:
    if shutil.which("ffmpeg"):
        return
    try:
        import imageio_ffmpeg

        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if src.exists():
            BIN_DIR.mkdir(parents=True, exist_ok=True)
            dst = BIN_DIR / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
            shutil.copy2(src, dst)
            os.environ["PATH"] = f"{BIN_DIR}{os.pathsep}{os.environ.get('PATH', '')}"
    except Exception:
        pass


_ensure_ffmpeg()

for d in (STATIC_DIR, CACHE_DIR, WORK_DIR, EXPORTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="YouTube Livestream Shorts Clipper")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")
app.mount("/cache", StaticFiles(directory=str(CACHE_DIR)), name="cache")

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, JobStatus] = {}
_EXECUTOR = ThreadPoolExecutor(max_workers=2)


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_")
    return cleaned[:48] or "clip"


def _update_job(job_id: str, **updates) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        _JOBS[job_id] = job.model_copy(update=updates)


def _run_export_job(job_id: str, req: ExportClipRequest) -> None:
    job_work = WORK_DIR / job_id
    job_work.mkdir(parents=True, exist_ok=True)

    try:
        _update_job(job_id, status="downloading", progress=5, message="Downloading clip segment...")

        def on_dl_progress(pct: int, msg: str) -> None:
            _update_job(job_id, status="downloading", progress=pct, message=msg)

        source_path = download_segment(
            url=req.url,
            start=req.start,
            end=req.end,
            output_dir=job_work,
            stem="source",
            progress_cb=on_dl_progress,
        )

        ass_path: Path | None = None
        if req.captions.enabled:
            _update_job(
                job_id,
                status="transcribing",
                progress=42,
                message=f"Transcribing audio with Whisper ({req.captions.model_size})...",
            )
            words = transcribe_words(source_path, req.captions)
            if words:
                ass_path = write_ass_captions(
                    words,
                    job_work / "captions.ass",
                    req.captions,
                )

        _update_job(
            job_id,
            status="rendering",
            progress=72,
            message=f"Rendering 9:16 Short ({req.preset} layout)...",
        )

        safe_title = _slugify(req.title or req.video_id)
        ts_tag = f"{int(req.start)}s_{int(req.end)}s"
        out_name = f"{safe_title}_{ts_tag}_{req.preset}_{job_id[:6]}.mp4"
        out_path = EXPORTS_DIR / out_name

        render_short(
            source_path=source_path,
            output_path=out_path,
            req=req,
            ass_path=ass_path,
        )

        actual_duration = probe_duration(out_path) or round(req.end - req.start, 1)
        _update_job(
            job_id,
            status="done",
            progress=100,
            message="Short ready!",
            output_filename=out_name,
            output_url=f"/exports/{out_name}",
            duration=round(actual_duration, 1),
        )
    except Exception as exc:
        _update_job(
            job_id,
            status="error",
            progress=100,
            message="Export failed",
            error=str(exc),
        )
    finally:
        shutil.rmtree(job_work, ignore_errors=True)


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    ffmpeg_ok = shutil.which("ffmpeg") is not None
    return {
        "ok": ffmpeg_ok,
        "ffmpeg": ffmpeg_ok,
    }


@app.post("/api/analyze", response_model=AnalyzeResponse)
def api_analyze(req: AnalyzeRequest):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Please enter a YouTube URL.")
    try:
        return analyze_stream(
            url=url,
            cache_dir=CACHE_DIR,
            include_live_chat=req.include_live_chat,
            clip_duration=req.clip_duration,
            max_highlights=req.max_highlights,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to analyze URL: {exc}") from exc


@app.get("/api/preview-frame")
def api_preview_frame(
    url: str = Query(...),
    video_id: str = Query(...),
    t: float = Query(0.0, ge=0.0),
):
    safe_vid = _slugify(video_id)
    frame_name = f"frame_{int(round(t))}.jpg"
    out_path = CACHE_DIR / safe_vid / frame_name
    try:
        grab_preview_frame(url=url, timestamp=t, output_path=out_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"frame_url": f"/cache/{safe_vid}/{frame_name}"}


@app.post("/api/export", response_model=JobStatus)
def api_export(req: ExportClipRequest):
    if req.end <= req.start:
        raise HTTPException(status_code=400, detail="End time must be after start time.")
    if (req.end - req.start) > 180:
        raise HTTPException(status_code=400, detail="Shorts clips must be 180 seconds or shorter.")

    job_id = uuid.uuid4().hex[:12]
    job = JobStatus(
        job_id=job_id,
        status="queued",
        progress=0,
        message="Queued for processing...",
        created_at=time.time(),
    )
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    _EXECUTOR.submit(_run_export_job, job_id, req)
    return job


@app.get("/api/jobs", response_model=list[JobStatus])
def api_list_jobs():
    with _JOBS_LOCK:
        jobs = sorted(_JOBS.values(), key=lambda j: j.created_at, reverse=True)
    return jobs


@app.get("/api/jobs/{job_id}", response_model=JobStatus)
def api_get_job(job_id: str):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.get("/api/exports")
def api_list_exports():
    files = sorted(
        EXPORTS_DIR.glob("*.mp4"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [
        {
            "filename": p.name,
            "url": f"/exports/{p.name}",
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
            "modified_at": p.stat().st_mtime,
        }
        for p in files
    ]


@app.delete("/api/exports/{filename}")
def api_delete_export(filename: str):
    safe_name = os.path.basename(filename)
    target = EXPORTS_DIR / safe_name
    if not target.exists() or target.suffix.lower() != ".mp4":
        raise HTTPException(status_code=404, detail="Export file not found.")
    target.unlink()
    return {"deleted": safe_name}
