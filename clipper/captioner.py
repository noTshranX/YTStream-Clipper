from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .models import CaptionSettings


_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, Any] = {}


@dataclass
class WordTiming:
    text: str
    start: float
    end: float


def _hex_to_ass_bgr(hex_color: str) -> str:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return "&H0000D4FF&"
    r, g, b = cleaned[0:2], cleaned[2:4], cleaned[4:6]
    return f"&H00{b.upper()}{g.upper()}{r.upper()}&"


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 0
        secs += 1
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _get_whisper_model(model_size: str):
    with _MODEL_LOCK:
        if model_size in _MODEL_CACHE:
            return _MODEL_CACHE[model_size]

        from faster_whisper import WhisperModel
        import ctranslate2

        use_cuda = False
        try:
            use_cuda = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            use_cuda = False

        if use_cuda:
            try:
                model = WhisperModel(model_size, device="cuda", compute_type="float16")
                _MODEL_CACHE[model_size] = model
                return model
            except Exception:
                pass

        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        _MODEL_CACHE[model_size] = model
        return model


def _decode_audio_ffmpeg(media_path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Decode audio stream to 16kHz mono float32 numpy array via FFmpeg."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-threads",
        "0",
        "-i",
        str(media_path),
        "-f",
        "s16le",
        "-ac",
        "1",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "pipe:1",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0 or not res.stdout:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(res.stdout, np.int16).flatten().astype(np.float32) / 32768.0


def transcribe_words(
    media_path: Path,
    settings: CaptionSettings,
) -> list[WordTiming]:
    """Transcribe word-level timestamps using faster-whisper."""
    audio = _decode_audio_ffmpeg(media_path)
    if audio.size == 0:
        return []

    model = _get_whisper_model(settings.model_size)
    segments, _ = model.transcribe(
        audio,
        language=settings.language or None,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
    )

    words: list[WordTiming] = []
    for seg in segments:
        if not getattr(seg, "words", None):
            text = (seg.text or "").strip()
            if text:
                words.append(WordTiming(text=text, start=float(seg.start), end=float(seg.end)))
            continue
        for w in seg.words:
            token = (w.word or "").strip()
            if not token:
                continue
            start = float(w.start)
            end = max(start + 0.06, float(w.end))
            words.append(WordTiming(text=token, start=start, end=end))
    return words


def _group_phrases(words: list[WordTiming], max_words: int) -> list[list[WordTiming]]:
    if not words:
        return []
    phrases: list[list[WordTiming]] = []
    current: list[WordTiming] = []

    for w in words:
        if current:
            gap = w.start - current[-1].end
            prev_ended_sentence = current[-1].text.endswith((".", "!", "?"))
            char_len = sum(len(x.text) + 1 for x in current) + len(w.text)
            if (
                len(current) >= max_words
                or gap > 0.45
                or prev_ended_sentence
                or char_len > 26
            ):
                phrases.append(current)
                current = []
        current.append(w)

    if current:
        phrases.append(current)
    return phrases


def write_ass_captions(
    words: list[WordTiming],
    ass_path: Path,
    settings: CaptionSettings,
) -> Path:
    """Write punchy Shorts-style ASS subtitles with per-word highlight pop."""
    highlight_bgr = _hex_to_ass_bgr(settings.highlight_color)
    base_white = "&H00FFFFFF&"
    font_size = settings.font_size

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Shorts,Arial,{font_size},{base_white},{highlight_bgr},&H00000000&,&H96000000&,-1,0,0,0,100,100,0,0,1,5,2,2,60,60,410,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    phrases = _group_phrases(words, settings.max_words_per_line)
    lines: list[str] = [header]

    for p_idx, phrase in enumerate(phrases):
        next_phrase_start = (
            phrases[p_idx + 1][0].start if p_idx + 1 < len(phrases) else phrase[-1].end + 0.25
        )
        for w_idx, active_word in enumerate(phrase):
            w_start = active_word.start
            if w_idx + 1 < len(phrase):
                w_end = max(w_start + 0.06, phrase[w_idx + 1].start)
            else:
                w_end = min(active_word.end + 0.18, next_phrase_start)
                w_end = max(w_start + 0.08, w_end)

            rendered_tokens: list[str] = []
            for j, tok in enumerate(phrase):
                safe_tok = _escape_ass(tok.text.upper())
                if j == w_idx:
                    rendered_tokens.append(
                        f"{{\\c{highlight_bgr}\\fscx110\\fscy110}}{safe_tok}{{\\c{base_white}\\fscx100\\fscy100}}"
                    )
                else:
                    rendered_tokens.append(safe_tok)

            text = " ".join(rendered_tokens)
            lines.append(
                f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Shorts,,0,0,0,,{text}\n"
            )

    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path
