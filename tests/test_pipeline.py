from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PATH"] = f"{ROOT / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"

import app as web_app
from clipper.analyzer import _bin_heatmap, _parse_live_chat_file
from clipper.captioner import WordTiming, _decode_audio_ffmpeg, write_ass_captions
from clipper.models import CaptionSettings, CropRect, ExportClipRequest
from clipper.renderer import probe_duration, render_short


def test_health_and_static():
    client = TestClient(web_app.app)
    res = client.get("/")
    assert res.status_code == 200
    assert "StreamClipper" in res.text

    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert health["ffmpeg"] is True


def test_render_all_presets(tmp_path: Path):
    src = tmp_path / "sample.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=1280x720:rate=30:duration=2",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(src),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    decoded_audio = _decode_audio_ffmpeg(src)
    assert decoded_audio.ndim == 1
    assert decoded_audio.size >= 16000 * 1.5

    words = [
        WordTiming(text="Hello", start=0.1, end=0.6),
        WordTiming(text="world", start=0.6, end=1.2),
        WordTiming(text="chat", start=1.2, end=1.8),
    ]
    ass_path = write_ass_captions(
        words,
        tmp_path / "captions.ass",
        CaptionSettings(enabled=True, font_size=56),
    )
    assert ass_path.exists()

    for preset in ("center", "blur", "split"):
        out = tmp_path / f"out_{preset}.mp4"
        req = ExportClipRequest(
            url="https://youtube.com/watch?v=demo",
            video_id="demo",
            title="Demo",
            start=0.0,
            end=2.0,
            preset=preset,
            center_offset=0.25,
            facecam_rect=CropRect(x=0.02, y=0.02, w=0.26, h=0.28),
            split_ratio=0.38,
            hook_text="Wait for it",
            captions=CaptionSettings(enabled=True),
        )
        render_short(src, out, req, ass_path=ass_path)
        assert out.exists()
        assert out.stat().st_size > 1000
        dur = probe_duration(out)
        assert 1.5 <= dur <= 2.5


def test_analyzer_helpers(tmp_path: Path):
    heatmap = [
        {"start_time": 0.0, "end_time": 10.0, "value": 0.2},
        {"start_time": 10.0, "end_time": 20.0, "value": 0.95},
        {"start_time": 20.0, "end_time": 30.0, "value": 0.1},
    ]
    binned = _bin_heatmap(heatmap, duration=30.0, bin_seconds=5.0)
    assert len(binned) == 6
    assert binned[2] > binned[0]

    chat_file = tmp_path / "demo.live_chat.json"
    chat_file.write_text(
        "\n".join(
            [
                '{"replayChatItemAction":{"videoOffsetTimeMsec":"12000","actions":[{"addChatItemAction":{"item":{"liveChatTextMessageRenderer":{"message":{"runs":[{"text":"CLIP IT OMG"}]}}}}}]}}',
                '{"replayChatItemAction":{"videoOffsetTimeMsec":"13000","actions":[{"addChatItemAction":{"item":{"liveChatTextMessageRenderer":{"message":{"runs":[{"text":"LUL insane"}]}}}}}]}}',
                '{"replayChatItemAction":{"videoOffsetTimeMsec":"2000","actions":[{"addChatItemAction":{"item":{"liveChatTextMessageRenderer":{"message":{"runs":[{"text":"hi"}]}}}}}]}}',
            ]
        ),
        encoding="utf-8",
    )
    scores, samples = _parse_live_chat_file(chat_file, duration=30.0, bin_seconds=5.0)
    assert len(scores) == 6
    assert scores[2] > scores[0]
    assert any("CLIP IT OMG" in s for s in samples.get(2, []))


if __name__ == "__main__":
    import tempfile

    test_health_and_static()
    with tempfile.TemporaryDirectory() as td:
        test_render_all_presets(Path(td))
        test_analyzer_helpers(Path(td))
    print("ALL_PIPELINE_TESTS_PASSED")
