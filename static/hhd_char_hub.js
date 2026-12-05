/* -*- coding: utf-8 -*-
 * HHD Muse AI Studio Pro - Trung Tâm Quản Lý Kho Nhân Vật & Diễn Viên Đồng Nhất (Character Hub Pro)
 * Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
 */
(function () {
  "use strict";

  if (window.__hhdCharHubInstalled) return;
  window.__hhdCharHubInstalled = true;

  const META_OVERLAY_KEY = "hhd_char_hub_meta_v1";

  const hubState = {
    characters: [],
    groups: [],
    autoMatchCfg: { enabled: true, carry_over_pronouns: true, active_group: "" },
    peerInfo: null,
    legacyBackendMode: false,
    filterGroup: "__ALL__", // __ALL__ | __UNGROUPED__ | <group name>
    searchQuery: "",
    selectedIds: new Set(),
    editingId: "", // "" = tạo mới
    stagedB64: "",
    stagedExt: ".png",
    stagedPreviewUrl: "",
    removeCurrentImage: false,
    wardrobeRows: [], // [{ id, label, clothing, ref, image_base64, image_ext }]
    activeWardrobeId: "",
    generatingJobs: {}, // charId -> { mode, watchId, batchId, origPortraitRef, endpointBase, variant, wardrobeId, phase, startedAt, failSince }
    pollTimer: null,
    testTimer: null,
  };

  function readMetaOverlay() {
    try {
      return JSON.parse(localStorage.getItem(META_OVERLAY_KEY) || "{}") || {};
    } catch (_) {
      return {};
    }
  }

  function writeMetaOverlay(mapObj) {
    try {
      localStorage.setItem(META_OVERLAY_KEY, JSON.stringify(mapObj || {}));
    } catch (_) {}
  }

  function patchCharOverlay(cid, extraFields) {
    if (!cid) return;
    const map = readMetaOverlay();
    map[cid] = Object.assign({}, map[cid] || {}, extraFields || {});
    writeMetaOverlay(map);
  }

  function mergeCharsWithOverlay(chars) {
    const map = readMetaOverlay();
    return (chars || []).map((raw) => {
      if (!raw || !raw.id) return raw;
      const ov = map[raw.id];
      const merged = ov ? Object.assign({}, raw, ov) : Object.assign({}, raw);
      const refUp = String(merged.ref || "").toUpperCase();
      if (refUp.startsWith("SHEET3V_") || refUp.startsWith("SHEET5V_")) {
        merged.is_3view_sheet = true;
        if (!merged.sheet_3view_ref) merged.sheet_3view_ref = merged.ref;
      }
      return merged;
    });
  }

  function refreshBrandIconsCache() {
    const ver = "k94_v478_cinema";
    document.querySelectorAll('img[src*="k94_logo.png"], img[src*="k94_banner.png"], img[src*="k94_support.png"]').forEach((img) => {
      const cur = img.getAttribute("src") || "";
      if (cur && !cur.includes(ver)) {
        const base = cur.split("?")[0];
        img.setAttribute("src", `${base}?v=${ver}`);
      }
    });
  }

  function $id(id) {
    return document.getElementById(id);
  }

  function escHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toastMsg(msg, isErr) {
    const t = $id("toast");
    if (t) {
      t.textContent = msg;
      t.classList.remove("hidden");
      t.style.borderColor = isErr ? "#ef4444" : "#10b981";
      clearTimeout(window.__hhdToastTimer);
      window.__hhdToastTimer = setTimeout(() => t.classList.add("hidden"), 4500);
    } else {
      alert(msg);
    }
  }

  async function hubApi(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || data.error || data.message || `HTTP ${res.status}`);
    }
    return data;
  }

  function fileToDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Không đọc được file ảnh."));
      reader.readAsDataURL(file);
    });
  }

  function extFromFile(file) {
    const nm = (file && file.name) || "";
    const dot = nm.lastIndexOf(".");
    if (dot >= 0) return nm.slice(dot).toLowerCase();
    if (file && file.type === "image/jpeg") return ".jpg";
    if (file && file.type === "image/webp") return ".webp";
    return ".png";
  }

  function openCharHubTab(focusCharId = "") {
    const navBtn = document.querySelector('.nav[data-view="char-hub"]');
    const viewEl = $id("view-char-hub");
    if (!viewEl) return;

    // Kích hoạt chuyển trang đồng bộ với app.js
    document.querySelectorAll("aside.sidebar .nav").forEach((b) => b.classList.remove("active"));
    if (navBtn) navBtn.classList.add("active");
    document.querySelectorAll("main > .page").forEach((p) => p.classList.add("hidden"));
    viewEl.classList.remove("hidden");

    const crumb = $id("crumb");
    if (crumb) crumb.textContent = "QUẢN LÝ KHO NHÂN VẬT";

    loadCharHubData().then(() => {
      if (focusCharId) {
        startEditCharacter(focusCharId);
      }
    });
  }

  // Cho phép gọi từ các module khác
  window.openHhdCharHub = openCharHubTab;

  // ===========================================================================
  // 1. KHỞI TẠO GIAO DIỆN CHÍNH CỦA TAB #view-char-hub
  // ===========================================================================
  function ensureCharHubScaffold() {
    const view = $id("view-char-hub");
    if (!view || view.dataset.chubMounted === "1") return Boolean(view);
    view.dataset.chubMounted = "1";

    view.innerHTML = `
      <div class="page-head">
        <div>
          <div class="eyebrow">ACTOR &amp; CASTING DATABASE · K94 MEDIA</div>
          <h1>👥 Quản Lý Kho Nhân Vật &amp; Diễn Viên Đồng Nhất</h1>
          <p>Thêm mới, chỉnh sửa toàn diện ảnh mặt, biệt danh tự bắt, tủ trang phục &amp; phân nhóm theo từng bộ phim để đồng nhất khuôn mặt 99% xuyên suốt mọi tập phim.</p>
        </div>
        <div class="head-actions" style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn primary" id="chub-btn-new-mode" style="background:linear-gradient(135deg,#0284c7,#0369a1);">
            ＋ Tạo Nhân Vật Mới
          </button>
          <label class="btn secondary" style="margin:0;cursor:pointer;border-color:rgba(251,191,36,0.5);color:#fde68a;font-weight:700;">
            📥 Thêm Hàng Loạt Từ Ảnh
            <input type="file" id="chub-bulk-files" accept="image/png,image/jpeg,image/webp" multiple hidden>
          </label>
          <button type="button" class="btn secondary hidden" id="chub-btn-sync-peer" style="border-color:rgba(52,211,153,0.5);color:#6ee7b7;font-weight:700;" title="Đồng bộ 2 chiều nhân vật &amp; file ảnh giữa ổ H: và ổ I:">
            🔄 Đồng Bộ Ổ H: ⇄ Ổ I:
          </button>
          <button type="button" class="btn secondary" id="chub-btn-export-zip" title="Xuất toàn bộ Kho nhân vật (hoặc nhóm đang lọc) kèm file ảnh ra gói .ZIP">
            📦 Xuất ZIP
          </button>
          <label class="btn secondary" style="margin:0;cursor:pointer;" title="Khôi phục / Nhập gói nhân vật .ZIP">
            📂 Nhập ZIP
            <input type="file" id="chub-import-zip-input" accept=".zip,application/zip" hidden>
          </label>
        </div>
      </div>

      <!-- THANH LỌC NHÓM PHIM, TÌM KIẾM & KHÓA PHẠM VI TỰ BẮT -->
      <div class="chub-toolbar-card">
        <div class="chub-filter-row">
          <div class="chub-group-pills" id="chub-group-pills"></div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <input type="search" id="chub-search-input" placeholder="🔍 Tìm tên, biệt danh, @TAG, trang phục..."
                   style="min-width:240px;padding:6px 11px;font-size:12.5px;border-radius:8px;">
          </div>
        </div>

        <div class="chub-filter-row" style="padding-top:8px;border-top:1px dashed rgba(148,163,184,0.18);">
          <div class="chub-scope-box">
            <span>🎯 Khi tạo Video/Ảnh tự bắt nhân vật trong:</span>
            <select id="chub-active-scope-select"></select>
          </div>
          <small class="hint" style="margin:0;font-size:11.5px;">
            💡 Mẹo: Khi làm nhiều bộ phim có nhân vật trùng tên (VD hai phim đều có người tên <i>Minh</i>), chọn <b>Chỉ bộ phim đang làm</b> để không bao giờ lấy nhầm mặt!
          </small>
        </div>
      </div>

      <!-- BÀN LÀM VIỆC 2 CỘT -->
      <div class="chub-main-grid">
        <!-- CỘT TRÁI: DANH SÁCH THẺ DIỄN VIÊN -->
        <div>
          <div id="chub-bulk-bar" class="chub-bulk-bar hidden">
            <strong id="chub-bulk-count" style="font-size:12.5px;color:#7dd3fc;">Đã chọn 0 nhân vật</strong>
            <div style="display:flex;gap:7px;flex-wrap:wrap;">
              <button type="button" class="chub-btn" id="chub-bulk-move-grp">📂 Gán Nhóm Phim...</button>
              <button type="button" class="chub-btn del" id="chub-bulk-delete">🗑 Xóa Đã Chọn</button>
              <button type="button" class="chub-btn" id="chub-bulk-clear">Bỏ chọn</button>
            </div>
          </div>

          <div id="chub-cards-grid" class="chub-cards-grid"></div>

          <!-- Ô TEST TRỰC TIẾP BỘ TỰ BẮT NHÂN VẬT -->
          <div class="chub-tester-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap;">
              <strong style="color:#6ee7b7;font-size:13px;">🧪 Thử Nghiệm Nhanh Bộ Tự Bắt Tên Nhân Vật Trong Prompt</strong>
              <span class="hint" style="margin:0;font-size:11px;">Gõ thử 1–3 câu kịch bản để kiểm tra xem Tool rút ảnh của ai</span>
            </div>
            <textarea id="chub-test-textarea" rows="3" style="font-size:12.5px;"
                      placeholder="VD: Cảnh 1: Khải 34 tuổi mở cửa bước vào xưởng cũ, nhìn Hạnh đang đứng dưới mưa...&#10;Cảnh 2: Cô ấy quay lại mỉm cười xúc động."></textarea>
            <div id="chub-test-output" style="margin-top:8px;font-size:12px;color:#cbd5e1;"></div>
          </div>
        </div>

        <!-- CỘT PHẢI: HỒ SƠ THÊM MỚI / CHỈNH SỬA TOÀN DIỆN -->
        <aside class="chub-inspector" id="chub-inspector">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
            <div>
              <span id="chub-form-badge" class="badge" style="background:#0284c7;color:#fff;">TẠO MỚI</span>
              <h2 id="chub-form-title" style="margin:4px 0 0 0;font-size:15.5px;color:#f8fafc;">✨ Thêm Nhân Vật Mới</h2>
            </div>
            <button type="button" class="chub-btn hidden" id="chub-btn-cancel-edit">＋ Chuyển Tạo Mới</button>
          </div>

          <!-- KHUNG ẢNH CHÂN DUNG (KÉO THẢ / CHỌN FILE / CTRL+V / TẠO ẢNH 5 GÓC ĐIỆN ẢNH) -->
          <div class="chub-avatar-drop" id="chub-avatar-dropzone">
            <img id="chub-form-avatar-img" class="chub-avatar-preview" src="/static/actor_placeholder.svg?v=k94_v470" alt="Avatar" title="Bấm vào ảnh để phóng to xem chi tiết">
            <div style="display:flex;flex-direction:column;gap:6px;">
              <strong style="font-size:12.5px;color:#e2e8f0;">Ảnh Chân Dung Gốc / Bản 5 Góc Điện Ảnh</strong>
              <small class="hint" style="margin:0;line-height:1.4;">Tải lên <b>1 ảnh bán thân rõ mặt</b> (hoặc kéo-thả / <b>Ctrl+V</b>) ➔ Bấm nút <b>✨ Tự Tạo Ảnh 5 Góc Điện Ảnh</b> để Muse AI dựng trọn bộ: Chính diện nửa người · Nửa mặt trái · Nửa mặt phải · Toàn thân chính diện · Toàn thân sau lưng chuẩn Phim Trường!</small>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:2px;">
                <label class="chub-btn edit" style="margin:0;text-align:center;flex:0 0 auto;">
                  📷 Chọn / Đổi Ảnh
                  <input type="file" id="chub-form-file" accept="image/png,image/jpeg,image/webp" hidden>
                </label>
                <button type="button" class="chub-btn gen3v" id="chub-btn-gen-3view" title="Dùng ảnh bán thân của nhân vật này để Muse AI tự động dựng Bản Thiết Kế 5 Góc Điện Ảnh (Chính diện nửa người · Nửa mặt trái · Nửa mặt phải · Toàn thân chính diện · Toàn thân sau lưng) trên nền xám chuẩn Phim Trường">
                  ✨ Tự Tạo Ảnh 5 Góc Điện Ảnh
                </button>
                <button type="button" class="chub-btn" id="chub-form-clear-img" title="Bỏ ảnh hiện tại">✕</button>
              </div>
            </div>
          </div>

          <div id="chub-ref-mode-bar" class="chub-ref-mode-switch hidden">
            <button type="button" class="chub-ref-mode-btn" id="chub-mode-3view">✨ Dùng Bản 5 Góc Chuẩn</button>
            <button type="button" class="chub-ref-mode-btn" id="chub-mode-portrait">👤 Dùng Ảnh Bán Thân Gốc</button>
          </div>
          <div id="chub-gen-live-banner" class="chub-gen-banner hidden"></div>

          <div class="form-grid">
            <label class="chub-field-label">
              <span class="chub-label-text">Tên Nhân Vật <span class="req-star">*</span></span>
              <input id="chub-f-name" placeholder="VD: Nguyễn Minh Khải / Hạnh">
            </label>
            <label class="chub-field-label">
              <span class="chub-label-text">Mã Định Danh (@TAG)</span>
              <input id="chub-f-tag" placeholder="Tự tạo nếu để trống">
            </label>
          </div>

          <label class="chub-field-label" style="margin-top:9px;">
            <span class="chub-label-text">🎬 Thuộc Bộ Phim / Nhóm Dự Án (Để trống = Dùng chung)</span>
            <input id="chub-f-group" list="chub-groups-datalist" placeholder="VD: Hồi Ức 2010, Tiên Hiệp Tập 1, KOL TikTok...">
            <datalist id="chub-groups-datalist"></datalist>
          </label>

          <label class="chub-field-label" style="margin-top:9px;">
            <span class="chub-label-text">🎯 Tên Gọi Khác / Biệt Danh Tự Bắt Trong Prompt (Phân cách dấu phẩy)</span>
            <input id="chub-f-aliases" placeholder="VD: Thành, Anh Thành, Ông Trùm (nhắc tên nào cũng tự lấy ảnh)">
          </label>

          <div class="form-grid" style="margin-top:9px;">
            <label class="chub-field-label">
              <span class="chub-label-text">🎂 Độ Tuổi · Giới Tính · Khuôn Mặt</span>
              <input id="chub-f-age" placeholder="VD: 34-year-old Vietnamese male, short hair">
            </label>
            <label class="chub-field-label">
              <span class="chub-label-text">🗣 Ghi Chú Giọng Đọc / Tính Cách</span>
              <input id="chub-f-voice" placeholder="VD: Giọng trầm ấm, điềm tĩnh">
            </label>
          </div>

          <label class="chub-field-label" style="margin-top:9px;">
            <span class="chub-label-text">👔 Trang Phục Cố Định Mặc Định</span>
            <textarea id="chub-f-clothing" rows="2" placeholder="VD: White school shirt and dark blue trousers (hoặc Áo sơ mi trắng, quần âu xanh đen)"></textarea>
          </label>

          <label class="chub-field-label" style="margin-top:9px;">
            <span class="chub-label-text">🎨 Phong Cách Nhân Vật (Giữ Nguyên Khi Tạo Ảnh 5 Góc)</span>
            <select id="chub-f-style" style="background:#070b14;color:#f8fafc;border:1px solid rgba(148,163,184,0.35);border-radius:8px;padding:7px 10px;font-size:12.5px;width:100%;font-weight:600;">
              <option value="auto">✨ Tự động nhận diện &amp; Giữ nguyên 100% phong cách ảnh gốc (Mặc định)</option>
              <option value="2d_chibi">🌸 Hoạt hình 2D Chibi / Anime dễ thương (Nét vẽ phẳng, mắt to, tai yêu tinh, cánh/đuôi)</option>
              <option value="blindbox">🎎 3D Chibi Blindbox đồ chơi cao cấp (Chất liệu vinyl/nhựa mờ bóng, figure)</option>
              <option value="claymation">🧱 Đất sét Claymation độc đáo (Chất liệu đất nặn, hoạt hình tĩnh vật)</option>
              <option value="anime_retro">🎞 Anime Retro thập niên 90 (Nét vẽ cel cổ điển, màu hoài niệm)</option>
              <option value="sand_art">🏖 Hoạt hình tranh cát nghệ thuật (Hạt cát phát sáng trên bàn đèn)</option>
              <option value="3d_animation">🎬 3D Hoạt hình Pixar / Disney (CGI mượt mà, ánh sáng điện ảnh)</option>
              <option value="realistic">📸 Ảnh chụp người thật Studio điện ảnh (Photorealistic Portrait)</option>
            </select>
          </label>

          <!-- TỦ ĐỒ ĐA TRANG PHỤC -->
          <div style="margin-top:10px;padding-top:10px;border-top:1px solid rgba(148,163,184,0.16);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <strong style="font-size:12px;color:#fde68a;">🧥 Tủ Đồ Phụ Đa Trang Phục (Gọi bằng <code>@Tên:mã_đồ</code>)</strong>
              <button type="button" class="chub-btn" id="chub-btn-add-wardrobe" style="font-size:11px;padding:3px 8px;">
                ＋ Thêm Bộ Đồ
              </button>
            </div>
            <div id="chub-wardrobe-rows" class="chub-wardrobe-list"></div>
          </div>

          <div style="display:flex;gap:8px;margin-top:14px;">
            <button type="button" class="btn primary wide" id="chub-btn-save-char"
                    style="flex:1;background:linear-gradient(135deg,#10b981,#059669);color:#fff;font-weight:900;">
              💾 Lưu Nhân Vật Vào Kho
            </button>
          </div>
        </aside>
      </div>
    `;

    bindCharHubEvents();
    return true;
  }

  // ===========================================================================
  // 2. TẢI & ĐỒNG BỘ DỮ LIỆU KHO NHÂN VẬT
  // ===========================================================================
  function computeClientGroups(chars) {
    const map = new Map();
    (chars || []).forEach((c) => {
      const g = String((c && c.group) || "").trim();
      if (!g) return;
      const k = g.toLowerCase();
      if (!map.has(k)) map.set(k, { name: g, count: 0 });
      map.get(k).count += 1;
    });
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name, "vi"));
  }

  async function dataUrlToBlob(dataUrl) {
    const r = await fetch(dataUrl);
    return await r.blob();
  }

  async function uploadBlobToRefs(blob, preferredFilename) {
    const fd = new FormData();
    const fileObj = new File([blob], preferredFilename || "SHEET3V_ACTOR.png", {
      type: (blob && blob.type) || "image/png",
    });
    fd.append("file", fileObj);
    const res = await fetch("/api/uploads", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || data.error || "Không lưu được file ảnh tham chiếu.");
    }
    return data.ref || data.filename || "";
  }

  function makeSafeTag(raw) {
    const clean = String(raw || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[đĐ]/g, "D")
      .replace(/[^A-Za-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .toUpperCase();
    return clean || `CHAR_${Math.random().toString(36).slice(2, 7).toUpperCase()}`;
  }

  async function saveCharPayloadUniversal(payload) {
    try {
      const res = await hubApi("/api/hhd/char-hub/save", "POST", payload);
      return res;
    } catch (saveErr) {
      if (!/404|Not Found/i.test(String(saveErr.message || ""))) {
        throw saveErr;
      }
      hubState.legacyBackendMode = true;
      const existing = hubState.characters.find((x) => x.id === payload.id) || {};
      const wardrobesClean = [];
      for (const w of payload.wardrobes || existing.wardrobes || []) {
        if (!w || (!w.label && !w.clothing && !w.ref && !w.image_base64)) continue;
        let wRef = w.ref || "";
        if (w.image_base64) {
          const b = await dataUrlToBlob(w.image_base64);
          wRef = await uploadBlobToRefs(b, `WARDROBE_${makeSafeTag(payload.name || existing.name)}_${makeSafeTag(w.label || "OUTFIT")}.png`);
        }
        wardrobesClean.push({
          id: w.id || `w_${Date.now().toString(36)}`,
          label: w.label || "",
          clothing: w.clothing || "",
          ref: wRef,
        });
      }

      const bankPayload = {
        id: payload.id || "",
        name: payload.name || existing.name || "Nhân vật",
        tag: payload.tag || existing.tag || makeSafeTag(payload.name || existing.name),
        aliases: payload.aliases !== undefined ? payload.aliases : existing.aliases || [],
        clothing: payload.clothing !== undefined ? payload.clothing : existing.clothing || "",
        voice_note: payload.voice_note !== undefined ? payload.voice_note : existing.voice_note || "",
        ref: payload.remove_image ? "" : payload.ref || existing.ref || "",
      };
      if (payload.image_base64) {
        bankPayload.image_base64 = payload.image_base64;
        bankPayload.image_ext = payload.image_ext || ".png";
      }

      const fbRes = await hubApi("/api/hhd/character-bank", "POST", bankPayload);
      const savedChar = fbRes.character || {};
      const extraMeta = {
        group: payload.group !== undefined ? payload.group : existing.group || "",
        age_gender: payload.age_gender !== undefined ? payload.age_gender : existing.age_gender || "",
        wardrobes: wardrobesClean,
        active_wardrobe_id:
          payload.active_wardrobe_id !== undefined ? payload.active_wardrobe_id : existing.active_wardrobe_id || "",
        portrait_backup_ref:
          payload.portrait_backup_ref !== undefined
            ? payload.portrait_backup_ref
            : payload.image_base64 && savedChar.ref
            ? savedChar.ref
            : existing.portrait_backup_ref || savedChar.ref || "",
        sheet_3view_ref:
          payload.sheet_3view_ref !== undefined ? payload.sheet_3view_ref : existing.sheet_3view_ref || "",
        is_3view_sheet:
          payload.is_3view_sheet !== undefined
            ? Boolean(payload.is_3view_sheet)
            : Boolean(String(savedChar.ref || "").toUpperCase().startsWith("SHEET3V_") || String(savedChar.ref || "").toUpperCase().startsWith("SHEET5V_")),
      };
      if (savedChar.id) {
        patchCharOverlay(savedChar.id, extraMeta);
      }
      const mergedChars = mergeCharsWithOverlay(fbRes.characters || []);
      const mergedOne = mergedChars.find((x) => x.id === savedChar.id) || Object.assign({}, savedChar, extraMeta);
      return {
        ok: true,
        character: mergedOne,
        characters: mergedChars,
        groups: computeClientGroups(mergedChars),
      };
    }
  }

  async function flushOverlayToBackendOnce() {
    const map = readMetaOverlay();
    const ids = Object.keys(map);
    if (!ids.length) return;
    let changed = false;
    for (const cid of ids) {
      const base = hubState.characters.find((x) => x.id === cid);
      const ov = map[cid];
      if (!base || !ov) continue;
      try {
        await hubApi("/api/hhd/char-hub/save", "POST", Object.assign({}, base, ov, { id: cid }));
        delete map[cid];
        changed = true;
      } catch (_) {
        return;
      }
    }
    writeMetaOverlay(map);
    if (changed) {
      try {
        const fresh = await hubApi("/api/hhd/char-hub/list");
        applyHubResponse(fresh);
      } catch (_) {}
    }
  }

  async function loadCharHubData() {
    ensureCharHubScaffold();
    try {
      const res = await hubApi("/api/hhd/char-hub/list");
      hubState.legacyBackendMode = false;
      applyHubResponse(res);
      flushOverlayToBackendOnce();
    } catch (err) {
      // Fallback mượt mà nếu cửa sổ Python nền chưa khởi động lại (dùng API /api/hhd/character-bank sẵn có)
      hubState.legacyBackendMode = true;
      try {
        const [fbBank, fbCfg] = await Promise.all([
          hubApi("/api/hhd/character-bank"),
          hubApi("/api/hhd/char-auto-match/config").catch(() => ({})),
        ]);
        const chars = mergeCharsWithOverlay(Array.isArray(fbBank.characters) ? fbBank.characters : []);
        applyHubResponse({
          characters: chars,
          groups: computeClientGroups(chars),
          auto_match_config: fbCfg.config || {},
        });
      } catch (e2) {
        console.warn("[CharHub] load fallback error:", e2);
      }
    }
  }

  function applyHubResponse(res) {
    if (Array.isArray(res.characters)) {
      hubState.characters = hubState.legacyBackendMode ? mergeCharsWithOverlay(res.characters) : res.characters;
    }
    if (Array.isArray(res.groups)) {
      hubState.groups = res.groups;
    } else if (Array.isArray(res.characters)) {
      hubState.groups = computeClientGroups(hubState.characters);
    }
    if (res.auto_match_config) {
      hubState.autoMatchCfg = Object.assign(hubState.autoMatchCfg, res.auto_match_config);
    }
    if ("peer_info" in res) {
      hubState.peerInfo = res.peer_info;
    }

    // Cập nhật huy hiệu số lượng trên thanh menu trái
    const navBadge = $id("hhd-nav-char-badge");
    if (navBadge) {
      navBadge.textContent = String(hubState.characters.length);
    }

    // Cập nhật nút đồng bộ ổ H: ⇄ ổ I:
    const peerBtn = $id("chub-btn-sync-peer");
    if (peerBtn) {
      if (hubState.peerInfo) {
        peerBtn.classList.remove("hidden");
        peerBtn.textContent = `🔄 Đồng Bộ H: ⇄ I: (${hubState.peerInfo.count} NV)`;
        peerBtn.title = `Đồng bộ 2 chiều nhân vật & ảnh gốc với ${hubState.peerInfo.label}`;
      } else {
        peerBtn.classList.add("hidden");
      }
    }

    renderGroupPillsAndScope();
    renderCharCardsGrid();
    syncExternalCharacterConsumers();
    runLiveTesterPreview();
  }

  // Đồng bộ ngược sang các thanh chọn nhân vật của hhd_plus.js (Tạo video / Set / Single Chat / Style Bank)
  function syncExternalCharacterConsumers() {
    syncComposerScopeDropdowns();
    // Kích hoạt các thanh preview của hhd_plus.js cập nhật lại danh sách nhân vật mới
    ["video-prompts", "set-prompt", "film-prompts-input", "image-prompts"].forEach((tid) => {
      const el = $id(tid);
      if (el && el.value.trim()) {
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
  }

  // ===========================================================================
  // 3. RENDER THANH NHÓM PHIM & DANH SÁCH THẺ NHÂN VẬT
  // ===========================================================================
  function renderGroupPillsAndScope() {
    const pillsWrap = $id("chub-group-pills");
    const scopeSel = $id("chub-active-scope-select");
    const dataList = $id("chub-groups-datalist");
    if (!pillsWrap) return;

    const total = hubState.characters.length;
    const ungroupedCnt = hubState.characters.filter((c) => !String(c.group || "").trim()).length;

    const pills = [
      `<button type="button" class="chub-gpill ${hubState.filterGroup === "__ALL__" ? "active" : ""}" data-grp="__ALL__">
        Tất cả (${total})
      </button>`,
    ];
    if (ungroupedCnt > 0 || hubState.filterGroup === "__UNGROUPED__") {
      pills.push(
        `<button type="button" class="chub-gpill ${hubState.filterGroup === "__UNGROUPED__" ? "active" : ""}" data-grp="__UNGROUPED__">
          🌐 Chung / Chưa gán phim (${ungroupedCnt})
        </button>`
      );
    }
    hubState.groups.forEach((g) => {
      const isAct = hubState.filterGroup.toLowerCase() === g.name.toLowerCase();
      pills.push(
        `<button type="button" class="chub-gpill ${isAct ? "active" : ""}" data-grp="${escHtml(g.name)}">
          🎬 ${escHtml(g.name)} (${g.count})
        </button>`
      );
    });
    pillsWrap.innerHTML = pills.join("");

    pillsWrap.querySelectorAll(".chub-gpill").forEach((btn) => {
      btn.onclick = () => {
        hubState.filterGroup = btn.dataset.grp || "__ALL__";
        renderGroupPillsAndScope();
        renderCharCardsGrid();
      };
    });

    if (dataList) {
      dataList.innerHTML = hubState.groups.map((g) => `<option value="${escHtml(g.name)}">`).join("");
    }

    if (scopeSel) {
      const actGrp = hubState.autoMatchCfg.active_group || "";
      scopeSel.innerHTML =
        `<option value="">🌐 Tất cả nhân vật trong Kho (${total} NV)</option>` +
        hubState.groups
          .map(
            (g) =>
              `<option value="${escHtml(g.name)}" ${actGrp.toLowerCase() === g.name.toLowerCase() ? "selected" : ""}>🎬 Chỉ bộ phim: ${escHtml(g.name)} (${g.count} NV)</option>`
          )
          .join("");
    }
  }

  function getFilteredCharacters() {
    const q = hubState.searchQuery;
    return hubState.characters.filter((c) => {
      const grp = String(c.group || "").trim();
      if (hubState.filterGroup === "__UNGROUPED__" && grp) return false;
      if (
        hubState.filterGroup !== "__ALL__" &&
        hubState.filterGroup !== "__UNGROUPED__" &&
        grp.toLowerCase() !== hubState.filterGroup.toLowerCase()
      ) {
        return false;
      }
      if (!q) return true;
      const hay = [
        c.name,
        c.tag,
        c.group,
        c.age_gender,
        c.clothing,
        c.voice_note,
        ...(Array.isArray(c.aliases) ? c.aliases : []),
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }

  function syncBulkBar() {
    const bar = $id("chub-bulk-bar");
    const cnt = $id("chub-bulk-count");
    if (!bar || !cnt) return;
    const n = hubState.selectedIds.size;
    bar.classList.toggle("hidden", n === 0);
    cnt.textContent = `☑ Đã chọn ${n} nhân vật`;
  }

  function renderCharCardsGrid() {
    const grid = $id("chub-cards-grid");
    if (!grid) return;
    syncBulkBar();

    const list = getFilteredCharacters();
    if (!list.length) {
      grid.innerHTML = `
        <div class="card" style="grid-column:1/-1;text-align:center;padding:36px 20px;color:#94a3b8;">
          <div style="font-size:34px;margin-bottom:8px;">👥</div>
          <strong style="font-size:15px;color:#e2e8f0;">${
            hubState.characters.length === 0
              ? "Kho Nhân Vật đang trống."
              : "Không có nhân vật nào khớp bộ lọc hiện tại."
          }</strong>
          <p class="hint" style="margin-top:6px;">Hãy điền khung bên phải để thêm từng nhân vật, hoặc bấm <b>“📥 Thêm Hàng Loạt Từ Ảnh”</b> ở góc trên để tạo nhanh cả dàn diễn viên!</p>
        </div>
      `;
      return;
    }

    grid.innerHTML = list
      .map((c) => {
        const isEdit = hubState.editingId === c.id;
        const isSel = hubState.selectedIds.has(c.id);
        const is3v = Boolean(c.is_3view_sheet || String(c.ref || "").toUpperCase().startsWith("SHEET3V_") || String(c.ref || "").toUpperCase().startsWith("SHEET5V_"));
        const genJob = hubState.generatingJobs[c.id];
        const imgSrc = c.ref ? `/api/refs/${encodeURIComponent(c.ref)}` : "/static/actor_placeholder.svg?v=k94_v470";
        const aliases = Array.isArray(c.aliases) && c.aliases.length ? c.aliases.join(", ") : "";
        const wCount = Array.isArray(c.wardrobes) ? c.wardrobes.length : 0;

        return `
          <article class="chub-card ${isEdit ? "is-editing" : ""} ${is3v ? "is-3view" : ""}" data-cid="${escHtml(c.id)}">
            <div class="chub-card-photo" data-chub-act="edit" data-cid="${escHtml(c.id)}" title="Bấm để chỉnh sửa thông tin &amp; ảnh của ${escHtml(c.name)}">
              <label class="chub-card-select" onclick="event.stopPropagation()">
                <input type="checkbox" class="chub-sel-chk" data-cid="${escHtml(c.id)}" ${isSel ? "checked" : ""}>
              </label>
              ${is3v ? `<span class="chub-3view-badge" title="Bản Thiết Kế 5 Góc Điện Ảnh (Chính diện nửa người · Nửa mặt trái · Nửa mặt phải · Toàn thân chính diện · Toàn thân sau lưng)">✨ 5 GÓC</span>` : ""}
              <span class="chub-card-group-badge">${escHtml(c.group ? `🎬 ${c.group}` : "🌐 Dùng chung")}</span>
              <img src="${imgSrc}" loading="lazy" alt="${escHtml(c.name)}">
              <span class="chub-card-tag-pill">@${escHtml(c.tag)}</span>
              ${
                c.ref
                  ? `<button type="button" class="chub-zoom-btn" data-chub-act="zoom" data-cid="${escHtml(c.id)}" title="Phóng to xem ảnh nhân vật">🔍${wCount > 0 ? ` · 🧥+${wCount}` : ""}</button>`
                  : wCount > 0
                  ? `<span class="chub-card-wcount">🧥 +${wCount} bộ đồ</span>`
                  : ""
              }
            </div>

            <div class="chub-card-body">
              <h3 class="chub-card-name">${escHtml(c.name)}</h3>
              ${
                genJob
                  ? `<div class="chub-card-line" style="color:#fde047;font-weight:700;">⏳ Muse đang dựng ${genJob.variant === "wardrobe_tryon" ? "Thử Đồ AI" : "Bản 5 Góc"}...</div>`
                  : aliases
                  ? `<div class="chub-card-line aliases" title="${escHtml(aliases)}">🎯 Biệt danh: ${escHtml(aliases)}</div>`
                  : ""
              }
              ${c.age_gender ? `<div class="chub-card-line">🎂 ${escHtml(c.age_gender)}</div>` : ""}
              ${c.clothing ? `<div class="chub-card-line" title="${escHtml(c.clothing)}">👔 ${escHtml(c.clothing)}</div>` : `<div class="chub-card-line" style="opacity:0.55;">👔 Trang phục theo ảnh gốc</div>`}

              <div class="chub-card-actions">
                <button type="button" class="chub-btn edit" data-chub-act="edit" data-cid="${escHtml(c.id)}">
                  ✏️ Sửa
                </button>
                <button type="button" class="chub-btn gen3v" data-chub-act="gen3v" data-cid="${escHtml(c.id)}" ${genJob ? "disabled" : ""} title="Tự tạo Bản Thiết Kế 5 Góc Điện Ảnh (Cận mặt · Nghiêng 3/4 · Góc 90° · Toàn thân trước & sau lưng) từ ảnh bán thân gốc của nhân vật này">
                  ${genJob ? "⏳..." : is3v ? "🔄 5 Góc" : "✨ 5 Góc"}
                </button>
                <button type="button" class="chub-btn" data-chub-act="dup" data-cid="${escHtml(c.id)}" title="Nhân bản nhanh nhân vật này">
                  📋
                </button>
                <button type="button" class="chub-btn del" data-chub-act="del" data-cid="${escHtml(c.id)}" title="Xóa nhân vật">
                  🗑
                </button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // ===========================================================================
  // 4. HỒ SƠ THÊM MỚI / CHỈNH SỬA NHÂN VẬT & TỦ ĐỒ ĐA TRANG PHỤC
  // ===========================================================================
  function resetInspectorToCreate() {
    hubState.editingId = "";
    hubState.stagedB64 = "";
    hubState.stagedExt = ".png";
    hubState.removeCurrentImage = false;
    hubState.wardrobeRows = [];
    hubState.activeWardrobeId = "";

    const insp = $id("chub-inspector");
    if (insp) insp.classList.remove("editing-mode");
    if ($id("chub-form-badge")) {
      $id("chub-form-badge").textContent = "TẠO MỚI";
      $id("chub-form-badge").style.background = "#0284c7";
    }
    if ($id("chub-form-title")) $id("chub-form-title").textContent = "✨ Thêm Nhân Vật Mới";
    if ($id("chub-btn-cancel-edit")) $id("chub-btn-cancel-edit").classList.add("hidden");
    if ($id("chub-btn-save-char")) $id("chub-btn-save-char").textContent = "💾 Lưu Nhân Vật Mới Vào Kho";

    if ($id("chub-form-avatar-img")) {
      $id("chub-form-avatar-img").src = "/static/actor_placeholder.svg?v=k94_v470";
      $id("chub-form-avatar-img").classList.remove("is-3view");
    }
    if ($id("chub-avatar-dropzone")) $id("chub-avatar-dropzone").classList.remove("has-3view");
    if ($id("chub-ref-mode-bar")) $id("chub-ref-mode-bar").classList.add("hidden");
    if ($id("chub-gen-live-banner")) $id("chub-gen-live-banner").classList.add("hidden");
    if ($id("chub-btn-gen-3view")) $id("chub-btn-gen-3view").textContent = "✨ Tự Tạo Ảnh 5 Góc Điện Ảnh";
    if ($id("chub-f-name")) $id("chub-f-name").value = "";
    if ($id("chub-f-tag")) $id("chub-f-tag").value = "";
    if ($id("chub-f-group")) {
      $id("chub-f-group").value =
        hubState.filterGroup !== "__ALL__" && hubState.filterGroup !== "__UNGROUPED__" ? hubState.filterGroup : "";
    }
    if ($id("chub-f-aliases")) $id("chub-f-aliases").value = "";
    if ($id("chub-f-age")) $id("chub-f-age").value = "";
    if ($id("chub-f-voice")) $id("chub-f-voice").value = "";
    if ($id("chub-f-clothing")) $id("chub-f-clothing").value = "";
    if ($id("chub-f-style")) $id("chub-f-style").value = "auto";
    if ($id("chub-form-file")) $id("chub-form-file").value = "";

    renderWardrobeEditorRows();
    renderCharCardsGrid();
  }

  function startEditCharacter(cid) {
    const c = hubState.characters.find((x) => x.id === cid);
    if (!c) return;

    hubState.editingId = c.id;
    hubState.stagedB64 = "";
    hubState.stagedExt = ".png";
    hubState.removeCurrentImage = false;
    hubState.wardrobeRows = Array.isArray(c.wardrobes)
      ? c.wardrobes.map((w) => ({
          id: w.id || "",
          label: w.label || "",
          clothing: w.clothing || "",
          ref: w.ref || "",
          image_base64: "",
          image_ext: ".png",
        }))
      : [];
    hubState.activeWardrobeId = c.active_wardrobe_id || "";

    const insp = $id("chub-inspector");
    if (insp) insp.classList.add("editing-mode");
    if ($id("chub-form-badge")) {
      $id("chub-form-badge").textContent = "CHỈNH SỬA";
      $id("chub-form-badge").style.background = "#d97706";
    }
    if ($id("chub-form-title")) $id("chub-form-title").textContent = `✏️ Sửa: ${c.name}`;
    if ($id("chub-btn-cancel-edit")) $id("chub-btn-cancel-edit").classList.remove("hidden");
    if ($id("chub-btn-save-char")) $id("chub-btn-save-char").textContent = `💾 Lưu Cập Nhật "${c.name}"`;

    if ($id("chub-form-avatar-img")) {
      $id("chub-form-avatar-img").src = c.ref ? `/api/refs/${encodeURIComponent(c.ref)}` : "/static/actor_placeholder.svg?v=k94_v470";
    }
    if ($id("chub-f-name")) $id("chub-f-name").value = c.name || "";
    if ($id("chub-f-tag")) $id("chub-f-tag").value = c.tag || "";
    if ($id("chub-f-group")) $id("chub-f-group").value = c.group || "";
    if ($id("chub-f-aliases")) $id("chub-f-aliases").value = Array.isArray(c.aliases) ? c.aliases.join(", ") : "";
    if ($id("chub-f-age")) $id("chub-f-age").value = c.age_gender || "";
    if ($id("chub-f-voice")) $id("chub-f-voice").value = c.voice_note || "";
    if ($id("chub-f-clothing")) $id("chub-f-clothing").value = c.clothing || "";
    if ($id("chub-f-style")) $id("chub-f-style").value = c.style_preset || "auto";

    syncInspector3ViewControls(c);
    renderWardrobeEditorRows();
    renderCharCardsGrid();
  }

  function formatPhaseLabel(ph) {
    switch (String(ph || "").toLowerCase()) {
      case "queued": return "Đang xếp hàng gửi Muse...";
      case "opening_chat": return "Đang mở phòng vẽ Muse...";
      case "uploading_refs": return "Đang gắn ảnh bán thân gốc khóa mặt...";
      case "sending_prompt": return "Đang gửi lệnh thiết kế 3 góc...";
      case "generating": return "Muse AI đang vẽ 3 góc (Chính diện · 3/4 · Toàn thân)...";
      default: return "Muse AI đang xử lý...";
    }
  }

  function syncInspector3ViewControls(charObj) {
    const c = charObj || hubState.characters.find((x) => x.id === hubState.editingId) || null;
    const imgEl = $id("chub-form-avatar-img");
    const dropEl = $id("chub-avatar-dropzone");
    const modeBar = $id("chub-ref-mode-bar");
    const btn3vMode = $id("chub-mode-3view");
    const btnPortMode = $id("chub-mode-portrait");
    const genBtn = $id("chub-btn-gen-3view");
    const liveBanner = $id("chub-gen-live-banner");

    const is3v = Boolean(
      c && !hubState.stagedB64 && (c.is_3view_sheet || String(c.ref || "").toUpperCase().startsWith("SHEET3V_") || String(c.ref || "").toUpperCase().startsWith("SHEET5V_"))
    );
    if (imgEl) imgEl.classList.toggle("is-3view", is3v);
    if (dropEl) dropEl.classList.toggle("has-3view", is3v);

    const hasBothModes = Boolean(c && c.sheet_3view_ref && c.portrait_backup_ref && !hubState.stagedB64);
    if (modeBar) {
      modeBar.classList.toggle("hidden", !hasBothModes);
      if (btn3vMode) btn3vMode.classList.toggle("active", is3v);
      if (btnPortMode) btnPortMode.classList.toggle("active", !is3v);
    }

    const activeJob = c ? hubState.generatingJobs[c.id] : null;
    if (genBtn) {
      genBtn.disabled = Boolean(activeJob);
      genBtn.textContent = activeJob
        ? "⏳ Đang dựng 5 Góc..."
        : is3v
        ? "🔄 Tạo Lại Bản 5 Góc"
        : "✨ Tự Tạo Ảnh 5 Góc Điện Ảnh";
    }
    if (liveBanner) {
      if (activeJob) {
        const sec = Math.max(1, Math.round((Date.now() - activeJob.startedAt) / 1000));
        liveBanner.classList.remove("hidden");
        liveBanner.innerHTML = `⏳ <b>${
          activeJob.variant === "wardrobe_tryon" ? "Đang Mặc Thử Trang Phục AI" : "Đang Dựng Bản Thiết Kế 5 Góc Điện Ảnh"
        }</b> (${sec}s): ${escHtml(formatPhaseLabel(activeJob.phase))} — <i>Xong sẽ tự gắn ảnh mới vào nhân vật!</i>`;
      } else {
        liveBanner.classList.add("hidden");
      }
    }
  }

  function openCharZoomPreview(imgSrc, titleTxt) {
    if (!imgSrc || imgSrc.includes("actor_placeholder")) return;
    const dlg = $id("preview-dialog");
    if (!dlg) {
      window.open(imgSrc, "_blank");
      return;
    }
    if ($id("preview-title")) $id("preview-title").textContent = titleTxt || "Xem Ảnh Nhân Vật";
    if ($id("preview-media")) {
      $id("preview-media").innerHTML = `<img src="${imgSrc}" alt="" style="max-height:76vh;max-width:100%;border-radius:10px;display:block;margin:0 auto;background:#070b12;">`;
    }
    if ($id("preview-prompt")) $id("preview-prompt").textContent = "";
    if ($id("preview-download")) {
      const dl = $id("preview-download");
      dl.href = imgSrc;
      dl.setAttribute("download", "Anh_Nhan_Vat_K94.png");
      delete dl.dataset.downloadTask;
      delete dl.dataset.downloadLibrary;
      dl.onclick = async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        try {
          const r = await fetch(imgSrc);
          const b = await r.blob();
          const u = URL.createObjectURL(b);
          const a = document.createElement("a");
          a.href = u;
          a.download = `${makeSafeTag(titleTxt || "Nhan_Vat")}.png`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(u), 30000);
          toastMsg("✅ Đã tải ảnh nhân vật về máy!");
        } catch (e) {
          toastMsg(`❌ ${e.message}`, true);
        }
      };
    }
    if (!dlg.open) dlg.showModal();
  }

  async function switchRefMode(mode) {
    if (!hubState.editingId) return;
    try {
      let res;
      try {
        res = await hubApi("/api/hhd/char-hub/switch-ref-mode", "POST", {
          id: hubState.editingId,
          mode: mode,
        });
      } catch (e1) {
        if (!/404|Not Found/i.test(String(e1.message || ""))) throw e1;
        const c = hubState.characters.find((x) => x.id === hubState.editingId);
        if (!c) throw new Error("Không tìm thấy nhân vật.");
        const targetRef = mode === "3view" ? c.sheet_3view_ref : c.portrait_backup_ref;
        if (!targetRef) throw new Error("Chưa có ảnh dự phòng tương ứng để chuyển chế độ.");
        res = await saveCharPayloadUniversal(
          Object.assign({}, c, {
            id: c.id,
            ref: targetRef,
            is_3view_sheet: mode === "3view",
          })
        );
      }
      applyHubResponse(res);
      if (res.character) startEditCharacter(res.character.id);
      toastMsg(
        mode === "3view"
          ? "✨ Đã chuyển sang dùng Bản Thiết Kế 5 Góc Điện Ảnh Chuẩn Phim Trường!"
          : "👤 Đã chuyển về dùng Ảnh Bán Thân Gốc ban đầu!"
      );
    } catch (err) {
      toastMsg(`❌ ${err.message}`, true);
    }
  }

  function getStylePromptClause(stylePreset) {
    const s = String(stylePreset || "auto").trim().toLowerCase();
    if (s === "2d_chibi" || s === "chibi" || s === "anime_chibi" || s === "hoat_hinh_2d") {
      return (
        "MANDATORY ART STYLE: 100% 2D Cute Chibi Anime Vector Illustration. " +
        "Clean crisp dark ink outlines, large expressive round anime eyes, cute chibi 1:2 head-to-body proportions, " +
        "soft flat cel-shading, kawaii 2D digital drawing on a pure solid white background. "
      );
    }
    if (s === "blindbox" || s === "3d_chibi" || s === "chibi_blindbox") {
      return (
        "MANDATORY ART STYLE: 100% 3D Chibi Blindbox Collectible Toy Figure (Pop Mart style). " +
        "Cute stylized chibi proportions, smooth matte vinyl PVC toy texture, soft toy showcase lighting, adorable designer vinyl figurine on a clean solid light background. "
      );
    }
    if (s === "claymation" || s === "clay" || s === "dat_set") {
      return (
        "MANDATORY ART STYLE: 100% Handcrafted Claymation Plasticine Stop-Motion Animation Style. " +
        "Tactile sculpted modeling clay textures, subtle handmade clay surface, stop-motion miniature character on a clean solid light background. "
      );
    }
    if (s === "anime_retro" || s === "retro_90s" || s === "anime_90s") {
      return (
        "MANDATORY ART STYLE: 100% Classic 1990s Retro 2D Cel Anime Illustration. " +
        "Nostalgic hand-drawn cel animation linework, vintage 90s anime color palette, classic 2D anime character model sheet on a pure solid white background. "
      );
    }
    if (s === "sand_art" || s === "tranh_cat") {
      return (
        "MANDATORY ART STYLE: 100% Glowing Sand Animation Art. " +
        "Delicate sand grains and particles on backlit illuminated glass table, warm glowing golden backlight, artistic sand silhouette and textures. "
      );
    }
    if (s === "3d_animation" || s === "pixar" || s === "disney" || s === "hoat_hinh_3d") {
      return (
        "MANDATORY ART STYLE: 100% 3D Stylized Animated Feature Film Style (Pixar / Disney 3D Animation). " +
        "Stylized 3D animated character design, soft stylized lighting, expressive cartoon proportions on a clean solid light background. "
      );
    }
    if (s === "realistic" || s === "photorealistic" || s === "nguoi_that") {
      return (
        "MANDATORY ART STYLE: Live-Action Cinematic Studio Photography. " +
        "Ultra-sharp 85mm portrait photography, natural human skin texture, soft studio lighting on a clean neutral gray studio background. "
      );
    }
    // "auto" fallback - strictly positive-only, ZERO photographic/realistic/studio/skin keywords
    return (
      "MANDATORY ART STYLE LOCK: Replicate the EXACT visual medium, rendering technique, linework, shading, " +
      "color palette, and proportions of Attachment #1 with 100% fidelity on a clean solid plain background matching Attachment #1. "
    );
  }

  function buildClient3ViewPrompt(srcFaceRef, ageDesc, clothDesc, genVariant, stylePreset = "auto") {
    const cleanAge = String(ageDesc || "").trim();
    const cleanCloth = String(clothDesc || "").trim();
    const s = String(stylePreset || "auto").trim().toLowerCase();
    const isRealistic = s === "realistic" || s === "photorealistic" || s === "nguoi_that";
    const styleClause = getStylePromptClause(s);

    if (genVariant === "wardrobe_tryon") {
      const bgPhrase = isRealistic
        ? "Waist-up to three-quarter body studio portrait in the EXACT SAME art style and medium, calm natural expression, clean solid plain neutral studio background, sharp focus, no color cast, no text, no watermark."
        : "Waist-up to three-quarter body character illustration in the EXACT SAME visual medium and art style as Attachment #1, matching facial expression, clean solid plain background matching Attachment #1, crisp lines, no text, no watermark.";
      return (
        `CHARACTER REFERENCES: Attachment #1 (${srcFaceRef}) = Master Character Reference. ` +
        styleClause +
        `IDENTITY & ANATOMY LOCK: Preserve 100% of the exact identity, facial expression, eyes, hair color and hairstyle, ` +
        `and all distinctive traits from Attachment #1 (${srcFaceRef}). ` +
        (cleanAge ? `Character traits: ${cleanAge}. ` : "") +
        `VIRTUAL WARDROBE FITTING: Dress this exact same character in the following outfit: ${cleanCloth}. ` +
        bgPhrase
      );
    }
    const outfitInstr = cleanCloth
      ? `wearing the exact same upper-body clothing shown in Attachment #1 (${cleanCloth}), completed naturally down to matching lower garment and footwear in the exact same style`
      : `wearing the exact same clothing shown in Attachment #1, completed naturally and cohesively from waist down to matching lower garment and footwear in the exact same style`;
    const isAuto = s === "" || s === "auto";
    const layoutBg = isRealistic
      ? "arranged in a clean studio turnaround layout on a solid, clean, neutral gray studio background"
      : isAuto
      ? "arranged in a clean studio turnaround layout on a solid plain background matching Attachment #1"
      : "arranged in a clean character turnaround model sheet layout on a pure solid plain background matching Attachment #1";
    const exprClause = isRealistic
      ? "with a calm natural expression"
      : isAuto
      ? "with the exact same expression as Attachment #1"
      : "with the exact same lively facial expression and charm as Attachment #1";
    const p2Face = isRealistic
      ? "cheek, jawline, and left ear"
      : isAuto
      ? "cheek, jawline, and left ear/accessory"
      : "side of face, eye, and left ear/accessory";
    const p3Face = isRealistic
      ? "opposite profile, hair silhouette, and right ear"
      : isAuto
      ? "opposite profile, hair silhouette, and right ear/accessory"
      : "opposite side, hair silhouette, and right ear/accessory";
    const p5Back = isRealistic
      ? "rear hairstyle, back of upper and lower outfit, and shoes"
      : "rear hairstyle, rear outfit silhouette, and footwear";
    const anatomyLock = isRealistic
      ? `IDENTITY & ANATOMY LOCK: Strictly preserve 100% of the exact real human identity, gender, age, ethnicity, facial features, skin tone, natural eyes, ` +
        `hair color and hairstyle, natural realistic human body proportions, and any real-world accessories of the exact person in Attachment #1 (${srcFaceRef}) — NEVER alter their gender, ethnicity, or face. `
      : isAuto
      ? `IDENTITY & ANATOMY LOCK: Preserve 100% of the exact identity, facial features, eyes, hair color and hairstyle, ` +
        `accessories, and exact body proportions of Attachment #1 (${srcFaceRef}) in the exact same visual medium as Attachment #1. `
      : `IDENTITY & ANATOMY LOCK: Preserve 100% of the exact character identity, facial features, eyes, hair color and hairstyle, ` +
        `head accessories, jewellery, exact body proportions, and all distinctive traits from Attachment #1 (${srcFaceRef}). `;
    const sheetLabel = isRealistic
      ? "5-View Live-Action Photographic Turnaround Sheet (16:9 widescreen layout)"
      : "5-View Character Turnaround Sheet (16:9 widescreen layout)";
    const closing = isRealistic
      ? "All 5 views must be 100% consistent live-action studio photographs of the exact same real person in Attachment #1. Photorealistic 85mm portrait photography, natural human skin texture, clean studio presentation, no text labels, no watermark, no split divider borders."
      : isAuto
      ? "All 5 views must be 100% consistent with each other in the EXACT SAME visual medium and rendering style as Attachment #1. Clean presentation, no text labels, no watermark, no split divider borders."
      : "All 5 views must be 100% consistent with each other in the EXACT SAME visual medium and art style as Attachment #1. Clean character design sheet, no text labels, no watermark, no split divider borders.";

    return (
      `CHARACTER REFERENCES: Attachment #1 (${srcFaceRef}) = Master Character Reference. ` +
      styleClause +
      anatomyLock +
      (cleanAge ? `Character traits: ${cleanAge}. ` : "") +
      `Create a ${sheetLabel} showing ONLY this ONE exact ${isRealistic ? "person" : "character"} ${outfitInstr}, ` +
      `${layoutBg}: ` +
      `[PANEL 1 - Large Left]: Front-facing half-body (waist-up) view facing forward ${exprClause}, showcasing facial features, eyes, hairstyle, accessories, and upper outfit in the exact same medium; ` +
      `[PANEL 2 - Top Center]: 45-degree left three-quarter angle view showing ${p2Face} in the exact same medium; ` +
      `[PANEL 3 - Top Right]: 45-degree right three-quarter angle view showing ${p3Face} in the exact same medium; ` +
      `[PANEL 4 - Bottom Center]: Full-body standing front view from head to toe showing complete proportions, outfit, and footwear in the exact same medium; ` +
      `[PANEL 5 - Bottom Right]: Full-body standing back view seen directly from behind from head to toe showing ${p5Back} in the exact same medium. ` +
      closing
    );
  }

  async function startClientBridgeCharGen(payload, genVariant) {
    // 1. Kiểm tra tài khoản Muse hợp lệ qua /api/state
    const appState = await hubApi("/api/state");
    const accounts = Array.isArray(appState.accounts) ? appState.accounts : [];
    const liveAccs = accounts.filter(
      (a) =>
        a &&
        a.enabled &&
        !["expired", "unauthorized", "logged_out"].includes(String(a.auth_status || "").toLowerCase())
    );
    if (!liveAccs.length) {
      throw new Error(
        "Hiện chưa có Tài khoản Muse nào đang Bật / Đăng nhập hợp lệ! Anh hãy mở tab Tài khoản bật ít nhất 1 tài khoản Muse nhé."
      );
    }

    // 2. Nếu nhân vật chưa lưu hoặc vừa chọn ảnh mới trên form -> lưu ngay để có ref trong kho
    let cid = payload.id || "";
    if (!cid || payload.image_base64) {
      if (!cid && !payload.image_base64) {
        throw new Error("Hãy chọn 1 ảnh bán thân rõ mặt trước khi bấm Tự Tạo Ảnh 3 Góc!");
      }
      const savedRes = await saveCharPayloadUniversal(payload);
      applyHubResponse(savedRes);
      cid = (savedRes.character && savedRes.character.id) || cid;
    }

    const ch = hubState.characters.find((x) => x.id === cid);
    if (!ch) {
      throw new Error("Không tìm thấy hồ sơ nhân vật để tạo ảnh.");
    }

    const curRef = String(ch.ref || "").trim();
    const srcFaceRef =
      String(ch.portrait_backup_ref || "").trim() ||
      (!curRef.toUpperCase().startsWith("SHEET3V_") && !curRef.toUpperCase().startsWith("SHEET5V_") ? curRef : "") ||
      curRef;

    if (!srcFaceRef) {
      throw new Error(`Nhân vật "${ch.name}" chưa có ảnh bán thân gốc! Hãy bấm "📷 Chọn / Đổi Ảnh" tải lên 1 ảnh trước.`);
    }

    const clothDesc =
      genVariant === "wardrobe_tryon"
        ? String(payload.outfit_override || "").trim()
        : String(payload.clothing !== undefined ? payload.clothing : ch.clothing || "").trim();
    const ageDesc = String(payload.age_gender !== undefined ? payload.age_gender : ch.age_gender || "").trim();

    if (genVariant === "wardrobe_tryon" && !clothDesc) {
      throw new Error("Hãy nhập mô tả bộ trang phục cần thử trước khi bấm ✨ Thử Đồ AI!");
    }

    const ratio = genVariant === "wardrobe_tryon" ? "9:16" : "16:9";
    const prompt = buildClient3ViewPrompt(srcFaceRef, ageDesc, clothDesc, genVariant, payload.style_preset || ch.style_preset || "auto");

    // 3. Đẩy tác vụ tạo ảnh sang hàng đợi Muse chuẩn (/api/batches) & tự khởi chạy (/api/start)
    const batchRes = await hubApi("/api/batches", "POST", {
      kind: "image",
      duration: 5,
      ratio: ratio,
      threads_per_account: 1,
      timeout_minutes: 30,
      prompts: [{ prompt: prompt, refs: [srcFaceRef] }],
      chain: false,
      chain_mode: "none",
    });

    const batchId = batchRes.batch_id || "";
    if (!batchId) {
      throw new Error("Không khởi tạo được tiến trình tạo ảnh trên hàng đợi Muse.");
    }

    try {
      await hubApi("/api/start", "POST", { scope: "all", retry_only: false, threads_per_account: 1 });
    } catch (_) {
      try {
        await hubApi("/api/start", "POST", { scope: "image", threads_per_account: 1 });
      } catch (_2) {}
    }

    return {
      mode: "client_batch",
      charId: cid,
      batchId: batchId,
      origPortraitRef: srcFaceRef,
      wardrobeId: payload.wardrobe_id || "",
    };
  }

  async function triggerCharGenOnMuse(targetCharId, genVariant = "turnaround_3view", wardrobeIdx = -1) {
    let cid = targetCharId || hubState.editingId || "";
    const isFromInspector = !targetCharId || targetCharId === hubState.editingId;

    const payload = {
      id: cid,
      gen_variant: genVariant,
    };

    if (isFromInspector) {
      const fName = ($id("chub-f-name") && $id("chub-f-name").value.trim()) || "";
      if (!cid && !fName) {
        toastMsg("Hãy nhập Tên nhân vật và chọn 1 ảnh bán thân trước khi bấm Tự Tạo Ảnh 3 Góc!", true);
        if ($id("chub-f-name")) $id("chub-f-name").focus();
        return;
      }
      if (fName) payload.name = fName;
      payload.tag = ($id("chub-f-tag") && $id("chub-f-tag").value.trim()) || "";
      payload.group = ($id("chub-f-group") && $id("chub-f-group").value.trim()) || "";
      payload.aliases = ($id("chub-f-aliases") && $id("chub-f-aliases").value.trim()) || "";
      payload.age_gender = ($id("chub-f-age") && $id("chub-f-age").value.trim()) || "";
      payload.clothing = ($id("chub-f-clothing") && $id("chub-f-clothing").value.trim()) || "";
      payload.voice_note = ($id("chub-f-voice") && $id("chub-f-voice").value.trim()) || "";
      payload.style_preset = ($id("chub-f-style") && $id("chub-f-style").value.trim()) || "auto";
      if (hubState.stagedB64) {
        payload.image_base64 = hubState.stagedB64;
        payload.image_ext = hubState.stagedExt;
      }
    }

    if (genVariant === "wardrobe_tryon" && wardrobeIdx >= 0 && hubState.wardrobeRows[wardrobeIdx]) {
      const wRow = hubState.wardrobeRows[wardrobeIdx];
      if (!String(wRow.clothing || "").trim()) {
        toastMsg("Hãy nhập mô tả bộ trang phục cần thử ở ô bên cạnh trước khi bấm ✨ Thử Đồ AI!", true);
        return;
      }
      if (!wRow.id) wRow.id = `w_${Date.now().toString(36)}`;
      await handleSaveCharacter();
      cid = hubState.editingId;
      payload.id = cid;
      payload.wardrobe_id = wRow.id;
      payload.outfit_override = wRow.clothing;
    }

    const genBtnEl = $id("chub-btn-gen-3view");
    const prevBtnTxt = genBtnEl ? genBtnEl.textContent : "";
    if (isFromInspector && genBtnEl) {
      genBtnEl.disabled = true;
      genBtnEl.textContent = "⏳ Đang gửi lệnh lên Muse...";
    }

    try {
      let finalCid = cid;
      let jobEntry = null;

      try {
        const res = await hubApi("/api/hhd/char-hub/generate-3view", "POST", payload);
        finalCid = res.char_id || cid;
        if (res.characters) applyHubResponse(res);
        jobEntry = {
          mode: "watcher",
          watchId: res.watch_id,
          endpointBase: "/api/hhd/char-hub/gen-status/",
          variant: genVariant,
          phase: "queued",
          startedAt: Date.now(),
        };
      } catch (e1) {
        if (!/404|Not Found/i.test(String(e1.message || ""))) {
          throw e1;
        }
        // Thử endpoint studio sẵn có trên bản Phim Trường; nếu vẫn 404 (chưa restart Python) -> chạy thẳng qua Hàng đợi Muse gốc!
        let studioOk = false;
        if (cid && !payload.image_base64) {
          try {
            const stRes = await hubApi("/api/hhd/studio/generate-ref-on-muse", "POST", {
              target_type: "character",
              target_id: cid,
              gen_variant: genVariant,
              wardrobe_id: payload.wardrobe_id || "",
            });
            finalCid = stRes.char_id || cid;
            jobEntry = {
              mode: "watcher",
              watchId: stRes.watch_id,
              endpointBase: "/api/hhd/studio/gen-status/",
              variant: genVariant,
              phase: "queued",
              startedAt: Date.now(),
            };
            studioOk = true;
          } catch (eStudio) {
            if (!/404|Not Found/i.test(String(eStudio.message || ""))) {
              throw eStudio;
            }
          }
        }
        if (!studioOk) {
          const bridge = await startClientBridgeCharGen(payload, genVariant);
          finalCid = bridge.charId;
          jobEntry = {
            mode: "client_batch",
            batchId: bridge.batchId,
            origPortraitRef: bridge.origPortraitRef,
            wardrobeId: bridge.wardrobeId,
            variant: genVariant,
            phase: "queued",
            startedAt: Date.now(),
            failSince: 0,
          };
        }
      }

      if (!hubState.editingId && finalCid && isFromInspector) {
        hubState.editingId = finalCid;
      }
      hubState.stagedB64 = "";
      hubState.generatingJobs[finalCid] = jobEntry;

      if (hubState.editingId === finalCid) {
        const latestObj = hubState.characters.find((x) => x.id === finalCid);
        if (latestObj) startEditCharacter(finalCid);
      } else {
        renderCharCardsGrid();
      }

      ensureGenPollLoop();
      toastMsg(
        genVariant === "wardrobe_tryon"
          ? "👔 Đã gửi lệnh Mặc Thử Trang Phục AI sang Muse! Vui lòng chờ ~20–35s..."
          : "✨ Đã gửi ảnh bán thân sang Muse để tự dựng Bản Thiết Kế 5 Góc Điện Ảnh (Cận mặt · Nghiêng 3/4 · Góc 90° · Toàn thân trước & sau lưng)!"
      );
      if (typeof window.refresh === "function") {
        try { window.refresh(); } catch (_) {}
      }
    } catch (err) {
      if (isFromInspector && genBtnEl) {
        genBtnEl.disabled = false;
        genBtnEl.textContent = prevBtnTxt || "✨ Tự Tạo Ảnh 5 Góc Điện Ảnh";
      }
      toastMsg(`❌ Không thể tạo ảnh 5 góc: ${err.message}`, true);
    }
  }

  async function finalizeClientBatchResult(cid, job, taskObj) {
    const fileRes = await fetch(`/api/files/${encodeURIComponent(taskObj.id)}`);
    if (!fileRes.ok) {
      throw new Error("Không đọc được file ảnh kết quả từ Muse.");
    }
    const blob = await fileRes.blob();
    const ch = hubState.characters.find((x) => x.id === cid);
    if (!ch) return;

    const slugTag = makeSafeTag(ch.tag || ch.name || "ACTOR");
    const prefix = job.variant === "wardrobe_tryon" ? "TRYON" : "SHEET5V";
    const uploadedRef = await uploadBlobToRefs(blob, `${prefix}_${slugTag}.png`);

    if (job.variant === "wardrobe_tryon" && job.wardrobeId) {
      const updatedWardrobes = (ch.wardrobes || []).map((w) =>
        w.id === job.wardrobeId ? Object.assign({}, w, { ref: uploadedRef }) : w
      );
      const saved = await saveCharPayloadUniversal(
        Object.assign({}, ch, {
          id: cid,
          wardrobes: updatedWardrobes,
          active_wardrobe_id: job.wardrobeId,
        })
      );
      applyHubResponse(saved);
    } else {
      const origBkp =
        job.origPortraitRef ||
        ch.portrait_backup_ref ||
        (!String(ch.ref || "").toUpperCase().startsWith("SHEET3V_") && !String(ch.ref || "").toUpperCase().startsWith("SHEET5V_") ? ch.ref : "");
      const saved = await saveCharPayloadUniversal(
        Object.assign({}, ch, {
          id: cid,
          ref: uploadedRef,
          sheet_3view_ref: uploadedRef,
          portrait_backup_ref: origBkp,
          is_3view_sheet: true,
        })
      );
      applyHubResponse(saved);
    }
  }

  function ensureGenPollLoop() {
    if (hubState.pollTimer) return;
    hubState.pollTimer = setInterval(async () => {
      const entries = Object.entries(hubState.generatingJobs);
      if (!entries.length) {
        clearInterval(hubState.pollTimer);
        hubState.pollTimer = null;
        return;
      }

      let cachedAppState = null;
      for (const [cid, job] of entries) {
        try {
          if (job.mode === "client_batch") {
            if (!cachedAppState) {
              cachedAppState = await hubApi("/api/state");
            }
            const t = (cachedAppState.tasks || []).find((x) => x.batch_id === job.batchId);
            if (!t) continue;
            job.phase = t.phase || t.status || "generating";
            if (t.status === "done") {
              delete hubState.generatingJobs[cid];
              await finalizeClientBatchResult(cid, job, t);
              await loadCharHubData();
              if (hubState.editingId === cid) {
                startEditCharacter(cid);
              }
              if (job.autoSyncQueueOnDone) {
                await syncQueuedTasksWithCharBank(true);
              } else {
                toastMsg(
                  job.variant === "wardrobe_tryon"
                    ? "✅ Đã tạo xong ảnh Mặc Thử Trang Phục mới & gắn vào Tủ Đồ!"
                    : "🏆 Đã dựng xong Bản Thiết Kế 5 Góc Điện Ảnh Chuẩn Phim Trường & tự động gắn vào nhân vật!"
                );
              }
            } else if (t.status === "cancelled") {
              delete hubState.generatingJobs[cid];
              renderCharCardsGrid();
              syncInspector3ViewControls();
              toastMsg("❌ Tác vụ tạo ảnh 3 góc đã bị hủy.", true);
            } else if (t.status === "failed" || t.status === "needs_review") {
              if (!job.failSince) {
                job.failSince = Date.now();
              } else if (Date.now() - job.failSince > 8500) {
                delete hubState.generatingJobs[cid];
                renderCharCardsGrid();
                syncInspector3ViewControls();
                toastMsg(`❌ Tạo ảnh thất bại: ${t.error || "Muse chưa trả về ảnh"}`, true);
              }
            } else {
              job.failSince = 0;
              if (hubState.editingId === cid) syncInspector3ViewControls();
            }
            continue;
          }

          const st = await hubApi(`${job.endpointBase}${encodeURIComponent(job.watchId)}`);
          job.phase = st.phase || st.status || "running";
          if (st.status === "done") {
            delete hubState.generatingJobs[cid];
            await loadCharHubData();
            if (hubState.editingId === cid) {
              startEditCharacter(cid);
            }
            toastMsg(
              job.variant === "wardrobe_tryon"
                ? "✅ Đã tạo xong ảnh Mặc Thử Trang Phục mới & gắn vào Tủ Đồ!"
                : "🏆 Đã dựng xong Bản Thiết Kế 5 Góc Điện Ảnh Chuẩn Phim Trường & tự động gắn vào nhân vật!"
            );
          } else if (st.status === "failed") {
            delete hubState.generatingJobs[cid];
            renderCharCardsGrid();
            syncInspector3ViewControls();
            toastMsg(`❌ Tạo ảnh thất bại: ${st.error || "Muse không trả về ảnh"}`, true);
          } else {
            if (hubState.editingId === cid) syncInspector3ViewControls();
          }
        } catch (pollErr) {
          console.warn("[CharHub] poll warning:", pollErr);
        }
      }
    }, 2200);
  }

  function renderWardrobeEditorRows() {
    const wrap = $id("chub-wardrobe-rows");
    if (!wrap) return;
    if (!hubState.wardrobeRows.length) {
      wrap.innerHTML = `<small class="hint" style="margin:4px 0 0 0;">Chưa có bộ đồ phụ. Bấm <b>“＋ Thêm Bộ Đồ”</b> nếu nhân vật thay nhiều trang phục trong phim (VD: <code>hocsinh</code>, <code>vest</code>).</small>`;
      return;
    }

    wrap.innerHTML = hubState.wardrobeRows
      .map((w, idx) => {
        const isDef = hubState.activeWardrobeId && hubState.activeWardrobeId === w.id;
        const thumbSrc = w.image_base64
          ? w.image_base64
          : w.ref
          ? `/api/refs/${encodeURIComponent(w.ref)}`
          : "";
        return `
          <div class="chub-wardrobe-row" data-widx="${idx}">
            <div style="display:flex;gap:6px;align-items:center;">
              <input class="chub-w-lbl" data-widx="${idx}" value="${escHtml(w.label)}"
                     placeholder="Mã gọi (VD: vest)" style="width:125px;font-size:11.5px;padding:4px 7px;">
              <input class="chub-w-cloth" data-widx="${idx}" value="${escHtml(w.clothing)}"
                     placeholder="Mô tả trang phục bộ này..." style="flex:1;font-size:11.5px;padding:4px 7px;">
              <button type="button" class="chub-btn del chub-w-del" data-widx="${idx}" style="padding:3px 7px;">✕</button>
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                ${thumbSrc ? `<img src="${thumbSrc}" class="chub-w-zoom" data-src="${escHtml(thumbSrc)}" style="width:30px;height:30px;border-radius:5px;object-fit:cover;border:1px solid #38bdf8;cursor:zoom-in;" title="Bấm phóng to ảnh bộ đồ này">` : ""}
                <label class="chub-btn" style="margin:0;padding:2px 7px;font-size:10.5px;">
                  📷 Chọn ảnh
                  <input type="file" class="chub-w-file" data-widx="${idx}" accept="image/png,image/jpeg,image/webp" hidden>
                </label>
                <button type="button" class="chub-btn gen3v chub-w-tryon" data-widx="${idx}" style="padding:2px 8px;font-size:10.5px;" title="Dùng khuôn mặt gốc của nhân vật để Muse AI tự động vẽ ảnh mặc thử bộ trang phục này!">
                  ✨ Thử Đồ AI
                </button>
              </div>
              <label style="display:inline-flex;align-items:center;gap:4px;font-size:11px;color:#6ee7b7;margin:0;cursor:pointer;">
                <input type="checkbox" class="chub-w-default" data-widx="${idx}" ${isDef ? "checked" : ""}>
                Mặc định
              </label>
            </div>
          </div>
        `;
      })
      .join("");

    wrap.querySelectorAll(".chub-w-lbl").forEach((inp) => {
      inp.oninput = () => {
        const i = Number(inp.dataset.widx);
        if (hubState.wardrobeRows[i]) hubState.wardrobeRows[i].label = inp.value;
      };
    });
    wrap.querySelectorAll(".chub-w-cloth").forEach((inp) => {
      inp.oninput = () => {
        const i = Number(inp.dataset.widx);
        if (hubState.wardrobeRows[i]) hubState.wardrobeRows[i].clothing = inp.value;
      };
    });
    wrap.querySelectorAll(".chub-w-del").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.widx);
        const removed = hubState.wardrobeRows.splice(i, 1)[0];
        if (removed && removed.id && hubState.activeWardrobeId === removed.id) {
          hubState.activeWardrobeId = "";
        }
        renderWardrobeEditorRows();
      };
    });
    wrap.querySelectorAll(".chub-w-default").forEach((chk) => {
      chk.onchange = () => {
        const i = Number(chk.dataset.widx);
        const row = hubState.wardrobeRows[i];
        if (!row) return;
        if (!row.id) row.id = `w_${Date.now()}_${i}`;
        hubState.activeWardrobeId = chk.checked ? row.id : "";
        renderWardrobeEditorRows();
      };
    });
    wrap.querySelectorAll(".chub-w-file").forEach((fInp) => {
      fInp.onchange = async () => {
        const i = Number(fInp.dataset.widx);
        const file = fInp.files && fInp.files[0];
        if (!file || !hubState.wardrobeRows[i]) return;
        hubState.wardrobeRows[i].image_base64 = await fileToDataUrl(file);
        hubState.wardrobeRows[i].image_ext = extFromFile(file);
        renderWardrobeEditorRows();
      };
    });
    wrap.querySelectorAll(".chub-w-tryon").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.widx);
        triggerCharGenOnMuse(hubState.editingId, "wardrobe_tryon", i);
      };
    });
    wrap.querySelectorAll(".chub-w-zoom").forEach((im) => {
      im.onclick = () => openCharZoomPreview(im.dataset.src, "Xem Ảnh Trang Phục");
    });
  }

  async function stageAvatarFile(file) {
    if (!file) return;
    const b64 = await fileToDataUrl(file);
    hubState.stagedB64 = b64;
    hubState.stagedExt = extFromFile(file);
    hubState.removeCurrentImage = false;
    const img = $id("chub-form-avatar-img");
    if (img) img.src = b64;
    syncInspector3ViewControls();
    // Nếu đang tạo mới và ô Tên còn trống -> tự gợi ý tên từ tên file ảnh!
    const nameInp = $id("chub-f-name");
    if (!hubState.editingId && nameInp && !nameInp.value.trim() && file.name) {
      const stem = file.name.replace(/\.[^.]+$/, "").replace(/[_\-]+/g, " ").trim();
      if (stem && !/^image|^screenshot|^paste/i.test(stem)) {
        nameInp.value = stem;
      }
    }
  }

  async function handleSaveCharacter() {
    const name = ($id("chub-f-name") && $id("chub-f-name").value.trim()) || "";
    if (!name) {
      toastMsg("Vui lòng nhập Tên nhân vật!", true);
      if ($id("chub-f-name")) $id("chub-f-name").focus();
      return;
    }

    const saveBtn = $id("chub-btn-save-char");
    const oldTxt = saveBtn ? saveBtn.textContent : "";
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = "⏳ Đang lưu hồ sơ nhân vật...";
    }

    try {
      const payload = {
        id: hubState.editingId || "",
        name: name,
        tag: ($id("chub-f-tag") && $id("chub-f-tag").value.trim()) || "",
        group: ($id("chub-f-group") && $id("chub-f-group").value.trim()) || "",
        aliases: ($id("chub-f-aliases") && $id("chub-f-aliases").value.trim()) || "",
        age_gender: ($id("chub-f-age") && $id("chub-f-age").value.trim()) || "",
        voice_note: ($id("chub-f-voice") && $id("chub-f-voice").value.trim()) || "",
        clothing: ($id("chub-f-clothing") && $id("chub-f-clothing").value.trim()) || "",
        style_preset: ($id("chub-f-style") && $id("chub-f-style").value.trim()) || "auto",
        active_wardrobe_id: hubState.activeWardrobeId || "",
        wardrobes: hubState.wardrobeRows,
        remove_image: hubState.removeCurrentImage,
      };
      if (hubState.stagedB64) {
        payload.image_base64 = hubState.stagedB64;
        payload.image_ext = hubState.stagedExt;
      }

      const isUpdate = Boolean(hubState.editingId);
      const res = await saveCharPayloadUniversal(payload);
      applyHubResponse(res);

      if (isUpdate && res.character) {
        startEditCharacter(res.character.id);
        toastMsg(`✅ Đã lưu cập nhật đầy đủ cho nhân vật "${res.character.name}"!`);
      } else {
        resetInspectorToCreate();
        toastMsg(`✨ Đã thêm nhân vật "${name}" vào Kho!`);
      }
    } catch (err) {
      toastMsg(`❌ Lỗi lưu nhân vật: ${err.message}`, true);
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        if (hubState.editingId) {
          saveBtn.textContent = oldTxt;
        } else {
          saveBtn.textContent = "💾 Lưu Nhân Vật Mới Vào Kho";
        }
      }
    }
  }

  // ===========================================================================
  // 5. Ô THỬ NGHIỆM TRỰC TIẾP & ĐỒNG BỘ DROPDOWN NHÓM PHIM SANG TAB TẠO VIDEO
  // ===========================================================================
  async function runLiveTesterPreview() {
    const ta = $id("chub-test-textarea");
    const out = $id("chub-test-output");
    if (!ta || !out) return;
    const lines = (ta.value || "")
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean);
    if (!lines.length) {
      out.innerHTML = `<span class="hint">Nhập thử vài dòng kịch bản ở trên để xem kết quả bắt tên nhân vật trực tiếp.</span>`;
      return;
    }
    try {
      const res = await hubApi("/api/hhd/char-auto-match/preview", "POST", {
        prompts: lines.slice(0, 10),
        kind: "video",
        carry_over_pronouns: hubState.autoMatchCfg.carry_over_pronouns,
      });
      const scenes = res.scenes || [];
      out.innerHTML = scenes
        .map((sc) => {
          const mcs = sc.matched_characters || [];
          if (!mcs.length) {
            return `<div style="padding:4px 0;color:#94a3b8;">• <b>Cảnh ${sc.scene_no}:</b> Không nhắc tên nhân vật nào trong phạm vi đang chọn.</div>`;
          }
          const tags = mcs
            .map((m) => {
              const w = m.wardrobe_label ? ` (Bộ: ${m.wardrobe_label})` : "";
              const cy = m.source === "pronoun_carryover" ? " [Kế thừa đại từ]" : "";
              return `<span style="color:#6ee7b7;font-weight:700;">🖼 ${escHtml(m.name)}${escHtml(w)}${escHtml(cy)}</span>`;
            })
            .join(" + ");
          return `<div style="padding:4px 0;">• <b>Cảnh ${sc.scene_no}:</b> Tự động gắn ➔ ${tags}</div>`;
        })
        .join("");
    } catch (_) {}
  }

  function syncComposerScopeDropdowns() {
    // Gắn bộ chọn Nhóm Phim gọn gàng ngay trên thanh Auto-Char của Tạo Video / Chạy Theo Set / Single Chat
    document.querySelectorAll(".hhd-autochar-open-bank").forEach((btn) => {
      // Nút "Quản lý Kho NV" mở thẳng sang Tab Kho Nhân Vật mới!
      btn.textContent = `👥 Quản lý Kho NV (${hubState.characters.length})`;
      btn.onclick = (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        openCharHubTab();
      };

      const headRow = btn.parentElement;
      if (!headRow) return;
      let grpSel = headRow.querySelector(".hhd-autochar-group-scope");
      if (!grpSel) {
        grpSel = document.createElement("select");
        grpSel.className = "hhd-autochar-group-scope";
        grpSel.title = "Chọn nhóm bộ phim để chỉ tự bắt nhân vật thuộc bộ phim đó";
        grpSel.style.cssText =
          "padding:2px 7px;font-size:11px;border-radius:6px;background:#0f172a;color:#fde68a;border:1px solid rgba(251,191,36,0.4);max-width:175px;";
        grpSel.onchange = async () => {
          const val = grpSel.value || "";
          try {
            const r = await hubApi("/api/hhd/char-auto-match/config", "POST", { active_group: val });
            if (r.config) hubState.autoMatchCfg = r.config;
            renderGroupPillsAndScope();
            syncExternalCharacterConsumers();
            toastMsg(val ? `🎯 Đã khóa chỉ tự bắt nhân vật thuộc phim "${val}"!` : "🌐 Đã bật tự bắt trên toàn bộ Kho Nhân Vật!");
          } catch (e) {
            toastMsg(e.message, true);
          }
        };
        headRow.insertBefore(grpSel, btn);
      }

      const actGrp = hubState.autoMatchCfg.active_group || "";
      grpSel.innerHTML =
        `<option value="">📂 Tất cả Kho (${hubState.characters.length})</option>` +
        hubState.groups
          .map(
            (g) =>
              `<option value="${escHtml(g.name)}" ${actGrp.toLowerCase() === g.name.toLowerCase() ? "selected" : ""}>🎬 ${escHtml(g.name)} (${g.count})</option>`
          )
          .join("");
    });

    // Thêm nút mở nhanh Trung tâm Kho Nhân Vật ở Mục 03 cũ của tab Phong cách & Nhân vật
    const oldList = $id("hhd-char-list");
    if (oldList && oldList.parentElement && !$id("chub-jump-from-stylebank")) {
      const banner = document.createElement("button");
      banner.type = "button";
      banner.id = "chub-jump-from-stylebank";
      banner.className = "btn primary wide";
      banner.style.cssText =
        "margin-bottom:10px;background:linear-gradient(135deg,#d97706,#b45309);color:#fff;font-weight:800;";
      banner.innerHTML = "👥 Mở Tab Quản Lý Kho Nhân Vật Chuyên Nghiệp (Sửa Ảnh, Nhóm Phim &amp; Tủ Đồ) ➔";
      banner.onclick = () => openCharHubTab();
      oldList.parentElement.insertBefore(banner, oldList);
    }

    ensureQueueSyncToolbarButton();
    renderSmartScriptCastingPanels();
  }

  // ===========================================================================
  // 5B. PHÁT HIỆN NHÂN VẬT MỚI TRONG KỊCH BẢN, PHÂN VAI 1-CLICK & GẮN ẢNH VÀO TASK ĐANG CHỜ
  // ===========================================================================
  function stripAccentsJs(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D");
  }

  function toTitleCaseName(raw) {
    return String(raw || "")
      .trim()
      .split(/\s+/)
      .map((w) => (w ? w.charAt(0).toUpperCase() + w.slice(1).toLowerCase() : ""))
      .join(" ");
  }

  function stripInjectedRefHeader(promptStr) {
    let s = String(promptStr || "").trim();
    s = s.replace(
      /^CHARACTER REFERENCES:\s*[\s\S]*?corresponding reference attachment\.\s*(?:SUPPORTING CHARACTER APPEARANCE:\s*[^.]+\.\s*)?/i,
      ""
    );
    return s.trim();
  }

  function getActivePoolCharacters() {
    const actGrp = String(hubState.autoMatchCfg.active_group || "").trim().toLowerCase();
    if (!actGrp) return hubState.characters || [];
    return (hubState.characters || []).filter(
      (c) => String((c && c.group) || "").trim().toLowerCase() === actGrp
    );
  }

  function isRoleAlreadyMatchedInBank(roleName) {
    const key = stripAccentsJs(roleName).toLowerCase().trim();
    if (!key) return true;
    const pool = getActivePoolCharacters();
    for (const c of pool) {
      if (!c) continue;
      const cands = [c.name, c.tag, ...(Array.isArray(c.aliases) ? c.aliases : [])];
      for (const cand of cands) {
        if (!cand) continue;
        const ck = stripAccentsJs(cand).replace(/_/g, " ").toLowerCase().trim();
        if (ck === key) return true;
      }
    }
    return false;
  }

  function getLiveVideoTasksFromGlobal() {
    try {
      if (typeof state !== "undefined" && state && Array.isArray(state.tasks)) {
        return state.tasks;
      }
    } catch (_) {}
    return [];
  }

  function extractUnmatchedScriptCharacters() {
    const taVideo = $id("video-prompts");
    const taSet = $id("set-prompt");
    const lines = [];
    if (taVideo && taVideo.value.trim()) {
      lines.push(...taVideo.value.split(/\r?\n/));
    }
    if (taSet && taSet.value.trim()) {
      lines.push(...taSet.value.split(/\r?\n/));
    }
    const queuedTasks = getLiveVideoTasksFromGlobal().filter(
      (t) => t && t.kind === "video" && t.status === "queued"
    );
    queuedTasks.forEach((t) => {
      if (t.prompt) lines.push(stripInjectedRefHeader(t.prompt));
    });

    if (!lines.length) return [];

    const foundMap = new Map(); // normKey -> { roleName, shortName, desc, sceneHits }

    function registerCandidate(rawName, rawDesc) {
      const cleanedName = String(rawName || "")
        .replace(/[^A-Za-zÀ-ỹ\s]/g, " ")
        .replace(/\s+/g, " ")
        .trim();
      if (!cleanedName || cleanedName.length < 3 || cleanedName.length > 42) return;
      const words = cleanedName.split(" ").filter(Boolean);
      if (words.length < 2 || words.length > 5) return;
      const stopWords = new Set(["attachment", "character", "reference", "vinh", "long", "vietnam", "mekong", "delta", "province", "background", "music", "sound", "effects", "audio", "mix"]);
      if (words.every((w) => stopWords.has(stripAccentsJs(w).toLowerCase()))) return;

      const niceName = /^[A-ZÀ-Ỹ\s]+$/.test(cleanedName) ? toTitleCaseName(cleanedName) : cleanedName;
      if (isRoleAlreadyMatchedInBank(niceName)) return;

      const normKey = stripAccentsJs(niceName).toLowerCase();
      const lastWord = words[words.length - 1];
      const shortNm = lastWord.charAt(0).toUpperCase() + lastWord.slice(1).toLowerCase();
      const cleanDesc = String(rawDesc || "").trim().replace(/\s+/g, " ").slice(0, 175);

      if (!foundMap.has(normKey)) {
        foundMap.set(normKey, {
          roleName: niceName,
          shortName: shortNm.length >= 2 ? shortNm : "",
          desc: cleanDesc,
          sceneHits: 1,
        });
      } else {
        const cur = foundMap.get(normKey);
        cur.sceneHits += 1;
        if (!cur.desc && cleanDesc) cur.desc = cleanDesc;
      }
    }

    const refBlockRe = /CHARACTER\s+REFERENCES?\s+(?!Attachment\b|:)([A-ZÀ-Ỹ][A-Za-zÀ-ỹ\s]{2,40}?)\s*:\s*([^.!?\n]{5,190})/gi;
    const vnFullNameRe = /\b((?:Nguyễn|Trần|Lê|Phạm|Hoàng|Huỳnh|Phan|Vũ|Võ|Đặng|Bùi|Đỗ|Hồ|Ngô|Dương|Lý|Đinh|Đoàn|Lâm|Trương|Đào|Mai|Cao|Tô|Hà|Tạ|Chu|La|Diệp|Sở|Tiêu|Mạc|Tần|Lục|Cố|Thẩm|Nguyen|Tran|Le|Pham|Hoang|Huynh|Vu|Vo|Dang|Bui|Do|Ngo|Duong|Ly|Dinh|Doan|Lam|Truong)\s+[A-ZÀ-Ỹ][a-zà-ỹ]+(?:\s+[A-ZÀ-Ỹ][a-zà-ỹ]+){1,2})\b/g;

    for (const ln of lines) {
      if (!ln) continue;
      refBlockRe.lastIndex = 0;
      let m1;
      while ((m1 = refBlockRe.exec(ln)) !== null) {
        registerCandidate(m1[1], m1[2]);
      }
      vnFullNameRe.lastIndex = 0;
      let m2;
      while ((m2 = vnFullNameRe.exec(ln)) !== null) {
        registerCandidate(m2[1], "");
      }
    }

    return Array.from(foundMap.values()).slice(0, 10);
  }

  function resolvePromptRoleDisplayName(charObj, matchedSummaryItem, promptText) {
    if (matchedSummaryItem && matchedSummaryItem.matched_as) {
      const ma = matchedSummaryItem.matched_as;
      if (stripAccentsJs(ma).toLowerCase() !== stripAccentsJs(charObj.name).toLowerCase()) {
        return `${ma} (${charObj.name})`;
      }
      return ma;
    }
    const pLow = stripAccentsJs(promptText || "").toLowerCase();
    const aliases = Array.isArray(charObj.aliases) ? [...charObj.aliases] : [];
    aliases.sort((a, b) => String(b).length - String(a).length);
    for (const al of aliases) {
      const ak = stripAccentsJs(al).toLowerCase().trim();
      if (ak.length >= 2 && pLow.includes(ak)) {
        return `${al} (${charObj.name})`;
      }
    }
    return charObj.name;
  }

  async function syncQueuedTasksWithCharBank(showToast = true) {
    try {
      const st = await hubApi("/api/state");
      const queuedVideo = (st.tasks || [])
        .filter((t) => t && t.kind === "video" && t.status === "queued")
        .sort((a, b) => (a.seq || 0) - (b.seq || 0));

      if (!queuedVideo.length) {
        if (showToast) toastMsg("Hiện không có tác vụ video nào đang ở trạng thái Chờ lịch chạy.", true);
        return 0;
      }

      const cleanPrompts = queuedVideo.map((t) => stripInjectedRefHeader(t.prompt || ""));
      const prevRes = await hubApi("/api/hhd/char-auto-match/preview", "POST", {
        prompts: cleanPrompts,
        kind: "video",
        carry_over_pronouns: hubState.autoMatchCfg.carry_over_pronouns,
      });

      const scenes = prevRes.scenes || [];
      let updatedCnt = 0;

      for (let i = 0; i < queuedVideo.length; i++) {
        const t = queuedVideo[i];
        const sc = scenes[i];
        if (!sc || !Array.isArray(sc.refs) || !sc.refs.length) continue;

        const specs = (sc.matched_characters || [])
          .filter((mc) => mc && mc.slot && mc.ref)
          .map((mc) => {
            const fullChar = hubState.characters.find((x) => x.id === mc.id) || mc;
            const roleLabel = resolvePromptRoleDisplayName(fullChar, mc, cleanPrompts[i]);
            return `Attachment #${mc.slot} (${mc.ref}) = ${roleLabel}`;
          });

        const header = specs.length
          ? `CHARACTER REFERENCES: ${specs.join("; ")}. Preserve 100% of each named character's exact facial identity and hairstyle from their corresponding reference attachment. `
          : "";
        const finalPrompt = `${header}${cleanPrompts[i]}`.trim();

        await hubApi(`/api/tasks/${encodeURIComponent(t.id)}`, "PATCH", {
          prompt: finalPrompt,
          refs: sc.refs,
          start_image: t.start_image || null,
          end_image: t.end_image || null,
        });
        updatedCnt += 1;
      }

      if (typeof window.refresh === "function") {
        await window.refresh();
      }

      if (showToast) {
        if (updatedCnt > 0) {
          toastMsg(`🎯 Đã tự động gắn ảnh từ Kho Nhân Vật vào ${updatedCnt}/${queuedVideo.length} cảnh đang chờ trong Hàng đợi!`);
        } else {
          toastMsg("🔍 Các cảnh đang chờ chưa có tên nhân vật nào khớp với Kho Nhân Vật. Anh hãy phân vai ở khung bên trái nhé!", true);
        }
      }
      renderSmartScriptCastingPanels();
      return updatedCnt;
    } catch (err) {
      if (showToast) toastMsg(`❌ Lỗi gắn ảnh hàng đợi: ${err.message}`, true);
      return 0;
    }
  }

  async function castExistingActorToRole(actorId, roleName, shortName) {
    const actor = hubState.characters.find((x) => x.id === actorId);
    if (!actor || !roleName) return;

    const existingAliases = Array.isArray(actor.aliases) ? [...actor.aliases] : [];
    const normSet = new Set(
      [actor.name, ...existingAliases].map((s) => stripAccentsJs(s).toLowerCase().trim())
    );
    if (!normSet.has(stripAccentsJs(roleName).toLowerCase().trim())) {
      existingAliases.push(roleName);
    }

    // Thêm cả tên gọi ngắn (VD "Nam" từ "Nguyen Hoang Nam") nếu chưa bị trùng với nhân vật khác trong Kho
    if (shortName && shortName.length >= 2) {
      const snKey = stripAccentsJs(shortName).toLowerCase().trim();
      const takenByOther = hubState.characters.some((other) => {
        if (!other || other.id === actorId) return false;
        const allOther = [other.name, ...(Array.isArray(other.aliases) ? other.aliases : [])];
        return allOther.some((x) => stripAccentsJs(x).toLowerCase().trim() === snKey);
      });
      if (!takenByOther && !normSet.has(snKey)) {
        existingAliases.push(shortName);
      }
    }

    try {
      await hubApi("/api/hhd/character-bank/aliases", "POST", {
        id: actorId,
        aliases: existingAliases,
      });
      await loadCharHubData();
      const synced = await syncQueuedTasksWithCharBank(false);
      toastMsg(
        synced > 0
          ? `🎭 Đã phân vai "${roleName}" cho diễn viên "${actor.name}" & tự gắn ảnh vào ${synced} cảnh đang chờ!`
          : `🎭 Đã phân vai "${roleName}" cho diễn viên "${actor.name}"! Từ nay nhắc tên "${roleName}" sẽ tự lấy ảnh của ${actor.name}.`
      );
    } catch (err) {
      toastMsg(`❌ Lỗi phân vai: ${err.message}`, true);
    }
  }

  async function autoCreate3ViewActorFromScript(roleName, shortName, roleDesc) {
    try {
      const appState = await hubApi("/api/state");
      const liveAccs = (appState.accounts || []).filter(
        (a) =>
          a &&
          a.enabled &&
          !["expired", "unauthorized", "logged_out"].includes(String(a.auth_status || "").toLowerCase())
      );
      if (!liveAccs.length) {
        toastMsg("Hiện chưa có Tài khoản Muse nào đang Bật! Anh hãy bật ít nhất 1 tài khoản ở tab Tài khoản trước nhé.", true);
        return;
      }

      const aliasesArr = [];
      if (shortName && shortName.length >= 2) {
        const snKey = stripAccentsJs(shortName).toLowerCase();
        const taken = hubState.characters.some((c) =>
          [c.name, ...(c.aliases || [])].some((x) => stripAccentsJs(x).toLowerCase() === snKey)
        );
        if (!taken) aliasesArr.push(shortName);
      }

      const savedRes = await saveCharPayloadUniversal({
        name: roleName,
        aliases: aliasesArr,
        age_gender: roleDesc || "Vietnamese character",
        clothing: "",
      });
      applyHubResponse(savedRes);
      const newChar = savedRes.character;
      if (!newChar || !newChar.id) throw new Error("Không khởi tạo được hồ sơ nhân vật mới.");

      const descClean = roleDesc || `Vietnamese character named ${roleName}, natural modern clothing`;
      const prompt =
        `Create a professional 5-View Character Turnaround & Model Reference Sheet (16:9 widescreen composition) showing ONLY ONE single character (${descClean}), ` +
        `arranged in a clean studio reference turnaround layout on a solid neutral light-beige studio backdrop under soft, even daylight studio lighting: ` +
        `[PANEL 1 - Large Left]: Sharp high-detail front-facing waist-up portrait looking directly at camera with a calm natural expression, capturing exact facial features and hairstyle in the character's art style; ` +
        `[PANEL 2 - Top Center]: 45-degree three-quarter facial view clearly showing cheekbone and jawline in the same art style; ` +
        `[PANEL 3 - Top Right]: 90-degree pure side profile view clearly showing nose bridge and hair nape in the same art style; ` +
        `[PANEL 4 - Bottom Center]: Full-body standing front view from head to toe showing complete outfit silhouette and footwear in the same art style; ` +
        `[PANEL 5 - Bottom Right]: Full-body standing back view seen from behind showing rear hairstyle, spine, back outfit, and heels in the same art style. ` +
        `100% identical face, hair, and clothing across all 5 panels in the exact character art style, no text labels, no letters, no watermark.`;

      const batchRes = await hubApi("/api/batches", "POST", {
        kind: "image",
        duration: 5,
        ratio: "16:9",
        threads_per_account: 1,
        timeout_minutes: 30,
        prompts: [{ prompt: prompt, refs: [] }],
        chain: false,
        chain_mode: "none",
      });

      try {
        await hubApi("/api/start", "POST", { scope: "all", retry_only: false, threads_per_account: 1 });
      } catch (_) {
        try {
          await hubApi("/api/start", "POST", { scope: "image", threads_per_account: 1 });
        } catch (_2) {}
      }

      hubState.generatingJobs[newChar.id] = {
        mode: "client_batch",
        batchId: batchRes.batch_id,
        origPortraitRef: "",
        variant: "turnaround_3view",
        autoSyncQueueOnDone: true,
        phase: "queued",
        startedAt: Date.now(),
        failSince: 0,
      };
      ensureGenPollLoop();
      renderSmartScriptCastingPanels();
      toastMsg(`✨ Đang nhờ Muse AI tự vẽ Bản 5 Góc Điện Ảnh cho nhân vật mới "${roleName}" (~25s) — xong sẽ tự gắn vào Hàng đợi!`);
      if (typeof window.refresh === "function") window.refresh();
    } catch (err) {
      toastMsg(`❌ ${err.message}`, true);
    }
  }

  let _lastSmartCastSignature = "";

  function renderSmartScriptCastingPanels() {
    const wrap = $id("hhd-autochar-video");
    if (!wrap) return;

    let castBox = $id("chub-smart-cast-video");
    if (!castBox) {
      castBox = document.createElement("div");
      castBox.id = "chub-smart-cast-video";
      castBox.className = "chub-smart-cast-box hidden";
      wrap.appendChild(castBox);
    }

    const unmatched = extractUnmatchedScriptCharacters();
    const queuedNoRefCnt = getLiveVideoTasksFromGlobal().filter((t) => {
      if (!t || t.kind !== "video" || t.status !== "queued") return false;
      try {
        return JSON.parse(t.refs_json || "[]").length === 0;
      } catch (_) {
        return true;
      }
    }).length;

    const sig =
      JSON.stringify(unmatched.map((u) => u.roleName)) +
      "|" +
      hubState.characters.map((c) => `${c.id}:${c.ref}:${(c.aliases || []).join(",")}`).join(";") +
      "|" +
      queuedNoRefCnt;

    if (sig === _lastSmartCastSignature) return;
    _lastSmartCastSignature = sig;

    if (!unmatched.length && queuedNoRefCnt === 0) {
      castBox.classList.add("hidden");
      return;
    }

    castBox.classList.remove("hidden");
    const actorsWithRef = hubState.characters.filter((c) => c && c.ref);
    const actorOptionsHtml =
      `<option value="">🎭 Chọn NV có sẵn đóng vai...</option>` +
      actorsWithRef
        .map((a) => `<option value="${escHtml(a.id)}">🖼 Dùng mặt: ${escHtml(a.name)}</option>`)
        .join("");

    const rowsHtml = unmatched
      .map(
        (u, idx) => `
        <div class="chub-smart-cast-row">
          <div style="flex:1;min-width:140px;">
            <strong style="font-size:12px;color:#fde68a;">👤 ${escHtml(u.roleName)}</strong>
            ${
              u.desc
                ? `<div style="font-size:10.5px;color:#94a3b8;line-height:1.3;margin-top:2px;">${escHtml(u.desc)}</div>`
                : ""
            }
          </div>
          <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;">
            <select class="chub-smart-cast-select" data-cast-idx="${idx}">
              ${actorOptionsHtml}
            </select>
            <button type="button" class="chub-btn gen3v chub-cast-aigen" data-cast-idx="${idx}" style="font-size:10.5px;padding:4px 7px;" title="Nhờ Muse AI tự vẽ Bản Nhân Vật 3 Góc theo đúng mô tả kịch bản rồi tự gắn vào Hàng đợi!">
              🧊 AI Vẽ 3 Góc
            </button>
            <button type="button" class="chub-btn chub-cast-manual" data-cast-idx="${idx}" style="font-size:10.5px;padding:4px 7px;" title="Mở Kho Nhân Vật để tự tải ảnh từ máy tính cho nhân vật này">
              📷 Tải Ảnh
            </button>
          </div>
        </div>
      `
      )
      .join("");

    castBox.innerHTML = `
      ${
        unmatched.length
          ? `<div style="font-size:11.5px;color:#fbbf24;font-weight:800;line-height:1.4;">
               ⚠️ Phát hiện <b>${unmatched.length} tên nhân vật mới</b> trong kịch bản chưa có trong Kho Nhân Vật (nên chưa tự lấy được ảnh):
               <div style="font-weight:500;color:#cbd5e1;font-size:11px;margin-top:2px;">👉 Anh chọn nhanh <b>diễn viên có sẵn đóng vai</b> (gắn ảnh ngay 1 giây), hoặc bấm <b>🧊 AI Vẽ 3 Góc</b> để Muse tạo diễn viên mới:</div>
             </div>
             ${rowsHtml}`
          : ""
      }
      ${
        queuedNoRefCnt > 0
          ? `<button type="button" class="btn secondary" id="chub-btn-resync-queue-inline"
                     style="width:100%;padding:6px 10px;font-size:11.5px;font-weight:800;background:rgba(5,150,105,0.22);border-color:rgba(52,211,153,0.55);color:#6ee7b7;">
               🔄 Quét &amp; Tự Gắn Ảnh Kho NV Cho ${queuedNoRefCnt} Cảnh Đang Chờ Trong Hàng Đợi
             </button>`
          : ""
      }
    `;

    castBox.querySelectorAll(".chub-smart-cast-select").forEach((sel) => {
      sel.onchange = () => {
        const idx = Number(sel.dataset.castIdx);
        const actorId = sel.value;
        const u = unmatched[idx];
        if (actorId && u) {
          castExistingActorToRole(actorId, u.roleName, u.shortName);
        }
      };
    });

    castBox.querySelectorAll(".chub-cast-aigen").forEach((btn) => {
      btn.onclick = () => {
        const idx = Number(btn.dataset.castIdx);
        const u = unmatched[idx];
        if (u) {
          btn.disabled = true;
          btn.textContent = "⏳ Đang gửi...";
          autoCreate3ViewActorFromScript(u.roleName, u.shortName, u.desc);
        }
      };
    });

    castBox.querySelectorAll(".chub-cast-manual").forEach((btn) => {
      btn.onclick = () => {
        const idx = Number(btn.dataset.castIdx);
        const u = unmatched[idx];
        if (!u) return;
        openCharHubTab();
        setTimeout(() => {
          resetInspectorToCreate();
          if ($id("chub-f-name")) $id("chub-f-name").value = u.roleName;
          if ($id("chub-f-aliases") && u.shortName) $id("chub-f-aliases").value = u.shortName;
          if ($id("chub-f-age") && u.desc) $id("chub-f-age").value = u.desc;
        }, 120);
      };
    });

    const syncInlineBtn = $id("chub-btn-resync-queue-inline");
    if (syncInlineBtn) {
      syncInlineBtn.onclick = () => syncQueuedTasksWithCharBank(true);
    }
  }

  function ensureQueueSyncToolbarButton() {
    const videoRows = $id("video-rows");
    if (!videoRows) return;
    const queueSec = videoRows.closest(".queue");
    if (!queueSec) return;
    const toolbar = queueSec.querySelector(".queue-toolbar") || queueSec.querySelector(".toolbar");
    if (!toolbar || $id("chub-toolbar-sync-refs-btn")) return;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "chub-toolbar-sync-refs-btn";
    btn.className = "btn secondary";
    btn.style.cssText =
      "padding:5px 10px;font-size:11.5px;font-weight:800;border-color:rgba(56,189,248,0.5);color:#7dd3fc;background:rgba(2,132,199,0.18);";
    btn.innerHTML = "🎭 Tự Gắn Ảnh Kho NV Vào Task Chờ";
    btn.title = "Quét lại toàn bộ các cảnh đang Chờ lịch chạy và tự động đính kèm ảnh tham chiếu từ Kho Nhân Vật";
    btn.onclick = () => syncQueuedTasksWithCharBank(true);
    toolbar.appendChild(btn);
  }

  // ===========================================================================
  // 6. GẮN SỰ KIỆN TƯƠNG TÁC TRONG TAB KHO NHÂN VẬT
  // ===========================================================================
  function bindCharHubEvents() {
    $id("chub-btn-new-mode").onclick = () => {
      resetInspectorToCreate();
      if ($id("chub-f-name")) $id("chub-f-name").focus();
    };
    $id("chub-btn-cancel-edit").onclick = resetInspectorToCreate;
    $id("chub-btn-save-char").onclick = handleSaveCharacter;
    $id("chub-btn-gen-3view").onclick = () => triggerCharGenOnMuse(hubState.editingId, "turnaround_3view");
    $id("chub-mode-3view").onclick = () => switchRefMode("3view");
    $id("chub-mode-portrait").onclick = () => switchRefMode("portrait");
    $id("chub-form-avatar-img").onclick = () => {
      const img = $id("chub-form-avatar-img");
      const nm = ($id("chub-f-name") && $id("chub-f-name").value.trim()) || "Ảnh Nhân Vật";
      if (img && img.src) openCharZoomPreview(img.src, `🔍 ${nm}`);
    };

    const fileInp = $id("chub-form-file");
    if (fileInp) {
      fileInp.onchange = () => {
        if (fileInp.files && fileInp.files[0]) stageAvatarFile(fileInp.files[0]);
      };
    }

    $id("chub-form-clear-img").onclick = () => {
      hubState.stagedB64 = "";
      hubState.removeCurrentImage = true;
      if ($id("chub-form-avatar-img")) {
      $id("chub-form-avatar-img").src = "/static/actor_placeholder.svg?v=k94_v470";
      $id("chub-form-avatar-img").classList.remove("is-3view");
    }
    if ($id("chub-avatar-dropzone")) $id("chub-avatar-dropzone").classList.remove("has-3view");
    if ($id("chub-ref-mode-bar")) $id("chub-ref-mode-bar").classList.add("hidden");
    if ($id("chub-gen-live-banner")) $id("chub-gen-live-banner").classList.add("hidden");
    if ($id("chub-btn-gen-3view")) $id("chub-btn-gen-3view").textContent = "✨ Tự Tạo Ảnh 5 Góc Điện Ảnh";
    };

    // Kéo-thả ảnh trực tiếp vào khung Avatar
    const dropzone = $id("chub-avatar-dropzone");
    if (dropzone) {
      dropzone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropzone.style.borderColor = "#fbbf24";
      });
      dropzone.addEventListener("dragleave", () => {
        dropzone.style.borderColor = "";
      });
      dropzone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropzone.style.borderColor = "";
        const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
        if (f && f.type.startsWith("image/")) stageAvatarFile(f);
      });
    }

    // Dán ảnh Ctrl+V khi đang mở tab Kho Nhân Vật
    document.addEventListener("paste", (e) => {
      const view = $id("view-char-hub");
      if (!view || view.classList.contains("hidden")) return;
      const items = (e.clipboardData && e.clipboardData.items) || [];
      for (const it of items) {
        if (it.type && it.type.startsWith("image/")) {
          const f = it.getAsFile();
          if (f) {
            stageAvatarFile(f);
            toastMsg("📋 Đã dán ảnh chân dung từ Clipboard!");
            break;
          }
        }
      }
    });

    $id("chub-btn-add-wardrobe").onclick = () => {
      hubState.wardrobeRows.push({
        id: `w_${Date.now().toString(36)}`,
        label: "",
        clothing: "",
        ref: "",
        image_base64: "",
        image_ext: ".png",
      });
      renderWardrobeEditorRows();
    };

    $id("chub-search-input").addEventListener("input", (e) => {
      hubState.searchQuery = (e.target.value || "").trim().toLowerCase();
      renderCharCardsGrid();
    });

    $id("chub-active-scope-select").onchange = async (e) => {
      const val = e.target.value || "";
      try {
        const r = await hubApi("/api/hhd/char-auto-match/config", "POST", { active_group: val });
        if (r.config) hubState.autoMatchCfg = r.config;
        syncExternalCharacterConsumers();
        runLiveTesterPreview();
        toastMsg(
          val
            ? `🎯 Đã khóa phạm vi tự bắt nhân vật theo bộ phim: "${val}"`
            : "🌐 Đã mở phạm vi tự bắt cho Tất cả nhân vật trong Kho!"
        );
      } catch (err) {
        toastMsg(err.message, true);
      }
    };

    // Thêm hàng loạt từ nhiều file ảnh
    const bulkInp = $id("chub-bulk-files");
    if (bulkInp) {
      bulkInp.onchange = async () => {
        const files = Array.from(bulkInp.files || []);
        if (!files.length) return;
        const defaultGrp =
          hubState.filterGroup !== "__ALL__" && hubState.filterGroup !== "__UNGROUPED__" ? hubState.filterGroup : "";
        const chosenGrp = prompt(
          `Bạn vừa chọn ${files.length} ảnh chân dung.\nNhập tên Bộ Phim / Nhóm Dự Án cho dàn nhân vật này (để trống nếu dùng chung mọi phim):`,
          defaultGrp
        );
        if (chosenGrp === null) {
          bulkInp.value = "";
          return;
        }
        toastMsg(`⏳ Đang nạp hàng loạt ${files.length} ảnh nhân vật vào Kho...`);
        try {
          const items = [];
          for (const f of files) {
            const b64 = await fileToDataUrl(f);
            items.push({ filename: f.name, image_base64: b64 });
          }
          let res;
          try {
            res = await hubApi("/api/hhd/char-hub/bulk-upload", "POST", {
              group: chosenGrp.trim(),
              items: items,
            });
          } catch (bErr) {
            if (!/404|Not Found/i.test(String(bErr.message || ""))) throw bErr;
            let added = 0;
            for (const f of files) {
              const b64 = await fileToDataUrl(f);
              const stem = f.name.replace(/\.[^.]+$/, "").replace(/[_\-]+/g, " ").trim() || "Nhân vật";
              res = await saveCharPayloadUniversal({
                name: stem,
                group: chosenGrp.trim(),
                image_base64: b64,
                image_ext: extFromFile(f),
              });
              added += 1;
            }
            if (res) res.added_count = added;
          }
          if (chosenGrp.trim()) {
            hubState.filterGroup = chosenGrp.trim();
          }
          if (res) applyHubResponse(res);
          toastMsg(`🎉 Đã thêm thành công ${(res && res.added_count) || files.length} nhân vật mới từ ảnh!`);
        } catch (err) {
          toastMsg(`❌ Lỗi nhập hàng loạt: ${err.message}`, true);
        } finally {
          bulkInp.value = "";
        }
      };
    }

    // Đồng bộ 2 chiều ổ H: ⇄ ổ I:
    $id("chub-btn-sync-peer").onclick = async () => {
      const btn = $id("chub-btn-sync-peer");
      btn.disabled = true;
      try {
        const res = await hubApi("/api/hhd/char-hub/sync-peer", "POST", {});
        applyHubResponse(res);
        toastMsg(
          `🔄 Đã đồng bộ xong với ${res.peer_label}: Nhận mới ${res.imported_count} NV · Đẩy sang ${res.exported_count} NV!`
        );
      } catch (err) {
        toastMsg(`❌ Lỗi đồng bộ: ${err.message}`, true);
      } finally {
        btn.disabled = false;
      }
    };

    // Xuất / Nhập ZIP
    $id("chub-btn-export-zip").onclick = () => {
      const grp =
        hubState.filterGroup !== "__ALL__" && hubState.filterGroup !== "__UNGROUPED__" ? hubState.filterGroup : "";
      window.location.href = `/api/hhd/char-hub/export-zip?group=${encodeURIComponent(grp)}`;
    };

    const zipInp = $id("chub-import-zip-input");
    if (zipInp) {
      zipInp.onchange = async () => {
        const f = zipInp.files && zipInp.files[0];
        if (!f) return;
        const fd = new FormData();
        fd.append("file", f);
        try {
          const r = await fetch("/api/hhd/char-hub/import-zip", { method: "POST", body: fd });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || "Lỗi nhập ZIP");
          applyHubResponse(d);
          toastMsg(`📦 Đã nhập thành công gói ZIP (+${d.added_count} mới, cập nhật ${d.updated_count} NV)!`);
        } catch (err) {
          toastMsg(`❌ ${err.message}`, true);
        } finally {
          zipInp.value = "";
        }
      };
    }

    // Thao tác hàng loạt khi tích chọn thẻ
    $id("chub-bulk-clear").onclick = () => {
      hubState.selectedIds.clear();
      renderCharCardsGrid();
    };
    $id("chub-bulk-move-grp").onclick = async () => {
      if (!hubState.selectedIds.size) return;
      const targetGrp = prompt(
        `Nhập tên Bộ Phim / Nhóm mới cho ${hubState.selectedIds.size} nhân vật đã chọn (để trống để chuyển về Dùng chung):`,
        ""
      );
      if (targetGrp === null) return;
      try {
        const res = await hubApi("/api/hhd/char-hub/move-group", "POST", {
          ids: Array.from(hubState.selectedIds),
          new_group: targetGrp.trim(),
        });
        hubState.selectedIds.clear();
        applyHubResponse(res);
        toastMsg(`📂 Đã cập nhật nhóm phim cho ${res.updated_count} nhân vật!`);
      } catch (err) {
        toastMsg(err.message, true);
      }
    };
    $id("chub-bulk-delete").onclick = async () => {
      const ids = Array.from(hubState.selectedIds);
      if (!ids.length) return;
      if (!confirm(`Xóa vĩnh viễn ${ids.length} nhân vật đã chọn khỏi Kho?`)) return;
      try {
        await hubApi("/api/hhd/character-bank/delete-selected", "POST", { ids });
        hubState.selectedIds.clear();
        if (ids.includes(hubState.editingId)) resetInspectorToCreate();
        await loadCharHubData();
        toastMsg(`🗑 Đã xóa ${ids.length} nhân vật.`);
      } catch (err) {
        toastMsg(err.message, true);
      }
    };

    // Click trên các thẻ nhân vật (Sửa / Nhân bản / Xóa / Checkbox)
    $id("chub-cards-grid").addEventListener("change", (ev) => {
      if (ev.target.classList.contains("chub-sel-chk")) {
        const cid = ev.target.dataset.cid;
        if (ev.target.checked) hubState.selectedIds.add(cid);
        else hubState.selectedIds.delete(cid);
        syncBulkBar();
      }
    });

    $id("chub-cards-grid").addEventListener("click", async (ev) => {
      const actEl = ev.target.closest("[data-chub-act]");
      if (!actEl) return;
      const act = actEl.dataset.chubAct;
      const cid = actEl.dataset.cid;
      if (!cid) return;

      if (act === "edit") {
        startEditCharacter(cid);
      } else if (act === "zoom") {
        ev.stopPropagation();
        const c = hubState.characters.find((x) => x.id === cid);
        if (c && c.ref) {
          openCharZoomPreview(`/api/refs/${encodeURIComponent(c.ref)}`, `🔍 ${c.name}`);
        }
      } else if (act === "gen3v") {
        ev.stopPropagation();
        await triggerCharGenOnMuse(cid, "turnaround_3view");
      } else if (act === "dup") {
        try {
          let res;
          try {
            res = await hubApi("/api/hhd/char-hub/duplicate", "POST", { id: cid });
          } catch (dupErr) {
            if (!/404|Not Found/i.test(String(dupErr.message || ""))) throw dupErr;
            const orig = hubState.characters.find((x) => x.id === cid);
            if (!orig) throw new Error("Không tìm thấy nhân vật gốc.");
            res = await saveCharPayloadUniversal(
              Object.assign({}, orig, {
                id: "",
                name: `${orig.name} (Bản sao)`,
                tag: makeSafeTag(`${orig.name}_COPY`),
                aliases: [],
              })
            );
          }
          applyHubResponse(res);
          if (res.character) startEditCharacter(res.character.id);
          toastMsg(`📋 Đã tạo bản sao "${res.character.name}" — anh có thể đổi ảnh/tuổi ở cột phải!`);
        } catch (err) {
          toastMsg(err.message, true);
        }
      } else if (act === "del") {
        const c = hubState.characters.find((x) => x.id === cid);
        if (!confirm(`Xóa nhân vật "${(c && c.name) || cid}" khỏi Kho?`)) return;
        try {
          await hubApi(`/api/hhd/character-bank/${encodeURIComponent(cid)}`, "DELETE");
          hubState.selectedIds.delete(cid);
          if (hubState.editingId === cid) resetInspectorToCreate();
          await loadCharHubData();
          toastMsg("🗑 Đã xóa nhân vật khỏi Kho.");
        } catch (err) {
          toastMsg(err.message, true);
        }
      }
    });

    // Ô thử nghiệm trực tiếp
    $id("chub-test-textarea").addEventListener("input", () => {
      clearTimeout(hubState.testTimer);
      hubState.testTimer = setTimeout(runLiveTesterPreview, 240);
    });
  }

  function bootCharHub() {
    refreshBrandIconsCache();
    ensureCharHubScaffold();
    loadCharHubData();

    const navBtn = document.querySelector('.nav[data-view="char-hub"]');
    if (navBtn) {
      navBtn.addEventListener("click", () => {
        openCharHubTab();
      });
    }

    ["video-prompts", "set-prompt"].forEach((tid) => {
      const el = $id(tid);
      if (el) {
        el.addEventListener("input", () => {
          setTimeout(renderSmartScriptCastingPanels, 180);
        });
      }
    });

    setInterval(() => {
      refreshBrandIconsCache();
      syncComposerScopeDropdowns();
    }, 2000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootCharHub);
  } else {
    bootCharHub();
  }
})();
