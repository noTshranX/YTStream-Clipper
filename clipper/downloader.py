from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable

import yt_dlp


def download_segment(
    url: str,
    start: float,
    end: float,
    output_dir: Path,
    stem: str = "source",
    progress_cb: Callable[[int, str], None] | None = None,
) -> Path:
    """Download only the requested [start, end] range using yt-dlp + ffmpeg."""
    output_dir.mkdir(parents=True, exist_ok=True)
    for existing in output_dir.glob(f"{stem}.*"):
        existing.unlink(missing_ok=True)

    def _hook(d: dict) -> None:
        if progress_cb is None:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            if total > 0:
                pct = min(35, 5 + int((downloaded / total) * 30))
                progress_cb(pct, "Downloading stream segment...")

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "merge_output_format": "mp4",
        "download_ranges": yt_dlp.utils.download_range_func(None, [(start, end)]),
        "force_keyframes_at_cuts": True,
        "outtmpl": str(output_dir / f"{stem}.%(ext)s"),
        "progress_hooks": [_hook],
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    mp4_path = output_dir / f"{stem}.mp4"
    if mp4_path.exists():
        return mp4_path

    candidates = [p for p in output_dir.glob(f"{stem}.*") if p.is_file()]
    if not candidates:
        raise RuntimeError("yt-dlp did not produce a downloaded video segment.")
    return candidates[0]


def grab_preview_frame(
    url: str,
    timestamp: float,
    output_path: Path,
) -> Path:
    """Grab a single JPEG frame at timestamp directly via stream URL + ffmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        return output_path

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestvideo[height<=1080][ext=mp4]/best[height<=1080]/best",
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    stream_url = info.get("url")
    if not stream_url:
        formats = info.get("formats") or []
        video_formats = [
            f for f in formats if f.get("url") and f.get("vcodec") != "none"
        ]
        if video_formats:
            stream_url = video_formats[-1]["url"]

    if not stream_url:
        raise RuntimeError("Could not resolve direct stream URL for frame preview.")

    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{max(0.0, timestamp):.2f}",
        "-i",
        stream_url,
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(output_path),
    ]
    res = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=45,
    )
    if res.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"FFmpeg frame capture failed: {res.stderr[-400:]}")
    return output_path
