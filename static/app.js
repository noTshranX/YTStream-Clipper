const state = {
  stream: null,
  highlights: [],
  selectedId: null,
  preset: "blur",
  previewImg: null,
  pollTimer: null,
};

const el = (id) => document.getElementById(id);

function formatHMS(sec) {
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return [h, m, rem].map((v) => String(v).padStart(2, "0")).join(":");
}

function parseHMS(text) {
  const clean = String(text || "").trim();
  if (!clean) return 0;
  if (/^\d+(\.\d+)?$/.test(clean)) return parseFloat(clean);
  const parts = clean.split(":").map(Number);
  if (parts.some(Number.isNaN)) return 0;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return parts[0] || 0;
}

function setAnalyzeStatus(msg, isError = false) {
  const banner = el("analyzeStatus");
  if (!msg) {
    banner.classList.add("hidden");
    banner.textContent = "";
    return;
  }
  banner.textContent = msg;
  banner.classList.toggle("error", isError);
  banner.classList.remove("hidden");
}

async function checkHealth() {
  const badge = el("healthBadge");
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    if (data.ok) {
      badge.textContent = "FFmpeg Ready";
      badge.className = "health-badge ok";
    } else {
      badge.textContent = "FFmpeg Missing";
      badge.className = "health-badge err";
    }
  } catch {
    badge.textContent = "Server Offline";
    badge.className = "health-badge err";
  }
}

