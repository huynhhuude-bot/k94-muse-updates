/* ==========================================================================
   HHD Muse AI Studio Pro — Xưởng MV Ca Sĩ Trình Diễn Trực Tiếp Trên Meta Muse
   (Zero-Freeze Lazy Thumbnails · Incremental DOM Sync · Beat-Sync 320kbps)
   Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
   ========================================================================== */

(function () {
  "use strict";

  const $id = (id) => document.getElementById(id);

  const mvState = {
    duetMode: false,
    singerCharId: "",
    visualFile: null,
    singer2CharId: "",
    visualFile2: null,
    audioFile: null,
    mode: "full_i2v",
    projects: [],
    characters: [],
    activeProjId: "",
    liveAccounts: 0,
    totalAccounts: 0,
    pollTimer: null,
    inFlightPoll: false,
  };

  function bridge() {
    return window.__hhdStudioBridge || null;
  }

  function toast(msg, isErr = false) {
    const b = bridge();
    if (b && typeof b.showToast === "function") return b.showToast(msg, isErr);
    const el = $id("toast");
    if (el) {
      el.textContent = msg;
      el.classList.remove("hidden");
      setTimeout(() => el.classList.add("hidden"), 4000);
    }
  }

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtMmSs(sec) {
    const v = Math.max(0, Math.floor(Number(sec || 0)));
    const m = Math.floor(v / 60);
    const s = v % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  async function apiJson(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(url, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || `HTTP ${r.status}`);
    return d;
  }

  function releaseAllInlinePreviewVideos(exceptBox = null) {
    document.querySelectorAll("#view-lipsync .ls-inline-vid-player").forEach((v) => {
      const box = v.parentElement;
      if (box === exceptBox) return;
      try {
        v.pause();
        v.removeAttribute("src");
        v.load();
      } catch (_) {}
      if (box && box.dataset.thumbHtml) {
        box.innerHTML = box.dataset.thumbHtml;
      }
    });
  }

  window.__hhdPlayLsSceneClip = function (boxEl) {
    if (!boxEl) return;
    releaseAllInlinePreviewVideos(boxEl);
    if (boxEl.querySelector("video")) return;
    if (!boxEl.dataset.thumbHtml) boxEl.dataset.thumbHtml = boxEl.innerHTML;
    const vsrc = boxEl.dataset.vsrc || "";
    boxEl.innerHTML = `<video class="ls-inline-vid-player" src="${vsrc}" autoplay muted loop controls playsinline style="width:100%;height:102px;object-fit:cover;border-radius:6px;background:#000;display:block;"></video>`;
  };

  function activateMvStudioView() {
    document.querySelectorAll(".sidebar .nav").forEach((b) => b.classList.remove("active"));
    const navBtn = document.querySelector('.sidebar .nav[data-view="lipsync"]');
    if (navBtn) navBtn.classList.add("active");

    document.querySelectorAll("main > .page").forEach((p) => p.classList.add("hidden"));
    const page = $id("view-lipsync");
    if (page) page.classList.remove("hidden");

    const crumb = $id("crumb");
    if (crumb) crumb.textContent = "XƯỞNG MV CA SĨ AI TRỰC TIẾP TRÊN META MUSE";

    setMvMode(mvState.mode || "full_t2v");
    const b = bridge();
    if (b && typeof b.populateQuickStyleSelects === "function") {
      b.populateQuickStyleSelects();
    }
    if (!mvState.projects.length) renderProjectsWorkspace(true);
    refreshMuseMvStatus();
    refreshGpuLipsyncStatus();
    ensurePolling();
  }

  function setMvMode(nextMode) {
    mvState.mode = nextMode;
    document.querySelectorAll("#ls-mode-cards .vs-mode-card").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.lsmode === nextMode);
    });
  }

  function setDuetMode(isDuet) {
    mvState.duetMode = Boolean(isDuet);
    const btnSolo = $id("ls-cast-solo");
    const btnDuet = $id("ls-cast-duet");
    const box2 = $id("ls-singer2-box");
    const head1 = $id("ls-singer1-head");
    if (btnSolo) btnSolo.classList.toggle("active", !mvState.duetMode);
    if (btnDuet) btnDuet.classList.toggle("active", mvState.duetMode);
    if (box2) box2.classList.toggle("hidden", !mvState.duetMode);
    if (head1) {
      head1.textContent = mvState.duetMode
        ? "🧑‍🎤 1A. Ca Sĩ #1 (VD: Ca Sĩ Nam — Khóa Mặt & Đồ)"
        : "🧑 1. Ảnh Chân Dung Ca Sĩ Chính";
    }
    populateBankCharactersQuickBar();
    renderVisualPreview();
  }

  function populateBankCharactersQuickBar() {
    const bankList = mvState.characters.length
      ? mvState.characters
      : (bridge()?.state?.characters || []).filter((c) => c && c.ref);

    // Thanh chọn nhanh Ca Sĩ #1
    const wrap = $id("ls-char-bank-bar");
    if (wrap) {
      const sig = bankList.map((c) => `${c.id}:${c.name}:${c.ref}`).join("|") + `|sel1:${mvState.singerCharId}`;
      if (wrap.dataset.sig !== sig) {
        wrap.dataset.sig = sig;
        if (!bankList.length) {
          wrap.innerHTML = `<span class="hint" style="font-size:11px;">(Bấm Chọn Ảnh Ca Sĩ ở trên — hệ thống tự lưu vào Kho để dùng lại 1-Click)</span>`;
        } else {
          wrap.innerHTML =
            `<span style="font-size:11px;color:#94a3b8;">🎭 Kho Ca Sĩ #1:</span>` +
            bankList
              .slice(0, 10)
              .map((c) => {
                const isSel = mvState.singerCharId === c.id;
                const shortName = String(c.name || "Ca Sĩ").slice(0, 22);
                return `<button type="button" class="studio-preset-chip ls-pick-bank-char" data-cid="${esc(c.id)}" data-ref="${esc(c.ref)}" data-name="${esc(c.name)}" data-cloth="${esc(c.clothing || "")}" style="${isSel ? "border-color:#f472b6;background:rgba(236,72,153,0.28);color:#fff;" : ""}">🎤 ${esc(shortName)}</button>`;
              })
              .join("");

          wrap.querySelectorAll(".ls-pick-bank-char").forEach((btn) => {
            btn.onclick = () => {
              mvState.singerCharId = btn.dataset.cid || "";
              mvState.visualFile = {
                path: "",
                name: btn.dataset.name || "Ca Sĩ #1",
                refUrl: `/api/refs/${encodeURIComponent(btn.dataset.ref || "")}`,
              };
              const clothInp = $id("ls-singer-cloth");
              if (clothInp && btn.dataset.cloth && !clothInp.value.trim()) {
                clothInp.value = btn.dataset.cloth;
              }
              wrap.dataset.sig = "";
              populateBankCharactersQuickBar();
              renderVisualPreview();
              toast(`🎤 Đã chọn Ca Sĩ #1: ${mvState.visualFile.name}`);
            };
          });
        }
      }
    }

    // Thanh chọn nhanh Ca Sĩ #2 (Song Ca)
    const wrap2 = $id("ls-char-bank-bar-2");
    if (wrap2) {
      const sig2 = bankList.map((c) => `${c.id}:${c.name}:${c.ref}`).join("|") + `|sel2:${mvState.singer2CharId}`;
      if (wrap2.dataset.sig !== sig2) {
        wrap2.dataset.sig = sig2;
        if (!bankList.length) {
          wrap2.innerHTML = "";
        } else {
          wrap2.innerHTML =
            `<span style="font-size:11px;color:#94a3b8;">🎭 Kho Ca Sĩ #2:</span>` +
            bankList
              .slice(0, 10)
              .map((c) => {
                const isSel2 = mvState.singer2CharId === c.id;
                const shortName = String(c.name || "Ca Sĩ 2").slice(0, 22);
                return `<button type="button" class="studio-preset-chip ls-pick-bank-char2" data-cid="${esc(c.id)}" data-ref="${esc(c.ref)}" data-name="${esc(c.name)}" data-cloth="${esc(c.clothing || "")}" style="${isSel2 ? "border-color:#38bdf8;background:rgba(14,165,233,0.28);color:#fff;" : ""}">👩‍🎤 ${esc(shortName)}</button>`;
              })
              .join("");

          wrap2.querySelectorAll(".ls-pick-bank-char2").forEach((btn) => {
            btn.onclick = () => {
              mvState.singer2CharId = btn.dataset.cid || "";
              mvState.visualFile2 = {
                path: "",
                name: btn.dataset.name || "Ca Sĩ #2",
                refUrl: `/api/refs/${encodeURIComponent(btn.dataset.ref || "")}`,
              };
              const clothInp2 = $id("ls-singer2-cloth");
              if (clothInp2 && btn.dataset.cloth && !clothInp2.value.trim()) {
                clothInp2.value = btn.dataset.cloth;
              }
              wrap2.dataset.sig = "";
              populateBankCharactersQuickBar();
              renderVisualPreview();
              toast(`👩‍🎤 Đã chọn Ca Sĩ #2 (Song Ca): ${mvState.visualFile2.name}`);
            };
          });
        }
      }
    }
  }

  function renderVisualPreview() {
    const info = $id("ls-visual-info");
    const previewBox = $id("ls-visual-preview-box");
    if (!mvState.visualFile) {
      if (info) info.textContent = "Chọn 1 tấm ảnh Ca Sĩ để Meta Muse đồng bộ gương mặt & trang phục xuyên suốt mọi góc máy của MV!";
      if (previewBox) {
        previewBox.classList.add("hidden");
        previewBox.innerHTML = "";
      }
    } else {
      const f = mvState.visualFile;
      const imgUrl = f.refUrl || `/api/hhd/postprod/stream?path=${encodeURIComponent(f.path)}`;
      if (info) {
        info.innerHTML = `<span style="color:#34d399;font-weight:700;">✔ Đã khóa Ca Sĩ #1:</span> ${esc(String(f.name || "").slice(0, 38))}`;
      }
      if (previewBox) {
        previewBox.classList.remove("hidden");
        previewBox.innerHTML = `<img src="${imgUrl}" alt="Singer 1" style="max-height:135px;max-width:100%;object-fit:contain;border-radius:8px;border:1.5px solid rgba(236,72,153,0.6);display:block;margin:0 auto;">`;
      }
    }

    const info2 = $id("ls-visual2-info");
    const previewBox2 = $id("ls-visual2-preview-box");
    if (!mvState.visualFile2) {
      if (info2) info2.textContent = "Chọn ảnh Ca Sĩ thứ 2 để AI tự chia câu Nam hát solo · Nữ hát solo · Điệp khúc 2 người đứng chung hòa giọng!";
      if (previewBox2) {
        previewBox2.classList.add("hidden");
        previewBox2.innerHTML = "";
      }
    } else {
      const f2 = mvState.visualFile2;
      const imgUrl2 = f2.refUrl || `/api/hhd/postprod/stream?path=${encodeURIComponent(f2.path)}`;
      if (info2) {
        info2.innerHTML = `<span style="color:#38bdf8;font-weight:700;">✔ Đã khóa Ca Sĩ #2 (Song Ca):</span> ${esc(String(f2.name || "").slice(0, 38))}`;
      }
      if (previewBox2) {
        previewBox2.classList.remove("hidden");
        previewBox2.innerHTML = `<img src="${imgUrl2}" alt="Singer 2" style="max-height:135px;max-width:100%;object-fit:contain;border-radius:8px;border:1.5px solid rgba(56,189,248,0.65);display:block;margin:0 auto;">`;
      }
    }
  }

  function renderAudioPreview() {
    const badge = $id("ls-audio-dur-badge");
    const info = $id("ls-audio-info");
    const aud = $id("ls-audio-preview");
    if (!mvState.audioFile) {
      if (badge) badge.textContent = "Chưa chọn nhạc";
      if (info) info.textContent = "Hỗ trợ mọi bài hát MP3 / WAV / M4A (Suno, Remix, Nhạc Tết, Ballad, EDM...) — tự bắt phách trống & lọc Intro/Giang tấu.";
      if (aud) aud.classList.add("hidden");
      return;
    }
    const f = mvState.audioFile;
    const dur = Number(f.duration || 0);
    const estClips = Math.max(1, Math.round(dur / 8.0));
    if (badge) badge.textContent = `⏱ ${dur}s (${(dur / 60).toFixed(1)} phút · ~${estClips} góc máy MV)`;
    if (info) info.innerHTML = `<span style="color:#fde047;font-weight:700;">🎵 Bản nhạc:</span> ${esc(f.name)}`;
    if (aud && f.path) {
      const streamUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(f.path)}`;
      if (aud.dataset.src !== streamUrl) {
        aud.src = streamUrl;
        aud.dataset.src = streamUrl;
      }
      aud.classList.remove("hidden");
    }
    const tInp = $id("ls-title");
    if (tInp && !tInp.value.trim()) {
      tInp.value = String(f.name || "").replace(/\.[^.]+$/, "");
    }
  }

  function renderAccountBanner(st) {
    const badge = $id("ls-gpu-badge");
    const banner = $id("ls-engine-banner");
    const live = Number(st.live_accounts || 0);
    const total = Number(st.total_accounts || 0);
    mvState.liveAccounts = live;
    mvState.totalAccounts = total;

    if (badge) {
      if (live > 0) {
        badge.textContent = `🟢 ${live} Nick Meta Muse Sẵn Sàng Quay Đa Luồng`;
        badge.style.background = "rgba(16,185,129,0.22)";
        badge.style.color = "#6ee7b7";
      } else {
        badge.textContent = total > 0 ? `⚠️ ${total} Nick Muse Hết Phiên (Cần nạp Cookie)` : "⚠️ Chưa bật Nick Meta Muse";
        badge.style.background = "rgba(245,158,11,0.25)";
        badge.style.color = "#fde047";
      }
    }
    if (banner) {
      if (live > 0) {
        banner.classList.add("hidden");
        banner.innerHTML = "";
      } else if (!banner.querySelector("#ls-jump-accounts")) {
        banner.classList.remove("hidden");
        banner.innerHTML = `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
            <span style="font-size:12px;color:#fde68a;">⚠️ Hiện chưa có tài khoản Meta Muse nào đang bật / sống để quay Video MV. Hãy kiểm tra ở tab <b>♙ Tài khoản</b> trước khi chạy!</span>
            <button type="button" class="btn secondary" id="ls-jump-accounts" style="padding:5px 10px;font-size:11.5px;border-color:#fbbf24;color:#fde047;">♙ Mở Tab Tài Khoản</button>
          </div>
        `;
        const btnAcc = $id("ls-jump-accounts");
        if (btnAcc) btnAcc.onclick = () => document.querySelector('.sidebar .nav[data-view="accounts"]')?.click();
      }
    }
  }

  const STAGE_SHORT_NAMES = {
    arena_360: "⭕ Arena 360°",
    mirror_water_stage: "🌊 Gương Nước",
    luxury_ballroom: "✨ Ballroom",
    industrial_warehouse: "🏭 Nhà Kho",
    tropical_beach_festival: "🌴 Lễ Hội Biển",
    retro_disco_tv: "🪩 Disco Retro",
    dance_crew_stage: "💃 Sân Khấu Vũ Công",
    concert_laser: "🎆 Concert Laser",
    tet_spring_fest: "🌸 Lễ Hội Tết",
    acoustic_lounge: "🕯️ Phòng Trà",
    drone_sky_stage: "🛸 Drone Light Show",
    neon_cyber_club: "⚡ Cyberpunk Neon",
    ancient_lantern: "🏮 Cổ Trang Hoa Đăng",
    sunset_rooftop: "🌅 Hoàng Hôn / Phố Đêm",
    story_intercut: "🎬 Ca Sĩ + Phim Ngắn",
  };

  function buildSingleSceneMediaHtml(s) {
    const vPath = s.video_path || "";
    const iPath = s.image_path || "";
    if (vPath) {
      const vStream = `/api/hhd/postprod/stream?path=${encodeURIComponent(vPath)}`;
      const thumbUrl = `/api/hhd/postprod/video-thumb?path=${encodeURIComponent(vPath)}`;
      // Dùng ảnh JPEG thumbnail 18KB (0 bộ giải mã Video ngầm!) -> Không bao giờ treo dù 50 hay 200 cảnh! Bấm vào mới phát clip đó!
      return `
        <div class="ls-scene-media-box" data-vsrc="${vStream}" onclick="window.__hhdPlayLsSceneClip && window.__hhdPlayLsSceneClip(this)"
          title="Nhấp để xem thử chuyển động Video cảnh #${s.index}"
          style="position:relative;width:100%;height:102px;border-radius:6px;overflow:hidden;background:#090d16;cursor:pointer;">
          <img src="${thumbUrl}" loading="lazy" alt="Cảnh #${s.index}" style="width:100%;height:100%;object-fit:cover;display:block;">
          <span style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:rgba(2,6,23,0.22);">
            <span style="width:28px;height:28px;border-radius:50%;background:rgba(16,185,129,0.9);color:#fff;font-size:11px;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 6px rgba(0,0,0,0.6);">▶</span>
          </span>
        </div>
      `;
    }
    if (iPath) {
      const iStream = `/api/hhd/postprod/stream?path=${encodeURIComponent(iPath)}`;
      const waitingVid = String(s.media_type || "video").toLowerCase() === "video" && !vPath;
      return `
        <div style="position:relative;width:100%;height:102px;border-radius:6px;overflow:hidden;background:#090d16;">
          <img src="${iStream}" loading="lazy" alt="Cảnh #${s.index}" style="width:100%;height:100%;object-fit:cover;display:block;">
          ${
            waitingVid
              ? `<span style="position:absolute;left:3px;right:3px;bottom:3px;padding:2px 5px;border-radius:4px;background:rgba(2,6,23,0.82);border:1px solid rgba(56,189,248,0.45);color:#7dd3fc;font-size:9px;font-weight:700;text-align:center;">🎯 Đã khóa ảnh ➔ Quay I2V</span>`
              : ""
          }
        </div>
      `;
    }
    const err = s.video_status === "failed" || s.image_status === "failed";
    const errTip = esc(s.video_error || s.error || "Chuột phải để AI viết lại Prompt đồng nhất & Tạo lại Video");
    const waitingFirstFrame = s.video_status === "waiting_image" || (s.image_status && ["queued", "generating", "sending", "opening_chat", "downloading"].includes(s.image_status));
    return `<div title="${err ? errTip : "Đang xếp hàng trên Meta Muse..."}" style="width:100%;height:102px;border-radius:6px;border:1px dashed ${err ? "rgba(248,113,113,0.55)" : waitingFirstFrame ? "rgba(52,211,153,0.45)" : "rgba(236,72,153,0.35)"};display:flex;flex-direction:column;gap:3px;align-items:center;justify-content:center;text-align:center;padding:4px;color:${err ? "#fca5a5" : waitingFirstFrame ? "#6ee7b7" : "#7dd3fc"};">
      <span style="font-weight:700;">${err ? "⚠️ Lỗi cảnh" : waitingFirstFrame ? "🎨 Vẽ ảnh khóa mặt 2x2..." : "🎬 Đang quay Muse..."}</span>
      ${err ? `<span style="font-size:9.5px;color:#fde68a;">Chuột phải ➔ Tạo lại / Sửa</span>` : ""}
    </div>`;
  }

  function buildSlideSig(s) {
    return `${s.video_path ? "V" : ""}|${s.image_path ? "I" : ""}|${s.video_status || ""}|${s.image_status || ""}|${(s.prompt || "").slice(0, 40)}|${(s.subtitle || "").slice(0, 25)}`;
  }

  function countFailedLsScenes(cur) {
    const activeStates = ["queued", "waiting_image", "running", "connecting_account", "opening_chat", "sending", "generating", "downloading"];
    if (cur.master_stage_status === "generating" && cur.master_stage_auto_continue) return 0;
    return (cur.slides || []).filter((s) => !s.video_path && !activeStates.includes(String(s.video_status || "")) && !activeStates.includes(String(s.image_status || "")) && (s.video_status === "failed" || s.image_status === "failed" || cur.queue_running === false || cur.status === "ready_to_render" || cur.status === "done")).length;
  }

  function buildMasterLookStripHtml(cur) {
    const cids = cur.selected_char_ids || [];
    const projSingers = cids
      .map((cid) => mvState.characters.find((c) => c.id === cid))
      .filter(Boolean);
    if (!projSingers.length && !cur.master_stage_ref) return "";
    const msRef = cur.master_stage_ref || "";
    const msUrl = msRef ? `/api/refs/${encodeURIComponent(msRef)}` : "";
    const isGenMs = cur.master_stage_status === "generating";
    const singersHtml = projSingers
      .map(
        (sc, idx) =>
          `<div style="display:flex;align-items:center;gap:6px;">
             ${sc.ref ? `<img src="/api/refs/${encodeURIComponent(sc.ref)}" alt="Singer" style="width:40px;height:40px;border-radius:7px;object-fit:cover;border:1.5px solid ${idx === 0 ? "#f472b6" : "#38bdf8"};">` : ""}
             <div style="font-size:11px;line-height:1.3;"><b style="color:${idx === 0 ? "#fbcfe8" : "#7dd3fc"};">${projSingers.length >= 2 ? `Ca Sĩ #${idx + 1}` : "#1 Mặt gốc"}</b><br><span style="color:#cbd5e1;">${esc(sc.name)}</span></div>
           </div>`
      )
      .join(`<span style="color:#94a3b8;font-weight:800;">&amp;</span>`);

    return `
      <div style="margin-top:10px;padding:8px 11px;border-radius:10px;background:rgba(6,78,59,0.2);border:1px solid rgba(52,211,153,0.38);display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          ${singersHtml}
          <span style="color:#6ee7b7;font-weight:900;">➔</span>
          ${
            msUrl
              ? `<div style="display:flex;align-items:center;gap:6px;">
                   <img src="${msUrl}" alt="Master Stage Look" onclick="window.open('${msUrl}','_blank')" title="Bấm để xem ảnh lớn Mẫu Trang Phục Sân Khấu Đã Khóa" style="width:42px;height:42px;border-radius:7px;object-fit:cover;border:1.5px solid #34d399;cursor:pointer;">
                   <div style="font-size:11px;line-height:1.3;"><b style="color:#6ee7b7;">👗 ${projSingers.length >= 2 ? "Đồ sân khấu đôi chuẩn ✅" : "Đồ sân khấu chuẩn ✅"}</b><br><span style="color:#cbd5e1;">Đã khóa đồng bộ 95%</span></div>
                 </div>`
              : isGenMs
              ? `<div style="font-size:11.5px;color:#fde047;font-weight:700;">⏳ Muse Image đang may &amp; vẽ Ảnh Mẫu Trang Phục Sân Khấu...</div>`
              : `<div style="font-size:11px;color:#cbd5e1;">Chưa có <b>Ảnh Mẫu Đồ Sân Khấu</b> — bấm nút bên phải để khóa đồng bộ <b>95%</b>!</div>`
          }
        </div>
        <button type="button" class="btn secondary" id="ls-btn-gen-master-look" data-id="${esc(cur.id)}" ${isGenMs ? "disabled" : ""} style="padding:4px 10px;font-size:11px;border-color:#34d399;color:#6ee7b7;font-weight:700;">
          👗 ${msUrl ? "Vẽ Lại Mẫu Đồ Khác" : "Tạo Ảnh Mẫu Đồ Sân Khấu"}
        </button>
      </div>
    `;
  }

  function buildActionButtonsHtml(cur) {
    const slides = cur.slides || [];
    const isActivelyShooting = ["generating_images", "generating_videos"].includes(cur.status) && cur.queue_running !== false;
    const isPaused = ["generating_images", "generating_videos"].includes(cur.status) && cur.queue_running === false;
    const canRenderNow = slides.some((s) => Boolean(s.video_path || s.image_path)) && cur.status !== "rendering_video";
    const failedCnt = countFailedLsScenes(cur);
    return `
      ${
        failedCnt > 0
          ? `<button type="button" class="btn primary" id="ls-btn-retry-failed-i2v" data-id="${esc(cur.id)}" title="Giải pháp 1 + 2 (Đồng bộ 95%): Tự khóa Ảnh Mẫu Trang Phục Sân Khấu + Viết lại Prompt đồng nhất + Vẽ ảnh khóa mặt rồi quay Video I2V cho đúng ${failedCnt} cảnh lỗi!" style="padding:5px 11px;font-size:11.5px;background:linear-gradient(135deg,#059669,#0284c7);color:#fff;font-weight:800;">🎯 Siêu Đồng Bộ 95%: Quay Bù ${failedCnt} Cảnh Lỗi (I2V)</button>
             <button type="button" class="btn secondary" id="ls-btn-retry-failed" data-id="${esc(cur.id)}" title="AI tự sửa Prompt đồng nhất rồi quay thẳng Video T2V nhanh cho ${failedCnt} cảnh lỗi" style="padding:5px 10px;font-size:11.5px;border-color:#f472b6;color:#fbcfe8;font-weight:700;">✨ Quay Bù Nhanh (${failedCnt})</button>`
          : ""
      }
      ${
        isActivelyShooting
          ? `<button type="button" class="btn secondary" id="ls-btn-stop" data-id="${esc(cur.id)}" style="padding:5px 10px;font-size:11.5px;border-color:rgba(251,191,36,0.55);color:#fde047;font-weight:800;">⏹ Dừng Quay</button>`
          : ""
      }
      ${
        isPaused || cur.status === "storyboard_ready"
          ? `<button type="button" class="btn primary" id="ls-btn-resume" data-id="${esc(cur.id)}" style="padding:5px 11px;font-size:11.5px;background:#10b981;color:#fff;font-weight:800;">▶ Tiếp Tục Quay</button>`
          : ""
      }
      <button type="button" class="btn secondary" id="ls-btn-remake" data-id="${esc(cur.id)}" title="Chạy lại toàn bài theo chuẩn mới 95%: Tự tạo Ảnh Mẫu Đồ Sân Khấu + 2x2 Khóa Mặt + Quay Video I2V!" style="padding:5px 10px;font-size:11.5px;border-color:rgba(236,72,153,0.55);color:#fbcfe8;font-weight:700;">🔄 Quay Lại Chuẩn 95%</button>
      ${
        canRenderNow && cur.status !== "done"
          ? `<button type="button" class="btn secondary" id="ls-btn-render-now" data-id="${esc(cur.id)}" style="padding:5px 10px;font-size:11.5px;border-color:#34d399;color:#6ee7b7;font-weight:700;">🎬 Ghép Xuất MP4 Ngay</button>`
          : ""
      }
      ${
        cur.final_video || cur.project_dir
          ? `<button type="button" class="btn secondary" id="ls-btn-open-dir" data-path="${esc(cur.final_video || cur.project_dir)}" style="padding:5px 10px;font-size:11.5px;color:#7dd3fc;border-color:rgba(56,189,248,0.4);">📂 Mở thư mục</button>`
          : ""
      }
      <button type="button" class="btn secondary" id="ls-btn-del-proj" data-id="${esc(cur.id)}" style="padding:5px 10px;font-size:11.5px;color:#fda4af;border-color:rgba(244,63,94,0.4);">🗑 Xóa</button>
    `;
  }

  function bindActionButtons(ws) {
    const btnGenMs = $id("ls-btn-gen-master-look");
    if (btnGenMs) {
      btnGenMs.onclick = async () => {
        try {
          btnGenMs.disabled = true;
          const customCloth = ($id("ls-singer-cloth")?.value || "").trim();
          await apiJson(`/api/hhd/voice-slide/${encodeURIComponent(btnGenMs.dataset.id)}/generate-master-look`, "POST", {
            custom_wardrobe: customCloth,
            auto_continue: false,
          });
          toast("👗 Đã gửi Muse Image vẽ Ảnh Mẫu Ca Sĩ Mặc Đồ Sân Khấu Chuẩn (~25 giây)!");
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnGenMs.disabled = false;
        }
      };
    }

    const btnRetryI2v = $id("ls-btn-retry-failed-i2v");
    if (btnRetryI2v) {
      btnRetryI2v.onclick = async () => {
        const oldTxt = btnRetryI2v.textContent;
        try {
          btnRetryI2v.disabled = true;
          btnRetryI2v.textContent = "⏳ Đang khóa Mẫu Đồ & nạp 2x2 ➔ I2V...";
          const res = await apiJson(
            `/api/hhd/voice-slide/${encodeURIComponent(btnRetryI2v.dataset.id)}/retry-failed-consistent`,
            "POST",
            {
              rewrite_prompts: true,
              regen_mode: "i2v",
              ensure_master_look: true,
            }
          );
          toast(
            res.generating_master_look_first
              ? `👗 Đã viết lại ${res.rewritten_count || 0} cảnh lỗi! Muse đang tạo Ảnh Mẫu Đồ Sân Khấu (#2) trước rồi tự động vẽ ảnh khóa mặt & quay Video I2V!`
              : `🎯 Đã viết lại đồng nhất ${res.rewritten_count || 0} cảnh lỗi & đẩy vào quy trình 2 bước [Vẽ Ảnh Khóa Mặt ➔ Quay Video I2V]!`
          );
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnRetryI2v.disabled = false;
          btnRetryI2v.textContent = oldTxt;
        }
      };
    }

    const btnRetryFailed = $id("ls-btn-retry-failed");
    if (btnRetryFailed) {
      btnRetryFailed.onclick = async () => {
        const oldTxt = btnRetryFailed.textContent;
        try {
          btnRetryFailed.disabled = true;
          btnRetryFailed.textContent = "⏳ AI đang sửa đồng nhất & nạp quay bù...";
          const res = await apiJson(
            `/api/hhd/voice-slide/${encodeURIComponent(btnRetryFailed.dataset.id)}/retry-failed-consistent`,
            "POST",
            { rewrite_prompts: true, ensure_master_look: true }
          );
          toast(
            `✨ Đã viết lại đồng nhất ${res.rewritten_count || 0} cảnh lỗi & đẩy vào Meta Muse quay bù (giữ nguyên toàn bộ cảnh đã xong)!`
          );
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnRetryFailed.disabled = false;
          btnRetryFailed.textContent = oldTxt;
        }
      };
    }

    const btnStop = $id("ls-btn-stop");
    if (btnStop) {
      btnStop.onclick = async () => {
        try {
          btnStop.disabled = true;
          await apiJson(`/api/hhd/lipsync/muse-mv/${encodeURIComponent(btnStop.dataset.id)}/stop`, "POST", {});
          toast("⏹ Đã dừng hàng đợi quay Muse của dự án này!");
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnStop.disabled = false;
        }
      };
    }

    const btnRemake = $id("ls-btn-remake");
    if (btnRemake) {
      btnRemake.onclick = async () => {
        if (!confirm("Chạy lại dự án này với Combo Siêu Đồng Bộ 95% (Tự tạo Ảnh Mẫu Trang Phục Sân Khấu + 2x2 Khóa Mặt + Quay Video I2V)?")) return;
        try {
          btnRemake.disabled = true;
          await apiJson(`/api/hhd/lipsync/muse-mv/${encodeURIComponent(btnRemake.dataset.id)}/remake`, "POST", {
            singer_char_id: mvState.singerCharId || "",
            video_workflow: "storyboard_i2v",
          });
          if (ws) ws.dataset.projKey = "";
          toast("🎯 Đang tạo Ảnh Mẫu Trang Phục Sân Khấu + 2x2 Khóa Mặt & quay lại MV chuẩn 95%!");
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnRemake.disabled = false;
        }
      };
    }

    const btnResume = $id("ls-btn-resume");
    if (btnResume) {
      btnResume.onclick = async () => {
        try {
          btnResume.disabled = true;
          const pTarget = mvState.projects.find((x) => x.id === btnResume.dataset.id);
          if (pTarget?.status === "storyboard_ready") {
            await apiJson(`/api/hhd/voice-slide/${encodeURIComponent(btnResume.dataset.id)}/generate-videos`, "POST", {
              chain_frames: pTarget.video_workflow === "frame_chain",
              use_i2v: pTarget.video_workflow === "storyboard_i2v",
            });
          } else {
            await apiJson(`/api/hhd/voice-slide/${encodeURIComponent(btnResume.dataset.id)}/resume-queue`, "POST", {});
          }
          toast("🎬 Đã kích hoạt hàng đợi Meta Muse quay các góc máy MV!");
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnResume.disabled = false;
        }
      };
    }

    const btnRender = $id("ls-btn-render-now");
    if (btnRender) {
      btnRender.onclick = async () => {
        try {
          btnRender.disabled = true;
          toast("🎬 Đang ghép các cảnh MV theo phách trống + phủ màu LUT & lồng nhạc 320kbps...");
          await apiJson(`/api/hhd/voice-slide/${encodeURIComponent(btnRender.dataset.id)}/render`, "POST", {});
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
          btnRender.disabled = false;
        }
      };
    }

    const btnDir = $id("ls-btn-open-dir");
    if (btnDir) btnDir.onclick = () => apiJson("/api/open-path", "POST", { path: btnDir.dataset.path }).catch(() => {});

    const btnDel = $id("ls-btn-del-proj");
    if (btnDel) {
      btnDel.onclick = async () => {
        if (!confirm("Xóa dự án MV Ca Sĩ này?")) return;
        try {
          releaseAllInlinePreviewVideos();
          await apiJson(`/api/hhd/lipsync/muse-mv/${encodeURIComponent(btnDel.dataset.id)}`, "DELETE");
          if (ws) ws.dataset.projKey = "";
          await refreshMuseMvStatus();
        } catch (e) {
          toast(e.message, true);
        }
      };
    }
  }

  function syncFinalPlayerSlot(cur) {
    const slot = $id("ls-final-video-slot");
    if (!slot) return;
    const fVid = String(cur.final_video || "");
    if (slot.dataset.vkey === fVid) return;
    slot.dataset.vkey = fVid;
    if (!fVid) {
      slot.innerHTML = "";
      return;
    }
    const vidUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(fVid)}`;
    slot.innerHTML = `
      <div style="margin-top:14px;padding:12px;border-radius:10px;background:rgba(6,78,59,0.28);border:1.5px solid rgba(16,185,129,0.6);">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap;">
          <strong style="color:#4ade80;font-size:13.5px;">🎉 THÀNH PHẨM MV CA SĨ ĐÃ XUẤT XONG 100% (${cur.final_duration || cur.voice_duration}s · AAC 320kbps)!</strong>
          <span class="badge" style="background:#059669;color:#fff;">FULL HD MP4</span>
        </div>
        <video controls preload="metadata" playsinline src="${vidUrl}" style="width:100%;max-height:440px;object-fit:contain;border-radius:8px;background:#000;display:block;"></video>
        <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
          <button type="button" class="btn secondary" id="ls-btn-open-mp4-folder" data-path="${esc(fVid)}" style="flex:1;padding:9px;font-size:12px;font-weight:700;">📂 Mở Thư Mục Chứa MP4 (I:\\)</button>
          <a href="${vidUrl}&download=1" download="${esc(cur.title || "MV_CaSi_K94")}.mp4" class="btn primary" style="flex:1;padding:9px;font-size:12px;font-weight:800;text-align:center;text-decoration:none;background:linear-gradient(135deg,#10b981,#0284c7);color:#fff;">⬇ Tải MV Ca Sĩ Hoàn Chỉnh (.MP4)</a>
        </div>
      </div>
    `;
    const btnMp4Dir = $id("ls-btn-open-mp4-folder");
    if (btnMp4Dir) btnMp4Dir.onclick = () => apiJson("/api/open-path", "POST", { path: btnMp4Dir.dataset.path }).catch(() => {});
  }

  function renderProjectsWorkspace(forceFull = false) {
    const cntEl = $id("ls-jobs-count");
    const ws = $id("ls-jobs-workspace");
    if (cntEl) cntEl.textContent = `${mvState.projects.length} MV`;
    if (!ws) return;

    if (!mvState.projects.length) {
      ws.dataset.projKey = "empty";
      ws.innerHTML = `
        <div class="hint" style="padding:36px 20px;text-align:center;line-height:1.8;">
          <strong style="color:#f8fafc;font-size:14.5px;display:block;margin-bottom:8px;">🎤 Sẵn sàng đạo diễn &amp; quay MV Ca Sĩ trực tiếp trên Meta Muse</strong>
          1️⃣ Chọn <b>1 tấm Ảnh Ca Sĩ</b> (hoặc bấm nhanh tên Ca Sĩ từ Kho) để khóa mặt &amp; trang phục.<br>
          2️⃣ Chọn <b>1 bản nhạc MP3</b> + chọn <b>Ánh sáng sân khấu</b> &amp; <b>Phong cách Phim Trường (76+ Style)</b>.<br>
          3️⃣ Bấm <b>🎤 QUAY MV CA SĨ TRỰC TIẾP TRÊN MUSE</b>: Hệ thống tự chia góc máy cận mặt hát, đại cảnh ánh sáng bùng nổ lúc Điệp khúc/Bass Drop, xen kẽ cảnh nghệ thuật che khéo nhịp môi &amp; tự ngậm miệng lúc nhạc dạo!
        </div>
      `;
      return;
    }

    if (!mvState.activeProjId || !mvState.projects.some((p) => p.id === mvState.activeProjId)) {
      mvState.activeProjId = mvState.projects[0].id;
    }

    const cur = mvState.projects.find((p) => p.id === mvState.activeProjId) || mvState.projects[0];
    const slides = cur.slides || [];
    const doneCnt = Number(cur.done_slides || 0);
    const totalCnt = Math.max(1, Number(cur.total_slides || slides.length || 1));
    let pct = cur.status === "done" ? 100 : Math.round(Number(cur.progress_pct || 0));
    if (!pct && cur.status !== "failed") pct = 5;
    const barCol = cur.status === "done" ? "#10b981" : cur.status === "failed" ? "#f43f5e" : "#ec4899";

    const projKey = `${cur.id}|slides:${slides.length}|list:${mvState.projects.map((x) => `${x.id}:${x.status}`).join(",")}`;

    // CẬP NHẬT TẠI CHỖ SIÊU MƯỢT (KHÔNG DỰNG LẠI DOM TOÀN TRANG -> 0% GIẬT LAG / TREO)
    if (!forceFull && ws.dataset.projKey === projKey && $id("ls-step-label-el")) {
      const stepEl = $id("ls-step-label-el");
      const pctEl = $id("ls-pct-el");
      const fillEl = $id("ls-bar-fill-el");
      const gridHead = $id("ls-grid-count-el");
      const actSlot = $id("ls-actions-slot");

      if (stepEl) {
        stepEl.textContent = cur.step_label || "";
        stepEl.style.color = cur.status === "failed" ? "#fca5a5" : "#e2e8f0";
      }
      if (pctEl) {
        pctEl.textContent = `${pct}%`;
        pctEl.style.color = barCol;
      }
      if (fillEl) {
        fillEl.style.width = `${pct}%`;
        fillEl.style.background = barCol;
      }
      if (gridHead) {
        gridHead.textContent = `🎞 Bảng Góc Máy MV Trên Meta Muse (${doneCnt}/${totalCnt} cảnh hoàn tất${cur.detected_beats_count ? ` · 🥁 ${cur.detected_beats_count} phách trống` : ""})`;
      }
      const msSlot = $id("ls-master-look-slot");
      const msSig = `${cur.master_stage_ref || ""}|${cur.master_stage_status || ""}|${(cur.selected_char_ids || []).join(",")}`;
      if (msSlot && msSlot.dataset.msSig !== msSig) {
        msSlot.dataset.msSig = msSig;
        msSlot.innerHTML = buildMasterLookStripHtml(cur);
        bindActionButtons(ws);
      }
      const actSig = `${cur.status}|${cur.queue_running}|${Boolean(cur.final_video)}|${doneCnt > 0}|${countFailedLsScenes(cur)}`;
      if (actSlot && actSlot.dataset.actSig !== actSig) {
        actSlot.dataset.actSig = actSig;
        actSlot.innerHTML = buildActionButtonsHtml(cur);
        bindActionButtons(ws);
      }

      syncFinalPlayerSlot(cur);

      slides.forEach((s) => {
        const card = ws.querySelector(`.ls-scene-card[data-sidx="${s.index}"]`);
        if (!card) return;
        const sSig = buildSlideSig(s);
        if (card.dataset.ssig !== sSig) {
          card.dataset.ssig = sSig;
          card.style.borderColor = s.video_path
            ? "rgba(16,185,129,0.45)"
            : s.video_status === "failed" || s.image_status === "failed"
            ? "rgba(248,113,113,0.45)"
            : "rgba(148,163,184,0.2)";
          const mSlot = card.querySelector(".ls-scene-slot");
          // Không ghi đè nếu người dùng đang phát thử đúng ô đó
          if (mSlot && !mSlot.querySelector("video")) {
            mSlot.innerHTML = buildSingleSceneMediaHtml(s);
          }
          const subSlot = card.querySelector(".ls-scene-sub");
          if (subSlot) {
            const subClean = String(s.subtitle || "").trim();
            subSlot.textContent = subClean || "🎵 (Nhạc dạo / Ánh sáng)";
            subSlot.title = subClean || "(Nhạc dạo không lời)";
          }
        }
      });
      return;
    }

    releaseAllInlinePreviewVideos();
    ws.dataset.projKey = projKey;

    const tabsHtml = mvState.projects
      .map((p, idx) => {
        const isAct = p.id === mvState.activeProjId;
        const ic = p.status === "done" ? "✅" : p.status === "failed" ? "⚠️" : "⏳";
        return `<button type="button" class="hhd-cat-pill ls-proj-pill ${isAct ? "active" : ""}" data-id="${esc(p.id)}">
          ${ic} #${idx + 1} · ${esc((p.title || "MV Ca Sĩ").slice(0, 26))}
        </button>`;
      })
      .join("");

    const stageLbl = STAGE_SHORT_NAMES[cur.stage_lighting_preset] || "🎆 Sân Khấu MV";
    const wfLbl =
      cur.production_mode === "hybrid"
        ? "⚡ MV Hybrid"
        : cur.video_workflow === "storyboard_i2v"
        ? "🎯 Siêu Đồng Bộ 95% (2x2 ➔ I2V)"
        : cur.video_workflow === "frame_chain"
        ? "🔗 Full Video Nối Chuỗi"
        : "🎬 Full Video Muse Đa Luồng";

    const actSigInit = `${cur.status}|${cur.queue_running}|${Boolean(cur.final_video)}|${doneCnt > 0}|${countFailedLsScenes(cur)}`;
    const msSigInit = `${cur.master_stage_ref || ""}|${cur.master_stage_status || ""}|${(cur.selected_char_ids || []).join(",")}`;

    const filmstripHtml = slides.length
      ? `
        <div style="margin-top:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;flex-wrap:wrap;">
            <div>
              <strong id="ls-grid-count-el" style="font-size:12px;color:#e2e8f0;">🎞 Bảng Góc Máy MV Trên Meta Muse (${doneCnt}/${totalCnt} cảnh hoàn tất${cur.detected_beats_count ? ` · 🥁 ${cur.detected_beats_count} phách trống` : ""})</strong>
              <span style="display:inline-block;margin-left:8px;font-size:11px;color:#fde68a;">💡 Chuột phải (hoặc bấm <b>⋯</b>) vào ô cảnh bất kỳ để <b>Tạo lại Video / Sửa Prompt đồng nhất</b></span>
            </div>
            <button type="button" class="btn secondary" id="ls-open-storyboard" data-id="${esc(cur.id)}" style="padding:4px 10px;font-size:11px;border-color:rgba(56,189,248,0.5);color:#7dd3fc;font-weight:700;">
              🎛 Mở Storyboard Sửa / Quay Lại Lẻ Từng Cảnh ➔
            </button>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(135px,1fr));gap:8px;max-height:380px;overflow-y:auto;padding-right:4px;">
            ${slides
              .map((s) => {
                const subClean = String(s.subtitle || "").trim();
                const isErrCard = s.video_status === "failed" || s.image_status === "failed";
                const sTags = Array.isArray(s.char_tags) ? s.char_tags.map((t) => String(t).toUpperCase()) : [];
                const isDuetProj = (cur.selected_char_ids || []).length >= 2;
                let rolePill = "";
                if (!subClean) {
                  rolePill = `<span style="color:#94a3b8;">🎶 Nhạc dạo</span>`;
                } else if (isDuetProj && sTags.length >= 2) {
                  rolePill = `<span style="color:#6ee7b7;font-weight:800;">👫 Hòa giọng</span>`;
                } else if (isDuetProj && sTags.length === 1) {
                  const scMatch = mvState.characters.find((c) => String(c.tag || "").toUpperCase() === sTags[0]);
                  const isSecond = scMatch && scMatch.id === cur.selected_char_ids[1];
                  const shortWho = scMatch ? String(scMatch.name || "").slice(0, 7) : isSecond ? "CS #2" : "CS #1";
                  rolePill = `<span style="color:${isSecond ? "#7dd3fc" : "#f9a8d4"};font-weight:700;">🎤 ${esc(shortWho)}</span>`;
                } else if (s.key_reason === "drop") {
                  rolePill = `<span style="color:#fde047;font-weight:800;">🔥 Drop</span>`;
                } else {
                  rolePill = `<span style="color:#f9a8d4;">🎤 Hát</span>`;
                }
                return `
                  <div class="ls-scene-card" data-vs-id="${esc(cur.id)}" data-sidx="${s.index}" data-ssig="${esc(buildSlideSig(s))}" style="padding:6px;border-radius:8px;background:rgba(9,13,22,0.82);border:1px solid ${s.video_path ? "rgba(16,185,129,0.45)" : isErrCard ? "rgba(248,113,113,0.45)" : "rgba(148,163,184,0.2)"};font-size:10.5px;position:relative;">
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;color:#cbd5e1;gap:3px;">
                      <b>#${s.index} (${fmtMmSs(s.start)})</b>
                      <span style="display:inline-flex;align-items:center;gap:4px;">
                        ${rolePill}
                        <button type="button" class="ls-scene-menu-btn" title="Tạo lại Video / Sửa Prompt đồng nhất Cảnh #${s.index}" style="padding:0 5px;line-height:15px;height:16px;border-radius:4px;border:1px solid rgba(148,163,184,0.35);background:rgba(30,41,59,0.9);color:#e2e8f0;font-size:11px;cursor:pointer;">⋯</button>
                      </span>
                    </div>
                    <div class="ls-scene-slot">
                      ${buildSingleSceneMediaHtml(s)}
                    </div>
                    <div class="ls-scene-sub" style="margin-top:4px;color:#94a3b8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(subClean || "(Nhạc dạo không lời)")}">
                      ${esc(subClean || "🎵 (Nhạc dạo / Ánh sáng)")}
                    </div>
                  </div>
                `;
              })
              .join("")}
          </div>
        </div>
      `
      : "";

    ws.innerHTML = `
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;">${tabsHtml}</div>
      <div style="padding:14px;border-radius:12px;background:rgba(15,23,42,0.86);border:1px solid rgba(236,72,153,0.38);">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <div>
            <h3 style="margin:0;font-size:15.5px;color:#f8fafc;">🎤 ${esc(cur.title)}</h3>
            <div style="font-size:11.5px;color:#94a3b8;margin-top:4px;display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <span class="badge" style="background:rgba(236,72,153,0.22);color:#fbcfe8;">${wfLbl}</span>
              <span class="badge" style="background:rgba(245,158,11,0.2);color:#fde68a;">${stageLbl}</span>
              <span>· Khung <b>${esc(cur.ratio)}</b> · Độ dài <b>${cur.voice_duration}s</b></span>
            </div>
          </div>
          <div id="ls-actions-slot" data-act-sig="${esc(actSigInit)}" style="display:flex;gap:6px;flex-wrap:wrap;">
            ${buildActionButtonsHtml(cur)}
          </div>
        </div>

        <div id="ls-master-look-slot" data-ms-sig="${esc(msSigInit)}">
          ${buildMasterLookStripHtml(cur)}
        </div>

        <div style="margin-top:12px;">
          <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:5px;gap:8px;">
            <span id="ls-step-label-el" style="color:${cur.status === "failed" ? "#fca5a5" : "#e2e8f0"};font-weight:700;">${esc(cur.step_label || "")}</span>
            <b id="ls-pct-el" style="color:${barCol};">${pct}%</b>
          </div>
          <div class="vs-proj-mini-bar" style="height:8px;">
            <div id="ls-bar-fill-el" class="vs-proj-mini-fill" style="width:${pct}%;background:${barCol};transition:width 0.35s;"></div>
          </div>
        </div>

        <div id="ls-final-video-slot" data-vkey=""></div>

        ${filmstripHtml}
      </div>
    `;

    syncFinalPlayerSlot(cur);
    bindActionButtons(ws);

    ws.querySelectorAll(".ls-proj-pill").forEach((b) => {
      b.onclick = () => {
        mvState.activeProjId = b.dataset.id;
        renderProjectsWorkspace(true);
      };
    });

    const btnOpenSb = $id("ls-open-storyboard");
    if (btnOpenSb) {
      btnOpenSb.onclick = () => {
        releaseAllInlinePreviewVideos();
        if (typeof window.__hhdOpenVoiceSlideProject === "function") {
          window.__hhdOpenVoiceSlideProject(btnOpenSb.dataset.id);
        }
      };
    }

    ws.querySelectorAll(".ls-scene-menu-btn").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        const card = btn.closest(".ls-scene-card");
        if (card && window.HHDContextMenu && typeof window.HHDContextMenu.openMvSceneContextMenuAt === "function") {
          const r = btn.getBoundingClientRect();
          window.HHDContextMenu.openMvSceneContextMenuAt(r.left, r.bottom + 4, card);
        }
      };
    });
  }

  window.__hhdLipSyncBridge = {
    getProject: (vsId) => mvState.projects.find((p) => p.id === vsId) || null,
    getActiveProjId: () => mvState.activeProjId || "",
    getCharacters: () => mvState.characters || [],
    applyUpdatedProject: (updatedProj) => {
      if (!updatedProj || !updatedProj.id) return;
      const idx = mvState.projects.findIndex((p) => p.id === updatedProj.id);
      if (idx >= 0) mvState.projects[idx] = updatedProj;
      renderProjectsWorkspace(false);
    },
    refresh: () => refreshMuseMvStatus(),
  };

  async function refreshMuseMvStatus() {
    if (mvState.inFlightPoll) return;
    mvState.inFlightPoll = true;
    try {
      const st = await apiJson("/api/hhd/lipsync/muse-mv-status");
      mvState.characters = st.characters || [];
      mvState.projects = st.projects || [];
      renderAccountBanner(st);
      populateBankCharactersQuickBar();
      renderProjectsWorkspace(false);
    } catch (_) {
      if (!mvState.projects.length) renderProjectsWorkspace(false);
    } finally {
      mvState.inFlightPoll = false;
    }
  }

  function ensurePolling() {
    if (mvState.pollTimer) return;
    mvState.pollTimer = setInterval(() => {
      const page = $id("view-lipsync");
      if (page && !page.classList.contains("hidden")) {
        refreshMuseMvStatus();
      }
    }, 2500);
  }

  async function uploadSingleFile(fileObj) {
    const fd = new FormData();
    fd.append("file", fileObj);
    const r = await fetch("/api/hhd/lipsync/upload", { method: "POST", body: fd });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) throw new Error(d.detail || "Lỗi tải tệp lên");
    return d.file;
  }

  async function submitMuseMvProject(autoRun) {
    if (!mvState.singerCharId && !mvState.visualFile?.path) {
      return toast("Vui lòng chọn Ảnh Ca Sĩ #1 (hoặc bấm chọn nhanh từ Kho) trước!", true);
    }
    if (mvState.duetMode && !mvState.singer2CharId && !mvState.visualFile2?.path) {
      return toast("Chế độ Song Ca đang bật — vui lòng chọn thêm Ảnh Ca Sĩ #2 (Bạn diễn Song Ca)!", true);
    }
    if (mvState.duetMode && mvState.singerCharId && mvState.singerCharId === mvState.singer2CharId) {
      return toast("Vui lòng chọn 2 Ca Sĩ khác nhau cho Ca Sĩ #1 và Ca Sĩ #2!", true);
    }
    if (!mvState.audioFile?.path) {
      return toast("Vui lòng chọn file Bài Hát MP3 / WAV trước!", true);
    }

    const btnMain = $id("ls-btn-start");
    const btnSb = $id("ls-btn-storyboard-only");
    const mode = mvState.mode || "full_i2v";
    const productionMode = mode === "hybrid_mv" ? "hybrid" : "full_video";
    const videoWorkflow =
      mode === "full_i2v"
        ? "storyboard_i2v"
        : mode === "full_chain"
        ? "frame_chain"
        : "direct_t2v";
    const useMasterLook = Boolean($id("ls-lock-master-look")?.checked ?? true);

    try {
      if (btnMain) btnMain.disabled = true;
      if (btnSb) btnSb.disabled = true;

      const r = await apiJson("/api/hhd/lipsync/create-muse-mv", "POST", {
        title: ($id("ls-title")?.value || "").trim(),
        duet_mode: Boolean(mvState.duetMode),
        singer_char_id: mvState.singerCharId,
        singer_name: mvState.visualFile?.name || "",
        singer_clothing: ($id("ls-singer-cloth")?.value || "").trim(),
        source_media_path: mvState.visualFile?.path || "",
        singer2_char_id: mvState.singer2CharId,
        singer2_name: mvState.visualFile2?.name || "",
        singer2_clothing: ($id("ls-singer2-cloth")?.value || "").trim(),
        source_media_path_2: mvState.visualFile2?.path || "",
        audio_path: mvState.audioFile.path,
        production_mode: productionMode,
        video_workflow: videoWorkflow,
        use_master_stage_look: useMasterLook,
        video_clip_dur: parseInt($id("ls-clip-dur")?.value || "10", 10),
        ratio: $id("ls-ratio")?.value || "9:16",
        stage_lighting_preset: $id("ls-stage-preset")?.value || "concert_laser",
        template_id: $id("ls-style-lut")?.value || "",
        transition_mode: $id("ls-transition")?.value || "beat_flash",
        burn_lyrics: Boolean($id("ls-burn-lyrics")?.checked),
        sub_preset: $id("ls-sub-preset")?.value || "tiktok_gold",
        lyrics_text: ($id("ls-lyrics")?.value || "").trim(),
        story_hint: ($id("ls-stage-hint")?.value || "").trim(),
        auto_run: autoRun,
      });

      mvState.activeProjId = r.project.id;
      const ws = $id("ls-jobs-workspace");
      if (ws) ws.dataset.projKey = "";
      toast(
        autoRun
          ? "🎤 Đã khởi chạy Đạo diễn MV Ca Sĩ trực tiếp trên Meta Muse (Bắt phách + Ánh sáng + Style)!"
          : "🧠 Đang chia phách nhạc & thiết kế bảng góc máy MV trên Meta Muse..."
      );
      await refreshMuseMvStatus();
    } catch (e) {
      toast(e.message, true);
    } finally {
      if (btnMain) btnMain.disabled = false;
      if (btnSb) btnSb.disabled = false;
    }
  }

  function bindMvStudioEvents() {
    setMvMode(mvState.mode || "full_i2v");
    renderProjectsWorkspace(true);

    const navBtn = document.querySelector('.sidebar .nav[data-view="lipsync"]');
    if (navBtn) {
      navBtn.addEventListener(
        "click",
        (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          activateMvStudioView();
        },
        true
      );
    }

    document.querySelectorAll("#ls-mode-cards .vs-mode-card").forEach((btn) => {
      btn.onclick = () => setMvMode(btn.dataset.lsmode || "full_i2v");
    });

    const btnSolo = $id("ls-cast-solo");
    const btnDuet = $id("ls-cast-duet");
    if (btnSolo) btnSolo.onclick = () => setDuetMode(false);
    if (btnDuet) btnDuet.onclick = () => setDuetMode(true);

    const btnPickVis2 = $id("ls-pick-visual2");
    if (btnPickVis2) {
      btnPickVis2.onclick = async () => {
        try {
          const r = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "image", multiple: false });
          if (r.files && r.files[0]) {
            const raw = r.files[0];
            const fPath = typeof raw === "string" ? raw : raw.path;
            const fName = (typeof raw === "object" && raw.name) || String(fPath || "").split(/[\\/]/).pop();
            mvState.singer2CharId = "";
            mvState.visualFile2 = { path: fPath, name: fName.replace(/\.[^.]+$/, ""), refUrl: "" };
            populateBankCharactersQuickBar();
            renderVisualPreview();
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const inpVis2 = $id("ls-upload-visual2");
    if (inpVis2) {
      inpVis2.onchange = async () => {
        if (!inpVis2.files || !inpVis2.files[0]) return;
        try {
          const uploaded = await uploadSingleFile(inpVis2.files[0]);
          mvState.singer2CharId = "";
          mvState.visualFile2 = { path: uploaded.path, name: (uploaded.name || "Ca Sĩ 2").replace(/\.[^.]+$/, ""), refUrl: "" };
          populateBankCharactersQuickBar();
          renderVisualPreview();
        } catch (e) {
          toast(e.message, true);
        } finally {
          inpVis2.value = "";
        }
      };
    }

    const btnPickVis = $id("ls-pick-visual");
    if (btnPickVis) {
      btnPickVis.onclick = async () => {
        try {
          const r = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "image", multiple: false });
          if (r.files && r.files[0]) {
            const raw = r.files[0];
            const fPath = typeof raw === "string" ? raw : raw.path;
            const fName = (typeof raw === "object" && raw.name) || String(fPath || "").split(/[\\/]/).pop();
            mvState.singerCharId = "";
            mvState.visualFile = { path: fPath, name: fName.replace(/\.[^.]+$/, ""), refUrl: "" };
            populateBankCharactersQuickBar();
            renderVisualPreview();
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const inpVis = $id("ls-upload-visual");
    if (inpVis) {
      inpVis.onchange = async () => {
        if (!inpVis.files || !inpVis.files[0]) return;
        try {
          const uploaded = await uploadSingleFile(inpVis.files[0]);
          mvState.singerCharId = "";
          mvState.visualFile = { path: uploaded.path, name: (uploaded.name || "Ca Sĩ").replace(/\.[^.]+$/, ""), refUrl: "" };
          populateBankCharactersQuickBar();
          renderVisualPreview();
        } catch (e) {
          toast(e.message, true);
        } finally {
          inpVis.value = "";
        }
      };
    }

    const btnPickAud = $id("ls-pick-audio");
    if (btnPickAud) {
      btnPickAud.onclick = async () => {
        try {
          const r = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "audio", multiple: false });
          if (r.files && r.files[0]) {
            mvState.audioFile = r.files[0];
            renderAudioPreview();
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const inpAud = $id("ls-upload-audio");
    if (inpAud) {
      inpAud.onchange = async () => {
        if (!inpAud.files || !inpAud.files[0]) return;
        try {
          mvState.audioFile = await uploadSingleFile(inpAud.files[0]);
          renderAudioPreview();
        } catch (e) {
          toast(e.message, true);
        } finally {
          inpAud.value = "";
        }
      };
    }

    const btnStart = $id("ls-btn-start");
    if (btnStart) btnStart.onclick = () => submitMuseMvProject(true);
    const btnSbOnly = $id("ls-btn-storyboard-only");
    if (btnSbOnly) btnSbOnly.onclick = () => submitMuseMvProject(false);

    bindGpuOfflineLipsyncEvents();
  }

  // ===========================================================================
  // ĐỘNG CƠ 2: NHÉP MÔI CHUẨN TỪNG CHỮ OFFLINE GPU RTX (WAV2LIP-GAN + GFPGAN)
  // ===========================================================================
  const gpuState = {
    activeEngine: "muse",
    mode: "offline_photo",
    visualPath: "",
    visualName: "",
    audioPath: "",
    audioName: "",
    audioDur: 0,
    ready: false,
    jobs: [],
    pollTimer: null,
  };

  function switchSingerEngine(engine) {
    gpuState.activeEngine = engine === "gpu" ? "gpu" : "muse";
    $id("ls-engine-tab-muse")?.classList.toggle("active", gpuState.activeEngine === "muse");
    $id("ls-engine-tab-gpu")?.classList.toggle("active", gpuState.activeEngine === "gpu");
    $id("ls-muse-workspace")?.classList.toggle("hidden", gpuState.activeEngine !== "muse");
    $id("ls-gpu-workspace")?.classList.toggle("hidden", gpuState.activeEngine !== "gpu");
    if (gpuState.activeEngine === "gpu") {
      refreshGpuLipsyncStatus();
      renderGpuBankCharsBar();
    }
  }

  function renderGpuBankCharsBar() {
    const bar = $id("ls-gpu-char-bar");
    if (!bar) return;
    const chars = mvState.characters || [];
    if (!chars.length) {
      bar.innerHTML = "";
      return;
    }
    bar.innerHTML =
      `<span style="font-size:11px;color:#94a3b8;">Chọn nhanh từ Kho NV:</span>` +
      chars
        .filter((c) => c.ref)
        .map(
          (c) =>
            `<button type="button" class="studio-mini-icon-btn ls-gpu-char-pill" data-ref="${esc(c.ref)}" data-name="${esc(c.name)}" style="display:inline-flex;align-items:center;gap:4px;padding:2px 8px;font-size:11px;">` +
            `<img src="/api/refs/${encodeURIComponent(c.ref)}" style="width:16px;height:16px;border-radius:50%;object-fit:cover;">${esc(c.name)}</button>`
        )
        .join("");

    bar.querySelectorAll(".ls-gpu-char-pill").forEach((btn) => {
      btn.onclick = async () => {
        const refFn = btn.dataset.ref || "";
        const cName = btn.dataset.name || "Ca Sĩ";
        try {
          const resp = await fetch(`/api/refs/${encodeURIComponent(refFn)}`);
          const blob = await resp.blob();
          const f = new File([blob], refFn, { type: blob.type || "image/png" });
          const fd = new FormData();
          fd.append("file", f);
          const upRes = await fetch("/api/hhd/lipsync/upload", { method: "POST", body: fd });
          const upJson = await upRes.json();
          if (!upRes.ok) throw new Error(upJson.detail || "Lỗi nạp ảnh nhân vật");
          gpuState.visualPath = upJson.file.path;
          gpuState.visualName = `${cName} (${refFn})`;
          updateGpuInputsUi();
          toast(`🎤 Đã chọn ca sĩ "${cName}" cho xưởng Nhép Môi GPU!`);
        } catch (e) {
          toast(e.message, true);
        }
      };
    });
  }

  function updateGpuInputsUi() {
    const visInfo = $id("ls-gpu-vis-info");
    if (visInfo) {
      visInfo.innerHTML = gpuState.visualPath
        ? `✅ Đã chọn nguồn hình: <b style="color:#6ee7b7;">${esc(gpuState.visualName)}</b>`
        : "Chưa chọn ảnh hoặc video ca sĩ. Có thể bấm chọn nhanh diễn viên từ Kho ở trên!";
    }
    const audInfo = $id("ls-gpu-aud-info");
    if (audInfo) {
      audInfo.innerHTML = gpuState.audioPath
        ? `✅ Đã chọn nhạc: <b style="color:#7dd3fc;">${esc(gpuState.audioName)}</b> (${fmtMmSs(gpuState.audioDur)})`
        : "Chưa chọn file âm thanh.";
    }
  }

  async function refreshGpuLipsyncStatus() {
    try {
      const st = await apiJson("/api/hhd/lipsync/status");
      const badge = $id("ls-gpu-hw-badge");
      const alertBox = $id("ls-gpu-env-alert");
      gpuState.ready = Boolean(st.engine_ready);
      gpuState.jobs = st.jobs || [];

      if (badge) {
        const gpuLbl = st.gpu_name ? st.gpu_name.replace("NVIDIA GeForce ", "") : "CPU/GPU";
        badge.textContent = st.engine_ready
          ? `⚡ GPU Sẵn Sàng: ${gpuLbl}`
          : `⚙️ GPU Lip-Sync (${gpuLbl}): Cần cài đặt mô hình`;
        badge.style.color = st.engine_ready ? "#6ee7b7" : "#fde68a";
      }

      if (alertBox) {
        if (st.engine_ready) {
          alertBox.classList.add("hidden");
        } else {
          alertBox.classList.remove("hidden");
          const isInstalling = st.install_state && st.install_state.running;
          alertBox.innerHTML = isInstalling
            ? `⏳ Đang tự động cài đặt môi trường & mô hình Lip-Sync GPU: <b>${esc(st.install_state.label || "")} (${Math.round(st.install_state.pct || 0)}%)</b>`
            : `💡 Môi trường Python CUDA hoặc 4 mô hình ONNX Lip-Sync chưa đầy đủ. <button type="button" class="btn primary" id="ls-gpu-btn-install" style="margin-left:8px;padding:4px 10px;font-size:11.5px;">⬇️ Cài Đặt Tự Động 1-Click</button>`;
          const btnInst = $id("ls-gpu-btn-install");
          if (btnInst) {
            btnInst.onclick = async () => {
              await apiJson("/api/hhd/lipsync/install", "POST", {});
              toast("⏳ Đã bắt đầu tải & cài đặt bộ mô hình Lip-Sync GPU dưới nền!");
              refreshGpuLipsyncStatus();
            };
          }
        }
      }

      renderGpuJobsList();
      const hasActive = gpuState.jobs.some((j) => !["done", "failed"].includes(j.status));
      if ((hasActive || (st.install_state && st.install_state.running)) && !gpuState.pollTimer) {
        gpuState.pollTimer = setInterval(refreshGpuLipsyncStatus, 2500);
      } else if (!hasActive && !(st.install_state && st.install_state.running) && gpuState.pollTimer) {
        clearInterval(gpuState.pollTimer);
        gpuState.pollTimer = null;
      }
    } catch (_) {}
  }

  function renderGpuJobsList() {
    const wrap = $id("ls-gpu-jobs-list");
    const cntEl = $id("ls-gpu-jobs-cnt");
    if (cntEl) cntEl.textContent = `${gpuState.jobs.length} Job`;
    if (!wrap) return;

    if (!gpuState.jobs.length) {
      wrap.innerHTML = `<div class="hint" style="padding:18px;text-align:center;">Chưa có dự án Nhép Môi GPU nào. Chọn Ảnh/Video Ca Sĩ + Bài Hát bên trái rồi bấm nút Xuất MV!</div>`;
      return;
    }

    wrap.innerHTML = gpuState.jobs
      .map((j) => {
        const pct = Math.max(0, Math.min(100, Number(j.progress_pct || 0)));
        const isDone = j.status === "done" && j.final_video;
        const isFail = j.status === "failed";
        const streamUrl = isDone ? `/api/hhd/postprod/stream?path=${encodeURIComponent(j.final_video)}` : "";
        return `
        <div style="padding:12px;border-radius:10px;background:rgba(15,23,42,0.82);border:1px solid ${isDone ? "rgba(16,185,129,0.45)" : isFail ? "rgba(239,68,68,0.45)" : "rgba(56,189,248,0.35)"};">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <strong style="color:#f8fafc;font-size:13.5px;">🎤 ${esc(j.title || j.id)}</strong>
            <span class="badge" style="font-size:11px;">${isDone ? "✅ Hoàn tất" : isFail ? "❌ Lỗi" : `⏳ ${pct.toFixed(0)}%`}</span>
          </div>
          <div style="font-size:11.5px;color:${isFail ? "#fca5a5" : "#94a3b8"};margin-top:4px;">${esc(j.error || j.step_label || "")}</div>
          ${
            !isDone && !isFail
              ? `<div style="height:6px;border-radius:999px;background:#1e293b;overflow:hidden;margin-top:7px;"><div style="height:100%;width:${pct}%;background:linear-gradient(90deg,#10b981,#38bdf8);"></div></div>`
              : ""
          }
          ${
            isDone
              ? `<video src="${streamUrl}" controls playsinline style="width:100%;max-height:280px;border-radius:8px;background:#000;margin-top:8px;"></video>`
              : ""
          }
          <div style="display:flex;gap:6px;justify-content:flex-end;margin-top:8px;flex-wrap:wrap;">
            ${
              isDone
                ? `<button type="button" class="studio-mini-icon-btn gpu-job-open" data-path="${esc(j.final_video)}">📂 Mở File MP4</button>`
                : ""
            }
            <button type="button" class="studio-mini-icon-btn gpu-job-retry" data-jid="${esc(j.id)}">🔄 Chạy lại</button>
            <button type="button" class="studio-mini-icon-btn gpu-job-del" data-jid="${esc(j.id)}" style="color:#fca5a5;border-color:rgba(239,68,68,0.4);">🗑 Xóa</button>
          </div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".gpu-job-open").forEach((btn) => {
      btn.onclick = () => apiJson("/api/open-path", "POST", { path: btn.dataset.path });
    });
    wrap.querySelectorAll(".gpu-job-retry").forEach((btn) => {
      btn.onclick = async () => {
        await apiJson(`/api/hhd/lipsync/jobs/${encodeURIComponent(btn.dataset.jid)}/retry`, "POST", {});
        toast("🔄 Đã khởi chạy lại tác vụ Nhép Môi GPU!");
        refreshGpuLipsyncStatus();
      };
    });
    wrap.querySelectorAll(".gpu-job-del").forEach((btn) => {
      btn.onclick = async () => {
        if (!confirm("Xóa dự án Nhép Môi GPU này?")) return;
        await apiJson(`/api/hhd/lipsync/jobs/${encodeURIComponent(btn.dataset.jid)}`, "DELETE");
        refreshGpuLipsyncStatus();
      };
    });
  }

  async function uploadGpuMediaFile(fileObj) {
    const fd = new FormData();
    fd.append("file", fileObj);
    const r = await fetch("/api/hhd/lipsync/upload", { method: "POST", body: fd });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
    return d.file;
  }

  function bindGpuOfflineLipsyncEvents() {
    $id("ls-engine-tab-muse")?.addEventListener("click", () => switchSingerEngine("muse"));
    $id("ls-engine-tab-gpu")?.addEventListener("click", () => switchSingerEngine("gpu"));

    document.querySelectorAll("#ls-gpu-mode-cards [data-gpumode]").forEach((btn) => {
      btn.onclick = () => {
        gpuState.mode = btn.dataset.gpumode || "offline_photo";
        document.querySelectorAll("#ls-gpu-mode-cards [data-gpumode]").forEach((b) =>
          b.classList.toggle("active", b === btn)
        );
      };
    });

    $id("ls-gpu-pick-img")?.addEventListener("click", async () => {
      try {
        const r = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "image", multiple: false });
        if (r.files && r.files[0]) {
          const f = r.files[0];
          gpuState.visualPath = typeof f === "string" ? f : f.path;
          gpuState.visualName = (typeof f === "object" && f.name) || String(gpuState.visualPath).split(/[\\/]/).pop();
          updateGpuInputsUi();
        }
      } catch (e) {
        toast(e.message, true);
      }
    });

    $id("ls-gpu-pick-vid")?.addEventListener("click", async () => {
      try {
        const r = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "video", multiple: false });
        if (r.files && r.files[0]) {
          const f = r.files[0];
          gpuState.visualPath = typeof f === "string" ? f : f.path;
          gpuState.visualName = (typeof f === "object" && f.name) || String(gpuState.visualPath).split(/[\\/]/).pop();
          gpuState.mode = "custom_video";
          document.querySelectorAll("#ls-gpu-mode-cards [data-gpumode]").forEach((b) =>
            b.classList.toggle("active", b.dataset.gpumode === "custom_video")
          );
          updateGpuInputsUi();
        }
      } catch (e) {
        toast(e.message, true);
      }
    });

    const inpVis = $id("ls-gpu-upload-vis");
    if (inpVis) {
      inpVis.onchange = async () => {
        if (!inpVis.files || !inpVis.files[0]) return;
        try {
          const up = await uploadGpuMediaFile(inpVis.files[0]);
          gpuState.visualPath = up.path;
          gpuState.visualName = up.name;
          if (up.kind === "video") {
            gpuState.mode = "custom_video";
            document.querySelectorAll("#ls-gpu-mode-cards [data-gpumode]").forEach((b) =>
              b.classList.toggle("active", b.dataset.gpumode === "custom_video")
            );
          }
          updateGpuInputsUi();
        } catch (e) {
          toast(e.message, true);
        } finally {
          inpVis.value = "";
        }
      };
    }

    $id("ls-gpu-pick-aud")?.addEventListener("click", async () => {
      try {
        const r = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "audio", multiple: false });
        if (r.files && r.files[0]) {
          const f = r.files[0];
          gpuState.audioPath = typeof f === "string" ? f : f.path;
          gpuState.audioName = (typeof f === "object" && f.name) || String(gpuState.audioPath).split(/[\\/]/).pop();
          gpuState.audioDur = (typeof f === "object" && f.duration) || 0;
          updateGpuInputsUi();
        }
      } catch (e) {
        toast(e.message, true);
      }
    });

    const inpAud = $id("ls-gpu-upload-aud");
    if (inpAud) {
      inpAud.onchange = async () => {
        if (!inpAud.files || !inpAud.files[0]) return;
        try {
          const up = await uploadGpuMediaFile(inpAud.files[0]);
          gpuState.audioPath = up.path;
          gpuState.audioName = up.name;
          gpuState.audioDur = up.duration || 0;
          updateGpuInputsUi();
        } catch (e) {
          toast(e.message, true);
        } finally {
          inpAud.value = "";
        }
      };
    }

    $id("ls-gpu-open-folder")?.addEventListener("click", () => {
      apiJson("/api/hhd/open-storage-folder", "POST", { kind: "outputs" });
    });

    const btnGpuStart = $id("ls-gpu-btn-start");
    if (btnGpuStart) {
      btnGpuStart.onclick = async () => {
        if (!gpuState.visualPath) return toast("Vui lòng chọn Ảnh Ca Sĩ hoặc Video MP4 trước!", true);
        if (!gpuState.audioPath) return toast("Vui lòng chọn file Bài Hát / Âm thanh trước!", true);
        const origTxt = btnGpuStart.textContent;
        try {
          btnGpuStart.disabled = true;
          btnGpuStart.textContent = "⏳ Đang khởi tạo dây chuyền GPU RTX...";
          const b = bridge();
          const tpl = b && b.getSelectedTemplate ? b.getSelectedTemplate() : null;
          await apiJson("/api/hhd/lipsync/create", "POST", {
            title: ($id("ls-gpu-title")?.value || "").trim(),
            mode: gpuState.mode,
            source_media_path: gpuState.visualPath,
            audio_path: gpuState.audioPath,
            ratio: $id("ls-gpu-ratio")?.value || "9:16",
            max_duration_sec: Number($id("ls-gpu-max-dur")?.value || 0),
            separate_vocals: Boolean($id("ls-gpu-sep-vocal")?.checked),
            enable_vocal_gate: Boolean($id("ls-gpu-vocal-gate")?.checked),
            enable_hd_restore: Boolean($id("ls-gpu-hd-restore")?.checked),
            burn_lyrics: Boolean($id("ls-gpu-burn-lyrics")?.checked),
            lyrics_text: ($id("ls-gpu-lyrics")?.value || "").trim(),
            template_id: tpl ? tpl.template_id : "",
          });
          toast("⚡ Đã bắt đầu chạy Nhép Môi Ca Sĩ trên GPU RTX!");
          refreshGpuLipsyncStatus();
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnGpuStart.disabled = false;
          btnGpuStart.textContent = origTxt;
        }
      };
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindMvStudioEvents);
  } else {
    bindMvStudioEvents();
  }
})();
