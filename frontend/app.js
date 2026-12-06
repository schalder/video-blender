(() => {
  const form = document.getElementById("form");
  const pickBtn = document.getElementById("pick");
  const fileInput = document.getElementById("file-input");
  const dropTitle = document.getElementById("drop-title");
  const dropMeta = document.getElementById("drop-meta");
  const createBtn = document.getElementById("create");
  const hint = document.getElementById("hint");
  const status = document.getElementById("status");
  const statusLabel = document.getElementById("status-label");
  const statusPct = document.getElementById("status-pct");
  const statusMsg = document.getElementById("status-msg");
  const barFill = document.getElementById("bar-fill");
  const cancelBtn = document.getElementById("cancel");
  const moreInfoBtn = document.getElementById("more-info");
  const result = document.getElementById("result");
  const preview = document.getElementById("preview");
  const previewEmpty = document.getElementById("preview-empty");
  const previewCopy = document.getElementById("preview-copy");
  const previewCaption = document.getElementById("preview-caption");
  const PREVIEW_DEFAULT =
    "Your clip will play here after you choose it. The finished long video appears when the job is done.";
  const hh = document.getElementById("hh");
  const mm = document.getElementById("mm");
  const ss = document.getElementById("ss");
  const licenseGate = document.getElementById("license-gate");
  const licenseForm = document.getElementById("license-form");
  const licenseKey = document.getElementById("license-key");
  const licenseMsg = document.getElementById("license-msg");
  const licenseChip = document.getElementById("license-chip");
  const licenseDashboard = document.getElementById("license-dashboard");

  function shortName(name, maxLen = 28) {
    if (!name) return "—";
    let base = String(name).split(/[/\\]/).pop() || String(name);
    for (let i = 0; i < 4; i += 1) {
      const next = base
        .replace(/^(Tuned|Sync|Long)_/i, "")
        .replace(/^[a-f0-9]{8,12}_/i, "");
      if (next === base) break;
      base = next;
    }
    base = base
      .replace(/[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}_?/gi, "")
      .replace(/_?[a-f0-9]{10,}_?/gi, "_")
      .replace(/^_+|_+$/g, "")
      .replace(/_+/g, "_");
    if (!base || base.length < 3 || /^\.[a-z0-9]+$/i.test(base)) {
      base = String(name).split(/[/\\]/).pop() || String(name);
    }
    if (base.length <= maxLen) return base;
    const dot = base.lastIndexOf(".");
    const ext = dot > 0 ? base.slice(dot) : "";
    const stem = dot > 0 ? base.slice(0, dot) : base;
    const keep = Math.max(8, maxLen - ext.length - 1);
    return `${stem.slice(0, keep)}…${ext}`;
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fillResult(el, rows) {
    if (!el) return;
    el.innerHTML = rows
      .map(([k, v, full]) => {
        const shown = escapeHtml(v);
        const title = full ? ` title="${escapeHtml(full)}"` : "";
        return `<dt>${escapeHtml(k)}</dt><dd${title}>${shown}</dd>`;
      })
      .join("");
  }

  function setMoreInfo(btn, resultEl, open) {
    if (!btn || !resultEl) return;
    resultEl.hidden = !open;
    btn.hidden = false;
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    btn.textContent = open ? "Hide info" : "More info";
  }

  function hideMoreInfo(btn, resultEl) {
    if (btn) {
      btn.hidden = true;
      btn.setAttribute("aria-expanded", "false");
      btn.textContent = "More info";
    }
    if (resultEl) {
      resultEl.hidden = true;
      resultEl.innerHTML = "";
    }
  }

  function wireMoreInfo(btn, resultEl) {
    if (!btn || !resultEl) return;
    btn.addEventListener("click", () => {
      const open = resultEl.hidden;
      setMoreInfo(btn, resultEl, open);
    });
  }

  wireMoreInfo(moreInfoBtn, result);

  function syncFadeVisibility(modeEl, fadeField) {
    if (!modeEl || !fadeField) return;
    const update = () => {
      fadeField.hidden = modeEl.value === "pingpong";
    };
    modeEl.addEventListener("change", update);
    update();
  }
  syncFadeVisibility(document.getElementById("sync-loop-mode"), document.getElementById("sync-fade-field"));

  function wireWatermarkToggle(checkId, fieldId) {
    const check = document.getElementById(checkId);
    const field = document.getElementById(fieldId);
    if (!check || !field) return;
    const update = () => {
      field.hidden = !check.checked;
    };
    check.addEventListener("change", update);
    update();
  }
  wireWatermarkToggle("sync-wm", "sync-wm-field");

  function collectWatermark(scope) {
    const on = document.getElementById(`${scope}-wm`);
    const text = document.getElementById(`${scope}-wm-text`);
    if (!on || !on.checked || !text) return "";
    return String(text.value || "").trim().slice(0, 80);
  }

  const DEFAULT_WATERMARK = "Video Blender";
  const LT_PRESETS = {
    subscribe: { style: "subscribe_cta", text: "Subscribe" },
    bell: { style: "subscribe_cta", text: "Click the bell" },
  };

  let ltStyles = [
    { id: "nebula_slide", label: "Nebula Slide" },
    { id: "glow_fade", label: "Glow Fade" },
    { id: "wave_reveal", label: "Wave Reveal" },
    { id: "lotus_bloom", label: "Lotus Bloom" },
    { id: "particle_sweep", label: "Particle Sweep" },
    { id: "holographic_panel", label: "Holographic Panel" },
    { id: "subscribe_cta", label: "Subscribe CTA" },
  ];
  const ltState = { sync: [] };

  function styleOptionsHtml(selected) {
    return ltStyles
      .map(
        (s) =>
          `<option value="${s.id}"${s.id === selected ? " selected" : ""}>${s.label}</option>`
      )
      .join("");
  }

  function renderLtList(scope) {
    const list = document.getElementById(`${scope}-lt-list`);
    if (!list) return;
    const rows = ltState[scope] || [];
    if (!rows.length) {
      list.innerHTML = "";
      return;
    }
    list.innerHTML = rows
      .map(
        (row, i) => `<div class="lt-row" data-lt="${i}">
          <select data-lt-style aria-label="Style">${styleOptionsHtml(row.style)}</select>
          <input type="text" data-lt-text maxlength="120" placeholder="Lower third text" value="${String(row.text || "").replace(/"/g, "&quot;")}" />
          <button type="button" class="btn ghost" data-lt-remove>Remove</button>
        </div>`
      )
      .join("");
    list.querySelectorAll("[data-lt-style]").forEach((el) => {
      el.addEventListener("change", () => {
        const idx = Number(el.closest("[data-lt]").dataset.lt);
        ltState[scope][idx].style = el.value;
      });
    });
    list.querySelectorAll("[data-lt-text]").forEach((el) => {
      el.addEventListener("input", () => {
        const idx = Number(el.closest("[data-lt]").dataset.lt);
        ltState[scope][idx].text = el.value;
      });
    });
    list.querySelectorAll("[data-lt-remove]").forEach((el) => {
      el.addEventListener("click", () => {
        const idx = Number(el.closest("[data-lt]").dataset.lt);
        ltState[scope].splice(idx, 1);
        renderLtList(scope);
      });
    });
  }

  function addLowerThird(scope, preset) {
    if (!ltState[scope]) ltState[scope] = [];
    if (ltState[scope].length >= 24) return;
    const style = preset?.style || ltStyles[0]?.id || "nebula_slide";
    const text = preset?.text || "";
    ltState[scope].push({ style, text });
    renderLtList(scope);
  }

  function resetLowerThirds(scope) {
    ltState[scope] = [];
    renderLtList(scope);
  }

  function resetWatermark(scope) {
    const on = document.getElementById(`${scope}-wm`);
    const text = document.getElementById(`${scope}-wm-text`);
    const field = document.getElementById(`${scope}-wm-field`);
    if (on) on.checked = true;
    if (text) text.value = DEFAULT_WATERMARK;
    if (field) field.hidden = false;
  }

  function collectLowerThirds(scope) {
    return (ltState[scope] || [])
      .map((r) => {
        const style = r.style || "nebula_slide";
        let text = String(r.text || "").trim();
        if (!text && style === "subscribe_cta") text = "Subscribe";
        return { style, text };
      })
      .filter((r) => r.text || r.style === "subscribe_cta");
  }

  async function clearSyncSessionPaths() {
    try {
      await fetch("/api/session/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ keys: ["sync_input", "sync_output"] }),
      });
    } catch (_) {
      /* ignore — reset should still clear local UI */
    }
  }

  async function loadOverlayStyles() {
    try {
      const res = await fetch("/api/overlays/styles");
      const data = await res.json();
      if (res.ok && Array.isArray(data.lower_thirds) && data.lower_thirds.length) {
        ltStyles = data.lower_thirds;
      }
    } catch (_) {
      /* keep defaults */
    }
    renderLtList("sync");
  }

  document.getElementById("sync-lt-add")?.addEventListener("click", () => addLowerThird("sync"));
  document.querySelectorAll("[data-lt-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.getAttribute("data-lt-preset");
      const preset = LT_PRESETS[key];
      if (!preset) return;
      addLowerThird("sync", preset);
    });
  });
  void loadOverlayStyles();

  let clipId = null;
  let pollTimer = null;
  let cookTimer = null;
  let cookStartedAt = 0;
  let activeJobId = null;
  let busy = false;
  let licensed = false;

  const tuneRunBtn = document.getElementById("tune-run");
  const syncRunBtn = document.getElementById("sync-run");

  function syncActionButtons() {
    createBtn.disabled = busy || !clipId || !licensed;
    if (tuneRunBtn) {
      const trackReady = Boolean(window.__vbTrackId);
      const hasFreq = Boolean(window.__vbTunePreset || (document.getElementById("tune-custom") || {}).value);
      tuneRunBtn.disabled = busy || !licensed || !trackReady || !hasFreq;
    }
    if (syncRunBtn) {
      const musicOk = Boolean(window.__vbSyncMusicId);
      const clipsOk = Array.isArray(window.__vbSyncClips) && window.__vbSyncClips.length > 0;
      syncRunBtn.disabled = busy || !licensed || !musicOk || !clipsOk;
    }
  }

  function showLicensed(mode) {
    licensed = true;
    licenseGate.hidden = true;
    licenseGate.setAttribute("hidden", "");
    licenseGate.style.display = "none";
    licenseChip.hidden = false;
    licenseChip.textContent =
      mode === "offline" ? "Licensed · offline" : mode === "dev_unlock" ? "Dev unlock" : "Licensed";
    syncActionButtons();
  }

  function showUnlicensed(message) {
    licensed = false;
    licenseGate.hidden = false;
    licenseGate.removeAttribute("hidden");
    licenseGate.style.display = "";
    licenseChip.hidden = true;
    syncActionButtons();
    if (message) hint.textContent = message;
  }

  async function refreshLicense() {
    try {
      const res = await fetch("/api/license");
      const data = await res.json().catch(() => ({}));
      if (data.dashboard_url && licenseDashboard) {
        licenseDashboard.href = data.dashboard_url;
      }
      if (data.licensed) {
        showLicensed(data.mode);
      } else {
        showUnlicensed(data.message || "Activate a license to create long videos");
      }
      return data;
    } catch {
      showUnlicensed("Could not check license");
      return { licensed: false };
    }
  }

  licenseForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const key = licenseKey.value.trim();
    licenseMsg.hidden = false;
    licenseMsg.classList.remove("is-ok");
    licenseMsg.textContent = "Activating…";
    try {
      const res = await fetch("/api/license/activate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key }),
      });
      const data = await res.json().catch(() => ({}));
      const detail = data.detail;
      const errText =
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? detail.map((d) => d.msg || d).join(", ")
            : data.message;
      if (!res.ok) throw new Error(errText || "Activation failed");
      licenseMsg.classList.add("is-ok");
      licenseMsg.textContent = data.message || "Activated";
      // Activate already persisted — dismiss now; skip status recheck so a
      // transient validate glitch cannot reopen the gate.
      showLicensed(data.mode || "online");
    } catch (err) {
      licenseMsg.classList.remove("is-ok");
      licenseMsg.textContent = err.message || "Activation failed";
    }
  });

  void refreshLicense();

  // Current app version (single source: backend APP_VERSION) → header badge
  (async function loadAppVersion() {
    const el = document.getElementById("app-version");
    if (!el) return;
    try {
      const res = await fetch("/api/version");
      const data = await res.json();
      if (data && data.version) {
        el.textContent = `v${data.version}`;
        el.title = `Video Blender v${data.version}`;
      } else {
        el.hidden = true;
      }
    } catch (_err) {
      el.hidden = true;
    }
  })();

  async function reveal(kind) {
    try {
      const res = await fetch(`/api/reveal/${kind}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Could not reveal in Finder");
    } catch (err) {
      hint.textContent = err.message || "Could not open Finder";
    }
  }

  async function openMedia(kind) {
    try {
      const res = await fetch(`/api/open-file/${kind}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Could not open file");
    } catch (err) {
      hint.textContent = err.message || "Could not open file";
    }
  }

  document.getElementById("open-input-folder").addEventListener("click", () => reveal("input"));
  document.getElementById("open-output-folder").addEventListener("click", () => reveal("output"));
  document.getElementById("open-input-file").addEventListener("click", () => openMedia("input"));
  document.getElementById("open-output-file").addEventListener("click", () => openMedia("output"));

  function fmtDuration(seconds) {
    const s = Math.round(seconds);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
    return `${m}:${String(r).padStart(2, "0")}`;
  }

  function fmtClock(totalSeconds) {
    const s = Math.max(0, Math.floor(totalSeconds));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function pad2(value) {
    return String(Math.max(0, Number(value) || 0)).padStart(2, "0").slice(-2);
  }

  function clampPart(el, max) {
    let n = parseInt(el.value.replace(/\D/g, ""), 10);
    if (Number.isNaN(n)) n = 0;
    n = Math.min(max, Math.max(0, n));
    el.value = pad2(n);
    return n;
  }

  function lengthString() {
    const h = clampPart(hh, 99);
    const m = clampPart(mm, 59);
    const s = clampPart(ss, 59);
    return `${pad2(h)}:${pad2(m)}:${pad2(s)}`;
  }

  function wireHms() {
    const parts = [
      { el: hh, max: 99, next: mm },
      { el: mm, max: 59, next: ss },
      { el: ss, max: 59, next: null },
    ];

    parts.forEach(({ el, max, next }, index) => {
      el.addEventListener("focus", () => el.select());

      el.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight" && el.selectionStart === el.value.length && next) {
          e.preventDefault();
          next.focus();
          next.select();
          return;
        }
        if (e.key === "ArrowLeft" && el.selectionStart === 0 && index > 0) {
          e.preventDefault();
          parts[index - 1].el.focus();
          parts[index - 1].el.select();
          return;
        }
        if (e.key === "Tab") return;
        if (["Backspace", "Delete", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        if (!/^\d$/.test(e.key)) e.preventDefault();
      });

      el.addEventListener("input", () => {
        const digits = el.value.replace(/\D/g, "").slice(0, 2);
        el.value = digits;
        if (digits.length === 2) {
          let n = parseInt(digits, 10);
          if (Number.isNaN(n)) n = 0;
          n = Math.min(max, n);
          el.value = pad2(n);
          if (next) {
            next.focus();
            next.select();
          }
        }
      });

      el.addEventListener("blur", () => clampPart(el, max));
    });
  }

  function setBusy(isBusy) {
    busy = isBusy;
    pickBtn.disabled = isBusy;
    hh.disabled = isBusy;
    mm.disabled = isBusy;
    ss.disabled = isBusy;
    const fadeEl = document.getElementById("fade");
    if (fadeEl) fadeEl.disabled = isBusy;
    const audioFadeEl = document.getElementById("audio-fade");
    if (audioFadeEl) audioFadeEl.disabled = isBusy;
    const musicPick = document.getElementById("music-pick");
    if (musicPick) musicPick.disabled = isBusy;
    if (window.__vbTrimRefresh) window.__vbTrimRefresh();
    syncActionButtons();
  }

  function stopCookTimer() {
    if (cookTimer) {
      clearInterval(cookTimer);
      cookTimer = null;
    }
  }

  function cookElapsedLabel() {
    if (!cookStartedAt) return "00:00:00";
    return fmtClock((Date.now() - cookStartedAt) / 1000);
  }

  function setCookingHint() {
    hint.textContent = `Your video is cooking... ${cookElapsedLabel()}`;
  }

  function startCookTimer() {
    stopCookTimer();
    cookStartedAt = Date.now();
    setCookingHint();
    cookTimer = setInterval(setCookingHint, 1000);
  }

  let longActionMode = "cancel"; // cancel while running · reset after done/fail

  function styleJobAction(btn, mode) {
    if (!btn) return;
    btn.disabled = false;
    btn.hidden = false;
    if (mode === "reset") {
      btn.textContent = "Reset";
      btn.classList.remove("danger");
      btn.classList.add("ghost");
    } else {
      btn.textContent = "Cancel";
      btn.classList.add("danger");
      btn.classList.remove("ghost");
    }
  }

  function hideCancel() {
    longActionMode = "cancel";
    cancelBtn.hidden = true;
    cancelBtn.disabled = false;
    cancelBtn.textContent = "Cancel";
    cancelBtn.classList.add("danger");
    cancelBtn.classList.remove("ghost");
  }

  function showResetButton() {
    longActionMode = "reset";
    styleJobAction(cancelBtn, "reset");
  }

  function showRunningStatus() {
    status.hidden = false;
    status.classList.remove("error");
    longActionMode = "cancel";
    styleJobAction(cancelBtn, "cancel");
    hideMoreInfo(moreInfoBtn, result);
  }

  function resetJobUiForNextClip() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    stopCookTimer();
    cookStartedAt = 0;
    activeJobId = null;
    hideCancel();
    hideMoreInfo(moreInfoBtn, result);
    status.hidden = true;
    status.classList.remove("error");
    statusLabel.textContent = "Working";
    statusPct.textContent = "0%";
    statusMsg.textContent = "Preparing…";
    barFill.style.width = "0%";
  }

  function resetLongForNextJob() {
    resetJobUiForNextClip();
    clipId = null;
    const fileInput = document.getElementById("file-input");
    if (fileInput) fileInput.value = "";
    pickBtn.classList.remove("has-file", "dragover");
    dropTitle.textContent = "Choose or drop a clip";
    dropTitle.title = "";
    dropMeta.textContent = "Click to browse · or drag a video here · MP4, MOV, MKV";
    const hh = document.getElementById("hh");
    const mm = document.getElementById("mm");
    const ss = document.getElementById("ss");
    const fade = document.getElementById("fade");
    const audioFade = document.getElementById("audio-fade");
    if (hh) hh.value = "03";
    if (mm) mm.value = "33";
    if (ss) ss.value = "33";
    if (fade) fade.value = "0.75";
    if (audioFade) audioFade.value = "6";
    showPreviewPlaceholder();
    previewCaption.textContent = "No clip loaded";
    hint.textContent = "Choose a clip to begin";
    syncActionButtons();
  }

  function showPreviewPlaceholder(message) {
    preview.hidden = true;
    preview.removeAttribute("src");
    previewEmpty.hidden = false;
    if (previewCopy) previewCopy.textContent = message || PREVIEW_DEFAULT;
  }

  function setPreview(url, caption) {
    if (!url) {
      showPreviewPlaceholder(PREVIEW_DEFAULT);
      previewCaption.textContent = "No clip loaded";
      return;
    }
    previewEmpty.hidden = true;
    preview.hidden = false;
    preview.onerror = () => {
      showPreviewPlaceholder(
        "This clip imported fine, but Windows can’t preview this codec in-app. Create long video still works — the export is standard H.264 MP4."
      );
      previewCaption.textContent = `${caption} · preview unavailable`;
    };
    preview.onloadeddata = () => {
      previewEmpty.hidden = true;
      preview.hidden = false;
      if (previewCopy) previewCopy.textContent = PREVIEW_DEFAULT;
    };
    preview.src = url;
    previewCaption.textContent = caption;
  }

  function applyClip(data, metaSuffix) {
    clipId = data.clip_id;
    pickBtn.classList.add("has-file");
    dropTitle.textContent = shortName(data.filename);
    dropTitle.title = data.filename || "";
    dropMeta.textContent = `${fmtDuration(data.duration)} · ${data.width}×${data.height} · ${data.fps} fps${
      data.has_audio ? " · audio" : " · no audio"
    }${metaSuffix || ""}`;
    const codec = String(data.video_codec || "").toLowerCase();
    const hardPreview =
      codec.includes("hevc") ||
      codec.includes("h265") ||
      codec.includes("av1") ||
      codec.includes("vp9") ||
      codec.includes("prores");
    const caption = `Source · ${fmtDuration(data.duration)} · ${data.width}×${data.height}`;
    if (hardPreview) {
      showPreviewPlaceholder(
        `Imported (${data.video_codec || "codec"}). In-app preview may not play on Windows — Create long video still works and exports H.264 MP4.`
      );
      previewCaption.textContent = `${caption} · preview may be limited`;
    } else {
      setPreview(`/api/clip/${clipId}`, caption);
    }
    hint.textContent = "Ready — set length and create";
  }

  async function uploadClipFile(file) {
    if (!file) return;
    resetJobUiForNextClip();
    hint.textContent = "Loading clip…";
    setBusy(true);
    try {
      const body = new FormData();
      body.append("file", file, file.name);
      const res = await fetch("/api/upload-clip", { method: "POST", body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = data.detail;
        throw new Error(typeof detail === "string" ? detail : "Could not load clip");
      }
      applyClip(data, " · imported");
      setBusy(false);
    } catch (err) {
      console.error(err);
      hint.textContent = err.message || "Could not load clip";
      setBusy(false);
    }
  }

  async function pickClipNative() {
    if (busy) return;
    resetJobUiForNextClip();
    hint.textContent = "Opening file picker…";
    setBusy(true);
    try {
      const res = await fetch("/api/pick-clip", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = data.detail || "Could not choose file";
        if (String(msg).toLowerCase().includes("cancel")) {
          hint.textContent = clipId ? "Ready — set length and create" : "Choose a clip to begin";
          setBusy(false);
          createBtn.disabled = !clipId || !licensed;
          return;
        }
        // Fall back to HTML file picker when native picker is unavailable
        setBusy(false);
        fileInput.click();
        return;
      }

      applyClip(data, " · no copy");
      setBusy(false);
    } catch (err) {
      console.error(err);
      setBusy(false);
      fileInput.click();
    }
  }

  pickBtn.addEventListener("click", () => {
    if (busy) return;
    // Prefer HTML file dialog first — works in browser + Windows webview reliably
    fileInput.value = "";
    fileInput.click();
  });

  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    if (file) void uploadClipFile(file);
  });

  ;["dragenter", "dragover"].forEach((evt) => {
    pickBtn.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      pickBtn.classList.add("dragover");
    });
  });
  ;["dragleave", "drop"].forEach((evt) => {
    pickBtn.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      pickBtn.classList.remove("dragover");
    });
  });
  pickBtn.addEventListener("drop", (e) => {
    if (busy) return;
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) void uploadClipFile(file);
  });

  // Keep native picker available via long-press / context if needed later
  pickBtn.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    void pickClipNative();
  });

  async function pollJob(jobId) {
    const res = await fetch(`/api/job/${jobId}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Job missing");

    const pct = Number(data.progress || 0);
    barFill.style.width = `${pct}%`;
    statusPct.textContent = `${Math.round(pct)}%`;
    statusMsg.textContent = data.message || "Working…";

    if (data.status === "done") {
      const elapsed = cookElapsedLabel();
      stopCookTimer();
      statusLabel.textContent = "Ready";
      showResetButton();
      const finalUrl = `/api/download/${jobId}?inline=1`;
      setPreview(finalUrl, `Final · ${fmtDuration(data.result?.output_duration || 0)} · 1920×1080`);
      if (data.result) {
        const fullName = data.result.filename || data.download_name || "—";
        fillResult(result, [
          ["File", shortName(fullName, 36), fullName],
          ["Saved in", data.result.folder || "—"],
          ["Length", fmtDuration(data.result.output_duration)],
          ["Resolution", `${data.result.width}×${data.result.height}`],
          ["Copies blended", String(data.result.copies)],
          ["Loop seam", `${data.result.fade_seconds}s`],
          ["Audio seam", `${data.result.audio_fade_seconds ?? data.result.fade_seconds}s`],
          ["Time taken", elapsed],
        ]);
        setMoreInfo(moreInfoBtn, result, false);
      }
      hint.textContent = `Export complete · ${elapsed} — Reset for next job, or choose another clip`;
      activeJobId = null;
      setBusy(false);
      return true;
    }

    if (data.status === "cancelled") {
      const elapsed = cookElapsedLabel();
      stopCookTimer();
      status.classList.add("error");
      statusLabel.textContent = "Cancelled";
      statusMsg.textContent = "Job stopped. Reset to clear, or create again.";
      hint.textContent = `Cancelled · ${elapsed}`;
      showResetButton();
      hideMoreInfo(moreInfoBtn, result);
      activeJobId = null;
      setBusy(false);
      return true;
    }

    if (data.status === "error") {
      stopCookTimer();
      status.classList.add("error");
      statusLabel.textContent = "Failed";
      statusMsg.textContent = data.error || data.message || "Something went wrong";
      hint.textContent = "Fix the issue and try again";
      showResetButton();
      hideMoreInfo(moreInfoBtn, result);
      activeJobId = null;
      setBusy(false);
      return true;
    }

    longActionMode = "cancel";
    styleJobAction(cancelBtn, "cancel");
    if (moreInfoBtn) moreInfoBtn.hidden = true;
    setCookingHint();
    return false;
  }

  cancelBtn.addEventListener("click", async () => {
    if (longActionMode === "reset") {
      resetLongForNextJob();
      return;
    }
    if (!activeJobId) return;
    cancelBtn.disabled = true;
    cancelBtn.textContent = "Cancelling…";
    hint.textContent = `Stopping… ${cookElapsedLabel()}`;
    try {
      await fetch(`/api/cancel/${activeJobId}`, { method: "POST" });
    } catch (err) {
      console.error(err);
      cancelBtn.disabled = false;
      cancelBtn.textContent = "Cancel";
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!clipId) return;
    if (!licensed) {
      await refreshLicense();
      if (!licensed) {
        showUnlicensed("Activate a license to create long videos");
        return;
      }
    }

    showRunningStatus();
    statusLabel.textContent = "Working";
    statusPct.textContent = "0%";
    barFill.style.width = "0%";
    statusMsg.textContent = "Starting…";
    startCookTimer();
    setBusy(true);

    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }

      const body = new FormData();
    body.append("clip_id", clipId);
    body.append("length", lengthString());
    body.append("fade", document.getElementById("fade").value);
    body.append(
      "audio_fade",
      (document.getElementById("audio-fade") || {}).value || "6"
    );

    try {
      const res = await fetch("/api/create", { method: "POST", body });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : "Could not start");
      }
      activeJobId = data.job_id;
      const jobId = data.job_id;
      const tick = async () => {
        try {
          const done = await pollJob(jobId);
          if (done && pollTimer) {
            clearInterval(pollTimer);
            pollTimer = null;
          }
        } catch (err) {
          stopCookTimer();
          status.classList.add("error");
          statusLabel.textContent = "Failed";
          statusMsg.textContent = err.message || "Polling failed";
          showResetButton();
          activeJobId = null;
          setBusy(false);
          if (pollTimer) {
            clearInterval(pollTimer);
            pollTimer = null;
          }
        }
      };
      await tick();
      pollTimer = setInterval(tick, 800);
    } catch (err) {
      stopCookTimer();
      status.classList.add("error");
      statusLabel.textContent = "Failed";
      statusMsg.textContent = err.message || "Could not start";
      hint.textContent = "Try again";
      showResetButton();
      activeJobId = null;
      setBusy(false);
    }
  });

  wireHms();

  // —— Tabs: Long video | Tune music | Sync mode ——
  const modeLong = document.getElementById("mode-long");
  const modeTune = document.getElementById("mode-tune");
  const modeSync = document.getElementById("mode-sync");
  const tabButtons = Array.from(document.querySelectorAll(".mode-tab"));

  function setMode(mode) {
    tabButtons.forEach((btn) => {
      const on = btn.dataset.mode === mode;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
    });
    if (modeLong) {
      modeLong.hidden = mode !== "long";
      modeLong.classList.toggle("is-active", mode === "long");
    }
    if (modeTune) {
      modeTune.hidden = mode !== "tune";
      modeTune.classList.toggle("is-active", mode === "tune");
    }
    if (modeSync) {
      modeSync.hidden = mode !== "sync";
      modeSync.classList.toggle("is-active", mode === "sync");
    }
  }

  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.mode || "long"));
  });

  // —— Tune music ——
  const musicPick = document.getElementById("music-pick");
  const musicInput = document.getElementById("music-input");
  const musicDropTitle = document.getElementById("music-drop-title");
  const musicDropMeta = document.getElementById("music-drop-meta");
  const tuneForm = document.getElementById("tune-form");
  const tuneCustom = document.getElementById("tune-custom");
  const tuneHint = document.getElementById("tune-hint");
  const tunePresetsEl = document.getElementById("tune-presets");
  const tuneStatus = document.getElementById("tune-status");
  const tuneStatusLabel = document.getElementById("tune-status-label");
  const tuneStatusPct = document.getElementById("tune-status-pct");
  const tuneStatusMsg = document.getElementById("tune-status-msg");
  const tuneBarFill = document.getElementById("tune-bar-fill");
  const tuneCancel = document.getElementById("tune-cancel");
  const tuneMoreInfo = document.getElementById("tune-more-info");
  const tuneResult = document.getElementById("tune-result");
  const musicPreview = document.getElementById("music-preview");
  wireMoreInfo(tuneMoreInfo, tuneResult);
  const musicPreviewEmpty = document.getElementById("music-preview-empty");
  const musicPreviewCopy = document.getElementById("music-preview-copy");
  const musicPreviewCaption = document.getElementById("music-preview-caption");
  const MUSIC_PREVIEW_DEFAULT =
    "Your music will play here after upload. Tuned output appears when the job finishes — built for sleep, meditation, and healing sessions.";

  let tunePollTimer = null;
  let tuneJobId = null;
  let tuneCookTimer = null;
  let tuneCookStartedAt = 0;
  window.__vbTrackId = null;
  window.__vbTunePreset = null;

  const GROUP_ORDER = ["healing", "meditation", "sleep", "regeneration", "fortune"];
  const GROUP_LABELS = {
    healing: "Healing",
    meditation: "Meditation",
    sleep: "Sleep",
    regeneration: "Regeneration",
    fortune: "Fortune",
  };

  let presetsByGroup = {};
  let activeTuneGroup = "healing";

  function setMusicPreview(url, caption) {
    if (!musicPreview) return;
    if (!url) {
      musicPreview.hidden = true;
      musicPreview.removeAttribute("src");
      musicPreviewEmpty.hidden = false;
      if (musicPreviewCopy) musicPreviewCopy.textContent = MUSIC_PREVIEW_DEFAULT;
      musicPreviewCaption.textContent = "No music loaded";
      return;
    }
    musicPreviewEmpty.hidden = true;
    musicPreview.hidden = false;
    musicPreview.src = url;
    musicPreviewCaption.textContent = caption;
  }

  function selectPreset(id) {
    window.__vbTunePreset = id || null;
    if (tunePresetsEl) {
      tunePresetsEl.querySelectorAll(".preset-chip").forEach((chip) => {
        chip.classList.toggle("is-selected", chip.dataset.preset === id);
      });
    }
    syncActionButtons();
  }

  function updateFortuneControls() {
    const field = document.getElementById("fortune-overlay-field");
    const note = document.getElementById("fortune-headphones-note");
    const list = presetsByGroup[activeTuneGroup] || [];
    const selected = list.find((p) => p.id === window.__vbTunePreset);
    const isFortune = activeTuneGroup === "fortune" || selected?.engine === "fortune";
    if (field) field.hidden = !isFortune;
    const needsPhones = Boolean(selected?.headphonesNote || selected?.binauralHz);
    if (note) note.hidden = !(isFortune && needsPhones);
  }

  function renderPresetCards(group) {
    const grid = document.getElementById("tune-preset-grid");
    if (!grid) return;
    const list = presetsByGroup[group] || [];
    grid.innerHTML = list
      .map((p) => {
        const mode = p.modeLabel ? `<em class="preset-mode">${String(p.modeLabel)}</em>` : "";
        return `<button type="button" class="preset-chip" data-preset="${p.id}" title="${String(p.blurb).replace(/"/g, "&quot;")}">
          <strong>${p.label}</strong>
          ${mode}
          <span>${p.blurb}</span>
        </button>`;
      })
      .join("");
    grid.querySelectorAll(".preset-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        if (busy) return;
        selectPreset(chip.dataset.preset);
        if (tuneCustom) tuneCustom.value = "";
        if (tuneHint) tuneHint.textContent = "Ready — tune to this frequency";
        updateFortuneControls();
      });
    });
    const keep =
      window.__vbTunePreset && list.some((p) => p.id === window.__vbTunePreset)
        ? window.__vbTunePreset
        : list[0]
          ? list[0].id
          : null;
    selectPreset(keep);
    updateFortuneControls();
  }

  function setTuneGroup(group) {
    activeTuneGroup = group;
    if (tunePresetsEl) {
      tunePresetsEl.querySelectorAll(".tune-pill").forEach((pill) => {
        const on = pill.dataset.group === group;
        pill.classList.toggle("is-active", on);
        pill.setAttribute("aria-selected", on ? "true" : "false");
      });
    }
    renderPresetCards(group);
    updateFortuneControls();
  }

  async function loadPresets() {
    if (!tunePresetsEl) return;
    try {
      const res = await fetch("/api/tune/presets");
      const data = await res.json();
      const presets = data.presets || [];
      presetsByGroup = {};
      presets.forEach((p) => {
        (presetsByGroup[p.group] || (presetsByGroup[p.group] = [])).push(p);
      });
      const order = [...GROUP_ORDER, ...Object.keys(presetsByGroup).filter((g) => !GROUP_ORDER.includes(g))].filter(
        (g) => presetsByGroup[g] && presetsByGroup[g].length
      );
      const pills = order
        .map(
          (g) =>
            `<button type="button" class="tune-pill" role="tab" data-group="${g}" aria-selected="false">${
              GROUP_LABELS[g] || g
            }</button>`
        )
        .join("");
      tunePresetsEl.innerHTML = `
        <div class="tune-pills" role="tablist" aria-label="Intention">${pills}</div>
        <div class="preset-grid" id="tune-preset-grid"></div>
      `;
      tunePresetsEl.querySelectorAll(".tune-pill").forEach((pill) => {
        pill.addEventListener("click", () => {
          if (busy) return;
          setTuneGroup(pill.dataset.group);
        });
      });
      setTuneGroup(order[0] || "healing");
    } catch (err) {
      console.error(err);
      tunePresetsEl.innerHTML = `<p class="tune-intro">Could not load presets.</p>`;
    }
  }

  // —— Tune: trim / cut editor (playhead, split, delete, undo / redo) ——
  const TRIM_MIN = 0.3; // shortest kept section (seconds) — matches backend
  const trimEl = document.getElementById("trim-editor");
  const trimWave = document.getElementById("trim-wave");
  const trimCanvas = document.getElementById("trim-canvas");
  const trimInfo = document.getElementById("trim-info");
  const trimFades = document.getElementById("trim-fades");
  const trimKeys = document.getElementById("trim-keys");
  const trimBtns = {
    start: document.getElementById("trim-start"),
    end: document.getElementById("trim-end"),
    split: document.getElementById("trim-split"),
    del: document.getElementById("trim-delete"),
    undo: document.getElementById("trim-undo"),
    redo: document.getElementById("trim-redo"),
    reset: document.getElementById("trim-reset"),
  };
  const trim = {
    trackId: null,
    duration: 0,
    peaks: null,
    segs: [], // kept sections [[start, end], ...] — adjacent ones allowed (split markers)
    sel: -1,
    undo: [],
    redo: [],
    playhead: 0,
    raf: 0,
    dragging: false,
  };
  const trimIsMac = /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || "");
  if (trimKeys) {
    trimKeys.textContent = trimIsMac
      ? "Shortcuts: Space play/pause · [ trim start · ] trim end · S split · Delete remove section · ← → move playhead (Shift = fine) · ⌘Z undo · ⇧⌘Z redo"
      : "Shortcuts: Space play/pause · [ trim start · ] trim end · S split · Delete remove section · ← → move playhead (Shift = fine) · Ctrl+Z undo · Ctrl+Y redo";
  }

  function trimFull() {
    return [[0, trim.duration]];
  }
  function trimSum(segs) {
    return segs.reduce((n, [s, e]) => n + (e - s), 0);
  }
  function trimValid(segs) {
    return segs.length > 0 && segs.every(([s, e]) => e - s >= TRIM_MIN);
  }
  function trimSnapshot() {
    return JSON.stringify({ segs: trim.segs, sel: trim.sel });
  }
  function trimRestore(snap) {
    const o = JSON.parse(snap);
    trim.segs = o.segs;
    trim.sel = o.sel;
  }
  function trimCommit(segs, sel) {
    trim.undo.push(trimSnapshot());
    if (trim.undo.length > 200) trim.undo.shift();
    trim.redo = [];
    trim.segs = segs;
    trim.sel = sel;
    trimUpdate();
  }
  function trimDoUndo() {
    if (!trim.undo.length) return;
    trim.redo.push(trimSnapshot());
    trimRestore(trim.undo.pop());
    trimUpdate();
  }
  function trimDoRedo() {
    if (!trim.redo.length) return;
    trim.undo.push(trimSnapshot());
    trimRestore(trim.redo.pop());
    trimUpdate();
  }
  function trimIsEdited() {
    return !(
      trim.segs.length === 1 &&
      trim.segs[0][0] <= 0.02 &&
      trim.segs[0][1] >= trim.duration - 0.02
    );
  }
  // Kept sections with split-only boundaries merged (what actually gets sent / played)
  function trimKept() {
    const out = [];
    trim.segs.forEach(([s, e]) => {
      const last = out[out.length - 1];
      if (last && s <= last[1] + 0.001) last[1] = Math.max(last[1], e);
      else out.push([s, e]);
    });
    return out;
  }
  function trimSegAt(t) {
    return trim.segs.findIndex(([s, e]) => t >= s && t < e);
  }
  function trimPreviewIsSource() {
    if (!trim.trackId || !musicPreview) return false;
    return (musicPreview.getAttribute("src") || "").includes(`/api/music/${trim.trackId}`);
  }
  function trimPlayhead() {
    return trimPreviewIsSource() ? musicPreview.currentTime || 0 : trim.playhead;
  }
  function trimSeek(t) {
    const clamped = Math.max(0, Math.min(trim.duration, t));
    trim.playhead = clamped;
    if (trimPreviewIsSource()) {
      try {
        musicPreview.currentTime = clamped;
      } catch (_err) {
        /* metadata not ready yet */
      }
    }
    trimDraw();
  }
  function trimHint(msg) {
    if (tuneHint) tuneHint.textContent = msg;
  }
  function fmtPrecise(t) {
    const s = Math.max(0, t);
    const m = Math.floor(s / 60);
    const r = s - m * 60;
    return `${m}:${r.toFixed(1).padStart(4, "0")}`;
  }

  function trimStartHere() {
    const p = trimPlayhead();
    const next = [];
    trim.segs.forEach(([s, e]) => {
      if (e <= p + 0.001) return;
      next.push([Math.max(s, p), e]);
    });
    if (!trimValid(next)) return trimHint("Move the playhead earlier — too little would be left.");
    if (JSON.stringify(next) === JSON.stringify(trim.segs)) return trimHint("Nothing before the playhead to remove.");
    trimCommit(next, -1);
  }
  function trimEndHere() {
    const p = trimPlayhead();
    const next = [];
    trim.segs.forEach(([s, e]) => {
      if (s >= p - 0.001) return;
      next.push([s, Math.min(e, p)]);
    });
    if (!trimValid(next)) return trimHint("Move the playhead later — too little would be left.");
    if (JSON.stringify(next) === JSON.stringify(trim.segs)) return trimHint("Nothing after the playhead to remove.");
    trimCommit(next, -1);
  }
  function trimSplit() {
    const p = trimPlayhead();
    const idx = trimSegAt(p);
    if (idx < 0) return trimHint("Put the playhead inside a kept section to split.");
    const [s, e] = trim.segs[idx];
    if (p - s < TRIM_MIN || e - p < TRIM_MIN) return trimHint("Too close to the edge of the section to split.");
    const next = trim.segs.slice();
    next.splice(idx, 1, [s, p], [p, e]);
    trimCommit(next, idx + 1);
  }
  function trimDelete() {
    const idx = trim.sel >= 0 ? trim.sel : trimSegAt(trimPlayhead());
    if (idx < 0 || idx >= trim.segs.length) {
      return trimHint("Click a section (or put the playhead in it), then Delete.");
    }
    const next = trim.segs.filter((_, i) => i !== idx);
    if (!trimValid(next)) {
      return trimHint("Can't delete everything — use Split first, or Trim start/end here.");
    }
    trimCommit(next, -1);
  }
  function trimResetAll() {
    if (!trimIsEdited() && trim.sel === -1) return;
    trimCommit(trimFull(), -1);
  }

  function trimUpdate() {
    if (!trimEl) return;
    const ready = Boolean(trim.trackId) && !busy;
    const edited = trimIsEdited();
    Object.values(trimBtns).forEach((b) => {
      if (b) b.disabled = !ready;
    });
    if (trimBtns.undo) trimBtns.undo.disabled = !ready || !trim.undo.length;
    if (trimBtns.redo) trimBtns.redo.disabled = !ready || !trim.redo.length;
    if (trimBtns.reset) trimBtns.reset.disabled = !ready || !edited;
    if (trimFades) trimFades.disabled = busy;
    trimDraw();
  }
  window.__vbTrimRefresh = trimUpdate;

  function trimDraw() {
    if (!trimCanvas || !trimWave || trimEl.hidden) return;
    const dpr = window.devicePixelRatio || 1;
    const w = trimWave.clientWidth;
    const h = trimWave.clientHeight;
    if (!w || !h) return;
    const pw = Math.round(w * dpr);
    const ph = Math.round(h * dpr);
    if (trimCanvas.width !== pw || trimCanvas.height !== ph) {
      trimCanvas.width = pw;
      trimCanvas.height = ph;
    }
    const ctx = trimCanvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const dur = trim.duration || 1;
    const xOf = (t) => (t / dur) * w;
    const mid = h / 2;
    const maxBar = h - 16;
    const peaks = trim.peaks;

    // Selected section backdrop
    if (trim.sel >= 0 && trim.segs[trim.sel]) {
      const [s, e] = trim.segs[trim.sel];
      ctx.fillStyle = "rgba(184, 224, 58, 0.12)";
      ctx.fillRect(xOf(s), 0, Math.max(1, xOf(e) - xOf(s)), h);
    }

    // Waveform bars: kept = lime, removed = dim
    const step = 3;
    for (let x = 0; x < w; x += step) {
      const t = ((x + step / 2) / w) * dur;
      const idx = trimSegAt(t);
      const peak = peaks ? peaks[Math.min(peaks.length - 1, Math.floor((x / w) * peaks.length))] : 0;
      const bar = Math.max(1.5, peak * maxBar);
      if (idx < 0) ctx.fillStyle = "rgba(238, 245, 239, 0.14)";
      else if (idx === trim.sel) ctx.fillStyle = "#d6f26a";
      else ctx.fillStyle = "rgba(184, 224, 58, 0.85)";
      ctx.fillRect(x, mid - bar / 2, step - 1, bar);
    }

    // Removed-region veil + section boundaries
    ctx.fillStyle = "rgba(0, 0, 0, 0.38)";
    let cursor = 0;
    trim.segs.forEach(([s, e]) => {
      if (s > cursor + 0.001) ctx.fillRect(xOf(cursor), 0, xOf(s) - xOf(cursor), h);
      cursor = Math.max(cursor, e);
    });
    if (cursor < dur - 0.001) ctx.fillRect(xOf(cursor), 0, w - xOf(cursor), h);

    ctx.fillStyle = "rgba(224, 138, 85, 0.9)";
    trim.segs.forEach(([s, e], i) => {
      if (i > 0 || s > 0.02) ctx.fillRect(Math.round(xOf(s)), 0, 1.5, h);
      if (i < trim.segs.length - 1 || e < dur - 0.02) ctx.fillRect(Math.round(xOf(e)) - 1, 0, 1.5, h);
    });

    // Playhead
    const t = trimPlayhead();
    trim.playhead = t;
    const px = Math.max(1, Math.min(w - 1, xOf(t)));
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(px - 1, 0, 2, h);
    ctx.beginPath();
    ctx.moveTo(px - 5, 0);
    ctx.lineTo(px + 5, 0);
    ctx.lineTo(px, 7);
    ctx.closePath();
    ctx.fill();

    if (trimInfo) {
      const kept = trimSum(trim.segs);
      const sections = trimKept().length;
      const where = `${fmtPrecise(t)}`;
      trimInfo.textContent = trimIsEdited()
        ? `${where} · keeping ${fmtDuration(kept)} of ${fmtDuration(trim.duration)} · ${sections} section${sections > 1 ? "s" : ""}`
        : `${where} · whole track ${fmtDuration(trim.duration)}`;
    }
  }

  function trimFocusWave() {
    if (trimWave) trimWave.focus({ preventScroll: true });
  }
  function trimAct(fn) {
    return () => {
      if (busy || !trim.trackId) return;
      fn();
      trimFocusWave();
    };
  }
  if (trimBtns.start) trimBtns.start.addEventListener("click", trimAct(trimStartHere));
  if (trimBtns.end) trimBtns.end.addEventListener("click", trimAct(trimEndHere));
  if (trimBtns.split) trimBtns.split.addEventListener("click", trimAct(trimSplit));
  if (trimBtns.del) trimBtns.del.addEventListener("click", trimAct(trimDelete));
  if (trimBtns.undo) trimBtns.undo.addEventListener("click", trimAct(trimDoUndo));
  if (trimBtns.redo) trimBtns.redo.addEventListener("click", trimAct(trimDoRedo));
  if (trimBtns.reset) trimBtns.reset.addEventListener("click", trimAct(trimResetAll));

  function trimTimeFromEvent(e) {
    const r = trimWave.getBoundingClientRect();
    const x = Math.min(Math.max(e.clientX - r.left, 0), r.width);
    return (x / (r.width || 1)) * trim.duration;
  }
  if (trimWave) {
    trimWave.addEventListener("pointerdown", (e) => {
      if (!trim.trackId) return;
      trim.dragging = true;
      try {
        trimWave.setPointerCapture(e.pointerId);
      } catch (_err) {
        /* ignore */
      }
      const t = trimTimeFromEvent(e);
      trim.sel = trimSegAt(t);
      trimSeek(t);
      trimFocusWave();
    });
    trimWave.addEventListener("pointermove", (e) => {
      if (!trim.dragging) return;
      trimSeek(trimTimeFromEvent(e));
    });
    const endDrag = () => {
      trim.dragging = false;
    };
    trimWave.addEventListener("pointerup", endDrag);
    trimWave.addEventListener("pointercancel", endDrag);
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => trimDraw()).observe(trimWave);
    }
  }

  // Preview plays the edited version: jump over removed parts
  function trimSkipGaps(wrap) {
    if (!trimPreviewIsSource() || !trimIsEdited()) return;
    const kept = trimKept();
    const t = musicPreview.currentTime;
    if (kept.some(([s, e]) => t >= s - 0.03 && t < e)) return;
    const nxt = kept.find(([s]) => s > t);
    if (nxt) {
      musicPreview.currentTime = nxt[0];
    } else if (wrap) {
      musicPreview.currentTime = kept[0][0];
    } else {
      musicPreview.pause();
      musicPreview.currentTime = kept[kept.length - 1][1];
    }
  }
  function trimTick() {
    trim.raf = 0;
    trimSkipGaps(false);
    trimDraw();
    if (!musicPreview.paused && !musicPreview.ended) {
      trim.raf = requestAnimationFrame(trimTick);
    }
  }
  if (musicPreview) {
    musicPreview.addEventListener("play", () => {
      trimSkipGaps(true);
      if (!trim.raf) trim.raf = requestAnimationFrame(trimTick);
    });
    ["pause", "ended", "seeked", "timeupdate", "loadedmetadata"].forEach((ev) =>
      musicPreview.addEventListener(ev, () => trimDraw())
    );
  }

  document.addEventListener("keydown", (e) => {
    if (!trim.trackId || !modeTune || modeTune.hidden) return;
    if (licenseGate && !licenseGate.hidden) return;
    const el = e.target;
    const tag = (el && el.tagName) || "";
    const typing =
      tag === "TEXTAREA" ||
      tag === "SELECT" ||
      (el && el.isContentEditable) ||
      (tag === "INPUT" && !["checkbox", "radio", "button", "range"].includes(el.type));
    if (typing || busy) return;

    const key = e.key;
    const mod = e.metaKey || e.ctrlKey;
    if (mod && !e.altKey && (key === "z" || key === "Z")) {
      e.preventDefault();
      if (e.shiftKey) trimDoRedo();
      else trimDoUndo();
      return;
    }
    if (mod && !e.altKey && (key === "y" || key === "Y")) {
      e.preventDefault();
      trimDoRedo();
      return;
    }
    if (mod || e.altKey) return;

    if (key === "Delete" || key === "Backspace") {
      e.preventDefault();
      trimDelete();
    } else if (key === "s" || key === "S") {
      e.preventDefault();
      trimSplit();
    } else if (key === "[") {
      e.preventDefault();
      trimStartHere();
    } else if (key === "]") {
      e.preventDefault();
      trimEndHere();
    } else if (key === " " || key === "Spacebar") {
      if (tag === "AUDIO" || tag === "BUTTON" || tag === "INPUT" || tag === "A") return;
      e.preventDefault();
      if (!trimPreviewIsSource()) return;
      if (musicPreview.paused) void musicPreview.play().catch(() => {});
      else musicPreview.pause();
    } else if (key === "ArrowLeft" || key === "ArrowRight") {
      if (tag === "AUDIO") return;
      e.preventDefault();
      const step = e.shiftKey ? 0.1 : 1;
      trimSeek(trimPlayhead() + (key === "ArrowRight" ? step : -step));
    }
  });

  async function trimLoad(trackId, duration) {
    trim.trackId = trackId;
    trim.duration = Number(duration) || 0;
    trim.peaks = null;
    trim.segs = trimFull();
    trim.sel = -1;
    trim.undo = [];
    trim.redo = [];
    trim.playhead = 0;
    if (trimEl) trimEl.hidden = false;
    trimUpdate();
    try {
      const res = await fetch(`/api/music/${trackId}/peaks?bins=1200`);
      const data = await res.json().catch(() => ({}));
      if (trim.trackId !== trackId) return;
      if (res.ok && Array.isArray(data.peaks)) trim.peaks = data.peaks;
    } catch (err) {
      console.error(err);
    }
    trimDraw();
  }

  function trimClear() {
    trim.trackId = null;
    trim.duration = 0;
    trim.peaks = null;
    trim.segs = [];
    trim.sel = -1;
    trim.undo = [];
    trim.redo = [];
    trim.playhead = 0;
    if (trimFades) trimFades.checked = false;
    if (trimEl) trimEl.hidden = true;
  }

  async function uploadMusicFile(file) {
    if (!file) return;
    if (tuneHint) tuneHint.textContent = "Loading music…";
    setBusy(true);
    try {
      const body = new FormData();
      body.append("file", file, file.name);
      const res = await fetch("/api/upload-music", { method: "POST", body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : "Could not load music");
      }
      window.__vbTrackId = data.track_id;
      musicPick.classList.add("has-file");
      musicDropTitle.textContent = shortName(data.filename);
      musicDropTitle.title = data.filename || "";
      musicDropMeta.textContent = `${fmtDuration(data.duration)} · imported · ready to tune`;
      setMusicPreview(`/api/music/${data.track_id}`, `Source · ${fmtDuration(data.duration)}`);
      void trimLoad(data.track_id, data.duration);
      if (tuneHint) tuneHint.textContent = "Choose a frequency and tune — or trim the music first";
      syncActionButtons();
      setBusy(false);
    } catch (err) {
      console.error(err);
      if (tuneHint) tuneHint.textContent = err.message || "Could not load music";
      setBusy(false);
    }
  }

  if (musicPick && musicInput) {
    musicPick.addEventListener("click", () => {
      if (busy) return;
      musicInput.value = "";
      musicInput.click();
    });
    musicInput.addEventListener("change", () => {
      const file = musicInput.files && musicInput.files[0];
      if (file) void uploadMusicFile(file);
    });
    ["dragenter", "dragover"].forEach((ev) => {
      musicPick.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        musicPick.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      musicPick.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        musicPick.classList.remove("dragover");
      });
    });
    musicPick.addEventListener("drop", (e) => {
      if (busy) return;
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) void uploadMusicFile(file);
    });
  }

  if (tuneCustom) {
    tuneCustom.addEventListener("input", () => {
      syncActionButtons();
      if (tuneCustom.value.trim() && tuneHint) {
        tuneHint.textContent = "Custom frequency ready";
      }
    });
  }

  function stopTuneCookTimer() {
    if (tuneCookTimer) {
      clearInterval(tuneCookTimer);
      tuneCookTimer = null;
    }
  }

  function tuneCookLabel() {
    if (!tuneCookStartedAt) return "00:00:00";
    return fmtClock((Date.now() - tuneCookStartedAt) / 1000);
  }

  async function pollTuneJob(jobId) {
    const res = await fetch(`/api/job/${jobId}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Job missing");
    const pct = Number(data.progress || 0);
    tuneBarFill.style.width = `${pct}%`;
    tuneStatusPct.textContent = `${Math.round(pct)}%`;
    tuneStatusMsg.textContent = data.message || "Working…";

    if (data.status === "done") {
      stopTuneCookTimer();
      tuneStatusLabel.textContent = "Ready";
      tuneActionMode = "reset";
      styleJobAction(tuneCancel, "reset");
      const url = `/api/download/${jobId}?inline=1`;
      setMusicPreview(url, `Tuned · ${data.result?.label || "frequency"}`);
      if (data.result) {
        const fullName = data.result.filename || "—";
        const r = data.result;
        const rows = [
          ["File", shortName(fullName, 36), fullName],
          ["Saved in", r.folder || "—"],
          ["Tune", r.label || "—"],
        ];
        if (r.engine === "fortune") {
          rows.push(["Processing", r.mode_label || r.processing_mode || "Fortune"]);
          rows.push([
            "Original music",
            r.a4_hz ? `A4 → ${r.a4_hz} Hz (duration preserved)` : "Unchanged (exact overlays / binaural only)",
          ]);
          rows.push([
            "Exact tones",
            (r.tones_hz || []).length ? r.tones_hz.map((h) => `${h} Hz`).join(" · ") : "—",
          ]);
          if (r.overlay_db != null) rows.push(["Overlay level", `${r.overlay_db} dB`]);
          if (r.binaural_hz) {
            rows.push([
              "Binaural",
              `${r.binaural_hz} Hz beat · L${r.binaural_left_hz || "—"} / R${r.binaural_right_hz || "—"}`,
            ]);
            if (r.headphones_note) rows.push(["Listening", r.headphones_note]);
          }
          if (r.tuning_assumed_a440) {
            rows.push(["Tuning note", "Source A4 assumed 440 Hz (not auto-detected)"]);
          }
          const val = r.validation;
          if (val) {
            rows.push(["Validation", val.ok ? "Passed" : "Needs review"]);
          }
        } else {
          rows.push([
            "Pitch",
            r.pitch_hz ? `${r.pitch_hz} Hz (from A440)` : "Original pitch kept",
          ]);
          rows.push([
            "Layers",
            (r.tones_hz || []).length ? r.tones_hz.map((h) => `${h} Hz`).join(" · ") : "—",
          ]);
          rows.push(["Binaural", r.binaural_hz ? `${r.binaural_hz} Hz` : "—"]);
        }
        if (r.trim) {
          const n = (r.trim.sections || []).length;
          rows.push([
            "Trim",
            `Kept ${fmtDuration(r.trim.kept_duration)} of ${fmtDuration(r.trim.source_duration)} · ${n} section${n === 1 ? "" : "s"}`,
          ]);
          rows.push(["Fade at cuts", r.trim.fades ? "On" : "Off"]);
        }
        rows.push(["Length", fmtDuration(r.duration)]);
        rows.push(["Time taken", tuneCookLabel()]);
        fillResult(tuneResult, rows);
        setMoreInfo(tuneMoreInfo, tuneResult, false);
      }
      if (tuneHint) tuneHint.textContent = `Tune complete · ${tuneCookLabel()} — Reset for next job`;
      tuneJobId = null;
      setBusy(false);
      return true;
    }

    if (data.status === "cancelled") {
      stopTuneCookTimer();
      tuneStatus.classList.add("error");
      tuneStatusLabel.textContent = "Cancelled";
      tuneStatusMsg.textContent = "Tune stopped. Reset to clear.";
      tuneActionMode = "reset";
      styleJobAction(tuneCancel, "reset");
      hideMoreInfo(tuneMoreInfo, tuneResult);
      tuneJobId = null;
      setBusy(false);
      return true;
    }

    if (data.status === "error") {
      stopTuneCookTimer();
      tuneStatus.classList.add("error");
      tuneStatusLabel.textContent = "Failed";
      tuneStatusMsg.textContent = data.error || data.message || "Something went wrong";
      tuneActionMode = "reset";
      styleJobAction(tuneCancel, "reset");
      hideMoreInfo(tuneMoreInfo, tuneResult);
      tuneJobId = null;
      setBusy(false);
      return true;
    }

    tuneActionMode = "cancel";
    styleJobAction(tuneCancel, "cancel");
    if (tuneMoreInfo) tuneMoreInfo.hidden = true;
    if (tuneHint) tuneHint.textContent = `Tuning frequency… ${tuneCookLabel()}`;
    return false;
  }

  let tuneActionMode = "cancel";

  function resetTuneForNextJob() {
    if (tunePollTimer) {
      clearInterval(tunePollTimer);
      tunePollTimer = null;
    }
    stopTuneCookTimer();
    tuneCookStartedAt = 0;
    tuneJobId = null;
    tuneActionMode = "cancel";
    if (tuneCancel) {
      tuneCancel.hidden = true;
      tuneCancel.textContent = "Cancel";
      tuneCancel.classList.add("danger");
      tuneCancel.classList.remove("ghost");
    }
    hideMoreInfo(tuneMoreInfo, tuneResult);
    if (tuneStatus) {
      tuneStatus.hidden = true;
      tuneStatus.classList.remove("error");
    }
    window.__vbTrackId = null;
    window.__vbTunePreset = null;
    if (musicInput) musicInput.value = "";
    if (musicPick) musicPick.classList.remove("has-file", "dragover");
    if (musicDropTitle) {
      musicDropTitle.textContent = "Choose or drop music";
      musicDropTitle.title = "";
    }
    if (musicDropMeta) {
      musicDropMeta.textContent = "MP3, WAV, M4A, FLAC · healing · sleep · fortune";
    }
    if (tuneCustom) tuneCustom.value = "";
    if (typeof selectPreset === "function") selectPreset(null);
    else if (tunePresetsEl) {
      tunePresetsEl.querySelectorAll(".is-active").forEach((el) => el.classList.remove("is-active"));
    }
    setMusicPreview("", "");
    trimClear();
    if (tuneHint) tuneHint.textContent = "Choose a music file to begin";
    syncActionButtons();
  }

  if (tuneCancel) {
    tuneCancel.addEventListener("click", async () => {
      if (tuneActionMode === "reset") {
        resetTuneForNextJob();
        return;
      }
      if (!tuneJobId) return;
      tuneCancel.disabled = true;
      tuneCancel.textContent = "Cancelling…";
      try {
        await fetch(`/api/cancel/${tuneJobId}`, { method: "POST" });
      } catch (err) {
        console.error(err);
        tuneCancel.disabled = false;
        tuneCancel.textContent = "Cancel";
      }
    });
  }

  if (tuneForm) {
    tuneForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!window.__vbTrackId) return;
      if (!licensed) {
        await refreshLicense();
        if (!licensed) {
          showUnlicensed("Activate a license to tune music");
          return;
        }
      }
      const customVal = (tuneCustom && tuneCustom.value.trim()) || "";
      const presetVal = customVal ? "" : window.__vbTunePreset || "";
      if (!customVal && !presetVal) {
        if (tuneHint) tuneHint.textContent = "Choose a preset or enter a custom frequency";
        return;
      }

      tuneStatus.hidden = false;
      tuneStatus.classList.remove("error");
      tuneStatusLabel.textContent = "Working";
      tuneStatusPct.textContent = "0%";
      tuneBarFill.style.width = "0%";
      tuneStatusMsg.textContent = "Starting…";
      hideMoreInfo(tuneMoreInfo, tuneResult);
      tuneActionMode = "cancel";
      styleJobAction(tuneCancel, "cancel");
      stopTuneCookTimer();
      tuneCookStartedAt = Date.now();
      tuneCookTimer = setInterval(() => {
        if (tuneHint) tuneHint.textContent = `Tuning frequency… ${tuneCookLabel()}`;
      }, 1000);
      setBusy(true);

      if (tunePollTimer) {
        clearInterval(tunePollTimer);
        tunePollTimer = null;
      }

      const body = new FormData();
      body.append("track_id", window.__vbTrackId);
      body.append("preset", presetVal);
      body.append("custom", customVal);
      if (trim.trackId === window.__vbTrackId && trimIsEdited()) {
        body.append(
          "segments",
          JSON.stringify(trimKept().map(([s, e]) => [Number(s.toFixed(3)), Number(e.toFixed(3))]))
        );
        body.append("fade_cuts", trimFades && trimFades.checked ? "1" : "0");
      }
      const overlayDbEl = document.getElementById("fortune-overlay-db");
      const fortuneField = document.getElementById("fortune-overlay-field");
      if (overlayDbEl && fortuneField && !fortuneField.hidden) {
        body.append("overlay_db", String(overlayDbEl.value || "-33"));
      }

      try {
        const res = await fetch("/api/tune", { method: "POST", body });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(typeof data.detail === "string" ? data.detail : "Could not start tune");
        }
        tuneJobId = data.job_id;
        const jobId = data.job_id;
        const tick = async () => {
          try {
            const done = await pollTuneJob(jobId);
            if (done && tunePollTimer) {
              clearInterval(tunePollTimer);
              tunePollTimer = null;
            }
          } catch (err) {
            stopTuneCookTimer();
            tuneStatus.classList.add("error");
            tuneStatusLabel.textContent = "Failed";
            tuneStatusMsg.textContent = err.message || "Polling failed";
            tuneActionMode = "reset";
            styleJobAction(tuneCancel, "reset");
            tuneJobId = null;
            setBusy(false);
            if (tunePollTimer) {
              clearInterval(tunePollTimer);
              tunePollTimer = null;
            }
          }
        };
        await tick();
        tunePollTimer = setInterval(tick, 800);
      } catch (err) {
        stopTuneCookTimer();
        tuneStatus.classList.add("error");
        tuneStatusLabel.textContent = "Failed";
        tuneStatusMsg.textContent = err.message || "Could not start";
        if (tuneHint) tuneHint.textContent = "Try again";
        tuneActionMode = "reset";
        styleJobAction(tuneCancel, "reset");
        tuneJobId = null;
        setBusy(false);
      }
    });
  }

  async function revealMusic(kind) {
    try {
      const res = await fetch(`/api/reveal/${kind}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Could not reveal");
    } catch (err) {
      if (tuneHint) tuneHint.textContent = err.message || "Could not open folder";
    }
  }

  async function openMusic(kind) {
    try {
      const res = await fetch(`/api/open-file/${kind}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Could not open file");
    } catch (err) {
      if (tuneHint) tuneHint.textContent = err.message || "Could not open file";
    }
  }

  const bind = (id, fn) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("click", fn);
  };
  bind("open-music-input-folder", () => revealMusic("music-input"));
  bind("open-music-output-folder", () => revealMusic("music-output"));
  bind("open-music-input-file", () => openMusic("music-input"));
  bind("open-music-output-file", () => openMusic("music-output"));

  void loadPresets();

  // —— Sync mode ——
  window.__vbSyncMusicId = null;
  window.__vbSyncClips = [];

  const syncForm = document.getElementById("sync-form");
  const syncMusicPick = document.getElementById("sync-music-pick");
  const syncMusicInput = document.getElementById("sync-music-input");
  const syncMusicTitle = document.getElementById("sync-music-title");
  const syncMusicMeta = document.getElementById("sync-music-meta");
  const syncClipPick = document.getElementById("sync-clip-pick");
  const syncClipInput = document.getElementById("sync-clip-input");
  const syncClipTitle = document.getElementById("sync-clip-title");
  const syncClipMeta = document.getElementById("sync-clip-meta");
  const syncClipList = document.getElementById("sync-clip-list");
  const syncHint = document.getElementById("sync-hint");
  const syncStatus = document.getElementById("sync-status");
  const syncStatusLabel = document.getElementById("sync-status-label");
  const syncStatusPct = document.getElementById("sync-status-pct");
  const syncStatusMsg = document.getElementById("sync-status-msg");
  const syncBarFill = document.getElementById("sync-bar-fill");
  const syncCancel = document.getElementById("sync-cancel");
  const syncMoreInfo = document.getElementById("sync-more-info");
  const syncResult = document.getElementById("sync-result");
  const syncPreview = document.getElementById("sync-preview");
  wireMoreInfo(syncMoreInfo, syncResult);
  const syncPreviewEmpty = document.getElementById("sync-preview-empty");
  const syncPreviewCaption = document.getElementById("sync-preview-caption");

  let syncPollTimer = null;
  let syncJobId = null;
  let syncCookTimer = null;
  let syncCookStartedAt = 0;

  function renderSyncClips() {
    if (!syncClipList) return;
    const rows = window.__vbSyncClips || [];
    if (!rows.length) {
      syncClipList.hidden = true;
      syncClipList.innerHTML = "";
      syncActionButtons();
      return;
    }
    syncClipList.hidden = false;
    syncClipList.innerHTML = rows
      .map(
        (c, i) => `<div class="sync-clip-row" data-idx="${i}">
          <div class="sync-clip-meta">
            <strong title="${escapeHtml(c.filename)}">${i + 1}. ${escapeHtml(shortName(c.filename))}</strong>
            <span>${fmtDuration(c.duration)} · ${c.width}×${c.height}${c.has_audio ? " · has audio" : ""}</span>
          </div>
          <div class="sync-clip-controls">
            <label>Loops <input type="number" min="1" max="99" value="${c.loops}" data-loops="${i}" /></label>
            <label><input type="checkbox" data-mute="${i}" ${c.mute ? "checked" : ""} /> Mute clip</label>
            <button type="button" class="btn ghost" data-remove="${i}">Remove</button>
          </div>
        </div>`
      )
      .join("");
    syncClipList.querySelectorAll("[data-loops]").forEach((el) => {
      el.addEventListener("change", () => {
        const i = Number(el.dataset.loops);
        const n = Math.max(1, Math.min(99, parseInt(el.value, 10) || 1));
        el.value = String(n);
        window.__vbSyncClips[i].loops = n;
      });
    });
    syncClipList.querySelectorAll("[data-mute]").forEach((el) => {
      el.addEventListener("change", () => {
        const i = Number(el.dataset.mute);
        window.__vbSyncClips[i].mute = el.checked;
      });
    });
    syncClipList.querySelectorAll("[data-remove]").forEach((el) => {
      el.addEventListener("click", () => {
        const i = Number(el.dataset.remove);
        window.__vbSyncClips.splice(i, 1);
        renderSyncClips();
        if (syncHint) {
          syncHint.textContent = window.__vbSyncClips.length
            ? "Ready — generate when music is set"
            : "Add music and at least one clip";
        }
        syncActionButtons();
      });
    });
    syncActionButtons();
  }

  async function uploadSyncMusic(file) {
    if (!file) return;
    if (syncHint) syncHint.textContent = "Loading music…";
    setBusy(true);
    try {
      const body = new FormData();
      body.append("file", file, file.name);
      const res = await fetch("/api/sync/upload-music", { method: "POST", body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not load music");
      window.__vbSyncMusicId = data.music_id;
      syncMusicPick.classList.add("has-file");
      syncMusicTitle.textContent = shortName(data.filename);
      syncMusicTitle.title = data.filename || "";
      syncMusicMeta.textContent = `${fmtDuration(data.duration)} · music bed ready`;
      if (syncHint) syncHint.textContent = window.__vbSyncClips.length ? "Ready to generate" : "Add at least one clip";
      syncActionButtons();
      setBusy(false);
    } catch (err) {
      if (syncHint) syncHint.textContent = err.message || "Could not load music";
      setBusy(false);
    }
  }

  async function uploadSyncClips(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    if (syncHint) syncHint.textContent = "Loading clips…";
    setBusy(true);
    try {
      for (const file of files) {
        const body = new FormData();
        body.append("file", file, file.name);
        const res = await fetch("/api/sync/upload-clip", { method: "POST", body });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Could not load ${file.name}`);
        window.__vbSyncClips.push({
          clip_id: data.clip_id,
          filename: data.filename,
          duration: data.duration,
          width: data.width,
          height: data.height,
          has_audio: data.has_audio,
          loops: 1,
          mute: true,
        });
      }
      renderSyncClips();
      syncClipPick.classList.add("has-file");
      syncClipTitle.textContent = `${window.__vbSyncClips.length} clip${window.__vbSyncClips.length === 1 ? "" : "s"} added`;
      syncClipMeta.textContent = "Add more anytime · set loops & mute per clip";
      if (syncHint) syncHint.textContent = window.__vbSyncMusicId ? "Ready to generate" : "Add a music track";
      setBusy(false);
    } catch (err) {
      if (syncHint) syncHint.textContent = err.message || "Could not load clips";
      setBusy(false);
    }
  }

  function wireDrop(btn, input, onFiles) {
    if (!btn || !input) return;
    btn.addEventListener("click", () => {
      if (busy) return;
      input.value = "";
      input.click();
    });
    input.addEventListener("change", () => {
      if (input.files && input.files.length) onFiles(input.files);
    });
    ["dragenter", "dragover"].forEach((ev) => {
      btn.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        btn.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      btn.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        btn.classList.remove("dragover");
      });
    });
    btn.addEventListener("drop", (e) => {
      if (busy) return;
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        onFiles(e.dataTransfer.files);
      }
    });
  }

  wireDrop(syncMusicPick, syncMusicInput, (files) => void uploadSyncMusic(files[0]));
  wireDrop(syncClipPick, syncClipInput, (files) => void uploadSyncClips(files));

  function stopSyncCook() {
    if (syncCookTimer) {
      clearInterval(syncCookTimer);
      syncCookTimer = null;
    }
  }

  function syncCookLabel() {
    if (!syncCookStartedAt) return "00:00:00";
    return fmtClock((Date.now() - syncCookStartedAt) / 1000);
  }

  function setSyncPreview(url, caption) {
    if (!syncPreview) return;
    if (!url) {
      try {
        syncPreview.pause();
      } catch (_) {
        /* ignore */
      }
      syncPreview.removeAttribute("src");
      syncPreview.load();
      syncPreview.hidden = true;
      if (syncPreviewEmpty) syncPreviewEmpty.hidden = false;
      if (syncPreviewCaption) syncPreviewCaption.textContent = "No sync video yet";
      return;
    }
    if (syncPreviewEmpty) syncPreviewEmpty.hidden = true;
    syncPreview.hidden = false;
    const bust = url.includes("?") ? `${url}&t=${Date.now()}` : `${url}?t=${Date.now()}`;
    syncPreview.src = bust;
    try {
      syncPreview.load();
    } catch (_) {
      /* ignore */
    }
    if (syncPreviewCaption) syncPreviewCaption.textContent = caption;
  }

  async function pollSyncJob(jobId) {
    const res = await fetch(`/api/job/${jobId}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Job missing");
    const pct = Number(data.progress || 0);
    syncBarFill.style.width = `${pct}%`;
    syncStatusPct.textContent = `${Math.round(pct)}%`;
    syncStatusMsg.textContent = data.message || "Working…";

    if (data.status === "done") {
      stopSyncCook();
      syncStatusLabel.textContent = "Ready";
      syncActionMode = "reset";
      styleJobAction(syncCancel, "reset");
      setSyncPreview(`/api/download/${jobId}?inline=1`, `Sync · ${fmtDuration(data.result?.duration || 0)} · 1920×1080`);
      if (data.result) {
        const fullName = data.result.filename || "—";
        fillResult(syncResult, [
          ["File", shortName(fullName, 36), fullName],
          ["Saved in", data.result.folder || "—"],
          ["Length", fmtDuration(data.result.duration)],
          ["Clips", String(data.result.clips)],
          ["Music", fmtDuration(data.result.music_duration)],
          ["Muted clips", String(data.result.muted_clips)],
          [
            "Loop",
            data.result.loop_mode === "pingpong"
              ? "Ping-pong"
              : `Edge blend ${data.result.fade_seconds ?? "—"}s`,
          ],
          ["Mirror", data.result.mirror ? "On" : "Off"],
          ["Badge", data.result.badge ? "4K ULTRA HD" : "Off"],
          ["Lower thirds", String(data.result.lower_thirds ?? 0)],
          ["Watermark", data.result.watermark || "Off"],
          ["Time taken", syncCookLabel()],
        ]);
        setMoreInfo(syncMoreInfo, syncResult, false);
      }
      if (syncHint) syncHint.textContent = `Sync complete · ${syncCookLabel()} — Reset for next job`;
      syncJobId = null;
      setBusy(false);
      return true;
    }
    if (data.status === "cancelled") {
      stopSyncCook();
      syncStatus.classList.add("error");
      syncStatusLabel.textContent = "Cancelled";
      syncActionMode = "reset";
      styleJobAction(syncCancel, "reset");
      hideMoreInfo(syncMoreInfo, syncResult);
      syncJobId = null;
      setBusy(false);
      return true;
    }
    if (data.status === "error") {
      stopSyncCook();
      syncStatus.classList.add("error");
      syncStatusLabel.textContent = "Failed";
      syncStatusMsg.textContent = data.error || data.message || "Something went wrong";
      syncActionMode = "reset";
      styleJobAction(syncCancel, "reset");
      hideMoreInfo(syncMoreInfo, syncResult);
      syncJobId = null;
      setBusy(false);
      return true;
    }
    syncActionMode = "cancel";
    styleJobAction(syncCancel, "cancel");
    if (syncMoreInfo) syncMoreInfo.hidden = true;
    if (syncHint) syncHint.textContent = `Generating sync video… ${syncCookLabel()}`;
    return false;
  }

  let syncActionMode = "cancel";

  async function resetSyncForNextJob() {
    if (syncPollTimer) {
      clearInterval(syncPollTimer);
      syncPollTimer = null;
    }
    stopSyncCook();
    syncCookStartedAt = 0;
    syncJobId = null;
    syncActionMode = "cancel";
    if (syncCancel) {
      syncCancel.hidden = true;
      syncCancel.textContent = "Cancel";
      syncCancel.classList.add("danger");
      syncCancel.classList.remove("ghost");
    }
    hideMoreInfo(syncMoreInfo, syncResult);
    if (syncStatus) {
      syncStatus.hidden = true;
      syncStatus.classList.remove("error");
    }
    setSyncPreview("");
    await clearSyncSessionPaths();

    window.__vbSyncMusicId = null;
    window.__vbSyncClips = [];
    if (syncMusicInput) syncMusicInput.value = "";
    if (syncClipInput) syncClipInput.value = "";
    if (syncMusicPick) syncMusicPick.classList.remove("has-file", "dragover");
    if (syncMusicTitle) {
      syncMusicTitle.textContent = "Choose or drop music";
      syncMusicTitle.title = "";
    }
    if (syncMusicMeta) {
      syncMusicMeta.textContent =
        "MP3, WAV, M4A · final video length follows this (single clip)";
    }
    if (syncClipPick) syncClipPick.classList.remove("has-file", "dragover");
    if (syncClipTitle) syncClipTitle.textContent = "Add one or more clips";
    if (syncClipMeta) {
      syncClipMeta.textContent = "Click to add · drag clips here · sequence order = add order";
    }
    renderSyncClips();

    const loopMode = document.getElementById("sync-loop-mode");
    const mirror = document.getElementById("sync-mirror");
    const fade = document.getElementById("sync-fade");
    const badge = document.getElementById("sync-badge");
    if (loopMode) {
      loopMode.value = "pingpong";
      loopMode.dispatchEvent(new Event("change"));
    }
    if (mirror) mirror.checked = false;
    if (fade) fade.value = "1.25";
    if (badge) badge.checked = true;
    // Keep watermark text + lower thirds for reuse on the next sync

    if (syncHint) syncHint.textContent = "Add music and at least one clip";
    syncActionButtons();
  }

  if (syncCancel) {
    syncCancel.addEventListener("click", async () => {
      if (syncActionMode === "reset") {
        await resetSyncForNextJob();
        return;
      }
      if (!syncJobId) return;
      syncCancel.disabled = true;
      syncCancel.textContent = "Cancelling…";
      try {
        await fetch(`/api/cancel/${syncJobId}`, { method: "POST" });
      } catch (err) {
        syncCancel.disabled = false;
        syncCancel.textContent = "Cancel";
      }
    });
  }

  if (syncForm) {
    syncForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!window.__vbSyncMusicId || !window.__vbSyncClips.length) return;
      if (!licensed) {
        await refreshLicense();
        if (!licensed) {
          showUnlicensed("Activate a license to use Sync mode");
          return;
        }
      }

      syncStatus.hidden = false;
      syncStatus.classList.remove("error");
      syncStatusLabel.textContent = "Working";
      syncStatusPct.textContent = "0%";
      syncBarFill.style.width = "0%";
      syncStatusMsg.textContent = "Starting…";
      hideMoreInfo(syncMoreInfo, syncResult);
      setSyncPreview("");
      syncActionMode = "cancel";
      styleJobAction(syncCancel, "cancel");
      stopSyncCook();
      syncCookStartedAt = Date.now();
      syncCookTimer = setInterval(() => {
        if (syncHint) syncHint.textContent = `Generating sync video… ${syncCookLabel()}`;
      }, 1000);
      setBusy(true);
      if (syncPollTimer) {
        clearInterval(syncPollTimer);
        syncPollTimer = null;
      }

      const payload = {
        music_id: window.__vbSyncMusicId,
        fade: Number((document.getElementById("sync-fade") || {}).value || 1.25),
        loop_mode: document.getElementById("sync-loop-mode")?.value || "pingpong",
        mirror: !!(document.getElementById("sync-mirror") || {}).checked,
        badge: !!(document.getElementById("sync-badge") || {}).checked,
        lower_thirds: collectLowerThirds("sync"),
        watermark: collectWatermark("sync"),
        clips: window.__vbSyncClips.map((c) => ({
          clip_id: c.clip_id,
          loops: c.loops,
          mute: c.mute,
        })),
      };

      try {
        const res = await fetch("/api/sync/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not start");
        syncJobId = data.job_id;
        const jobId = data.job_id;
        const tick = async () => {
          try {
            const done = await pollSyncJob(jobId);
            if (done && syncPollTimer) {
              clearInterval(syncPollTimer);
              syncPollTimer = null;
            }
          } catch (err) {
            stopSyncCook();
            syncStatus.classList.add("error");
            syncStatusLabel.textContent = "Failed";
            syncStatusMsg.textContent = err.message || "Polling failed";
            syncActionMode = "reset";
            styleJobAction(syncCancel, "reset");
            syncJobId = null;
            setBusy(false);
            if (syncPollTimer) {
              clearInterval(syncPollTimer);
              syncPollTimer = null;
            }
          }
        };
        await tick();
        syncPollTimer = setInterval(tick, 800);
      } catch (err) {
        stopSyncCook();
        syncStatus.classList.add("error");
        syncStatusLabel.textContent = "Failed";
        syncStatusMsg.textContent = err.message || "Could not start";
        syncActionMode = "reset";
        styleJobAction(syncCancel, "reset");
        syncJobId = null;
        setBusy(false);
      }
    });
  }

  bind("open-sync-input-folder", () => revealMusic("sync-input"));
  bind("open-sync-output-folder", () => revealMusic("sync-output"));
  bind("open-sync-input-file", () => openMusic("sync-input"));
  bind("open-sync-output-file", () => openMusic("sync-output"));

  syncActionButtons();
})();
