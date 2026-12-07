from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


LayoutPreset = Literal["center", "blur", "split"]


class CropRect(BaseModel):
    """Normalized crop rectangle (0.0 to 1.0 relative to source frame)."""

    x: float = Field(0.02, ge=0.0, le=1.0)
    y: float = Field(0.02, ge=0.0, le=1.0)
    w: float = Field(0.28, gt=0.05, le=1.0)
    h: float = Field(0.28, gt=0.05, le=1.0)


class TimelinePoint(BaseModel):
    time: float
    heatmap: float = 0.0
    chat: float = 0.0
    combined: float = 0.0


class HighlightCandidate(BaseModel):
    id: str
    start: float
    end: float
    peak_time: float
    score: float
    heatmap_score: float = 0.0
    chat_score: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    sample_chat: list[str] = Field(default_factory=list)


class AnalyzeRequest(BaseModel):
    url: str
    include_live_chat: bool = True
    clip_duration: int = Field(45, ge=15, le=60)
    max_highlights: int = Field(12, ge=3, le=30)


class AnalyzeResponse(BaseModel):
    video_id: str
    url: str
    title: str
    channel: str
    duration: float
    thumbnail: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    has_heatmap: bool = False
    has_live_chat: bool = False
    timeline: list[TimelinePoint] = Field(default_factory=list)
    highlights: list[HighlightCandidate] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CaptionSettings(BaseModel):
    enabled: bool = True
    model_size: Literal["tiny", "base", "small"] = "base"
    language: Optional[str] = None
    highlight_color: str = "#FFD400"
    font_size: int = Field(58, ge=32, le=96)
    max_words_per_line: int = Field(3, ge=1, le=6)


class ExportClipRequest(BaseModel):
    url: str
    video_id: str
    title: Optional[str] = None
    start: float = Field(..., ge=0.0)
    end: float = Field(..., gt=0.0)
    preset: LayoutPreset = "blur"
    center_offset: float = Field(0.0, ge=-1.0, le=1.0)
    facecam_rect: CropRect = Field(default_factory=CropRect)
    split_ratio: float = Field(0.38, ge=0.25, le=0.55)
    hook_text: Optional[str] = None
    captions: CaptionSettings = Field(default_factory=CaptionSettings)


class JobStatus(BaseModel):
    job_id: str
    status: Literal["queued", "downloading", "transcribing", "rendering", "done", "error"]
    progress: int = Field(0, ge=0, le=100)
    message: str = ""
    output_filename: Optional[str] = None
    output_url: Optional[str] = None
    error: Optional[str] = None
    created_at: float
    duration: Optional[float] = None