function drawTimeline() {
  const canvas = el("timelineCanvas");
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  ctx.fillStyle = "#0b0f14";
  ctx.fillRect(0, 0, w, h);

  const stream = state.stream;
  if (!stream || !stream.timeline || stream.timeline.length === 0 || stream.duration <= 0) {
    ctx.fillStyle = "#8b949e";
    ctx.font = "13px sans-serif";
    ctx.fillText("No timeline activity curve available — use + Custom Clip to pick timestamps.", 18, h / 2);
    return;
  }

  const pts = stream.timeline;
  const padB = 22;
  const plotH = h - padB - 12;

  const drawCurve = (key, color, fillAlpha) => {
    ctx.beginPath();
    pts.forEach((p, idx) => {
      const x = (p.time / stream.duration) * w;
      const y = h - padB - Math.min(1, p[key]) * plotH;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.lineTo(w, h - padB);
    ctx.lineTo(0, h - padB);
    ctx.closePath();
    ctx.fillStyle = fillAlpha;
    ctx.fill();
  };

  if (stream.has_heatmap) {
    drawCurve("heatmap", "#38bdf8", "rgba(56, 189, 248, 0.14)");
  }
  if (stream.has_live_chat) {
    drawCurve("chat", "#f59e0b", "rgba(245, 158, 11, 0.14)");
  }

  // Highlight markers
  state.highlights.forEach((hl) => {
    const x1 = (hl.start / stream.duration) * w;
    const x2 = (hl.end / stream.duration) * w;
    const isSelected = hl.id === state.selectedId;
    ctx.fillStyle = isSelected ? "rgba(255, 59, 92, 0.32)" : "rgba(255, 255, 255, 0.10)";
    ctx.fillRect(x1, 4, Math.max(4, x2 - x1), h - padB - 4);
    if (isSelected) {
      ctx.strokeStyle = "#ff3b5c";
      ctx.lineWidth = 2;
      ctx.strokeRect(x1, 4, Math.max(4, x2 - x1), h - padB - 4);
    }
  });

  // Time axis labels
  ctx.fillStyle = "#8b949e";
  ctx.font = "11px sans-serif";
  for (let i = 0; i <= 4; i++) {
    const t = (stream.duration * i) / 4;
    const x = Math.min(w - 58, Math.max(4, (w * i) / 4));
    ctx.fillText(formatHMS(t), x, h - 6);
  }
}

function renderHighlights() {
  const list = el("highlightsList");
  list.innerHTML = "";

  if (state.highlights.length === 0) {
    const empty = document.createElement("div");
    empty.className = "muted";
    empty.textContent = "No automatic peaks found. Click '+ Custom Clip' to add any timestamp range.";
    list.appendChild(empty);
    return;
  }

  state.highlights.forEach((hl) => {
    const card = document.createElement("div");
    card.className = `highlight-item ${hl.id === state.selectedId ? "active" : ""}`;
    card.onclick = () => selectHighlight(hl.id);

    const tagsHtml = (hl.reasons || [])
      .map((r) => `<span class="hl-tag">${r}</span>`)
      .join("");
    const chatHtml = (hl.sample_chat || []).length
      ? `<div class="hl-chat">💬 ${hl.sample_chat.join(" · ")}</div>`
      : "";

    card.innerHTML = `
      <div class="hl-top">
        <span class="hl-time">${formatHMS(hl.start)} → ${formatHMS(hl.end)}</span>
        <span class="hl-score">${Math.round(hl.score)} pts</span>
      </div>
      <div class="hl-tags">${tagsHtml}</div>
      ${chatHtml}
    `;
    list.appendChild(card);
  });
}

function selectHighlight(id) {
  const hl = state.highlights.find((item) => item.id === id);
  if (!hl) return;
  state.selectedId = id;
  el("startInput").value = formatHMS(hl.start);
  el("endInput").value = formatHMS(hl.end);
  el("activeClipBadge").textContent = `${formatHMS(hl.start)} – ${formatHMS(hl.end)}`;
  updateClipLength();
  renderHighlights();
  drawTimeline();
}

function updateClipLength() {
  const start = parseHMS(el("startInput").value);
  const end = parseHMS(el("endInput").value);
  const diff = Math.max(0, end - start);
  el("clipLenText").textContent = `${diff.toFixed(1)}s`;
  el("activeClipBadge").textContent = `${formatHMS(start)} – ${formatHMS(end)}`;

  const hl = state.highlights.find((item) => item.id === state.selectedId);
  if (hl) {
    hl.start = start;
    hl.end = end;
    drawTimeline();
  }
}

function getCamRect() {
  return {
    x: parseFloat(el("camX").value) || 0.02,
    y: parseFloat(el("camY").value) || 0.02,
    w: parseFloat(el("camW").value) || 0.26,
    h: parseFloat(el("camH").value) || 0.28,
  };
}

function syncFacecamOverlay() {
  const overlay = el("facecamOverlay");
  if (state.preset !== "split") {
    overlay.classList.add("hidden");
    return;
  }
  overlay.classList.remove("hidden");
  const r = getCamRect();
  overlay.style.left = `${r.x * 100}%`;
  overlay.style.top = `${r.y * 100}%`;
  overlay.style.width = `${r.w * 100}%`;
  overlay.style.height = `${r.h * 100}%`;
}

function renderShortPreview() {
  const canvas = el("shortPreviewCanvas");
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#090c10";
  ctx.fillRect(0, 0, W, H);

  const img = state.previewImg;
  if (img && img.complete && img.naturalWidth > 0) {
    const iw = img.naturalWidth;
    const ih = img.naturalHeight;

    if (state.preset === "center") {
      const pan = parseFloat(el("panSlider").value) || 0;
      const cropW = ih * (9 / 16);
      const maxX = Math.max(0, iw - cropW);
      const sx = maxX * (0.5 + 0.5 * pan);
      ctx.drawImage(img, sx, 0, cropW, ih, 0, 0, W, H);
    } else if (state.preset === "blur") {
      // Blurred background fill
      ctx.save();
      ctx.filter = "blur(8px) brightness(0.75)";
      const scaleBg = Math.max(W / iw, H / ih);
      const bgW = iw * scaleBg;
      const bgH = ih * scaleBg;
      ctx.drawImage(img, (W - bgW) / 2, (H - bgH) / 2, bgW, bgH);
      ctx.restore();

      // Centered sharp foreground
      const fgH = W * (ih / iw);
      ctx.drawImage(img, 0, (H - fgH) / 2, W, fgH);
    } else if (state.preset === "split") {
      const ratio = parseFloat(el("splitRatioSlider").value) || 0.38;
      const topH = Math.round(H * ratio);
      const botH = H - topH;
      const r = getCamRect();

      // Draw facecam top (cover fill)
      const camSx = r.x * iw;
      const camSy = r.y * ih;
      const camSw = r.w * iw;
      const camSh = r.h * ih;
      const camTargetRatio = W / topH;
      const camSrcRatio = camSw / camSh;
      let cx = camSx, cy = camSy, cw = camSw, ch = camSh;
      if (camSrcRatio > camTargetRatio) {
        cw = camSh * camTargetRatio;
        cx = camSx + (camSw - cw) / 2;
      } else {
        ch = camSw / camTargetRatio;
        cy = camSy + (camSh - ch) / 2;
      }
      ctx.drawImage(img, cx, cy, cw, ch, 0, 0, W, topH);

      // Draw gameplay bottom (cover fill)
      const mainTargetRatio = W / botH;
      const mainSrcRatio = iw / ih;
      let mx = 0, my = 0, mw = iw, mh = ih;
      if (mainSrcRatio > mainTargetRatio) {
        mw = ih * mainTargetRatio;
        mx = (iw - mw) / 2;
      } else {
        mh = iw / mainTargetRatio;
        my = (ih - mh) / 2;
      }
      ctx.drawImage(img, mx, my, mw, mh, 0, topH, W, botH);
    }
  } else {
    ctx.fillStyle = "#161b22";
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = "#8b949e";
    ctx.font = "11px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(state.preset.toUpperCase() + " 9:16", W / 2, H / 2);
  }

  // Simulated hook text
  const hook = el("hookTextInput").value.trim();
  if (hook) {
    ctx.fillStyle = "rgba(0,0,0,0.75)";
    ctx.fillRect(14, 18, W - 28, 26);
    ctx.fillStyle = "#fff";
    ctx.font = "bold 9px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(hook.slice(0, 28), W / 2, 34);
  }

  // Simulated captions
  if (el("captionsEnabled").checked) {
    ctx.font = "bold 11px sans-serif";
    ctx.textAlign = "center";
    ctx.strokeStyle = "#000";
    ctx.lineWidth = 3;
    const sample = "SAMPLE CAPTIONS";
    ctx.strokeText(sample, W / 2, H - 68);
    ctx.fillStyle = el("captionColor").value || "#FFD400";
    ctx.fillText(sample, W / 2, H - 68);
  }
}

function setPreset(preset) {
  state.preset = preset;
  document.querySelectorAll(".preset-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.preset === preset);
  });
  el("centerControls").classList.toggle("hidden", preset !== "center");
  el("splitControls").classList.toggle("hidden", preset !== "split");
  syncFacecamOverlay();
  renderShortPreview();
}

async function analyzeStream(e) {
  e.preventDefault();
  const url = el("urlInput").value.trim();
  if (!url) return;

  el("analyzeBtn").disabled = true;
  el("analyzeBtn").textContent = "Analyzing...";
  setAnalyzeStatus("Fetching YouTube metadata, heatmap, and live chat replay...");

  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url,
        include_live_chat: el("includeChatInput").checked,
        clip_duration: parseInt(el("clipDurationSelect").value, 10) || 45,
        max_highlights: 12,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Analyze failed");

    state.stream = data;
    state.highlights = data.highlights || [];
    state.previewImg = null;
    el("sourceFrameImg").classList.add("hidden");
    el("sourcePlaceholder").classList.remove("hidden");

    el("streamTitle").textContent = data.title;
    el("streamChannel").textContent = data.channel;
    el("streamDuration").textContent = formatHMS(data.duration);
    if (data.thumbnail) el("streamThumb").src = data.thumbnail;
    el("heatmapBadge").classList.toggle("hidden", !data.has_heatmap);
    el("chatBadge").classList.toggle("hidden", !data.has_live_chat);
    el("streamNotes").textContent = (data.notes || []).join(" ");

    el("streamSection").classList.remove("hidden");
    el("workspaceSection").classList.remove("hidden");
    setAnalyzeStatus("");

    if (state.highlights.length > 0) {
      selectHighlight(state.highlights[0].id);
    } else {
      addCustomClip(0);
    }
    drawTimeline();
    renderShortPreview();
  } catch (err) {
    setAnalyzeStatus(err.message, true);
  } finally {
    el("analyzeBtn").disabled = false;
    el("analyzeBtn").textContent = "Analyze Stream";
  }
}

