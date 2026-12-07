from __future__ import annotations

import subprocess
from pathlib import Path

from .models import ExportClipRequest


def _even(n: float) -> int:
    val = int(round(n))
    return val if val % 2 == 0 else val - 1


def _escape_ass(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("\n", "\\N")
    )


def append_hook_to_ass(
    ass_path: Path, hook_text: str, duration: float
) -> None:
    """Create or append a top hook banner in an ASS file."""
    safe_hook = _escape_ass(hook_text.strip())
    if not safe_hook:
        return

    end_hrs = int(duration // 3600)
    end_mins = int((duration % 3600) // 60)
    end_secs = duration % 60
    end_ts = f"{end_hrs}:{end_mins:02d}:{end_secs:05.2f}"

    hook_style = (
        "Style: Hook,Arial,54,&H00FFFFFF&,&H00FFFFFF&,&H00000000&,&HC8000000&,"
        "-1,0,0,0,100,100,0,0,3,18,0,8,70,70,150,1\n"
    )
    hook_event = f"Dialogue: 1,0:00:00.00,{end_ts},Hook,,0,0,0,,{safe_hook}\n"

    if ass_path.exists():
        content = ass_path.read_text(encoding="utf-8")
        content = content.replace("[Events]\n", f"{hook_style}\n[Events]\n", 1)
        content += hook_event
        ass_path.write_text(content, encoding="utf-8")
    else:
        content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{hook_style}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{hook_event}"""
        ass_path.write_text(content, encoding="utf-8")


def probe_duration(media_path: Path) -> float:
    try:
        import av

        with av.open(str(media_path)) as container:
            if container.duration is not None:
                return max(0.0, float(container.duration) / 1_000_000.0)
    except Exception:
        pass

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return max(0.0, float(res.stdout.strip()))
    except (ValueError, OSError):
        return 0.0


def render_short(
    source_path: Path,
    output_path: Path,
    req: ExportClipRequest,
    ass_path: Path | None = None,
) -> Path:
    """Render a 1080x1920 YouTube Short using the requested layout preset and optional ASS overlay."""
    work_dir = source_path.parent
    output_path.parent.mkdir(parents=True, exist_ok=True)

    duration = probe_duration(source_path) or max(1.0, req.end - req.start)
    if req.hook_text and req.hook_text.strip():
        target_ass = ass_path or (work_dir / "overlay.ass")
        append_hook_to_ass(target_ass, req.hook_text, duration)
        ass_path = target_ass

    if req.preset == "center":
        offset_factor = max(0.0, min(1.0, 0.5 + 0.5 * req.center_offset))
        base_filter = (
            f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920:(iw-1080)*{offset_factor:.4f}:(ih-1920)/2,setsar=1[base]"
        )
    elif req.preset == "blur":
        base_filter = (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,gblur=sigma=32,eq=brightness=-0.10:saturation=1.12[bg_blur];"
            "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fg_scaled];"
            "[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1[base]"
        )
    elif req.preset == "split":
        top_h = max(360, min(1100, _even(1920 * req.split_ratio)))
        bot_h = 1920 - top_h
        rect = req.facecam_rect
        rx = max(0.0, min(0.95, rect.x))
        ry = max(0.0, min(0.95, rect.y))
        rw = max(0.05, min(1.0 - rx, rect.w))
        rh = max(0.05, min(1.0 - ry, rect.h))
        base_filter = (
            "[0:v]split=2[cam_src][main_src];"
            f"[cam_src]crop=iw*{rw:.4f}:ih*{rh:.4f}:iw*{rx:.4f}:ih*{ry:.4f},"
            f"scale=1080:{top_h}:force_original_aspect_ratio=increase,"
            f"crop=1080:{top_h},setsar=1[cam];"
            f"[main_src]scale=1080:{bot_h}:force_original_aspect_ratio=increase,"
            f"crop=1080:{bot_h},setsar=1[main];"
            "[cam][main]vstack=inputs=2[base]"
        )
    else:
        raise ValueError(f"Unknown preset: {req.preset}")

    if ass_path and ass_path.exists():
        filter_complex = f"{base_filter};[base]ass={ass_path.name}[vout]"
    else:
        filter_complex = f"{base_filter};[base]null[vout]"

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        source_path.name,
        "-filter_complex",
        filter_complex,
        "-map",
        "[vout]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-r",
        "30",
        "-movflags",
        "+faststart",
        str(output_path.resolve()),
    ]

    res = subprocess.run(
        cmd,
        cwd=str(work_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if res.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"FFmpeg render failed:\n{res.stderr[-800:]}")
    return output_path
