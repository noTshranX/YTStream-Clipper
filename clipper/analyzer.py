from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import yt_dlp

from .models import AnalyzeResponse, HighlightCandidate, TimelinePoint


HYPE_PATTERN = re.compile(
    r"\b(clip|clipped|clip it|lol|lmao|lul|kekw|pog|poggers|omg|wtf|insane|crazy|wild|no way|bro|nah|w+)\b|[😂💀🔥😭🤯]",
    re.IGNORECASE,
)


def _extract_chat_text(action: dict[str, Any]) -> str:
    add_action = action.get("addChatItemAction") or {}
    item = add_action.get("item") or {}
    renderer = (
        item.get("liveChatTextMessageRenderer")
        or item.get("liveChatPaidMessageRenderer")
        or {}
    )
    message = renderer.get("message") or {}
    runs = message.get("runs") or []
    parts: list[str] = []
    for run in runs:
        if "text" in run:
            parts.append(run["text"])
        elif "emoji" in run:
            shortcuts = run["emoji"].get("shortcuts") or []
            if shortcuts:
                parts.append(shortcuts[0])
    return "".join(parts).strip()


def _parse_live_chat_file(
    chat_path: Path, duration: float, bin_seconds: float
) -> tuple[list[float], dict[int, list[str]]]:
    """Parse yt-dlp's .live_chat.json (JSONL) into binned hype scores and sample messages."""
    num_bins = max(1, int(math.ceil(duration / bin_seconds)))
    counts = [0.0] * num_bins
    samples: dict[int, list[str]] = {}

    with chat_path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            replay = obj.get("replayChatItemAction")
            if not replay:
                continue

            offset_ms_raw = replay.get("videoOffsetTimeMsec")
            if offset_ms_raw is None:
                continue
            try:
                offset_sec = float(offset_ms_raw) / 1000.0
            except (TypeError, ValueError):
                continue

            if offset_sec < 0 or offset_sec > duration:
                continue

            bin_idx = min(num_bins - 1, int(offset_sec // bin_seconds))
            weight = 1.0

            for sub_action in replay.get("actions") or []:
                text = _extract_chat_text(sub_action)
                if not text:
                    continue
                if HYPE_PATTERN.search(text):
                    weight += 0.85
                bucket = samples.setdefault(bin_idx, [])
                if len(bucket) < 5 and len(text) <= 90:
                    bucket.append(text)

            counts[bin_idx] += weight

    # Robust normalization using 98th percentile so isolated spam spikes don't crush everything else
    non_zero = sorted(c for c in counts if c > 0)
    if not non_zero:
        return [0.0] * num_bins, samples

    p98_idx = min(len(non_zero) - 1, int(len(non_zero) * 0.98))
    scale = max(non_zero[p98_idx], 1.0)
    normalized = [min(1.0, c / scale) for c in counts]
    return normalized, samples


def _fetch_live_chat(url: str, video_id: str, cache_dir: Path) -> Path | None:
    video_cache = cache_dir / video_id
    video_cache.mkdir(parents=True, exist_ok=True)

    existing = list(video_cache.glob("*.live_chat.json"))
    if existing:
        return existing[0]

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "subtitleslangs": ["live_chat"],
        "outtmpl": str(video_cache / "%(id)s.%(ext)s"),
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
    except Exception:
        return None

    found = list(video_cache.glob("*.live_chat.json"))
    return found[0] if found else None


def _bin_heatmap(
    heatmap: list[dict[str, Any]], duration: float, bin_seconds: float
) -> list[float]:
    num_bins = max(1, int(math.ceil(duration / bin_seconds)))
    bins = [0.0] * num_bins
    bin_hits = [0] * num_bins

    for entry in heatmap:
        try:
            start = float(entry.get("start_time", 0.0))
            end = float(entry.get("end_time", start))
            val = float(entry.get("value", 0.0))
        except (TypeError, ValueError):
            continue

        start_idx = max(0, min(num_bins - 1, int(start // bin_seconds)))
        end_idx = max(start_idx, min(num_bins - 1, int(end // bin_seconds)))
        for idx in range(start_idx, end_idx + 1):
            bins[idx] += val
            bin_hits[idx] += 1

    return [
        round(bins[i] / bin_hits[i], 4) if bin_hits[i] > 0 else 0.0
        for i in range(num_bins)
    ]


def _smooth(values: list[float], radius: int = 1) -> list[float]:
    if not values or radius <= 0:
        return list(values)
    out: list[float] = []
    n = len(values)
    for i in range(n):
        lo = max(0, i - radius)
        hi = min(n, i + radius + 1)
        out.append(sum(values[lo:hi]) / (hi - lo))
    return out


def _downsample_timeline(
    heatmap_bins: list[float],
    chat_bins: list[float],
    combined_bins: list[float],
    bin_seconds: float,
    max_points: int = 240,
) -> list[TimelinePoint]:
    n = len(combined_bins)
    if n == 0:
        return []
    step = max(1, math.ceil(n / max_points))
    points: list[TimelinePoint] = []
    for i in range(0, n, step):
        j = min(n, i + step)
        points.append(
            TimelinePoint(
                time=round(i * bin_seconds, 1),
                heatmap=round(max(heatmap_bins[i:j]), 4),
                chat=round(max(chat_bins[i:j]), 4),
                combined=round(max(combined_bins[i:j]), 4),
            )
        )
    return points


def analyze_stream(
    url: str,
    cache_dir: Path,
    include_live_chat: bool = True,
    clip_duration: int = 45,
    max_highlights: int = 12,
) -> AnalyzeResponse:
    """Inspect a YouTube livestream/VOD and rank clip-worthy highlight timestamps."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    video_id = info.get("id") or "unknown"
    title = info.get("title") or "Untitled Stream"
    channel = info.get("channel") or info.get("uploader") or "Unknown Channel"
    duration = float(info.get("duration") or 0.0)
    thumbnail = info.get("thumbnail")
    width = info.get("width")
    height = info.get("height")
    notes: list[str] = []

    if duration <= 0:
        notes.append("Stream duration is unavailable (live streams currently airing may need to finish first or use manual timestamps).")
        return AnalyzeResponse(
            video_id=video_id,
            url=url,
            title=title,
            channel=channel,
            duration=0.0,
            thumbnail=thumbnail,
            width=width,
            height=height,
            notes=notes,
        )

    # Choose a responsive bin size (5s for <=2h, 10s for longer VODs)
    bin_seconds = 5.0 if duration <= 7200 else 10.0
    num_bins = max(1, int(math.ceil(duration / bin_seconds)))

    raw_heatmap = info.get("heatmap") or []
    has_heatmap = len(raw_heatmap) > 0
    heatmap_bins = (
        _bin_heatmap(raw_heatmap, duration, bin_seconds)
        if has_heatmap
        else [0.0] * num_bins
    )

    subtitles = info.get("subtitles") or {}
    has_live_chat = False
    chat_bins = [0.0] * num_bins
    chat_samples: dict[int, list[str]] = {}

    if include_live_chat and "live_chat" in subtitles:
        chat_path = _fetch_live_chat(url, video_id, cache_dir)
        if chat_path and chat_path.exists():
            chat_bins, chat_samples = _parse_live_chat_file(
                chat_path, duration, bin_seconds
            )
            has_live_chat = any(v > 0 for v in chat_bins)

    if not has_heatmap and not has_live_chat:
        notes.append(
            "YouTube did not expose a Most Replayed heatmap or live chat replay for this video. You can still add custom timestamps below and export Shorts."
        )
    elif not has_heatmap:
        notes.append("No Most Replayed heatmap found; highlights ranked from live chat replay spikes.")
    elif not has_live_chat and include_live_chat:
        notes.append("Live chat replay unavailable; highlights ranked from YouTube Most Replayed heatmap.")

    smooth_heat = _smooth(heatmap_bins, radius=1)
    smooth_chat = _smooth(chat_bins, radius=1)

    if has_heatmap and has_live_chat:
        combined = [
            round(0.6 * smooth_heat[i] + 0.4 * smooth_chat[i], 4)
            for i in range(num_bins)
        ]
    elif has_heatmap:
        combined = [round(v, 4) for v in smooth_heat]
    elif has_live_chat:
        combined = [round(v, 4) for v in smooth_chat]
    else:
        combined = [0.0] * num_bins

    # Pick top non-overlapping peaks
    highlights: list[HighlightCandidate] = []
    if has_heatmap or has_live_chat:
        ranked_indices = sorted(
            range(num_bins), key=lambda i: combined[i], reverse=True
        )
        min_gap_sec = max(float(clip_duration), 25.0)
        selected_peaks: list[float] = []

        for idx in ranked_indices:
            if combined[idx] <= 0.05:
                break
            peak_time = (idx + 0.5) * bin_seconds
            # Skip first 10 seconds if trivial intro unless very strong
            if any(abs(peak_time - p) < min_gap_sec for p in selected_peaks):
                continue

            selected_peaks.append(peak_time)
            # Bias slightly before the peak so build-up + reaction are captured
            pre_lead = clip_duration * 0.42
            start = max(0.0, round(peak_time - pre_lead, 1))
            end = min(duration, round(start + clip_duration, 1))
            if end - start < min(15.0, duration):
                start = max(0.0, round(end - clip_duration, 1))

            reasons: list[str] = []
            h_val = round(smooth_heat[idx], 3)
            c_val = round(smooth_chat[idx], 3)
            if h_val >= 0.45:
                reasons.append("Most Replayed Spike")
            if c_val >= 0.45:
                reasons.append("Live Chat Surge")
            if not reasons:
                reasons.append("Notable Activity")

            nearby_chat: list[str] = []
            for offset in (-1, 0, 1):
                nearby_chat.extend(chat_samples.get(idx + offset, []))
            nearby_chat = nearby_chat[:4]

            highlights.append(
                HighlightCandidate(
                    id=f"hl_{len(highlights) + 1}",
                    start=start,
                    end=end,
                    peak_time=round(peak_time, 1),
                    score=round(combined[idx] * 100, 1),
                    heatmap_score=round(h_val * 100, 1),
                    chat_score=round(c_val * 100, 1),
                    reasons=reasons,
                    sample_chat=nearby_chat,
                )
            )
            if len(highlights) >= max_highlights:
                break

    timeline = _downsample_timeline(
        heatmap_bins, chat_bins, combined, bin_seconds
    )

    return AnalyzeResponse(
        video_id=video_id,
        url=url,
        title=title,
        channel=channel,
        duration=duration,
        thumbnail=thumbnail,
        width=width,
        height=height,
        has_heatmap=has_heatmap,
        has_live_chat=has_live_chat,
        timeline=timeline,
        highlights=highlights,
        notes=notes,
    )