function addCustomClip(startSec = null) {
  const dur = parseInt(el("clipDurationSelect").value, 10) || 45;
  const maxDur = state.stream?.duration || 3600;
  const start = startSec !== null ? Math.max(0, startSec) : parseHMS(el("startInput").value);
  const end = Math.min(maxDur, start + dur);
  const newHl = {
    id: `custom_${Date.now()}`,
    start,
    end,
    peak_time: (start + end) / 2,
    score: 100,
    reasons: ["Custom Selection"],
    sample_chat: [],
  };
  state.highlights.unshift(newHl);
  selectHighlight(newHl.id);
}

async function grabPreviewFrame() {
  if (!state.stream) return;
  const start = parseHMS(el("startInput").value);
  const end = parseHMS(el("endInput").value);
  const mid = start + Math.max(0, end - start) * 0.35;

  el("grabFrameBtn").disabled = true;
  el("frameStatus").textContent = "Grabbing frame from YouTube...";
  try {
    const q = new URLSearchParams({
      url: state.stream.url,
      video_id: state.stream.video_id,
      t: mid.toFixed(1),
    });
    const res = await fetch(`/api/preview-frame?${q.toString()}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to grab frame");

    const img = el("sourceFrameImg");
    img.onload = () => {
      state.previewImg = img;
      img.classList.remove("hidden");
      el("sourcePlaceholder").classList.add("hidden");
      renderShortPreview();
      el("frameStatus").textContent = `Loaded frame at ${formatHMS(mid)}`;
    };
    img.src = `${data.frame_url}?v=${Date.now()}`;
  } catch (err) {
    el("frameStatus").textContent = err.message;
  } finally {
    el("grabFrameBtn").disabled = false;
  }
}

async function exportShort() {
  if (!state.stream) return;
  const start = parseHMS(el("startInput").value);
  const end = parseHMS(el("endInput").value);
  if (end <= start) {
    alert("End time must be after Start time.");
    return;
  }
  if (end - start > 180) {
    alert("Clip length must be 180 seconds or less.");
    return;
  }

  const payload = {
    url: state.stream.url,
    video_id: state.stream.video_id,
    title: state.stream.title,
    start,
    end,
    preset: state.preset,
    center_offset: parseFloat(el("panSlider").value) || 0,
    facecam_rect: getCamRect(),
    split_ratio: parseFloat(el("splitRatioSlider").value) || 0.38,
    hook_text: el("hookTextInput").value.trim() || null,
    captions: {
      enabled: el("captionsEnabled").checked,
      model_size: el("whisperModel").value,
      highlight_color: el("captionColor").value,
      font_size: parseInt(el("captionSize").value, 10) || 58,
      max_words_per_line: 3,
    },
  };

  el("exportBtn").disabled = true;
  try {
    const res = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const job = await res.json();
    if (!res.ok) throw new Error(job.detail || "Export failed to start");
    await refreshJobsAndExports();
    ensurePolling();
  } catch (err) {
    alert(err.message);
  } finally {
    el("exportBtn").disabled = false;
  }
}

async function refreshJobsAndExports() {
  const [jobsRes, exportsRes] = await Promise.all([
    fetch("/api/jobs"),
    fetch("/api/exports"),
  ]);
  const jobs = await jobsRes.json();
  const exportsList = await exportsRes.json();

  const jobsEl = el("jobsList");
  jobsEl.innerHTML = "";
  const activeJobs = jobs.filter((j) => j.status !== "done");
  activeJobs.forEach((job) => {
    const row = document.createElement("div");
    row.className = "job-row";
    row.innerHTML = `
      <div class="job-top">
        <strong>${job.status.toUpperCase()}</strong>
        <span>${job.error ? job.error : job.message} (${job.progress}%)</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill" style="width:${job.progress}%"></div>
      </div>
    `;
    jobsEl.appendChild(row);
  });

  const grid = el("exportsGrid");
  grid.innerHTML = "";
  if (exportsList.length === 0) {
    grid.innerHTML = `<div class="muted">No exported Shorts yet.</div>`;
  } else {
    exportsList.forEach((item) => {
      const card = document.createElement("div");
      card.className = "export-card";
      card.innerHTML = `
        <video src="${item.url}" controls preload="metadata"></video>
        <div class="export-name">${item.filename} (${item.size_mb} MB)</div>
        <div class="export-actions">
          <a class="btn btn-secondary btn-sm" href="${item.url}" download="${item.filename}">Download</a>
          <button type="button" class="btn btn-secondary btn-sm del-btn">Delete</button>
        </div>
      `;
      card.querySelector(".del-btn").onclick = async () => {
        await fetch(`/api/exports/${encodeURIComponent(item.filename)}`, { method: "DELETE" });
        refreshJobsAndExports();
      };
      grid.appendChild(card);
    });
  }

  const hasRunning = jobs.some((j) => !["done", "error"].includes(j.status));
  if (!hasRunning && state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function ensurePolling() {
  if (state.pollTimer) return;
  state.pollTimer = setInterval(refreshJobsAndExports, 1500);
}

// Wire events
el("analyzeForm").addEventListener("submit", analyzeStream);
el("addCustomClipBtn").addEventListener("click", () => addCustomClip());
el("grabFrameBtn").addEventListener("click", grabPreviewFrame);
el("exportBtn").addEventListener("click", exportShort);
el("refreshExportsBtn").addEventListener("click", refreshJobsAndExports);

el("startInput").addEventListener("change", updateClipLength);
el("endInput").addEventListener("change", updateClipLength);
document.querySelectorAll(".btn-nudge").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = el(btn.dataset.target === "start" ? "startInput" : "endInput");
    const delta = parseFloat(btn.dataset.delta);
    const maxDur = state.stream?.duration || 86400;
    const nextVal = Math.max(0, Math.min(maxDur, parseHMS(target.value) + delta));
    target.value = formatHMS(nextVal);
    updateClipLength();
  });
});

el("timelineCanvas").addEventListener("click", (e) => {
  if (!state.stream || !state.stream.duration) return;
  const rect = e.target.getBoundingClientRect();
  const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  const clickedTime = ratio * state.stream.duration;
  const clipDur = parseInt(el("clipDurationSelect").value, 10) || 45;
  addCustomClip(Math.max(0, clickedTime - clipDur * 0.4));
});

document.querySelectorAll(".preset-tab").forEach((tab) => {
  tab.addEventListener("click", () => setPreset(tab.dataset.preset));
});

el("panSlider").addEventListener("input", () => {
  el("panVal").textContent = parseFloat(el("panSlider").value).toFixed(2);
  renderShortPreview();
});

el("splitRatioSlider").addEventListener("input", () => {
  const pct = Math.round(parseFloat(el("splitRatioSlider").value) * 100);
  el("splitRatioVal").textContent = `${pct}%`;
  renderShortPreview();
});

document.querySelectorAll(".corner-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    el("camX").value = btn.dataset.x;
    el("camY").value = btn.dataset.y;
    el("camW").value = btn.dataset.w;
    el("camH").value = btn.dataset.h;
    syncFacecamOverlay();
    renderShortPreview();
  });
});

["camX", "camY", "camW", "camH"].forEach((id) => {
  el(id).addEventListener("input", () => {
    syncFacecamOverlay();
    renderShortPreview();
  });
});

["hookTextInput", "captionsEnabled", "captionColor"].forEach((id) => {
  el(id).addEventListener("input", renderShortPreview);
});

el("captionsEnabled").addEventListener("change", () => {
  el("captionOptions").classList.toggle("hidden", !el("captionsEnabled").checked);
  renderShortPreview();
});

// Drag facecam overlay directly on source box
(() => {
  const overlay = el("facecamOverlay");
  const box = el("sourceBox");
  let dragging = false;
  let offsetX = 0;
  let offsetY = 0;

  overlay.addEventListener("mousedown", (e) => {
    dragging = true;
    const oRect = overlay.getBoundingClientRect();
    offsetX = e.clientX - oRect.left;
    offsetY = e.clientY - oRect.top;
    e.preventDefault();
  });

  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const bRect = box.getBoundingClientRect();
    const camW = parseFloat(el("camW").value) || 0.26;
    const camH = parseFloat(el("camH").value) || 0.28;
    let nx = (e.clientX - bRect.left - offsetX) / bRect.width;
    let ny = (e.clientY - bRect.top - offsetY) / bRect.height;
    nx = Math.max(0, Math.min(1 - camW, nx));
    ny = Math.max(0, Math.min(1 - camH, ny));
    el("camX").value = nx.toFixed(2);
    el("camY").value = ny.toFixed(2);
    syncFacecamOverlay();
    renderShortPreview();
  });

  window.addEventListener("mouseup", () => {
    dragging = false;
  });
})();

checkHealth();
refreshJobsAndExports();
