# StreamClipper — YouTube Livestream to Shorts Tool

Local web dashboard to analyze YouTube livestreams (using **Most Replayed** heatmaps and **Live Chat Replay** spikes), extract only the selected timestamp segments, reframe to **9:16** (`1080x1920`), and burn in offline **Whisper** word-by-word captions.

## Features
- **Auto Highlight Detection:** Combines YouTube's Most Replayed heatmap and live chat velocity/hype keywords to rank top moments.
- **Fast Segment Downloads:** Uses `yt-dlp` + `ffmpeg` range downloads so you don't have to download multi-hour VODs.
- **3 Flexible 9:16 Layouts:**
  - **Blur Background:** 16:9 centered over a blurred vertical fill.
  - **Center Crop:** Full-screen 9:16 crop with horizontal pan adjustment.
  - **Facecam + Gameplay Split:** Drag/position the facecam box on a grabbed frame preview to stack facecam on top and gameplay on bottom.
- **Offline Auto-Captions:** Uses `faster-whisper` (`tiny` / `base` / `small`) to burn stylized word-highlighted `.ass` subtitles, plus an optional top hook banner.

## Quick Start
1. Double-click `run.bat` (or run from terminal):
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
   ```
2. Open `http://127.0.0.1:8000` in your browser.
3. Paste a YouTube livestream VOD URL, click **Analyze Stream**, pick or tweak a clip, choose a layout, and click **Export 9:16 Short**.

Exported `.mp4` Shorts are saved in `exports/`.
