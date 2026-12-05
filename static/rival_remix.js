/* ==========================================================================
   HHD Muse AI Studio Pro v4.1 — Rival Remix Studio Pro Frontend Engine
   Xưởng Nhân Bản & Chuyển Kiếp Đối Thủ (Giai đoạn 1 + Giai đoạn 2 Khép Kín)
   ========================================================================== */

(function () {
  "use strict";

  const $id = (id) => document.getElementById(id);

  function bridge() {
    return window.__hhdStudioBridge || null;
  }

  function studio() {
    return window.HHDFilmStudio || null;
  }

  function toast(msg, isErr = false) {
    const b = bridge();
    if (b && typeof b.showToast === "function") return b.showToast(msg, isErr);
    console[isErr ? "error" : "log"]("[RivalRemix]", msg);
  }

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function apiJson(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    let data = {};
    try {
      data = await res.json();
    } catch (_) {}
    if (!res.ok) {
      throw new Error(data.detail || data.error || `Lỗi HTTP ${res.status}`);
    }
    return data;
  }

  const rrState = {
    sourceType: "url",
    uploadedFile: null, // { path, filename, ext }
    remixMode: "exact_1to1",
    jobs: [],
    currentJob: null,
    roleMap: {}, // role_id -> char_id
    setMap: {}, // set_key -> set_id
    ttsVoices: [],
    previewAudioPath: "",
    activeAutopilotId: "",
  };

  const GRADE_LABELS = {
    none: "Màu gốc",
    cinema_teal_amber: "LUT Điện Ảnh Teal & Amber",
    wuxia_jade_gold: "LUT Cổ Trang Ngọc Bích",
    vn_golden_nostalgia: "LUT Nắng Vàng Hoài Niệm",
    ink_wash_bw: "LUT Thủy Mặc Đen Trắng",
    noir_thriller: "LUT Trinh Thám Noir",
    vibrant_pop_3d: "LUT 3D Rực Rỡ Pixar",
    night_neon_glow: "LUT Đêm Neon Drone",
  };

  // =========================================================================
  // 1. ĐIỀU HƯỚNG TAB SIDEBAR & LỊCH SỬ DỰ ÁN
  // =========================================================================

  function activateRivalRemixView() {
    document.querySelectorAll(".sidebar .nav").forEach((b) => b.classList.remove("active"));
    const navBtn = document.querySelector('.sidebar .nav[data-view="rival-remix"]');
    if (navBtn) navBtn.classList.add("active");

    document.querySelectorAll("main > .page").forEach((p) => p.classList.add("hidden"));
    const page = $id("view-rival-remix");
    if (page) page.classList.remove("hidden");

    const crumb = $id("crumb");
    if (crumb) crumb.textContent = "XƯỞNG NHÂN BẢN & CHUYỂN KIẾP ĐỐI THỦ";

    populateStyleDropdown();
    renderMappingTables();
    loadRemixJobs();
    loadTtsVoicesIfNeeded();
    resumeLatestAutopilotIfRunning();
  }

  const DEFAULT_VOICE_BY_LANG = {
    vi: "edge:vi-VN-HoaiMyNeural",
    en: "edge:en-US-AvaMultilingualNeural",
    "en-GB": "edge:en-GB-SoniaNeural",
    "zh-CN": "edge:zh-CN-XiaoxiaoNeural",
    zh: "edge:zh-CN-XiaoxiaoNeural",
    "zh-TW": "edge:zh-TW-HsiaoChenNeural",
    ja: "edge:ja-JP-NanamiNeural",
    ko: "edge:ko-KR-SunHiNeural",
    es: "edge:es-MX-DaliaNeural",
    pt: "edge:pt-BR-FranciscaNeural",
    fr: "edge:fr-FR-VivienneMultilingualNeural",
    de: "edge:de-DE-SeraphinaMultilingualNeural",
    ru: "edge:ru-RU-SvetlanaNeural",
    th: "edge:th-TH-PremwadeeNeural",
    id: "edge:id-ID-GadisNeural",
    ms: "edge:ms-MY-YasminNeural",
    tl: "edge:fil-PH-BlessicaNeural",
    km: "edge:km-KH-SreymomNeural",
    lo: "edge:lo-LA-KeomanyNeural",
    hi: "edge:hi-IN-SwaraNeural",
    ar: "edge:ar-SA-ZariyahNeural",
    it: "edge:it-IT-ElsaNeural",
    tr: "edge:tr-TR-EmelNeural",
    pl: "edge:pl-PL-ZofiaNeural",
    nl: "edge:nl-NL-ColetteNeural",
    custom: "gemini:Kore",
  };

  function syncVoiceToTargetLang(rawLang, notify = false) {
    let code = String(rawLang || $id("rr-target-lang")?.value || "vi").trim();
    const customWrap = $id("rr-custom-lang-wrap");
    if (customWrap) {
      customWrap.classList.toggle("hidden", code !== "custom");
    }
    if (code === "same_as_source") {
      code = String(rrState.currentJob?.xray?.detected_language || "vi").trim();
    }
    const voiceSel = $id("rr-tts-voice");
    if (!voiceSel) return;
    const preferred =
      DEFAULT_VOICE_BY_LANG[code] ||
      DEFAULT_VOICE_BY_LANG[code.split("-")[0]] ||
      "gemini:Kore";
    if (Array.from(voiceSel.options).some((o) => o.value === preferred)) {
      voiceSel.value = preferred;
      if (notify) {
        const chosenText = voiceSel.options[voiceSel.selectedIndex]?.text || preferred;
        toast(`🎙️ Đã tự động đồng bộ Giọng đọc bản xứ: ${chosenText}`);
      }
    }
  }

  async function loadTtsVoicesIfNeeded() {
    if (rrState.ttsVoices.length) return;
    try {
      const res = await apiJson("/api/hhd/tts/voices");
      rrState.ttsVoices = res.voices || [];
      const sel = $id("rr-tts-voice");
      if (sel && rrState.ttsVoices.length) {
        sel.innerHTML = rrState.ttsVoices
          .map((v) => `<option value="${esc(v.id)}">${esc(v.label)}</option>`)
          .join("");
        syncVoiceToTargetLang($id("rr-target-lang")?.value || "vi", false);
      }
    } catch (_) {}
  }

  async function loadRemixJobs() {
    try {
      const res = await apiJson("/api/hhd/rival-remix/jobs");
      rrState.jobs = res.jobs || [];
      renderHistoryChips();
      if (!rrState.currentJob && rrState.jobs.length) {
        selectJob(rrState.jobs[0]);
      }
    } catch (_) {}
  }

  function renderHistoryChips() {
    const wrap = $id("rr-history-bar");
    if (!wrap) return;
    if (!rrState.jobs.length) {
      wrap.innerHTML = `<span class="hint" style="font-size:11.5px;">Chưa có lịch sử giải phẫu đối thủ nào. Hãy dán Link hoặc thả Video ở Bước 1!</span>`;
      return;
    }
    const curId = rrState.currentJob ? rrState.currentJob.job_id : "";
    wrap.innerHTML = rrState.jobs
      .slice(0, 10)
      .map(
        (j) => `
      <span class="rr-history-chip ${j.job_id === curId ? "active" : ""}" data-jid="${esc(j.job_id)}" title="${esc(j.title)} (${esc(j.created_at)})">
        <span>🕵️ ${esc((j.title || "Đối thủ").slice(0, 26))}</span>
        <b class="rr-del-job" data-del="${esc(j.job_id)}" style="color:#f87171;margin-left:3px;" title="Xóa dự án này">✕</b>
      </span>`
      )
      .join("");

    wrap.querySelectorAll(".rr-history-chip").forEach((chip) => {
      chip.onclick = (ev) => {
        const delId = ev.target?.dataset?.del;
        if (delId) {
          ev.stopPropagation();
          deleteRemixJob(delId);
          return;
        }
        const found = rrState.jobs.find((x) => x.job_id === chip.dataset.jid);
        if (found) selectJob(found);
      };
    });
  }

  async function deleteRemixJob(jobId) {
    try {
      const res = await apiJson(`/api/hhd/rival-remix/jobs/${encodeURIComponent(jobId)}`, "DELETE");
      rrState.jobs = res.jobs || [];
      if (rrState.currentJob && rrState.currentJob.job_id === jobId) {
        rrState.currentJob = rrState.jobs[0] || null;
      }
      renderHistoryChips();
      renderCurrentJobXray();
      renderRemixOutput();
      toast("🗑 Đã xóa dự án khỏi lịch sử.");
    } catch (e) {
      toast(e.message, true);
    }
  }

  function syncSceneCountLockBadge() {
    const scInput = $id("rr-scene-count");
    const badge = $id("rr-1to1-lock-badge");
    const job = rrState.currentJob;
    const beatsLen = (job?.xray?.original_beats || []).length;
    const dur = Number(job?.xray?.exact_duration_sec || job?.duration || beatsLen * 10 || 0);
    if (!scInput) return;

    if (rrState.remixMode === "exact_1to1") {
      if (beatsLen >= 1) {
        scInput.value = String(beatsLen);
      }
      scInput.readOnly = true;
      scInput.style.opacity = "0.85";
      if (badge) {
        badge.textContent =
          beatsLen >= 1
            ? `⏱ Đang khóa cứng 1:1 = ${beatsLen} cảnh (${dur.toFixed(1)}s gốc)`
            : "⏱ Tự động khóa khớp 1:1 thời lượng gốc";
        badge.style.color = "#34d399";
      }
    } else {
      scInput.readOnly = false;
      scInput.style.opacity = "1";
      if (badge) {
        badge.textContent = "✏️ Chế độ tùy chỉnh số cảnh tự do";
        badge.style.color = "#94a3b8";
      }
    }
  }

  function selectJob(job) {
    rrState.currentJob = job;
    rrState.roleMap = {};
    rrState.setMap = {};
    if (job?.source_url && $id("rr-input-url")) {
      $id("rr-input-url").value = job.source_url;
    }
    renderHistoryChips();
    renderCurrentJobXray();

    const beatsLen = (job?.xray?.original_beats || []).length;
    const scInput = $id("rr-scene-count");
    if (scInput && beatsLen >= 1) {
      scInput.value = String(Math.min(120, Math.max(1, beatsLen)));
    }
    syncSceneCountLockBadge();
    renderRemixOutput();
  }

  // =========================================================================
  // 2. BƯỚC 01 & 02: THU THẬP ĐA NGUỒN & HIỂN THỊ BẢNG X-QUANG DNA VIRAL
  // =========================================================================

  function setSourceTab(type) {
    rrState.sourceType = type;
    document.querySelectorAll(".rr-source-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.src === type);
    });
    ["url", "file", "script"].forEach((k) => {
      const p = $id(`rr-src-pane-${k}`);
      if (p) p.classList.toggle("hidden", k !== type);
    });
  }

  function setRemixMode(mode) {
    rrState.remixMode = mode;
    document.querySelectorAll(".rr-mode-card").forEach((el) => {
      el.classList.toggle("active", el.dataset.mode === mode);
    });
    syncSceneCountLockBadge();
  }

  function populateStyleDropdown() {
    const sel = $id("rr-style-select");
    const sel1c = $id("rr-1click-style");
    const langMain = $id("rr-target-lang");
    const lang1c = $id("rr-1click-lang");
    if (langMain && lang1c && !lang1c.options.length) {
      lang1c.innerHTML = langMain.innerHTML;
      lang1c.value = langMain.value || "vi";
    }

    const b = bridge();
    if (!sel || !b) return;
    const curVal = sel.value || (sel1c && sel1c.value) || "";
    const templates = b.state.templates || [];
    const groups = {};
    templates.forEach((t) => {
      const cat = b.resolveStyleCategory ? b.resolveStyleCategory(t) : t.category || "custom";
      const meta = b.getCategoryMeta ? b.getCategoryMeta(cat) : { label: cat };
      const gLabel = meta.label || "Phong cách";
      if (!groups[gLabel]) groups[gLabel] = [];
      groups[gLabel].push(t);
    });

    let html = `<option value="">-- Chọn Phong cách trong Kho ${templates.length || 76} Style Phim Trường 5 Lớp --</option>`;
    Object.keys(groups).forEach((gName) => {
      html += `<optgroup label="${esc(gName)}">`;
      groups[gName].forEach((t) => {
        html += `<option value="${esc(t.template_id)}">${esc(t.name)}</option>`;
      });
      html += `</optgroup>`;
    });
    sel.innerHTML = html;
    if (sel1c) sel1c.innerHTML = html;

    const pickVal = curVal && Array.from(sel.options).some((o) => o.value === curVal) ? curVal : (templates[0]?.template_id || "");
    if (pickVal) {
      sel.value = pickVal;
      if (sel1c) sel1c.value = pickVal;
    }
    updateStyleBadgeHint();
  }

  function updateStyleBadgeHint() {
    const hintEl = $id("rr-style-rig-hint");
    const sel = $id("rr-style-select");
    const b = bridge();
    if (!hintEl || !sel || !b) return;
    const tpl = (b.state.templates || []).find((t) => t.template_id === sel.value);
    if (!tpl) {
      hintEl.textContent = "💡 Chọn 1 Style để khóa tự động Ống kính DOP + Ánh sáng + Bảng màu + Màu Hậu Kỳ FFmpeg LUT.";
      return;
    }
    const grade = GRADE_LABELS[tpl.post_grade_preset] || "Màu gốc";
    hintEl.innerHTML = `🎬 Đã khóa Rig 5 Lớp: <b style="color:#38bdf8;">${esc(tpl.name)}</b> · Hậu kỳ: <b style="color:#fbbf24;">${esc(grade)}</b> · Phụ đề: <b style="color:#34d399;">${esc(tpl.default_sub_preset || "tiktok_gold")}</b>`;
  }

  function renderCurrentJobXray() {
    const emptyBox = $id("rr-xray-empty");
    const bodyBox = $id("rr-xray-content");
    if (!emptyBox || !bodyBox) return;

    const job = rrState.currentJob;
    if (!job || !job.xray) {
      emptyBox.classList.remove("hidden");
      bodyBox.classList.add("hidden");
      return;
    }
    emptyBox.classList.add("hidden");
    bodyBox.classList.remove("hidden");

    const xr = job.xray;
    const dna = xr.viral_dna || {};

    const titleEl = $id("rr-xray-title");
    if (titleEl) {
      const langBadge = xr.detected_language_label || xr.detected_language || "Tự động";
      titleEl.innerHTML = `${esc(xr.detected_title_vi || job.title)} <span class="badge" style="background:rgba(14,165,233,0.22);color:#7dd3fc;margin-left:6px;">🌍 Gốc: ${esc(langBadge)}</span> <span class="badge" style="background:rgba(16,185,129,0.2);color:#34d399;margin-left:4px;">Viral Score: ${esc(dna.viral_score || 90)}/100</span> ${
        xr.is_silent_visual
          ? `<span class="badge" style="background:rgba(245,158,11,0.2);color:#fbbf24;margin-left:4px;">🐾 Video Hành Động / Ít Lời</span>`
          : ""
      }`;
    }

    const sumEl = $id("rr-xray-summary");
    if (sumEl) {
      const beatsNow = (xr.original_beats || []).length;
      const expectedSlots = Math.max(1, Math.round(Number(job.duration || 0) / 10));
      if (job.duration >= 25 && beatsNow < Math.floor(expectedSlots * 0.7) && job.source_url) {
        sumEl.innerHTML = `${esc(xr.source_summary_vi || "")} <div style="margin-top:8px;padding:8px 10px;border-radius:8px;background:rgba(245,158,11,0.16);border:1px solid rgba(251,191,36,0.45);color:#fde68a;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;"><span>⚡ Bản phân tích cũ mới có ${beatsNow} nhịp cho video ${job.duration}s. Bấm để bóc tách chuẩn 1:1 đủ <b>${expectedSlots} cảnh x 10s</b> (dùng ngay file MP4 đã tải sẵn trên máy):</span><button type="button" class="btn primary" id="rr-btn-reanalyze-1to1" style="padding:5px 10px;font-size:11.5px;background:#059669;color:#fff;font-weight:800;">🔄 Quét Lại Chuẩn 1:1 (${expectedSlots} Cảnh)</button></div>`;
        const reBtn = $id("rr-btn-reanalyze-1to1");
        if (reBtn) {
          reBtn.onclick = () => {
            setSourceTab("url");
            if ($id("rr-input-url")) $id("rr-input-url").value = job.source_url;
            $id("rr-btn-analyze")?.click();
          };
        }
      } else {
        sumEl.textContent = xr.source_summary_vi || "";
      }
    }

    // Dải Keyframe Filmstrip
    const strip = $id("rr-kf-strip");
    if (strip) {
      const kfs = job.keyframes || [];
      if (!kfs.length) {
        strip.classList.add("hidden");
      } else {
        strip.classList.remove("hidden");
        strip.innerHTML = kfs
          .map(
            (k) => `
          <div class="rr-kf-item" data-img="${esc(k.url)}" title="Bấm để phóng to khung hình gốc giây ${k.ts_sec}s">
            <img src="${esc(k.url)}" alt="KF ${k.index}" loading="lazy">
            <span class="rr-kf-time">${k.ts_sec}s</span>
          </div>`
          )
          .join("");
        strip.querySelectorAll(".rr-kf-item").forEach((el) => {
          el.onclick = () => {
            if (window.HHDContextMenu && typeof window.HHDContextMenu.openImageLightbox === "function") {
              window.HHDContextMenu.openImageLightbox(el.dataset.img, "Khung hình bóc tách từ video đối thủ");
            } else {
              window.open(el.dataset.img, "_blank");
            }
          };
        });
      }
    }

    if ($id("rr-dna-hook")) $id("rr-dna-hook").textContent = dna.hook_0_3s || "—";
    if ($id("rr-dna-pacing")) $id("rr-dna-pacing").textContent = dna.pacing_rhythm || "—";
    if ($id("rr-dna-climax")) $id("rr-dna-climax").textContent = dna.conflict_climax || "—";
    if ($id("rr-dna-twist")) $id("rr-dna-twist").textContent = dna.twist_cta || "—";

    const beatWrap = $id("rr-orig-beats");
    if (beatWrap) {
      const beats = xr.original_beats || [];
      beatWrap.innerHTML = beats
        .map((b) => {
          const hasOrigDiff =
            b.original_text &&
            b.original_text.trim() &&
            b.original_text.trim().toLowerCase() !== String(b.transcript_or_sub || "").trim().toLowerCase();
          return `
        <div class="rr-beat-item">
          <strong style="color:#38bdf8;">#${b.beat_no} [${esc(b.time_range)}]</strong> · <span style="color:#fbbf24;">${esc(b.transcript_or_sub)}</span>
          ${hasOrigDiff ? `<div style="color:#c084fc;font-size:10.8px;margin-top:2px;">💬 Gốc: ${esc(b.original_text)}</div>` : ""}
          <div style="color:#94a3b8;margin-top:2px;">🎥 ${esc(b.visual_action)}</div>
        </div>`;
        })
        .join("");
    }

    renderMappingTables();
  }

  function renderMappingTables() {
    const roleWrap = $id("rr-role-map-list");
    const setWrap = $id("rr-set-map-list");
    if (!roleWrap || !setWrap) return;

    const b = bridge();
    const s = studio();
    const chars = (b && b.state && b.state.characters) || [];
    const sets = (s && s.studioState && s.studioState.sets) || [];

    const job = rrState.currentJob;
    const roles = (job && job.xray && job.xray.detected_roles) || [];
    const detSets = (job && job.xray && job.xray.detected_sets) || [];

    if (!roles.length) {
      roleWrap.innerHTML = `<div class="hint" style="font-size:11.5px;">Giải phẫu video đối thủ trước để tự động hiện danh sách Vai diễn gốc cần thay mặt.</div>`;
    } else {
      roleWrap.innerHTML = roles
        .map((r, idx) => {
          if (rrState.roleMap[r.role_id] === undefined && chars[idx]) {
            rrState.roleMap[r.role_id] = chars[idx].id;
          }
          const curCid = rrState.roleMap[r.role_id] || "";
          const opts =
            `<option value="">-- Không khóa mặt cố định (AI tự vẽ mới) --</option>` +
            chars
              .map(
                (c) =>
                  `<option value="${esc(c.id)}" ${c.id === curCid ? "selected" : ""}>🧑 ${esc(c.name)} (${esc(c.tag || "")})${c.ref ? " · Có ảnh @ref" : ""}</option>`
              )
              .join("");
          return `
          <div class="rr-map-row">
            <div>
              <strong style="font-size:12px;color:#f8fafc;">${esc(r.name)}</strong>
              <small style="display:block;font-size:10.5px;color:#94a3b8;">${esc(r.original_traits || r.role_type || "")}</small>
            </div>
            <span style="color:#34d399;font-weight:900;">➔</span>
            <select class="rr-role-sel" data-rid="${esc(r.role_id)}">${opts}</select>
            <button type="button" class="btn secondary rr-spawn-actor-btn" data-rid="${esc(r.role_id)}" data-rname="${esc(r.name)}" style="padding:4px 8px;font-size:11px;white-space:nowrap;" title="Tạo nhanh 1 Diễn viên mới vào Kho Nhân Vật">＋ Tạo DV</button>
          </div>`;
        })
        .join("");

      roleWrap.querySelectorAll(".rr-role-sel").forEach((sel) => {
        sel.onchange = () => {
          rrState.roleMap[sel.dataset.rid] = sel.value;
        };
      });

      roleWrap.querySelectorAll(".rr-spawn-actor-btn").forEach((btn) => {
        btn.onclick = async () => {
          const defaultName = `${btn.dataset.rname} (K94)`;
          const name = prompt("Nhập tên Diễn viên mới của riêng kênh bạn:", defaultName);
          if (!name || !name.trim()) return;
          const outfit = prompt(
            "Mô tả ngoại hình & trang phục đặc trưng (tiếng Anh hoặc tiếng Việt):",
            "Distinctive charismatic protagonist, signature modern outfit, clean expressive face"
          );
          if (outfit === null) return;
          try {
            const res = await apiJson("/api/hhd/rival-remix/spawn-actor-from-role", "POST", {
              name: name.trim(),
              clothing: outfit.trim(),
            });
            if (b && b.state) b.state.characters = res.characters || [];
            if (s && typeof s.renderCastingBank === "function") s.renderCastingBank();
            rrState.roleMap[btn.dataset.rid] = res.character.id;
            renderMappingTables();
            toast(`✅ Đã tạo diễn viên "${res.character.name}" & tự động gắn vào vai diễn!`);
          } catch (e) {
            toast(e.message, true);
          }
        };
      });
    }

    if (!detSets.length) {
      setWrap.innerHTML = `<div class="hint" style="font-size:11.5px;">Danh sách bối cảnh gốc sẽ hiện tại đây sau Bước 1.</div>`;
    } else {
      setWrap.innerHTML = detSets
        .map((st, idx) => {
          if (rrState.setMap[st.set_key] === undefined && sets[idx]) {
            rrState.setMap[st.set_key] = sets[idx].id;
          }
          const curSid = rrState.setMap[st.set_key] || "";
          const opts =
            `<option value="">-- AI tự thiết kế bối cảnh mới theo Style --</option>` +
            sets
              .map(
                ( item ) =>
                  `<option value="${esc(item.id)}" ${item.id === curSid ? "selected" : ""}>🏛 ${esc(item.name)}${item.ref ? " · Có ảnh Set" : ""}</option>`
              )
              .join("");
          return `
          <div class="rr-map-row" style="grid-template-columns: 1fr auto minmax(210px, 1.25fr);">
            <div>
              <strong style="font-size:12px;color:#f8fafc;">${esc(st.name)}</strong>
              <small style="display:block;font-size:10.5px;color:#94a3b8;">${esc(st.original_env || "")}</small>
            </div>
            <span style="color:#38bdf8;font-weight:900;">➔</span>
            <select class="rr-set-sel" data-skey="${esc(st.set_key)}">${opts}</select>
          </div>`;
        })
        .join("");

      setWrap.querySelectorAll(".rr-set-sel").forEach((sel) => {
        sel.onchange = () => {
          rrState.setMap[sel.dataset.skey] = sel.value;
        };
      });
    }
  }

  // =========================================================================
  // 3. HIỂN THỊ KẾT QUẢ CHUYỂN KIẾP & 3 ĐÍCH XUẤT BẢN 1-CLICK
  // =========================================================================

  function renderRemixOutput() {
    const emptyEl = $id("rr-result-empty");
    const boxEl = $id("rr-result-box");
    if (!emptyEl || !boxEl) return;

    const res = rrState.currentJob ? rrState.currentJob.remix_result : null;
    if (!res) {
      emptyEl.classList.remove("hidden");
      boxEl.classList.add("hidden");
      return;
    }
    emptyEl.classList.add("hidden");
    boxEl.classList.remove("hidden");

    if ($id("rr-out-title")) $id("rr-out-title").value = res.new_title || "";
    if ($id("rr-out-summary")) {
      $id("rr-out-summary").textContent =
        res.creative_changes_summary_vi || `Đã chuyển thể sang phong cách ${res.style_name || "Phim Trường"}.`;
    }
    if ($id("rr-out-script")) $id("rr-out-script").value = res.full_narration_script || "";
    if ($id("rr-out-hashtags")) $id("rr-out-hashtags").textContent = (res.hashtags || []).join(" ");

    const hooksWrap = $id("rr-out-hooks");
    if (hooksWrap) {
      hooksWrap.innerHTML = (res.hook_variants || [])
        .map(
          (hk, idx) =>
            `<button type="button" class="rr-hook-pill" data-hook="${esc(hk)}" title="Bấm để chèn câu Hook này lên đầu Lời bình TTS">🪝 <b>Hook #${
              idx + 1
            }:</b> ${esc(hk)}</button>`
        )
        .join("");
      hooksWrap.querySelectorAll(".rr-hook-pill").forEach((btn) => {
        btn.onclick = () => {
          const ta = $id("rr-out-script");
          if (!ta) return;
          const hk = btn.dataset.hook || "";
          if (!ta.value.startsWith(hk)) {
            ta.value = hk + "\n" + ta.value.trim();
            res.full_narration_script = ta.value;
            toast("🪝 Đã gắn câu Hook mới lên đầu Lời bình Voice TTS!");
          }
        };
      });
    }

    const scenesWrap = $id("rr-out-scenes");
    if (scenesWrap) {
      const scenes = res.scenes || [];
      scenesWrap.innerHTML = scenes
        .map(
          (sc, i) => `
        <div class="rr-scene-card" data-sidx="${i}">
          <div class="rr-scene-head">
            <strong style="color:#34d399;font-size:12.5px;">🎬 Cảnh #${sc.scene_no} · <span style="color:#fbbf24;">[${esc(sc.time_range || `${i * 10}s - ${(i + 1) * 10}s`)}]</span> (${esc(sc.shot_type)})</strong>
            <span style="font-size:11px;color:#38bdf8;">${(sc.compiled_refs || []).length} ảnh @ref</span>
          </div>
          <label style="font-size:11px;color:#cbd5e1;margin-bottom:4px;">🗣 Câu thoại / Lời bình cảnh #${sc.scene_no} (Khớp mốc ${esc(sc.time_range || "10s")})
            <input type="text" class="rr-sc-vo" data-idx="${i}" value="${esc(sc.voiceover_line || "")}" style="margin-top:2px;font-size:12px;">
          </label>
          <label style="font-size:11px;color:#94a3b8;margin-top:5px;">🎥 Prompt Quay Muse 5 Lớp (Đã tiêm Style + DOP + Diễn viên)
            <textarea class="rr-sc-prompt" data-idx="${i}" rows="3" style="margin-top:2px;font-size:11.5px;">${esc(sc.compiled_prompt || "")}</textarea>
          </label>
        </div>`
        )
        .join("");

      scenesWrap.querySelectorAll(".rr-sc-vo").forEach((inp) => {
        inp.oninput = () => {
          const idx = Number(inp.dataset.idx);
          if (res.scenes[idx]) {
            res.scenes[idx].voiceover_line = inp.value;
            const fullTa = $id("rr-out-script");
            if (fullTa) {
              res.full_narration_script = res.scenes.map((x) => x.voiceover_line || "").filter(Boolean).join("\n");
              fullTa.value = res.full_narration_script;
            }
          }
        };
      });
      scenesWrap.querySelectorAll(".rr-sc-prompt").forEach((ta) => {
        ta.oninput = () => {
          const idx = Number(ta.dataset.idx);
          if (res.scenes[idx]) res.scenes[idx].compiled_prompt = ta.value;
        };
      });
    }
  }

  function downloadTextFile(filename, content) {
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 250);
  }

  function formatSecSrt(sec) {
    const msTotal = Math.max(0, Math.round(Number(sec || 0) * 1000));
    const h = Math.floor(msTotal / 3600000);
    const m = Math.floor((msTotal % 3600000) / 60000);
    const s = Math.floor((msTotal % 60000) / 1000);
    const ms = msTotal % 1000;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")},${String(ms).padStart(3, "0")}`;
  }

  // =========================================================================
  // 4. GẮN SỰ KIỆN TƯƠNG TÁC TOÀN XƯỞNG
  // =========================================================================

  function bindRivalRemixEvents() {
    // Điều hướng Sidebar
    const navBtn = document.querySelector('.sidebar .nav[data-view="rival-remix"]');
    if (navBtn) {
      navBtn.addEventListener("click", (ev) => {
        ev.preventDefault();
        activateRivalRemixView();
      });
    }

    // Nút mở nhanh từ tab Hậu kỳ & Clone cũ
    const btnJumpFromPostprod = $id("hhd-btn-jump-rival-remix");
    if (btnJumpFromPostprod) {
      btnJumpFromPostprod.onclick = () => activateRivalRemixView();
    }

    // Chuyển nguồn đầu vào
    document.querySelectorAll(".rr-source-tab").forEach((btn) => {
      btn.onclick = () => setSourceTab(btn.dataset.src);
    });

    // Chuyển chế độ Chuyển Kiếp
    document.querySelectorAll(".rr-mode-card").forEach((card) => {
      card.onclick = () => setRemixMode(card.dataset.mode);
    });

    // Tải tệp Video / Audio đối thủ lên
    const dropzone = $id("rr-file-dropzone");
    const fileInput = $id("rr-file-input");
    if (dropzone && fileInput) {
      dropzone.onclick = () => fileInput.click();
      fileInput.onchange = async () => {
        const f = fileInput.files && fileInput.files[0];
        if (!f) return;
        const lbl = $id("rr-file-chosen-label");
        if (lbl) lbl.textContent = `⏳ Đang nạp tệp "${f.name}"...`;
        try {
          const fd = new FormData();
          fd.append("file", f);
          const resp = await fetch("/api/hhd/rival-remix/upload-media", { method: "POST", body: fd });
          const data = await resp.json();
          if (!resp.ok) throw new Error(data.detail || "Lỗi tải tệp.");
          rrState.uploadedFile = data;
          if (lbl) lbl.innerHTML = `✅ Đã sẵn sàng giải phẫu: <b style="color:#34d399;">${esc(data.filename)}</b>`;
          toast(`📥 Đã nạp tệp "${data.filename}"!`);
        } catch (e) {
          if (lbl) lbl.textContent = `❌ ${e.message}`;
          toast(e.message, true);
        }
      };
    }

    // Đổi Style hiển thị Rig Hint & Đổi Ngôn ngữ đầu ra tự đồng bộ Giọng đọc TTS
    const styleSel = $id("rr-style-select");
    if (styleSel) {
      styleSel.onchange = updateStyleBadgeHint;
    }
    const targetLangSel = $id("rr-target-lang");
    if (targetLangSel) {
      targetLangSel.onchange = () => syncVoiceToTargetLang(targetLangSel.value, true);
    }

    // Nút BƯỚC 1: GIẢI PHẪU X-QUANG ĐA NGÔN NGỮ ĐỐI THỦ
    const btnAnalyze = $id("rr-btn-analyze");
    if (btnAnalyze) {
      btnAnalyze.onclick = async () => {
        const payload = {
          source_type: rrState.sourceType,
          url: ($id("rr-input-url")?.value || "").trim(),
          uploaded_path: rrState.uploadedFile ? rrState.uploadedFile.path : "",
          raw_script: ($id("rr-input-script")?.value || "").trim(),
          source_lang_hint: $id("rr-source-lang-hint")?.value || "auto",
        };
        const origHtml = btnAnalyze.innerHTML;
        try {
          btnAnalyze.disabled = true;
          btnAnalyze.textContent = "🔬 Đang tải, cắt Keyframe FFmpeg & quét X-Quang đa ngôn ngữ bằng Gemini Multimodal...";
          const res = await apiJson("/api/hhd/rival-remix/analyze", "POST", payload);
          rrState.jobs = [res.job, ...rrState.jobs.filter((x) => x.job_id !== res.job.job_id)];
          selectJob(res.job);
          toast(
            `🎯 Đã giải phẫu xong "${res.job.title}" [Ngôn ngữ gốc: ${res.job.xray?.detected_language_label || res.job.xray?.detected_language || "Tự động"}] · ${(res.job.xray?.original_beats || []).length} cảnh!`
          );
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnAnalyze.disabled = false;
          btnAnalyze.innerHTML = origHtml;
        }
      };
    }

    // Nút BƯỚC 2: CHUYỂN KIẾP KỊCH BẢN & ĐÓNG VÂN TAY PHIM TRƯỜNG
    const btnTransform = $id("rr-btn-transform");
    if (btnTransform) {
      btnTransform.onclick = async () => {
        if (!rrState.currentJob || !rrState.currentJob.xray) {
          return toast("Vui lòng chạy Bước 1 (Giải Phẫu X-Quang Đối Thủ) trước!", true);
        }
        const chosenLang = $id("rr-target-lang")?.value || "vi";
        const customLang = ($id("rr-custom-target-lang")?.value || "").trim();
        if (chosenLang === "custom" && !customLang) {
          return toast("Vui lòng nhập tên Ngôn ngữ Đầu Ra bạn muốn xuất!", true);
        }
        const origHtml = btnTransform.innerHTML;
        try {
          btnTransform.disabled = true;
          btnTransform.textContent = "✨ AI Đạo Diễn đang Chuyển Kiếp sang ngôn ngữ đầu ra & Khóa Rig Phim Trường 5 Lớp...";
          const res = await apiJson("/api/hhd/rival-remix/transform", "POST", {
            job_id: rrState.currentJob.job_id,
            xray: rrState.currentJob.xray,
            remix_mode: rrState.remixMode,
            target_lang: chosenLang,
            custom_target_lang: customLang,
            scene_count: parseInt($id("rr-scene-count")?.value || "6", 10),
            ratio: $id("rr-ratio")?.value || "9:16",
            custom_universe_hint: ($id("rr-universe-hint")?.value || "").trim(),
            template_id: $id("rr-style-select")?.value || "",
            role_mapping: rrState.roleMap,
            set_mapping: rrState.setMap,
          });
          rrState.currentJob.remix_result = res.remix_result;
          syncVoiceToTargetLang(res.remix_result.target_lang || chosenLang, false);
          renderRemixOutput();
          toast(
            `🎉 Đã xuất kịch bản [${res.remix_result.target_lang_label || chosenLang}]: "${res.remix_result.new_title}" (${res.remix_result.scenes.length} cảnh · Giọng đọc đã tự đồng bộ)!`
          );
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnTransform.disabled = false;
          btnTransform.innerHTML = origHtml;
        }
      };
    }

    // Đồng bộ chỉnh sửa Tiêu đề & Kịch bản chữ
    const outTitle = $id("rr-out-title");
    if (outTitle) {
      outTitle.oninput = () => {
        if (rrState.currentJob?.remix_result) rrState.currentJob.remix_result.new_title = outTitle.value;
      };
    }
    const outScript = $id("rr-out-script");
    if (outScript) {
      outScript.oninput = () => {
        if (rrState.currentJob?.remix_result) rrState.currentJob.remix_result.full_narration_script = outScript.value;
      };
    }

    // Copy & Tải File Kịch bản / SRT
    const btnCopyScript = $id("rr-btn-copy-script");
    if (btnCopyScript) {
      btnCopyScript.onclick = async () => {
        const res = rrState.currentJob?.remix_result;
        if (!res) return;
        const fullTxt = [
          `TIÊU ĐỀ: ${res.new_title}`,
          `HASHTAGS: ${(res.hashtags || []).join(" ")}`,
          "",
          "=== LỜI BÌNH ĐỌC VOICE (TTS) ===",
          res.full_narration_script || "",
          "",
          "=== CHUỖI PROMPT QUAY MUSE 10 GIÂY ===",
          ...(res.scenes || []).map((s) => `[Cảnh ${s.scene_no}] ${s.compiled_prompt}`),
        ].join("\n");
        await navigator.clipboard.writeText(fullTxt);
        toast("📋 Đã sao chép trọn bộ Tiêu đề + Lời bình + Prompt Muse vào Clipboard!");
      };
    }

    const btnExportTxt = $id("rr-btn-export-txt");
    if (btnExportTxt) {
      btnExportTxt.onclick = () => {
        const res = rrState.currentJob?.remix_result;
        if (!res) return;
        const content = [
          `TIÊU ĐỀ: ${res.new_title}`,
          `HASHTAGS: ${(res.hashtags || []).join(" ")}`,
          "",
          "=== 3 PHƯƠNG ÁN CÂU HOOK 0-3S ===",
          ...(res.hook_variants || []).map((h, i) => `${i + 1}. ${h}`),
          "",
          "=== LỜI BÌNH ĐỌC VOICE (TTS) ===",
          res.full_narration_script || "",
          "",
          "=== BẢNG PHÂN CẢNH QUAY MUSE (10 GIÂY/CẢNH) ===",
          ...(res.scenes || []).map((s) => `--- CẢNH #${s.scene_no} (${s.shot_type}) ---\nLời bình: ${s.voiceover_line}\nPrompt: ${s.compiled_prompt}\n`),
        ].join("\n");
        downloadTextFile(`${(res.new_title || "KichBan_K94").slice(0, 35)}.txt`, content);
      };
    }

    const btnExportSrt = $id("rr-btn-export-srt");
    if (btnExportSrt) {
      btnExportSrt.onclick = () => {
        const res = rrState.currentJob?.remix_result;
        if (!res) return;
        const srtBlocks = (res.scenes || []).map((s, idx) => {
          const st = s.start_sec !== undefined ? Number(s.start_sec) : idx * 10;
          const en = s.end_sec !== undefined ? Number(s.end_sec) : (idx + 1) * 10;
          return `${idx + 1}\n${formatSecSrt(st)} --> ${formatSecSrt(en)}\n${s.voiceover_line || s.action || `Cảnh ${idx + 1}`}`;
        });
        downloadTextFile(`${(res.new_title || "PhuDe_1to1_K94").slice(0, 35)}.srt`, srtBlocks.join("\n\n"));
      };
    }

    // ĐÍCH 1 (GIAI ĐOẠN 1): ĐẨY 1-CLICK SANG BÀN STORYBOARD PHIM TRƯỜNG
    const btnPushStoryboard = $id("rr-btn-push-storyboard");
    if (btnPushStoryboard) {
      btnPushStoryboard.onclick = () => {
        const res = rrState.currentJob?.remix_result;
        const s = studio();
        const b = bridge();
        if (!res || !res.scenes?.length) return toast("Chưa có phân cảnh nào để đẩy sang Storyboard!", true);
        if (!s || !b) return toast("Mô-đun Phim Trường chưa sẵn sàng.", true);

        // 1. Kích hoạt đúng Phong cách 5 Lớp đã chọn
        const tplId = $id("rr-style-select")?.value || res.template_id || "";
        if (tplId) {
          b.state.selectedTemplateId = tplId;
        }
        // 2. Bật sẵn các Diễn viên & Bối cảnh đã ánh xạ
        const mappedCharIds = Object.values(rrState.roleMap).filter(Boolean);
        if (mappedCharIds.length && b.state.selectedCharIds instanceof Set) {
          b.state.selectedCharIds = new Set(mappedCharIds);
        }
        const mappedSetIds = Object.values(rrState.setMap).filter(Boolean);
        if (mappedSetIds.length && s.studioState?.selectedSetIds instanceof Set) {
          s.studioState.selectedSetIds = new Set(mappedSetIds);
        }
        const ratioSel = $id("hhd-compose-ratio");
        if (ratioSel && res.ratio) ratioSel.value = res.ratio;

        // 3. Đổ toàn bộ thẻ phân cảnh vào Bàn Storyboard
        s.studioState.storyboardCards = res.scenes.map((sc, idx) => ({
          id: sc.id || `sb_${Date.now()}_${idx}`,
          scene_no: idx + 1,
          shot_type: sc.shot_type || "medium_action",
          set_id: sc.set_id || "",
          char_ids: Array.isArray(sc.char_ids) ? [...sc.char_ids] : [],
          action: sc.voiceover_line || sc.action || "",
          s02: sc.s02 || "",
          s25: sc.s25 || "",
          s58: sc.s58 || "",
          s810: sc.s810 || "",
          end_frame: sc.end_frame || "",
        }));

        // 4. Chuyển sang tab Phim Trường -> Bàn Storyboard
        const navBank = document.querySelector('.sidebar .nav[data-view="style-bank"]');
        if (navBank) navBank.click();
        s.renderLookbookGrid();
        s.renderCastingBank();
        s.renderSetBank();
        s.switchDepartment("storyboard");
        s.switchStoryboardView("cards");
        s.renderStoryboardList();
        toast(`🎬 Đã nạp ${res.scenes.length} cảnh sang Bàn Storyboard Phim Trường! Anh có thể duyệt hoặc bấm Quay ngay.`);
      };
    }

    // ĐÍCH 2: ĐẨY THẲNG VÀO HÀNG ĐỢI VIDEO MUSE (CÓ NỐI CHUỖI FRAME-CHAIN)
    const btnPushQueue = $id("rr-btn-push-queue");
    if (btnPushQueue) {
      btnPushQueue.onclick = async () => {
        const res = rrState.currentJob?.remix_result;
        if (!res || !res.scenes?.length) return toast("Chưa có phân cảnh để đẩy vào hàng đợi!", true);
        const orig = btnPushQueue.innerHTML;
        try {
          btnPushQueue.disabled = true;
          btnPushQueue.textContent = "⏳ Đang nạp vào Hàng Đợi Video...";
          const sceneItems = res.scenes.map((sc) => ({
            prompt: sc.compiled_prompt,
            refs: sc.compiled_refs || [],
          }));
          const out = await apiJson("/api/hhd/push-tasks", "POST", {
            title: res.new_title || "RivalRemix_K94",
            scene_items: sceneItems,
            duration: 10,
            ratio: res.ratio || "9:16",
            chain_mode: true,
            auto_start: false,
          });
          toast(`🚀 Đã đẩy ${out.created_count} phân cảnh (chế độ Nối chuỗi Frame-Chain) vào Hàng Đợi Video!`);
          document.querySelector('.sidebar .nav[data-view="video"]')?.click();
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnPushQueue.disabled = false;
          btnPushQueue.innerHTML = orig;
        }
      };
    }

    // GIAI ĐOẠN 2 — NÚT NGHE THỬ VOICE TTS MỚI TRƯỚC KHI DỰNG (HỖ TRỢ KHÓA 1:1 THỜI LƯỢNG)
    const btnPreviewVoice = $id("rr-btn-preview-tts");
    if (btnPreviewVoice) {
      btnPreviewVoice.onclick = async () => {
        const res = rrState.currentJob?.remix_result;
        const scriptTxt = ($id("rr-out-script")?.value || "").trim();
        if (!scriptTxt && (!res || !res.scenes?.length)) return toast("Ô Lời bình đọc Voice đang trống!", true);
        const voice = $id("rr-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
        const speed = parseFloat($id("rr-tts-speed")?.value || "1.0");
        const title = ($id("rr-out-title")?.value || "Voice_1to1_K94").trim();
        const lock1to1 = Boolean($id("rr-lock-dur-1to1")?.checked);
        const orig = btnPreviewVoice.innerHTML;
        try {
          btnPreviewVoice.disabled = true;
          btnPreviewVoice.textContent = lock1to1
            ? "⏳ Đang thu & căn chuẩn từng mốc giây 1:1..."
            : "⏳ Đang thu âm giọng AI mới...";
          const ttsRes = await apiJson("/api/hhd/rival-remix/preview-1to1-voice", "POST", {
            scenes: res?.scenes || [],
            narration_text: scriptTxt,
            voice,
            speed,
            title,
            lock_duration_1to1: lock1to1,
          });
          rrState.previewAudioPath = ttsRes.path || "";
          const playerBox = $id("rr-tts-preview-wrap");
          const audioEl = $id("rr-tts-audio-player");
          if (playerBox && audioEl && rrState.previewAudioPath) {
            playerBox.classList.remove("hidden");
            audioEl.src = `/api/hhd/postprod/stream?path=${encodeURIComponent(rrState.previewAudioPath)}&t=${Date.now()}`;
            audioEl.play().catch(() => {});
          }
          toast(`🔊 Đã thu xong Voice AI mới (${ttsRes.duration}s${lock1to1 ? " · Đã khóa khớp 1:1 thời gian gốc" : ""})!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnPreviewVoice.disabled = false;
          btnPreviewVoice.innerHTML = orig;
        }
      };
    }

    // GIAI ĐOẠN 2 — NÚT 1-CLICK TỰ TẠO VOICE TTS MỚI & DỰNG THÀNH PHẨM MP4 (+ HẬU KỲ LUT)
    const btnReproduceMp4 = $id("rr-btn-reproduce-mp4");
    const enableVoiceToggle = $id("rr-enable-voice");
    const enableSubsToggle = $id("rr-burn-subs");
    const syncOutputToggles = () => {
      const voiceEnabled = Boolean(enableVoiceToggle?.checked);
      const voiceSelect = $id("rr-tts-voice");
      const speedSelect = $id("rr-tts-speed");
      const previewButton = $id("rr-btn-preview-tts");
      if (voiceSelect) voiceSelect.disabled = !voiceEnabled;
      if (speedSelect) speedSelect.disabled = !voiceEnabled;
      if (previewButton) previewButton.disabled = !voiceEnabled;
      voiceSelect?.closest(".form-grid")?.classList.toggle("rr-feature-disabled", !voiceEnabled);
      if (btnReproduceMp4) {
        btnReproduceMp4.textContent = voiceEnabled
          ? "🔥 1-CLICK TẠO VOICE MỚI & DỰNG THÀNH PHẨM MP4 NGAY"
          : "🔥 1-CLICK DỰNG THÀNH PHẨM MP4 KHÔNG VOICE";
      }
    };
    enableVoiceToggle?.addEventListener("change", syncOutputToggles);
    enableSubsToggle?.addEventListener("change", syncOutputToggles);
    syncOutputToggles();
    if (btnReproduceMp4) {
      btnReproduceMp4.onclick = async () => {
        const res = rrState.currentJob?.remix_result;
        if (!res) return toast("Hãy chạy Bước 2 (Chuyển Kiếp Kịch Bản) trước!", true);

        const pipelineTarget = $id("rr-pipeline-target")?.value || "voiceslide_hybrid";
        const narrationText = ($id("rr-out-script")?.value || res.full_narration_script || "").trim();
        const title = ($id("rr-out-title")?.value || res.new_title || "Rival_Remix_1to1").trim();
        const voice = $id("rr-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
        const speed = parseFloat($id("rr-tts-speed")?.value || "1.0");
        const ratio = $id("rr-ratio")?.value || res.ratio || "9:16";
        const templateId = $id("rr-style-select")?.value || res.template_id || "";
        const burnSubs = Boolean($id("rr-burn-subs")?.checked);
        const voiceEnabled = Boolean($id("rr-enable-voice")?.checked);
        const lock1to1 = Boolean($id("rr-lock-dur-1to1")?.checked);

        const mappedCharIds = Array.from(new Set(Object.values(rrState.roleMap).filter(Boolean)));
        const mappedSetIds = Array.from(new Set(Object.values(rrState.setMap).filter(Boolean)));

        const orig = btnReproduceMp4.innerHTML;
        try {
          btnReproduceMp4.disabled = true;
          btnReproduceMp4.textContent =
            pipelineTarget === "automovie"
              ? "🎬 Đang khởi tạo dây chuyền Auto-Movie 1-Click + Hậu kỳ LUT..."
              : "🎙️ Đang thu Voice khóa chuẩn 1:1 & nạp sang Xưởng Dựng MP4 + Hậu kỳ LUT...";

          const out = await apiJson("/api/hhd/rival-remix/reproduce-mp4", "POST", {
            pipeline_target: pipelineTarget,
            title,
            narration_text: narrationText,
            voice,
            speed,
            ratio,
            target_lang: res.target_lang || $id("rr-target-lang")?.value || "vi",
            template_id: templateId,
            char_ids: mappedCharIds,
            set_ids: mappedSetIds,
            scenes: res.scenes || [],
            voice_enabled: voiceEnabled,
            burn_subtitles: burnSubs,
            lock_duration_1to1: lock1to1,
          });

          toast(out.message || "🚀 Đã khởi chạy dây chuyền dựng thành phẩm MP4!");
          if (out.target_view === "automovie") {
            document.querySelector('.sidebar .nav[data-view="automovie"]')?.click();
          } else {
            document.querySelector('.sidebar .nav[data-view="voice-slide"]')?.click();
          }
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnReproduceMp4.disabled = false;
          btnReproduceMp4.innerHTML = orig;
          syncOutputToggles();
        }
      };
    }

    // =======================================================================
    // SIÊU TÍNH NĂNG 1-CLICK RA VIDEO TỰ ĐỘNG TỪ A-Z (AUTO-PILOT 5 CHẶNG)
    // =======================================================================
    const lang1c = $id("rr-1click-lang");
    const style1c = $id("rr-1click-style");
    const langMain = $id("rr-target-lang");
    const styleMain = $id("rr-style-select");

    if (lang1c && langMain) {
      lang1c.onchange = () => {
        langMain.value = lang1c.value;
        syncVoiceToTargetLang(lang1c.value, true);
      };
      langMain.addEventListener("change", () => {
        lang1c.value = langMain.value;
      });
    }
    if (style1c && styleMain) {
      style1c.onchange = () => {
        styleMain.value = style1c.value;
        updateStyleBadgeHint();
      };
      styleMain.addEventListener("change", () => {
        style1c.value = styleMain.value;
      });
    }

    const btn1Click = $id("rr-btn-1click-video");
    if (btn1Click) {
      btn1Click.onclick = async () => {
        const chosenLang = $id("rr-1click-lang")?.value || $id("rr-target-lang")?.value || "vi";
        const customLang = ($id("rr-custom-target-lang")?.value || "").trim();
        if (chosenLang === "custom" && !customLang) {
          return toast("Hãy nhập tên Ngôn ngữ Đầu Ra ở ô Ngôn ngữ khác trước!", true);
        }
        syncVoiceToTargetLang(chosenLang, false);
        const chosenStyle = $id("rr-1click-style")?.value || $id("rr-style-select")?.value || "";
        const prodEngine = $id("rr-1click-engine")?.value || "full_muse_1to1";
        const voiceSpec = $id("rr-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
        const speedVal = parseFloat($id("rr-tts-speed")?.value || "1.0");
        const ratioVal = $id("rr-ratio")?.value || "9:16";

        const orig = btn1Click.innerHTML;
        try {
          btn1Click.disabled = true;
          btn1Click.textContent = "⏳ Đang kích hoạt Dây chuyền 1-Click Tự Động 5 Chặng...";
          const res = await apiJson("/api/hhd/rival-remix/one-click-video", "POST", {
            source_type: rrState.sourceType,
            url: ($id("rr-input-url")?.value || "").trim(),
            uploaded_path: rrState.uploadedFile ? rrState.uploadedFile.path : "",
            raw_script: ($id("rr-input-script")?.value || "").trim(),
            source_lang_hint: $id("rr-source-lang-hint")?.value || "auto",
            target_lang: chosenLang,
            custom_target_lang: customLang,
            template_id: chosenStyle,
            remix_mode: rrState.remixMode || "exact_1to1",
            custom_universe_hint: ($id("rr-universe-hint")?.value || "").trim(),
            ratio: ratioVal,
            voice: voiceSpec,
            speed: speedVal,
            prod_engine: prodEngine,
            voice_enabled: Boolean($id("rr-enable-voice")?.checked ?? true),
            burn_subtitles: Boolean($id("rr-burn-subs")?.checked ?? true),
          });
          rrState.activeAutopilotId = res.autopilot.ap_id;
          renderAutopilotMonitor(res.autopilot);
          startAutopilotPolling();
          toast("🚀 Đã khởi chạy 1-Click Ra Video! Tool đang tự giải phẫu ➔ vẽ Nhân vật & Bối cảnh ➔ dựng MP4!");
        } catch (e) {
          toast(e.message, true);
        } finally {
          btn1Click.disabled = false;
          btn1Click.innerHTML = orig;
        }
      };
    }

    const btnCancelAp = $id("rr-btn-cancel-ap");
    if (btnCancelAp) {
      btnCancelAp.onclick = async () => {
        if (!rrState.activeAutopilotId) return;
        try {
          const r = await apiJson(`/api/hhd/rival-remix/autopilot/${encodeURIComponent(rrState.activeAutopilotId)}/cancel`, "POST", {});
          if (r.autopilot) renderAutopilotMonitor(r.autopilot);
          toast("🛑 Đã gửi lệnh dừng dây chuyền 1-Click.");
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const btnOpenApFolder = $id("rr-btn-open-ap-folder");
    if (btnOpenApFolder) {
      btnOpenApFolder.onclick = () => {
        fetch("/api/hhd/open-storage-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: "videos" }),
        });
      };
    }
  }

  let apPollTimer = null;
  let lastSyncedJobIdFromAp = "";

  function renderAutopilotMonitor(ap) {
    const mon = $id("rr-autopilot-monitor");
    if (!mon || !ap) return;
    mon.classList.remove("hidden");

    if ($id("rr-ap-title")) $id("rr-ap-title").textContent = ap.title || "Dây chuyền 1-Click Ra Video";
    const pct = Math.max(0, Math.min(100, Number(ap.progress_pct || 0)));
    if ($id("rr-ap-pct")) $id("rr-ap-pct").textContent = `${pct.toFixed(0)}%`;
    if ($id("rr-ap-bar-fill")) $id("rr-ap-bar-fill").style.width = `${Math.max(2, pct)}%`;
    if ($id("rr-ap-step-label")) $id("rr-ap-step-label").textContent = ap.step_label || "";

    const btnCancel = $id("rr-btn-cancel-ap");
    if (btnCancel) {
      btnCancel.classList.toggle("hidden", ap.status !== "running");
    }

    const curStage = Number(ap.stage || 1);
    document.querySelectorAll("#rr-ap-stages span").forEach((sp) => {
      const st = Number(sp.dataset.st || 1);
      sp.classList.remove("done", "active");
      if (ap.status === "done" || st < curStage) sp.classList.add("done");
      else if (st === curStage && ap.status === "running") sp.classList.add("active");
    });

    const assetsWrap = $id("rr-ap-assets");
    if (assetsWrap) {
      const assets = ap.assets || [];
      if (!assets.length) {
        assetsWrap.classList.add("hidden");
      } else {
        assetsWrap.classList.remove("hidden");
        assetsWrap.innerHTML = assets
          .map(
            (a) => `
          <div class="rr-ap-asset-card">
            ${
              a.ref_url
                ? `<img src="${esc(a.ref_url)}" alt="${esc(a.name)}" onclick="window.HHDContextMenu?.openImageLightbox ? window.HHDContextMenu.openImageLightbox('${esc(a.ref_url)}','${esc(a.name)}') : window.open('${esc(a.ref_url)}','_blank')">`
                : `<div style="width:44px;height:44px;border-radius:6px;background:rgba(30,41,59,0.9);display:flex;align-items:center;justify-content:center;font-size:18px;">${
                    a.kind === "character" ? "🧑" : "🏛"
                  }</div>`
            }
            <div>
              <strong style="display:block;font-size:11.5px;color:#f8fafc;">${esc(a.name)}</strong>
              <small style="font-size:10.5px;color:${a.ref_url ? "#4ade80" : "#fbbf24"};">${
              a.ref_url ? "✅ Đã vẽ & khóa @ref" : `⏳ ${esc(a.status || "Đang vẽ...")}`
            }</small>
            </div>
          </div>`
          )
          .join("");
      }
    }

    // Tự động nạp Bản đồ X-Quang & Kịch bản bên dưới ngay khi Chặng 1 / Chặng 3 hoàn tất!
    if (ap.job_id && ap.job_id !== lastSyncedJobIdFromAp && (curStage >= 2 || ap.status !== "running")) {
      lastSyncedJobIdFromAp = ap.job_id;
      loadRemixJobs();
      if (studio() && typeof studio().loadSetBank === "function") {
        studio().loadSetBank();
      }
    }

    const finalWrap = $id("rr-ap-final-wrap");
    const vidEl = $id("rr-ap-final-video");
    if (finalWrap && vidEl) {
      if (ap.status === "done" && ap.final_video) {
        finalWrap.classList.remove("hidden");
        const streamUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(ap.final_video)}`;
        if (vidEl.dataset.loadedSrc !== ap.final_video) {
          vidEl.dataset.loadedSrc = ap.final_video;
          vidEl.src = streamUrl;
        }
      } else {
        finalWrap.classList.add("hidden");
      }
    }
  }

  function startAutopilotPolling() {
    if (apPollTimer) clearInterval(apPollTimer);
    apPollTimer = setInterval(async () => {
      if (!rrState.activeAutopilotId) {
        clearInterval(apPollTimer);
        apPollTimer = null;
        return;
      }
      try {
        const res = await apiJson(`/api/hhd/rival-remix/autopilot/${encodeURIComponent(rrState.activeAutopilotId)}`);
        const ap = res.autopilot;
        if (!ap) return;
        renderAutopilotMonitor(ap);
        if (ap.status === "handed_to_voiceslide") {
          clearInterval(apPollTimer);
          apPollTimer = null;
          loadRemixJobs();
          toast("🚀 Đã chuyển sang Xưởng Voice → Video & Slide để hoàn tất xuất MP4!");
          setTimeout(() => document.querySelector('.sidebar .nav[data-view="voice-slide"]')?.click(), 1200);
        } else if (ap.status !== "running") {
          clearInterval(apPollTimer);
          apPollTimer = null;
          loadRemixJobs();
          if (ap.status === "done") {
            toast("🎉 ĐÃ SẢN XUẤT XONG VIDEO THÀNH PHẨM MP4 1-CLICK!");
          }
        }
      } catch (_) {}
    }, 2400);
  }

  async function resumeLatestAutopilotIfRunning() {
    try {
      const res = await apiJson("/api/hhd/rival-remix/autopilot");
      const list = res.autopilots || [];
      if (list.length) {
        const latest = list[0];
        if (latest.status === "running" || latest.status === "done") {
          rrState.activeAutopilotId = latest.ap_id;
          renderAutopilotMonitor(latest);
          if (latest.status === "running") startAutopilotPolling();
        }
      }
    } catch (_) {}
  }

  window.HHDRivalRemix = {
    activateRivalRemixView,
    populateStyleDropdown,
    renderMappingTables,
    loadRemixJobs,
  };

  function initRivalRemix() {
    bindRivalRemixEvents();
    setTimeout(() => {
      populateStyleDropdown();
      loadTtsVoicesIfNeeded();
      resumeLatestAutopilotIfRunning();
    }, 600);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initRivalRemix);
  } else {
    initRivalRemix();
  }
})();
