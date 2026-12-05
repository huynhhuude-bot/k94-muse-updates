/* -*- coding: utf-8 -*-
 * HHD Muse AI Studio Pro - Bộ Tính Năng Nâng Cấp Từ HHD Automation
 * Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
 */
(function () {
  "use strict";

  const state = {
    templates: [],
    selectedTemplateId: "",
    activeStyleCategory: "all",
    characters: [],
    selectedCharIds: new Set(),
    ppMode: "merge",
    ppVideos: [],
    ppAudio: null,
    ppHistory: [],
    ppLibrary: [],
    cloneRefs: [],
  };

  function $id(id) {
    return document.getElementById(id);
  }

  function showToast(msg, isError) {
    const t = $id("toast");
    if (t) {
      t.textContent = msg;
      t.classList.remove("hidden");
      t.style.borderColor = isError ? "#ef4444" : "#10b981";
      clearTimeout(window.__hhdToastTimer);
      window.__hhdToastTimer = setTimeout(() => t.classList.add("hidden"), 4200);
    } else {
      alert(msg);
    }
  }

  async function apiJson(url, method = "GET", body = null) {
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

  function escHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function triggerNativeRefresh() {
    if (typeof window.refreshState === "function") {
      try { window.refreshState(); } catch (_) {}
    }
  }

  // ===========================================================================
  // 1. TẢI DỮ LIỆU STYLE TEMPLATES & CHARACTER BANK
  // ===========================================================================

  async function loadStylesAndChars() {
    try {
      const [stRes, chRes] = await Promise.all([
        apiJson("/api/hhd/style-templates"),
        apiJson("/api/hhd/character-bank"),
      ]);
      state.templates = stRes.templates || [];
      state.characters = chRes.characters || [];
      if (!state.selectedTemplateId && state.templates.length > 0) {
        state.selectedTemplateId = state.templates[0].template_id;
      }
      renderStyleGrid();
      renderCharacterBank();
      populateQuickStyleSelects();
      refreshAutoCharBars();
      if (typeof populateAffKolBankSelect === "function") populateAffKolBankSelect();
      if (window.HHDRivalRemix && typeof window.HHDRivalRemix.populateStyleDropdown === "function") {
        window.HHDRivalRemix.populateStyleDropdown();
      }
      if (window.HHDFilmStudio && typeof window.HHDFilmStudio.renderAll === "function") {
        window.HHDFilmStudio.renderAll();
      }
    } catch (e) {
      console.warn("[HHD Plus] Load styles/chars warning:", e);
    }
  }

  function getSelectedTemplate() {
    return state.templates.find((t) => t.template_id === state.selectedTemplateId) || null;
  }

  function getSelectedCharacters() {
    return state.characters.filter((c) => state.selectedCharIds.has(c.id));
  }

  const STYLE_CATEGORIES = [
    { id: "custom", short: "⭐ Riêng của tôi", label: "⭐ Phong Cách Riêng Của Tôi" },
    { id: "animal_viral", short: "🐾 Mèo · Chó · Hổ", label: "🐾 Thú Cưng: Mèo · Chó · Hổ (Triệu View)" },
    { id: "stickman", short: "✏️ Người que", label: "✏️ Người Que (Stickman Triệu View)" },
    { id: "viral", short: "🔥 Viral Giải trí", label: "🔥 Viral TikTok & Giải Trí Triệu View" },
    { id: "vn_asian", short: "🇻🇳 VN & Cổ trang", label: "🇻🇳 Việt Nam, Cổ Trang & Á Đông" },
    { id: "cinema_scifi", short: "🎬 Điện ảnh & Sci-Fi", label: "🎬 Điện Ảnh, Hành Động & Sci-Fi" },
    { id: "horror", short: "👻 Kinh dị & Hắc ám", label: "👻 Kinh Dị, Điều Tra & Hắc Ám" },
    { id: "knowledge_news", short: "📊 Kiến thức & Tin tức", label: "📊 Kiến Thức, Tin Tức & Kênh Faceless" },
    { id: "anim_art", short: "🎨 Hoạt hình & Hội họa", label: "🎨 Hoạt Hình, Anime & Hội Họa" },
  ];

  const BUILTIN_NAME_TO_CAT = {"📜 Hoạt Hình Cổ Tích Dân Gian 2D (Vietnamese Folktale Comic)": "anim_art", "Mèo mập 3D đời thường (Cat Story)": "animal_viral", "Mèo vs Chó 3D Đại Chiến Hài Hước (Cat vs Dog Drama)": "animal_viral", "Mèo Con & Hổ Khổng Lồ Tình Thâm (Kitten & Giant Tiger)": "animal_viral", "Chó Trung Thành Giải Cứu Cảm Động (Heroic Loyal Dog)": "animal_viral", "Hổ Chúa Sơn Lâm Điện Ảnh 8K (Majestic Real Tiger)": "animal_viral", "Hổ Đại Ca 3D Mặc Đồ Đời Thường (Boss Tiger 3D)": "animal_viral", "Chó Shiba & Husky 3D Đi Làm Đời Thường (Dog Story 3D)": "animal_viral", "Đại Chiến Mèo · Chó · Hổ Võ Thuật (Kungfu Beasts CGI)": "animal_viral", "Hổ Con · Cún Con · Mèo Con 3D Dễ Thương (Baby Pets 3D)": "animal_viral", "Mèo Con & Cún Con Chữa Lành Thực Tế (Real Pet ASMR)": "animal_viral", "Giải Cứu Chó · Mèo · Hổ Cảm Động (POV Animal Rescue)": "animal_viral", "Chó Vàng & Mèo Mướp Quê Việt Nam (VN Countryside Pets)": "animal_viral", "Bạch Hổ Thần Thánh Tiên Hiệp (Mythical Divine Tiger)": "animal_viral", "Người que - Tư duy & Làm giàu (Dan Koe Neon)": "stickman", "Người que - Tâm lý học tối (Dark Psychology Red)": "stickman", "Người que - Hài hước Đời thường & Meme": "stickman", "Người que - Đại chiến Kungfu (Alan Becker Action)": "stickman", "Người que - 3D Trắng Sứ Hiện Đại (3D Stick Mannequin)": "stickman", "Người que - Vở Ô Ly Bút Bi (School Notebook Doodle)": "stickman", "Người que - Lịch Sử & Chiến Thuật (OverSimplified)": "stickman", "Người que - Kinh Dị Ám Ảnh (Creepypasta Sketch)": "stickman", "Người que - Chữa Lành & Tình Yêu (Cozy Pastel)": "stickman", "Người que - Bảng Trắng Bút Lông (Whiteboard Marker)": "stickman", "Người que - Giấy Da Dê Khắc Kỷ (Vintage Parchment)": "stickman", "Người que - Đèn Neon Cyberpunk (Glowing Wireframe)": "stickman", "Người que": "stickman", "Người que - Biểu tượng": "stickman", "Người que - Vẽ tay": "stickman", "Người que - Bảng phấn": "stickman", "Thế giới người tí hon ASMR (Miniature Tilt-Shift)": "viral", "Câu chuyện trái cây": "viral", "Hoạt hình len nỉ thủ công (Felt Stop-Motion)": "viral", "Hoạt hình lắp ghép LEGO (Brickfilm 3D)": "viral", "Claymation (đất sét)": "viral", "POV Xuyên không cổ đại (First-Person Historical)": "viral", "Châm ngôn sống": "vn_asian", "Việt Nam thập niên 90 hoài niệm (Retro 90s VN)": "vn_asian", "Sử thi anh hùng lịch sử Việt Nam": "vn_asian", "Tranh dân gian Đông Hồ động (Woodblock Folk Art)": "vn_asian", "Kiếm hiệp cổ trang điện ảnh": "vn_asian", "Cung đấu cổ trang điện ảnh": "vn_asian", "Thần thoại tiên hiệp CGI đỉnh cao": "vn_asian", "Thuỷ mặc đen trắng (Đạo nhân sinh)": "vn_asian", "Điện ảnh chân thực": "cinema_scifi", "⚡ Đô Thị Tu Tiên Hiện Đại (Urban Xianxia VFX)": "cinema_scifi", "Phim nhựa Hồng Kông thập niên 90 (Retro Neon HK)": "cinema_scifi", "Thám hiểm huyền bí": "cinema_scifi", "Người ma-nơ-canh": "cinema_scifi", "Cyberpunk tương lai Neon (Cyberpunk Sci-Fi)": "cinema_scifi", "Unreal Engine 5 Game AAA (UE5 Cinematics)": "cinema_scifi", "Tài liệu thiên nhiên BBC 8K (Macro Wildlife)": "cinema_scifi", "Camera an ninh / Bodycam đêm (CCTV Found Footage)": "horror", "Kinh dị dân gian Á Đông (Asian Folk Horror)": "horror", "Cổ tích hắc ám Gothic (Tim Burton Style)": "horror", "Dark Fantasy": "horror", "Đồ họa 3D thủy tinh tối giản (3D Glassmorphism)": "knowledge_news", "Cắt lớp khoa học & cơ thể 3D (3D Medical Inside)": "knowledge_news", "Cắt dán báo cũ chuyển động (Vintage Paper Collage)": "knowledge_news", "Mô hình phòng 3D góc nghiêng (3D Isometric Cutaway)": "knowledge_news", "Tin tức - Đồ họa tin": "knowledge_news", "Tin tức - Tranh báo chí": "knowledge_news", "Tài liệu - Ảnh thực tế": "knowledge_news", "3D Pixar Animation": "anim_art", "Studio Ghibli": "anim_art", "Anime": "anim_art", "Manhwa Hàn Quốc hào quang (Dark Webtoon Action)": "anim_art", "Spider-Verse 2.5D đột phá (Comic Halftone)": "anim_art", "Hoạt hình 2D": "anim_art", "Truyện tranh động": "anim_art", "Cổ tích minh họa": "anim_art", "Giấy cắt 3D ngược sáng (Backlit Layered Papercut)": "anim_art", "Màu nước": "anim_art", "Tranh sơn dầu": "anim_art", "Tranh kỹ thuật số": "anim_art", "Vector phẳng": "anim_art"};
  const CAT_STORAGE_KEY = "hhd_style_cat_overrides_v1";

  function loadCatOverrides() {
    try {
      return JSON.parse(localStorage.getItem(CAT_STORAGE_KEY) || "{}") || {};
    } catch (_) {
      return {};
    }
  }

  function saveCatOverride(tplId, catId) {
    if (!tplId || !catId) return;
    try {
      const map = loadCatOverrides();
      map[tplId] = catId;
      localStorage.setItem(CAT_STORAGE_KEY, JSON.stringify(map));
    } catch (_) {}
  }

  function resolveStyleCategory(tpl) {
    if (!tpl) return "custom";
    const overrides = loadCatOverrides();
    if (tpl.template_id && overrides[tpl.template_id]) {
      return overrides[tpl.template_id];
    }
    if (tpl.category && STYLE_CATEGORIES.some((c) => c.id === tpl.category)) {
      return tpl.category;
    }
    if (tpl.name && BUILTIN_NAME_TO_CAT[tpl.name]) {
      return BUILTIN_NAME_TO_CAT[tpl.name];
    }
    return "custom";
  }

  function getCategoryMeta(catId) {
    return STYLE_CATEGORIES.find((c) => c.id === catId) || STYLE_CATEGORIES[0];
  }

  function populateQuickStyleSelects() {
    const selects = document.querySelectorAll(".hhd-style-dropdown");
    const totalCount = state.templates.length || 74;
    const groupedHtml = STYLE_CATEGORIES.map((cat) => {
      const items = state.templates.filter((t) => resolveStyleCategory(t) === cat.id);
      if (!items.length) return "";
      const opts = items
        .map((t) => `<option value="${escHtml(t.template_id)}">🎨 ${escHtml(t.name)}</option>`)
        .join("");
      return `<optgroup label="━━ ${escHtml(cat.label)} (${items.length}) ━━">${opts}</optgroup>`;
    }).join("");

    selects.forEach((sel) => {
      const prev = sel.value;
      sel.innerHTML =
        `<option value="">-- Chọn khóa Phong cách (${totalCount}+ Style Triệu View HHD) --</option>` +
        groupedHtml;
      if (prev && state.templates.some((t) => t.template_id === prev)) {
        sel.value = prev;
      }
      if (typeof ensureRichStyleDropdown === "function") ensureRichStyleDropdown(sel);
    });
    if (typeof syncAllRichStyleButtons === "function") syncAllRichStyleButtons();
  }

  function formatPromptWithLocks(rawLine, tpl, chars, ratio) {
    const clean = (rawLine || "").trim();
    if (!clean) return "";
    const parts = [];
    if (tpl) {
      if (tpl.style_lock_enabled && tpl.style_lock_text) {
        parts.push(`STYLE LOCK: ${tpl.style_lock_text.trim()}`);
      }
      if (tpl.char_lock_enabled && tpl.char_lock_text) {
        parts.push(`CHARACTER LOCK: ${tpl.char_lock_text.trim()}`);
      }
      const mt = typeof getMergedStyle === "function" ? getMergedStyle(tpl) : tpl;
      if (mt.bg_lock_enabled && mt.bg_lock_text) {
        parts.push(`ENVIRONMENT LOCK: ${mt.bg_lock_text.trim()}`);
      }
      if (mt.scene_prompt_prefix_enabled && mt.scene_prompt_prefix_text) {
        parts.push(mt.scene_prompt_prefix_text.trim());
      }
    }
    if (chars && chars.length > 0) {
      const specs = chars
        .filter((c) => c.name && c.ref)
        .map((c) => `${c.name} (${c.tag}) = ${c.ref}${c.clothing ? " [" + c.clothing + "]" : ""}`);
      if (specs.length > 0) {
        parts.push(
          `CHARACTER REFERENCES: ${specs.join("; ")}. Preserve their exact reference identities, facial features, clothing and voices.`
        );
      }
    }
    parts.push(clean);
    if (tpl && tpl.negative_enabled && tpl.negative_text) {
      parts.push(`Avoid: ${tpl.negative_text.trim()}.`);
    }
    if (ratio) {
      parts.push(`Aspect ratio ${ratio}.`);
    }
    return parts.join(" ");
  }

  // ===========================================================================
  // 2. RENDER TAB PHONG CÁCH & NHÂN VẬT (#view-style-bank)
  // ===========================================================================

  function ensureCategoryInspectorSelect() {
    if ($id("hhd-tpl-cat")) return;
    const nameInput = $id("hhd-tpl-name");
    if (!nameInput || !nameInput.parentElement) return;
    const nameLabel = nameInput.parentElement;
    const row = document.createElement("div");
    row.className = "form-grid";
    nameLabel.parentElement.insertBefore(row, nameLabel);
    row.appendChild(nameLabel);

    const catLabel = document.createElement("label");
    catLabel.innerHTML =
      `Nhóm Phong Cách` +
      `<select id="hhd-tpl-cat">` +
      STYLE_CATEGORIES.map((c) => `<option value="${escHtml(c.id)}">${escHtml(c.label)}</option>`).join("") +
      `</select>`;
    row.appendChild(catLabel);
  }

  function renderStyleCategoryBar(kw) {
    const grid = $id("hhd-style-grid");
    if (!grid || !grid.parentElement) return;
    let bar = $id("hhd-style-cat-bar");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "hhd-style-cat-bar";
      bar.className = "hhd-style-cat-bar";
      grid.parentElement.insertBefore(bar, grid);
    }

    const kwFiltered = state.templates.filter((t) => {
      if (!kw) return true;
      const catMeta = getCategoryMeta(resolveStyleCategory(t));
      return (
        (t.name || "").toLowerCase().includes(kw) ||
        (t.style_lock_text || "").toLowerCase().includes(kw) ||
        catMeta.label.toLowerCase().includes(kw)
      );
    });

    const activeCat = state.activeStyleCategory || "all";
    const pills = [
      `<button type="button" class="hhd-cat-pill ${activeCat === "all" ? "active" : ""}" data-cat="all">` +
        `Tất cả <span class="cnt">${kwFiltered.length}</span>` +
      `</button>`,
    ];

    STYLE_CATEGORIES.forEach((cat) => {
      const cnt = kwFiltered.filter((t) => resolveStyleCategory(t) === cat.id).length;
      if (cat.id === "custom" && cnt === 0 && activeCat !== "custom") return;
      pills.push(
        `<button type="button" class="hhd-cat-pill ${activeCat === cat.id ? "active" : ""}" data-cat="${escHtml(cat.id)}">` +
          `${escHtml(cat.short)} <span class="cnt">${cnt}</span>` +
        `</button>`
      );
    });

    bar.innerHTML = pills.join("");
    bar.querySelectorAll(".hhd-cat-pill").forEach((btn) => {
      btn.onclick = () => {
        state.activeStyleCategory = btn.dataset.cat || "all";
        renderStyleGrid();
      };
    });
  }

  function renderStyleGrid() {
    ensureCategoryInspectorSelect();
    const grid = $id("hhd-style-grid");
    if (!grid) return;
    const kw = (($id("hhd-style-search") && $id("hhd-style-search").value) || "").trim().toLowerCase();
    renderStyleCategoryBar(kw);

    const activeCat = state.activeStyleCategory || "all";
    const list = state.templates.filter((t) => {
      const catId = resolveStyleCategory(t);
      if (activeCat !== "all" && catId !== activeCat) return false;
      if (!kw) return true;
      const catMeta = getCategoryMeta(catId);
      return (
        (t.name || "").toLowerCase().includes(kw) ||
        (t.style_lock_text || "").toLowerCase().includes(kw) ||
        catMeta.label.toLowerCase().includes(kw)
      );
    });

    const countEl = $id("hhd-style-count");
    if (countEl) {
      countEl.textContent =
        activeCat === "all"
          ? `${list.length} phong cách · 8 nhóm`
          : `${list.length}/${state.templates.length} phong cách`;
    }

    if (typeof isStylePinned === "function") {
      list.sort((a, b) => Number(isStylePinned(b)) - Number(isStylePinned(a)));
    }
    if (list.length === 0) {
      grid.innerHTML = `<div class="hint" style="grid-column:1/-1;padding:16px;text-align:center;">Không tìm thấy phong cách phù hợp trong nhóm này.</div>`;
      return;
    }

    grid.innerHTML = list
      .map((t) => {
        const isSel = t.template_id === state.selectedTemplateId;
        const catMeta = getCategoryMeta(resolveStyleCategory(t));
        return `
        <div class="hhd-style-card ${isSel ? "selected" : ""}" data-tpl-id="${escHtml(t.template_id)}">
          <h4 title="Chuột phải để Xem / Sửa / Nhân bản / Ghim / Xóa">
            <span style="flex:1;min-width:0;">${typeof isStylePinned === "function" && isStylePinned(t) ? "📌 " : ""}${escHtml(t.name)}</span>
            <span style="display:inline-flex;align-items:center;gap:5px;flex-shrink:0;">
              ${isSel ? `<span style="color:#34d399;font-size:11.5px;">✔</span>` : ""}
              <button type="button" class="hhd-card-more-btn" data-more-id="${escHtml(t.template_id)}" title="Mở menu Xem / Sửa / Xóa">⋮</button>
            </span>
          </h4>
          <p>${escHtml(t.style_lock_text || "Chưa có mô tả style lock")}</p>
          <div class="hhd-pill-row">
            <span class="hhd-tag cat">${escHtml(catMeta.short)}</span>
            ${t.style_lock_enabled ? `<span class="hhd-tag">Style Lock</span>` : ""}
            ${t.char_lock_enabled && t.char_lock_text ? `<span class="hhd-tag char">Char Lock</span>` : ""}
            ${t.bg_lock_enabled && t.bg_lock_text ? `<span class="hhd-tag">BG Lock</span>` : ""}
            ${t.negative_enabled && t.negative_text ? `<span class="hhd-tag">Negative</span>` : ""}
          </div>
        </div>`;
      })
      .join("");

    grid.querySelectorAll(".hhd-style-card").forEach((card) => {
      card.onclick = (ev) => {
        if (ev.target.closest(".hhd-card-more-btn")) return;
        state.selectedTemplateId = card.dataset.tplId;
        renderStyleGrid();
        syncSelectedStyleInspector();
      };
    });
    grid.querySelectorAll(".hhd-card-more-btn").forEach((mbtn) => {
      mbtn.onclick = (ev) => {
        ev.stopPropagation();
        const tpl = state.templates.find((x) => x.template_id === mbtn.dataset.moreId);
        if (!tpl) return;
        const r = mbtn.getBoundingClientRect();
        showStyleContextMenu({ preventDefault() {}, stopPropagation() {}, clientX: r.left, clientY: r.bottom + 4 }, tpl, null);
      };
    });

    syncSelectedStyleInspector();
  }

  function syncSelectedStyleInspector() {
    ensureCategoryInspectorSelect();
    const tpl = getSelectedTemplate();
    if (!$id("hhd-tpl-name")) return;
    if (!tpl) {
      $id("hhd-tpl-name").value = "";
      $id("hhd-tpl-style").value = "";
      $id("hhd-tpl-char").value = "";
      $id("hhd-tpl-neg").value = "";
      if ($id("hhd-tpl-cat")) $id("hhd-tpl-cat").value = "custom";
      return;
    }
    $id("hhd-tpl-name").value = tpl.name || "";
    $id("hhd-tpl-style").value = tpl.style_lock_text || "";
    $id("hhd-tpl-char").value = tpl.char_lock_text || "";
    $id("hhd-tpl-neg").value = tpl.negative_text || "";
    if ($id("hhd-tpl-cat")) $id("hhd-tpl-cat").value = resolveStyleCategory(tpl);
  }

  function renderCharacterBank() {
    const wrap = $id("hhd-char-list");
    if (!wrap) return;
    const countEl = $id("hhd-char-count");
    if (countEl) countEl.textContent = `${state.characters.length} nhân vật (${state.selectedCharIds.size} đang chọn)`;

    // Thanh thao tác hàng loạt trên Ngân hàng Nhân vật (Chọn tất cả / Xóa tất cả ảnh đã chọn)
    let bulkBar = $id("hhd-char-bulk-bar");
    if (!bulkBar && wrap.parentElement) {
      bulkBar = document.createElement("div");
      bulkBar.id = "hhd-char-bulk-bar";
      bulkBar.style.cssText = "display:flex;gap:6px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:8px;";
      wrap.parentElement.insertBefore(bulkBar, wrap);
    }
    if (bulkBar) {
      if (!state.characters.length) {
        bulkBar.innerHTML = "";
      } else {
        const selCnt = state.selectedCharIds.size;
        const allSelected = selCnt > 0 && state.characters.every((c) => state.selectedCharIds.has(c.id));
        bulkBar.innerHTML = `
          <button type="button" class="btn secondary" id="hhd-char-sel-all-btn" style="padding:4px 9px;font-size:11.5px;">
            ${allSelected ? "☐ Bỏ chọn tất cả" : "☑ Chọn tất cả ảnh NV"}
          </button>
          <button type="button" class="btn secondary" id="hhd-char-del-sel-btn" ${selCnt === 0 ? "disabled" : ""}
            style="padding:4px 10px;font-size:11.5px;border-color:rgba(239,68,68,0.55);color:${selCnt > 0 ? "#fecaca" : "#94a3b8"};background:${selCnt > 0 ? "rgba(185,28,28,0.28)" : "transparent"};font-weight:700;">
            🗑 Xóa tất cả ảnh đã chọn${selCnt > 0 ? ` (${selCnt})` : ""}
          </button>
        `;
        const btnAll = $id("hhd-char-sel-all-btn");
        if (btnAll) {
          btnAll.onclick = () => {
            if (allSelected) state.selectedCharIds.clear();
            else state.characters.forEach((c) => state.selectedCharIds.add(c.id));
            renderCharacterBank();
          };
        }
        const btnDelSel = $id("hhd-char-del-sel-btn");
        if (btnDelSel) {
          btnDelSel.onclick = async () => {
            const ids = Array.from(state.selectedCharIds);
            if (!ids.length) return;
            if (!confirm(`Xóa vĩnh viễn ${ids.length} ảnh nhân vật đã chọn khỏi Ngân hàng?`)) return;
            try {
              btnDelSel.disabled = true;
              const res = await apiJson("/api/hhd/character-bank/delete-selected", "POST", { ids });
              state.characters = res.characters || [];
              state.selectedCharIds.clear();
              renderCharacterBank();
              showToast(`✅ Đã xóa tất cả ${res.deleted || ids.length} ảnh nhân vật đã chọn!`);
            } catch (e) {
              showToast(e.message, true);
              btnDelSel.disabled = false;
            }
          };
        }
      }
    }

    if (state.characters.length === 0) {
      wrap.innerHTML = `<div class="hint" style="grid-column:1/-1;padding:12px;">Chưa có nhân vật nào trong Ngân hàng. Thêm ảnh chân dung + tên nhân vật ở trên để đồng nhất khuôn mặt 99% qua mọi cảnh!</div>`;
      return;
    }

    wrap.innerHTML = state.characters
      .map((c) => {
        const checked = state.selectedCharIds.has(c.id);
        const imgSrc = c.ref ? `/api/refs/${encodeURIComponent(c.ref)}` : "/static/actor_placeholder.svg?v=k94_v470";
        const aliasesArr = Array.isArray(c.aliases) ? c.aliases.filter(Boolean) : [];
        const aliasesTxt = aliasesArr.length ? `🎯 Biệt danh: ${aliasesArr.join(", ")}` : "";
        return `
        <div class="hhd-char-card ${checked ? "checked" : ""}" data-char-id="${escHtml(c.id)}">
          <img src="${imgSrc}" alt="${escHtml(c.name)}">
          <div class="hhd-char-meta">
            <strong>${checked ? "☑ " : "☐ "}${escHtml(c.name)}</strong>
            <small>${escHtml(c.tag)}</small>
            ${aliasesTxt ? `<span style="font-size:10px;color:#6ee7b7;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escHtml(aliasesTxt)}">${escHtml(aliasesTxt)}</span>` : ""}
            ${c.clothing ? `<span style="font-size:10.5px;color:#94a3b8;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escHtml(c.clothing)}</span>` : ""}
          </div>
          <button type="button" class="btn-mini hhd-edit-char-aliases" data-alias-id="${escHtml(c.id)}" title="Sửa biệt danh tự bắt trong Prompt" style="padding:2px 6px;font-size:10.5px;">🎯 Tên</button>
          <button type="button" class="icon-btn hhd-del-char" data-del-id="${escHtml(c.id)}" title="Xóa nhân vật" style="font-size:12px;">✕</button>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".hhd-char-card").forEach((el) => {
      el.onclick = (ev) => {
        if (ev.target.closest(".hhd-del-char") || ev.target.closest(".hhd-edit-char-aliases")) return;
        const id = el.dataset.charId;
        if (state.selectedCharIds.has(id)) state.selectedCharIds.delete(id);
        else state.selectedCharIds.add(id);
        renderCharacterBank();
      };
    });

    wrap.querySelectorAll(".hhd-edit-char-aliases").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const cid = btn.dataset.aliasId;
        const cObj = state.characters.find((x) => x.id === cid);
        if (!cObj) return;
        const curAl = Array.isArray(cObj.aliases) ? cObj.aliases.join(", ") : "";
        const nextVal = prompt(
          `Nhập các tên gọi khác / biệt danh cho "${cObj.name}" (phân cách bằng dấu phẩy).\nKhi Prompt nhắc tới tên chính, @${cObj.tag} hoặc các biệt danh này, tool sẽ tự rút ảnh của ${cObj.name} từ Kho:`,
          curAl
        );
        if (nextVal === null) return;
        try {
          const res = await apiJson("/api/hhd/character-bank/aliases", "POST", { id: cid, aliases: nextVal });
          state.characters = res.characters || [];
          renderCharacterBank();
          refreshAutoCharBars();
          showToast(`🎯 Đã lưu biệt danh tự bắt cho "${cObj.name}"!`);
        } catch (e) {
          showToast(e.message, true);
        }
      };
    });

    wrap.querySelectorAll(".hhd-del-char").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const id = btn.dataset.delId;
        try {
          const res = await apiJson(`/api/hhd/character-bank/${encodeURIComponent(id)}`, "DELETE");
          state.characters = res.characters || [];
          state.selectedCharIds.delete(id);
          renderCharacterBank();
          showToast("Đã xóa nhân vật khỏi Ngân hàng.");
        } catch (e) {
          showToast(e.message, true);
        }
      };
    });
  }

  function bindStyleBankEvents() {
    const search = $id("hhd-style-search");
    if (search) search.oninput = renderStyleGrid;

    const btnNewTpl = $id("hhd-btn-new-tpl");
    if (btnNewTpl) {
      btnNewTpl.onclick = () => {
        state.selectedTemplateId = "";
        renderStyleGrid();
        $id("hhd-tpl-name").value = "";
        $id("hhd-tpl-style").value = "";
        $id("hhd-tpl-char").value = "";
        $id("hhd-tpl-neg").value = "";
        if ($id("hhd-tpl-cat")) $id("hhd-tpl-cat").value = "custom";
        $id("hhd-tpl-name").focus();
      };
    }

    const btnSaveTpl = $id("hhd-btn-save-tpl");
    if (btnSaveTpl) {
      btnSaveTpl.onclick = async () => {
        try {
          const chosenCat = ($id("hhd-tpl-cat") && $id("hhd-tpl-cat").value) || "custom";
          const payload = {
            template_id: state.selectedTemplateId || "",
            name: $id("hhd-tpl-name").value.trim(),
            category: chosenCat,
            style_lock_enabled: true,
            style_lock_text: $id("hhd-tpl-style").value.trim(),
            char_lock_enabled: Boolean($id("hhd-tpl-char").value.trim()),
            char_lock_text: $id("hhd-tpl-char").value.trim(),
            negative_enabled: Boolean($id("hhd-tpl-neg").value.trim()),
            negative_text: $id("hhd-tpl-neg").value.trim(),
          };
          const res = await apiJson("/api/hhd/style-templates", "POST", payload);
          if (res.template && res.template.template_id) {
            saveCatOverride(res.template.template_id, chosenCat);
          }
          state.templates = res.templates || [];
          state.selectedTemplateId = res.template.template_id;
          renderStyleGrid();
          populateQuickStyleSelects();
          showToast(`Đã lưu phong cách "${res.template.name}"!`);
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    const btnDelTpl = $id("hhd-btn-del-tpl");
    if (btnDelTpl) {
      btnDelTpl.onclick = async () => {
        if (!state.selectedTemplateId) return;
        try {
          const res = await apiJson(`/api/hhd/style-templates/${encodeURIComponent(state.selectedTemplateId)}`, "DELETE");
          state.templates = res.templates || [];
          state.selectedTemplateId = state.templates[0] ? state.templates[0].template_id : "";
          renderStyleGrid();
          populateQuickStyleSelects();
          showToast("Đã xóa phong cách.");
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    // Thêm nhân vật mới vào Character Bank
    const btnAddChar = $id("hhd-btn-add-char");
    if (btnAddChar) {
      btnAddChar.onclick = async () => {
        const name = $id("hhd-char-name").value.trim();
        if (!name) return showToast("Vui lòng nhập tên nhân vật!", true);
        const tag = $id("hhd-char-tag").value.trim();
        const aliases = ($id("hhd-char-aliases") && $id("hhd-char-aliases").value.trim()) || "";
        const clothing = $id("hhd-char-clothing").value.trim();
        const fileInput = $id("hhd-char-file");
        let b64 = "";
        let ext = ".png";

        if (fileInput && fileInput.files && fileInput.files[0]) {
          const file = fileInput.files[0];
          const dot = file.name.lastIndexOf(".");
          if (dot >= 0) ext = file.name.slice(dot);
          b64 = await new Promise((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result || ""));
            reader.readAsDataURL(file);
          });
        }

        try {
          btnAddChar.disabled = true;
          const res = await apiJson("/api/hhd/character-bank", "POST", {
            name,
            tag,
            aliases,
            clothing,
            image_base64: b64,
            image_ext: ext,
          });
          state.characters = res.characters || [];
          if (res.character && res.character.id) {
            state.selectedCharIds.add(res.character.id);
          }
          $id("hhd-char-name").value = "";
          $id("hhd-char-tag").value = "";
          if ($id("hhd-char-aliases")) $id("hhd-char-aliases").value = "";
          $id("hhd-char-clothing").value = "";
          if (fileInput) fileInput.value = "";
          renderCharacterBank();
          refreshAutoCharBars();
          showToast(`Đã lưu nhân vật "${name}" vào Ngân hàng!`);
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnAddChar.disabled = false;
        }
      };
    }

    // Soạn cảnh chuẩn Muse 0-2s / 2-5s / 5-8s / 8-10s + End frame
    const btnComposeScene = $id("hhd-btn-compose-scene");
    if (btnComposeScene) {
      btnComposeScene.onclick = () => {
        const s02 = $id("hhd-s-02").value.trim();
        const s25 = $id("hhd-s-25").value.trim();
        const s58 = $id("hhd-s-58").value.trim();
        const s810 = $id("hhd-s-810").value.trim();
        const sEnd = $id("hhd-s-end").value.trim();
        const ratio = $id("hhd-compose-ratio").value || "9:16";

        if (!s02 && !s25 && !s58 && !s810) {
          return showToast("Hãy nhập ít nhất 1 phân đoạn hành động theo mốc giây!", true);
        }

        const segs = [`Create an exactly 10-second cinematic scene, vertical/horizontal ${ratio}.`];
        if (s02) segs.push(`0–2 seconds: ${s02}`);
        if (s25) segs.push(`2–5 seconds: ${s25}`);
        if (s58) segs.push(`5–8 seconds: ${s58}`);
        if (s810) segs.push(`8–10 seconds: ${s810}`);
        if (sEnd) segs.push(`End frame: ${sEnd}`);
        segs.push("No subtitles, no watermark, natural lip sync and physics.");

        const fullLine = formatPromptWithLocks(
          segs.join(" "),
          getSelectedTemplate(),
          getSelectedCharacters(),
          ""
        );

        const outBox = $id("hhd-composed-prompts");
        outBox.value = (outBox.value.trim() ? outBox.value.trim() + "\n" : "") + fullLine;
        $id("hhd-s-02").value = "";
        $id("hhd-s-25").value = "";
        $id("hhd-s-58").value = "";
        $id("hhd-s-810").value = "";
        $id("hhd-s-end").value = "";
        showToast("Đã ghép mốc giây + Khóa Style + Nhân vật vào danh sách kịch bản!");
      };
    }

    // Khóa hàng loạt các dòng có sẵn trong ô kết quả
    const btnApplyBulkLocks = $id("hhd-btn-apply-locks-bulk");
    if (btnApplyBulkLocks) {
      btnApplyBulkLocks.onclick = () => {
        const outBox = $id("hhd-composed-prompts");
        const lines = outBox.value
          .split(/\r?\n/)
          .map((l) => l.trim())
          .filter(Boolean);
        if (!lines.length) return showToast("Ô danh sách prompt đang trống!", true);
        const tpl = getSelectedTemplate();
        const chars = getSelectedCharacters();
        const ratio = $id("hhd-compose-ratio").value || "9:16";
        outBox.value = lines.map((ln) => formatPromptWithLocks(ln, tpl, chars, ratio)).join("\n");
        showToast(`Đã khóa Style & Nhân vật cho ${lines.length} cảnh!`);
      };
    }

    // Đưa sang Tạo Video / Single Chat / Nạp thẳng Hàng Đợi
    const btnToVideo = $id("hhd-btn-send-to-video");
    if (btnToVideo) {
      btnToVideo.onclick = () => sendPromptsToStudioTab("video", $id("hhd-composed-prompts").value);
    }

    const btnToFilm = $id("hhd-btn-send-to-film");
    if (btnToFilm) {
      btnToFilm.onclick = () => sendPromptsToStudioTab("film", $id("hhd-composed-prompts").value);
    }

    const btnPushQueue = $id("hhd-btn-push-queue-direct");
    if (btnPushQueue) {
      btnPushQueue.onclick = async () => {
        const lines = $id("hhd-composed-prompts")
          .value.split(/\r?\n/)
          .map((x) => x.trim())
          .filter(Boolean);
        if (!lines.length) return showToast("Chưa có prompt nào để nạp!", true);
        const chars = getSelectedCharacters();
        const refs = chars.map((c) => c.ref).filter(Boolean);
        const ratio = $id("hhd-compose-ratio").value || "9:16";
        const tpl = getSelectedTemplate();
        try {
          btnPushQueue.disabled = true;
          const res = await apiJson("/api/hhd/push-tasks", "POST", {
            prompts: lines,
            refs,
            ratio,
            duration: 10,
            chain_mode: lines.length > 1,
            title: tpl ? tpl.name : "HHD_Scene",
          });
          showToast(`Đã nạp thẳng ${res.added_count} cảnh (kèm ${refs.length} ảnh nhân vật) vào Hàng đợi Tạo Video!`);
          triggerNativeRefresh();
          const navVid = document.querySelector('.nav[data-view="video"]');
          if (navVid) navVid.click();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnPushQueue.disabled = false;
        }
      };
    }
  }

  function sendPromptsToStudioTab(targetView, rawText) {
    const clean = (rawText || "").trim();
    if (!clean) return showToast("Chưa có nội dung prompt để chuyển!", true);
    if (targetView === "film") {
      const box = $id("film-prompts-input");
      if (box) {
        box.value = (box.value.trim() ? box.value.trim() + "\n" : "") + clean;
        box.dispatchEvent(new Event("input", { bubbles: true }));
      }
      const nav = document.querySelector('.nav[data-view="film"]');
      if (nav) nav.click();
      showToast("Đã chuyển bộ prompt sang Single Chat!");
    } else {
      const box = $id("video-prompts");
      if (box) {
        box.value = (box.value.trim() ? box.value.trim() + "\n" : "") + clean;
        box.dispatchEvent(new Event("input", { bubbles: true }));
      }
      const nav = document.querySelector('.nav[data-view="video"]');
      if (nav) nav.click();
      showToast("Đã chuyển bộ prompt sang tab Tạo video!");
    }
  }

  // ===========================================================================
  // 3. THANH QUICK STYLE LOCK NGAY TRONG TAB TẠO VIDEO & SINGLE CHAT
  // ===========================================================================

  function injectQuickStyleBars() {
    const targets = [
      { textareaId: "video-prompts", barId: "hhd-qbar-video" },
      { textareaId: "film-prompts-input", barId: "hhd-qbar-film" },
    ];

    targets.forEach(({ textareaId, barId }) => {
      const ta = $id(textareaId);
      if (!ta || $id(barId)) return;

      const bar = document.createElement("div");
      bar.id = barId;
      bar.className = "hhd-quick-bar";
      bar.innerHTML = `
        <select class="hhd-style-dropdown"></select>
        <button type="button" class="btn-mini hhd-apply-quick">🔒 Khóa Style vào Prompt</button>
        <button type="button" class="btn-mini hhd-goto-bank" style="border-color:rgba(212,175,55,0.5);color:#fbbf24;background:rgba(212,175,55,0.12);">🎨 Ngân hàng Nhân vật</button>
      `;
      ta.parentNode.insertBefore(bar, ta);

      const sel = bar.querySelector(".hhd-style-dropdown");
      bar.querySelector(".hhd-apply-quick").onclick = () => {
        const tplId = sel.value;
        if (!tplId) return showToast("Hãy chọn 1 Phong cách trong danh sách trước!", true);
        const tpl = state.templates.find((t) => t.template_id === tplId);
        if (!tpl) return;
        const lines = ta.value
          .split(/\r?\n/)
          .map((l) => l.trim())
          .filter(Boolean);
        if (!lines.length) {
          ta.value = `STYLE LOCK: ${tpl.style_lock_text} `;
        } else {
          ta.value = lines
            .map((ln) => (ln.includes("STYLE LOCK:") ? ln : formatPromptWithLocks(ln, tpl, getSelectedCharacters(), "")))
            .join("\n");
        }
        ta.dispatchEvent(new Event("input", { bubbles: true }));
        showToast(`Đã áp dụng phong cách "${tpl.name}"!`);
      };

      bar.querySelector(".hhd-goto-bank").onclick = () => {
        const nav = document.querySelector('.nav[data-view="style-bank"]');
        if (nav) nav.click();
      };
    });
  }

  // ===========================================================================
  // 3B. THANH TỰ ĐỘNG BẮT TÊN NHÂN VẬT & RÚT ẢNH TỪ KHO THEO TỪNG PROMPT
  // ===========================================================================

  const autoCharState = {
    enabled: true,
    carry_over_pronouns: true,
    loaded: false,
    timers: {},
  };

  async function loadAutoCharConfig() {
    try {
      const res = await apiJson("/api/hhd/char-auto-match/config");
      if (res && res.config) {
        autoCharState.enabled = Boolean(res.config.enabled);
        autoCharState.carry_over_pronouns = Boolean(res.config.carry_over_pronouns);
        autoCharState.loaded = true;
      }
    } catch (_) {}
    refreshAutoCharBars();
  }

  async function updateAutoCharConfig(patch) {
    Object.assign(autoCharState, patch);
    syncAutoCharToggleCheckboxes();
    try {
      const res = await apiJson("/api/hhd/char-auto-match/config", "POST", patch);
      if (res && res.config) {
        autoCharState.enabled = Boolean(res.config.enabled);
        autoCharState.carry_over_pronouns = Boolean(res.config.carry_over_pronouns);
      }
    } catch (e) {
      showToast(e.message, true);
    }
    refreshAutoCharBars();
  }

  function syncAutoCharToggleCheckboxes() {
    document.querySelectorAll(".hhd-autochar-enable-chk").forEach((el) => {
      el.checked = autoCharState.enabled;
    });
    document.querySelectorAll(".hhd-autochar-pronoun-chk").forEach((el) => {
      el.checked = autoCharState.carry_over_pronouns;
      el.disabled = !autoCharState.enabled;
    });
  }

  function insertTextAtCursor(ta, textToInsert) {
    if (!ta) return;
    const start = ta.selectionStart ?? ta.value.length;
    const end = ta.selectionEnd ?? ta.value.length;
    const before = ta.value.slice(0, start);
    const after = ta.value.slice(end);
    const needSpaceBefore = before.length > 0 && !/\s$/.test(before);
    const needSpaceAfter = after.length > 0 && !/^\s/.test(after);
    const chunk = (needSpaceBefore ? " " : "") + textToInsert + (needSpaceAfter ? " " : "");
    ta.value = before + chunk + after;
    const newPos = before.length + chunk.length;
    ta.focus();
    ta.setSelectionRange(newPos, newPos);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  }

  const AUTO_CHAR_TARGETS = [
    { textareaId: "video-prompts", wrapId: "hhd-autochar-video", kind: "video" },
    { textareaId: "set-prompt", wrapId: "hhd-autochar-set", kind: "video" },
    { textareaId: "film-prompts-input", wrapId: "hhd-autochar-film", kind: "video" },
    { textareaId: "image-prompts", wrapId: "hhd-autochar-image", kind: "image" },
    { textareaId: "hhd-composed-prompts", wrapId: "hhd-autochar-composed", kind: "video" },
  ];

  function renderQuickCharInsertPills(containerEl, ta) {
    if (!containerEl) return;
    const chars = state.characters || [];
    if (!chars.length) {
      containerEl.innerHTML = `<span style="font-size:11px;color:#94a3b8;">Kho chưa có nhân vật — bấm <b>🎨 Quản lý Kho NV</b> để thêm ảnh + tên một lần, các lần sau gõ tên là tự gắn ảnh!</span>`;
      return;
    }
    containerEl.innerHTML =
      `<span style="font-size:11px;color:#94a3b8;margin-right:2px;">Chèn nhanh tên:</span>` +
      chars
        .map((c) => {
          const avatar = c.ref
            ? `<img src="/api/refs/${encodeURIComponent(c.ref)}" style="width:16px;height:16px;border-radius:50%;object-fit:cover;vertical-align:middle;margin-right:4px;">`
            : "🧑 ";
          const aliasesHint = Array.isArray(c.aliases) && c.aliases.length ? ` (Biệt danh: ${c.aliases.join(", ")})` : "";
          return `<button type="button" class="hhd-char-insert-pill" data-insert-name="${escHtml(c.name)}" title="Bấm để chèn '${escHtml(c.name)}' vào con trỏ${escHtml(aliasesHint)}" style="display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;border:1px solid rgba(56,189,248,0.38);background:rgba(15,23,42,0.8);color:#e0f2fe;font-size:11px;cursor:pointer;">${avatar}${escHtml(c.name)}</button>`;
        })
        .join("");

    containerEl.querySelectorAll(".hhd-char-insert-pill").forEach((btn) => {
      btn.onclick = () => insertTextAtCursor(ta, btn.dataset.insertName || "");
    });
  }

  async function runAutoCharPreviewForTarget(target) {
    const ta = $id(target.textareaId);
    const wrap = $id(target.wrapId);
    if (!ta || !wrap) return;
    const previewBox = wrap.querySelector(".hhd-autochar-preview");
    if (!previewBox) return;

    if (!autoCharState.enabled) {
      previewBox.innerHTML = `<span style="font-size:11px;color:#64748b;">⏸ Đang tắt tự động bắt tên nhân vật từ Kho.</span>`;
      return;
    }

    const lines = (ta.value || "")
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean);

    if (!lines.length) {
      const maxCap = target.kind === "video" ? 7 : 8;
      previewBox.innerHTML = `<span style="font-size:11px;color:#94a3b8;">💡 Nhập hoặc dán hàng loạt Prompt có tên nhân vật (VD: <i>"Minh bước vào..."</i>) → Tool tự rút đúng ảnh từ Kho gắn cho từng dòng (tối đa ${maxCap} ảnh NV/${target.kind === "video" ? "video" : "lượt ảnh"}).</span>`;
      return;
    }

    try {
      const res = await apiJson("/api/hhd/char-auto-match/preview", "POST", {
        prompts: lines.slice(0, 120),
        kind: target.kind,
        carry_over_pronouns: autoCharState.carry_over_pronouns,
      });
      const scenes = res.scenes || [];
      const hitCnt = res.matched_scenes || 0;
      if (hitCnt === 0) {
        previewBox.innerHTML = `<span style="font-size:11px;color:#94a3b8;">🔍 Đã quét ${lines.length} cảnh: Chưa thấy nhắc tên nhân vật nào trong Kho (các cảnh sẽ tạo tự do không khóa mặt).</span>`;
        return;
      }

      const sceneBadges = scenes
        .filter((sc) => sc.matched_characters && sc.matched_characters.length > 0)
        .slice(0, 18)
        .map((sc) => {
          const chips = sc.matched_characters
            .map((mc) => {
              const isCarry = mc.source === "pronoun_carryover";
              const hasImg = Boolean(mc.ref);
              const icon = hasImg ? "🖼" : "📝";
              const carryTag = isCarry ? " (đại từ)" : "";
              const wTag = mc.wardrobe_label ? `:${mc.wardrobe_label}` : "";
              return `<span style="color:${hasImg ? "#6ee7b7" : "#fde68a"};">${icon} ${escHtml(mc.name)}${escHtml(wTag)}${carryTag}</span>`;
            })
            .join(", ");
          const overWarn =
            sc.overflow_text_only && sc.overflow_text_only.length
              ? ` <span style="color:#fbbf24;" title="Vượt trần ${res.max_refs} ảnh của Muse -> nhân vật phụ chuyển sang mô tả chữ">⚠️+${sc.overflow_text_only.length} chữ</span>`
              : "";
          return `<span style="display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:6px;background:rgba(6,78,59,0.38);border:1px solid rgba(16,185,129,0.35);font-size:11px;color:#e2e8f0;"><b>Cảnh ${sc.scene_no}:</b> ${chips}${overWarn}</span>`;
        })
        .join("");

      const moreCount = hitCnt > 18 ? `<span style="font-size:11px;color:#94a3b8;">+${hitCnt - 18} cảnh khác...</span>` : "";
      previewBox.innerHTML = `
        <div style="font-size:11.5px;color:#34d399;font-weight:700;margin-bottom:4px;">
          🎯 Tự bắt thành công ${hitCnt}/${lines.length} cảnh — Khi bấm Thêm vào hàng đợi, ảnh từng nhân vật sẽ tự động đính kèm chuẩn xác:
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:5px;">${sceneBadges}${moreCount}</div>
      `;
    } catch (_) {}
  }

  function scheduleAutoCharPreview(target) {
    clearTimeout(autoCharState.timers[target.wrapId]);
    autoCharState.timers[target.wrapId] = setTimeout(() => {
      runAutoCharPreviewForTarget(target);
    }, 260);
  }

  function injectAutoCharacterBars() {
    AUTO_CHAR_TARGETS.forEach((target) => {
      const ta = $id(target.textareaId);
      if (!ta || $id(target.wrapId)) return;

      const box = document.createElement("div");
      box.id = target.wrapId;
      box.style.cssText =
        "margin:6px 0 8px;padding:8px 10px;border-radius:10px;background:rgba(15,23,42,0.72);border:1px solid rgba(16,185,129,0.32);display:flex;flex-direction:column;gap:6px;";
      box.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
            <label style="display:inline-flex;align-items:center;gap:6px;margin:0;font-size:12px;font-weight:700;color:#6ee7b7;cursor:pointer;">
              <input type="checkbox" class="hhd-autochar-enable-chk" ${autoCharState.enabled ? "checked" : ""}>
              🎯 Tự lấy ảnh Nhân Vật từ Kho khi Prompt nhắc tên
            </label>
            <label style="display:inline-flex;align-items:center;gap:5px;margin:0;font-size:11.5px;color:#cbd5e1;cursor:pointer;" title="Nếu cảnh sau chỉ viết 'Anh ấy / Cô ấy / Họ...' mà không lặp lại tên riêng, tự động giữ nhân vật của cảnh liền trước">
              <input type="checkbox" class="hhd-autochar-pronoun-chk" ${autoCharState.carry_over_pronouns ? "checked" : ""}>
              ↪ Kế thừa đại từ (anh ấy/cô ấy)
            </label>
          </div>
          <button type="button" class="btn-mini hhd-autochar-open-bank" style="padding:3px 8px;font-size:11px;border-color:rgba(212,175,55,0.45);color:#fbbf24;background:rgba(212,175,55,0.12);cursor:pointer;border-radius:6px;">
            🎨 Quản lý Kho NV
          </button>
        </div>
        <div class="hhd-autochar-pills" style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;"></div>
        <div class="hhd-autochar-preview"></div>
      `;

      ta.parentNode.insertBefore(box, ta);

      box.querySelector(".hhd-autochar-enable-chk").onchange = (ev) => {
        updateAutoCharConfig({ enabled: Boolean(ev.target.checked) });
      };
      box.querySelector(".hhd-autochar-pronoun-chk").onchange = (ev) => {
        updateAutoCharConfig({ carry_over_pronouns: Boolean(ev.target.checked) });
      };
      box.querySelector(".hhd-autochar-open-bank").onclick = () => {
        const nav = document.querySelector('.nav[data-view="style-bank"]');
        if (nav) nav.click();
      };

      renderQuickCharInsertPills(box.querySelector(".hhd-autochar-pills"), ta);
      ta.addEventListener("input", () => scheduleAutoCharPreview(target));
      runAutoCharPreviewForTarget(target);
    });
  }

  function refreshAutoCharBars() {
    syncAutoCharToggleCheckboxes();
    AUTO_CHAR_TARGETS.forEach((target) => {
      const wrap = $id(target.wrapId);
      const ta = $id(target.textareaId);
      if (!wrap || !ta) return;
      renderQuickCharInsertPills(wrap.querySelector(".hhd-autochar-pills"), ta);
      scheduleAutoCharPreview(target);
    });
  }

  // ===========================================================================
  // 4. ĐỒNG BỘ HHD AUTOMATION & NHẬP TÀI KHOẢN HÀNG LOẠT (#view-accounts)
  // ===========================================================================

  let accMetaMap = {};
  let accSelectedIds = new Set();
  let accLiveLogPollTimer = null;
  let unifiedEditAccId = "";

  function isCommercialRuntimeUi() {
    return Boolean($id("k94-topbar-lic-pill"));
  }

  function ensureUnifiedAccountDialog() {
    if ($id("hhd-unified-acc-dialog")) return $id("hhd-unified-acc-dialog");
    const dlg = document.createElement("dialog");
    dlg.id = "hhd-unified-acc-dialog";
    dlg.style.maxWidth = "640px";
    dlg.style.width = "calc(100vw - 28px)";
    dlg.innerHTML = `
      <div class="modal" style="padding:20px 22px;">
        <div class="section-head" style="margin-bottom:12px;">
          <h2 id="hhd-uni-acc-title" style="font-size:17px;color:#38bdf8;">🌐 Thêm &amp; Cập Nhật Tài Khoản Muse AI</h2>
          <button type="button" class="icon-btn" id="hhd-uni-acc-close">✕</button>
        </div>

        <div id="hhd-uni-single-fields">
          <label style="margin-bottom:10px;">👤 Tên tài khoản:
            <input id="hhd-uni-acc-name" placeholder="vd: muse-1 hoặc email đăng nhập muse.ai">
          </label>
        </div>

        <label style="margin-bottom:12px;">🌐 Proxy (Áp dụng riêng cho tài khoản / đợt nhập này):
          <input id="hhd-uni-acc-proxy" placeholder="Không bắt buộc — ip:port hoặc ip:port:user:pass">
        </label>

        <div style="font-size:12px;font-weight:700;color:#cbd5e1;margin-bottom:7px;">Cách thêm / cập nhật:</div>

        <label class="hhd-acc-mode-option is-selected" data-mode-card="manual_browser">
          <input type="radio" name="hhd-uni-acc-mode" value="manual_browser" checked style="margin-top:3px;">
          <div>
            <strong style="color:#4ade80;font-size:13px;">🌐 Đăng nhập thủ công (mở trình duyệt &amp; tự hút Cookie)</strong>
            <div class="hint" style="margin:3px 0 0;line-height:1.45;">
              Tool mở trình duyệt profile riêng của tài khoản (qua proxy bên trên nếu có) → bạn tự đăng nhập <b>muse.ai</b> (kể cả mã OTP) → tool <b>tự phát hiện cookie <code>hatch_sess</code></b>, tự sao lưu vào kho an toàn, đóng cửa sổ và kiểm tra phiên thật (chờ tối đa 5 phút).
            </div>
          </div>
        </label>

        <label class="hhd-acc-mode-option" data-mode-card="single_cookie">
          <input type="radio" name="hhd-uni-acc-mode" value="single_cookie" style="margin-top:3px;">
          <div>
            <strong style="color:#38bdf8;font-size:13px;">🍪 Dán cookie đơn</strong>
            <div class="hint" style="margin:3px 0 0;line-height:1.45;">
              Dán cookie muse.ai có sẵn: chuỗi <code>hatch_sess=...; ...</code>, mảng JSON từ Cookie-Editor hoặc nội dung <code>cookies.txt</code>. Tool tự chuẩn hóa <code>__Host-</code>, nạp vào profile riêng, lưu kho dự phòng rồi tự kiểm tra.
            </div>
          </div>
        </label>

        <label class="hhd-acc-mode-option" data-mode-card="bulk_cookie" id="hhd-uni-bulk-mode-card">
          <input type="radio" name="hhd-uni-acc-mode" value="bulk_cookie" style="margin-top:3px;">
          <div>
            <strong style="color:#fbbf24;font-size:13px;">📄 Thêm hàng loạt từ file cookie (mỗi dòng 1 tài khoản)</strong>
            <div class="hint" style="margin:3px 0 0;line-height:1.45;">
              MỖI DÒNG 1 tài khoản: cookie (<code>name=value;</code> hoặc JSON 1 dòng), <code>tên|cookie</code>, <code>tên|cookie|proxy</code>, hoặc file mua sẵn <code>email|mật khẩu|2fa|cookie|</code> (lấy tên = email, chỉ lấy cột cookie, không lưu mật khẩu). Tool tạo tài khoản, nạp cookie + kiểm tra LẦN LƯỢT.
            </div>
          </div>
        </label>

        <div id="hhd-uni-cookie-box" class="hidden" style="margin-top:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;">
            <span style="font-size:11.5px;color:#94a3b8;font-weight:700;" id="hhd-uni-cookie-lbl">Nội dung Cookie:</span>
            <label class="file-button" style="margin:0;padding:4px 10px;font-size:11.5px;cursor:pointer;">
              📂 Chọn file (.txt / .json)
              <input type="file" id="hhd-uni-cookie-file" accept=".txt,.json,text/plain,application/json" hidden>
            </label>
          </div>
          <textarea id="hhd-uni-cookie-text" rows="5" style="margin:0;font-family:Consolas,monospace;font-size:11.5px;"
            placeholder="hatch_sess=...; ...&#10;hoặc [{&quot;name&quot;: &quot;hatch_sess&quot;, &quot;value&quot;: &quot;...&quot;}, ...]&#10;hoặc email@hotmail.com|pass|2fa|hatch_sess=...|"></textarea>
        </div>

        <div class="modal-actions" style="margin-top:16px;">
          <button type="button" class="btn secondary" id="hhd-uni-acc-cancel">✕ Hủy</button>
          <button type="button" class="btn primary" id="hhd-uni-acc-submit" style="background:linear-gradient(135deg,#16a34a,#059669);color:#fff;font-weight:800;padding:9px 18px;">
            🌐 Thêm &amp; Mở Trình Duyệt
          </button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);

    const syncModeUi = () => {
      const modeVal = dlg.querySelector('input[name="hhd-uni-acc-mode"]:checked')?.value || "manual_browser";
      dlg.querySelectorAll(".hhd-acc-mode-option").forEach((lbl) => {
        lbl.classList.toggle("is-selected", lbl.dataset.modeCard === modeVal);
      });
      const singleBox = $id("hhd-uni-single-fields");
      if (singleBox) singleBox.classList.toggle("hidden", modeVal === "bulk_cookie");
      const ckBox = $id("hhd-uni-cookie-box");
      if (ckBox) ckBox.classList.toggle("hidden", modeVal === "manual_browser");
      const subBtn = $id("hhd-uni-acc-submit");
      if (subBtn) {
        if (modeVal === "manual_browser") {
          subBtn.textContent = unifiedEditAccId ? "🌐 Lưu & Mở Trình Duyệt Đăng Nhập Lại" : "🌐 Thêm & Mở Trình Duyệt";
          subBtn.style.background = "linear-gradient(135deg,#16a34a,#059669)";
        } else if (modeVal === "single_cookie") {
          subBtn.textContent = unifiedEditAccId ? "🍪 Cập Nhật Cookie / Proxy & Kiểm Tra" : "🍪 Nạp Cookie & Kiểm Tra Phiên";
          subBtn.style.background = "linear-gradient(135deg,#0284c7,#2563eb)";
        } else {
          subBtn.textContent = "📥 Nạp Hàng Loạt & Kiểm Tra Lần Lượt";
          subBtn.style.background = "linear-gradient(135deg,#d97706,#ea580c)";
        }
      }
    };

    dlg.querySelectorAll('input[name="hhd-uni-acc-mode"]').forEach((r) => {
      r.onchange = syncModeUi;
    });

    const fInp = $id("hhd-uni-cookie-file");
    if (fInp) {
      fInp.onchange = async () => {
        if (!fInp.files || !fInp.files[0]) return;
        const txt = await fInp.files[0].text();
        const ta = $id("hhd-uni-cookie-text");
        if (ta) ta.value = (ta.value.trim() ? ta.value.trim() + "\n" : "") + txt.trim();
        fInp.value = "";
      };
    }

    const closeFn = () => dlg.close();
    $id("hhd-uni-acc-close").onclick = closeFn;
    $id("hhd-uni-acc-cancel").onclick = closeFn;

    $id("hhd-uni-acc-submit").onclick = async () => {
      const subBtn = $id("hhd-uni-acc-submit");
      const modeVal = dlg.querySelector('input[name="hhd-uni-acc-mode"]:checked')?.value || "manual_browser";
      const nameVal = ($id("hhd-uni-acc-name")?.value || "").trim();
      const proxyVal = ($id("hhd-uni-acc-proxy")?.value || "").trim();
      const ckText = ($id("hhd-uni-cookie-text")?.value || "").trim();

      if (modeVal === "bulk_cookie" && !ckText) {
        return showToast("Vui lòng dán danh sách tài khoản/cookie hoặc bấm 📂 Chọn file!", true);
      }
      if (modeVal === "single_cookie" && !ckText && !unifiedEditAccId) {
        return showToast("Vui lòng dán Cookie muse.ai hoặc chọn file Cookie!", true);
      }

      try {
        subBtn.disabled = true;
        const res = await apiJson("/api/hhd/accounts/add-unified", "POST", {
          mode: modeVal,
          account_id: unifiedEditAccId,
          name: nameVal,
          proxy: proxyVal,
          cookie: ckText,
          bulk_text: ckText,
        });
        dlg.close();
        if (modeVal === "bulk_cookie") {
          showToast(`📥 Đã tiếp nhận: Thêm mới ${res.added} nick, cập nhật ${res.updated} nick — đang nạp & kiểm tra lần lượt trên bảng nhật ký!`);
        } else {
          showToast(res.message || "✅ Đã thực hiện thành công!", res.valid === false);
        }
        triggerNativeRefresh();
        pollAccountLiveLogs();
      } catch (e) {
        showToast(e.message, true);
      } finally {
        subBtn.disabled = false;
      }
    };

    dlg.__syncModeUi = syncModeUi;
    return dlg;
  }

  function openUnifiedAccountModal(initialMode = "manual_browser", editAccount = null) {
    const dlg = ensureUnifiedAccountDialog();
    unifiedEditAccId = editAccount ? String(editAccount.id || "") : "";
    const titleEl = $id("hhd-uni-acc-title");
    if (titleEl) {
      titleEl.textContent = editAccount
        ? `🍪 Cập Nhật Tài Khoản: ${editAccount.name || editAccount.id}`
        : "🌐 Thêm Tài Khoản Muse AI";
    }
    const bulkCard = $id("hhd-uni-bulk-mode-card");
    if (bulkCard) bulkCard.classList.toggle("hidden", Boolean(editAccount));

    const nameInp = $id("hhd-uni-acc-name");
    const proxyInp = $id("hhd-uni-acc-proxy");
    const ckTa = $id("hhd-uni-cookie-text");
    const meta = editAccount ? accMetaMap[editAccount.id] || editAccount : null;
    if (nameInp) nameInp.value = meta ? meta.name || "" : "";
    if (proxyInp) proxyInp.value = meta ? meta.proxy || "" : "";
    if (ckTa) ckTa.value = "";

    const targetRadio = dlg.querySelector(`input[name="hhd-uni-acc-mode"][value="${initialMode}"]`);
    if (targetRadio) targetRadio.checked = true;
    if (typeof dlg.__syncModeUi === "function") dlg.__syncModeUi();
    if (typeof dlg.showModal === "function") dlg.showModal();
  }

  function syncAccountSelectionUi() {
    const validIds = new Set(Object.keys(accMetaMap));
    Array.from(accSelectedIds).forEach((id) => {
      if (!validIds.has(id)) accSelectedIds.delete(id);
    });
    const cnt = accSelectedIds.size;
    const delBtn = $id("hhd-acc-btn-del-selected");
    if (delBtn) {
      delBtn.disabled = cnt === 0;
      delBtn.textContent = `🗑 Xóa Đã Chọn (${cnt})`;
      delBtn.style.background = cnt > 0 ? "linear-gradient(135deg,#e11d48,#be123c)" : "";
      delBtn.style.color = cnt > 0 ? "#fff" : "#fda4af";
    }
    const chkAll = $id("hhd-acc-chk-all");
    if (chkAll) {
      const total = validIds.size;
      chkAll.checked = total > 0 && cnt === total;
    }
  }

  function decorateAccountTableRows() {
    const tbody = $id("account-rows");
    if (!tbody) return;
    tbody.querySelectorAll("tr").forEach((tr) => {
      const anyBtn = tr.querySelector("button[data-id]");
      if (!anyBtn) return;
      const accId = anyBtn.dataset.id;
      const meta = accMetaMap[accId];
      const firstTd = tr.cells[0];
      if (firstTd && !firstTd.querySelector(".hhd-acc-row-chk")) {
        const strongEl = firstTd.querySelector("strong");
        if (strongEl) {
          const chk = document.createElement("input");
          chk.type = "checkbox";
          chk.className = "hhd-acc-row-chk";
          chk.dataset.id = accId;
          chk.checked = accSelectedIds.has(accId);
          chk.style.cssText = "width:15px;height:15px;margin-right:8px;vertical-align:middle;cursor:pointer;";
          chk.onchange = () => {
            if (chk.checked) accSelectedIds.add(accId);
            else accSelectedIds.delete(accId);
            syncAccountSelectionUi();
          };
          strongEl.parentNode.insertBefore(chk, strongEl);
        }
      } else if (firstTd) {
        const chk = firstTd.querySelector(".hhd-acc-row-chk");
        if (chk) chk.checked = accSelectedIds.has(accId);
      }

      if (firstTd && meta) {
        let pills = firstTd.querySelector(".hhd-acc-meta-pills");
        if (!pills) {
          pills = document.createElement("div");
          pills.className = "hhd-acc-meta-pills";
          firstTd.appendChild(pills);
        }
        const stNorm = String(meta.auth_status || "").toLowerCase();
        const stBadge =
          stNorm === "valid"
            ? `<span class="hhd-acc-pill vault">✅ Hoạt động</span>`
            : stNorm === "expired"
            ? `<span class="hhd-acc-pill" style="border-color:rgba(244,63,94,0.5);color:#fda4af;">⚠️ Hết hạn phiên</span>`
            : `<span class="hhd-acc-pill">⏳ ${escHtml(meta.auth_status || "Chưa kiểm tra")}</span>`;
        const vaultBadge =
          meta.vault_cookies > 0
            ? `<span class="hhd-acc-pill vault" title="Đã tự động hút & sao lưu ${meta.vault_cookies} cookie sống vào kho dự phòng Auto-Heal">💾 Kho: ${meta.vault_cookies} cookie</span>`
            : "";
        const proxyBadge = meta.proxy
          ? `<span class="hhd-acc-pill proxy" title="${escHtml(meta.proxy)}">🌐 Proxy riêng</span>`
          : `<span class="hhd-acc-pill">🌐 IP gốc</span>`;
        const checkedBadge = meta.checked_label
          ? `<span class="hhd-acc-pill">🕒 Kiểm tra: ${escHtml(meta.checked_label)}</span>`
          : "";
        const doneCnt = Number(meta.daily_done_count || 0);
        const qOn = Boolean(window.__hhdAccDailyLimitOn);
        const qMax = Number(window.__hhdAccDailyLimitVal || 20);
        let quotaBadge = "";
        if (qOn && qMax > 0) {
          if (doneCnt >= qMax) {
            quotaBadge = `<span class="hhd-acc-pill" style="border-color:#ef4444;background:rgba(239,68,68,0.18);color:#fca5a5;font-weight:800;" title="Đã chạy đủ hạn mức hôm nay — hệ thống tự động xoay sang nick khác">⏸ Đủ lượt: ${doneCnt}/${qMax}</span>`;
          } else if (doneCnt >= Math.max(1, Math.floor(qMax * 0.8))) {
            quotaBadge = `<span class="hhd-acc-pill" style="border-color:#f59e0b;background:rgba(245,158,11,0.18);color:#fde68a;font-weight:800;" title="Sắp chạm hạn mức đặt trước">⚡ Sắp hết lượt: ${doneCnt}/${qMax}</span>`;
          } else {
            quotaBadge = `<span class="hhd-acc-pill vault" title="Số lượt video hoàn tất hôm nay / Hạn mức tự xoay nick">🎬 Hôm nay: ${doneCnt}/${qMax} lượt</span>`;
          }
        } else {
          quotaBadge = `<span class="hhd-acc-pill" title="Số video đã tạo hôm nay (Đang tắt giới hạn tự xoay lượt)">🎬 Hôm nay: ${doneCnt} lượt</span>`;
        }
        const sig = `${stNorm}|${meta.vault_cookies}|${meta.proxy}|${meta.checked_label}|${doneCnt}|${qOn}|${qMax}`;
        if (pills.dataset.sig !== sig) {
          pills.dataset.sig = sig;
          pills.innerHTML = `${stBadge}${quotaBadge}${vaultBadge}${proxyBadge}${checkedBadge}`;
        }
      }

      const actionsDiv = tr.querySelector(".row-actions") || anyBtn.parentElement;
      if (actionsDiv && !actionsDiv.querySelector(".hhd-row-cookie-btn")) {
        const btnCookie = document.createElement("button");
        btnCookie.type = "button";
        btnCookie.className = "small-action hhd-row-cookie-btn";
        btnCookie.style.cssText = "border-color:#d97706;background:rgba(217,119,6,0.2);color:#fde68a;";
        btnCookie.textContent = "🍪 Cookie / Proxy";
        btnCookie.title = "Dán cập nhật Cookie mới hoặc gán Proxy cho tài khoản này";
        btnCookie.onclick = (e) => {
          e.stopPropagation();
          openUnifiedAccountModal("single_cookie", { id: accId, ...(accMetaMap[accId] || {}) });
        };

        const btnCopyCk = document.createElement("button");
        btnCopyCk.type = "button";
        btnCopyCk.className = "small-action hhd-row-copyck-btn";
        btnCopyCk.style.cssText = "border-color:#0284c7;background:rgba(2,132,199,0.2);color:#7dd3fc;";
        btnCopyCk.textContent = "📋 Copy Cookie";
        btnCopyCk.title = "Sao chép bộ Cookie JSON sống đã tự hút của tài khoản này vào Clipboard";
        btnCopyCk.onclick = async (e) => {
          e.stopPropagation();
          try {
            btnCopyCk.disabled = true;
            const r = await apiJson(`/api/hhd/accounts/${encodeURIComponent(accId)}/export-cookie?fmt=json`);
            await navigator.clipboard.writeText(r.text || "");
            showToast(`📋 Đã copy ${r.cookie_count} Cookie sống của '${r.name}' vào bộ nhớ tạm!`);
          } catch (err) {
            showToast(err.message, true);
          } finally {
            btnCopyCk.disabled = false;
          }
        };

        const btnClearCache = document.createElement("button");
        btnClearCache.type = "button";
        btnClearCache.className = "small-action hhd-row-clear-cache-btn";
        btnClearCache.style.cssText = "border-color:#10b981;background:rgba(16,185,129,0.16);color:#6ee7b7;";
        btnClearCache.textContent = "🧹 Xoá Cache";
        btnClearCache.title = "Xoá cache trình duyệt bị kẹt nhưng vẫn GIỮ NGUYÊN đăng nhập";
        btnClearCache.onclick = async (e) => {
          e.stopPropagation();
          try {
            btnClearCache.disabled = true;
            const r = await apiJson(`/api/hhd/accounts/${encodeURIComponent(accId)}/clear-cache`, "POST", {});
            showToast(r.message || "Đã xoá cache (giữ nguyên đăng nhập)!");
          } catch (err) { showToast(err.message, true); }
          finally { btnClearCache.disabled = false; }
        };

        const btnClearCookies = document.createElement("button");
        btnClearCookies.type = "button";
        btnClearCookies.className = "small-action hhd-row-clear-cookie-btn";
        btnClearCookies.style.cssText = "border-color:#f43f5e;background:rgba(244,63,94,0.16);color:#fda4af;";
        btnClearCookies.textContent = "🍪 Xoá Cookie";
        btnClearCookies.title = "Xoá sạch cookie của nick này để đăng nhập lại";
        btnClearCookies.onclick = async (e) => {
          e.stopPropagation();
          if (!confirm("Xoá sạch Cookie của tài khoản này? Anh sẽ cần đăng nhập lại.")) return;
          try {
            btnClearCookies.disabled = true;
            const r = await apiJson(`/api/hhd/accounts/${encodeURIComponent(accId)}/clear-cookies`, "POST", {});
            showToast(r.message || "Đã xoá cookie!");
          } catch (err) { showToast(err.message, true); }
          finally { btnClearCookies.disabled = false; }
        };

        const btnTestProxy = document.createElement("button");
        btnTestProxy.type = "button";
        btnTestProxy.className = "small-action hhd-row-test-proxy-btn";
        btnTestProxy.style.cssText = "border-color:#38bdf8;background:rgba(56,189,248,0.15);color:#7dd3fc;";
        btnTestProxy.textContent = "🌐 Kiểm Proxy";
        btnTestProxy.title = "Kiểm tra Proxy đa nguồn (không báo nhầm nếu chặn trang xem IP)";
        btnTestProxy.onclick = async (e) => {
          e.stopPropagation();
          try {
            btnTestProxy.disabled = true;
            btnTestProxy.textContent = "⏳...";
            const r = await apiJson(`/api/hhd/accounts/${encodeURIComponent(accId)}/test-proxy`, "POST", {});
            if (r.ok) {
              showToast(`✅ Proxy OK${r.ip ? " · IP: " + r.ip : ""} · TZ: ${r.timezone || "America/New_York"}${r.note ? " (" + r.note + ")" : ""}`);
            } else {
              showToast(`❌ ${r.error || "Proxy không kết nối được"}`, true);
            }
          } catch (err) { showToast(err.message, true); }
          finally { btnTestProxy.disabled = false; btnTestProxy.textContent = "🌐 Kiểm Proxy"; }
        };

        actionsDiv.insertBefore(btnTestProxy, actionsDiv.firstChild);
        actionsDiv.insertBefore(btnClearCookies, actionsDiv.firstChild);
        actionsDiv.insertBefore(btnClearCache, actionsDiv.firstChild);
        actionsDiv.insertBefore(btnCopyCk, actionsDiv.firstChild);
        actionsDiv.insertBefore(btnCookie, actionsDiv.firstChild);
      }
    });
    syncAccountSelectionUi();
  }

  async function pollAccountLiveLogs() {
    const consoleEl = $id("hhd-acc-live-console");
    if (!consoleEl) return;
    try {
      const res = await apiJson("/api/hhd/accounts/live-logs?limit=45");
      const syncBtn = $id("hhd-btn-sync-external");
      if (syncBtn && res.is_commercial) {
        syncBtn.remove();
      }
      accMetaMap = {};
      (res.accounts || []).forEach((a) => {
        accMetaMap[a.id] = a;
      });
      window.__hhdAccDailyLimitOn = Boolean(res.daily_limit_enabled);
      window.__hhdAccDailyLimitVal = Number(res.daily_video_limit || 20);
      const qChk = $id("hhd-acc-qrot-enabled");
      const qInp = $id("hhd-acc-qrot-limit");
      if (qChk && document.activeElement !== qChk && !qChk.dataset.dirty) {
        qChk.checked = window.__hhdAccDailyLimitOn;
      }
      if (qInp && document.activeElement !== qInp && !qInp.dataset.dirty) {
        qInp.value = String(window.__hhdAccDailyLimitVal);
      }
      decorateAccountTableRows();

      const logs = res.logs || [];
      const sig = logs.map((l) => l.id).join(",");
      if (consoleEl.dataset.sig !== sig) {
        const wasNearBottom = consoleEl.scrollHeight - consoleEl.scrollTop - consoleEl.clientHeight < 48;
        consoleEl.dataset.sig = sig;
        if (!logs.length) {
          consoleEl.innerHTML = `<div class="hhd-acc-console-line">[Sẵn sàng] Bấm 🌐 Đăng nhập trình duyệt hoặc 🍪 Thêm bằng Cookie để xem tiến trình tự hút Cookie trực tiếp tại đây...</div>`;
        } else {
          consoleEl.innerHTML = logs
            .map(
              (l) =>
                `<div class="hhd-acc-console-line ${escHtml(l.level || "info")}">[${escHtml(l.time)}] ${escHtml(l.message)}</div>`
            )
            .join("");
        }
        if (wasNearBottom) {
          consoleEl.scrollTop = consoleEl.scrollHeight;
        }
      }
    } catch (_) {}
  }

  function injectAccountSyncToolbar() {
    const viewAcc = $id("view-accounts");
    if (!viewAcc || $id("hhd-account-sync-card")) return;

    ensureUnifiedAccountDialog();
    const isCom = isCommercialRuntimeUi();

    // Nâng cấp luôn nút "+ Thêm tài khoản" gốc để mở Hộp thoại Hợp nhất 3-trong-1
    const nativeAddBtn = $id("open-manager-account");
    if (nativeAddBtn) {
      nativeAddBtn.onclick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        openUnifiedAccountModal("manual_browser", null);
      };
    }

    const statsEl = $id("account-stats");
    const card = document.createElement("section");
    card.id = "hhd-account-sync-card";
    card.className = "card";
    card.style.cssText =
      "margin-bottom:16px;border:1.5px solid rgba(56,189,248,0.4);background:linear-gradient(145deg, rgba(15,23,42,0.96), rgba(9,15,28,0.98));";
    card.innerHTML = `
      <div class="hhd-acc-hero-grid">
        <button type="button" class="hhd-acc-hero-btn browser" id="hhd-btn-hero-browser">
          🌐 Đăng Nhập Thủ Công (Mở Trình Duyệt &amp; Tự Hút Cookie)
        </button>
        <button type="button" class="hhd-acc-hero-btn cookie" id="hhd-btn-hero-cookie">
          🍪 Thêm Bằng Cookie / Nhập File Hàng Loạt
        </button>
      </div>

      <div class="hhd-acc-mgmt-bar">
        <div class="hhd-acc-mgmt-group">
          <label class="check" style="margin:0;font-size:12px;font-weight:700;color:#e2e8f0;">
            <input type="checkbox" id="hhd-acc-chk-all" style="width:15px;height:15px;">
            <span>Chọn tất cả</span>
          </label>
          <button type="button" class="btn secondary" id="hhd-acc-btn-enable-all" style="padding:5px 10px;font-size:11.5px;">☑ Bật Tất Cả</button>
          <button type="button" class="btn secondary" id="hhd-acc-btn-disable-all" style="padding:5px 10px;font-size:11.5px;">☒ Tắt Tất Cả</button>
          <button type="button" class="btn primary" id="hhd-acc-btn-check-all" style="padding:5px 11px;font-size:11.5px;background:#0284c7;color:#fff;font-weight:700;">🔎 Kiểm Tra Tất Cả</button>
          <button type="button" class="btn secondary" id="hhd-acc-btn-close-browsers" style="padding:5px 10px;font-size:11.5px;border-color:rgba(244,63,94,0.5);color:#fda4af;">🛑 Đóng Trình Duyệt &amp; Dọn Temp</button>
        </div>
        <div class="hhd-acc-mgmt-group">
          ${
            !isCom
              ? `<button type="button" class="btn secondary" id="hhd-btn-sync-external" style="padding:5px 10px;font-size:11.5px;border-color:#34d399;color:#34d399;font-weight:700;" title="Kéo nhanh các tài khoản & kho cookies.json đang hoạt động từ thư mục HHD Automation sang HHD Muse">
                  🔄 Đồng Bộ 1-Click HHD Automation
                 </button>`
              : ""
          }
          <button type="button" class="btn secondary" id="hhd-acc-btn-export-all" style="padding:5px 10px;font-size:11.5px;border-color:#a78bfa;color:#ddd6fe;" title="Xuất toàn bộ Cookie sống của dàn tài khoản ra file .TXT (tên|cookie|proxy) để sao lưu hoặc mang sang máy khác">📤 Xuất Cookie Sống</button>
          <button type="button" class="btn secondary" id="hhd-btn-diagnostics" style="padding:5px 10px;font-size:11.5px;">🩺 Sức Khỏe Nick</button>
          <button type="button" class="btn secondary" id="hhd-acc-btn-del-selected" disabled style="padding:5px 10px;font-size:11.5px;border-color:rgba(244,63,94,0.45);color:#fda4af;">🗑 Xóa Đã Chọn (0)</button>
        </div>
      </div>

      <div id="hhd-acc-qrot-bar" style="margin:0 0 10px 0;padding:9px 12px;border-radius:9px;background:rgba(234,179,8,0.1);border:1px solid rgba(250,204,21,0.38);display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <label class="check" style="margin:0;display:inline-flex;align-items:center;gap:7px;font-size:12.5px;font-weight:800;color:#fde047;cursor:pointer;">
          <input type="checkbox" id="hhd-acc-qrot-enabled" style="width:16px;height:16px;accent-color:#eab308;">
          <span>🔄 Tự xoay đổi tài khoản khi đạt số lượt đặt trước / ngày</span>
        </label>
        <div style="display:inline-flex;align-items:center;gap:7px;flex-wrap:wrap;">
          <span style="font-size:12px;color:#cbd5e1;font-weight:700;">Số lượt tối đa / nick:</span>
          <input type="number" id="hhd-acc-qrot-limit" min="1" max="1000" value="20" style="width:74px;height:30px;margin:0;padding:3px 8px;text-align:center;font-weight:800;font-size:12.5px;">
          <button type="button" class="btn primary" id="hhd-acc-qrot-save" style="padding:5px 12px;font-size:11.5px;background:linear-gradient(135deg,#ca8a04,#d97706);color:#fff;font-weight:800;">
            💾 Lưu Hạn Mức Xoay Nick
          </button>
        </div>
      </div>

      <div id="hhd-acc-live-console" class="hhd-acc-console" aria-live="polite">
        <div class="hhd-acc-console-line">[Đang tải nhật ký phiên Muse AI...]</div>
      </div>

      <div id="hhd-account-health" class="hhd-health-panel hidden" style="margin-top:10px;" aria-live="polite"></div>
    `;

    if (statsEl && statsEl.nextSibling) {
      statsEl.parentNode.insertBefore(card, statsEl.nextSibling);
    } else {
      viewAcc.appendChild(card);
    }

    $id("hhd-btn-hero-browser").onclick = () => openUnifiedAccountModal("manual_browser", null);
    $id("hhd-btn-hero-cookie").onclick = () => openUnifiedAccountModal("single_cookie", null);

    const qRotChk = $id("hhd-acc-qrot-enabled");
    const qRotInp = $id("hhd-acc-qrot-limit");
    const qRotSave = $id("hhd-acc-qrot-save");
    if (qRotChk) qRotChk.onchange = () => { qRotChk.dataset.dirty = "1"; };
    if (qRotInp) qRotInp.oninput = () => { qRotInp.dataset.dirty = "1"; };
    if (qRotSave) {
      qRotSave.onclick = async () => {
        try {
          qRotSave.disabled = true;
          const en = Boolean(qRotChk?.checked);
          const lim = Math.max(1, Number(qRotInp?.value || 20));
          const r = await apiJson("/api/hhd/accounts/quota-rotation", "POST", {
            daily_limit_enabled: en,
            daily_video_limit: lim,
          });
          if (qRotChk) delete qRotChk.dataset.dirty;
          if (qRotInp) delete qRotInp.dataset.dirty;
          window.__hhdAccDailyLimitOn = Boolean(r.daily_limit_enabled);
          window.__hhdAccDailyLimitVal = Number(r.daily_video_limit || lim);
          // Đồng bộ luôn sang ô Cài đặt chung để 2 nơi khớp 100%
          const sChk = $id("daily-limit-enabled");
          const sInp = $id("daily-video-limit");
          if (sChk) sChk.checked = window.__hhdAccDailyLimitOn;
          if (sInp) sInp.value = String(window.__hhdAccDailyLimitVal);
          decorateAccountTableRows();
          triggerNativeRefresh();
          showToast(
            r.daily_limit_enabled
              ? `✅ Đã BẬT tự xoay đổi tài khoản khi đủ ${r.daily_video_limit} lượt/nick/ngày!`
              : "⏸ Đã TẮT giới hạn lượt/ngày (các nick chạy không giới hạn)."
          );
        } catch (e) {
          showToast(e.message, true);
        } finally {
          qRotSave.disabled = false;
        }
      };
    }

    const chkAll = $id("hhd-acc-chk-all");
    if (chkAll) {
      chkAll.onchange = () => {
        if (chkAll.checked) {
          Object.keys(accMetaMap).forEach((id) => accSelectedIds.add(id));
        } else {
          accSelectedIds.clear();
        }
        decorateAccountTableRows();
      };
    }

    $id("hhd-acc-btn-enable-all").onclick = async () => {
      try {
        await apiJson("/api/hhd/accounts/bulk-toggle", "POST", { enabled: true });
        triggerNativeRefresh();
        pollAccountLiveLogs();
      } catch (e) {
        showToast(e.message, true);
      }
    };

    $id("hhd-acc-btn-disable-all").onclick = async () => {
      try {
        await apiJson("/api/hhd/accounts/bulk-toggle", "POST", { enabled: false });
        triggerNativeRefresh();
        pollAccountLiveLogs();
      } catch (e) {
        showToast(e.message, true);
      }
    };

    $id("hhd-acc-btn-check-all").onclick = async () => {
      const btn = $id("hhd-acc-btn-check-all");
      try {
        btn.disabled = true;
        const selArr = Array.from(accSelectedIds);
        const r = await apiJson("/api/hhd/accounts/check-all", "POST", { ids: selArr });
        showToast(`🔎 Đang kiểm tra phiên thật lần lượt cho ${r.count} tài khoản — theo dõi trên bảng nhật ký xanh!`);
        pollAccountLiveLogs();
      } catch (e) {
        showToast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };

    $id("hhd-acc-btn-close-browsers").onclick = async () => {
      const btn = $id("hhd-acc-btn-close-browsers");
      try {
        btn.disabled = true;
        const r = await apiJson("/api/hhd/accounts/close-browsers", "POST", {});
        showToast(`🛑 Đã đóng trình duyệt & dọn sạch cache temp cho ${r.cleaned_profiles || 0} profile!`);
        triggerNativeRefresh();
        pollAccountLiveLogs();
      } catch (e) {
        showToast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };

    $id("hhd-acc-btn-export-all").onclick = async () => {
      const btn = $id("hhd-acc-btn-export-all");
      try {
        btn.disabled = true;
        btn.textContent = "⏳ Đang trích xuất...";
        const r = await apiJson("/api/hhd/accounts/export-all-cookies?fmt=pipe");
        if (!r.count || !r.text) {
          showToast("Chưa có tài khoản nào lưu sẵn Cookie sống!", true);
          return;
        }
        const blob = new Blob([r.text], { type: "text/plain;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `Muse_Cookies_Backup_${new Date().toISOString().slice(0, 10)}.txt`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 5000);
        showToast(`📤 Đã xuất thành công ${r.count} bộ Cookie sống ra file .TXT!`);
      } catch (e) {
        showToast(e.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "📤 Xuất Cookie Sống";
      }
    };

    $id("hhd-acc-btn-del-selected").onclick = async () => {
      const ids = Array.from(accSelectedIds);
      if (!ids.length) return;
      if (!confirm(`Xóa ${ids.length} tài khoản Muse đã tích chọn khỏi danh sách?`)) return;
      try {
        const r = await apiJson("/api/hhd/accounts/bulk-delete", "POST", { ids });
        accSelectedIds.clear();
        showToast(`🗑 Đã xóa ${r.deleted} tài khoản đã chọn.`);
        triggerNativeRefresh();
        pollAccountLiveLogs();
      } catch (e) {
        showToast(e.message, true);
      }
    };

    const syncBtn = $id("hhd-btn-sync-external");
    if (syncBtn) {
      syncBtn.onclick = async () => {
        try {
          syncBtn.disabled = true;
          syncBtn.textContent = "⏳ Đang hút nick & cookie...";
          const res = await apiJson("/api/hhd/accounts/sync-external", "POST", {});
          showToast(
            `🎉 Đồng bộ hoàn tất! Phát hiện ${res.discovered} nick · Thêm mới ${res.added} nick · Đang nạp & xác thực ${res.cookies_injected} bộ Cookie sống!`
          );
          setTimeout(triggerNativeRefresh, 900);
          pollAccountLiveLogs();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          syncBtn.disabled = false;
          syncBtn.textContent = "🔄 Đồng Bộ 1-Click HHD Automation";
        }
      };
    }

    $id("hhd-btn-diagnostics").onclick = () => {
      const p = $id("hhd-account-health");
      if (p) p.classList.remove("hidden");
      loadAccountDiagnostics(true);
    };

    // Bắt sự kiện render lại bảng tài khoản của manager.js để gắn huy hiệu Kho Cookie & nút Cookie/Copy tức thì
    const accRowsEl = $id("account-rows");
    if (accRowsEl && !accRowsEl.__hhdRowObs) {
      const rowObs = new MutationObserver(() => decorateAccountTableRows());
      rowObs.observe(accRowsEl, { childList: true, subtree: false });
      accRowsEl.__hhdRowObs = rowObs;
    }

    // Chuyển nút "Sửa / Cookie" gốc sang Hộp thoại Hợp nhất 3-trong-1 có đầy đủ Proxy
    document.addEventListener(
      "click",
      (ev) => {
        const editBtn = ev.target.closest('[data-action="edit-account"]');
        if (editBtn && editBtn.dataset.id) {
          ev.preventDefault();
          ev.stopPropagation();
          const aid = editBtn.dataset.id;
          openUnifiedAccountModal("single_cookie", { id: aid, ...(accMetaMap[aid] || {}) });
        }
      },
      true
    );

    if (!accLiveLogPollTimer) {
      accLiveLogPollTimer = setInterval(() => {
        const vAcc = $id("view-accounts");
        const dlgOpen = Boolean($id("hhd-unified-acc-dialog")?.open);
        if ((vAcc && !vAcc.classList.contains("hidden")) || dlgOpen) {
          pollAccountLiveLogs();
        }
      }, 2400);
    }
    pollAccountLiveLogs();
  }

  function healthStateLabel(value) {
    if (value === "ready") return "Sẵn sàng";
    if (value === "warning") return "Cần kiểm tra";
    return "Không nên chạy";
  }

  async function loadAccountDiagnostics(showMessage = false) {
    const panel = $id("hhd-account-health");
    const btn = $id("hhd-btn-diagnostics");
    if (!panel) return;
    try {
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Đang chẩn đoán…";
      }
      panel.innerHTML = `<div class="hhd-health-empty">Đang đọc trạng thái tài khoản và lịch sử tác vụ…</div>`;
      const res = await apiJson("/api/hhd/diagnostics");
      const sum = res.summary || {};
      panel.innerHTML = `
        <div class="hhd-health-summary">
          <strong>Sức khỏe Account Pool</strong>
          <span class="hhd-health-chip ready">${sum.ready || 0} sẵn sàng</span>
          <span class="hhd-health-chip warning">${sum.warning || 0} cần kiểm tra</span>
          <span class="hhd-health-chip blocked">${sum.blocked || 0} không nên chạy</span>
        </div>
        <div class="hhd-health-grid">
          ${(res.accounts || []).map((a) => `
            <article class="hhd-health-account ${escHtml(a.state)}" data-account-id="${escHtml(a.id)}">
              <div class="hhd-health-head">
                <strong title="${escHtml(a.name)}">${escHtml(a.name)}</strong>
                <span class="hhd-health-score">${Number(a.score || 0)}/100</span>
              </div>
              <div class="hhd-health-state">${healthStateLabel(a.state)}</div>
              <div class="hhd-health-reason">${escHtml((a.reasons || []).join(" · "))}</div>
              <div class="hhd-health-meta">${a.recent_jobs || 0} job gần đây · ${a.recent_failures || 0} lỗi · ${a.has_proxy ? "có proxy" : "không proxy"}</div>
            </article>
          `).join("") || `<div class="hhd-health-empty">Chưa có tài khoản Muse.</div>`}
        </div>
        <p class="hint hhd-health-note">Lỗi khu vực, hết phiên, hết credit và policy được xem là lỗi vĩnh viễn: hệ thống không nên retry liên tục.</p>
      `;
      if (showMessage) showToast(`Chẩn đoán xong: ${sum.ready || 0}/${sum.total || 0} tài khoản sẵn sàng.`);
    } catch (e) {
      panel.innerHTML = `<div class="hhd-health-error" role="alert">Không thể chẩn đoán: ${escHtml(e.message)}</div>`;
      if (showMessage) showToast(e.message, true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Kiểm tra sức khỏe";
      }
    }
  }

  // ===========================================================================
  // 5. XƯỞNG HẬU KỲ VIDEO ĐA NĂNG & CLONE ĐỐI THỦ / SRT -> MUSE (#view-postprod)
  // ===========================================================================

  let syncTrimtextVideoInfo = null;
  let updateTrimCalc = null;
  let parseTimeToSec = null;
  let formatSecToMinSec = null;

  async function loadPostprodState() {
    try {
      const res = await apiJson("/api/hhd/postprod/state");
      state.ppHistory = res.history || [];
      state.ppLibrary = res.library_videos || [];
      renderPostprodHistory();
      renderPostprodLibraryPicker();
    } catch (e) {
      console.warn("[HHD PostProd] State warning:", e);
    }
  }

  function renderPostprodSelectedVideos() {
    const box = $id("hhd-pp-video-list");
    if (!box) return;
    if (!state.ppVideos || !state.ppVideos.length) {
      box.innerHTML = `<div class="hint" style="padding:12px;text-align:center;">Chưa chọn video nào. Bấm "📂 Chọn Video từ máy tính" hoặc chọn nhanh từ Thư viện bên dưới.</div>`;
      if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
      return;
    }
    const selIdx = Math.min(Math.max(0, state.ppSelectedTrimIndex || 0), state.ppVideos.length - 1);
    state.ppSelectedTrimIndex = selIdx;

    box.innerHTML = state.ppVideos
      .map(
        (v, i) => {
          const isSelected = i === selIdx;
          return `
      <div class="hhd-file-row pp-vid-row" data-idx="${i}" style="cursor:pointer;transition:all 0.15s ease;${isSelected ? 'border:1.5px solid #38bdf8;background:rgba(56,189,248,0.12);box-shadow:0 0 10px rgba(56,189,248,0.25);' : ''}">
        <span style="color:#94a3b8;width:24px;">#${i + 1}</span>
        <span class="fname" title="${escHtml(v.path)}" style="${isSelected ? 'color:#38bdf8;font-weight:700;' : ''}">${escHtml(v.name)}</span>
        ${v.duration ? `<span class="fdur" style="${isSelected ? 'color:#4ade80;font-weight:700;' : ''}">${v.duration}s</span>` : ""}
        ${isSelected ? `<span style="background:#0284c7;color:#fff;font-size:10px;padding:1px 6px;border-radius:4px;font-weight:700;">Đang chọn cắt</span>` : `<span class="text-btn pp-sel-btn" data-idx="${i}" style="font-size:11px;color:#94a3b8;padding:2px 6px;" title="Chọn video này để Cắt & Chèn chữ">Chọn cắt</span>`}
        <div style="display:flex;gap:4px;margin-left:auto;">
          <button type="button" class="icon-btn pp-up" data-idx="${i}" title="Lên">▲</button>
          <button type="button" class="icon-btn pp-down" data-idx="${i}" title="Xuống">▼</button>
          <button type="button" class="icon-btn pp-rm" data-idx="${i}" title="Bỏ">✕</button>
        </div>
      </div>`;
        }
      )
      .join("");

    box.querySelectorAll(".pp-vid-row").forEach((row) => {
      row.onclick = (e) => {
        if (e.target.closest(".pp-up") || e.target.closest(".pp-down") || e.target.closest(".pp-rm")) return;
        state.ppSelectedTrimIndex = Number(row.dataset.idx);
        renderPostprodSelectedVideos();
        if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
      };
    });

    box.querySelectorAll(".pp-up").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        const i = Number(b.dataset.idx);
        if (i > 0) {
          [state.ppVideos[i - 1], state.ppVideos[i]] = [state.ppVideos[i], state.ppVideos[i - 1]];
          if (state.ppSelectedTrimIndex === i) state.ppSelectedTrimIndex = i - 1;
          else if (state.ppSelectedTrimIndex === i - 1) state.ppSelectedTrimIndex = i;
          renderPostprodSelectedVideos();
          if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
        }
      };
    });
    box.querySelectorAll(".pp-down").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        const i = Number(b.dataset.idx);
        if (i < state.ppVideos.length - 1) {
          [state.ppVideos[i + 1], state.ppVideos[i]] = [state.ppVideos[i], state.ppVideos[i + 1]];
          if (state.ppSelectedTrimIndex === i) state.ppSelectedTrimIndex = i + 1;
          else if (state.ppSelectedTrimIndex === i + 1) state.ppSelectedTrimIndex = i;
          renderPostprodSelectedVideos();
          if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
        }
      };
    });
    box.querySelectorAll(".pp-rm").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        const i = Number(b.dataset.idx);
        state.ppVideos.splice(i, 1);
        if (state.ppSelectedTrimIndex >= state.ppVideos.length) {
          state.ppSelectedTrimIndex = Math.max(0, state.ppVideos.length - 1);
        }
        renderPostprodSelectedVideos();
        if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
      };
    });
    if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
  }

  function renderPostprodLibraryPicker() {
    const sel = $id("hhd-pp-lib-select");
    if (!sel) return;
    let html = `<option value="">-- Hoặc thêm nhanh video đã render từ Thư viện Muse (${state.ppLibrary.length}) --</option>`;
    if (state.ppHistory && state.ppHistory.length) {
      html += `<optgroup label="🎬 Video Thành Phẩm Hậu Kỳ (Đã Ghép / Đã Cắt gần đây)">`;
      state.ppHistory.slice(0, 30).forEach((h) => {
        html += `<option value="${escHtml(h.path)}">[HẬU KỲ] ${escHtml(h.name)} (${h.duration || 0}s)</option>`;
      });
      html += `</optgroup>`;
    }
    if (state.ppLibrary && state.ppLibrary.length) {
      html += `<optgroup label="🎨 Video từ Thư viện Muse AI (${state.ppLibrary.length})">`;
      state.ppLibrary.forEach((v) => {
        html += `<option value="${escHtml(v.path)}">${escHtml(v.name)} · ${escHtml(v.prompt || "")}</option>`;
      });
      html += `</optgroup>`;
    }
    sel.innerHTML = html;
  }

  function renderPostprodHistory() {
    const list = $id("hhd-pp-history");
    if (!list) return;
    if (!state.ppHistory.length) {
      list.innerHTML = `<div class="hint" style="padding:18px;text-align:center;">Chưa có video hậu kỳ nào. Các video sau khi Ghép / Lặp / Khớp Audio / Cắt sẽ hiển thị tại đây và tự động lưu vào Thư viện!</div>`;
      return;
    }
    list.innerHTML = state.ppHistory
      .map((it, idx) => {
        const streamUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(it.path)}`;
        return `
        <div class="card" style="padding:12px;margin-bottom:10px;background:rgba(15,23,42,0.75);border:1px solid rgba(56,189,248,0.22);">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
            <div>
              <span class="hhd-tag">${escHtml(it.mode || "hậu kỳ")}</span>
              <strong style="display:block;font-size:13px;color:#f8fafc;margin-top:4px;">${escHtml(it.name)}</strong>
            </div>
            <span class="fdur" style="color:#34d399;font-weight:700;">${it.duration || 0}s</span>
          </div>
          <video controls preload="metadata" src="${streamUrl}" style="width:100%;max-height:210px;border-radius:8px;background:#000;"></video>
          <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;">
            <button type="button" class="btn secondary hhd-edit-postprod" data-idx="${idx}" style="flex:1;min-width:105px;padding:6px;font-size:11.5px;border-color:rgba(212,175,55,0.6);color:#fde047;" title="Nạp video này vào Tab Cắt & Chèn chữ để cắt tiếp">✂️ Cắt / Chỉnh sửa</button>
            <button type="button" class="btn secondary hhd-open-path" data-path="${escHtml(it.path)}" style="flex:1;min-width:85px;padding:6px;font-size:11.5px;" title="Mở trực tiếp thư mục chứa file trên máy">📂 Mở thư mục</button>
            <button type="button" class="btn primary hhd-download-mp4" data-path="${escHtml(it.path)}" data-name="${escHtml(it.name)}" style="flex:1;min-width:85px;padding:6px;font-size:11.5px;font-weight:700;" title="Tải trực tiếp video về máy qua trình duyệt (Siêu nhanh, không treo)">⬇ Tải MP4</button>
            <button type="button" class="btn secondary hhd-save-mp4" data-path="${escHtml(it.path)}" data-name="${escHtml(it.name)}" style="padding:6px 10px;font-size:11.5px;border-color:rgba(56,189,248,0.4);color:#38bdf8;" title="Lưu nhanh bản sao vào thư mục Downloads">💾 Lưu máy</button>
            <button type="button" class="btn secondary hhd-del-postprod" data-path="${escHtml(it.path)}" data-name="${escHtml(it.name)}" style="padding:6px 10px;font-size:11.5px;border-color:rgba(239,68,68,0.4);color:#f87171;" title="Xóa video khỏi đĩa và danh sách hậu kỳ">🗑️ Xóa</button>
          </div>
        </div>`;
      })
      .join("");

    list.querySelectorAll(".hhd-edit-postprod").forEach((btn) => {
      btn.onclick = () => {
        const it = state.ppHistory[Number(btn.dataset.idx)];
        if (!it) return;
        state.ppVideos = [{ path: it.path, name: it.name, duration: it.duration || 0 }];
        state.ppSelectedTrimIndex = 0;
        renderPostprodSelectedVideos();
        switchPostprodTab("trimtext");
        if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
        const endInput = $id("hhd-tt-trim-end");
        if (endInput && it.duration && typeof formatSecToMinSec === "function") {
          endInput.value = formatSecToMinSec(it.duration);
          if (typeof updateTrimCalc === "function") updateTrimCalc();
        }
        showToast(`🎬 Đã nạp "${it.name}" vào Xưởng cắt đoạn & chèn chữ!`);
      };
    });

    list.querySelectorAll(".hhd-del-postprod").forEach((btn) => {
      btn.onclick = async () => {
        const p = btn.dataset.path;
        const n = btn.dataset.name || "video";
        if (!confirm(`Bạn có chắc chắn muốn xóa vĩnh viễn video "${n}" khỏi đĩa và danh sách thành phẩm hậu kỳ không?`)) return;
        try {
          btn.disabled = true;
          btn.textContent = "⏳ Đang xóa...";
          const res = await apiJson("/api/hhd/postprod/delete-item", "POST", { path: p, name: n });
          if (res && res.ok) {
            state.ppHistory = res.history || [];
            renderPostprodHistory();
            renderPostprodLibraryPicker();
            showToast(`🗑️ Đã xóa video "${n}" thành công!`);
          } else {
            showToast((res && res.message) || "Không thể xóa video", true);
          }
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btn.disabled = false;
        }
      };
    });

    list.querySelectorAll(".hhd-open-path").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const res = await apiJson("/api/open-path", "POST", { path: btn.dataset.path });
          if (res && res.message) showToast(res.message);
        } catch (e) {
          showToast(e.message || "Không thể mở thư mục", true);
        }
      };
    });

    list.querySelectorAll(".hhd-download-mp4").forEach((btn) => {
      btn.onclick = () => {
        const p = btn.dataset.path;
        const n = btn.dataset.name || "video.mp4";
        if (!p) return;
        const dlUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(p)}&download=1`;
        const a = document.createElement("a");
        a.href = dlUrl;
        a.download = n;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        showToast(`⬇ Đang tải "${n}" về máy...`);
      };
    });

    list.querySelectorAll(".hhd-save-mp4").forEach((btn) => {
      btn.onclick = async () => {
        const oldHtml = btn.innerHTML;
        try {
          btn.disabled = true;
          btn.textContent = "⏳ Đang lưu...";
          const r = await apiJson("/api/hhd/save-file-as", "POST", {
            path: btn.dataset.path,
            suggested_name: btn.dataset.name || "",
            reveal: true,
          });
          if (r && r.saved_path) {
            showToast(`✅ Đã lưu thành công về máy: ${r.saved_path}`);
          }
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btn.disabled = false;
          btn.innerHTML = oldHtml;
        }
      };
    });
  }

  function switchPostprodTab(mode) {
    state.ppMode = mode;
    document.querySelectorAll(".hhd-subtab").forEach((b) => {
      b.classList.toggle("active", b.dataset.ppMode === mode);
    });
    const isClone = mode === "clone";
    const mediaCommon = $id("hhd-pp-common-videos");
    if (mediaCommon) mediaCommon.classList.toggle("hidden", isClone);
    ["merge", "loop", "fitaudio", "trim", "trimtext", "clone"].forEach((m) => {
      const p = $id(`hhd-pp-panel-${m}`);
      if (p) p.classList.toggle("hidden", m !== mode);
    });
    if (mode === "trimtext" && typeof syncTrimtextVideoInfo === "function") {
      syncTrimtextVideoInfo();
    }
  }

  function bindPostprodEvents() {
    document.querySelectorAll(".hhd-subtab").forEach((btn) => {
      btn.onclick = () => switchPostprodTab(btn.dataset.ppMode);
    });

    // Chọn video từ máy tính qua hộp thoại Windows
    const btnPickVid = $id("hhd-pp-pick-videos");
    if (btnPickVid) {
      btnPickVid.onclick = async () => {
        try {
          const res = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "video", multiple: true });
          if (res.files && res.files.length) {
            state.ppVideos.push(...res.files);
            renderPostprodSelectedVideos();
          }
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    // Upload video fallback (nếu mở trên trình duyệt từ xa) — tự sắp xếp theo tên tự nhiên (1, 2, ..., 10, 15)
    const upVid = $id("hhd-pp-upload-videos");
    if (upVid) {
      upVid.onchange = async () => {
        const sortedFiles = Array.from(upVid.files || []).sort((a, b) =>
          String(a.name || "").localeCompare(String(b.name || ""), undefined, { numeric: true, sensitivity: "base" })
        );
        for (const f of sortedFiles) {
          const fd = new FormData();
          fd.append("file", f);
          const r = await fetch("/api/hhd/postprod/upload", { method: "POST", body: fd });
          const d = await r.json();
          if (d.ok && d.file) state.ppVideos.push(d.file);
        }
        upVid.value = "";
        renderPostprodSelectedVideos();
      };
    }

    const libSel = $id("hhd-pp-lib-select");
    if (libSel) {
      libSel.onchange = () => {
        const p = libSel.value;
        if (!p) return;
        let item = (state.ppHistory || []).find((x) => x.path === p);
        if (!item) item = (state.ppLibrary || []).find((x) => x.path === p);
        if (!item) {
          const fn = p.split(/[\\/]/).pop() || "Video";
          item = { path: p, name: fn, duration: 0 };
        }
        if (!state.ppVideos.some((x) => x.path === item.path)) {
          state.ppVideos.push({ path: item.path, name: item.name, duration: item.duration || 0 });
          state.ppSelectedTrimIndex = state.ppVideos.length - 1;
        } else {
          const foundIdx = state.ppVideos.findIndex((x) => x.path === item.path);
          if (foundIdx >= 0) state.ppSelectedTrimIndex = foundIdx;
        }
        renderPostprodSelectedVideos();
        if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
        showToast(`Đã thêm "${item.name}" vào danh sách!`);
        libSel.value = "";
      };
      // Thêm nút 1-Click nạp trọn bộ phân cảnh của đợt mới nhất đúng thứ tự #1 -> #N
      if (libSel.parentElement && !$id("hhd-pp-add-latest-batch")) {
        const batchWrap = document.createElement("div");
        batchWrap.style.cssText = "display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;";
        batchWrap.innerHTML = `
          <button type="button" class="btn secondary" id="hhd-pp-load-latest-merged" style="font-size:12px;padding:6px 10px;border-color:rgba(212,175,55,0.7);color:#fde047;" title="Nạp video vừa ghép/cắt gần nhất vào tab Cắt đoạn & Chèn chữ">
            🎬 Nạp Video vừa Ghép để Cắt ngay
          </button>
          <button type="button" class="btn secondary" id="hhd-pp-add-latest-batch" style="font-size:12px;padding:6px 10px;border-color:#0284c7;color:#38bdf8;">
            📥 Nạp trọn đợt mới nhất (Chuẩn thứ tự Cảnh #1 → #N)
          </button>
          <button type="button" class="btn secondary" id="hhd-pp-sort-asc" style="font-size:12px;padding:6px 10px;">
            🔢 Sắp xếp lại danh sách (#1 → #N)
          </button>
        `;
        libSel.parentElement.appendChild(batchWrap);

        const btnLoadMerged = $id("hhd-pp-load-latest-merged");
        if (btnLoadMerged) {
          btnLoadMerged.onclick = () => {
            if (!state.ppHistory || !state.ppHistory.length) {
              return showToast("Chưa có video hậu kỳ nào trong lịch sử!", true);
            }
            const latest = state.ppHistory[0];
            state.ppVideos = [{ path: latest.path, name: latest.name, duration: latest.duration || 0 }];
            state.ppSelectedTrimIndex = 0;
            renderPostprodSelectedVideos();
            switchPostprodTab("trimtext");
            if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
            const endInput = $id("hhd-tt-trim-end");
            if (endInput && latest.duration && typeof formatSecToMinSec === "function") {
              endInput.value = formatSecToMinSec(latest.duration);
              if (typeof updateTrimCalc === "function") updateTrimCalc();
            }
            showToast(`🎬 Đã nạp "${latest.name}" để cắt và chèn chữ ngay!`);
          };
        }

        const btnBatch = $id("hhd-pp-add-latest-batch");
        if (btnBatch) {
          btnBatch.onclick = () => {
            const scenes = (state.ppLibrary || []).filter(
              (x) => x.batch_id && x.batch_id !== "MERGED" && x.batch_id !== "hhd_postprod"
            );
            if (!scenes.length) return showToast("Chưa có phân cảnh nào trong Thư viện!", true);
            const targetBatch = scenes[0].batch_id;
            const batchClips = scenes
              .filter((x) => x.batch_id === targetBatch)
              .sort((a, b) => (Number(a.seq) || 0) - (Number(b.seq) || 0));
            state.ppVideos = batchClips.map((c) => ({ path: c.path, name: c.name, duration: 0 }));
            state.ppSelectedTrimIndex = 0;
            renderPostprodSelectedVideos();
            if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
            showToast(`Đã nạp ${batchClips.length} phân cảnh đợt ${targetBatch} theo đúng thứ tự #1 → #${batchClips.length}!`);
          };
        }

        const btnSortAsc = $id("hhd-pp-sort-asc");
        if (btnSortAsc) {
          btnSortAsc.onclick = () => {
            if (state.ppVideos.length < 2) return;
            state.ppVideos.sort((a, b) =>
              String(a.name || a.path || "").localeCompare(String(b.name || b.path || ""), undefined, {
                numeric: true,
                sensitivity: "base",
              })
            );
            renderPostprodSelectedVideos();
            if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
            showToast("Đã sắp xếp danh sách video theo thứ tự tăng dần #1 → #N!");
          };
        }
      }
    }

    const btnClearVids = $id("hhd-pp-clear-videos");
    if (btnClearVids) {
      btnClearVids.onclick = () => {
        state.ppVideos = [];
        state.ppSelectedTrimIndex = 0;
        renderPostprodSelectedVideos();
        if (typeof syncTrimtextVideoInfo === "function") syncTrimtextVideoInfo();
      };
    }

    const btnClearHistory = $id("hhd-pp-clear-history");
    if (btnClearHistory) {
      btnClearHistory.onclick = async () => {
        if (!state.ppHistory || !state.ppHistory.length) {
          return showToast("Danh sách thành phẩm hiện đang trống.");
        }
        if (!confirm("Bạn có muốn dọn dẹp toàn bộ danh sách lịch sử hậu kỳ không? (Các file trên đĩa vẫn được giữ nguyên)")) return;
        try {
          const r = await apiJson("/api/hhd/postprod/clear-history", "POST", {});
          if (r && r.ok) {
            state.ppHistory = [];
            renderPostprodHistory();
            renderPostprodLibraryPicker();
            showToast("🧹 Đã dọn dẹp danh sách lịch sử thành phẩm!");
          }
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    // 1. GHÉP NỐI THỨ TỰ
    const btnRunMerge = $id("hhd-run-merge");
    if (btnRunMerge) {
      btnRunMerge.onclick = async () => {
        if (state.ppVideos.length < 2) return showToast("Hãy chọn ít nhất 2 video để ghép nối!", true);
        try {
          btnRunMerge.disabled = true;
          btnRunMerge.textContent = "⏳ Đang chuẩn hóa & ghép nối FFmpeg...";
          await apiJson("/api/hhd/postprod/merge", "POST", {
            videos: state.ppVideos.map((v) => v.path),
            ratio: $id("hhd-merge-ratio").value,
            title: $id("hhd-merge-title").value.trim() || "Ghep_Video_HHD",
          });
          showToast("🎉 Đã ghép nối video hoàn tất!");
          await loadPostprodState();
          triggerNativeRefresh();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnRunMerge.disabled = false;
          btnRunMerge.textContent = "🚀 Bắt đầu Ghép Nối Video";
        }
      };
    }

    // 2. LẶP VIDEO DÀI (LOOP)
    document.querySelectorAll(".hhd-loop-preset").forEach((b) => {
      b.onclick = () => {
        $id("hhd-loop-minutes").value = b.dataset.min;
      };
    });

    const btnRunLoop = $id("hhd-run-loop");
    if (btnRunLoop) {
      btnRunLoop.onclick = async () => {
        if (!state.ppVideos.length) return showToast("Hãy chọn 1 video gốc ở danh sách trên để lặp!", true);
        const mins = parseFloat($id("hhd-loop-minutes").value || "10");
        try {
          btnRunLoop.disabled = true;
          btnRunLoop.textContent = "⏳ Đang lặp video siêu tốc...";
          await apiJson("/api/hhd/postprod/loop", "POST", {
            video: state.ppVideos[0].path,
            target_seconds: Math.round(mins * 60),
            title: $id("hhd-loop-title").value.trim() || `Loop_${mins}phut`,
          });
          showToast(`🎉 Đã lặp video đạt thời lượng ${mins} phút!`);
          await loadPostprodState();
          triggerNativeRefresh();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnRunLoop.disabled = false;
          btnRunLoop.textContent = "🔁 Xuất Video Lặp Theo Thời Lượng";
        }
      };
    }

    // 3. GHÉP KHỚP 100% ĐỘ DÀI AUDIO
    const btnPickAudio = $id("hhd-pick-audio");
    if (btnPickAudio) {
      btnPickAudio.onclick = async () => {
        const res = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "audio", multiple: false });
        if (res.files && res.files[0]) {
          state.ppAudio = res.files[0];
          $id("hhd-audio-label").textContent = `🎵 ${state.ppAudio.name} (${state.ppAudio.duration} giây)`;
        }
      };
    }

    const upAudio = $id("hhd-upload-audio");
    if (upAudio) {
      upAudio.onchange = async () => {
        if (!upAudio.files || !upAudio.files[0]) return;
        const fd = new FormData();
        fd.append("file", upAudio.files[0]);
        const r = await fetch("/api/hhd/postprod/upload", { method: "POST", body: fd });
        const d = await r.json();
        if (d.ok && d.file) {
          state.ppAudio = d.file;
          $id("hhd-audio-label").textContent = `🎵 ${state.ppAudio.name} (${state.ppAudio.duration} giây)`;
        }
        upAudio.value = "";
      };
    }

    const btnRunFit = $id("hhd-run-fitaudio");
    if (btnRunFit) {
      btnRunFit.onclick = async () => {
        if (!state.ppVideos.length) return showToast("Hãy chọn ít nhất 1 video hình ảnh!", true);
        if (!state.ppAudio) return showToast("Hãy chọn file Audio giọng đọc / nhạc nền!", true);
        try {
          btnRunFit.disabled = true;
          btnRunFit.textContent = "⏳ Đang co giãn/lặp video khớp 100% Audio...";
          await apiJson("/api/hhd/postprod/fit-audio", "POST", {
            videos: state.ppVideos.map((v) => v.path),
            audio: state.ppAudio.path,
            ratio: $id("hhd-fitaudio-ratio").value,
            title: $id("hhd-fitaudio-title").value.trim() || "Video_Khop_Audio",
          });
          showToast("🎉 Đã xuất video khớp chính xác 100% độ dài Audio!");
          await loadPostprodState();
          triggerNativeRefresh();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnRunFit.disabled = false;
          btnRunFit.textContent = "🎵 Ghép Video Khớp 100% Độ Dài Audio";
        }
      };
    }

    // 4. CẮT VIDEO HÀNG LOẠT
    const btnRunTrim = $id("hhd-run-trim");
    if (btnRunTrim) {
      btnRunTrim.onclick = async () => {
        if (!state.ppVideos.length) return showToast("Hãy chọn danh sách video cần cắt!", true);
        try {
          btnRunTrim.disabled = true;
          btnRunTrim.textContent = "⏳ Đang cắt hàng loạt...";
          const res = await apiJson("/api/hhd/postprod/bulk-trim", "POST", {
            videos: state.ppVideos.map((v) => v.path),
            trim_start: parseFloat($id("hhd-trim-start").value || "0"),
            trim_end: parseFloat($id("hhd-trim-end").value || "0"),
          });
          showToast(`🎉 Đã cắt thành công ${res.results.length} video!`);
          await loadPostprodState();
          triggerNativeRefresh();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnRunTrim.disabled = false;
          btnRunTrim.textContent = "✂ Cắt Đầu / Cuối Toàn Bộ Video Đã Chọn";
        }
      };
    }

    // -------------------------------------------------------------------------
    // 4B. CẮT TRÍCH ĐOẠN & CHÈN CHỮ / LOGO ĐA MỐC (TRIM & TIMELINE TEXT/LOGO)
    // -------------------------------------------------------------------------
    parseTimeToSec = function(val) {
      if (typeof val === "number") return val;
      if (!val) return 0;
      const s = String(val).trim();
      if (s.includes(":")) {
        const parts = s.split(":").map((x) => parseFloat(x) || 0);
        if (parts.length === 2) return parts[0] * 60 + parts[1];
        if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
      }
      return parseFloat(s) || 0;
    };

    formatSecToMinSec = function(sec) {
      const s = Math.max(0, Math.round(sec));
      const m = Math.floor(s / 60);
      const rem = s % 60;
      return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
    };

    updateTrimCalc = function() {
      const calcEl = $id("hhd-tt-trim-calc");
      const stInp = $id("hhd-tt-trim-start");
      const enInp = $id("hhd-tt-trim-end");
      const enChk = $id("hhd-tt-trim-enable");
      if (!calcEl || !stInp || !enInp) return;
      if (enChk && !enChk.checked) {
        calcEl.textContent = "⏱️ Giữ nguyên toàn bộ thời lượng video gốc";
        calcEl.style.color = "#34d399";
        return;
      }
      const st = parseTimeToSec(stInp.value);
      const en = parseTimeToSec(enInp.value);
      const selIdx = Math.min(Math.max(0, state.ppSelectedTrimIndex || 0), (state.ppVideos || []).length - 1);
      const curVid = (state.ppVideos && state.ppVideos[selIdx]) || null;
      const maxDur = curVid && curVid.duration ? curVid.duration : 0;
      const effEn = en > st ? (maxDur ? Math.min(en, maxDur) : en) : (maxDur || st + 60);
      const diff = Math.max(0.5, effEn - st);
      const m = Math.floor(diff / 60);
      const s = Math.round(diff % 60);
      calcEl.textContent = `⏱️ Thời lượng clip sau khi cắt: ${diff.toFixed(1)} giây (${m}:${String(s).padStart(2, "0")})`;
      calcEl.style.color = "#fbbf24";
    };

    syncTrimtextVideoInfo = async function() {
      const nameEl = $id("hhd-tt-current-video-name");
      const metaEl = $id("hhd-tt-current-video-meta");
      if (!nameEl) return;
      if (!state.ppVideos || !state.ppVideos.length) {
        nameEl.textContent = "Chưa chọn video (Hãy chọn 1 video từ danh sách bên trên)";
        nameEl.style.color = "#64748b";
        if (metaEl) metaEl.textContent = "";
        return;
      }
      const selIdx = Math.min(Math.max(0, state.ppSelectedTrimIndex || 0), state.ppVideos.length - 1);
      const curVid = state.ppVideos[selIdx];
      if (!curVid) return;
      nameEl.textContent = `#${selIdx + 1} - ${curVid.name || (curVid.path ? curVid.path.split(/[\\/]/).pop() : "Video")}`;
      nameEl.style.color = "#38bdf8";

      if (!curVid._probed && curVid.path) {
        try {
          const pRes = await apiJson("/api/hhd/postprod/probe-video", "POST", { path: curVid.path });
          if (pRes && pRes.ok) {
            curVid.duration = pRes.duration;
            curVid.width = pRes.width;
            curVid.height = pRes.height;
            curVid._probed = true;
          }
        } catch (_) {}
      }
      if (curVid.duration) {
        const durM = Math.floor(curVid.duration / 60);
        const durS = Math.round(curVid.duration % 60);
        const durStr = `${String(durM).padStart(2, "0")}:${String(durS).padStart(2, "0")}`;
        const resStr = curVid.width && curVid.height ? ` · ${curVid.width}x${curVid.height}` : "";
        if (metaEl) metaEl.textContent = `⏱️ Độ dài: ${durStr} (${curVid.duration}s)${resStr}`;
      }
      updateTrimCalc();
    };

    if (!Array.isArray(state.ttTexts)) {
      state.ttTexts = [
        { id: "tt_1", text: "TIÊU ĐỀ VIDEO MỞ ĐẦU", start_sec: "00:00", end_sec: "00:05", position: "top_center", style: "tiktok_gold" },
      ];
    }

    function renderTrimtextTextList() {
      const container = $id("hhd-tt-text-list");
      if (!container) return;
      if (!state.ttTexts || !state.ttTexts.length) {
        container.innerHTML = `
          <div style="padding:16px;text-align:center;color:#64748b;background:rgba(15,23,42,0.4);border-radius:8px;border:1px dashed rgba(148,163,184,0.2);">
            Chưa có mốc chữ nào. Bấm một trong các nút <b>+ Chữ 5s đầu</b>, <b>+ Chữ giữa clip</b> hoặc <b>+ Thêm mốc chữ</b> ở trên để thêm.
          </div>
        `;
        return;
      }
      container.innerHTML = state.ttTexts
        .map((item, idx) => `
          <div class="hhd-tt-item" data-tt-id="${item.id}" style="padding:10px 12px;border-radius:8px;background:rgba(15,23,42,0.7);border:1px solid rgba(148,163,184,0.2);margin-bottom:8px;">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <strong style="font-size:12px;color:#38bdf8;">Mốc #${idx + 1}</strong>
                ${item.style === 'custom_color' ? `
                  <label style="display:inline-flex;align-items:center;gap:4px;font-size:11px;color:#cbd5e1;cursor:pointer;background:rgba(30,41,59,0.7);padding:2px 6px;border-radius:4px;border:1px solid rgba(148,163,184,0.3);">
                    <input type="color" class="hhd-tt-input-color" data-tt-id="${item.id}" value="${item.custom_color || '#ffcc00'}" style="width:20px;height:20px;padding:0;border:none;border-radius:3px;cursor:pointer;">
                    <span style="font-size:10.5px;color:#f1f5f9;font-family:monospace;">${item.custom_color || '#ffcc00'}</span>
                  </label>
                ` : ''}
              </div>
              <button type="button" class="text-btn hhd-tt-del-btn" data-tt-id="${item.id}" style="color:#ef4444;font-size:12px;">🗑️ Xóa</button>
            </div>
            <div style="margin-bottom:6px;">
              <div class="hhd-tt-emoji-bar" style="display:flex;align-items:center;gap:3px;flex-wrap:wrap;margin-bottom:5px;background:rgba(30,41,59,0.55);padding:3px 7px;border-radius:6px;border:1px solid rgba(148,163,184,0.18);">
                <span style="font-size:10.5px;color:#94a3b8;font-weight:700;margin-right:3px;">Chèn biểu tượng:</span>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="🔔" title="Quả chuông thông báo" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">🔔</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="➡️" title="Mũi tên sang phải" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">➡️</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="⬇️" title="Mũi tên xuống" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">⬇️</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="↗️" title="Mũi tên chéo" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">↗️</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="👉" title="Bàn tay chỉ" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">👉</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="🔥" title="Ngọn lửa / Hot" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">🔥</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="🚨" title="Còi cảnh báo" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">🚨</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="⚡" title="Tia chớp" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">⚡</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="⭐" title="Ngôi sao" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">⭐</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="👑" title="Vương miện" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">👑</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="💎" title="Kim cương" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">💎</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="💖" title="Trái tim" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">💖</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="🛍️" title="Giỏ hàng" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">🛍️</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="📌" title="Ghim" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">📌</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="💡" title="Mẹo bóng đèn" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">💡</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="✅" title="Tích xanh" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">✅</button>
                <button type="button" class="hhd-tt-ico-btn" data-tt-id="${item.id}" data-ico="🎬" title="Phim ảnh" style="background:transparent;border:none;cursor:pointer;font-size:14px;padding:2px 3px;border-radius:4px;line-height:1;">🎬</button>
              </div>
              <textarea class="hhd-tt-input-txt" data-tt-id="${item.id}" placeholder="Nhập nội dung chữ hiển thị (Nhấn Enter hoặc gõ \n để xuống dòng)..." rows="2" style="width:100%;font-weight:600;color:#f8fafc;padding:6px 8px;font-size:13px;line-height:1.4;background:rgba(15,23,42,0.85);border:1px solid rgba(148,163,184,0.3);border-radius:6px;resize:vertical;min-height:50px;font-family:inherit;box-sizing:border-box;">${escHtml(item.text)}</textarea>
              <div class="hhd-tt-hint-multitone" style="font-size:11px;color:#94a3b8;margin-top:3px;display:flex;align-items:center;flex-wrap:wrap;gap:4px;line-height:1.4;">
                <span style="color:#38bdf8;font-weight:700;">✨ Nhiều màu 1 dòng:</span>
                <span>Gõ <code>[vang]chữ vàng[/vang]</code>, <code>[do]chữ đỏ[/do]</code>, <code>[xanh]xanh[/xanh]</code>, <code>[cam]cam[/cam]</code>, <code>[hong]hồng[/hong]</code> hoặc <code>*từ nổi bật*</code></span>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1.6fr 1.7fr 1.1fr;gap:6px;">
              <div>
                <label style="font-size:10px;color:#94a3b8;display:block;margin-bottom:2px;">Từ lúc</label>
                <input class="hhd-tt-input-st" data-tt-id="${item.id}" value="${escHtml(String(item.start_sec))}" placeholder="00:00" style="font-size:11.5px;padding:4px 6px;width:100%;">
              </div>
              <div>
                <label style="font-size:10px;color:#94a3b8;display:block;margin-bottom:2px;">Đến lúc</label>
                <input class="hhd-tt-input-en" data-tt-id="${item.id}" value="${escHtml(String(item.end_sec))}" placeholder="00:05" style="font-size:11.5px;padding:4px 6px;width:100%;">
              </div>
              <div>
                <label style="font-size:10px;color:#94a3b8;display:block;margin-bottom:2px;">Vị trí (11 điểm)</label>
                <select class="hhd-tt-select-pos" data-tt-id="${item.id}" style="font-size:11px;padding:4px 6px;width:100%;">
                  <option value="top_center" ${item.position === "top_center" ? "selected" : ""}>⬆️ Giữa trên (Top)</option>
                  <option value="upper_third" ${item.position === "upper_third" ? "selected" : ""}>🔼 1/3 Trên (Tiêu đề Hook)</option>
                  <option value="center" ${item.position === "center" ? "selected" : ""}>🎯 Chính giữa (Center)</option>
                  <option value="lower_third" ${item.position === "lower_third" ? "selected" : ""}>🔽 1/3 Dưới (Sub TikTok)</option>
                  <option value="bottom_center" ${item.position === "bottom_center" ? "selected" : ""}>⬇️ Chân dưới (Bottom)</option>
                  <option value="top_left" ${item.position === "top_left" ? "selected" : ""}>↖️ Góc trên - Trái</option>
                  <option value="top_right" ${item.position === "top_right" ? "selected" : ""}>↗️ Góc trên - Phải</option>
                  <option value="middle_left" ${item.position === "middle_left" ? "selected" : ""}>⬅️ Cạnh giữa - Trái</option>
                  <option value="middle_right" ${item.position === "middle_right" ? "selected" : ""}>➡️ Cạnh giữa - Phải</option>
                  <option value="bottom_left" ${item.position === "bottom_left" ? "selected" : ""}>↙️ Góc dưới - Trái</option>
                  <option value="bottom_right" ${item.position === "bottom_right" ? "selected" : ""}>↘️ Góc dưới - Phải</option>
                </select>
              </div>
              <div>
                <label style="font-size:10px;color:#94a3b8;display:block;margin-bottom:2px;">Kiểu màu (16 phong cách)</label>
                <select class="hhd-tt-select-style" data-tt-id="${item.id}" style="font-size:11px;padding:4px 6px;width:100%;">
                  <option value="tiktok_gold" ${item.style === "tiktok_gold" ? "selected" : ""}>🔥 Vàng TikTok (Hot)</option>
                  <option value="crisp_white" ${item.style === "crisp_white" ? "selected" : ""}>⚪ Trắng Viền Đen</option>
                  <option value="k94_cyan" ${item.style === "k94_cyan" ? "selected" : ""}>💎 Xanh Cyan K94</option>
                  <option value="breaking_red" ${item.style === "breaking_red" ? "selected" : ""}>🚨 Đỏ Cảnh Báo (Breaking)</option>
                  <option value="neon_pink" ${item.style === "neon_pink" ? "selected" : ""}>💖 Hồng Neon Nổi</option>
                  <option value="amber_orange" ${item.style === "amber_orange" ? "selected" : ""}>🟠 Cam Rực Rỡ</option>
                  <option value="emerald_green" ${item.style === "emerald_green" ? "selected" : ""}>🟢 Xanh Lục Bảo</option>
                  <option value="royal_purple" ${item.style === "royal_purple" ? "selected" : ""}>🟣 Tím Hoàng Gia</option>
                  <option value="cyber_lime" ${item.style === "cyber_lime" ? "selected" : ""}>⚡ Xanh Dạ Quang</option>
                  <option value="retro_gold_glow" ${item.style === "retro_gold_glow" ? "selected" : ""}>✨ Vàng Kim Tỏa Sáng</option>
                  <option value="cinema_yellow" ${item.style === "cinema_yellow" ? "selected" : ""}>🎬 Vàng Điện Ảnh</option>
                  <option value="golden_box" ${item.style === "golden_box" ? "selected" : ""}>🟨 Nền Vàng Chữ Đen</option>
                  <option value="dark_box" ${item.style === "dark_box" ? "selected" : ""}>⬛ Nền Đen Chữ Trắng</option>
                  <option value="red_box" ${item.style === "red_box" ? "selected" : ""}>🟥 Nền Đỏ Chữ Trắng</option>
                  <option value="blue_box" ${item.style === "blue_box" ? "selected" : ""}>🟦 Nền Xanh Chữ Trắng</option>
                  <option value="custom_color" ${item.style === "custom_color" ? "selected" : ""}>🎨 Màu Tự Chọn Riêng...</option>
                </select>
              </div>
              <div>
                <label style="font-size:10px;color:#94a3b8;display:block;margin-bottom:2px;">Cỡ chữ</label>
                <select class="hhd-tt-select-size" data-tt-id="${item.id}" style="font-size:11px;padding:4px 6px;width:100%;">
                  <option value="auto" ${(!item.font_size || item.font_size === "auto") ? "selected" : ""}>📐 Vừa (Chuẩn)</option>
                  <option value="small" ${item.font_size === "small" ? "selected" : ""}>🔤 Nhỏ (75%)</option>
                  <option value="large" ${item.font_size === "large" ? "selected" : ""}>🔤 Lớn (130%)</option>
                  <option value="huge" ${item.font_size === "huge" ? "selected" : ""}>🔤 Cực Lớn (165%)</option>
                </select>
              </div>
            </div>
          </div>
        `)
        .join("");

      container.querySelectorAll(".hhd-tt-del-btn").forEach((btn) => {
        btn.onclick = () => {
          const tid = btn.dataset.ttId;
          state.ttTexts = state.ttTexts.filter((x) => x.id !== tid);
          renderTrimtextTextList();
        };
      });
      container.querySelectorAll(".hhd-tt-ico-btn").forEach((btn) => {
        btn.onclick = (e) => {
          e.preventDefault();
          const tid = btn.dataset.ttId;
          const ico = btn.dataset.ico;
          const inp = container.querySelector(`.hhd-tt-input-txt[data-tt-id="${tid}"]`);
          const it = state.ttTexts.find((x) => x.id === tid);
          if (inp && it) {
            const start = inp.selectionStart || 0;
            const end = inp.selectionEnd || 0;
            const val = inp.value || "";
            const prefix = (start > 0 && val[start - 1] !== ' ' && val[start - 1] !== '\n') ? ' ' : '';
            const suffix = (end < val.length && val[end] !== ' ' && val[end] !== '\n') ? ' ' : '';
            const insertTxt = prefix + ico + suffix;
            inp.value = val.substring(0, start) + insertTxt + val.substring(end);
            it.text = inp.value;
            inp.focus();
            const newPos = start + insertTxt.length;
            inp.setSelectionRange(newPos, newPos);
            inp.dispatchEvent(new Event("input"));
          }
        };
      });
      container.querySelectorAll(".hhd-tt-input-txt").forEach((inp) => {
        const autoResize = () => {
          inp.style.height = "auto";
          inp.style.height = Math.max(50, inp.scrollHeight + 2) + "px";
        };
        inp.oninput = () => {
          const it = state.ttTexts.find((x) => x.id === inp.dataset.ttId);
          if (it) it.text = inp.value;
          autoResize();
        };
        inp.onkeydown = (e) => {
          if (e.key === "Enter") {
            e.stopPropagation();
          }
        };
        autoResize();
      });
      container.querySelectorAll(".hhd-tt-input-st").forEach((inp) => {
        inp.onchange = () => {
          const it = state.ttTexts.find((x) => x.id === inp.dataset.ttId);
          if (it) it.start_sec = inp.value.trim();
        };
      });
      container.querySelectorAll(".hhd-tt-input-en").forEach((inp) => {
        inp.onchange = () => {
          const it = state.ttTexts.find((x) => x.id === inp.dataset.ttId);
          if (it) it.end_sec = inp.value.trim();
        };
      });
      container.querySelectorAll(".hhd-tt-select-pos").forEach((sel) => {
        sel.onchange = () => {
          const it = state.ttTexts.find((x) => x.id === sel.dataset.ttId);
          if (it) it.position = sel.value;
        };
      });
      container.querySelectorAll(".hhd-tt-select-style").forEach((sel) => {
        sel.onchange = () => {
          const it = state.ttTexts.find((x) => x.id === sel.dataset.ttId);
          if (it) {
            it.style = sel.value;
            if (it.style === "custom_color" && !it.custom_color) {
              it.custom_color = "#ffcc00";
            }
            renderTrimtextTextList();
          }
        };
      });
      container.querySelectorAll(".hhd-tt-select-size").forEach((sel) => {
        sel.onchange = () => {
          const it = state.ttTexts.find((x) => x.id === sel.dataset.ttId);
          if (it) it.font_size = sel.value;
        };
      });
      container.querySelectorAll(".hhd-tt-input-color").forEach((inp) => {
        inp.onchange = () => {
          const it = state.ttTexts.find((x) => x.id === inp.dataset.ttId);
          if (it) {
            it.custom_color = inp.value;
            renderTrimtextTextList();
          }
        };
      });
    }

    renderTrimtextTextList();

    // Nút thêm mẫu chữ
    const btnAddIntro = $id("hhd-tt-add-intro-btn");
    if (btnAddIntro) {
      btnAddIntro.onclick = () => {
        state.ttTexts.push({
          id: `tt_${Date.now()}`,
          text: "SỰ TÍCH DÂN GIAN VIỆT NAM",
          start_sec: "00:00",
          end_sec: "00:05",
          position: "top_center",
          style: "tiktok_gold",
        });
        renderTrimtextTextList();
        showToast("Đã thêm mốc chữ 5s đầu!");
      };
    }

    const btnAddMid = $id("hhd-tt-add-mid-btn");
    if (btnAddMid) {
      btnAddMid.onclick = () => {
        state.ttTexts.push({
          id: `tt_${Date.now()}`,
          text: "TÌNH TIẾT BẤT NGỜ",
          start_sec: "00:20",
          end_sec: "00:30",
          position: "center",
          style: "breaking_red",
        });
        renderTrimtextTextList();
        showToast("Đã thêm mốc chữ giữa clip (20s - 30s)!");
      };
    }

    const btnAddOutro = $id("hhd-tt-add-outro-btn");
    if (btnAddOutro) {
      btnAddOutro.onclick = () => {
        const selIdx = Math.min(Math.max(0, state.ppSelectedTrimIndex || 0), (state.ppVideos || []).length - 1);
        const curVid = (state.ppVideos && state.ppVideos[selIdx]) || null;
        const enVal = $id("hhd-tt-trim-end") ? parseTimeToSec($id("hhd-tt-trim-end").value) : 60;
        const finalEn = enVal > 5 ? enVal : (curVid && curVid.duration ? curVid.duration : 60);
        const finalSt = Math.max(0, finalEn - 5);
        state.ttTexts.push({
          id: `tt_${Date.now()}`,
          text: "ĐĂNG KÝ KÊNH ĐỂ XEM TIẾP NHÉ!",
          start_sec: formatSecToMinSec(finalSt),
          end_sec: formatSecToMinSec(finalEn),
          position: "bottom_center",
          style: "tiktok_gold",
        });
        renderTrimtextTextList();
        showToast("Đã thêm mốc chữ 5s cuối (CTA)!");
      };
    }

    const btnAddCustom = $id("hhd-tt-add-custom-btn");
    if (btnAddCustom) {
      btnAddCustom.onclick = () => {
        state.ttTexts.push({
          id: `tt_${Date.now()}`,
          text: "Nội dung chữ mới",
          start_sec: "00:10",
          end_sec: "00:15",
          position: "bottom_center",
          style: "tiktok_gold",
        });
        renderTrimtextTextList();
      };
    }

    // Preset cắt thời lượng
    document.querySelectorAll(".hhd-tt-preset-dur").forEach((btn) => {
      btn.onclick = () => {
        const st = parseInt(btn.dataset.st || "0");
        const en = parseInt(btn.dataset.en || "60");
        if ($id("hhd-tt-trim-start")) $id("hhd-tt-trim-start").value = formatSecToMinSec(st);
        if ($id("hhd-tt-trim-end")) $id("hhd-tt-trim-end").value = formatSecToMinSec(en);
        if ($id("hhd-tt-trim-enable")) $id("hhd-tt-trim-enable").checked = true;
        updateTrimCalc();
      };
    });

    const btnPresetAll = document.querySelector(".hhd-tt-preset-all");
    if (btnPresetAll) {
      btnPresetAll.onclick = () => {
        const selIdx = Math.min(Math.max(0, state.ppSelectedTrimIndex || 0), (state.ppVideos || []).length - 1);
        const curVid = (state.ppVideos && state.ppVideos[selIdx]) || null;
        const maxDur = curVid && curVid.duration ? curVid.duration : 0;
        if ($id("hhd-tt-trim-start")) $id("hhd-tt-trim-start").value = "00:00";
        if ($id("hhd-tt-trim-end")) $id("hhd-tt-trim-end").value = maxDur ? formatSecToMinSec(maxDur) : "99:59";
        if ($id("hhd-tt-trim-enable")) $id("hhd-tt-trim-enable").checked = false;
        updateTrimCalc();
      };
    }

    if ($id("hhd-tt-trim-start")) $id("hhd-tt-trim-start").oninput = updateTrimCalc;
    if ($id("hhd-tt-trim-end")) $id("hhd-tt-trim-end").oninput = updateTrimCalc;
    if ($id("hhd-tt-trim-enable")) {
      $id("hhd-tt-trim-enable").onchange = (e) => {
        const inpBox = $id("hhd-tt-trim-inputs");
        if (inpBox) inpBox.style.opacity = e.target.checked ? "1" : "0.5";
        updateTrimCalc();
      };
    }

    // Tỷ lệ khung hình & framing presets
    document.querySelectorAll(".hhd-tt-preset-ratio").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.ratio;
        const sel = $id("hhd-tt-aspect-ratio");
        if (sel) {
          sel.value = r;
          sel.dispatchEvent(new Event("change"));
        }
      };
    });

    const selRatio = $id("hhd-tt-aspect-ratio");
    if (selRatio) {
      selRatio.onchange = () => {
        const isOriginal = selRatio.value === "original";
        const fitWrap = $id("hhd-tt-fit-mode-wrap");
        if (fitWrap) {
          fitWrap.style.opacity = isOriginal ? "0.5" : "1";
        }
      };
    }

    // Logo controls
    if ($id("hhd-tt-logo-enable")) {
      $id("hhd-tt-logo-enable").onchange = (e) => {
        const c = $id("hhd-tt-logo-controls");
        if (c) c.classList.toggle("hidden", !e.target.checked);
      };
    }

    if ($id("hhd-tt-logo-time-mode")) {
      $id("hhd-tt-logo-time-mode").onchange = (e) => {
        const customBox = $id("hhd-tt-logo-time-custom");
        if (customBox) customBox.classList.toggle("hidden", e.target.value !== "custom");
      };
    }

    const btnPickLogo = $id("hhd-tt-pick-logo-btn");
    if (btnPickLogo) {
      btnPickLogo.onclick = async () => {
        try {
          const res = await apiJson("/api/hhd/postprod/pick-files", "POST", { kind: "image", multiple: false });
          if (res.files && res.files.length) {
            $id("hhd-tt-logo-path").value = res.files[0].path;
            showToast("Đã chọn file logo!");
          }
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    // Bắt đầu Cắt Video & Chèn Chữ / Logo
    const btnRunTrimText = $id("hhd-run-trimtext");
    if (btnRunTrimText) {
      btnRunTrimText.onclick = async () => {
        if (!state.ppVideos.length) return showToast("Vui lòng chọn 1 video từ danh sách bên trên!", true);
        const selIdx = Math.min(Math.max(0, state.ppSelectedTrimIndex || 0), state.ppVideos.length - 1);
        const curVid = state.ppVideos[selIdx];
        if (!curVid) return showToast("Không tìm thấy video được chọn!", true);
        try {
          btnRunTrimText.disabled = true;
          btnRunTrimText.textContent = "⏳ Đang cắt video & chèn chữ / logo bằng FFmpeg...";

          const payload = {
            video_path: curVid.path,
            trim_enabled: $id("hhd-tt-trim-enable").checked,
            trim_start: $id("hhd-tt-trim-start").value.trim() || "00:00",
            trim_end: $id("hhd-tt-trim-end").value.trim() || "01:00",
            aspect_ratio: ($id("hhd-tt-aspect-ratio") ? $id("hhd-tt-aspect-ratio").value : "original"),
            fit_mode: ($id("hhd-tt-fit-mode") ? $id("hhd-tt-fit-mode").value : "blur_pad"),
            texts: state.ttTexts || [],
            logo_enabled: $id("hhd-tt-logo-enable").checked,
            logo_path: $id("hhd-tt-logo-path").value.trim(),
            logo_position: $id("hhd-tt-logo-pos").value,
            logo_scale: parseInt($id("hhd-tt-logo-size").value || "150"),
            logo_opacity: parseFloat($id("hhd-tt-logo-opacity").value || "0.85"),
            logo_time_mode: $id("hhd-tt-logo-time-mode").value,
            logo_start_sec: parseFloat($id("hhd-tt-logo-start").value || "0"),
            logo_end_sec: parseFloat($id("hhd-tt-logo-end").value || "0"),
            output_title: $id("hhd-tt-output-title").value.trim() || `${curVid.name.replace(/\.[^.]+$/, "")}_edit_k94`,
          };

          const res = await apiJson("/api/hhd/postprod/trim-overlay", "POST", payload);
          showToast(`🎉 Đã xuất thành công: ${res.result.name} (${res.result.duration}s)!`);
          await loadPostprodState();
          triggerNativeRefresh();
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnRunTrimText.disabled = false;
          btnRunTrimText.textContent = "🚀 Bắt đầu Cắt Video & Chèn Chữ / Logo";
        }
      };
    }

    // 5. CLONE VIDEO ĐỐI THỦ & SRT -> MUSE 10s
    const btnFetchUrl = $id("hhd-btn-fetch-url");
    if (btnFetchUrl) {
      btnFetchUrl.onclick = async () => {
        const url = $id("hhd-clone-url").value.trim();
        if (!url) return showToast("Hãy dán link YouTube / TikTok / Facebook / Douyin!", true);
        try {
          btnFetchUrl.disabled = true;
          btnFetchUrl.textContent = "⏳ Đang bóc tách bằng yt-dlp...";
          const res = await apiJson("/api/hhd/clone/fetch-url", "POST", {
            url,
            download_video: $id("hhd-clone-dl-video").checked,
          });
          if (res.srt_text) {
            $id("hhd-clone-srt").value = res.srt_text;
            showToast(`Đã trích xuất phụ đề thành công! (${res.title || "Video đối thủ"})`);
          } else if (res.description || res.title) {
            $id("hhd-clone-srt").value = `${res.title}\n${res.description}`.trim();
            showToast("Video không có phụ đề rời — đã trích xuất tiêu đề & mô tả gốc để tách phân cảnh!");
          } else {
            showToast("Đã tải xong video mẫu vào thư mục Clone_SRT_HHD!");
          }
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnFetchUrl.disabled = false;
          btnFetchUrl.textContent = "📥 Tải & Tách Phụ Đề (yt-dlp)";
        }
      };
    }

    const btnPickSrt = $id("hhd-btn-pick-srt");
    if (btnPickSrt) {
      btnPickSrt.onclick = async () => {
        const fileIn = $id("hhd-upload-srt");
        if (fileIn) fileIn.click();
      };
    }

    const upSrt = $id("hhd-upload-srt");
    if (upSrt) {
      upSrt.onchange = async () => {
        if (!upSrt.files || !upSrt.files[0]) return;
        $id("hhd-clone-srt").value = await upSrt.files[0].text();
        upSrt.value = "";
        showToast("Đã nạp nội dung file phụ đề SRT!");
      };
    }

    const btnConvertSrt = $id("hhd-btn-srt-to-prompts");
    if (btnConvertSrt) {
      btnConvertSrt.onclick = async () => {
        const srt = $id("hhd-clone-srt").value.trim();
        if (!srt) return showToast("Hãy dán phụ đề SRT / kịch bản hoặc tải từ link trước!", true);
        try {
          btnConvertSrt.disabled = true;
          btnConvertSrt.textContent = "⏳ Đang phân tách phân cảnh Muse 10s...";
          const res = await apiJson("/api/hhd/clone/srt-to-prompts", "POST", {
            srt_text: srt,
            scene_duration: 10,
            ratio: $id("hhd-clone-ratio").value || "9:16",
            template_id: $id("hhd-clone-style").value || "",
            character_ids: Array.from(state.selectedCharIds),
            use_ai_rewrite: $id("hhd-clone-ai-rewrite").checked,
            continuing_chain: true,
          });
          state.cloneRefs = res.refs || [];
          $id("hhd-clone-result").value = (res.prompts || []).join("\n");
          if (res.ai_warning) {
            showToast(`Đã tạo ${res.scene_count} phân cảnh! (${res.ai_warning})`);
          } else {
            showToast(`🎉 Đã chuyển thành ${res.scene_count} phân cảnh Muse 10s${res.ai_used ? " (AI Gemini đã viết lại độc bản)" : ""}!`);
          }
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnConvertSrt.disabled = false;
          btnConvertSrt.textContent = "⚡ Chuyển SRT → Chuỗi Prompt Muse 10s";
        }
      };
    }

    const btnClonePush = $id("hhd-clone-push-video");
    if (btnClonePush) {
      btnClonePush.onclick = async () => {
        const lines = $id("hhd-clone-result")
          .value.split(/\r?\n/)
          .map((x) => x.trim())
          .filter(Boolean);
        if (!lines.length) return showToast("Chưa có phân cảnh kết quả!", true);
        try {
          const res = await apiJson("/api/hhd/push-tasks", "POST", {
            prompts: lines,
            refs: state.cloneRefs,
            ratio: $id("hhd-clone-ratio").value || "9:16",
            duration: 10,
            chain_mode: true,
            title: "Clone_SRT_Muse",
          });
          showToast(`Đã nạp ${res.added_count} cảnh nối tiếp vào Hàng đợi Tạo Video!`);
          triggerNativeRefresh();
          const nav = document.querySelector('.nav[data-view="video"]');
          if (nav) nav.click();
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    const btnCloneFilm = $id("hhd-clone-push-film");
    if (btnCloneFilm) {
      btnCloneFilm.onclick = () => sendPromptsToStudioTab("film", $id("hhd-clone-result").value);
    }
  }

  // ===========================================================================
  // 6. GỢI Ý NHANH MODEL GEMINI THẾ HỆ MỚI (CÀI ĐẶT & PROMPT WRITER)
  // ===========================================================================

  function injectModernGeminiChips() {
    const models = [
      { id: "gemini-3-flash-preview", label: "Gemini 3 Flash (Khuyên dùng)" },
      { id: "gemini-3.1-pro-preview", label: "Gemini 3.1 Pro (Cao cấp)" },
      { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash" },
      { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro" },
      { id: "gemini-2.5-flash-lite", label: "Gemini 2.5 Flash-Lite" },
      { id: "gpt-4o-mini", label: "GPT-4o-mini" },
    ];

    ["ai-model", "pw-model"].forEach((inputId) => {
      const inp = $id(inputId);
      if (!inp || inp.parentElement.querySelector(".hhd-model-chips")) return;
      const row = document.createElement("div");
      row.className = "hhd-model-chips";
      row.innerHTML = models
        .map((m) => `<span class="hhd-model-chip" data-model="${m.id}">${m.label}</span>`)
        .join("");
      inp.insertAdjacentElement("afterend", row);
      row.querySelectorAll(".hhd-model-chip").forEach((chip) => {
        chip.onclick = () => {
          inp.value = chip.dataset.model;
          inp.dispatchEvent(new Event("input", { bubbles: true }));
          inp.dispatchEvent(new Event("change", { bubbles: true }));
        };
      });
    });
  }

  // ===========================================================================
  // KHỞI TẠO KHI DOM SẴN SÀNG
  // ===========================================================================

  function installFinishLoginButtonHelper() {
    const viewAcc = $id("view-accounts");
    if (!viewAcc || viewAcc.__hhdFinishLoginObs) return;

    const patchRows = () => {
      viewAcc.querySelectorAll("tr").forEach((tr) => {
        const txt = tr.textContent || "";
        if (!txt.includes("Đang đăng nhập Google")) return;
        if (tr.querySelector('[data-action="finish-login"]')) return;
        const anyBtn = tr.querySelector("button[data-id]");
        const accId = anyBtn ? anyBtn.dataset.id : "";
        if (!accId) return;
        const btnWrap = anyBtn.parentElement;
        if (!btnWrap) return;

        const finBtn = document.createElement("button");
        finBtn.type = "button";
        finBtn.className = "btn-mini";
        finBtn.dataset.action = "finish-login";
        finBtn.dataset.id = accId;
        finBtn.style.cssText =
          "background:rgba(16,185,129,0.2);border-color:#10b981;color:#34d399;font-weight:700;";
        finBtn.textContent = "✔ Hoàn tất ĐN";
        btnWrap.insertBefore(finBtn, anyBtn.nextSibling);
      });
    };

    const obs = new MutationObserver(() => patchRows());
    obs.observe(viewAcc, { childList: true, subtree: true });
    viewAcc.__hhdFinishLoginObs = obs;
    patchRows();
  }

  function sortLibraryMergeItemsAscending(items) {
    if (!Array.isArray(items) || items.length < 2) return items;
    const batchEarliest = {};
    for (const it of items) {
      const bid = String(it.batch_id || "");
      const ts = String(it.created_at || "");
      if (!batchEarliest[bid] || (ts && ts < batchEarliest[bid])) {
        batchEarliest[bid] = ts;
      }
    }
    return items.slice().sort((a, b) => {
      const bidA = String(a.batch_id || "");
      const bidB = String(b.batch_id || "");
      if (bidA !== bidB) {
        const tA = batchEarliest[bidA] || "";
        const tB = batchEarliest[bidB] || "";
        if (tA !== tB) return tA.localeCompare(tB);
      }
      const seqA = Number(a.seq) || 0;
      const seqB = Number(b.seq) || 0;
      if (seqA !== seqB) return seqA - seqB;
      const fA = String(a.output_file || "");
      const fB = String(b.output_file || "");
      const fCmp = fA.localeCompare(fB, undefined, { numeric: true, sensitivity: "base" });
      if (fCmp !== 0) return fCmp;
      return String(a.created_at || "").localeCompare(String(b.created_at || ""));
    });
  }

  function installSmartLibraryMergeOrder() {
    if (window.__hhdSmartMergeInstalled) return;
    if (typeof openLibraryMergeModal !== "function" || typeof renderLibraryMergeRows !== "function") return;
    window.__hhdSmartMergeInstalled = true;

    const origOpenMerge = openLibraryMergeModal;

    // Gắn cờ order_confirmed khi gửi từ hộp thoại đã được chuẩn hóa thứ tự
    if (typeof window.api === "function" && !window.api.__hhdMergeWrapped) {
      const origApi = window.api;
      const wrappedApi = function (path, method, body) {
        if (
          path === "/library/merge-selected" &&
          method === "POST" &&
          body &&
          typeof body === "object" &&
          window.__hhdMergeModalSorted
        ) {
          body = Object.assign({}, body, { order_confirmed: true });
        }
        return origApi.apply(this, arguments.length === 3 ? [path, method, body] : arguments);
      };
      wrappedApi.__hhdMergeWrapped = true;
      window.api = wrappedApi;
    }

    openLibraryMergeModal = function () {
      window.__hhdMergeModalSorted = true;
      origOpenMerge();
      try {
        if (typeof mergeItemsList !== "undefined" && Array.isArray(mergeItemsList) && mergeItemsList.length >= 2) {
          // Nếu bấm "Chọn tất cả trong tab" dính cả video tổng hợp cũ (MERGED / hhd_postprod), tự bỏ video tổng hợp cũ ra
          const sceneOnly = mergeItemsList.filter(
            (x) => x.batch_id !== "MERGED" && x.batch_id !== "hhd_postprod"
          );
          if (sceneOnly.length >= 2 && sceneOnly.length < mergeItemsList.length) {
            const removedIds = mergeItemsList
              .filter((x) => x.batch_id === "MERGED" || x.batch_id === "hhd_postprod")
              .map((x) => x.id);
            if (typeof librarySelection !== "undefined" && librarySelection && librarySelection.video) {
              removedIds.forEach((id) => librarySelection.video.delete(id));
              if (typeof updateLibrarySelection === "function") updateLibrarySelection();
            }
            mergeItemsList = sceneOnly;
            showToast("Đã tự động loại bỏ video tổng hợp cũ, chỉ giữ các phân cảnh gốc để ghép nối!");
          }

          // Luôn sắp xếp chuẩn thứ tự kịch bản Cảnh #1 -> Cảnh #2 -> ... -> Cảnh #N
          mergeItemsList = sortLibraryMergeItemsAscending(mergeItemsList);
          renderLibraryMergeRows();
        }

        // Bổ sung thanh nút sắp xếp nhanh ngay trên bảng trong hộp thoại Ghép video
        const tbl = $id("library-merge-table");
        if (tbl && tbl.parentElement && !$id("hhd-lib-merge-sortbar")) {
          const bar = document.createElement("div");
          bar.id = "hhd-lib-merge-sortbar";
          bar.style.cssText =
            "display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap;";
          bar.innerHTML = `
            <span style="font-size:12px;color:#34d399;font-weight:600;">
              ✔ Đã tự động sắp xếp đúng mạch kịch bản: Cảnh #1 → Cảnh cuối
            </span>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn secondary" id="hhd-merge-sort-asc" style="padding:4px 10px;font-size:11px;">
                🔢 Chuẩn #1 → #N
              </button>
              <button type="button" class="btn secondary" id="hhd-merge-sort-rev" style="padding:4px 10px;font-size:11px;">
                ⇅ Đảo ngược
              </button>
            </div>
          `;
          tbl.parentElement.insertBefore(bar, tbl);

          $id("hhd-merge-sort-asc").onclick = () => {
            mergeItemsList = sortLibraryMergeItemsAscending(mergeItemsList);
            renderLibraryMergeRows();
          };
          $id("hhd-merge-sort-rev").onclick = () => {
            mergeItemsList.reverse();
            renderLibraryMergeRows();
          };
        }
      } catch (err) {
        console.warn("[HHD Merge Order]", err);
      }
    };
  }

  function computeSingleTaskPct(t) {
    if (!t) return 0;
    const st = String(t.status || "");
    const ph = String(t.phase || st);
    if (st === "done") return 100;
    if (st === "queued") return 2;
    if (st === "failed" || st === "needs_review" || st === "cancelled") return 0;

    if (ph === "capturing_frame") return 10;
    if (ph === "connecting_account") return 18;
    if (ph === "opening_chat") return 28;
    if (ph === "attaching_refs") return 38;
    if (ph.startsWith("sending") || ph.startsWith("rewriting")) return 48;
    if (ph === "downloading") return 92;
    if (ph === "merging") return 96;
    if (ph.startsWith("generating") || st === "generating") {
      // Nội suy mượt từ 52% -> 88% theo số giây thực tế đã render trên Muse (trung bình ~85s cho video, ~25s cho ảnh)
      const ts = Date.parse(t.phase_at || t.submitted_at || t.updated_at || "");
      const elapsed = Number.isFinite(ts) ? Math.max(0, (Date.now() - ts) / 1000) : 10;
      const expected = t.kind === "image" ? 28 : 90;
      const ratio = 1 - 1 / (1 + elapsed / (expected * 0.65));
      return Math.round(52 + ratio * 36);
    }
    return 35;
  }

  function updateQueuePercentageBanners() {
    if (typeof window.state !== "object" || !window.state) return;
    const allTasks = Array.isArray(window.state.tasks) ? window.state.tasks : [];
    const qRunning = Boolean(window.state.queue && window.state.queue.running);

    ["video", "image"].forEach((kind) => {
      const rowsTbody = $id(`${kind}-rows`);
      if (!rowsTbody) return;
      const queueCard = rowsTbody.closest(".card.queue");
      if (!queueCard) return;

      const kindTasks = allTasks.filter((t) => (t.kind || "video") === kind && !t.archived);
      let banner = $id(`hhd-qpct-banner-${kind}`);
      if (!kindTasks.length) {
        if (banner) banner.remove();
        return;
      }

      if (!banner) {
        banner = document.createElement("div");
        banner.id = `hhd-qpct-banner-${kind}`;
        banner.className = "hhd-live-progress";
        banner.style.margin = "8px 0 12px 0";
        const toolbar = queueCard.querySelector(".queue-toolbar");
        if (toolbar) {
          toolbar.parentNode.insertBefore(banner, toolbar);
        } else {
          queueCard.insertBefore(banner, queueCard.firstChild);
        }
      }

      const total = kindTasks.length;
      const doneCnt = kindTasks.filter((t) => t.status === "done").length;
      const errCnt = kindTasks.filter((t) => ["failed", "needs_review"].includes(t.status)).length;
      const activeList = kindTasks.filter((t) =>
        ["connecting_account", "opening_chat", "sending", "generating", "downloading", "merging"].includes(t.status)
      );
      const queuedCnt = kindTasks.filter((t) => t.status === "queued").length;

      let sumPct = 0;
      for (const t of kindTasks) {
        sumPct += computeSingleTaskPct(t);
      }
      const overallPct = total > 0 ? Math.min(100, Math.round((sumPct / total) * 10) / 10) : 0;
      const pctStr = doneCnt === total ? "100%" : `${overallPct.toFixed(1)}%`;

      let pillCls = "is-idle";
      let pillTxt = "Sẵn sàng chờ lệnh";
      let fillCls = "";
      let numCls = "";

      if (doneCnt === total) {
        pillCls = "is-done";
        pillTxt = `HOÀN TẤT 100% (${doneCnt}/${total} tác vụ)`;
        fillCls = "is-done";
        numCls = "done";
      } else if (activeList.length > 0 || (qRunning && queuedCnt > 0)) {
        pillCls = "is-alive";
        pillTxt = `ĐANG HOẠT ĐỘNG MƯỢT · ${activeList.length} luồng đang xử lý · ${queuedCnt} chờ lượt`;
        fillCls = "is-running";
      } else if (errCnt > 0 && queuedCnt === 0) {
        pillCls = "is-failed";
        pillTxt = `ĐÃ DỪNG · Hoàn tất ${doneCnt}/${total} · Có ${errCnt} tác vụ cần xử lý`;
        fillCls = "is-failed";
        numCls = "failed";
      } else {
        pillCls = "is-paused";
        pillTxt = `ĐANG TẠM DỪNG · Đã xong ${doneCnt}/${total} (Bấm "▶ Bắt đầu chạy" để chạy tiếp ${queuedCnt} cảnh)`;
      }

      banner.innerHTML = `
        <div class="hhd-live-progress-head">
          <span class="hhd-hb-pill ${pillCls}">
            <span class="hhd-hb-dot"></span>
            <span>${pillTxt}</span>
          </span>
          <span class="hhd-live-pct-num ${numCls}">${pctStr}</span>
        </div>
        <div class="hhd-pct-track">
          <div class="hhd-pct-fill ${fillCls}" style="width:${Math.max(1.5, doneCnt === total ? 100 : overallPct)}%"></div>
          <div class="hhd-pct-track-label">Tổng tiến độ hàng đợi: ${pctStr} (${doneCnt}/${total} hoàn tất)</div>
        </div>
      `;

      // Hiển thị % chi tiết trên từng dòng task đang chạy
      rowsTbody.querySelectorAll("tr").forEach((tr) => {
        const btn = tr.querySelector("button[data-id]");
        const tid = btn ? btn.dataset.id : "";
        if (!tid) return;
        const taskObj = kindTasks.find((x) => x.id === tid);
        const progBox = tr.querySelector(".task-progress");
        if (!taskObj || !progBox) return;

        const rowPct = computeSingleTaskPct(taskObj);
        const isActRow = ["connecting_account", "opening_chat", "sending", "generating", "downloading", "merging"].includes(
          taskObj.status
        );
        let barWrap = progBox.querySelector(".hhd-row-pct-bar");
        if (!barWrap) {
          barWrap = document.createElement("div");
          barWrap.className = "hhd-row-pct-bar";
          progBox.appendChild(barWrap);
        }
        barWrap.innerHTML = `
          <div class="hhd-row-pct-track">
            <div class="hhd-row-pct-fill ${isActRow ? "active" : ""}" style="width:${Math.max(3, rowPct)}%"></div>
          </div>
          <span class="hhd-row-pct-txt">${rowPct}%</span>
        `;
      });
    });
  }

  function installBulkSelectedMediaPurge() {
    if (window.__hhdBulkPurgeInstalled) return;
    window.__hhdBulkPurgeInstalled = true;

    const lastClickedRowIdx = { image: -1, video: -1 };

    function getKindSelectedSet(kind) {
      try {
        if (typeof selected !== "undefined" && selected && selected[kind]) {
          return selected[kind];
        }
      } catch (_) {}
      return null;
    }

    function syncPurgeToolbarCounts() {
      ["image", "video"].forEach((kind) => {
        const selSet = getKindSelectedSet(kind);
        const rowsEl = $id(`${kind}-rows`);
        const purgeBtn = $id(`hhd-purge-selected-${kind}`);
        const selBadge = $id(`hhd-sel-count-badge-${kind}`);

        // Làm sạch các ID đã bị xóa khỏi state.tasks để bộ đếm luôn chính xác 100%
        if (selSet && typeof state !== "undefined" && Array.isArray(state.tasks)) {
          const liveTaskIds = new Set(state.tasks.filter((t) => t.kind === kind).map((t) => t.id));
          Array.from(selSet).forEach((id) => {
            if (!liveTaskIds.has(id)) selSet.delete(id);
          });
        }

        const cnt = selSet ? selSet.size : 0;
        if (selBadge) {
          selBadge.textContent = cnt > 0 ? `${cnt} đã chọn` : "";
          selBadge.style.display = cnt > 0 ? "inline-flex" : "none";
        }
        if (purgeBtn) {
          const noun = kind === "image" ? "ảnh" : "video";
          purgeBtn.textContent = cnt > 0 ? `🗑 Xóa tất cả ${noun} đã chọn (${cnt})` : `🗑 Xóa tất cả ${noun} đã chọn`;
          purgeBtn.style.opacity = cnt > 0 ? "1" : "0.65";
          purgeBtn.style.background = cnt > 0 ? "rgba(220, 38, 38, 0.25)" : "rgba(220, 38, 38, 0.1)";
          purgeBtn.style.borderColor = cnt > 0 ? "#ef4444" : "rgba(239, 68, 68, 0.35)";
          purgeBtn.style.color = cnt > 0 ? "#fecaca" : "#fca5a5";
        }

        // Nút xóa nhanh toàn bộ ảnh đính kèm trong "Ảnh dùng chung cho mọi prompt"
        try {
          if (typeof sharedRefs !== "undefined" && sharedRefs && Array.isArray(sharedRefs[kind])) {
            const refListEl = $id(`${kind}-ref-list`);
            if (refListEl) {
              let clrBtn = $id(`hhd-clear-shared-refs-${kind}`);
              if (sharedRefs[kind].length > 0) {
                if (!clrBtn) {
                  clrBtn = document.createElement("button");
                  clrBtn.type = "button";
                  clrBtn.id = `hhd-clear-shared-refs-${kind}`;
                  clrBtn.className = "text-btn";
                  clrBtn.style.cssText =
                    "margin-top:6px;padding:4px 9px;border-radius:6px;border:1px solid rgba(239,68,68,0.45);background:rgba(185,28,28,0.2);color:#fca5a5;font-size:11.5px;font-weight:700;";
                  clrBtn.onclick = () => {
                    if (typeof clearSharedRefs === "function") {
                      clearSharedRefs(kind);
                      showToast("🗑 Đã xóa sạch tất cả ảnh tham chiếu đính kèm!");
                    }
                  };
                  refListEl.insertAdjacentElement("afterend", clrBtn);
                }
                clrBtn.textContent = `🗑 Xóa tất cả ảnh đã chọn (${sharedRefs[kind].length} ảnh đính kèm)`;
                clrBtn.style.display = "inline-flex";
              } else if (clrBtn) {
                clrBtn.style.display = "none";
              }
            }
          }
        } catch (_) {}

        if (rowsEl && selSet) {
          const allChks = Array.from(rowsEl.querySelectorAll(".row-check"));
          const selAllBox = $id(`select-${kind}`);
          if (selAllBox && allChks.length > 0) {
            const everyOn = allChks.every((c) => selSet.has(c.dataset.id));
            const someOn = allChks.some((c) => selSet.has(c.dataset.id));
            selAllBox.checked = everyOn;
            selAllBox.indeterminate = !everyOn && someOn;
          }
        }
      });
    }

    ["image", "video"].forEach((kind) => {
      const rowsEl = $id(`${kind}-rows`);
      const toolbar = rowsEl ? rowsEl.closest(".queue")?.querySelector(".queue-toolbar") : null;
      if (!toolbar || $id(`hhd-purge-selected-${kind}`)) return;

      const noun = kind === "image" ? "ảnh" : "video";
      const anchor =
        toolbar.querySelector(`[data-retry-kind="${kind}"]`) ||
        toolbar.querySelector(`[data-delete-all-kind="${kind}"]`) ||
        toolbar.querySelector(`#cancel-${kind}-selected`);

      const controlsHtml = `
        <span id="hhd-sel-count-badge-${kind}" style="display:none;align-items:center;padding:2px 8px;border-radius:999px;background:rgba(56,189,248,0.2);border:1px solid rgba(56,189,248,0.45);color:#7dd3fc;font-size:11px;font-weight:800;"></span>
        <button type="button" class="text-btn" id="hhd-qsel-done-${kind}" style="color:#34d399;font-weight:700;" title="Tích chọn nhanh tất cả các mục đã Hoàn tất đang hiển thị">☑ Chọn Hoàn tất</button>
        <button type="button" class="text-btn" id="hhd-qsel-fail-${kind}" style="color:#fbbf24;font-weight:700;" title="Tích chọn nhanh tất cả các mục bị Lỗi đang hiển thị">☑ Chọn Lỗi</button>
        <button type="button" class="text-btn" id="hhd-purge-selected-${kind}"
          style="padding:4px 10px;border-radius:7px;border:1px solid rgba(239,68,68,0.45);background:rgba(220,38,38,0.15);color:#fca5a5;font-weight:800;"
          title="Xóa sạch tất cả ${noun} đã tích chọn (xóa khỏi Hàng đợi + xóa khỏi Thư viện + xóa luôn file ${noun} gốc trên máy)">
          🗑 Xóa tất cả ${noun} đã chọn
        </button>
      `;

      const selectLabel = toolbar.querySelector(`#select-${kind}`)?.closest("label");
      if (selectLabel && !$id(`hhd-sel-count-badge-${kind}`)) {
        selectLabel.insertAdjacentHTML(
          "afterend",
          `<span id="hhd-sel-count-badge-${kind}" style="display:none;align-items:center;padding:2px 8px;border-radius:999px;background:rgba(56,189,248,0.2);border:1px solid rgba(56,189,248,0.45);color:#7dd3fc;font-size:11px;font-weight:800;"></span>`
        );
      }

      if (anchor) {
        anchor.insertAdjacentHTML(
          "afterend",
          `
          <button type="button" class="text-btn" id="hhd-qsel-done-${kind}" style="color:#34d399;font-weight:700;" title="Tích chọn nhanh tất cả ${noun} đã Hoàn tất">☑ Chọn Hoàn tất</button>
          <button type="button" class="text-btn" id="hhd-qsel-fail-${kind}" style="color:#fbbf24;font-weight:700;" title="Tích chọn nhanh tất cả task bị Lỗi">☑ Chọn Lỗi</button>
          <button type="button" class="text-btn" id="hhd-purge-selected-${kind}"
            style="padding:4px 10px;border-radius:7px;border:1px solid rgba(239,68,68,0.45);background:rgba(220,38,38,0.15);color:#fca5a5;font-weight:800;"
            title="Xóa sạch tất cả ${noun} đã tích chọn (xóa khỏi Hàng đợi + xóa khỏi Thư viện + xóa luôn file gốc trên ổ đĩa)">
            🗑 Xóa tất cả ${noun} đã chọn
          </button>
          `
        );
      } else {
        toolbar.insertAdjacentHTML("afterbegin", controlsHtml);
      }

      // Chọn nhanh toàn bộ Hoàn tất / Lỗi
      const quickSelectByStatus = (targetStatuses, labelName) => {
        const selSet = getKindSelectedSet(kind);
        if (!selSet || typeof state === "undefined") return;
        const visibleIds = new Set(Array.from(rowsEl.querySelectorAll(".row-check")).map((c) => c.dataset.id));
        const matched = (state.tasks || []).filter(
          (t) => t.kind === kind && visibleIds.has(t.id) && targetStatuses.includes(t.status)
        );
        if (!matched.length) {
          showToast(`Không có tác vụ ${labelName} nào trong danh sách hiện tại.`, true);
          return;
        }
        const alreadyAll = matched.every((t) => selSet.has(t.id));
        matched.forEach((t) => {
          if (alreadyAll) selSet.delete(t.id);
          else selSet.add(t.id);
        });
        if (typeof renderRows === "function") renderRows(kind);
        syncPurgeToolbarCounts();
        showToast(alreadyAll ? `Đã bỏ chọn ${matched.length} mục ${labelName}.` : `☑ Đã chọn tất cả ${matched.length} mục ${labelName}!`);
      };

      const btnDone = $id(`hhd-qsel-done-${kind}`);
      if (btnDone) btnDone.onclick = () => quickSelectByStatus(["done"], "Hoàn tất");

      const btnFail = $id(`hhd-qsel-fail-${kind}`);
      if (btnFail) btnFail.onclick = () => quickSelectByStatus(["failed", "needs_review"], "Lỗi");

      // Hỗ trợ giữ Shift + Click để chọn nhanh cả dải hàng chục/hàng trăm ảnh!
      rowsEl.addEventListener("click", (ev) => {
        const chk = ev.target.closest(".row-check");
        if (!chk) return;
        const selSet = getKindSelectedSet(kind);
        const allChks = Array.from(rowsEl.querySelectorAll(".row-check"));
        const curIdx = allChks.indexOf(chk);
        if (ev.shiftKey && lastClickedRowIdx[kind] >= 0 && curIdx >= 0 && selSet) {
          const [a, b] = [Math.min(lastClickedRowIdx[kind], curIdx), Math.max(lastClickedRowIdx[kind], curIdx)];
          const targetChecked = chk.checked;
          for (let i = a; i <= b; i++) {
            const tid = allChks[i].dataset.id;
            allChks[i].checked = targetChecked;
            if (targetChecked) selSet.add(tid);
            else selSet.delete(tid);
          }
        }
        if (curIdx >= 0) lastClickedRowIdx[kind] = curIdx;
        setTimeout(syncPurgeToolbarCounts, 10);
      });

      const selAllEl = $id(`select-${kind}`);
      if (selAllEl) {
        selAllEl.addEventListener("change", () => setTimeout(syncPurgeToolbarCounts, 15));
      }

      // Nút XÓA TẤT CẢ ẢNH ĐÃ CHỌN (xóa sạch cả Hàng đợi + Thư viện + File trên ổ đĩa!)
      const btnPurge = $id(`hhd-purge-selected-${kind}`);
      if (btnPurge) {
        btnPurge.onclick = async () => {
          const selSet = getKindSelectedSet(kind);
          const ids = selSet ? Array.from(selSet) : [];
          if (!ids.length) {
            showToast(`Hãy tích chọn ít nhất 1 ${noun} (hoặc bấm Chọn tất cả / Chọn Hoàn tất / Chọn Lỗi) trước khi xóa!`, true);
            return;
          }
          const confirmMsg =
            `Xóa tất cả ${ids.length} ${noun} đã chọn?\n\n` +
            `• Xóa khỏi Hàng đợi đang hiển thị\n` +
            `• Xóa khỏi Thư viện (${kind === "image" ? "Ảnh" : "Video"})\n` +
            `• Xóa vĩnh viễn file ${noun} kết quả trên ổ đĩa`;
          if (!confirm(confirmMsg)) return;

          const origTxt = btnPurge.textContent;
          try {
            btnPurge.disabled = true;
            btnPurge.textContent = `⏳ Đang xóa ${ids.length} ${noun}...`;
            const res = await apiJson("/api/hhd/tasks/purge-selected-media", "POST", {
              ids,
              delete_files: true,
            });
            if (selSet) selSet.clear();
            try {
              if (typeof librarySignature !== "undefined") librarySignature = null;
            } catch (_) {}
            if (typeof refresh === "function") await refresh();
            syncPurgeToolbarCounts();
            showToast(
              `✅ Đã xóa sạch ${res.deleted_tasks || ids.length} tác vụ & ${res.deleted_files || 0} file ${noun} khỏi máy!`
            );
          } catch (e) {
            showToast(e.message, true);
          } finally {
            btnPurge.disabled = false;
            btnPurge.textContent = origTxt;
            syncPurgeToolbarCounts();
          }
        };
      }
    });

    setInterval(syncPurgeToolbarCounts, 900);
    setTimeout(syncPurgeToolbarCounts, 300);
  }

  function installQueuePercentageMonitor() {
    if (window.__hhdQueuePctInstalled) return;
    window.__hhdQueuePctInstalled = true;
    setInterval(updateQueuePercentageBanners, 1200);
    setTimeout(updateQueuePercentageBanners, 500);
  }


  // ===========================================================================
  // HỆ THỐNG MENU CHUỘT PHẢI ĐA NĂNG & POPUP THUỘC TÍNH PHONG CÁCH / NHÂN VẬT
  // ===========================================================================
  const STYLE_EXTRAS_KEY = "hhd_style_extras_v1";
  let activeRichSelectEl = null;

  function loadStyleExtrasMap() {
    try {
      return JSON.parse(localStorage.getItem(STYLE_EXTRAS_KEY) || "{}") || {};
    } catch (_) {
      return {};
    }
  }

  function saveStyleExtras(tplId, patch) {
    if (!tplId) return;
    try {
      const all = loadStyleExtrasMap();
      all[tplId] = { ...(all[tplId] || {}), ...patch };
      localStorage.setItem(STYLE_EXTRAS_KEY, JSON.stringify(all));
    } catch (_) {}
  }

  function getMergedStyle(tpl) {
    if (!tpl) return null;
    const ex = loadStyleExtrasMap()[tpl.template_id] || {};
    return {
      ...tpl,
      pinned: ex.pinned !== undefined ? Boolean(ex.pinned) : Boolean(tpl.pinned),
      note: ex.note !== undefined ? String(ex.note) : String(tpl.note || ""),
      bg_lock_enabled: ex.bg_lock_enabled !== undefined ? Boolean(ex.bg_lock_enabled) : Boolean(tpl.bg_lock_enabled),
      bg_lock_text: ex.bg_lock_text !== undefined ? String(ex.bg_lock_text) : String(tpl.bg_lock_text || ""),
      scene_prompt_prefix_enabled:
        ex.scene_prompt_prefix_enabled !== undefined
          ? Boolean(ex.scene_prompt_prefix_enabled)
          : Boolean(tpl.scene_prompt_prefix_enabled),
      scene_prompt_prefix_text:
        ex.scene_prompt_prefix_text !== undefined
          ? String(ex.scene_prompt_prefix_text)
          : String(tpl.scene_prompt_prefix_text || ""),
    };
  }

  function isStylePinned(tpl) {
    const m = getMergedStyle(tpl);
    return Boolean(m && m.pinned);
  }

  async function copyTextSafe(txt, labelMsg) {
    try {
      await navigator.clipboard.writeText(txt || "");
      showToast(labelMsg || "✅ Đã sao chép vào bộ nhớ tạm!");
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = txt || "";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      showToast(labelMsg || "✅ Đã sao chép vào bộ nhớ tạm!");
    }
  }

  function closeStyleContextMenu() {
    const m = $id("hhd-style-ctx-menu");
    if (m) m.remove();
    document.querySelectorAll(".hhd-rich-item.ctx-focus").forEach((el) => el.classList.remove("ctx-focus"));
  }

  function closeRichStylePopup() {
    const p = $id("hhd-rich-style-popup");
    if (p) p.remove();
    document.querySelectorAll(".hhd-rich-style-btn.open").forEach((b) => b.classList.remove("open"));
    activeRichSelectEl = null;
  }

  function syncAllRichStyleButtons() {
    document.querySelectorAll("select.hhd-style-dropdown").forEach((sel) => {
      ensureRichStyleDropdown(sel);
      const wrap = sel.nextElementSibling;
      if (!wrap || !wrap.classList.contains("hhd-rich-style-wrap")) return;
      const btn = wrap.querySelector(".hhd-rich-style-btn .lbl");
      if (!btn) return;
      const totalCount = state.templates.length || 74;
      const found = state.templates.find((t) => t.template_id === sel.value);
      if (found) {
        const pinMark = isStylePinned(found) ? "📌 " : "🎨 ";
        btn.textContent = `${pinMark}${found.name}`;
        btn.style.color = "#6ee7b7";
      } else {
        btn.textContent = `-- Chọn khóa Phong cách (${totalCount}+ Style Triệu View HHD) --`;
        btn.style.color = "#f1f5f9";
      }
    });
  }

  function selectStyleForDropdown(sel, tplId) {
    if (!sel) return;
    sel.value = tplId || "";
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    if (tplId) {
      state.selectedTemplateId = tplId;
      renderStyleGrid();
    }
    syncAllRichStyleButtons();
  }

  function applyStyleAcrossAllTabs(tplId) {
    document.querySelectorAll("select.hhd-style-dropdown").forEach((sel) => {
      sel.value = tplId || "";
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    state.selectedTemplateId = tplId || "";
    renderStyleGrid();
    syncAllRichStyleButtons();
    const tpl = state.templates.find((t) => t.template_id === tplId);
    if (tpl) {
      showToast(`⚡ Đã đồng bộ Style "${tpl.name}" cho toàn bộ các Tab!`);
    }
  }

  function importStyleJsonFromDisk() {
    const inp = document.createElement("input");
    inp.type = "file";
    inp.accept = ".json,application/json";
    inp.onchange = async () => {
      const f = inp.files && inp.files[0];
      if (!f) return;
      try {
        const txt = await f.text();
        const parsed = JSON.parse(txt);
        const list = Array.isArray(parsed)
          ? parsed
          : Array.isArray(parsed.templates)
          ? parsed.templates
          : parsed.name
          ? [parsed]
          : [];
        if (!list.length) throw new Error("File JSON không chứa mẫu phong cách hợp lệ.");
        let lastTpl = null;
        for (const item of list) {
          if (!item.name) continue;
          const res = await apiJson("/api/hhd/style-templates", "POST", {
            name: item.name,
            category: item.category || "custom",
            pinned: Boolean(item.pinned),
            note: item.note || "",
            style_lock_enabled: item.style_lock_enabled !== false,
            style_lock_text: item.style_lock_text || "",
            char_lock_enabled: Boolean(item.char_lock_enabled || item.char_lock_text),
            char_lock_text: item.char_lock_text || "",
            bg_lock_enabled: Boolean(item.bg_lock_enabled || item.bg_lock_text),
            bg_lock_text: item.bg_lock_text || "",
            scene_prompt_prefix_enabled: Boolean(item.scene_prompt_prefix_enabled || item.scene_prompt_prefix_text),
            scene_prompt_prefix_text: item.scene_prompt_prefix_text || "",
            negative_enabled: Boolean(item.negative_enabled || item.negative_text),
            negative_text: item.negative_text || "",
          });
          state.templates = res.templates || state.templates;
          lastTpl = res.template;
          if (lastTpl && lastTpl.template_id) {
            saveCatOverride(lastTpl.template_id, item.category || "custom");
            saveStyleExtras(lastTpl.template_id, {
              pinned: Boolean(item.pinned),
              note: item.note || "",
              bg_lock_enabled: Boolean(item.bg_lock_enabled || item.bg_lock_text),
              bg_lock_text: item.bg_lock_text || "",
              scene_prompt_prefix_enabled: Boolean(item.scene_prompt_prefix_enabled || item.scene_prompt_prefix_text),
              scene_prompt_prefix_text: item.scene_prompt_prefix_text || "",
            });
          }
        }
        if (lastTpl) state.selectedTemplateId = lastTpl.template_id;
        renderStyleGrid();
        populateQuickStyleSelects();
        showToast(`📥 Đã nhập thành công ${list.length} phong cách vào Kho!`);
      } catch (e) {
        showToast("Lỗi nhập file JSON: " + e.message, true);
      }
    };
    inp.click();
  }

  function exportSingleStyleJson(tpl) {
    const m = getMergedStyle(tpl);
    if (!m) return;
    const cleanData = { ...m, category: resolveStyleCategory(m) };
    const blob = new Blob([JSON.stringify(cleanData, null, 2)], { type: "application/json;charset=utf-8" });
    const a = document.createElement("a");
    const safeName = (m.name || "HHD_Style").replace(/[^a-zA-Z0-9À-ỹ_-]+/g, "_");
    a.href = URL.createObjectURL(blob);
    a.download = `Style_${safeName}.json`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      URL.revokeObjectURL(a.href);
      a.remove();
    }, 500);
    showToast(`📤 Đã xuất file Style_${safeName}.json!`);
  }

  async function duplicateStyleTemplate(tpl) {
    const m = getMergedStyle(tpl);
    if (!m) return;
    const cat = resolveStyleCategory(m);
    const copyName = `${m.name} (Bản sao)`;
    try {
      const res = await apiJson("/api/hhd/style-templates", "POST", {
        template_id: "",
        name: copyName,
        category: cat,
        pinned: m.pinned,
        note: m.note,
        style_lock_enabled: Boolean(m.style_lock_enabled),
        style_lock_text: m.style_lock_text || "",
        char_lock_enabled: Boolean(m.char_lock_enabled),
        char_lock_text: m.char_lock_text || "",
        bg_lock_enabled: Boolean(m.bg_lock_enabled),
        bg_lock_text: m.bg_lock_text || "",
        scene_prompt_prefix_enabled: Boolean(m.scene_prompt_prefix_enabled),
        scene_prompt_prefix_text: m.scene_prompt_prefix_text || "",
        negative_enabled: Boolean(m.negative_enabled),
        negative_text: m.negative_text || "",
      });
      state.templates = res.templates || [];
      if (res.template && res.template.template_id) {
        saveCatOverride(res.template.template_id, cat);
        saveStyleExtras(res.template.template_id, {
          pinned: m.pinned,
          note: m.note,
          bg_lock_enabled: m.bg_lock_enabled,
          bg_lock_text: m.bg_lock_text,
          scene_prompt_prefix_enabled: m.scene_prompt_prefix_enabled,
          scene_prompt_prefix_text: m.scene_prompt_prefix_text,
        });
        state.selectedTemplateId = res.template.template_id;
      }
      renderStyleGrid();
      populateQuickStyleSelects();
      if ($id("hhd-rich-style-popup") && activeRichSelectEl) {
        renderRichStylePopupList($id("hhd-rich-style-popup"), activeRichSelectEl);
      }
      showToast(`📋 Đã nhân bản thành "${copyName}"!`);
    } catch (e) {
      showToast(e.message, true);
    }
  }

  async function deleteStyleWithConfirm(tpl) {
    if (!tpl) return;
    if (!confirm(`Bạn có chắc muốn xóa phong cách "${tpl.name}" khỏi kho không?`)) return;
    try {
      const res = await apiJson(`/api/hhd/style-templates/${encodeURIComponent(tpl.template_id)}`, "DELETE");
      state.templates = res.templates || [];
      if (state.selectedTemplateId === tpl.template_id) {
        state.selectedTemplateId = state.templates[0] ? state.templates[0].template_id : "";
      }
      document.querySelectorAll("select.hhd-style-dropdown").forEach((sel) => {
        if (sel.value === tpl.template_id) sel.value = "";
      });
      renderStyleGrid();
      populateQuickStyleSelects();
      if ($id("hhd-rich-style-popup") && activeRichSelectEl) {
        renderRichStylePopupList($id("hhd-rich-style-popup"), activeRichSelectEl);
      }
      showToast(`🗑️ Đã xóa phong cách "${tpl.name}".`);
    } catch (e) {
      showToast(e.message, true);
    }
  }

  async function togglePinStyle(tpl) {
    const m = getMergedStyle(tpl);
    if (!m) return;
    const nextPin = !m.pinned;
    saveStyleExtras(m.template_id, { pinned: nextPin });
    try {
      const cat = resolveStyleCategory(m);
      const res = await apiJson("/api/hhd/style-templates", "POST", {
        ...m,
        category: cat,
        pinned: nextPin,
      });
      state.templates = res.templates || state.templates;
    } catch (_) {}
    renderStyleGrid();
    populateQuickStyleSelects();
    if ($id("hhd-rich-style-popup") && activeRichSelectEl) {
      renderRichStylePopupList($id("hhd-rich-style-popup"), activeRichSelectEl);
    }
    showToast(nextPin ? `📌 Đã ghim "${m.name}" lên đầu danh sách!` : `📍 Đã bỏ ghim "${m.name}".`);
  }

  function openStylePropertiesModal(tpl, mode) {
    const existing = $id("hhd-style-modal-backdrop");
    if (existing) existing.remove();

    const isCreate = mode === "create" || !tpl;
    const isView = mode === "view" && !isCreate;
    const m = isCreate
      ? {
          template_id: "",
          name: "",
          category: "custom",
          pinned: false,
          note: "",
          style_lock_enabled: true,
          style_lock_text: "",
          char_lock_enabled: true,
          char_lock_text: "",
          bg_lock_enabled: false,
          bg_lock_text: "",
          scene_prompt_prefix_enabled: false,
          scene_prompt_prefix_text: "",
          negative_enabled: true,
          negative_text: "blurry, deformed hands, extra limbs, subtitles, text overlay, watermark",
        }
      : getMergedStyle(tpl);

    const catId = isCreate ? "custom" : resolveStyleCategory(m);
    const catMeta = getCategoryMeta(catId);

    const backdrop = document.createElement("div");
    backdrop.id = "hhd-style-modal-backdrop";
    backdrop.className = "hhd-prop-backdrop";

    if (isView) {
      const blocks = [
        { title: "🔒 Style Lock (Khóa Phong Cách Hình Ảnh)", enabled: m.style_lock_enabled, text: m.style_lock_text },
        { title: "👤 Character Lock (Khóa Nhân Vật Chung)", enabled: m.char_lock_enabled, text: m.char_lock_text },
        { title: "🏞️ Environment / BG Lock (Khóa Bối Cảnh)", enabled: m.bg_lock_enabled, text: m.bg_lock_text },
        { title: "🎬 Scene Prefix (Tiền Tố Đầu Cảnh)", enabled: m.scene_prompt_prefix_enabled, text: m.scene_prompt_prefix_text },
        { title: "🚫 Negative Prompt (Từ Khóa Loại Trừ)", enabled: m.negative_enabled, text: m.negative_text },
      ];
      backdrop.innerHTML = `
        <div class="hhd-prop-modal">
          <div class="hhd-prop-head">
            <div>
              <h3>👁️ ${escHtml(m.name)}</h3>
              <div style="margin-top:4px;display:flex;gap:6px;flex-wrap:wrap;">
                <span class="hhd-tag cat">${escHtml(catMeta.label)}</span>
                ${m.pinned ? `<span class="hhd-tag pin">📌 Đã ghim yêu thích</span>` : ""}
              </div>
            </div>
            <button type="button" class="btn secondary" id="hhd-prop-close" style="padding:5px 11px;">✕ Đóng</button>
          </div>
          <div class="hhd-prop-body">
            ${
              m.note
                ? `<div class="hhd-prop-block" style="border-color:rgba(245,158,11,0.4);">
                     <div class="hhd-prop-block-head"><span style="color:#fbbf24;">📝 Ghi chú / Mẹo sử dụng</span></div>
                     <pre class="hhd-prop-pre">${escHtml(m.note)}</pre>
                   </div>`
                : ""
            }
            ${blocks
              .map(
                (b, idx) => `
              <div class="hhd-prop-block">
                <div class="hhd-prop-block-head">
                  <span>${b.title} ${
                  b.enabled && b.text
                    ? `<span style="color:#34d399;font-size:11px;">(● Đang bật)</span>`
                    : `<span style="color:#64748b;font-size:11px;">(○ Đang tắt / Trống)</span>`
                }</span>
                  ${
                    b.text
                      ? `<button type="button" class="hhd-rich-mini-btn hhd-copy-part" data-idx="${idx}" style="height:24px;font-size:11px;">📋 Copy</button>`
                      : ""
                  }
                </div>
                <pre class="hhd-prop-pre" style="color:${b.text ? "#e2e8f0" : "#64748b"};">${escHtml(
                  b.text || "(Chưa thiết lập nội dung cho mục này)"
                )}</pre>
              </div>`
              )
              .join("")}
          </div>
          <div class="hhd-prop-foot">
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn secondary" id="hhd-prop-copy-all">📑 Copy Trọn Bộ Khóa</button>
              <button type="button" class="btn secondary" id="hhd-prop-dup">📋 Nhân Bản</button>
              <button type="button" class="btn secondary" id="hhd-prop-export">📤 Xuất JSON</button>
            </div>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn secondary" id="hhd-prop-apply-all">⚡ Chọn cho mọi Tab</button>
              <button type="button" class="btn primary" id="hhd-prop-switch-edit">✏️ Chỉnh sửa thuộc tính</button>
            </div>
          </div>
        </div>
      `;
      document.body.appendChild(backdrop);
      backdrop.querySelector("#hhd-prop-close").onclick = () => backdrop.remove();
      backdrop.onclick = (e) => {
        if (e.target === backdrop) backdrop.remove();
      };
      backdrop.querySelectorAll(".hhd-copy-part").forEach((btn) => {
        btn.onclick = () => {
          const b = blocks[Number(btn.dataset.idx)];
          if (b && b.text) copyTextSafe(b.text, `📋 Đã copy ${b.title}!`);
        };
      });
      backdrop.querySelector("#hhd-prop-copy-all").onclick = () => {
        const full = formatPromptWithLocks("[Cảnh hành động của bạn]", m, [], "");
        copyTextSafe(full, "📑 Đã copy trọn bộ Prompt khóa!");
      };
      backdrop.querySelector("#hhd-prop-dup").onclick = async () => {
        await duplicateStyleTemplate(m);
        backdrop.remove();
      };
      backdrop.querySelector("#hhd-prop-export").onclick = () => exportSingleStyleJson(m);
      backdrop.querySelector("#hhd-prop-apply-all").onclick = () => {
        applyStyleAcrossAllTabs(m.template_id);
        backdrop.remove();
      };
      backdrop.querySelector("#hhd-prop-switch-edit").onclick = () => {
        backdrop.remove();
        openStylePropertiesModal(m, "edit");
      };
      return;
    }

    // Chế độ Sửa / Tạo mới đầy đủ 7 thuộc tính
    backdrop.innerHTML = `
      <div class="hhd-prop-modal">
        <div class="hhd-prop-head">
          <h3>${isCreate ? "➕ Tạo Phong Cách Mới (Đầy Đủ Thuộc Tính)" : `✏️ Chỉnh Sửa Phong Cách: ${escHtml(m.name)}`}</h3>
          <button type="button" class="btn secondary" id="hhd-prop-close" style="padding:5px 11px;">✕ Đóng</button>
        </div>
        <div class="hhd-prop-body">
          <div class="form-grid">
            <label>Tên Phong Cách *
              <input id="hhd-md-name" value="${escHtml(m.name)}" placeholder="VD: Mèo mập đi câu cá 3D">
            </label>
            <label>Nhóm Phong Cách
              <select id="hhd-md-cat">
                ${STYLE_CATEGORIES.map(
                  (c) => `<option value="${escHtml(c.id)}" ${c.id === catId ? "selected" : ""}>${escHtml(c.label)}</option>`
                ).join("")}
              </select>
            </label>
          </div>

          <div class="form-grid" style="align-items:center;">
            <label>📝 Ghi chú / Mẹo dùng riêng (Tùy chọn)
              <input id="hhd-md-note" value="${escHtml(m.note || "")}" placeholder="VD: Hợp video dọc 9:16, nhịp nhanh hài hước...">
            </label>
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;padding-top:18px;color:#fde68a;font-weight:700;">
              <input type="checkbox" id="hhd-md-pin" ${m.pinned ? "checked" : ""}>
              📌 Ghim phong cách này lên đầu danh sách Yêu thích
            </label>
          </div>

          <div class="hhd-prop-block">
            <div class="hhd-prop-block-head">
              <label style="display:flex;align-items:center;gap:7px;margin:0;cursor:pointer;color:#38bdf8;">
                <input type="checkbox" id="hhd-md-style-en" ${m.style_lock_enabled !== false ? "checked" : ""}>
                🔒 Khóa Phong Cách Hình Ảnh (Style Lock - Tiếng Anh)
              </label>
            </div>
            <textarea id="hhd-md-style-txt" rows="3" placeholder="Hyper-detailed 3D animated...">${escHtml(m.style_lock_text || "")}</textarea>
          </div>

          <div class="hhd-prop-block">
            <div class="hhd-prop-block-head">
              <label style="display:flex;align-items:center;gap:7px;margin:0;cursor:pointer;color:#fbbf24;">
                <input type="checkbox" id="hhd-md-char-en" ${m.char_lock_enabled ? "checked" : ""}>
                👤 Khóa Nhân Vật Chung (Character Lock - Đồng nhất tạo hình)
              </label>
            </div>
            <textarea id="hhd-md-char-txt" rows="2" placeholder="Render every character as...">${escHtml(m.char_lock_text || "")}</textarea>
          </div>

          <div class="hhd-prop-block">
            <div class="hhd-prop-block-head">
              <label style="display:flex;align-items:center;gap:7px;margin:0;cursor:pointer;color:#6ee7b7;">
                <input type="checkbox" id="hhd-md-bg-en" ${m.bg_lock_enabled ? "checked" : ""}>
                🏞️ Thuộc Tính Phụ 1: Khóa Bối Cảnh Cố Định (Background / Environment Lock)
              </label>
            </div>
            <textarea id="hhd-md-bg-txt" rows="2" placeholder="VD: Keep the exact same cozy wooden kitchen background across all shots...">${escHtml(
              m.bg_lock_text || ""
            )}</textarea>
          </div>

          <div class="hhd-prop-block">
            <div class="hhd-prop-block-head">
              <label style="display:flex;align-items:center;gap:7px;margin:0;cursor:pointer;color:#c084fc;">
                <input type="checkbox" id="hhd-md-pfx-en" ${m.scene_prompt_prefix_enabled ? "checked" : ""}>
                🎬 Thuộc Tính Phụ 2: Tiền Tố Đầu Mỗi Cảnh (Scene Prompt Prefix / Góc máy cố định)
              </label>
            </div>
            <textarea id="hhd-md-pfx-txt" rows="2" placeholder="VD: Smooth 60fps gimbal tracking shot, golden-hour rim light...">${escHtml(
              m.scene_prompt_prefix_text || ""
            )}</textarea>
          </div>

          <div class="hhd-prop-block">
            <div class="hhd-prop-block-head">
              <label style="display:flex;align-items:center;gap:7px;margin:0;cursor:pointer;color:#fca5a5;">
                <input type="checkbox" id="hhd-md-neg-en" ${m.negative_enabled ? "checked" : ""}>
                🚫 Từ Khóa Loại Trừ (Negative Prompt - Chống lỗi AI)
              </label>
            </div>
            <textarea id="hhd-md-neg-txt" rows="2" placeholder="blurry, extra fingers, watermark, text...">${escHtml(m.negative_text || "")}</textarea>
          </div>
        </div>
        <div class="hhd-prop-foot">
          <div>
            ${
              !isCreate
                ? `<button type="button" class="btn secondary" id="hhd-md-del" style="border-color:rgba(239,68,68,0.5);color:#fca5a5;">🗑️ Xóa Style này</button>`
                : ""
            }
          </div>
          <div style="display:flex;gap:8px;">
            <button type="button" class="btn secondary" id="hhd-md-cancel">Hủy</button>
            <button type="button" class="btn primary" id="hhd-md-save">💾 Lưu Đầy Đủ Thuộc Tính</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(backdrop);

    const closeMd = () => backdrop.remove();
    backdrop.querySelector("#hhd-prop-close").onclick = closeMd;
    backdrop.querySelector("#hhd-md-cancel").onclick = closeMd;
    backdrop.onclick = (e) => {
      if (e.target === backdrop) closeMd();
    };
    const delBtn = backdrop.querySelector("#hhd-md-del");
    if (delBtn) {
      delBtn.onclick = async () => {
        closeMd();
        await deleteStyleWithConfirm(m);
      };
    }

    backdrop.querySelector("#hhd-md-save").onclick = async () => {
      const nameVal = backdrop.querySelector("#hhd-md-name").value.trim();
      if (!nameVal) return showToast("Vui lòng nhập Tên Phong Cách!", true);
      const chosenCat = backdrop.querySelector("#hhd-md-cat").value || "custom";
      const pinnedVal = backdrop.querySelector("#hhd-md-pin").checked;
      const noteVal = backdrop.querySelector("#hhd-md-note").value.trim();
      const styleTxt = backdrop.querySelector("#hhd-md-style-txt").value.trim();
      const styleEn = backdrop.querySelector("#hhd-md-style-en").checked && Boolean(styleTxt);
      const charTxt = backdrop.querySelector("#hhd-md-char-txt").value.trim();
      const charEn = backdrop.querySelector("#hhd-md-char-en").checked && Boolean(charTxt);
      const bgTxt = backdrop.querySelector("#hhd-md-bg-txt").value.trim();
      const bgEn = backdrop.querySelector("#hhd-md-bg-en").checked && Boolean(bgTxt);
      const pfxTxt = backdrop.querySelector("#hhd-md-pfx-txt").value.trim();
      const pfxEn = backdrop.querySelector("#hhd-md-pfx-en").checked && Boolean(pfxTxt);
      const negTxt = backdrop.querySelector("#hhd-md-neg-txt").value.trim();
      const negEn = backdrop.querySelector("#hhd-md-neg-en").checked && Boolean(negTxt);

      try {
        const res = await apiJson("/api/hhd/style-templates", "POST", {
          template_id: isCreate ? "" : m.template_id,
          name: nameVal,
          category: chosenCat,
          pinned: pinnedVal,
          note: noteVal,
          style_lock_enabled: styleEn,
          style_lock_text: styleTxt,
          char_lock_enabled: charEn,
          char_lock_text: charTxt,
          bg_lock_enabled: bgEn,
          bg_lock_text: bgTxt,
          scene_prompt_prefix_enabled: pfxEn,
          scene_prompt_prefix_text: pfxTxt,
          negative_enabled: negEn,
          negative_text: negTxt,
        });
        state.templates = res.templates || [];
        const savedTpl = res.template;
        if (savedTpl && savedTpl.template_id) {
          saveCatOverride(savedTpl.template_id, chosenCat);
          saveStyleExtras(savedTpl.template_id, {
            pinned: pinnedVal,
            note: noteVal,
            bg_lock_enabled: bgEn,
            bg_lock_text: bgTxt,
            scene_prompt_prefix_enabled: pfxEn,
            scene_prompt_prefix_text: pfxTxt,
          });
          state.selectedTemplateId = savedTpl.template_id;
          if (activeRichSelectEl) {
            selectStyleForDropdown(activeRichSelectEl, savedTpl.template_id);
          }
        }
        renderStyleGrid();
        populateQuickStyleSelects();
        if ($id("hhd-rich-style-popup") && activeRichSelectEl) {
          renderRichStylePopupList($id("hhd-rich-style-popup"), activeRichSelectEl);
        }
        closeMd();
        showToast(`💾 Đã lưu đầy đủ thuộc tính cho "${nameVal}"!`);
      } catch (e) {
        showToast(e.message, true);
      }
    };
  }

  function showStyleContextMenu(ev, tpl, contextSelectEl) {
    ev.preventDefault();
    ev.stopPropagation();
    closeStyleContextMenu();

    const menu = document.createElement("div");
    menu.id = "hhd-style-ctx-menu";
    menu.className = "hhd-ctx-menu";

    if (!tpl) {
      menu.innerHTML = `
        <div class="hhd-ctx-header">
          <strong>🎨 Quản Lý Kho Phong Cách HHD</strong>
          <small>${state.templates.length} style hiện có</small>
        </div>
        <button type="button" class="hhd-ctx-item" data-act="new"><span>➕ Tạo thêm Style mới...</span></button>
        <button type="button" class="hhd-ctx-item" data-act="import"><span>📥 Nhập thêm Style từ file (.json)</span></button>
      `;
    } else {
      const m = getMergedStyle(tpl);
      const curCat = resolveStyleCategory(m);
      const catMeta = getCategoryMeta(curCat);
      menu.innerHTML = `
        <div class="hhd-ctx-header">
          <strong>${m.pinned ? "📌 " : "🎨 "}${escHtml(m.name)}</strong>
          <small>${escHtml(catMeta.label)}</small>
        </div>
        <button type="button" class="hhd-ctx-item" data-act="view"><span>👁️ Xem chi tiết thuộc tính</span><small style="color:#64748b;">5 lớp</small></button>
        <button type="button" class="hhd-ctx-item" data-act="edit"><span>✏️ Sửa Style &amp; Thuộc tính phụ...</span></button>
        <button type="button" class="hhd-ctx-item" data-act="pin"><span>${
          m.pinned ? "📍 Bỏ ghim khỏi đầu danh sách" : "📌 Ghim yêu thích lên đầu"
        }</span></button>
        <button type="button" class="hhd-ctx-item" data-act="apply-all"><span>⚡ Áp dụng cho tất cả các Tab</span></button>
        <div class="hhd-ctx-sep"></div>
        <button type="button" class="hhd-ctx-item" data-act="dup"><span>📋 Nhân bản (Tạo bản sao)</span></button>
        <button type="button" class="hhd-ctx-item" data-act="move-cat"><span>🏷️ Chuyển nhanh sang Nhóm...</span><span>▾</span></button>
        <div class="hhd-ctx-subchips" id="hhd-ctx-cat-chips">
          ${STYLE_CATEGORIES.map(
            (c) =>
              `<button type="button" class="hhd-ctx-chip ${c.id === curCat ? "active" : ""}" data-cid="${escHtml(c.id)}">${escHtml(
                c.short
              )}</button>`
          ).join("")}
        </div>
        <button type="button" class="hhd-ctx-item" data-act="copy"><span>📑 Copy trọn bộ Prompt khóa</span></button>
        <button type="button" class="hhd-ctx-item" data-act="export"><span>📤 Xuất Style ra file (.json)</span></button>
        <div class="hhd-ctx-sep"></div>
        <button type="button" class="hhd-ctx-item" data-act="new"><span>➕ Tạo thêm Style mới...</span></button>
        <button type="button" class="hhd-ctx-item danger" data-act="delete"><span>🗑️ Xóa Style này</span></button>
      `;
    }

    document.body.appendChild(menu);
    const rect = menu.getBoundingClientRect();
    let left = ev.clientX;
    let top = ev.clientY;
    if (left + rect.width > window.innerWidth - 10) left = Math.max(10, window.innerWidth - rect.width - 10);
    if (top + rect.height > window.innerHeight - 10) top = Math.max(10, window.innerHeight - rect.height - 10);
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;

    menu.onclick = (e) => e.stopPropagation();

    menu.querySelectorAll(".hhd-ctx-item").forEach((btn) => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const act = btn.dataset.act;
        if (act === "move-cat") {
          const box = menu.querySelector("#hhd-ctx-cat-chips");
          if (box) box.classList.toggle("open");
          return;
        }
        closeStyleContextMenu();
        if (act === "new") {
          if (contextSelectEl) activeRichSelectEl = contextSelectEl;
          openStylePropertiesModal(null, "create");
        } else if (act === "import") {
          importStyleJsonFromDisk();
        } else if (act === "view") {
          openStylePropertiesModal(tpl, "view");
        } else if (act === "edit") {
          if (contextSelectEl) activeRichSelectEl = contextSelectEl;
          openStylePropertiesModal(tpl, "edit");
        } else if (act === "pin") {
          await togglePinStyle(tpl);
        } else if (act === "apply-all") {
          applyStyleAcrossAllTabs(tpl.template_id);
          closeRichStylePopup();
        } else if (act === "dup") {
          await duplicateStyleTemplate(tpl);
        } else if (act === "copy") {
          const m = getMergedStyle(tpl);
          copyTextSafe(formatPromptWithLocks("[Nội dung cảnh]", m, [], ""), `📑 Đã copy bộ khóa "${m.name}"!`);
        } else if (act === "export") {
          exportSingleStyleJson(tpl);
        } else if (act === "delete") {
          await deleteStyleWithConfirm(tpl);
        }
      };
    });

    menu.querySelectorAll(".hhd-ctx-chip").forEach((chip) => {
      chip.onclick = async (e) => {
        e.stopPropagation();
        const newCat = chip.dataset.cid;
        closeStyleContextMenu();
        saveCatOverride(tpl.template_id, newCat);
        try {
          const m = getMergedStyle(tpl);
          const res = await apiJson("/api/hhd/style-templates", "POST", { ...m, category: newCat });
          state.templates = res.templates || state.templates;
        } catch (_) {}
        renderStyleGrid();
        populateQuickStyleSelects();
        if ($id("hhd-rich-style-popup") && activeRichSelectEl) {
          renderRichStylePopupList($id("hhd-rich-style-popup"), activeRichSelectEl);
        }
        showToast(`🏷️ Đã chuyển "${tpl.name}" sang nhóm ${getCategoryMeta(newCat).short}!`);
      };
    });
  }

  // Menu chuột phải trên thẻ Nhân vật (.hhd-char-card)
  function showCharContextMenu(ev, charObj) {
    ev.preventDefault();
    ev.stopPropagation();
    closeStyleContextMenu();
    if (!charObj) return;

    const checked = state.selectedCharIds.has(charObj.id);
    const menu = document.createElement("div");
    menu.id = "hhd-style-ctx-menu";
    menu.className = "hhd-ctx-menu";
    menu.innerHTML = `
      <div class="hhd-ctx-header">
        <strong>👤 ${escHtml(charObj.name)}</strong>
        <small>Mã TAG: ${escHtml(charObj.tag)}</small>
      </div>
      <button type="button" class="hhd-ctx-item" data-act="toggle"><span>${
        checked ? "☐ Bỏ chọn nhân vật này" : "☑️ Chọn nhân vật này vào kịch bản"
      }</span></button>
      <button type="button" class="hhd-ctx-item" data-act="edit"><span>✏️ Sửa Tên / TAG / Trang phục...</span></button>
      <button type="button" class="hhd-ctx-item" data-act="copy-tag"><span>📑 Copy mã TAG (${escHtml(charObj.tag)})</span></button>
      <div class="hhd-ctx-sep"></div>
      <button type="button" class="hhd-ctx-item danger" data-act="del"><span>🗑️ Xóa nhân vật khỏi Ngân hàng</span></button>
    `;
    document.body.appendChild(menu);
    const rect = menu.getBoundingClientRect();
    menu.style.left = `${Math.min(ev.clientX, window.innerWidth - rect.width - 10)}px`;
    menu.style.top = `${Math.min(ev.clientY, window.innerHeight - rect.height - 10)}px`;

    menu.querySelectorAll(".hhd-ctx-item").forEach((btn) => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const act = btn.dataset.act;
        closeStyleContextMenu();
        if (act === "toggle") {
          if (checked) state.selectedCharIds.delete(charObj.id);
          else state.selectedCharIds.add(charObj.id);
          renderCharacterBank();
        } else if (act === "copy-tag") {
          copyTextSafe(charObj.tag, `📑 Đã copy mã nhân vật: ${charObj.tag}`);
        } else if (act === "edit") {
          openCharEditModal(charObj);
        } else if (act === "del") {
          if (!confirm(`Xóa nhân vật "${charObj.name}" khỏi Ngân hàng?`)) return;
          try {
            const res = await apiJson(`/api/hhd/character-bank/${encodeURIComponent(charObj.id)}`, "DELETE");
            state.characters = res.characters || [];
            state.selectedCharIds.delete(charObj.id);
            renderCharacterBank();
            showToast(`🗑️ Đã xóa nhân vật "${charObj.name}".`);
          } catch (err) {
            showToast(err.message, true);
          }
        }
      };
    });
  }

  function openCharEditModal(charObj) {
    const existing = $id("hhd-style-modal-backdrop");
    if (existing) existing.remove();
    const imgSrc = charObj.ref ? `/api/refs/${encodeURIComponent(charObj.ref)}` : "/static/k94_logo.png";
    const backdrop = document.createElement("div");
    backdrop.id = "hhd-style-modal-backdrop";
    backdrop.className = "hhd-prop-backdrop";
    backdrop.innerHTML = `
      <div class="hhd-prop-modal" style="max-width:520px;">
        <div class="hhd-prop-head">
          <h3>👤 Chỉnh Sửa Nhân Vật: ${escHtml(charObj.name)}</h3>
          <button type="button" class="btn secondary" id="hhd-prop-close" style="padding:5px 11px;">✕</button>
        </div>
        <div class="hhd-prop-body">
          <div style="display:flex;gap:14px;align-items:center;">
            <img src="${imgSrc}" style="width:84px;height:84px;border-radius:12px;object-fit:cover;border:1.5px solid #fbbf24;">
            <div style="flex:1;">
              <label>Tên Nhân Vật
                <input id="hhd-ce-name" value="${escHtml(charObj.name)}">
              </label>
              <label style="margin-top:6px;display:block;">Mã TAG Định Danh
                <input id="hhd-ce-tag" value="${escHtml(charObj.tag)}">
              </label>
            </div>
          </div>
          <label>Trang phục / Đặc điểm nhận dạng cố định
            <input id="hhd-ce-cloth" value="${escHtml(charObj.clothing || "")}" placeholder="Áo khoác đen, kính gọng tròn...">
          </label>
          <label>Đổi ảnh chân dung mới (Để trống nếu giữ nguyên ảnh cũ)
            <input id="hhd-ce-file" type="file" accept="image/png,image/jpeg,image/webp">
          </label>
        </div>
        <div class="hhd-prop-foot">
          <span></span>
          <div style="display:flex;gap:8px;">
            <button type="button" class="btn secondary" id="hhd-ce-cancel">Hủy</button>
            <button type="button" class="btn primary" id="hhd-ce-save">💾 Lưu Nhân Vật</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(backdrop);
    const closeMd = () => backdrop.remove();
    backdrop.querySelector("#hhd-prop-close").onclick = closeMd;
    backdrop.querySelector("#hhd-ce-cancel").onclick = closeMd;
    backdrop.onclick = (e) => {
      if (e.target === backdrop) closeMd();
    };
    backdrop.querySelector("#hhd-ce-save").onclick = async () => {
      const nm = backdrop.querySelector("#hhd-ce-name").value.trim();
      if (!nm) return showToast("Tên nhân vật không được trống!", true);
      const tg = backdrop.querySelector("#hhd-ce-tag").value.trim();
      const cl = backdrop.querySelector("#hhd-ce-cloth").value.trim();
      const fi = backdrop.querySelector("#hhd-ce-file");
      let b64 = "";
      let ext = ".png";
      if (fi && fi.files && fi.files[0]) {
        const f = fi.files[0];
        const d = f.name.lastIndexOf(".");
        if (d >= 0) ext = f.name.slice(d);
        b64 = await new Promise((res) => {
          const r = new FileReader();
          r.onload = () => res(String(r.result || ""));
          r.readAsDataURL(f);
        });
      }
      try {
        const res = await apiJson("/api/hhd/character-bank", "POST", {
          id: charObj.id,
          name: nm,
          tag: tg,
          clothing: cl,
          ref: charObj.ref || "",
          image_base64: b64,
          image_ext: ext,
        });
        state.characters = res.characters || [];
        renderCharacterBank();
        closeMd();
        showToast(`✅ Đã cập nhật nhân vật "${nm}"!`);
      } catch (err) {
        showToast(err.message, true);
      }
    };
  }

  function renderRichStylePopupList(popup, sel) {
    const listBox = popup.querySelector(".hhd-rich-popup-list");
    const kwInput = popup.querySelector(".hhd-rich-search-inp");
    if (!listBox) return;
    const kw = ((kwInput && kwInput.value) || "").trim().toLowerCase();
    const curVal = sel.value || "";

    const filtered = state.templates.filter((t) => {
      if (!kw) return true;
      const catMeta = getCategoryMeta(resolveStyleCategory(t));
      return (
        (t.name || "").toLowerCase().includes(kw) ||
        (t.style_lock_text || "").toLowerCase().includes(kw) ||
        catMeta.label.toLowerCase().includes(kw)
      );
    });

    const renderRow = (t) => {
      const pinned = isStylePinned(t);
      const isAct = t.template_id === curVal;
      return `
        <div class="hhd-rich-item ${isAct ? "active" : ""}" data-tpl-id="${escHtml(t.template_id)}">
          <span class="hhd-rich-item-name">${pinned ? "📌 " : "🎨 "}${escHtml(t.name)}</span>
          <span class="hhd-rich-item-acts">
            <button type="button" class="hhd-rich-act-ic" data-qact="view" title="Xem chi tiết">👁</button>
            <button type="button" class="hhd-rich-act-ic" data-qact="edit" title="Chỉnh sửa">✏️</button>
            <button type="button" class="hhd-rich-act-ic" data-qact="menu" title="Menu chuột phải">⋮</button>
          </span>
        </div>`;
    };

    const chunks = [];
    if (!kw) {
      chunks.push(`
        <div class="hhd-rich-item ${!curVal ? "active" : ""}" data-tpl-id="">
          <span class="hhd-rich-item-name" style="color:#94a3b8;">-- Không khóa Style (Mặc định) --</span>
        </div>`);
    }

    const pinnedItems = filtered.filter((t) => isStylePinned(t));
    if (pinnedItems.length) {
      chunks.push(`<div class="hhd-rich-group-title" style="color:#fbbf24;">📌 ĐÃ GHIM YÊU THÍCH (${pinnedItems.length})</div>`);
      pinnedItems.forEach((t) => chunks.push(renderRow(t)));
    }

    STYLE_CATEGORIES.forEach((cat) => {
      const items = filtered.filter((t) => resolveStyleCategory(t) === cat.id && !isStylePinned(t));
      if (!items.length) return;
      chunks.push(`<div class="hhd-rich-group-title">${escHtml(cat.label)} (${items.length})</div>`);
      items.forEach((t) => chunks.push(renderRow(t)));
    });

    if (filtered.length === 0) {
      chunks.push(`<div style="padding:18px;text-align:center;color:#94a3b8;font-size:12px;">Không tìm thấy Style phù hợp.</div>`);
    }

    listBox.innerHTML = chunks.join("");

    listBox.querySelectorAll(".hhd-rich-item").forEach((row) => {
      const tid = row.dataset.tplId || "";
      const tpl = state.templates.find((x) => x.template_id === tid) || null;

      row.onclick = (e) => {
        if (e.target.closest(".hhd-rich-act-ic")) return;
        selectStyleForDropdown(sel, tid);
        closeRichStylePopup();
      };

      row.oncontextmenu = (e) => {
        if (!tpl) return;
        row.classList.add("ctx-focus");
        showStyleContextMenu(e, tpl, sel);
      };

      row.querySelectorAll(".hhd-rich-act-ic").forEach((ic) => {
        ic.onclick = (e) => {
          e.stopPropagation();
          if (!tpl) return;
          const q = ic.dataset.qact;
          if (q === "view") openStylePropertiesModal(tpl, "view");
          else if (q === "edit") openStylePropertiesModal(tpl, "edit");
          else if (q === "menu") {
            const r = ic.getBoundingClientRect();
            showStyleContextMenu({ preventDefault() {}, stopPropagation() {}, clientX: r.left, clientY: r.bottom + 4 }, tpl, sel);
          }
        };
      });
    });
  }

  function openRichStylePopup(sel, triggerBtn) {
    if ($id("hhd-rich-style-popup") && activeRichSelectEl === sel) {
      closeRichStylePopup();
      return;
    }
    closeRichStylePopup();
    closeStyleContextMenu();

    activeRichSelectEl = sel;
    triggerBtn.classList.add("open");

    const popup = document.createElement("div");
    popup.id = "hhd-rich-style-popup";
    popup.className = "hhd-rich-style-popup";
    popup.innerHTML = `
      <div class="hhd-rich-popup-head">
        <div class="hhd-rich-popup-toprow">
          <input type="search" class="hhd-rich-search-inp" placeholder="🔍 Tìm nhanh trong ${state.templates.length || 74}+ Style...">
          <button type="button" class="hhd-rich-mini-btn" id="hhd-rich-btn-new" title="Tạo Style mới">＋ Mới</button>
          <button type="button" class="hhd-rich-mini-btn" id="hhd-rich-btn-imp" title="Nhập Style từ file JSON" style="border-color:rgba(56,189,248,0.4);color:#7dd3fc;background:rgba(14,165,233,0.14);">📥 Nhập</button>
        </div>
        <div class="hhd-rich-popup-tip">
          <span>💡 <b>Chuột phải</b> vào Style bất kỳ để Xem · Sửa · Ghim · Nhân bản · Xóa</span>
        </div>
      </div>
      <div class="hhd-rich-popup-list"></div>
    `;
    document.body.appendChild(popup);

    const btnRect = triggerBtn.getBoundingClientRect();
    const width = Math.max(340, Math.min(480, btnRect.width));
    popup.style.width = `${width}px`;
    let left = btnRect.left;
    if (left + width > window.innerWidth - 10) left = Math.max(10, window.innerWidth - width - 10);
    popup.style.left = `${left}px`;

    renderRichStylePopupList(popup, sel);

    const pRect = popup.getBoundingClientRect();
    if (btnRect.bottom + pRect.height + 8 > window.innerHeight && btnRect.top > pRect.height + 12) {
      popup.style.top = `${btnRect.top - pRect.height - 6}px`;
    } else {
      popup.style.top = `${btnRect.bottom + 5}px`;
    }

    const inp = popup.querySelector(".hhd-rich-search-inp");
    if (inp) {
      inp.oninput = () => renderRichStylePopupList(popup, sel);
      setTimeout(() => inp.focus(), 20);
    }
    popup.querySelector("#hhd-rich-btn-new").onclick = (e) => {
      e.stopPropagation();
      openStylePropertiesModal(null, "create");
    };
    popup.querySelector("#hhd-rich-btn-imp").onclick = (e) => {
      e.stopPropagation();
      importStyleJsonFromDisk();
    };
    popup.onclick = (e) => e.stopPropagation();
  }

  function ensureRichStyleDropdown(sel) {
    if (!sel || sel.dataset.hhdRichBound === "1") return;
    sel.dataset.hhdRichBound = "1";
    sel.classList.add("hhd-native-hidden");

    const wrap = document.createElement("div");
    wrap.className = "hhd-rich-style-wrap";
    wrap.innerHTML = `
      <button type="button" class="hhd-rich-style-btn" title="Chuột trái để chọn Style · Chuột phải để Xem / Sửa / Xóa nhanh">
        <span class="lbl">-- Chọn khóa Phong cách --</span>
        <span class="caret">▾</span>
      </button>
    `;
    sel.insertAdjacentElement("afterend", wrap);
    const btn = wrap.querySelector(".hhd-rich-style-btn");

    btn.onclick = (e) => {
      e.stopPropagation();
      openRichStylePopup(sel, btn);
    };

    btn.oncontextmenu = (e) => {
      const tpl = state.templates.find((t) => t.template_id === sel.value) || null;
      showStyleContextMenu(e, tpl, sel);
    };

    sel.addEventListener("change", () => syncAllRichStyleButtons());
  }

  function installGlobalContextDismiss() {
    if (window.__hhdCtxGlobalBound) return;
    window.__hhdCtxGlobalBound = true;

    document.addEventListener("click", (e) => {
      if (!e.target.closest("#hhd-style-ctx-menu")) closeStyleContextMenu();
      if (!e.target.closest("#hhd-rich-style-popup") && !e.target.closest(".hhd-rich-style-wrap") && !e.target.closest("#hhd-style-ctx-menu") && !e.target.closest("#hhd-style-modal-backdrop")) {
        closeRichStylePopup();
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeStyleContextMenu();
        closeRichStylePopup();
        const md = $id("hhd-style-modal-backdrop");
        if (md) md.remove();
      }
    });

    // Uỷ quyền sự kiện chuột phải cho thẻ .hhd-style-card & .hhd-char-card
    document.addEventListener("contextmenu", (e) => {
      const styleCard = e.target.closest(".hhd-style-card");
      if (styleCard) {
        const tid = styleCard.dataset.tplId;
        const tpl = state.templates.find((t) => t.template_id === tid);
        if (tpl) {
          state.selectedTemplateId = tid;
          renderStyleGrid();
          showStyleContextMenu(e, tpl, null);
        }
        return;
      }
      const charCard = e.target.closest(".hhd-char-card");
      if (charCard) {
        const cid = charCard.dataset.charId;
        const ch = state.characters.find((c) => c.id === cid);
        if (ch) showCharContextMenu(e, ch);
      }
    });
  }


  // ===========================================================================
  // SIÊU TAB GỘP "🛍 VIDEO AFFILIATE" (v3.0 - DÙNG TRỰC TIẾP TAB TRÌNH DUYỆT ĐANG MỞ SẴN)
  // ===========================================================================
  let isAffiliateStandaloneOpen = false;
  const AFF_SUBMODE_KEY = "hhd_aff_active_submode_v2";
  const shopCrawlerState = {
    items: [],
    hostMode: "pov",
    kolCustomB64: "",
    kolCustomName: "",
    livePollTimer: null,
    lastClipboardHash: "",
  };

  const FORMULA_LABELS_SHORT = {
    review: "📦 Review mở hộp",
    pain_solution: "💡 Nỗi đau ➔ Giải pháp",
    top3_reasons: "🏆 Top 3 lý do",
    daily_story: "☕ Đời thường",
    before_after: "⚡ Trước & Sau",
    flash_sale: "🔥 Flash Sale",
    reply_comment: "💬 Trả lời bình luận",
    reverse_hook: "🛑 Cảnh báo ngược",
    vs_cheap: "⚖️ Chuẩn vs Hàng rẻ",
    stress_test: "🔍 Test thực chiến",
    gift_combo: "🎁 Quà tặng / Phối đồ",
    insider_tip: "🤫 Mẹo trong nghề",
  };

  function detectClientCrossborder(obj) {
    if (!obj) return false;
    if (obj.is_crossborder === true) return true;
    const blob = `${obj.title || ""} ${obj.description || ""} ${obj.input_url || ""} ${obj.final_url || ""} ${obj.url || ""}`;
    if (/[\u4e00-\u9fff]/.test(blob)) return true;
    const low = blob.toLowerCase();
    return [
      "xuyên biên giới",
      "xuyen bien gioi",
      "quốc tế",
      "hang quoc te",
      "nội địa trung",
      "noi dia trung",
      "quảng châu",
      "quang chau",
      "taobao",
      "tmall",
      "1688",
    ].some((kw) => low.includes(kw));
  }

  function populateAffKolBankSelect() {
    const sel = $id("hhd-sc-kol-bank");
    if (!sel) return;
    const curVal = sel.value || "";
    const chars = Array.isArray(state.characters) ? state.characters : [];
    const opts = [
      `<option value="">✨ Để Muse tự chọn Reviewer trẻ trung Việt Nam</option>`,
      ...chars.map(
        (c) =>
          `<option value="${escHtml(c.id)}">👤 ${escHtml(c.name)}${c.clothing ? ` (${escHtml(c.clothing.slice(0, 28))})` : ""}</option>`
      ),
    ];
    if (shopCrawlerState.kolCustomB64) {
      opts.unshift(`<option value="__custom__">📷 Ảnh mặt KOL tải riêng (${escHtml(shopCrawlerState.kolCustomName || "KOL riêng")})</option>`);
    }
    sel.innerHTML = opts.join("");
    if (shopCrawlerState.kolCustomB64 && (!curVal || curVal === "__custom__")) {
      sel.value = "__custom__";
    } else if (chars.some((c) => c.id === curVal)) {
      sel.value = curVal;
    }
    renderAffKolPreview();
  }

  function getSelectedAffKolPayload() {
    if (shopCrawlerState.hostMode !== "koc") return null;
    const selVal = $id("hhd-sc-kol-bank")?.value || "";
    if (selVal === "__custom__" && shopCrawlerState.kolCustomB64) {
      return {
        src: shopCrawlerState.kolCustomB64,
        name: shopCrawlerState.kolCustomName || "Vietnamese KOC Reviewer",
        clothing: "",
      };
    }
    if (selVal) {
      const ch = (state.characters || []).find((c) => c.id === selVal);
      if (ch && ch.ref) {
        return {
          ref: ch.ref,
          src: `/api/refs/${encodeURIComponent(ch.ref)}`,
          name: ch.name || "",
          clothing: ch.clothing || "",
        };
      }
    }
    return null;
  }

  function renderAffKolPreview() {
    const box = $id("hhd-sc-kol-box");
    const prev = $id("hhd-sc-kol-preview");
    const clrBtn = $id("hhd-sc-kol-clear");
    if (!box || !prev) return;
    box.classList.toggle("hidden", shopCrawlerState.hostMode !== "koc");

    const kol = getSelectedAffKolPayload();
    if (!kol) {
      prev.classList.add("hidden");
      if (clrBtn) clrBtn.classList.add("hidden");
      return;
    }
    prev.classList.remove("hidden");
    if (clrBtn) clrBtn.classList.remove("hidden");
    prev.innerHTML = `
      <img src="${escHtml(kol.src)}" alt="KOL">
      <div style="flex:1;min-width:0;">
        <strong style="color:#6ee7b7;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">🔒 Khóa mặt: ${escHtml(kol.name || "KOL đã chọn")}</strong>
        <span style="color:#94a3b8;font-size:10.5px;">Đính kèm trực tiếp làm Ảnh #1 xuyên suốt mọi cảnh</span>
      </div>
    `;
  }

  function extractClientProductKey(url) {
    const u = String(url || "").trim();
    const mSp1 = u.match(/-i\.(\d+)\.(\d+)/);
    if (mSp1) return `shopee:${mSp1[2]}`;
    const mSp2 = u.match(/\/(?:product|opaanlp)\/\d+\/(\d+)/);
    if (mSp2) return `shopee:${mSp2[1]}`;
    const mTk = u.match(/\/product\/(\d{10,})/);
    if (mTk) return `tiktok:${mTk[1]}`;
    return "";
  }

  function getSavedAffSubmode() {
    try {
      const v = localStorage.getItem(AFF_SUBMODE_KEY);
      if (v === "shopee" || v === "kol" || v === "crawler") return v;
    } catch (_) {}
    return "crawler";
  }

  function setSavedAffSubmode(mode) {
    try {
      localStorage.setItem(AFF_SUBMODE_KEY, mode);
    } catch (_) {}
  }

  function buildUniversalShopBookmarkletHref() {
    const appPort = location.port || "5173";
    const code = `(function(){
      try {
        var u = location.href.split('#')[0];
        var plat = u.indexOf('tiktok') >= 0 ? 'tiktok' : (u.indexOf('shopee') >= 0 ? 'shopee' : 'other');
        var upgrade = function(s){
          s = (s||'').trim();
          if (s.indexOf('//')===0) s = 'https:' + s;
          if (s.indexOf('susercontent.com/file/')>=0 || s.indexOf('shopee.vn/file/')>=0 || s.indexOf('cf.shopee')>=0){
            s = s.replace(/@resize_[^/?#"'\\s]+/gi, '').replace(/_tn(?=\\.(jpg|jpeg|png|webp)|$)/gi, '');
          }
          if (s.indexOf('ibyteimg.com')>=0 || s.indexOf('tiktokcdn')>=0){
            s = s.replace(/:(64|80|100|120|150|160|200):(64|80|100|120|150|160|200)(?=\\.)/g, ':800:800');
          }
          return s;
        };
        var h1 = document.querySelector('h1') || document.querySelector('[data-e2e*="product-title"]') || document.querySelector('.attM6y,._44qnta,.WBVL_7');
        var title = (h1 && h1.innerText ? h1.innerText.trim() : document.title.replace(/\\s*\\|.*$/,''));
        var price = '';
        var pEls = document.querySelectorAll('[data-e2e*="price"],.IZPeQz,.pqTWkA,.G27FPf,[class*="price"]');
        for (var i=0;i<pEls.length;i++){
          var t=(pEls[i].innerText||'').trim();
          if ((t.indexOf('₫')>=0||t.toLowerCase().indexOf('đ')>=0) && /\\d/.test(t) && t.length<=36){ price=t.split('\\n')[0]; break; }
        }
        var desc = '';
        var dEls = document.querySelectorAll('[data-e2e*="description"],.irIKAp,.f7AU53,[class*="product-detail"],[class*="description"]');
        for (var j=0;j<dEls.length;j++){
          var dt=(dEls[j].innerText||'').trim();
          if (dt.length>desc.length) desc=dt.slice(0,2500);
        }
        var imgs = [], seen = {};
        var bad = ['avatar','logo','icon','badge','sprite','voucher','freeship','.svg','.gif','deo.shopeemobile','pcmall-fe','qr_code'];
        var addU = function(raw, el){
          var s = upgrade(raw);
          if (!s || s.indexOf('http')!==0 || seen[s]) return;
          for (var b=0;b<bad.length;b++){ if (s.toLowerCase().indexOf(bad[b])>=0) return; }
          if (el && el.closest && el.closest('header,footer,nav,.page-product__shop,[class*="seller"],[class*="avatar"],[class*="recommend"]')) return;
          seen[s]=1; imgs.push(s);
        };
        var ims = document.querySelectorAll('img');
        for (var k=0;k<ims.length;k++){
          var r = ims[k].getBoundingClientRect();
          var topY = r.top + (window.scrollY||0);
          var w = Math.max(ims[k].naturalWidth||0, r.width||0, ims[k].width||0);
          var h = Math.max(ims[k].naturalHeight||0, r.height||0, ims[k].height||0);
          if (topY <= 1180 && w >= 46 && h >= 46) addU(ims[k].currentSrc || ims[k].src || '', ims[k]);
        }
        var bgs = document.querySelectorAll('[style*="background-image"]');
        for (var g=0;g<bgs.length;g++){
          var rb = bgs[g].getBoundingClientRect();
          if ((rb.top + (window.scrollY||0)) <= 1180 && rb.width >= 46){
            var m = (bgs[g].getAttribute('style')||'').match(/url\\(["']?(https?:\\/\\/[^"')]+)["']?\\)/i);
            if (m) addU(m[1], bgs[g]);
          }
        }
        var obj = {__hhd_product__:1, platform:plat, url:u, input_url:u, final_url:u, title:title, price:price, description:desc, images:imgs.slice(0,15)};
        fetch('http://127.0.0.1:${appPort}/api/hhd/shop/browser-push', {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({manual:true, product:obj})
        }).catch(function(){});
        navigator.clipboard.writeText(JSON.stringify(obj)).then(function(){
          alert('✅ Đã hút thành công: ' + title.slice(0,55) + ' (' + imgs.length + ' ảnh gốc Full-HD)!\\nQuay lại cửa sổ HHD Muse là ảnh tự hiện ra ngay!');
        });
      } catch(e){ alert('Lỗi hút SP: ' + e.message); }
    })();`;
    return "javascript:" + encodeURIComponent(code.replace(/\s+/g, " ").trim());
  }

  let extModalPollTimer = null;
  function showChromeExtInstallModal(extDir, onConnectedCb = null, onSkipOpenCb = null) {
    let dlg = $id("hhd-ext-guide-dialog");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "hhd-ext-guide-dialog";
      dlg.innerHTML = `
        <div class="modal" style="max-width:620px;width:94vw;">
          <div class="section-head">
            <div>
              <span class="step" style="background:#10b981;color:#fff;font-weight:900;">BẮT BUỘC LÀM 1 LẦN ĐẦU · 10 GIÂY</span>
              <h2>🧩 Gắn Cầu Nối Để Chrome Tự Bắn Ảnh Về HHD Muse</h2>
            </div>
            <button type="button" class="icon-btn" id="hhd-close-ext-guide">✕</button>
          </div>
          <div style="font-size:13px;line-height:1.65;color:#e2e8f0;display:grid;gap:10px;">
            <div id="hhd-ext-live-wait-banner" style="padding:10px 12px;border-radius:9px;background:rgba(245,158,11,0.15);border:1px solid rgba(251,191,36,0.5);color:#fde68a;font-weight:700;">
              ⏳ Đang chờ Chrome kết nối... (Vì Chrome bảo mật không cho phần mềm ngoài tự đọc tab nếu chưa gắn Tiện ích cầu nối 1 lần này — gắn xong ảnh sẽ tự động bay về ngay!)
            </div>
            <div><b>Bước 1:</b> Qua cửa sổ <b>Chrome đang mở sẵn</b>, gõ địa chỉ này lên thanh URL rồi nhấn Enter:<br>
              <code style="display:inline-block;margin-top:4px;padding:4px 10px;background:#090e17;border:1px solid rgba(56,189,248,0.4);border-radius:6px;color:#38bdf8;font-weight:800;user-select:all;">chrome://extensions</code>
              <button type="button" class="hhd-rich-mini-btn" id="hhd-copy-chrome-ext-url" style="margin-left:6px;">📋 Copy chrome://extensions</button>
            </div>
            <div><b>Bước 2:</b> Bật công tắc <b>Chế độ dành cho nhà phát triển (Developer mode)</b> ở góc trên cùng bên phải <i>(Nếu trước đó đã gắn bản cũ, bấm nút 🔄 Tải lại trên thẻ Tiện ích HHD Muse)</i>.</div>
            <div><b>Bước 3:</b> Bấm nút <b>Tải tiện ích đã giải nén (Load unpacked)</b> góc trên bên trái ➔ Chọn đúng thư mục dưới đây (đã mở sẵn Explorer cho anh):
              <div style="display:flex;gap:6px;align-items:center;margin-top:5px;">
                <div id="hhd-ext-folder-box" style="flex:1;padding:7px 10px;background:#090e17;border:1px dashed #fbbf24;border-radius:7px;font-family:Consolas,monospace;font-size:12px;color:#fde68a;word-break:break-all;"></div>
                <button type="button" class="hhd-rich-mini-btn" id="hhd-copy-ext-folder-btn">📋 Copy đường dẫn</button>
              </div>
            </div>
          </div>
          <div class="modal-actions" style="margin-top:14px;justify-content:space-between;">
            <button type="button" class="btn secondary hidden" id="hhd-skip-ext-open-btn">Vẫn mở Tab ngay (Chưa gắn)</button>
            <button type="button" class="btn primary" id="hhd-ok-ext-guide">Đóng hướng dẫn</button>
          </div>
        </div>
      `;
      document.body.appendChild(dlg);
      const stopModalPoll = () => {
        if (extModalPollTimer) {
          clearInterval(extModalPollTimer);
          extModalPollTimer = null;
        }
      };
      dlg.addEventListener("close", stopModalPoll);
      $id("hhd-close-ext-guide").onclick = () => dlg.close();
      $id("hhd-ok-ext-guide").onclick = () => dlg.close();
      $id("hhd-copy-chrome-ext-url").onclick = async () => {
        try {
          await navigator.clipboard.writeText("chrome://extensions");
          showToast("✅ Đã Copy: chrome://extensions — Dán lên thanh địa chỉ Chrome rồi nhấn Enter!");
        } catch (_) {}
      };
    }

    const fBox = $id("hhd-ext-folder-box");
    if (fBox) fBox.textContent = extDir;
    const copyFBtn = $id("hhd-copy-ext-folder-btn");
    if (copyFBtn) {
      copyFBtn.onclick = async () => {
        try {
          await navigator.clipboard.writeText(extDir);
          showToast("✅ Đã Copy đường dẫn thư mục Tiện ích!");
        } catch (_) {}
      };
    }

    const skipBtn = $id("hhd-skip-ext-open-btn");
    if (skipBtn) {
      if (typeof onSkipOpenCb === "function") {
        skipBtn.classList.remove("hidden");
        skipBtn.onclick = () => {
          dlg.close();
          onSkipOpenCb();
        };
      } else {
        skipBtn.classList.add("hidden");
      }
    }

    if (extModalPollTimer) clearInterval(extModalPollTimer);
    extModalPollTimer = setInterval(async () => {
      try {
        const st = await apiJson("/api/hhd/shop/session-status");
        if (st.ext_connected) {
          clearInterval(extModalPollTimer);
          extModalPollTimer = null;
          refreshShopSessionStatus();
          startLiveShopCapturePolling();
          dlg.close();
          showToast("🎉 Đã kết nối Tiện ích Chrome thành công! Đang tự động hút ảnh sản phẩm...");
          if (typeof onConnectedCb === "function") onConnectedCb();
        }
      } catch (_) {}
    }, 1200);

    if (dlg.showModal) dlg.showModal();
  }


  function buildAffHubBarHtml(activeMode) {
    return `
      <div class="hhd-aff-hub-modes">
        <button type="button" class="hhd-aff-mode-btn ${activeMode === "crawler" ? "active" : ""}" data-aff-mode="crawler">
          ⚡ Xưởng Affiliate Đa Sàn A → Z (All-in-One · Khuyên dùng)
        </button>
        <button type="button" class="hhd-aff-mode-btn ${activeMode === "shopee" ? "active" : ""}" data-aff-mode="shopee" style="opacity:0.88;">
          🛠 Trình Dựng Thủ Công Cũ
        </button>
        <button type="button" class="hhd-aff-mode-btn ${activeMode === "kol" ? "active" : ""}" data-aff-mode="kol" style="opacity:0.88;">
          💃 Soạn Prompt Lẻ KOL
        </button>
      </div>
    `;
  }

  function ensureAffHubBars() {
    const barCrawler = $id("hhd-aff-hub-bar-crawler");
    if (barCrawler && !barCrawler.dataset.bound) {
      barCrawler.dataset.bound = "1";
      barCrawler.innerHTML = buildAffHubBarHtml("crawler");
      barCrawler.querySelectorAll(".hhd-aff-mode-btn").forEach((b) => {
        b.onclick = () => switchUnifiedAffiliateMode(b.dataset.affMode);
      });
    }

    const viewAff = $id("view-aff");
    if (viewAff && !$id("hhd-aff-hub-bar-shopee") && viewAff.children.length > 0) {
      const bar1 = document.createElement("div");
      bar1.id = "hhd-aff-hub-bar-shopee";
      bar1.className = "hhd-aff-hub-bar";
      bar1.innerHTML = buildAffHubBarHtml("shopee");
      viewAff.insertBefore(bar1, viewAff.firstChild);
      bar1.querySelectorAll(".hhd-aff-mode-btn").forEach((b) => {
        b.onclick = () => switchUnifiedAffiliateMode(b.dataset.affMode);
      });
    }

    const viewPw = $id("view-prompt-writer");
    if (viewPw && !$id("hhd-aff-hub-bar-kol")) {
      const bar2 = document.createElement("div");
      bar2.id = "hhd-aff-hub-bar-kol";
      bar2.className = "hhd-aff-hub-bar";
      bar2.style.marginBottom = "10px";
      bar2.style.borderRadius = "10px";
      bar2.style.border = "1px solid rgba(52, 211, 153, 0.28)";
      bar2.innerHTML = buildAffHubBarHtml("kol");
      viewPw.insertBefore(bar2, viewPw.firstChild);
      bar2.querySelectorAll(".hhd-aff-mode-btn").forEach((b) => {
        b.onclick = () => switchUnifiedAffiliateMode(b.dataset.affMode);
      });
    }
  }

  function syncPromptWriterHeaderForMode(affMode) {
    const pwView = $id("view-prompt-writer");
    if (!pwView) return;
    const eyebrow = pwView.querySelector(".page-head .eyebrow");
    const h1 = pwView.querySelector(".page-head h1");
    const desc = pwView.querySelector(".page-head p");
    const crumb = $id("crumb");

    if (affMode) {
      pwView.classList.add("hhd-aff-standalone-mode");
      if (eyebrow) eyebrow.textContent = "AFFILIATE COMMERCE STUDIO · K94 MEDIA";
      if (h1) h1.textContent = "💃 Làm Video Affiliate (KOL & Sản phẩm)";
      if (desc) {
        desc.textContent =
          "Tải ảnh sản phẩm thật & ảnh mẫu KOL để AI Vision tạo chuỗi phân cảnh chốt đơn quay trực tiếp trên Muse.";
      }
      if (crumb) crumb.textContent = "VIDEO AFFILIATE · KOL & SẢN PHẨM";
    } else {
      pwView.classList.remove("hhd-aff-standalone-mode");
      if (eyebrow) eyebrow.textContent = "AI PROMPT STUDIO · K94 MEDIA";
      if (h1) h1.textContent = "✨ Tạo kịch bản";
      if (desc) {
        desc.textContent = "Phân cảnh kịch bản tự động, Clone video Reup AI và quản lý AI API / Skills.";
      }
    }
  }

  function isJunkClientTitle(rawT) {
    const low = String(rawT || "").trim().toLowerCase();
    if (low.length < 4) return true;
    if (["shopee", "tiktok", "tiktok shop", "make your day", "tiktok - make your day", "shopee việt nam"].includes(low)) {
      return true;
    }
    return [
      "make your day",
      "khám phá video",
      "mua sắm trực tuyến",
      "đang chờ nhận tên",
      "sản phẩm nhập tay mới",
      "sản phẩm từ trình duyệt",
      "sản phẩm mới hút từ trình duyệt",
      "sản phẩm mới",
    ].some((k) => low.includes(k));
  }

  function applyIncomingProductData(inc) {
    const pkey = inc.product_key || extractClientProductKey(inc.final_url || inc.input_url || inc.url);
    let target = null;
    if (inc.target_card_id) {
      target = shopCrawlerState.items.find((x) => x.id === inc.target_card_id);
    }
    if (!target && pkey) {
      target = shopCrawlerState.items.find(
        (x) => (x.product_key || extractClientProductKey(x.final_url || x.input_url)) === pkey
      );
    }
    if (!target) {
      target = shopCrawlerState.items.find((x) => (x.images || []).length === 0 && x.input_url);
    }
    const imgs = Array.isArray(inc.images) ? inc.images : [];
    const isCb = detectClientCrossborder(inc);
    const incTitleOk = inc.title && !isJunkClientTitle(inc.title);
    if (target) {
      if (incTitleOk || isJunkClientTitle(target.title)) {
        target.title = incTitleOk ? inc.title : (target.title || "Chờ AI đọc tên sản phẩm từ ảnh...");
      }
      if (inc.price) target.price = inc.price;
      if (inc.description) target.description = inc.description;
      if (inc.sold) target.sold = inc.sold;
      if (inc.rating) target.rating = inc.rating;
      if (Array.isArray(inc.reviews) && inc.reviews.length) target.reviews = inc.reviews;
      if (imgs.length) {
        target.images = imgs;
        target.selected_images = imgs.slice(0, 5);
      }
      if (isCb) {
        target.is_crossborder = true;
        if (target.clean_crossborder === undefined) target.clean_crossborder = true;
      }
      delete target.plan;
      target.needs_verify = false;
      target.verify_message = "";
    } else {
      shopCrawlerState.items.unshift({
        id: inc.id || `sp_${Date.now().toString(36)}`,
        product_key: pkey,
        platform: inc.platform || "shopee",
        input_url: inc.input_url || inc.url || "",
        final_url: inc.final_url || inc.url || "",
        title: incTitleOk ? inc.title : "Chờ AI Vision tự đọc tên sản phẩm từ ảnh...",
        price: inc.price || "",
        description: inc.description || "",
        sold: inc.sold || "",
        rating: inc.rating || "",
        reviews: Array.isArray(inc.reviews) ? inc.reviews : [],
        images: imgs,
        selected_images: imgs.slice(0, 5),
        is_crossborder: isCb,
        clean_crossborder: isCb,
        aff_link: "",
        needs_verify: false,
        verify_message: "",
      });
    }
  }

  function startLiveShopCapturePolling() {
    if (shopCrawlerState.livePollTimer) return;
    let tick = 0;
    shopCrawlerState.livePollTimer = setInterval(async () => {
      const vc = $id("view-hhd-shop-crawler");
      if (!vc || vc.classList.contains("hidden")) return;
      tick++;
      if (tick % 3 === 0) {
        refreshShopSessionStatus();
        const bp = $id("hhd-sc-batches-panel");
        if (bp && !bp.classList.contains("hidden")) loadAndRenderAffBatches();
      }
      try {
        const r = await apiJson("/api/hhd/shop/live-captured");
        const incoming = r.items || [];
        if (!incoming.length) return;
        for (const inc of incoming) {
          applyIncomingProductData(inc);
        }
        renderScrapedProductCards();
        refreshShopSessionStatus();
        const lastImCnt = (incoming[incoming.length - 1].images || []).length;
        showToast(`🎉 Đã tự động nhận ${lastImCnt} ảnh gốc Full-HD từ tab trình duyệt đang mở!`);
      } catch (_) {}
    }, 1400);
  }

  function switchUnifiedAffiliateMode(mode) {
    ensureAffHubBars();
    const btnUnified = $id("btn-nav-unified-aff") || document.querySelector('.nav[data-view="aff"]');
    const btnPwNav = document.querySelector('.nav[data-view="prompt-writer"]');
    const viewCrawler = $id("view-hhd-shop-crawler");
    setSavedAffSubmode(mode);

    if (mode === "crawler") {
      isAffiliateStandaloneOpen = false;
      syncPromptWriterHeaderForMode(false);
      document.querySelectorAll("main .page, .shell .page").forEach((p) => p.classList.add("hidden"));
      if (viewCrawler) viewCrawler.classList.remove("hidden");
      document.querySelectorAll("aside.sidebar .nav").forEach((b) => b.classList.remove("active"));
      if (btnUnified) btnUnified.classList.add("active");
      const crumb = $id("crumb");
      if (crumb) crumb.textContent = "VIDEO AFFILIATE · XƯỞNG ĐA SÀN A→Z PRO";
      populateAffKolBankSelect();
      refreshShopSessionStatus();
      loadAffBgmTracks();
      loadAndRenderAffBatches();
      startLiveShopCapturePolling();
      return;
    }

    if (viewCrawler) viewCrawler.classList.add("hidden");

    if (mode === "kol") {
      isAffiliateStandaloneOpen = true;
      if (btnPwNav) btnPwNav.click();
      document.querySelectorAll("aside.sidebar .nav").forEach((b) => b.classList.remove("active"));
      if (btnUnified) btnUnified.classList.add("active");

      const activateKol = () => {
        ensureAffHubBars();
        const affSubBtn = document.querySelector('#pw-mode-tabs .film-tab[data-tab="affiliate"]');
        if (affSubBtn) affSubBtn.click();
        syncPromptWriterHeaderForMode(true);
      };
      activateKol();
      setTimeout(activateKol, 50);
    } else {
      isAffiliateStandaloneOpen = false;
      syncPromptWriterHeaderForMode(false);
      if (btnUnified) {
        btnUnified.dataset.bypassRedirect = "1";
        btnUnified.click();
        delete btnUnified.dataset.bypassRedirect;
      }
      document.querySelectorAll("aside.sidebar .nav").forEach((b) => b.classList.remove("active"));
      if (btnUnified) btnUnified.classList.add("active");
      const crumb = $id("crumb");
      if (crumb) crumb.textContent = "VIDEO AFFILIATE · TRÌNH DỰNG THỦ CÔNG";
      setTimeout(ensureAffHubBars, 60);
    }
  }

  function imgDisplayUrl(rawSrc) {
    if (!rawSrc) return "/static/k94_logo.png";
    if (rawSrc.startsWith("data:")) return rawSrc;
    return `/api/hhd/shop/proxy-img?u=${encodeURIComponent(rawSrc)}`;
  }

  function setBridgeCollapsedState(collapsed) {
    const body = $id("hhd-sc-bridge-body");
    const mini = $id("hhd-sc-bridge-mini");
    const lbl = $id("hhd-sc-bridge-toggle-lbl");
    if (!body || !mini) return;
    body.classList.toggle("hidden", Boolean(collapsed));
    mini.classList.toggle("hidden", !collapsed);
    if (lbl) lbl.textContent = collapsed ? "Cài đặt ▼" : "Thu gọn ▲";
  }

  async function refreshShopSessionStatus() {
    const el = $id("hhd-sc-sess-status");
    if (!el) return;
    try {
      const r = await apiJson("/api/hhd/shop/session-status");
      const extBadge = r.ext_connected
        ? `<span style="color:#4ade80;font-weight:800;">● Đã kết nối tự động (0 chạm)</span>`
        : `<span style="color:#fbbf24;font-weight:700;">○ Chưa gắn Tiện ích (Bấm nút 🧩 trên cài 10s)</span>`;
      el.innerHTML = `🔌 Tiện ích: ${extBadge}<br><span style="color:#94a3b8;">🌐 Mở tab trên: <b style="color:#e2e8f0;">${escHtml(r.running_browser || "Chrome đang mở")}</b></span>`;

      // Tự động thu gọn mục 1 thành 1 dòng xanh mỏng khi Tiện ích Chrome đã kết nối để cột trái rộng thoáng không bị cắt chữ!
      const box = $id("hhd-sc-bridge-box");
      if (box && r.ext_connected && !box.dataset.userToggled) {
        setBridgeCollapsedState(true);
      } else if (box && !r.ext_connected && !box.dataset.userToggled) {
        setBridgeCollapsedState(false);
      }
    } catch (_) {}
  }

  async function requestProductPlanPreview(item, btnEl = null) {
    const orig = btnEl ? btnEl.textContent : "";
    try {
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.textContent = "⏳ AI đang viết...";
      }
      const formula = $id("hhd-sc-formula")?.value || "review";
      const accent = $id("hhd-sc-accent")?.value || "south";
      const targetAudience = $id("hhd-sc-audience")?.value || "auto";
      const policySafe = Boolean($id("hhd-sc-policy-safe")?.checked ?? true);
      const sceneCount = Number($id("hhd-sc-scenes")?.value || 4);
      const ratio = $id("hhd-sc-ratio")?.value || "9:16";
      const noPrice = Boolean($id("hhd-sc-no-price")?.checked ?? true);

      const res = await apiJson("/api/hhd/shop/preview-plan", "POST", {
        product: item,
        formula,
        host_mode: shopCrawlerState.hostMode || "pov",
        accent,
        target_audience: targetAudience,
        policy_safe: policySafe,
        scene_count: sceneCount,
        no_price: noPrice,
        ratio,
      });
      if (res.plan) {
        item.plan = res.plan;
        item.planOpen = true;
        if (res.plan.detected_product_name && isJunkClientTitle(item.title)) {
          item.title = res.plan.detected_product_name;
        }
        if (
          Boolean($id("hhd-sc-auto-voice-match")?.checked ?? true) &&
          shopCrawlerState.items.length === 1 &&
          res.plan.recommended_tts_voice &&
          $id("hhd-sc-tts-voice")
        ) {
          const vSel = $id("hhd-sc-tts-voice");
          if (vSel.value === "edge:vi-VN-HoaiMyNeural" && res.plan.gender_vibe === "male") {
            vSel.value = res.plan.recommended_tts_voice;
          }
        }
        if (res.is_crossborder) {
          item.is_crossborder = true;
          if (item.clean_crossborder === undefined) item.clean_crossborder = true;
        }
        renderScrapedProductCards();
        showToast(`✨ AI Vision đã đọc ảnh & viết kịch bản riêng cho "${(item.title || "").slice(0, 38)}"!`);
      }
    } catch (e) {
      showToast(e.message, true);
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = orig;
      }
    }
  }

  function renderScrapedProductCards() {
    const wrap = $id("hhd-sc-items-wrap");
    const badge = $id("hhd-sc-count-badge");
    const btnMuse = $id("hhd-sc-run-muse");
    if (!wrap) return;

    const total = shopCrawlerState.items.length;
    const listCard = wrap.closest(".hhd-sc-list-card");
    if (listCard) listCard.classList.toggle("has-no-drafts", total === 0);
    if (badge) badge.textContent = `${total}/10 sản phẩm`;
    if (btnMuse) {
      btnMuse.textContent =
        total > 0
          ? `🚀 3. QUAY ${total} VIDEO MUSE + XUẤT ${total} GÓI ĐĂNG KÊNH (VIDEO + ẢNH BÌA + CAPTION)`
          : "🚀 3. QUAY VIDEO MUSE + XUẤT GÓI ĐĂNG KÊNH (VIDEO + ẢNH BÌA + CAPTION)";
    }

    if (total === 0) {
      wrap.innerHTML = `
        <div class="hint" style="text-align:center;padding:36px 16px;line-height:1.65;">
          Dán link <b>TikTok Shop</b> hoặc <b>Shopee</b> vào ô số 1 rồi bấm <b>“🔍 Đọc Link”</b> (hoặc <b>⚡ Hút Từ Tab Chrome Đang Mở</b>).<br>
          Bấm <b>✨ Lên Kịch Bản Trước</b> trên từng sản phẩm để duyệt lời thoại &amp; chọn ảnh góc cận cho từng cảnh ➔ Bấm nút số 3 xuất trọn gói <b>01_Video + 02_Ảnh_Bìa + 03_Caption</b>!
        </div>`;
      return;
    }

    wrap.innerHTML = shopCrawlerState.items
      .map((item, idx) => {
        const platCls = item.platform === "tiktok" ? "tiktok" : "shopee";
        const platLbl = item.platform === "tiktok" ? "⚫ TIKTOK SHOP" : item.platform === "shopee" ? "🟠 SHOPEE" : "🌐 WEB";
        const selList = item.selected_images || [];
        const allImgs = item.images || [];
        const descLen = (item.description || "").length;
        const isCb = Boolean(item.is_crossborder || detectClientCrossborder(item));
        const cleanCbOn = item.clean_crossborder !== undefined ? Boolean(item.clean_crossborder) : isCb;
        item.is_crossborder = isCb;
        item.clean_crossborder = cleanCbOn;

        const hasPlan = Boolean(item.plan && Array.isArray(item.plan.scenes) && item.plan.scenes.length > 0);
        const showEditor = hasPlan && item.planOpen !== false;

        let planEditorHtml = "";
        if (showEditor) {
          const p = item.plan;
          const fLbl = FORMULA_LABELS_SHORT[p.formula] || "Kịch bản AI";
          const variants = Array.isArray(p.hook_variants) ? p.hook_variants : [];
          const activeHookId = p._active_hook_id || "A";
          const policyBadgeHtml = p.policy_safe
            ? p.policy_fixes_count > 0
              ? `<span style="padding:2px 8px;border-radius:999px;background:rgba(14,165,233,0.18);border:1px solid rgba(56,189,248,0.5);color:#7dd3fc;font-size:10.5px;font-weight:800;" title="Đã tự thay thế: ${escHtml((p.policy_fixes || []).join(", "))}">🛡 Đã làm mềm ${p.policy_fixes_count} từ nhạy cảm TikTok</span>`
              : `<span style="padding:2px 8px;border-radius:999px;background:rgba(16,185,129,0.16);border:1px solid rgba(52,211,153,0.45);color:#6ee7b7;font-size:10.5px;font-weight:800;">🛡 Chuẩn chính sách TikTok Shop 2026</span>`
            : "";
          const recVoiceHtml = p.recommended_tts_voice
            ? `<button type="button" class="hhd-rich-mini-btn sc-plan-use-voice" data-rec-voice="${escHtml(p.recommended_tts_voice)}" style="height:24px;font-size:10.5px;color:#fde68a;border-color:rgba(251,191,36,0.45);" title="Áp dụng giọng đọc gợi ý riêng cho sản phẩm này">🎙 Giọng hợp SP: ${escHtml(p.recommended_voice_label || p.recommended_tts_voice)} (Chọn)</button>`
            : "";

          planEditorHtml = `
            <div class="hhd-sc-plan-editor">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <strong style="font-size:12px;color:#7dd3fc;">✍️ KỊCH BẢN ${p.scenes.length} CẢNH (${escHtml(fLbl)})</strong>
                  ${policyBadgeHtml}
                  ${recVoiceHtml}
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="hhd-rich-mini-btn sc-plan-listen-all" style="height:26px;font-size:11px;color:#6ee7b7;border-color:#10b981;font-weight:800;" title="Nghe thử giọng đọc toàn bộ ${p.scenes.length} cảnh của kịch bản này">🔊 Nghe trọn ${p.scenes.length} cảnh</button>
                  ${
                    variants.length >= 2
                      ? `<button type="button" class="hhd-rich-mini-btn sc-plan-split-abc" style="height:26px;font-size:11px;color:#f9a8d4;border-color:rgba(244,114,182,0.55);font-weight:800;" title="Tách sản phẩm này thành 3 Video với 3 câu mở đầu Hook A / B / C khác nhau để rải kênh test win!">🧬 Tách 3 Video Test A/B/C</button>`
                      : ""
                  }
                  <button type="button" class="hhd-rich-mini-btn sc-plan-regen" style="height:26px;font-size:11px;color:#fde68a;border-color:#fbbf24;">🔄 Viết lại</button>
                  <button type="button" class="hhd-rich-mini-btn sc-plan-collapse" style="height:26px;font-size:11px;">▴ Thu gọn</button>
                </div>
              </div>

              ${
                variants.length >= 2
                  ? `<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;padding:6px 8px;border-radius:8px;background:rgba(15,23,42,0.75);border:1px dashed rgba(251,191,36,0.35);">
                       <span style="font-size:11px;color:#cbd5e1;font-weight:800;">🧪 Chọn nhanh 3 biến thể Hook 3s đầu:</span>
                       ${variants
                         .map(
                           (hv, vIdx) => `
                         <button type="button" class="hhd-rich-mini-btn sc-hook-var-chip ${activeHookId === (hv.id || String.fromCharCode(65 + vIdx)) ? "active" : ""}" data-hv-idx="${vIdx}" style="height:25px;font-size:11px;${activeHookId === (hv.id || String.fromCharCode(65 + vIdx)) ? "background:rgba(251,191,36,0.24);border-color:#fbbf24;color:#fef08a;font-weight:900;" : "color:#cbd5e1;"}" title="${escHtml(hv.scene1_dialogue || "")}">
                           ${escHtml(hv.tag || `Phương án ${vIdx + 1}`)}
                         </button>`
                         )
                         .join("")}
                     </div>`
                  : ""
              }

              <div style="display:grid;grid-template-columns:auto 1fr;gap:8px;align-items:center;">
                <span style="font-size:11.5px;color:#fde68a;font-weight:800;">🔥 Hook 3s đầu:</span>
                <input type="text" class="sc-plan-hook-inp" value="${escHtml(p.hook_banner || "")}" placeholder="Tiêu đề treo 3.5 giây đầu video &amp; in lên Ảnh bìa..." style="margin:0 !important;font-size:12px;font-weight:800;color:#fef08a;">
              </div>

              <div style="display:grid;gap:7px;">
                ${p.scenes
                  .map((sc, sIdx) => {
                    const curImIdx = typeof sc.image_index === "number" ? sc.image_index : 0;
                    const wordCnt = (sc.dialogue_vi || "").trim().split(/\s+/).filter(Boolean).length;
                    return `
                    <div class="hhd-sc-scene-card" data-sc-idx="${sIdx}">
                      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                        <div style="display:flex;align-items:center;gap:6px;">
                          <span style="font-size:11.5px;font-weight:800;color:#34d399;">🎬 Cảnh ${sIdx + 1} (10 giây · ${wordCnt} chữ)</span>
                          <button type="button" class="hhd-rich-mini-btn sc-scene-listen" style="height:22px;padding:0 8px;font-size:10.5px;color:#7dd3fc;border-color:rgba(56,189,248,0.5);" title="Nghe thử câu thoại Cảnh ${sIdx + 1} bằng giọng đang chọn">🔊 Nghe thử</button>
                        </div>
                        <div class="hhd-sc-angle-bar">
                          <span style="font-size:10.5px;color:#94a3b8;">Gán ảnh cho cảnh này:</span>
                          ${selList
                            .map(
                              (imSrc, aIdx) => `
                            <button type="button" class="hhd-sc-angle-chip ${curImIdx === aIdx ? "active" : ""}" data-angle-idx="${aIdx}" title="Chỉ gửi đúng Ảnh đã chọn #${aIdx + 1} cho Cảnh ${sIdx + 1} để Muse bám sát chi tiết">
                              <img src="${escHtml(imgDisplayUrl(imSrc))}" alt="">
                              <span>Ảnh #${aIdx + 1}</span>
                            </button>`
                            )
                            .join("")}
                          <button type="button" class="hhd-sc-angle-chip ${curImIdx === -1 ? "active" : ""}" data-angle-idx="-1" title="Gửi toàn bộ các ảnh đã chọn cho cảnh này">
                            <span>Tất cả</span>
                          </button>
                        </div>
                      </div>
                      <textarea class="sc-scene-dlg-inp" rows="2" placeholder="Lời thoại tiếng Việt Cảnh ${sIdx + 1} (~22-30 chữ)..." style="margin:0 !important;font-size:12px;color:#f8fafc;">${escHtml(sc.dialogue_vi || "")}</textarea>
                      <input type="text" class="sc-scene-vis-inp" value="${escHtml(sc.visual_action || "")}" placeholder="Mô tả góc quay &amp; hành động cho Muse..." style="margin:0 !important;font-size:11px;color:#94a3b8;">
                    </div>`;
                  })
                  .join("")}
              </div>

              <div style="display:grid;gap:4px;">
                <span style="font-size:11px;color:#cbd5e1;font-weight:700;">📋 Caption xuất ra file 03_Caption_Hashtag_LinkAff.txt:</span>
                <textarea class="sc-plan-cap-inp" rows="2" style="margin:0 !important;font-size:11.5px;">${escHtml(p.caption || "")}</textarea>
              </div>
            </div>
          `;
        }

        return `
        <div class="hhd-sc-prod-card" data-sp-id="${escHtml(item.id)}">
          <div class="hhd-sc-prod-top">
            <span class="hhd-sc-num">${idx + 1}</span>
            <span class="hhd-sc-plat-tag ${platCls}">${platLbl}</span>
            <input type="text" class="sc-title-inp" value="${escHtml(item.title)}" placeholder="Tên sản phẩm..." style="flex:1;min-width:170px;margin:0 !important;font-weight:700;">
            <input type="text" class="sc-price-inp" value="${escHtml(item.price || "")}" placeholder="Giá (VD: 129k)" style="width:112px;margin:0 !important;color:#4ade80;font-weight:700;">
            <button type="button" class="hhd-sc-plan-btn ${hasPlan ? "ready" : ""} sc-btn-plan" title="Xem &amp; chỉnh sửa trước Câu Hook 3s đầu, Lời thoại 4 cảnh và gán Ảnh góc chụp cho từng cảnh">
              ${hasPlan ? (showEditor ? "✅ Đang mở Kịch Bản" : "✅ Xem Kịch Bản Đã Lên") : "✨ Lên Kịch Bản Trước"}
            </button>
            <button type="button" class="hhd-sc-cb-pill ${cleanCbOn ? "on" : ""} sc-btn-cb-toggle" title="Tự cắt 6.5% viền khung Sale của Shop &amp; bơm khóa cấm chữ Trung Quốc lên bao bì">
              🧼 ${isCb ? (cleanCbOn ? "Xuyên biên giới · Đã khử Trung" : "Xuyên biên giới (Tắt)") : (cleanCbOn ? "Khử viền Sale: Bật" : "Khử viền Sale")}
            </button>
            <button type="button" class="btn secondary sc-btn-open-live" style="padding:5px 8px;font-size:11px;border-color:rgba(251,191,36,0.5);color:#fde68a;" title="Mở sản phẩm này thành Tab mới ngay trên trình duyệt Chrome đang mở sẵn">🌐 Mở Tab</button>
            <button type="button" class="icon-btn sc-btn-del" title="Xóa sản phẩm này">✕</button>
          </div>

          ${
            allImgs.length === 0
              ? `<div style="padding:9px 12px;border-radius:8px;background:rgba(245,158,11,0.16);border:1px solid rgba(245,158,11,0.55);display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;font-size:11.5px;color:#fde68a;">
                   <span style="flex:1;min-width:220px;">${escHtml(
                     item.verify_message || "Đang chờ ảnh từ tab trình duyệt đang mở sẵn của anh..."
                   )}</span>
                   <div style="display:flex;gap:6px;flex-wrap:wrap;">
                     <button type="button" class="btn primary sc-btn-verify-open" style="padding:6px 12px;font-size:11.5px;background:linear-gradient(135deg,#fbbf24,#f59e0b);color:#0f172a;font-weight:900;">🌐 Mở Lại Trên Chrome Đang Mở</button>
                     <button type="button" class="btn secondary sc-btn-ext-help" style="padding:6px 10px;font-size:11.5px;border-color:#10b981;color:#6ee7b7;font-weight:800;">🧩 Gắn Tiện Ích Tự Hút (10s)</button>
                   </div>
                 </div>`
              : ""
          }

          <div class="hhd-sc-gallery">
            ${allImgs
              .map((src, imIdx) => {
                const pickOrder = selList.indexOf(src);
                const isPicked = pickOrder >= 0;
                return `
                <div class="hhd-sc-thumb ${isPicked ? "picked" : ""}" data-im-idx="${imIdx}" title="Bấm để chọn / bỏ chọn ảnh gửi Muse (Tối đa 5 ảnh)">
                  <img src="${escHtml(imgDisplayUrl(src))}" loading="lazy" alt="">
                  ${isPicked ? `<span class="ord">${pickOrder + 1}</span>` : ""}
                </div>`;
              })
              .join("")}
            <label class="hhd-sc-add-img" title="Tải thêm ảnh sản phẩm từ máy tính">
              <span style="font-size:18px;">＋</span>
              <span>Ảnh máy</span>
              <input type="file" class="sc-add-file-inp" accept="image/png,image/jpeg,image/webp" multiple hidden>
            </label>
          </div>

          <div style="display:grid;grid-template-columns:1.1fr 0.75fr 0.95fr;gap:7px;">
            <input type="text" class="sc-note-inp" value="${escHtml(item.note || "")}" placeholder="📝 Lưu ý quay riêng (VD: mẫu màu đen, nhấn mạnh mát, freeship...)" style="margin:0 !important;font-size:11.6px;">
            <input type="text" class="sc-social-inp" value="${escHtml([item.sold, item.rating ? `${item.rating}⭐` : ""].filter(Boolean).join(" · "))}" placeholder="⭐ Lượt bán / Sao (VD: Đã bán 12k · 4.9⭐)" style="margin:0 !important;font-size:11.6px;border-color:rgba(251,191,36,0.35);color:#fde68a;" title="Bằng chứng xã hội (tự động hút từ Shopee/TikTok hoặc nhập thêm để AI đưa vào lời thoại Cảnh 3)">
            <input type="text" class="sc-afflink-inp" value="${escHtml(item.aff_link || "")}" placeholder="🔗 Link Affiliate rút gọn (chèn vào 03_Caption)" style="margin:0 !important;font-size:11.6px;border-color:rgba(56,189,248,0.35);">
          </div>
          ${
            Array.isArray(item.reviews) && item.reviews.length > 0
              ? `<div style="font-size:11px;color:#a7f3d0;padding:4px 8px;border-radius:6px;background:rgba(6,78,59,0.22);border:1px solid rgba(52,211,153,0.3);">
                   💬 <b>Đã hút ${item.reviews.length} đánh giá khách mua thật:</b> “${escHtml(item.reviews[0].slice(0, 115))}${item.reviews[0].length > 115 ? "..." : ""}”
                 </div>`
              : ""
          }

          ${planEditorHtml}

          <details style="font-size:11.5px;color:#94a3b8;">
            <summary style="cursor:pointer;">▸ Mô tả sản phẩm đọc được (${descLen} ký tự) — Bấm để xem / sửa</summary>
            <textarea class="sc-desc-inp" rows="3" style="margin-top:5px;font-size:11.5px;">${escHtml(item.description || "")}</textarea>
          </details>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".hhd-sc-prod-card").forEach((card) => {
      const id = card.dataset.spId;
      const item = shopCrawlerState.items.find((x) => x.id === id);
      if (!item) return;

      const tInp = card.querySelector(".sc-title-inp");
      tInp.oninput = (e) => {
        item.title = e.target.value;
        if (item.plan && !item.plan._user_edited) delete item.plan;
      };
      tInp.onfocus = () => {
        if (isJunkClientTitle(tInp.value)) {
          tInp.select();
        }
      };
      card.querySelector(".sc-price-inp").oninput = (e) => (item.price = e.target.value);
      card.querySelector(".sc-note-inp").oninput = (e) => {
        item.note = e.target.value;
        if (item.plan && !item.plan._user_edited) delete item.plan;
      };
      const socialInp = card.querySelector(".sc-social-inp");
      if (socialInp) {
        socialInp.oninput = (e) => {
          item.sold = e.target.value.trim();
          if (item.plan && !item.plan._user_edited) delete item.plan;
        };
      }
      card.querySelector(".sc-afflink-inp").oninput = (e) => (item.aff_link = e.target.value);
      card.querySelector(".sc-desc-inp").oninput = (e) => {
        item.description = e.target.value;
        if (item.plan && !item.plan._user_edited) delete item.plan;
      };

      const btnCb = card.querySelector(".sc-btn-cb-toggle");
      if (btnCb) {
        btnCb.onclick = () => {
          item.clean_crossborder = !item.clean_crossborder;
          item.force_clean_border = item.clean_crossborder;
          renderScrapedProductCards();
        };
      }

      const btnPlan = card.querySelector(".sc-btn-plan");
      if (btnPlan) {
        btnPlan.onclick = async () => {
          if (item.plan && Array.isArray(item.plan.scenes) && item.plan.scenes.length > 0) {
            item.planOpen = item.planOpen === false;
            renderScrapedProductCards();
            return;
          }
          await requestProductPlanPreview(item, btnPlan);
        };
      }

      const btnUseRecVoice = card.querySelector(".sc-plan-use-voice");
      if (btnUseRecVoice && item.plan?.recommended_tts_voice) {
        btnUseRecVoice.onclick = () => {
          const recV = item.plan.recommended_tts_voice;
          item.tts_voice_override = recV;
          const vSel = $id("hhd-sc-tts-voice");
          if (vSel) vSel.value = recV;
          showToast(`🎙 Đã chọn giọng ${item.plan.recommended_voice_label || recV} cho sản phẩm này!`);
          const sc1Dlg = item.plan.scenes?.[0]?.dialogue_vi || "";
          playAffVoicePreview(sc1Dlg, btnUseRecVoice, $id("hhd-sc-tts-player"), recV, 0, btnUseRecVoice.textContent);
        };
      }

      card.querySelectorAll(".sc-hook-var-chip").forEach((chip) => {
        chip.onclick = () => {
          const vIdx = Number(chip.dataset.hvIdx);
          const hv = item.plan?.hook_variants?.[vIdx];
          if (!hv || !item.plan) return;
          item.plan._active_hook_id = hv.id || String.fromCharCode(65 + vIdx);
          if (hv.hook_banner) item.plan.hook_banner = hv.hook_banner;
          if (hv.scene1_dialogue && Array.isArray(item.plan.scenes) && item.plan.scenes[0]) {
            item.plan.scenes[0].dialogue_vi = hv.scene1_dialogue;
          }
          item.plan._user_edited = true;
          renderScrapedProductCards();
          showToast(`✨ Đã chuyển sang ${hv.tag}!`);
        };
      });

      const btnSplitAbc = card.querySelector(".sc-plan-split-abc");
      if (btnSplitAbc && item.plan && Array.isArray(item.plan.hook_variants) && item.plan.hook_variants.length >= 2) {
        btnSplitAbc.onclick = () => {
          const vars = item.plan.hook_variants.slice(0, 3);
          const curIdx = shopCrawlerState.items.findIndex((x) => x.id === item.id);
          if (curIdx < 0) return;
          const baseTitle = item.title.replace(/\s*\[Hook [A-C]\]$/i, "").trim();
          const clones = vars.map((hv, vI) => {
            const tagCode = hv.id || String.fromCharCode(65 + vI);
            const planCopy = JSON.parse(JSON.stringify(item.plan));
            planCopy._active_hook_id = tagCode;
            planCopy._user_edited = true;
            if (hv.hook_banner) planCopy.hook_banner = hv.hook_banner;
            if (hv.scene1_dialogue && planCopy.scenes && planCopy.scenes[0]) {
              planCopy.scenes[0].dialogue_vi = hv.scene1_dialogue;
            }
            return {
              ...JSON.parse(JSON.stringify(item)),
              id: vI === 0 ? item.id : `sp_${Date.now().toString(36)}_${vI}`,
              title: `${baseTitle} [Hook ${tagCode}]`,
              plan: planCopy,
              planOpen: vI === 0,
            };
          });
          shopCrawlerState.items.splice(curIdx, 1, ...clones);
          shopCrawlerState.items = shopCrawlerState.items.slice(0, 12);
          renderScrapedProductCards();
          showToast(`🧬 Đã tách thành ${clones.length} Video A/B/C với 3 câu mở đầu Hook khác nhau sẵn sàng test win!`);
        };
      }

      const btnListenAll = card.querySelector(".sc-plan-listen-all");
      if (btnListenAll && item.plan && Array.isArray(item.plan.scenes)) {
        btnListenAll.onclick = () => {
          const allDlg = item.plan.scenes
            .map((s) => String(s.dialogue_vi || "").trim())
            .filter(Boolean)
            .join(" ");
          playAffVoicePreview(allDlg, btnListenAll, $id("hhd-sc-tts-player"), "", 0, `🔊 Nghe trọn ${item.plan.scenes.length} cảnh`);
        };
      }

      const btnRegen = card.querySelector(".sc-plan-regen");
      if (btnRegen) {
        btnRegen.onclick = () => requestProductPlanPreview(item, btnRegen);
      }

      const btnCollapse = card.querySelector(".sc-plan-collapse");
      if (btnCollapse) {
        btnCollapse.onclick = () => {
          item.planOpen = false;
          renderScrapedProductCards();
        };
      }

      const hookInp = card.querySelector(".sc-plan-hook-inp");
      if (hookInp && item.plan) {
        hookInp.oninput = (e) => {
          item.plan.hook_banner = e.target.value;
          item.plan._user_edited = true;
        };
      }

      const capInp = card.querySelector(".sc-plan-cap-inp");
      if (capInp && item.plan) {
        capInp.oninput = (e) => {
          item.plan.caption = e.target.value;
          item.plan._user_edited = true;
        };
      }

      card.querySelectorAll(".hhd-sc-scene-card").forEach((scEl) => {
        const sIdx = Number(scEl.dataset.scIdx);
        const scObj = item.plan && item.plan.scenes && item.plan.scenes[sIdx];
        if (!scObj) return;
        const dlgInp = scEl.querySelector(".sc-scene-dlg-inp");
        if (dlgInp) {
          dlgInp.oninput = (e) => {
            scObj.dialogue_vi = e.target.value;
            item.plan._user_edited = true;
          };
        }
        const visInp = scEl.querySelector(".sc-scene-vis-inp");
        if (visInp) {
          visInp.oninput = (e) => {
            scObj.visual_action = e.target.value;
            item.plan._user_edited = true;
          };
        }
        const btnScListen = scEl.querySelector(".sc-scene-listen");
        if (btnScListen) {
          btnScListen.onclick = () => {
            const curTxt = String(dlgInp ? dlgInp.value : scObj.dialogue_vi || "").trim();
            playAffVoicePreview(curTxt, btnScListen, $id("hhd-sc-tts-player"), "", 0, "🔊 Nghe thử");
          };
        }
        scEl.querySelectorAll(".hhd-sc-angle-chip").forEach((chip) => {
          chip.onclick = () => {
            scObj.image_index = Number(chip.dataset.angleIdx);
            item.plan._user_edited = true;
            renderScrapedProductCards();
          };
        });
      });

      card.querySelector(".sc-btn-del").onclick = () => {
        shopCrawlerState.items = shopCrawlerState.items.filter((x) => x.id !== id);
        renderScrapedProductCards();
      };

      const openTabInExistingBrowser = async () => {
        try {
          const plat = item.platform === "tiktok" ? "tiktok" : "shopee";
          const r = await apiJson("/api/hhd/shop/open-browser", "POST", {
            platform: plat,
            url: item.final_url || item.input_url || "",
            card_id: item.id,
          });
          startLiveShopCapturePolling();
          showToast(r.message);
        } catch (e) {
          showToast(e.message, true);
        }
      };

      const btnOpenLive = card.querySelector(".sc-btn-open-live");
      if (btnOpenLive) btnOpenLive.onclick = openTabInExistingBrowser;

      const btnVerify = card.querySelector(".sc-btn-verify-open");
      if (btnVerify) btnVerify.onclick = openTabInExistingBrowser;

      const btnExtHelp = card.querySelector(".sc-btn-ext-help");
      if (btnExtHelp) {
        btnExtHelp.onclick = () => $id("hhd-sc-install-ext")?.click();
      }

      card.querySelectorAll(".hhd-sc-thumb").forEach((th) => {
        th.onclick = () => {
          const imUrl = item.images[Number(th.dataset.imIdx)];
          if (!imUrl) return;
          item.selected_images = item.selected_images || [];
          const pos = item.selected_images.indexOf(imUrl);
          if (pos >= 0) {
            item.selected_images.splice(pos, 1);
          } else {
            if (item.selected_images.length >= 5) {
              return showToast("Mỗi sản phẩm chọn tối đa 5 ảnh đẹp nhất gửi Muse!", true);
            }
            item.selected_images.push(imUrl);
          }
          renderScrapedProductCards();
        };
      });

      const fileInp = card.querySelector(".sc-add-file-inp");
      if (fileInp) {
        fileInp.onchange = async () => {
          const files = Array.from(fileInp.files || []);
          for (const f of files) {
            const b64 = await new Promise((res) => {
              const rd = new FileReader();
              rd.onload = () => res(String(rd.result || ""));
              rd.readAsDataURL(f);
            });
            if (b64) {
              item.images = item.images || [];
              item.selected_images = item.selected_images || [];
              item.images.unshift(b64);
              if (item.selected_images.length < 5) item.selected_images.push(b64);
              item.needs_verify = false;
            }
          }
          renderScrapedProductCards();
        };
      }
    });
  }

  async function importBookmarkletFromClipboard(silent = false) {
    try {
      const txt = (await navigator.clipboard.readText()).trim();
      if (!txt || !txt.includes('"__hhd_product__"')) {
        if (!silent) showToast("Clipboard chưa có dữ liệu sản phẩm! Hãy bấm [🧩 Gắn Tiện Ích Tự Hút Ảnh] hoặc dùng Dấu trang Chrome.", true);
        return;
      }
      if (silent && txt === shopCrawlerState.lastClipboardHash) return;
      const parsed = JSON.parse(txt);
      if (!parsed || !parsed.__hhd_product__) return;
      shopCrawlerState.lastClipboardHash = txt;
      applyIncomingProductData(parsed);
      renderScrapedProductCards();
      showToast(`📥 Đã nhận sản phẩm "${(parsed.title || "").slice(0, 45)}" (${(parsed.images || []).length} ảnh gốc Full-HD)!`);
    } catch (_) {
      if (!silent) showToast("Dữ liệu Clipboard không phải định dạng sản phẩm!", true);
    }
  }

  let bgmPreviewAudio = null;
  let ttsVoicePreviewAudio = null;
  let activeTtsPreviewBtn = null;
  let activeTtsPreviewOrigLabel = "🔊 Nghe Thử Giọng";

  function stopTtsVoicePreview() {
    if (ttsVoicePreviewAudio) {
      try {
        ttsVoicePreviewAudio.pause();
      } catch (_) {}
      ttsVoicePreviewAudio = null;
    }
    if (activeTtsPreviewBtn) {
      activeTtsPreviewBtn.disabled = false;
      activeTtsPreviewBtn.textContent = activeTtsPreviewOrigLabel;
      activeTtsPreviewBtn = null;
    }
    const mainBtn = $id("hhd-sc-tts-preview-btn");
    if (mainBtn) {
      mainBtn.disabled = false;
      mainBtn.textContent = "🔊 Nghe Thử Giọng";
    }
  }

  async function playAffVoicePreview(
    customText = "",
    triggerBtn = null,
    playerEl = null,
    voiceOverride = "",
    speedOverride = 0,
    origBtnLabel = "🔊 Nghe Thử Giọng"
  ) {
    if (ttsVoicePreviewAudio && activeTtsPreviewBtn === triggerBtn) {
      stopTtsVoicePreview();
      return;
    }
    stopTtsVoicePreview();
    stopBgmPreview();

    const vSpec = voiceOverride || $id("hhd-sc-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
    const spd = speedOverride > 0 ? speedOverride : Number($id("hhd-sc-tts-speed")?.value || 1.05);
    let sampleDlg = String(customText || $id("hhd-sc-tts-sample-inp")?.value || "").trim();
    if (!sampleDlg) {
      const firstWithPlan = (shopCrawlerState.items || []).find(
        (it) => it && it.plan && Array.isArray(it.plan.scenes) && it.plan.scenes[0]?.dialogue_vi
      );
      if (firstWithPlan) {
        sampleDlg = String(firstWithPlan.plan.scenes[0].dialogue_vi || "").trim();
      }
    }

    const btn = triggerBtn || $id("hhd-sc-tts-preview-btn");
    activeTtsPreviewBtn = btn;
    activeTtsPreviewOrigLabel = origBtnLabel || (btn ? btn.textContent : "🔊 Nghe Thử Giọng");

    try {
      if (btn) {
        btn.disabled = true;
        btn.textContent = "⏳ Đang tạo mẫu...";
      }
      const res = await apiJson("/api/hhd/shop/tts/preview", "POST", {
        voice: vSpec,
        speed: spd,
        text: sampleDlg,
      });
      const targetPlayer = playerEl || $id("hhd-sc-tts-player");
      if (targetPlayer) {
        targetPlayer.src = res.stream_url;
        targetPlayer.classList.remove("hidden");
        ttsVoicePreviewAudio = targetPlayer;
      } else {
        ttsVoicePreviewAudio = new Audio(res.stream_url);
      }
      ttsVoicePreviewAudio.onended = () => stopTtsVoicePreview();
      if (btn) {
        btn.disabled = false;
        btn.textContent = "⏹ Dừng nghe";
      }
      await ttsVoicePreviewAudio.play();
    } catch (e) {
      stopTtsVoicePreview();
      showToast(e.message, true);
    }
  }

  async function loadAffBgmTracks(selectIdAfter = "") {
    const sel = $id("hhd-sc-bgm-select");
    if (!sel) return;
    try {
      const curVal = selectIdAfter || sel.value || "preset_upbeat_pop";
      const r = await apiJson("/api/hhd/shop/bgm/list");
      const tracks = r.tracks || [];
      if (tracks.length) {
        sel.innerHTML = tracks
          .map((t) => `<option value="${escHtml(t.id)}">${escHtml(t.name)}</option>`)
          .join("");
        if (tracks.some((t) => t.id === curVal)) {
          sel.value = curVal;
        }
      }
      const ttsSel = $id("hhd-sc-tts-voice");
      if (ttsSel && Array.isArray(r.tts_voices) && r.tts_voices.length) {
        const curTts = ttsSel.value || "edge:vi-VN-HoaiMyNeural";
        const affVoices = r.tts_voices.filter((v) => v.aff_ready !== false && (v.lang === "vi" || v.lang === "multi"));
        if (affVoices.length) {
          const groupsMap = new Map();
          for (const v of affVoices) {
            const gName = v.group || "🎙 Danh sách Giọng Đọc AI";
            if (!groupsMap.has(gName)) groupsMap.set(gName, []);
            groupsMap.get(gName).push(v);
          }
          let htmlGroups = "";
          for (const [gLabel, items] of groupsMap.entries()) {
            htmlGroups += `<optgroup label="${escHtml(gLabel)}">${items
              .map((v) => `<option value="${escHtml(v.id)}">${escHtml(v.label)}</option>`)
              .join("")}</optgroup>`;
          }
          ttsSel.innerHTML = htmlGroups;
          if (affVoices.some((v) => v.id === curTts)) ttsSel.value = curTts;
        }
      }
    } catch (_) {}
  }

  function stopBgmPreview() {
    if (bgmPreviewAudio) {
      try {
        bgmPreviewAudio.pause();
      } catch (_) {}
      bgmPreviewAudio = null;
    }
    const btn = $id("hhd-sc-bgm-preview-btn");
    if (btn) btn.textContent = "▶ Nghe thử";
  }

  function openAffMediaPreviewModal(mediaPath, titleText, isImage = false) {
    let dlg = $id("hhd-aff-video-preview-dlg");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "hhd-aff-video-preview-dlg";
      dlg.innerHTML = `
        <div class="modal" style="max-width:460px;width:94vw;padding:16px;">
          <div class="section-head" style="margin-bottom:8px;">
            <h2 id="hhd-aff-vp-title" style="font-size:14px;color:#fbbf24;margin:0;">🎬 Xem Thành Phẩm</h2>
            <button type="button" class="icon-btn" id="hhd-aff-vp-close">✕</button>
          </div>
          <video id="hhd-aff-vp-player" controls autoplay style="width:100%;max-height:72vh;border-radius:10px;background:#000;"></video>
          <img id="hhd-aff-vp-img" class="hidden" alt="" style="width:100%;max-height:72vh;object-fit:contain;border-radius:10px;background:#000;">
          <div class="modal-actions" style="margin-top:10px;justify-content:space-between;">
            <a id="hhd-aff-vp-dl" class="btn primary" href="#" download style="text-decoration:none;">💾 Tải Tệp Về Máy</a>
            <button type="button" class="btn secondary" id="hhd-aff-vp-ok">Đóng</button>
          </div>
        </div>
      `;
      document.body.appendChild(dlg);
      const closeVp = () => {
        const v = $id("hhd-aff-vp-player");
        if (v) v.pause();
        dlg.close();
      };
      dlg.addEventListener("close", () => {
        const v = $id("hhd-aff-vp-player");
        if (v) v.pause();
      });
      $id("hhd-aff-vp-close").onclick = closeVp;
      $id("hhd-aff-vp-ok").onclick = closeVp;
    }
    $id("hhd-aff-vp-title").textContent = `${isImage ? "🖼 Ảnh Bìa:" : "🎬 Video:"} ${titleText || "Affiliate"}`;
    const streamUrl = `/api/hhd/shop/video-stream?path=${encodeURIComponent(mediaPath)}&t=${Date.now()}`;
    const dlUrl = `/api/hhd/shop/video-stream?path=${encodeURIComponent(mediaPath)}&download=1`;
    const player = $id("hhd-aff-vp-player");
    const imgEl = $id("hhd-aff-vp-img");
    if (isImage) {
      if (player) {
        player.pause();
        player.classList.add("hidden");
      }
      if (imgEl) {
        imgEl.src = streamUrl;
        imgEl.classList.remove("hidden");
      }
    } else {
      if (imgEl) imgEl.classList.add("hidden");
      if (player) {
        player.classList.remove("hidden");
        player.src = streamUrl;
        player.play().catch(() => {});
      }
    }
    const dlBtn = $id("hhd-aff-vp-dl");
    if (dlBtn) dlBtn.href = dlUrl;
    if (dlg.showModal) dlg.showModal();
  }


  let cachedAffBatchesList = [];
  let ttExtVerPollTimer = null;

  function cleanCaptionForTikTokClient(rawTxt, fallbackTitle = "") {
    let txt = String(rawTxt || "").trim();
    const marker = "=== CAPTION & HASHTAG ĐĂNG KÊNH (COPY DÁN NGAY) ===";
    if (txt.includes(marker)) txt = txt.split(marker)[1].trim();
    else if (txt.includes("CAPTION ĐĂNG BÀI:")) txt = txt.split("CAPTION ĐĂNG BÀI:")[1].trim();
    const lines = txt
      .split(/\r?\n/)
      .filter((ln) => {
        const low = ln.trim().toLowerCase();
        if (low.startsWith("sản phẩm:") || low.startsWith("link gốc:") || low.startsWith("link sản phẩm gốc:") || low.startsWith("link mua hàng affiliate:")) {
          return false;
        }
        if (low.includes("shopee.vn") || low.includes("shope.ee")) return false;
        return true;
      });
    const out = lines.join("\n").trim();
    return out || `Trải nghiệm thực tế ${fallbackTitle} cực ưng ý! #review #tiktokshop #xuhuong`;
  }

  async function openTikTokPublishModal(targetBatches) {
    const readyBatches = (targetBatches || []).filter((b) => Boolean(b && b.final_video));
    if (!readyBatches.length) {
      return showToast("⚠️ Chưa có video 01_Video_Hoan_Chinh.mp4 nào sẵn sàng! Hãy bấm [🎵 Xuất Gói 3 File Ngay] trước nhé.", true);
    }

    let profData = { profiles: [], golden_slots: [], ext_connected: false, ext_version: "", ext_ready_v42: false };
    try {
      profData = await apiJson("/api/hhd/shop/tiktok-upload/profiles");
    } catch (_) {}

    const isBulk = readyBatches.length > 1;
    const single = readyBatches[0];

    let dlg = $id("hhd-tiktok-pub-dialog");
    if (dlg) dlg.remove();
    dlg = document.createElement("dialog");
    dlg.id = "hhd-tiktok-pub-dialog";

    const slotsPreview = (profData.golden_slots || [])
      .slice(0, Math.max(1, readyBatches.length))
      .map((s, i) => `<span style="padding:2px 8px;border-radius:6px;background:rgba(251,191,36,0.16);border:1px solid rgba(251,191,36,0.4);color:#fde68a;font-size:11px;font-weight:700;">Bài ${i + 1}: ${escHtml(s.display)}</span>`)
      .join(" ");

    dlg.innerHTML = `
      <div class="modal" style="max-width:660px;width:95vw;padding:18px;">
        <div class="section-head" style="margin-bottom:10px;">
          <div>
            <span class="step" style="background:linear-gradient(135deg,#fe2c55,#25f4ee);color:#0f172a;font-weight:900;">TIKTOK STUDIO PRO</span>
            <h2 style="font-size:16px;margin:0;">🚀 ${isBulk ? `Rải Lịch & Đăng Hàng Loạt ${readyBatches.length} Video Lên TikTok` : `Đẩy Video Lên TikTok Studio: ${escHtml(single.title.slice(0, 46))}`}</h2>
          </div>
          <button type="button" class="icon-btn" id="hhd-tt-close">✕</button>
        </div>

        <div style="display:flex;flex-direction:column;gap:11px;font-size:12.5px;">
          <div id="hhd-tt-ext-banner" style="padding:9px 12px;border-radius:9px;border:1px solid ${profData.ext_ready_v42 ? "rgba(52,211,153,0.5)" : "rgba(251,191,36,0.6)"};background:${profData.ext_ready_v42 ? "rgba(6,78,59,0.28)" : "rgba(245,158,11,0.16)"};display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            ${
              profData.ext_ready_v42
                ? `<span style="color:#6ee7b7;font-weight:800;">● Cầu nối Chrome v${escHtml(profData.ext_version)} đã sẵn sàng — Tự động bơm MP4 + Ảnh bìa + Caption 0 chạm!</span>`
                : `<span style="color:#fde68a;font-weight:700;flex:1;min-width:220px;">⚡ Tiện ích Chrome vừa nâng cấp lên <b>v4.2.0 (Tự Đăng TikTok)</b>! Qua tab <code>chrome://extensions</code> bấm nút <b>🔄 Tải lại</b> 1 cái (2s) là chạy mượt ngay:</span>
                   <div style="display:flex;gap:6px;">
                     <button type="button" class="hhd-rich-mini-btn" id="hhd-tt-copy-ext-url">📋 Copy chrome://extensions</button>
                     <button type="button" class="hhd-rich-mini-btn" id="hhd-tt-open-ext-dir">📂 Mở thư mục Tiện ích</button>
                   </div>`
            }
          </div>

          <div>
            <label class="hhd-sc-lbl" style="margin-bottom:5px;display:block;color:#e2e8f0;font-weight:800;">1. Chọn Chế Độ Xuất Bản Lên TikTok (An Toàn Kênh 100%):</label>
            <div class="hhd-tt-mode-grid" id="hhd-tt-mode-cards">
              <button type="button" class="hhd-tt-mode-card active" data-mode="assist_cart">
                <strong>🛒 Điền Sẵn 99% + Chờ Gắn Giỏ</strong>
                <small>Tự nạp Video, Ảnh bìa, Caption, Nhãn AI &amp; dừng ở nút Đăng để anh gắn SP Giỏ hàng (Khuyên dùng)</small>
              </button>
              <button type="button" class="hhd-tt-mode-card" data-mode="auto_post">
                <strong>⚡ Tự Động Đăng / Hẹn Giờ 100%</strong>
                <small>Đợi tải xong 100% là tự bấm Đăng / Lên lịch luôn (Hợp xây kênh kéo Traffic / gắn Bio)</small>
              </button>
              <button type="button" class="hhd-tt-mode-card" data-mode="save_draft">
                <strong>📱 Đẩy Vào Nháp Điện Thoại</strong>
                <small>Tự tải lên &amp; Lưu Nháp để mở App TikTok trên điện thoại gắn nhạc trend / voucher siêu lẹ</small>
              </button>
            </div>
            <input type="hidden" id="hhd-tt-mode-val" value="assist_cart">
          </div>

          <div class="form-grid">
            <label style="font-size:12px;">👤 Chọn Kênh / Profile Chrome nhận Video
              <select id="hhd-tt-profile" style="margin-top:4px;">
                ${(profData.profiles || [{ id: "active", name: "🌐 Cửa sổ Chrome đang mở sẵn" }])
                  .map((p) => `<option value="${escHtml(p.id)}">${escHtml(p.name)}</option>`)
                  .join("")}
              </select>
            </label>
            <label style="font-size:12px;">⏰ Thời điểm xuất bản / Khung giờ vàng
              <select id="hhd-tt-sched-mode" style="margin-top:4px;">
                <option value="now" ${!isBulk ? "selected" : ""}>🚀 Đăng ngay lập tức</option>
                <option value="golden" ${isBulk ? "selected" : ""}>🌟 Tự rải vào Khung Giờ Vàng (07:30 · 11:30 · 15:30 · 19:30)</option>
                ${!isBulk ? `<option value="custom">🕒 Tự chọn ngày giờ hẹn đăng riêng...</option>` : ""}
              </select>
            </label>
          </div>

          <div id="hhd-tt-golden-preview" class="${isBulk ? "" : "hidden"}" style="padding:7px 10px;border-radius:8px;background:rgba(15,23,42,0.85);border:1px dashed rgba(251,191,36,0.45);display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span style="font-size:11.5px;color:#cbd5e1;font-weight:700;">📅 Lịch giờ vàng dự kiến:</span>
            ${slotsPreview}
          </div>

          <div id="hhd-tt-custom-time-wrap" class="hidden">
            <input type="datetime-local" id="hhd-tt-custom-iso" style="font-size:12.5px;">
          </div>

          <div style="display:flex;gap:16px;flex-wrap:wrap;padding:7px 10px;border-radius:8px;background:rgba(6,78,59,0.2);border:1px solid rgba(52,211,153,0.35);">
            <label class="hhd-sc-chk" style="margin:0;">
              <input type="checkbox" id="hhd-tt-aigc" checked>
              <span style="color:#6ee7b7;font-weight:700;">🤖 Tự bật công tắc "Nội dung do AI tạo (AIGC)" (Chống gậy TikTok 2026)</span>
            </label>
            <label class="hhd-sc-chk" style="margin:0;">
              <input type="checkbox" id="hhd-tt-cover" checked>
              <span style="color:#fbcfe8;font-weight:700;">🖼 Tự gắn Ảnh Bìa 02_Anh_Bia_Thumbnail.jpg</span>
            </label>
          </div>

          ${
            !isBulk
              ? `<div>
                   <label style="font-size:11.5px;color:#cbd5e1;font-weight:700;">✍️ Caption &amp; #Hashtag sẽ tự động điền lên TikTok (đã tự lọc bỏ link Shopee ngoài sàn):</label>
                   <textarea id="hhd-tt-caption-edit" rows="3" style="margin-top:4px;font-size:12px;">${escHtml(
                     cleanCaptionForTikTokClient(single.caption, single.title)
                   )}</textarea>
                 </div>`
              : `<div style="max-height:115px;overflow-y:auto;padding:7px 10px;border-radius:8px;background:rgba(9,14,23,0.85);border:1px solid rgba(148,163,184,0.2);font-size:11.5px;">
                   ${readyBatches.map((b, i) => `<div>${i + 1}. <b style="color:#fde68a;">${escHtml(b.title)}</b> (${Math.round(b.final_duration || 0)}s)</div>`).join("")}
                 </div>`
          }
        </div>

        <div class="modal-actions" style="margin-top:14px;justify-content:space-between;">
          <button type="button" class="btn secondary" id="hhd-tt-cancel">Hủy</button>
          <button type="button" class="btn primary" id="hhd-tt-confirm" style="background:linear-gradient(135deg,#fe2c55,#e11d48);color:#fff;font-weight:900;padding:10px 18px;">
            🚀 Mở TikTok Studio Trên Chrome &amp; Tự Nạp Video Ngay
          </button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);

    const stopPoll = () => {
      if (ttExtVerPollTimer) {
        clearInterval(ttExtVerPollTimer);
        ttExtVerPollTimer = null;
      }
    };
    dlg.addEventListener("close", stopPoll);
    dlg.querySelector("#hhd-tt-close").onclick = () => dlg.close();
    dlg.querySelector("#hhd-tt-cancel").onclick = () => dlg.close();

    const copyExtBtn = dlg.querySelector("#hhd-tt-copy-ext-url");
    if (copyExtBtn) {
      copyExtBtn.onclick = async () => {
        try {
          await navigator.clipboard.writeText("chrome://extensions");
          showToast("✅ Đã Copy chrome://extensions — Dán lên Chrome và bấm nút 🔄 Tải lại nhé!");
        } catch (_) {}
      };
    }
    const openExtDirBtn = dlg.querySelector("#hhd-tt-open-ext-dir");
    if (openExtDirBtn) {
      openExtDirBtn.onclick = () => apiJson("/api/hhd/shop/open-ext-folder", "POST", {}).catch(() => {});
    }

    if (!profData.ext_ready_v42) {
      ttExtVerPollTimer = setInterval(async () => {
        try {
          const st = await apiJson("/api/hhd/shop/tiktok-upload/profiles");
          if (st.ext_ready_v42) {
            stopPoll();
            const ban = dlg.querySelector("#hhd-tt-ext-banner");
            if (ban) {
              ban.style.borderColor = "rgba(52,211,153,0.5)";
              ban.style.background = "rgba(6,78,59,0.28)";
              ban.innerHTML = `<span style="color:#6ee7b7;font-weight:800;">🎉 Tuyệt vời! Tiện ích Chrome v${escHtml(st.ext_version)} đã kết nối sẵn sàng 100%!</span>`;
            }
          }
        } catch (_) {}
      }, 1400);
    }

    dlg.querySelectorAll("#hhd-tt-mode-cards .hhd-tt-mode-card").forEach((card) => {
      card.onclick = () => {
        dlg.querySelectorAll("#hhd-tt-mode-cards .hhd-tt-mode-card").forEach((x) => x.classList.remove("active"));
        card.classList.add("active");
        dlg.querySelector("#hhd-tt-mode-val").value = card.dataset.mode;
      };
    });

    const schedSel = dlg.querySelector("#hhd-tt-sched-mode");
    if (schedSel) {
      schedSel.onchange = () => {
        const gp = dlg.querySelector("#hhd-tt-golden-preview");
        const cw = dlg.querySelector("#hhd-tt-custom-time-wrap");
        if (gp) gp.classList.toggle("hidden", schedSel.value !== "golden");
        if (cw) cw.classList.toggle("hidden", schedSel.value !== "custom");
      };
    }

    dlg.querySelector("#hhd-tt-confirm").onclick = async () => {
      const btn = dlg.querySelector("#hhd-tt-confirm");
      const orig = btn.textContent;
      try {
        btn.disabled = true;
        btn.textContent = "⏳ Đang mở TikTok Studio & đẩy Video sang Chrome...";
        const pubMode = dlg.querySelector("#hhd-tt-mode-val").value || "assist_cart";
        const prof = dlg.querySelector("#hhd-tt-profile").value || "active";
        const schedMode = dlg.querySelector("#hhd-tt-sched-mode").value || "now";
        const aigc = Boolean(dlg.querySelector("#hhd-tt-aigc")?.checked ?? true);
        const upCover = Boolean(dlg.querySelector("#hhd-tt-cover")?.checked ?? true);
        const customIso = schedMode === "custom" ? (dlg.querySelector("#hhd-tt-custom-iso")?.value || "") : "";

        const payloadItems = readyBatches.map((b, idx) => ({
          batch_id: b.batch_id,
          title: b.title,
          video_path: b.final_video,
          thumbnail_path: b.thumbnail_file,
          caption: idx === 0 && !isBulk ? (dlg.querySelector("#hhd-tt-caption-edit")?.value || b.caption) : b.caption,
        }));

        const res = await apiJson("/api/hhd/shop/tiktok-upload/create", "POST", {
          items: payloadItems,
          publish_mode: pubMode,
          chrome_profile: prof,
          aigc_label: aigc,
          upload_cover: upCover,
          use_golden_schedule: schedMode === "golden",
          custom_schedule_iso: customIso,
        });
        dlg.close();
        loadAndRenderAffBatches();
        showToast(`🚀 Đã mở TikTok Studio trên Chrome! Tiện ích HHD Muse đang tự động bơm MP4 + Ảnh Bìa + Caption (${res.created_count} video)!`);
      } catch (e) {
        showToast(e.message, true);
        btn.disabled = false;
        btn.textContent = orig;
      }
    };

    if (dlg.showModal) dlg.showModal();
  }

  function openAffRemixStudioModal(bObj) {
    if (!bObj) return;
    stopTtsVoicePreview();
    stopBgmPreview();

    let dlg = $id("hhd-aff-remix-studio-dlg");
    if (dlg) dlg.remove();
    dlg = document.createElement("dialog");
    dlg.id = "hhd-aff-remix-studio-dlg";

    const ttsOptionsHtml = $id("hhd-sc-tts-voice")?.innerHTML || "";
    const bgmOptionsHtml = $id("hhd-sc-bgm-select")?.innerHTML || "";
    const initVoiceMode = bObj.voice_mode || $id("hhd-sc-voice-mode")?.value || "tts_viet";
    const initTtsVoice = bObj.tts_voice || $id("hhd-sc-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
    const initSpeed = String(bObj.tts_speed || $id("hhd-sc-tts-speed")?.value || "1.05");
    const initBgm = bObj.bgm_id || $id("hhd-sc-bgm-select")?.value || "preset_upbeat_pop";
    const initVolPct = Math.round(Number(bObj.bgm_volume ?? 0.18) * 100);
    const initDuck = Boolean(bObj.auto_ducking ?? true);
    const initSubs = Boolean(bObj.burn_subs ?? true);
    const initSubPreset = bObj.sub_preset || "tiktok_gold";
    const initCtaOn = Boolean(bObj.cart_cta_enabled ?? true);
    const initCtaTxt = bObj.cta_banner || "🛒 Bấm ngay Giỏ Hàng góc trái săn ưu đãi hôm nay!";
    const dlgs = Array.isArray(bObj.dialogues) ? [...bObj.dialogues] : [];

    dlg.innerHTML = `
      <div class="modal" style="max-width:650px;width:95vw;padding:18px;">
        <div class="section-head" style="margin-bottom:10px;">
          <div>
            <span class="step" style="background:linear-gradient(135deg,#0ea5e9,#10b981);color:#0f172a;font-weight:900;">VOICE &amp; AUDIO STUDIO</span>
            <h2 style="font-size:15.5px;margin:0;">🎙🎵 Đổi Giọng Đọc, Nghe Thử, Nhạc Nền &amp; Phụ Đề: ${escHtml((bObj.title || "").slice(0, 44))}</h2>
          </div>
          <button type="button" class="icon-btn" id="hhd-rmx-close">✕</button>
        </div>

        <div style="display:flex;flex-direction:column;gap:10px;font-size:12.5px;max-height:74vh;overflow-y:auto;padding-right:4px;">
          <div style="padding:11px 12px;border-radius:10px;background:rgba(15,23,42,0.9);border:1px solid rgba(56,189,248,0.4);">
            <div style="display:grid;grid-template-columns:1fr 0.75fr;gap:8px;">
              <label style="font-size:12px;font-weight:700;color:#bae6fd;">🎙 Chế độ Giọng Thuyết Minh
                <select id="hhd-rmx-voice-mode" style="margin-top:4px;">
                  <option value="tts_viet" ${initVoiceMode === "tts_viet" ? "selected" : ""}>🔒 Khóa Giọng TTS Việt Đồng Nhất 100%</option>
                  <option value="muse_native" ${initVoiceMode === "muse_native" ? "selected" : ""}>🎬 Giọng gốc tự nhiên của Muse</option>
                </select>
              </label>
              <label style="font-size:12px;font-weight:700;color:#bae6fd;">🚀 Tốc độ đọc
                <select id="hhd-rmx-tts-speed" style="margin-top:4px;">
                  <option value="0.92" ${initSpeed === "0.92" ? "selected" : ""}>🐢 0.92x (Chậm êm)</option>
                  <option value="1.00" ${initSpeed === "1" || initSpeed === "1.00" ? "selected" : ""}>🎙 1.00x (Tự nhiên)</option>
                  <option value="1.05" ${initSpeed === "1.05" || initSpeed === "1.04" ? "selected" : ""}>⚡ 1.05x (Chuẩn TikTok)</option>
                  <option value="1.14" ${initSpeed === "1.14" ? "selected" : ""}>🔥 1.14x (Nhanh cuốn)</option>
                  <option value="1.24" ${initSpeed === "1.24" ? "selected" : ""}>🚀 1.24x (Săn Sale)</option>
                </select>
              </label>
            </div>

            <div id="hhd-rmx-tts-box" class="${initVoiceMode === "tts_viet" ? "" : "hidden"}" style="margin-top:8px;">
              <label style="font-size:12px;font-weight:700;color:#fde68a;">✨ Chọn trong 34 Giọng Đọc AI Đa Phong Cách:
                <select id="hhd-rmx-tts-voice" style="margin-top:4px;">${ttsOptionsHtml}</select>
              </label>
              <div style="display:flex;gap:8px;align-items:center;margin-top:7px;flex-wrap:wrap;">
                <button type="button" class="btn secondary" id="hhd-rmx-btn-voice-prev" style="padding:6px 12px;font-size:12px;border-color:#38bdf8;color:#7dd3fc;font-weight:800;">
                  🔊 Nghe Thử Giọng Trên Lời Thoại Video Này
                </button>
                <label class="hhd-sc-chk" style="margin:0;">
                  <input type="checkbox" id="hhd-rmx-auto-prev" checked>
                  <span style="font-size:11.5px;color:#a7f3d0;">Tự phát thử khi chọn giọng khác</span>
                </label>
              </div>
              <audio id="hhd-rmx-voice-player" controls class="hidden" style="width:100%;height:32px;margin-top:7px;"></audio>
            </div>
          </div>

          ${
            dlgs.length > 0
              ? `<details style="padding:8px 11px;border-radius:9px;background:rgba(15,23,42,0.72);border:1px solid rgba(148,163,184,0.25);">
                   <summary style="cursor:pointer;font-weight:800;color:#6ee7b7;font-size:12px;">✍️ Xem / Chỉnh sửa lời thoại từng cảnh (${dlgs.length} cảnh) &amp; Nghe thử lẻ</summary>
                   <div style="display:flex;flex-direction:column;gap:6px;margin-top:8px;">
                     ${dlgs
                       .map(
                         (d, i) => `
                       <div style="display:flex;gap:6px;align-items:flex-start;">
                         <span style="font-size:11px;font-weight:800;color:#fbbf24;min-width:52px;padding-top:6px;">Cảnh ${i + 1}:</span>
                         <textarea class="hhd-rmx-dlg-item" rows="2" style="flex:1;margin:0 !important;font-size:11.8px;">${escHtml(d)}</textarea>
                         <button type="button" class="hhd-rich-mini-btn hhd-rmx-dlg-listen" data-idx="${i}" style="margin-top:4px;color:#7dd3fc;">🔊</button>
                       </div>`
                       )
                       .join("")}
                   </div>
                 </details>`
              : ""
          }

          <div style="padding:10px 12px;border-radius:10px;background:rgba(15,23,42,0.75);border:1px solid rgba(251,191,36,0.3);">
            <div style="display:grid;grid-template-columns:1.4fr 0.6fr;gap:8px;align-items:end;">
              <label style="font-size:12px;font-weight:700;color:#fde68a;">🎵 Nhạc nền lồng vào Video
                <select id="hhd-rmx-bgm" style="margin-top:4px;">${bgmOptionsHtml}</select>
              </label>
              <button type="button" class="btn secondary" id="hhd-rmx-bgm-prev" style="padding:7px 10px;font-size:11.5px;">▶ Nghe thử nhạc</button>
            </div>
            <div style="display:flex;align-items:center;gap:10px;margin-top:8px;">
              <span style="font-size:11.5px;color:#cbd5e1;">Âm lượng nhạc: <b id="hhd-rmx-vol-lbl" style="color:#fbbf24;">${initVolPct}%</b></span>
              <input type="range" id="hhd-rmx-vol" min="5" max="50" value="${initVolPct}" style="flex:1;accent-color:#fbbf24;">
              <label class="hhd-sc-chk" style="margin:0;">
                <input type="checkbox" id="hhd-rmx-duck" ${initDuck ? "checked" : ""}>
                <span style="font-size:11.5px;">Auto-Ducking</span>
              </label>
            </div>
          </div>

          <div style="padding:10px 12px;border-radius:10px;background:rgba(15,23,42,0.75);border:1px solid rgba(168,85,247,0.32);display:grid;grid-template-columns:1fr 1fr;gap:10px;">
            <div>
              <label class="hhd-sc-chk" style="margin:0 0 5px 0;">
                <input type="checkbox" id="hhd-rmx-subs" ${initSubs ? "checked" : ""}>
                <span style="color:#fde68a;font-weight:700;">📝 Đốt Phụ đề chữ chạy</span>
              </label>
              <select id="hhd-rmx-sub-preset" style="font-size:11.5px;">
                <option value="tiktok_gold" ${initSubPreset === "tiktok_gold" ? "selected" : ""}>🔥 Chữ Vàng Viền Đen Karaoke</option>
                <option value="capcut_pop" ${initSubPreset === "capcut_pop" ? "selected" : ""}>💥 CapCut Pop Bật Nảy</option>
                <option value="healing_box" ${initSubPreset === "healing_box" ? "selected" : ""}>🌿 Hộp Nền Mờ Dịu Mắt</option>
              </select>
            </div>
            <div>
              <label class="hhd-sc-chk" style="margin:0 0 5px 0;">
                <input type="checkbox" id="hhd-rmx-cta" ${initCtaOn ? "checked" : ""}>
                <span style="color:#fbbf24;font-weight:700;">🛒 Hook đầu &amp; Tem Giỏ Hàng</span>
              </label>
              <input type="text" id="hhd-rmx-cta-txt" value="${escHtml(initCtaTxt)}" style="margin:0 !important;font-size:11.5px;padding:5px 8px;">
            </div>
          </div>
        </div>

        <div class="modal-actions" style="margin-top:12px;justify-content:space-between;">
          <button type="button" class="btn secondary" id="hhd-rmx-cancel">Đóng</button>
          <button type="button" class="btn primary" id="hhd-rmx-apply" style="background:linear-gradient(135deg,#f59e0b,#d97706);color:#0f172a;font-weight:900;padding:10px 18px;">
            🎬 Áp Dụng &amp; Xuất Lại Gói 3 File Ngay
          </button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);

    let rmxBgmAudio = null;
    const stopRmxBgm = () => {
      if (rmxBgmAudio) {
        try { rmxBgmAudio.pause(); } catch (_) {}
        rmxBgmAudio = null;
      }
      const b = dlg.querySelector("#hhd-rmx-bgm-prev");
      if (b) b.textContent = "▶ Nghe thử nhạc";
    };
    const cleanupAll = () => {
      stopTtsVoicePreview();
      stopRmxBgm();
    };
    dlg.addEventListener("close", cleanupAll);
    dlg.querySelector("#hhd-rmx-close").onclick = () => dlg.close();
    dlg.querySelector("#hhd-rmx-cancel").onclick = () => dlg.close();

    const rmxVoiceSel = dlg.querySelector("#hhd-rmx-tts-voice");
    if (rmxVoiceSel && initTtsVoice) rmxVoiceSel.value = initTtsVoice;
    const rmxBgmSel = dlg.querySelector("#hhd-rmx-bgm");
    if (rmxBgmSel && initBgm) rmxBgmSel.value = initBgm;

    const rmxVmSel = dlg.querySelector("#hhd-rmx-voice-mode");
    rmxVmSel.onchange = () => {
      dlg.querySelector("#hhd-rmx-tts-box")?.classList.toggle("hidden", rmxVmSel.value !== "tts_viet");
      stopTtsVoicePreview();
    };

    const getSampleFromModal = () => {
      const areas = Array.from(dlg.querySelectorAll(".hhd-rmx-dlg-item"));
      const firstLine = areas.map((a) => a.value.trim()).find(Boolean);
      return firstLine || "";
    };

    const btnVoicePrev = dlg.querySelector("#hhd-rmx-btn-voice-prev");
    const voicePlayer = dlg.querySelector("#hhd-rmx-voice-player");
    const runModalVoicePreview = (txtOverride = "", btnTarget = btnVoicePrev, origLbl = "🔊 Nghe Thử Giọng Trên Lời Thoại Video Này") => {
      stopRmxBgm();
      playAffVoicePreview(
        txtOverride || getSampleFromModal(),
        btnTarget,
        voicePlayer,
        rmxVoiceSel?.value || "edge:vi-VN-HoaiMyNeural",
        Number(dlg.querySelector("#hhd-rmx-tts-speed")?.value || 1.05),
        origLbl
      );
    };

    btnVoicePrev.onclick = () => runModalVoicePreview();
    if (rmxVoiceSel) {
      rmxVoiceSel.onchange = () => {
        stopTtsVoicePreview();
        if (dlg.querySelector("#hhd-rmx-auto-prev")?.checked) {
          runModalVoicePreview();
        }
      };
    }

    dlg.querySelectorAll(".hhd-rmx-dlg-listen").forEach((b) => {
      b.onclick = () => {
        const idx = Number(b.dataset.idx);
        const areas = dlg.querySelectorAll(".hhd-rmx-dlg-item");
        const txt = areas[idx]?.value?.trim() || "";
        runModalVoicePreview(txt, b, "🔊");
      };
    });

    const volRange = dlg.querySelector("#hhd-rmx-vol");
    volRange.oninput = () => {
      dlg.querySelector("#hhd-rmx-vol-lbl").textContent = `${volRange.value}%`;
      if (rmxBgmAudio) rmxBgmAudio.volume = Math.min(1, Number(volRange.value) / 50);
    };
    dlg.querySelector("#hhd-rmx-bgm-prev").onclick = () => {
      if (rmxBgmAudio) {
        stopRmxBgm();
        return;
      }
      stopTtsVoicePreview();
      const bid = rmxBgmSel?.value || "preset_upbeat_pop";
      if (bid === "none") return showToast("Đang chọn Không gắn nhạc nền!", true);
      rmxBgmAudio = new Audio(`/api/hhd/shop/bgm/stream?id=${encodeURIComponent(bid)}&t=${Date.now()}`);
      rmxBgmAudio.loop = true;
      rmxBgmAudio.volume = Math.min(1, Number(volRange.value || 18) / 50);
      rmxBgmAudio.play().then(() => {
        dlg.querySelector("#hhd-rmx-bgm-prev").textContent = "⏹ Dừng nhạc";
      }).catch((e) => {
        rmxBgmAudio = null;
        showToast(e.message, true);
      });
    };

    dlg.querySelector("#hhd-rmx-apply").onclick = async () => {
      cleanupAll();
      const btn = dlg.querySelector("#hhd-rmx-apply");
      const orig = btn.textContent;
      try {
        btn.disabled = true;
        btn.textContent = "⏳ Đang lồng giọng TTS mới, đốt Sub & hòa âm...";
        const editedDlgs = Array.from(dlg.querySelectorAll(".hhd-rmx-dlg-item")).map((a) => a.value.trim());
        const res = await apiJson("/api/hhd/shop/batches/remix", "POST", {
          batch_id: bObj.batch_id,
          bgm_id: rmxBgmSel?.value || "preset_upbeat_pop",
          bgm_volume: Number(volRange.value || 18) / 100.0,
          auto_ducking: Boolean(dlg.querySelector("#hhd-rmx-duck")?.checked ?? true),
          voice_mode: rmxVmSel.value || "tts_viet",
          tts_voice: rmxVoiceSel?.value || "edge:vi-VN-HoaiMyNeural",
          tts_speed: Number(dlg.querySelector("#hhd-rmx-tts-speed")?.value || 1.05),
          burn_subs: Boolean(dlg.querySelector("#hhd-rmx-subs")?.checked ?? true),
          sub_preset: dlg.querySelector("#hhd-rmx-sub-preset")?.value || "tiktok_gold",
          cart_cta_enabled: Boolean(dlg.querySelector("#hhd-rmx-cta")?.checked ?? true),
          cta_banner: dlg.querySelector("#hhd-rmx-cta-txt")?.value || initCtaTxt,
          dialogues: editedDlgs.length ? editedDlgs : undefined,
        });
        dlg.close();
        await loadAndRenderAffBatches();
        showToast(`🎉 Đã lồng giọng mới & xuất trọn gói 3 File (${res.scenes_merged} cảnh · ${res.duration}s)!`);
        openAffMediaPreviewModal(res.final_video, res.title, false);
      } catch (e) {
        showToast(e.message, true);
        btn.disabled = false;
        btn.textContent = orig;
      }
    };

    if (dlg.showModal) dlg.showModal();
  }

  let affBatchesFilterMode = "all";
  let affBatchesSearchQuery = "";

  function openAffSpinVariantsModal(bObj) {
    if (!bObj) return;
    let dlg = $id("hhd-aff-spin-dlg");
    if (dlg) dlg.remove();
    dlg = document.createElement("dialog");
    dlg.id = "hhd-aff-spin-dlg";

    dlg.innerHTML = `
      <div class="modal" style="max-width:590px;width:95vw;padding:20px;">
        <div class="section-head" style="margin-bottom:10px;">
          <div>
            <span class="step" style="background:linear-gradient(135deg,#9333ea,#4f46e5);color:#fff;font-weight:900;">0 TỐN LƯỢT MUSE · A/B TEST</span>
            <h2 style="font-size:16px;margin:0;">🧬 Nhân Bản Biến Thể Khác Hook: ${escHtml((bObj.title || "").slice(0, 44))}</h2>
          </div>
          <button type="button" class="icon-btn" id="hhd-spin-close">✕</button>
        </div>

        <p class="hint" style="margin:0 0 12px 0;line-height:1.5;">
          Tận dụng 100% <b>${bObj.done_scenes || 4} cảnh MP4 Muse đã quay sẵn</b> để đẻ siêu tốc ra <b>2–5 Video mới tinh</b> (mỗi bản khác hoàn toàn câu Hook 3s đầu, lời thoại, giọng đọc TTS, nhạc nền, thứ tự cảnh &amp; dấu vân tay hình ảnh) để rải đa kênh test win không lo bị quét trùng lặp!
        </p>

        <div class="form-grid" style="margin-bottom:10px;">
          <label style="font-size:12px;font-weight:700;color:#e9d5ff;">🧬 Số lượng biến thể cần đẻ thêm:
            <select id="hhd-spin-count" style="margin-top:4px;">
              <option value="2">2 Biến thể (Nỗi đau + Test thực tế)</option>
              <option value="3" selected>3 Biến thể chuẩn A/B/C (Khuyên dùng)</option>
              <option value="4">4 Biến thể (+ Giải đáp bình luận khách)</option>
              <option value="5">5 Biến thể tối đa (+ Top 3 điểm ăn tiền)</option>
            </select>
          </label>
          <label style="font-size:12px;font-weight:700;color:#fde68a;">✍️ Gợi ý điểm nhấn (tùy chọn):
            <input type="text" id="hhd-spin-hint" style="margin-top:4px;" placeholder="VD: nhấn mạnh cắm tẩu 24V, keo siêu dính...">
          </label>
        </div>

        <div style="display:flex;flex-direction:column;gap:7px;padding:10px 12px;border-radius:9px;background:rgba(15,23,42,0.8);border:1px solid rgba(192,132,252,0.35);margin-bottom:14px;">
          <label class="hhd-sc-chk" style="margin:0;">
            <input type="checkbox" id="hhd-spin-rot-voice" checked>
            <span style="color:#f3e8ff;font-weight:700;">🎙 Tự động đổi Giọng đọc TTS Việt giữa các biến thể (Hoài My, Nam Minh, Gemini...)</span>
          </label>
          <label class="hhd-sc-chk" style="margin:0;">
            <input type="checkbox" id="hhd-spin-rot-bgm" checked>
            <span style="color:#fde68a;font-weight:700;">🎵 Tự động đổi Nhạc nền &amp; Kiểu chữ Phụ đề giữa các biến thể</span>
          </label>
          <label class="hhd-sc-chk" style="margin:0;">
            <input type="checkbox" id="hhd-spin-shuffle" checked>
            <span style="color:#6ee7b7;font-weight:700;">🔀 Đảo nhịp cảnh mở đầu + Khử trùng lặp MD5 &amp; Dấu vân tay hình ảnh (Chống Reup)</span>
          </label>
        </div>

        <div class="modal-actions">
          <button type="button" class="btn secondary" id="hhd-spin-cancel">Hủy</button>
          <button type="button" class="btn primary" id="hhd-spin-submit" style="background:linear-gradient(135deg,#9333ea,#4f46e5);color:#fff;font-weight:900;padding:10px 18px;">
            🚀 Đẻ Ngay 3 Gói Biến Thể (0 Lượt Muse)
          </button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);

    const cntSel = dlg.querySelector("#hhd-spin-count");
    const subBtn = dlg.querySelector("#hhd-spin-submit");
    cntSel.onchange = () => {
      subBtn.textContent = `🚀 Đẻ Ngay ${cntSel.value} Gói Biến Thể (0 Lượt Muse)`;
    };
    dlg.querySelector("#hhd-spin-close").onclick = () => dlg.close();
    dlg.querySelector("#hhd-spin-cancel").onclick = () => dlg.close();

    subBtn.onclick = async () => {
      const orig = subBtn.textContent;
      try {
        subBtn.disabled = true;
        subBtn.textContent = `⏳ AI đang viết ${cntSel.value} kịch bản Hook mới, lồng TTS & xuất Gói 3 File...`;
        const res = await apiJson("/api/hhd/shop/batches/spin-variants", "POST", {
          batch_id: bObj.batch_id,
          variant_count: Number(cntSel.value || 3),
          auto_rotate_voice: Boolean(dlg.querySelector("#hhd-spin-rot-voice")?.checked ?? true),
          auto_rotate_bgm: Boolean(dlg.querySelector("#hhd-spin-rot-bgm")?.checked ?? true),
          shuffle_scenes: Boolean(dlg.querySelector("#hhd-spin-shuffle")?.checked ?? true),
          custom_hint: (dlg.querySelector("#hhd-spin-hint")?.value || "").trim(),
        });
        dlg.close();
        affBatchesFilterMode = "all";
        document.querySelectorAll("#hhd-sc-batches-filters button").forEach((b) => {
          b.classList.toggle("active", b.dataset.flt === "all");
        });
        await loadAndRenderAffBatches();
        showToast(`🎉 Xuất sắc! Đã đẻ xong ${res.created_count} Gói Biến Thể mới tinh (tốn 0 lượt Muse) — sẵn sàng rải lịch đăng kênh!`);
      } catch (e) {
        showToast(e.message, true);
        subBtn.disabled = false;
        subBtn.textContent = orig;
      }
    };

    if (dlg.showModal) dlg.showModal();
  }

  function openAffMultiPlatformModal(bObj) {
    if (!bObj) return;
    let dlg = $id("hhd-aff-mplat-dlg");
    if (dlg) dlg.remove();
    dlg = document.createElement("dialog");
    dlg.id = "hhd-aff-mplat-dlg";

    const rawCap = (bObj.caption || "").trim();
    const affLink = (bObj.aff_link || "").trim();
    const firstComment = affLink
      ? `🔥 Link mua chính hãng đang ưu đãi sâu tại đây nha cả nhà: ${affLink}`
      : rawCap;

    dlg.innerHTML = `
      <div class="modal" style="max-width:560px;width:95vw;padding:20px;">
        <div class="section-head" style="margin-bottom:10px;">
          <div>
            <span class="step" style="background:linear-gradient(135deg,#0ea5e9,#f97316);color:#fff;font-weight:900;">MULTI-CHANNEL</span>
            <h2 style="font-size:15.5px;margin:0;">📲 Đăng Đa Sàn 1-Click (Shopee Video · Facebook Reels · Shorts)</h2>
          </div>
          <button type="button" class="icon-btn" id="hhd-mp-close">✕</button>
        </div>

        <p class="hint" style="margin:0 0 12px 0;line-height:1.5;">
          Khi bấm chọn nền tảng bên dưới, hệ thống tự động <b>Copy sẵn Caption + Hashtag</b> vào Clipboard, mở sẵn trang Upload trên trình duyệt thật và <b>bôi đen sẵn file <code>01_Video_Hoan_Chinh.mp4</code></b> để anh kéo-thả trong 2 giây!
        </p>

        <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:12px;">
          <button type="button" class="btn primary hhd-mp-launch" data-plat="shopee_video" style="background:linear-gradient(135deg,#ee4d2d,#d73211);color:#fff;font-weight:800;padding:10px 8px;font-size:12px;">
            🟠 Mở Shopee Video
          </button>
          <button type="button" class="btn primary hhd-mp-launch" data-plat="reels" style="background:linear-gradient(135deg,#1877f2,#0d5bd9);color:#fff;font-weight:800;padding:10px 8px;font-size:12px;">
            🔵 Mở Facebook Reels
          </button>
          <button type="button" class="btn primary hhd-mp-launch" data-plat="youtube_shorts" style="background:linear-gradient(135deg,#ef4444,#b91c1c);color:#fff;font-weight:800;padding:10px 8px;font-size:12px;">
            🔴 Mở YouTube Shorts
          </button>
        </div>

        <label style="font-size:11.5px;font-weight:700;color:#fde68a;">💬 Bình luận đầu tiên gắn Link Affiliate (Dùng cho Facebook Reels / Shorts):
          <div style="display:flex;gap:6px;margin-top:4px;">
            <input type="text" id="hhd-mp-cmt" value="${escHtml(firstComment)}" style="flex:1;margin:0 !important;font-size:11.5px;">
            <button type="button" class="btn secondary" id="hhd-mp-copy-cmt" style="padding:5px 10px;font-size:11.5px;white-space:nowrap;color:#6ee7b7;border-color:#10b981;">📋 Copy Link Cmt</button>
          </div>
        </label>

        <div class="modal-actions" style="margin-top:14px;">
          <button type="button" class="btn secondary" id="hhd-mp-cancel">Đóng</button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);

    dlg.querySelector("#hhd-mp-close").onclick = () => dlg.close();
    dlg.querySelector("#hhd-mp-cancel").onclick = () => dlg.close();

    dlg.querySelector("#hhd-mp-copy-cmt").onclick = async () => {
      try {
        await navigator.clipboard.writeText(dlg.querySelector("#hhd-mp-cmt")?.value || "");
        showToast("✅ Đã Copy bình luận gắn Link Affiliate — dán ngay dưới comment đầu tiên nhé!");
      } catch (_) {}
    };

    dlg.querySelectorAll(".hhd-mp-launch").forEach((btn) => {
      btn.onclick = async () => {
        const plat = btn.dataset.plat || "reels";
        try {
          if (rawCap) await navigator.clipboard.writeText(rawCap);
        } catch (_) {}
        try {
          await apiJson("/api/hhd/shop/batches/open-multiplatform", "POST", {
            platform: plat,
            video_path: bObj.final_video || bObj.output_dir || "",
          });
          showToast("🚀 Đã Copy sẵn Caption, mở trang đăng kênh & trỏ sẵn vào file 01_Video_Hoan_Chinh.mp4!");
        } catch (e) {
          showToast(e.message, true);
        }
      };
    });

    if (dlg.showModal) dlg.showModal();
  }

  function openAffDeleteBatchModal(bObj, isBulkAll = false, bulkIds = []) {
    const prev = $id("hhd-aff-del-dlg");
    if (prev) prev.remove();
    const dlg = document.createElement("dialog");
    dlg.id = "hhd-aff-del-dlg";
    dlg.style.cssText = "padding:0;border:1px solid rgba(239,68,68,0.45);border-radius:14px;background:#0f172a;color:#f8fafc;box-shadow:0 24px 60px rgba(0,0,0,0.75);max-width:460px;width:95vw;z-index:99999;";
    const descHtml = isBulkAll
      ? `Bạn muốn xóa <b>TOÀN BỘ ${bulkIds.length} gói thành phẩm</b> khỏi danh sách Gói Thành Phẩm?`
      : `Bạn muốn xóa gói <b>"${escHtml(bObj.title || bObj.batch_id)}"</b> khỏi danh sách Gói Thành Phẩm?`;
    dlg.innerHTML = `
      <div class="modal" style="max-width:460px;width:100%;padding:20px;box-sizing:border-box;">
        <div class="section-head" style="margin-bottom:10px;">
          <div>
            <span class="step" style="background:linear-gradient(135deg,#ef4444,#b91c1c);color:#fff;font-weight:900;">${isBulkAll ? "XÓA TẤT CẢ" : "XÓA GÓI"}</span>
            <h2 style="font-size:15.5px;margin:0;">🗑 ${isBulkAll ? "Xóa Toàn Bộ Gói Thành Phẩm" : "Xóa Gói Thành Phẩm"}</h2>
          </div>
          <button type="button" class="icon-btn" id="hhd-aff-del-close">✕</button>
        </div>
        <p style="margin:0 0 10px 0;font-size:13px;line-height:1.5;color:#e2e8f0;">
          ${descHtml}
        </p>
        <label style="display:flex;align-items:center;gap:8px;font-size:12px;color:#fca5a5;cursor:pointer;margin-bottom:12px;">
          <input type="checkbox" id="hhd-aff-del-disk" style="width:auto;margin:0;">
          <span>Xóa luôn cả file MP4/ảnh bìa/caption trong thư mục ổ cứng</span>
        </label>
        <div class="modal-actions" style="margin-top:12px;display:flex;gap:8px;justify-content:flex-end;">
          <button type="button" class="btn secondary" id="hhd-aff-del-cancel">Hủy</button>
          <button type="button" class="btn primary" id="hhd-aff-del-confirm" style="background:linear-gradient(135deg,#ef4444,#b91c1c);border-color:#ef4444;color:#fff;font-weight:800;">🗑 Xác nhận xóa</button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);
    dlg.querySelector("#hhd-aff-del-close").onclick = () => dlg.close();
    dlg.querySelector("#hhd-aff-del-cancel").onclick = () => dlg.close();
    dlg.querySelector("#hhd-aff-del-confirm").onclick = async () => {
      const btn = dlg.querySelector("#hhd-aff-del-confirm");
      const delDisk = Boolean(dlg.querySelector("#hhd-aff-del-disk")?.checked);
      if (btn) {
        btn.disabled = true;
        btn.textContent = "⏳ Đang xóa...";
      }
      try {
        if (isBulkAll) {
          for (const id of bulkIds) {
            await apiJson("/api/hhd/shop/batches/delete", "POST", {
              batch_id: id,
              delete_disk_files: delDisk,
            });
          }
        } else {
          await apiJson("/api/hhd/shop/batches/delete", "POST", {
            batch_id: bObj.batch_id,
            delete_disk_files: delDisk,
          });
        }
        dlg.close();
        await loadAndRenderAffBatches();
        showToast(delDisk ? "🗑 Đã xóa gói và file trên ổ cứng!" : "🗑 Đã xóa gói khỏi danh sách Gói Thành Phẩm!");
      } catch (e) {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "🗑 Xác nhận xóa";
        }
        showToast(e.message || "Lỗi khi xóa gói!", true);
      }
    };
    if (dlg.showModal) dlg.showModal();
    else dlg.setAttribute("open", "open");
  }

  async function loadAndRenderAffBatches() {
    const box = $id("hhd-sc-batches-list");
    if (!box) return;
    try {
      const [r, pubRes] = await Promise.all([
        apiJson("/api/hhd/shop/batches"),
        apiJson("/api/hhd/shop/tiktok-upload/jobs").catch(() => ({ jobs: [] })),
      ]);
      const list = r.batches || [];
      cachedAffBatchesList = list;
      const pubJobs = pubRes.jobs || [];
      const latestJobByBatch = {};
      for (const j of pubJobs) {
        if (j.batch_id && !latestJobByBatch[j.batch_id]) {
          latestJobByBatch[j.batch_id] = j;
        }
      }

      const toggleBtn = $id("hhd-sc-toggle-batches-btn");
      if (toggleBtn) {
        toggleBtn.textContent = list.length > 0
          ? `📦 Gói Thành Phẩm & Đăng Đa Sàn (${list.length})`
          : "📦 Xem Gói Thành Phẩm Đã Quay";
      }
      // Tự động mở bảng Gói Thành Phẩm lần đầu nếu có sẵn video hoàn chỉnh để người dùng thấy ngay nút Đăng TikTok!
      const bp = $id("hhd-sc-batches-panel");
      if (bp && list.some((b) => b.final_video) && !bp.dataset.autoOpenedOnce) {
        bp.dataset.autoOpenedOnce = "1";
        bp.classList.remove("hidden");
      }
      const listCard = $id("hhd-sc-items-wrap")?.closest(".hhd-sc-list-card");
      if (listCard) listCard.classList.toggle("has-no-drafts", shopCrawlerState.items.length === 0);

      if (!list.length) {
        box.innerHTML = `<div class="hint" style="padding:14px;text-align:center;">Chưa có gói thành phẩm Affiliate nào.</div>`;
        return;
      }

      const qLow = (affBatchesSearchQuery || "").trim().toLowerCase();
      const filteredList = list.filter((b) => {
        if (qLow && !String(b.title || "").toLowerCase().includes(qLow)) return false;
        const hasPub = Boolean(latestJobByBatch[b.batch_id]);
        if (affBatchesFilterMode === "unposted") return !hasPub;
        if (affBatchesFilterMode === "posted") return hasPub;
        if (affBatchesFilterMode === "variants") return Boolean(b.is_spun_variant || /^\[V\d+/i.test(b.title || ""));
        return true;
      });

      if (!filteredList.length) {
        box.innerHTML = `<div class="hint" style="padding:14px;text-align:center;">Không có gói thành phẩm nào khớp bộ lọc hiện tại (${list.length} gói tổng cộng).</div>`;
        return;
      }

      box.innerHTML = filteredList
        .map((b) => {
          const hasDone = b.done_scenes > 0 || Boolean(b.final_video);
          const isRunning = b.active_scenes > 0;
          const vModeTag = b.voice_mode === "tts_viet" ? "🎙 TTS Việt" : "🎬 Giọng Muse";
          const varBadge = b.is_spun_variant
            ? `<span style="padding:1px 6px;border-radius:999px;background:rgba(147,51,234,0.25);border:1px solid #c084fc;color:#e9d5ff;font-size:10px;font-weight:800;margin-right:5px;">🧬 0 Lượt Muse</span>`
            : "";
          const pubJob = latestJobByBatch[b.batch_id];
          let ttStatusHtml = "";
          if (pubJob) {
            const stMap = {
              dispatched: "⏳ Đang mở TikTok Studio...",
              uploading_video: "📤 Đang bơm MP4 lên TikTok...",
              filling_caption: "✍️ Đang điền Caption & Nhãn AI...",
              ready_for_user: "✅ Đã điền sẵn trên Chrome — Chờ bấm Đăng",
              posted: "🎉 Đã Đăng TikTok thành công",
              draft_saved: "📱 Đã Lưu Nháp TikTok",
              queued_next: "🕒 Chờ tới lượt đăng...",
              error: "⚠️ " + (pubJob.status_detail || "Cần kiểm tra tab TikTok"),
            };
            const col = pubJob.status === "error" ? "#fca5a5" : pubJob.status === "posted" || pubJob.status === "ready_for_user" ? "#6ee7b7" : "#fde68a";
            ttStatusHtml = ` · <span style="color:${col};font-weight:800;">${escHtml(stMap[pubJob.status] || pubJob.status)}</span>`;
          }

          const stBadge = b.final_video
            ? `<span style="color:#4ade80;font-weight:800;">✅ Đủ Gói 3 File (${Math.round(b.final_duration || 0)}s · ${vModeTag})</span>${ttStatusHtml}`
            : isRunning
              ? `<span style="color:#38bdf8;font-weight:700;">⏳ Đang quay ${b.done_scenes}/${b.total_scenes} cảnh... (Đã có sẵn Ảnh Bìa &amp; Caption)</span>`
              : hasDone
                ? `<span style="color:#fbbf24;font-weight:700;">⚡ Xong ${b.done_scenes}/${b.total_scenes} cảnh (Sẵn sàng xuất Gói 3 File)</span>`
                : `<span style="color:#94a3b8;">0/${b.total_scenes} cảnh</span>`;

          return `
            <div class="hhd-sc-batch-row" data-bid="${escHtml(b.batch_id)}">
              <div style="flex:1;min-width:200px;">
                <strong style="color:#f8fafc;">${varBadge}${escHtml(b.title)}</strong>
                <div style="font-size:11px;margin-top:2px;">${stBadge}</div>
              </div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
                ${
                  b.final_video
                    ? `<button type="button" class="hhd-tt-pub-btn sc-b-tiktok" title="Đẩy thẳng Video + Ảnh bìa + Caption + Hashtag lên TikTok Studio trên trình duyệt Chrome thật của anh">
                         🚀 Đăng TikTok
                       </button>
                       <button type="button" class="hhd-rich-mini-btn sc-b-mplat" style="background:rgba(14,165,233,0.18);border-color:#38bdf8;color:#bae6fd;font-weight:800;" title="Đăng 1-Click lên Shopee Video, Facebook Reels hoặc YouTube Shorts">
                         📲 Đa Sàn
                       </button>`
                    : ""
                }
                ${
                  hasDone && !b.is_spun_variant
                    ? `<button type="button" class="hhd-sc-spin-btn sc-b-spin" title="Nhân bản siêu tốc 3–5 Video khác Hook, lời thoại, giọng đọc & nhạc nền từ các cảnh đã quay (Tốn 0 lượt Muse!)">
                         🧬 Đẻ 3 Biến Thể
                       </button>`
                    : ""
                }
                <button type="button" class="hhd-rich-mini-btn sc-b-remix" ${!hasDone ? "disabled" : ""} style="background:rgba(245,158,11,0.18);border-color:#fbbf24;color:#fde68a;font-weight:800;" title="Xuất lại 01_Video_Hoan_Chinh.mp4 theo cấu hình Giọng + Phụ đề + Nhạc nền mới">
                  🎵 ${b.final_video ? "Đổi Giọng/Nhạc" : "Xuất Gói Ngay"}
                </button>
                ${
                  b.final_video
                    ? `<button type="button" class="hhd-rich-mini-btn sc-b-play" style="color:#4ade80;border-color:rgba(74,222,128,0.45);">▶ Video</button>`
                    : ""
                }
                ${
                  b.thumbnail_file
                    ? `<button type="button" class="hhd-rich-mini-btn sc-b-thumb" style="color:#f9a8d4;border-color:rgba(244,114,182,0.45);">🖼 Bìa</button>`
                    : ""
                }
                ${b.caption ? `<button type="button" class="hhd-rich-mini-btn sc-b-cap" style="color:#7dd3fc;">📋 Caption</button>` : ""}
                ${b.output_dir ? `<button type="button" class="hhd-rich-mini-btn sc-b-dir" title="Mở Folder chứa trọn gói 3 file">📂</button>` : ""}
                <button type="button" class="hhd-rich-mini-btn sc-b-del" style="color:#fca5a5;border-color:rgba(239,68,68,0.38);" title="Xóa gói này khỏi danh sách">🗑</button>
              </div>
            </div>
          `;
        })
        .join("");

      box.querySelectorAll(".hhd-sc-batch-row").forEach((row) => {
        const bid = row.dataset.bid;
        const bObj = list.find((x) => x.batch_id === bid);
        if (!bObj) return;

        const btnTiktok = row.querySelector(".sc-b-tiktok");
        if (btnTiktok) btnTiktok.onclick = () => openTikTokPublishModal([bObj]);

        const btnMplat = row.querySelector(".sc-b-mplat");
        if (btnMplat) btnMplat.onclick = () => openAffMultiPlatformModal(bObj);

        const btnSpin = row.querySelector(".sc-b-spin");
        if (btnSpin) btnSpin.onclick = () => openAffSpinVariantsModal(bObj);

        const btnRemix = row.querySelector(".sc-b-remix");
        if (btnRemix) btnRemix.onclick = () => openAffRemixStudioModal(bObj);

        const btnPlay = row.querySelector(".sc-b-play");
        if (btnPlay && bObj.final_video) {
          btnPlay.onclick = () => openAffMediaPreviewModal(bObj.final_video, bObj.title, false);
        }

        const btnThumb = row.querySelector(".sc-b-thumb");
        if (btnThumb && bObj.thumbnail_file) {
          btnThumb.onclick = () => openAffMediaPreviewModal(bObj.thumbnail_file, bObj.title, true);
        }

        const btnCap = row.querySelector(".sc-b-cap");
        if (btnCap && bObj.caption) {
          btnCap.onclick = async () => {
            try {
              await navigator.clipboard.writeText(bObj.caption);
              showToast("✅ Đã Copy trọn bộ Caption + Hashtag + Link Affiliate (03_Caption)!");
            } catch (_) {}
          };
        }

        const btnDir = row.querySelector(".sc-b-dir");
        if (btnDir) {
          btnDir.onclick = async () => {
            try {
              await apiJson("/api/hhd/shop/open-output-folder", "POST", {
                path: bObj.final_video || bObj.thumbnail_file || bObj.output_dir,
              });
            } catch (_) {}
          };
        }

        const btnDel = row.querySelector(".sc-b-del");
        if (btnDel) {
          btnDel.onclick = (ev) => {
            if (ev) ev.stopPropagation();
            openAffDeleteBatchModal(bObj);
          };
        }
      });
    } catch (_) {}
  }

  function bindShopCrawlerEvents() {
    window.addEventListener("focus", () => {
      const vc = $id("view-hhd-shop-crawler");
      if (vc && !vc.classList.contains("hidden")) {
        importBookmarkletFromClipboard(true);
        refreshShopSessionStatus();
      }
    });

    const btnInstallExt = $id("hhd-sc-install-ext");
    if (btnInstallExt) {
      btnInstallExt.onclick = async () => {
        try {
          const r = await apiJson("/api/hhd/shop/open-ext-folder", "POST", {});
          try {
            await navigator.clipboard.writeText(r.ext_dir);
          } catch (_) {}
          showChromeExtInstallModal(r.ext_dir);
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    const chkAutoClose = $id("hhd-sc-auto-close-tab");
    if (chkAutoClose) {
      chkAutoClose.onchange = async () => {
        try {
          await apiJson("/api/hhd/shop/settings", "POST", { auto_close_tabs: Boolean(chkAutoClose.checked) });
        } catch (_) {}
      };
    }

    const bm = $id("hhd-sc-bookmarklet");
    if (bm) {
      const bmHref = buildUniversalShopBookmarkletHref();
      bm.href = bmHref;
      bm.onclick = async (e) => {
        e.preventDefault();
        try {
          await navigator.clipboard.writeText(bmHref);
          showToast("✅ Đã Copy mã Dấu trang Hút SP! Dán vào ô URL khi Thêm trang dấu trang trên Chrome.");
        } catch (_) {}
      };
    }

    const btnLoginSp = $id("hhd-sc-login-shopee");
    if (btnLoginSp) {
      btnLoginSp.onclick = async () => {
        try {
          const r = await apiJson("/api/hhd/shop/open-browser", "POST", { platform: "shopee" });
          startLiveShopCapturePolling();
          showToast(r.message);
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    const btnLoginTk = $id("hhd-sc-login-tiktok");
    if (btnLoginTk) {
      btnLoginTk.onclick = async () => {
        try {
          const r = await apiJson("/api/hhd/shop/open-browser", "POST", { platform: "tiktok" });
          startLiveShopCapturePolling();
          showToast(r.message);
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    // [Ưu tiên 1] Bộ chọn POV vs KOL + Ngân hàng KOL / Tải ảnh mặt KOL riêng
    const seg = $id("hhd-sc-host-seg");
    if (seg) {
      seg.querySelectorAll("button").forEach((b) => {
        b.onclick = () => {
          seg.querySelectorAll("button").forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
          shopCrawlerState.hostMode = b.dataset.val || "pov";
          populateAffKolBankSelect();
        };
      });
    }

    const kolBankSel = $id("hhd-sc-kol-bank");
    if (kolBankSel) {
      kolBankSel.onchange = () => renderAffKolPreview();
    }

    const kolFileInp = $id("hhd-sc-kol-file");
    if (kolFileInp) {
      kolFileInp.onchange = async () => {
        const f = kolFileInp.files && kolFileInp.files[0];
        if (!f) return;
        const b64 = await new Promise((res) => {
          const rd = new FileReader();
          rd.onload = () => res(String(rd.result || ""));
          rd.readAsDataURL(f);
        });
        if (b64) {
          shopCrawlerState.kolCustomB64 = b64;
          shopCrawlerState.kolCustomName = f.name.replace(/\.[^.]+$/, "");
          populateAffKolBankSelect();
          if ($id("hhd-sc-kol-bank")) $id("hhd-sc-kol-bank").value = "__custom__";
          renderAffKolPreview();
          showToast("💃 Đã nạp ảnh mẫu KOL cố định khuôn mặt thành công!");
        }
        kolFileInp.value = "";
      };
    }

    const kolClearBtn = $id("hhd-sc-kol-clear");
    if (kolClearBtn) {
      kolClearBtn.onclick = () => {
        shopCrawlerState.kolCustomB64 = "";
        shopCrawlerState.kolCustomName = "";
        if ($id("hhd-sc-kol-bank")) $id("hhd-sc-kol-bank").value = "";
        populateAffKolBankSelect();
      };
    }

    // [Ưu tiên 3 & 4] Ẩn/hiện chọn giọng TTS Việt, nghe thử giọng 1-Click, kiểu phụ đề & nhãn giỏ hàng
    const voiceModeSel = $id("hhd-sc-voice-mode");
    if (voiceModeSel) {
      const syncVm = () => {
        const w = $id("hhd-sc-tts-wrap");
        if (w) w.classList.toggle("hidden", voiceModeSel.value !== "tts_viet");
        if (voiceModeSel.value !== "tts_viet") stopTtsVoicePreview();
      };
      voiceModeSel.onchange = syncVm;
      syncVm();
    }

    const ttsVoiceSel = $id("hhd-sc-tts-voice");
    if (ttsVoiceSel) {
      ttsVoiceSel.onchange = () => {
        stopTtsVoicePreview();
        if ($id("hhd-sc-tts-auto-preview")?.checked) {
          playAffVoicePreview("", $id("hhd-sc-tts-preview-btn"), $id("hhd-sc-tts-player"), "", 0, "🔊 Nghe Thử Giọng");
        }
      };
    }
    const ttsSpeedSel = $id("hhd-sc-tts-speed");
    if (ttsSpeedSel) {
      ttsSpeedSel.onchange = () => stopTtsVoicePreview();
    }

    const btnTtsPreview = $id("hhd-sc-tts-preview-btn");
    if (btnTtsPreview) {
      btnTtsPreview.onclick = () =>
        playAffVoicePreview("", btnTtsPreview, $id("hhd-sc-tts-player"), "", 0, "🔊 Nghe Thử Giọng");
    }

    const burnSubsChk = $id("hhd-sc-burn-subs");
    if (burnSubsChk) {
      burnSubsChk.onchange = () => {
        const w = $id("hhd-sc-sub-wrap");
        if (w) w.classList.toggle("hidden", !burnSubsChk.checked);
      };
    }

    const cartCtaChk = $id("hhd-sc-cart-cta");
    if (cartCtaChk) {
      cartCtaChk.onchange = () => {
        const w = $id("hhd-sc-cta-wrap");
        if (w) w.classList.toggle("hidden", !cartCtaChk.checked);
      };
    }

    // Khi chọn Công thức 6 (Săn Deal Flash Sale), tự gợi ý đổi sang Nhạc Săn Sale nếu đang ở mặc định
    const formulaSel = $id("hhd-sc-formula");
    if (formulaSel) {
      formulaSel.onchange = () => {
        const bgmS = $id("hhd-sc-bgm-select");
        if (formulaSel.value === "flash_sale" && bgmS && bgmS.value === "preset_upbeat_pop") {
          bgmS.value = "preset_flash_sale";
        }
      };
    }

    const executeScrapeUrlsNow = async () => {
      const btnScrape = $id("hhd-sc-btn-scrape");
      const raw = ($id("hhd-sc-urls")?.value || "").trim();
      if (!raw || !btnScrape) return;
      const origTxt = btnScrape.textContent;
      try {
        btnScrape.disabled = true;
        btnScrape.textContent = "⏳ Đang đọc & tự động hút ảnh từ Chrome...";
        startLiveShopCapturePolling();
        const autoOpen = Boolean($id("hhd-sc-auto-open-tab")?.checked ?? true);
        const autoClose = Boolean($id("hhd-sc-auto-close-tab")?.checked ?? false);
        const r = await apiJson("/api/hhd/shop/scrape", "POST", {
          urls: raw,
          auto_open_browser: autoOpen,
          auto_close_tabs: autoClose,
        });
        const fetched = r.items || [];
        shopCrawlerState.items = [...fetched, ...shopCrawlerState.items].slice(0, 15);
        renderScrapedProductCards();
        refreshShopSessionStatus();
        const withImgs = fetched.filter((x) => (x.images || []).length > 0).length;
        if (withImgs === fetched.length) {
          showToast(`✅ Đã đọc đủ ảnh & thông tin cho ${fetched.length} sản phẩm!`);
        } else {
          showToast(
            `🌐 Đã mở Tab trên Chrome đang mở sẵn — Ảnh gốc Full-HD đang tự động bắn về HHD Muse!`
          );
        }
      } catch (e) {
        showToast(e.message, true);
      } finally {
        btnScrape.disabled = false;
        btnScrape.textContent = origTxt;
      }
    };

    const btnScrape = $id("hhd-sc-btn-scrape");
    if (btnScrape) {
      btnScrape.onclick = async () => {
        const raw = ($id("hhd-sc-urls")?.value || "").trim();
        if (!raw) return showToast("Hãy dán ít nhất 1 link sản phẩm Shopee hoặc TikTok Shop!", true);
        try {
          const st = await apiJson("/api/hhd/shop/session-status");
          if (!st.ext_connected && Boolean($id("hhd-sc-auto-open-tab")?.checked ?? true)) {
            await apiJson("/api/hhd/shop/open-ext-folder", "POST", {});
            try { await navigator.clipboard.writeText(st.ext_dir); } catch (_) {}
            showChromeExtInstallModal(st.ext_dir, executeScrapeUrlsNow, executeScrapeUrlsNow);
            return;
          }
        } catch (_) {}
        await executeScrapeUrlsNow();
      };
    }

    const btnScanOpen = $id("hhd-sc-btn-scan-open");
    if (btnScanOpen) {
      btnScanOpen.onclick = async () => {
        startLiveShopCapturePolling();
        try {
          const st = await apiJson("/api/hhd/shop/session-status");
          if (!st.ext_connected) {
            await apiJson("/api/hhd/shop/open-ext-folder", "POST", {});
            try { await navigator.clipboard.writeText(st.ext_dir); } catch (_) {}
            showChromeExtInstallModal(st.ext_dir, async () => {
              await apiJson("/api/hhd/shop/request-scan-open-tabs", "POST", {});
            });
            return;
          }
          const r = await apiJson("/api/hhd/shop/request-scan-open-tabs", "POST", {});
          showToast(r.message);
        } catch (e) {
          showToast(e.message, true);
        }
      };
    }

    const btnManual = $id("hhd-sc-btn-manual");
    if (btnManual) {
      btnManual.onclick = () => {
        shopCrawlerState.items.unshift({
          id: `sp_${Date.now().toString(36)}`,
          platform: "shopee",
          input_url: "",
          final_url: "",
          title: "Sản phẩm nhập tay mới",
          price: "",
          description: "",
          images: [],
          selected_images: [],
          is_crossborder: false,
          clean_crossborder: false,
          aff_link: "",
          needs_verify: false,
          verify_message: "Bấm [＋ Ảnh máy] bên dưới để chọn ảnh sản phẩm từ máy tính.",
        });
        renderScrapedProductCards();
      };
    }

    [$id("hhd-sc-paste-bm"), $id("hhd-sc-btn-paste-clip")].forEach((b) => {
      if (b) b.onclick = () => importBookmarkletFromClipboard(false);
    });

    const btnClear = $id("hhd-sc-btn-clear");
    if (btnClear) {
      btnClear.onclick = () => {
        if (!shopCrawlerState.items.length) return;
        shopCrawlerState.items = [];
        if ($id("hhd-sc-captions-result")) $id("hhd-sc-captions-result").classList.add("hidden");
        renderScrapedProductCards();
      };
    }

    const toggleBridgeFn = () => {
      const box = $id("hhd-sc-bridge-box");
      const body = $id("hhd-sc-bridge-body");
      if (!box || !body) return;
      box.dataset.userToggled = "1";
      setBridgeCollapsedState(!body.classList.contains("hidden"));
    };
    if ($id("hhd-sc-bridge-head")) $id("hhd-sc-bridge-head").onclick = toggleBridgeFn;
    if ($id("hhd-sc-bridge-mini")) $id("hhd-sc-bridge-mini").onclick = toggleBridgeFn;

    document.querySelectorAll(".hhd-sc-cta-preset").forEach((btn) => {
      btn.onclick = () => {
        const inp = $id("hhd-sc-cta-text");
        if (inp && btn.dataset.cta) {
          inp.value = btn.dataset.cta;
          showToast("✅ Đã áp dụng mẫu Tem Chốt Đơn Giỏ Hàng!");
        }
      };
    });

    const btnExpBatches = $id("hhd-sc-expand-batches");
    if (btnExpBatches) {
      btnExpBatches.onclick = () => {
        const bp = $id("hhd-sc-batches-panel");
        if (!bp) return;
        const expanded = bp.classList.toggle("is-expanded");
        btnExpBatches.textContent = expanded ? "⬌ Thu gọn" : "⬍ Bung rộng";
      };
    }

    const searchBatchesInp = $id("hhd-sc-batches-search");
    if (searchBatchesInp) {
      searchBatchesInp.oninput = () => {
        affBatchesSearchQuery = searchBatchesInp.value || "";
        loadAndRenderAffBatches();
      };
    }

    const fltWrap = $id("hhd-sc-batches-filters");
    if (fltWrap) {
      fltWrap.querySelectorAll("button[data-flt]").forEach((fb) => {
        fb.onclick = () => {
          affBatchesFilterMode = fb.dataset.flt || "all";
          fltWrap.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === fb));
          loadAndRenderAffBatches();
        };
      });
    }

    populateAffKolBankSelect();
    loadAffBgmTracks();
    loadAndRenderAffBatches();

    const volInp = $id("hhd-sc-bgm-vol");
    if (volInp) {
      volInp.oninput = () => {
        const lbl = $id("hhd-sc-bgm-vol-lbl");
        if (lbl) lbl.textContent = `${volInp.value}%`;
        if (bgmPreviewAudio) bgmPreviewAudio.volume = Math.min(1, Number(volInp.value) / 50);
      };
    }

    const bgmSel = $id("hhd-sc-bgm-select");
    if (bgmSel) {
      bgmSel.onchange = () => stopBgmPreview();
    }

    const btnBgmPrev = $id("hhd-sc-bgm-preview-btn");
    if (btnBgmPrev) {
      btnBgmPrev.onclick = () => {
        if (bgmPreviewAudio) {
          stopBgmPreview();
          return;
        }
        const bid = $id("hhd-sc-bgm-select")?.value || "preset_upbeat_pop";
        if (bid === "none") return showToast("Đang chọn Không gắn nhạc nền!", true);
        bgmPreviewAudio = new Audio(`/api/hhd/shop/bgm/stream?id=${encodeURIComponent(bid)}&t=${Date.now()}`);
        bgmPreviewAudio.loop = true;
        bgmPreviewAudio.volume = Math.min(1, Number($id("hhd-sc-bgm-vol")?.value || 18) / 50);
        bgmPreviewAudio.play().then(() => {
          btnBgmPrev.textContent = "⏹ Dừng nghe";
        }).catch((e) => {
          bgmPreviewAudio = null;
          showToast("Không phát được nhạc mẫu: " + e.message, true);
        });
      };
    }

    const bgmUploadInp = $id("hhd-sc-bgm-upload-inp");
    if (bgmUploadInp) {
      bgmUploadInp.onchange = async () => {
        const f = bgmUploadInp.files && bgmUploadInp.files[0];
        if (!f) return;
        try {
          showToast("⏳ Đang tách & chuẩn hóa file nhạc vào Kho Nhạc Nền...");
          const fd = new FormData();
          fd.append("file", f);
          const resp = await fetch("/api/hhd/shop/bgm/upload", { method: "POST", body: fd });
          const d = await resp.json();
          if (!resp.ok) throw new Error(d.detail || "Lỗi tải nhạc");
          await loadAffBgmTracks(d.selected_id);
          showToast("🎵 Đã thêm nhạc riêng vào Kho Nhạc Nền thành công!");
        } catch (e) {
          showToast(e.message, true);
        } finally {
          bgmUploadInp.value = "";
        }
      };
    }

    const btnBgmTiktok = $id("hhd-sc-bgm-tiktok-btn");
    if (btnBgmTiktok) {
      btnBgmTiktok.onclick = async () => {
        const u = prompt("Dán link video TikTok / YouTube Shorts có bản nhạc anh muốn hút làm nhạc nền:");
        if (!u || !u.trim()) return;
        const orig = btnBgmTiktok.textContent;
        try {
          btnBgmTiktok.disabled = true;
          btnBgmTiktok.textContent = "⏳...";
          const d = await apiJson("/api/hhd/shop/bgm/extract-url", "POST", { url: u.trim() });
          await loadAffBgmTracks(d.selected_id);
          showToast("🎵 Đã hút nhạc Trend vào Kho Nhạc Nền thành công!");
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnBgmTiktok.disabled = false;
          btnBgmTiktok.textContent = orig;
        }
      };
    }

    const btnToggleBatches = $id("hhd-sc-toggle-batches-btn");
    if (btnToggleBatches) {
      btnToggleBatches.onclick = () => {
        const bp = $id("hhd-sc-batches-panel");
        if (!bp) return;
        bp.classList.toggle("hidden");
        if (!bp.classList.contains("hidden")) loadAndRenderAffBatches();
      };
    }

    const btnRefBatches = $id("hhd-sc-refresh-batches");
    if (btnRefBatches) {
      btnRefBatches.onclick = () => loadAndRenderAffBatches();
    }

    const btnDelAllBatches = $id("hhd-sc-delete-all-batches");
    if (btnDelAllBatches) {
      btnDelAllBatches.onclick = async () => {
        if (!cachedAffBatchesList.length) await loadAndRenderAffBatches();
        if (!cachedAffBatchesList.length) {
          showToast("Chưa có gói thành phẩm nào để xóa.");
          return;
        }
        const ids = cachedAffBatchesList.map((b) => b.batch_id).filter(Boolean);
        openAffDeleteBatchModal({}, true, ids);
      };
    }

    const btnBulkTiktok = $id("hhd-sc-bulk-tiktok-btn");
    if (btnBulkTiktok) {
      btnBulkTiktok.onclick = async () => {
        if (!cachedAffBatchesList.length) await loadAndRenderAffBatches();
        openTikTokPublishModal(cachedAffBatchesList);
      };
    }

    const btnRunMuse = $id("hhd-sc-run-muse");
    if (btnRunMuse) {
      btnRunMuse.onclick = async () => {
        if (!shopCrawlerState.items.length) {
          return showToast("Chưa có sản phẩm nào trong danh sách! Hãy đọc link hoặc nhập sản phẩm trước.", true);
        }
        const missingImgs = shopCrawlerState.items.filter((x) => !(x.selected_images || x.images || []).length);
        if (missingImgs.length > 0) {
          return showToast(
            `Còn ${missingImgs.length} sản phẩm chưa có ảnh! Hãy chờ ảnh đồng bộ từ tab Chrome hoặc bấm [＋ Ảnh máy].`,
            true
          );
        }
        stopBgmPreview();
        stopTtsVoicePreview();
        try {
          btnRunMuse.disabled = true;
          btnRunMuse.textContent = "⏳ AI Vision đang đọc ảnh viết lời thoại riêng cho từng sản phẩm & khởi chạy Muse...";
          const res = await apiJson("/api/hhd/shop/batch-muse-create", "POST", {
            products: shopCrawlerState.items,
            formula: $id("hhd-sc-formula")?.value || "review",
            host_mode: shopCrawlerState.hostMode || "pov",
            kol_ref: getSelectedAffKolPayload(),
            accent: $id("hhd-sc-accent")?.value || "south",
            target_audience: $id("hhd-sc-audience")?.value || "auto",
            policy_safe: Boolean($id("hhd-sc-policy-safe")?.checked ?? true),
            auto_voice_match: Boolean($id("hhd-sc-auto-voice-match")?.checked ?? true),
            voice_mode: $id("hhd-sc-voice-mode")?.value || "tts_viet",
            tts_voice: $id("hhd-sc-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural",
            tts_speed: Number($id("hhd-sc-tts-speed")?.value || 1.05),
            scene_count: Number($id("hhd-sc-scenes")?.value || 4),
            ratio: $id("hhd-sc-ratio")?.value || "9:16",
            no_price: Boolean($id("hhd-sc-no-price")?.checked ?? true),
            chain_mode: Boolean($id("hhd-sc-chain")?.checked),
            clean_crossborder: Boolean($id("hhd-sc-clean-cb")?.checked ?? true),
            bgm_id: $id("hhd-sc-bgm-select")?.value || "preset_upbeat_pop",
            bgm_volume: Number($id("hhd-sc-bgm-vol")?.value || 18) / 100.0,
            auto_ducking: Boolean($id("hhd-sc-bgm-duck")?.checked ?? true),
            burn_subs: Boolean($id("hhd-sc-burn-subs")?.checked ?? true),
            sub_preset: $id("hhd-sc-sub-preset")?.value || "tiktok_gold",
            cart_cta_enabled: Boolean($id("hhd-sc-cart-cta")?.checked ?? true),
            cta_banner: $id("hhd-sc-cta-text")?.value || "🛒 Bấm ngay Giỏ Hàng góc trái săn ưu đãi hôm nay!",
            auto_merge: Boolean($id("hhd-sc-auto-merge")?.checked ?? true),
          });
          if (Array.isArray(res.results)) {
            res.results.forEach((rItem, rIdx) => {
              if (shopCrawlerState.items[rIdx] && rItem.title && isJunkClientTitle(shopCrawlerState.items[rIdx].title)) {
                shopCrawlerState.items[rIdx].title = rItem.title;
              }
            });
          }
          const bp = $id("hhd-sc-batches-panel");
          if (bp) bp.classList.remove("hidden");
          loadAndRenderAffBatches();
          triggerNativeRefresh();
          const capBox = $id("hhd-sc-captions-result");
          if (capBox && res.results) {
            capBox.classList.remove("hidden");
            capBox.innerHTML = `
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;flex-wrap:wrap;gap:6px;">
                <strong style="color:#6ee7b7;font-size:12.5px;">🎉 Đã khởi chạy ${res.total_tasks} cảnh Muse &amp; tạo sẵn 02_Ảnh_Bìa + 03_Caption cho ${res.products_count} sản phẩm!</strong>
                <button type="button" class="hhd-rich-mini-btn" id="hhd-sc-jump-queue">▶ Xem Tiến Độ Quay Trên Hàng Đợi</button>
              </div>
              <div style="max-height:110px;overflow-y:auto;display:grid;gap:6px;font-size:11.5px;">
                ${res.results
                  .map(
                    (r, i) => `
                  <div style="padding:6px 8px;background:rgba(9,14,23,0.8);border-radius:6px;">
                    <strong style="color:#fbbf24;">SP ${i + 1}: ${escHtml(r.title)} (${r.scenes} cảnh · Đã xuất Ảnh bìa &amp; Caption)</strong>
                    <div style="color:#e2e8f0;margin-top:2px;">${escHtml(r.caption)}</div>
                  </div>`
                  )
                  .join("")}
              </div>`;
            const jBtn = $id("hhd-sc-jump-queue");
            if (jBtn) {
              jBtn.onclick = () => {
                const navV = document.querySelector('.nav[data-view="video"]');
                if (navV) navV.click();
              };
            }
          }
          showToast(`🚀 Đã đẩy ${res.total_tasks} cảnh vào Muse! Khi quay xong sẽ tự xuất 01_Video_Hoan_Chinh.mp4 kèm TTS + Phụ đề + Nhạc nền!`);
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnRunMuse.disabled = false;
          renderScrapedProductCards();
        }
      };
    }

    const btnPushAz = $id("hhd-sc-push-aff-az");
    if (btnPushAz) {
      btnPushAz.onclick = async () => {
        if (!shopCrawlerState.items.length) {
          return showToast("Chưa có sản phẩm nào để chuyển sang Xưởng Cũ!", true);
        }
        const orig = btnPushAz.textContent;
        try {
          btnPushAz.disabled = true;
          btnPushAz.textContent = "⏳ Đang nạp ảnh...";
          const r = await apiJson("/api/hhd/shop/push-to-aff-studio", "POST", {
            products: shopCrawlerState.items,
            auto_start: false,
          });
          showToast(`🛠 Đã nạp ${r.created_count} sản phẩm sang Trình dựng thủ công cũ!`);
          switchUnifiedAffiliateMode("shopee");
          setTimeout(() => {
            try { window.dispatchEvent(new Event("focus")); } catch (_) {}
          }, 150);
        } catch (e) {
          showToast(e.message, true);
        } finally {
          btnPushAz.disabled = false;
          btnPushAz.textContent = orig;
        }
      };
    }
  }

  function installStandaloneAffiliateSidebarTab() {
    if (window.__hhdAffSidebarInstalled) return;
    window.__hhdAffSidebarInstalled = true;

    const oldDup = $id("btn-nav-kol-affiliate");
    if (oldDup) oldDup.remove();

    const btnUnified = $id("btn-nav-unified-aff") || document.querySelector('.nav[data-view="aff"]');
    const btnPwNav = document.querySelector('.nav[data-view="prompt-writer"]');
    if (!btnUnified) return;

    bindShopCrawlerEvents();

    btnUnified.addEventListener(
      "click",
      (e) => {
        setTimeout(ensureAffHubBars, 30);
        if (btnUnified.dataset.bypassRedirect === "1") return;
        const mode = getSavedAffSubmode();
        if (mode === "crawler" || mode === "kol") {
          e.preventDefault();
          e.stopPropagation();
          switchUnifiedAffiliateMode(mode);
        } else {
          isAffiliateStandaloneOpen = false;
          const vc = $id("view-hhd-shop-crawler");
          if (vc) vc.classList.add("hidden");
          setTimeout(() => {
            const crumb = $id("crumb");
            if (crumb) crumb.textContent = "VIDEO AFFILIATE · XƯỞNG DỰNG A→Z";
          }, 20);
        }
      },
      true
    );

    document.querySelectorAll("aside.sidebar .nav[data-view]").forEach((navBtn) => {
      if (navBtn === btnUnified) return;
      navBtn.addEventListener("click", (ev) => {
        if (isAffiliateStandaloneOpen && navBtn.dataset.view === "prompt-writer" && !ev.isTrusted) {
          return;
        }
        isAffiliateStandaloneOpen = false;
        btnUnified.classList.remove("active");
        const vc = $id("view-hhd-shop-crawler");
        if (vc) vc.classList.add("hidden");
        if (navBtn.dataset.view === "prompt-writer") {
          setTimeout(() => {
            syncPromptWriterHeaderForMode(false);
            const affPane = $id("pw-pane-affiliate");
            if (affPane && !affPane.classList.contains("hidden")) {
              const scriptTab = document.querySelector('#pw-mode-tabs .film-tab[data-tab="script"]');
              if (scriptTab) scriptTab.click();
            }
          }, 20);
        }
      });
    });

    document.addEventListener("click", (e) => {
      if (!isAffiliateStandaloneOpen) return;
      if (e.target.closest("#pw-goto-config") || e.target.closest("#pw-pane-affiliate .pw-quick-add-key")) {
        isAffiliateStandaloneOpen = false;
        btnUnified.classList.remove("active");
        if (btnPwNav) btnPwNav.classList.add("active");
        syncPromptWriterHeaderForMode(false);
      }
    });

    setTimeout(() => {
      ensureAffHubBars();
      if (!isAffiliateStandaloneOpen) syncPromptWriterHeaderForMode(false);
    }, 500);
  }

  // ===========================================================================
  // 8. AI PROMPT DOCTOR & CONSISTENCY REWRITER (SỬA PROMPT ĐẢM BẢO NỘI DUNG & ĐỒNG NHẤT)
  // ===========================================================================

  function installPromptConsistencyRewriter() {
    if (window.__hhdPromptRewriterInstalled) return;
    window.__hhdPromptRewriterInstalled = true;

    const prwState = {
      lastClickedTaskId: "",
      activeTaskId: "",
      activeTaskSeq: 0,
      originalTaskPrompt: "",
      composerUndoMap: {},
    };

    // Ghi nhận chính xác Task ID vừa bấm trên bảng hàng đợi / Single Chat / Set trước khi mở #edit-dialog
    document.addEventListener(
      "click",
      (ev) => {
        const el = ev.target && ev.target.closest ? ev.target.closest("[data-id],[data-task-id],tr") : null;
        if (!el) return;
        let tid = el.dataset?.id || el.dataset?.taskId || "";
        if (!tid && el.tagName === "TR") {
          const btn = el.querySelector("button[data-id],input.row-check[data-id],[data-task-id]");
          tid = btn?.dataset?.id || btn?.dataset?.taskId || "";
        }
        if (tid && typeof window.state === "object" && Array.isArray(window.state?.tasks)) {
          if (window.state.tasks.some((t) => t.id === tid)) {
            prwState.lastClickedTaskId = tid;
          }
        }
      },
      true
    );

    // -------------------------------------------------------------------------
    // A. TÍCH HỢP NGAY TRONG HỘP THOẠI "CHI TIẾT TASK" (#edit-dialog)
    // -------------------------------------------------------------------------
    function ensureEditDialogRewriterUi() {
      const dlg = $id("edit-dialog");
      const ta = $id("edit-prompt");
      if (!dlg || !ta || $id("hhd-edit-prw-box")) return;

      const box = document.createElement("div");
      box.id = "hhd-edit-prw-box";
      box.className = "hhd-prw-box";
      box.innerHTML = `
        <div class="hhd-prw-head">
          <span class="hhd-prw-title">✨ AI Sửa Lại Prompt (Giữ Nội Dung &amp; Đồng Nhất)</span>
          <span class="hhd-prw-ctx-badge" id="hhd-edit-prw-badge">🔒 Bảo toàn nhân vật &amp; lời thoại</span>
        </div>

        <div class="hhd-prw-controls">
          <select id="hhd-edit-prw-mode" title="Chọn mục tiêu để AI viết lại Prompt">
            <option value="policy_safe">🛡 Né Kiểm Duyệt &amp; Làm Mượt (Giữ 100% Nội Dung)</option>
            <option value="cinematic_sync">🎬 Tối Ưu Điện Ảnh &amp; Đồng Nhất Cảnh Trước/Sau</option>
            <option value="concise_antihang">⚡ Tinh Gọn Chống Treo / Tránh Muse Hỏi Lại</option>
            <option value="camera_variation">🔄 Làm Mới Góc Máy (Giữ Nguyên Nội Dung &amp; Thoại)</option>
          </select>
          <button type="button" class="hhd-prw-btn-run" id="hhd-edit-prw-run">✨ AI Sửa Prompt</button>
          <button type="button" class="hhd-prw-btn-undo hidden" id="hhd-edit-prw-undo" title="Khôi phục lại nguyên văn Prompt ban đầu trước khi sửa">↩ Hoàn tác gốc</button>
        </div>

        <input type="text" id="hhd-edit-prw-custom" class="hhd-prw-custom-inp"
          placeholder="✍️ Yêu cầu thêm (tùy chọn): VD đổi sang góc cận cảnh, làm dịu cảm xúc, thêm ánh nắng ấm...">

        <div class="hhd-prw-options-row">
          <div style="display:flex;gap:14px;flex-wrap:wrap;align-items:center;">
            <label class="hhd-prw-chk" title="Giữ nguyên 100% từng chữ lời thoại nằm trong dấu ngoặc kép">
              <input type="checkbox" id="hhd-edit-prw-lock-dlg" checked>
              <span>🔒 Khóa nguyên văn lời thoại</span>
            </label>
            <label class="hhd-prw-chk" title="Tự đọc Cảnh liền trước &amp; Cảnh liền sau trong cùng đợt để giữ đồng nhất trang phục, bối cảnh, ánh sáng">
              <input type="checkbox" id="hhd-edit-prw-neighbors" checked>
              <span>🔗 Đối chiếu cảnh trước/sau</span>
            </label>
          </div>
          <small style="color:#94a3b8;font-size:11px;">Tự bảo toàn khóa ảnh <code>Attachment #1</code></small>
        </div>

        <div id="hhd-edit-prw-status" class="hhd-prw-status hidden"></div>

        <div class="hhd-prw-task-actions">
          <button type="button" class="btn secondary" id="hhd-edit-prw-save" style="padding:5px 12px;font-size:12px;border-color:rgba(56,189,248,0.45);color:#7dd3fc;">
            💾 Lưu Prompt vào Task
          </button>
          <button type="button" class="btn primary" id="hhd-edit-prw-rerun" style="padding:5px 14px;font-size:12px;background:linear-gradient(135deg,#059669,#0284c7);color:#fff;font-weight:800;" title="Lưu Prompt đã sửa, mở khóa nếu task đang treo/lỗi và xếp hàng chạy lại cảnh này ngay lập tức">
            🚀 Lưu &amp; Chạy Lại Cảnh Này Ngay
          </button>
        </div>
      `;

      const labelWrap = ta.closest("label");
      if (labelWrap && labelWrap.parentNode) {
        labelWrap.parentNode.insertBefore(box, labelWrap);
      } else if (ta.parentNode) {
        ta.parentNode.insertBefore(box, ta);
      }

      const customInp = $id("hhd-edit-prw-custom");
      if (customInp) {
        customInp.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.stopPropagation();
            $id("hhd-edit-prw-run")?.click();
          }
        });
      }

      const undoBtn = $id("hhd-edit-prw-undo");
      if (undoBtn) {
        undoBtn.onclick = () => {
          if (!prwState.originalTaskPrompt) return;
          ta.value = prwState.originalTaskPrompt;
          ta.dispatchEvent(new Event("input", { bubbles: true }));
          undoBtn.classList.add("hidden");
          const stBox = $id("hhd-edit-prw-status");
          if (stBox) {
            stBox.textContent = "↩ Đã khôi phục nguyên văn Prompt ban đầu.";
            stBox.classList.remove("hidden");
          }
          showToast("↩ Đã khôi phục nguyên văn Prompt gốc!");
        };
      }

      const runBtn = $id("hhd-edit-prw-run");
      if (runBtn) {
        runBtn.onclick = async () => {
          const curPrompt = (ta.value || "").trim();
          if (!curPrompt) {
            return showToast("Ô Prompt đang trống, chưa có nội dung để AI sửa!", true);
          }
          if (!prwState.originalTaskPrompt) {
            prwState.originalTaskPrompt = curPrompt;
          }
          const origLbl = runBtn.textContent;
          const stBox = $id("hhd-edit-prw-status");
          try {
            runBtn.disabled = true;
            runBtn.textContent = "⏳ AI đang sửa & khóa đồng nhất...";
            if (stBox) {
              stBox.textContent = "⏳ Đang phân tích nhân vật, lời thoại & đối chiếu cảnh liền kề để viết lại...";
              stBox.classList.remove("hidden");
            }

            const res = await apiJson("/api/hhd/prompt-rewriter/rewrite-single", "POST", {
              task_id: prwState.activeTaskId,
              seq: prwState.activeTaskSeq,
              prompt: curPrompt,
              mode: $id("hhd-edit-prw-mode")?.value || "policy_safe",
              custom_instruction: ($id("hhd-edit-prw-custom")?.value || "").trim(),
              lock_dialogue: Boolean($id("hhd-edit-prw-lock-dlg")?.checked ?? true),
              use_neighbors: Boolean($id("hhd-edit-prw-neighbors")?.checked ?? true),
            });

            ta.value = res.rewritten_prompt || curPrompt;
            ta.dispatchEvent(new Event("input", { bubbles: true }));
            ta.classList.remove("hhd-prw-flash");
            void ta.offsetWidth;
            ta.classList.add("hhd-prw-flash");

            if (undoBtn && ta.value.trim() !== prwState.originalTaskPrompt.trim()) {
              undoBtn.classList.remove("hidden");
            }

            const guardList = Array.isArray(res.guard_notes) && res.guard_notes.length
              ? res.guard_notes.join(" · ")
              : "Giữ nguyên 100% cốt truyện & đồng nhất nhân vật";
            const nbInfo = res.used_neighbors > 0 ? ` · Đã khớp mạch với ${res.used_neighbors} cảnh liền kề` : "";
            if (stBox) {
              stBox.innerHTML = `✅ <b>AI đã viết lại xong!</b> (${escHtml(guardList)}${escHtml(nbInfo)}). Kiểm tra bên dưới rồi bấm <b>Lưu</b> hoặc <b>Lưu &amp; Chạy Lại Ngay</b>.`;
              stBox.classList.remove("hidden");
            }
            showToast("✨ AI đã sửa lại Prompt & khóa đồng nhất thành công!");
          } catch (e) {
            if (stBox) {
              stBox.textContent = "⚠️ " + e.message;
              stBox.classList.remove("hidden");
            }
            showToast(e.message, true);
          } finally {
            runBtn.disabled = false;
            runBtn.textContent = origLbl;
          }
        };
      }

      const applyTaskAction = async (rerunNow) => {
        const newPrompt = (ta.value || "").trim();
        if (!newPrompt) return showToast("Prompt không được để trống!", true);
        if (!prwState.activeTaskId && !prwState.activeTaskSeq) {
          return showToast("Không xác định được Task đang mở, hãy bấm Lưu thay đổi mặc định.", true);
        }
        const targetBtn = rerunNow ? $id("hhd-edit-prw-rerun") : $id("hhd-edit-prw-save");
        const origTxt = targetBtn ? targetBtn.textContent : "";
        try {
          if (targetBtn) {
            targetBtn.disabled = true;
            targetBtn.textContent = rerunNow ? "⏳ Đang lưu & nạp chạy lại..." : "⏳ Đang lưu...";
          }
          const res = await apiJson("/api/hhd/prompt-rewriter/apply-task", "POST", {
            task_id: prwState.activeTaskId,
            seq: prwState.activeTaskSeq,
            prompt: newPrompt,
            rerun_now: Boolean(rerunNow),
          });
          ta.value = res.prompt || newPrompt;
          prwState.originalTaskPrompt = ta.value;
          triggerNativeRefresh();
          if (rerunNow) {
            dlg.close();
            showToast(`🚀 Đã cập nhật Prompt & xếp hàng chạy lại ngay cho Task #${res.seq}!`);
          } else {
            showToast(`💾 Đã lưu Prompt mới vào Task #${res.seq}!`);
          }
        } catch (e) {
          showToast(e.message, true);
        } finally {
          if (targetBtn) {
            targetBtn.disabled = false;
            targetBtn.textContent = origTxt;
          }
        }
      };

      const saveBtn = $id("hhd-edit-prw-save");
      if (saveBtn) saveBtn.onclick = () => applyTaskAction(false);

      const rerunBtn = $id("hhd-edit-prw-rerun");
      if (rerunBtn) rerunBtn.onclick = () => applyTaskAction(true);

      // Theo dõi mỗi lần mở #edit-dialog để tự nạp ngữ cảnh Task & gợi ý chế độ sửa phù hợp nhất
      const syncOpenedTaskContext = async () => {
        if (!dlg.open) return;
        const metaTxt = ($id("edit-meta")?.textContent || "").trim();
        const mSeq = metaTxt.match(/Task\s+#?(\d+)/i);
        const parsedSeq = mSeq ? Number(mSeq[1]) : 0;

        let resolvedId = "";
        if (typeof window.state === "object" && Array.isArray(window.state?.tasks)) {
          if (parsedSeq > 0) {
            const bySeq = window.state.tasks.find((t) => Number(t.seq) === parsedSeq);
            if (bySeq) resolvedId = bySeq.id;
          }
          if (!resolvedId && prwState.lastClickedTaskId) {
            resolvedId = prwState.lastClickedTaskId;
          }
        }

        prwState.activeTaskSeq = parsedSeq;
        prwState.activeTaskId = resolvedId;
        prwState.originalTaskPrompt = (ta.value || "").trim();

        const undoEl = $id("hhd-edit-prw-undo");
        if (undoEl) undoEl.classList.add("hidden");
        const stBox = $id("hhd-edit-prw-status");
        if (stBox) stBox.classList.add("hidden");
        const badgeEl = $id("hhd-edit-prw-badge");
        if (badgeEl) badgeEl.textContent = "🔒 Bảo toàn nhân vật & lời thoại";

        if (!resolvedId && !parsedSeq) return;
        try {
          const ctxRes = await apiJson("/api/hhd/prompt-rewriter/task-context", "POST", {
            task_id: resolvedId,
            seq: parsedSeq,
          });
          if (!ctxRes || !ctxRes.found || !ctxRes.task) return;
          prwState.activeTaskId = ctxRes.task.id || resolvedId;
          prwState.activeTaskSeq = Number(ctxRes.task.seq || parsedSeq || 0);
          if (!prwState.originalTaskPrompt && ctxRes.task.prompt) {
            prwState.originalTaskPrompt = ctxRes.task.prompt;
          }

          const nbTotal = Number(ctxRes.prev_count || 0) + Number(ctxRes.next_count || 0);
          if (badgeEl) {
            badgeEl.textContent =
              nbTotal > 0
                ? `🔗 Đồng bộ với ${nbTotal} cảnh liền kề · Khóa mặt & thoại`
                : "🔒 Bảo toàn nhân vật & lời thoại gốc";
          }

          const errStr = (ctxRes.task.error || "").trim();
          const modeSel = $id("hhd-edit-prw-mode");
          if (errStr && modeSel) {
            const lowE = errStr.toLowerCase();
            if (lowE.includes("timeout") || lowE.includes("quá thời gian") || lowE.includes("không trả về file")) {
              modeSel.value = "concise_antihang";
            } else if (lowE.includes("kiểm duyệt") || lowE.includes("policy") || lowE.includes("từ chối")) {
              modeSel.value = "policy_safe";
            }
            if (stBox) {
              stBox.innerHTML = `💡 <b>Phát hiện lỗi trước đó của Task:</b> <i>${escHtml(errStr.slice(0, 180))}</i> — Bấm <b>✨ AI Sửa Prompt</b> để AI tự khắc phục lỗi này mà vẫn giữ đồng nhất!`;
              stBox.classList.remove("hidden");
            }
          } else if (ctxRes.task.status === "generating" && stBox) {
            stBox.innerHTML = `💡 Task đang ở trạng thái <b>Đang tạo</b>. Nếu bị kẹt lâu, anh có thể bấm <b>✨ AI Sửa Prompt</b> rồi bấm <b>🚀 Lưu &amp; Chạy Lại Cảnh Này Ngay</b> để gỡ kẹt tức thì!`;
            stBox.classList.remove("hidden");
          }
        } catch (_) {}
      };

      const obs = new MutationObserver((mutations) => {
        for (const m of mutations) {
          if (m.attributeName === "open" && dlg.open) {
            setTimeout(syncOpenedTaskContext, 40);
          }
        }
      });
      obs.observe(dlg, { attributes: true, attributeFilter: ["open"] });
    }

    // -------------------------------------------------------------------------
    // B. TÍCH HỢP TRÊN TOÀN BỘ KHUNG SOẠN NHIỀU CẢNH (COMPOSER MULTI-SCENE)
    // -------------------------------------------------------------------------
    function injectComposerBatchRewriterBars() {
      AUTO_CHAR_TARGETS.forEach((target) => {
        const ta = $id(target.textareaId);
        const charWrap = $id(target.wrapId);
        if (!ta || $id(`hhd-cprw-${target.textareaId}`)) return;

        const panelId = `hhd-cprw-drawer-${target.textareaId}`;
        const triggerBtnId = `hhd-cprw-${target.textareaId}`;
        const undoBtnId = `hhd-cprw-undo-${target.textareaId}`;

        // Đặt nút bật nhanh ngay trên góc phải của thanh Kho Nhân Vật Tự Động (gọn đẹp, không tốn diện tích)
        const bankBtn = charWrap ? charWrap.querySelector(".hhd-autochar-open-bank") : null;
        if (bankBtn && bankBtn.parentNode) {
          const btnGroup = document.createElement("div");
          btnGroup.style.cssText = "display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;";
          bankBtn.parentNode.insertBefore(btnGroup, bankBtn);
          btnGroup.insertAdjacentHTML(
            "beforeend",
            `
            <button type="button" id="${triggerBtnId}"
              style="padding:3px 10px;font-size:11.5px;font-weight:800;border-radius:6px;border:1px solid rgba(56,189,248,0.55);background:linear-gradient(135deg,rgba(2,132,199,0.28),rgba(5,150,105,0.28));color:#7dd3fc;cursor:pointer;"
              title="Dùng AI viết lại làm mượt, né kiểm duyệt hoặc đồng bộ hóa nhân vật/bối cảnh xuyên suốt toàn bộ các dòng Prompt đang nhập">
              ✨ AI Sửa &amp; Đồng Nhất Prompt
            </button>
            <button type="button" id="${undoBtnId}" class="hidden"
              style="padding:3px 8px;font-size:11px;font-weight:700;border-radius:6px;border:1px solid rgba(251,191,36,0.45);background:rgba(245,158,11,0.14);color:#fde68a;cursor:pointer;"
              title="Hoàn tác lại danh sách Prompt trước khi AI sửa">
              ↩ Hoàn tác
            </button>
            `
          );
          btnGroup.appendChild(bankBtn);
        }

        const drawer = document.createElement("div");
        drawer.id = panelId;
        drawer.className = "hhd-prw-box hidden";
        drawer.innerHTML = `
          <div class="hhd-prw-head">
            <span class="hhd-prw-title">✨ AI Chuẩn Hóa &amp; Sửa Hàng Loạt Prompt (Giữ 100% Cốt Truyện &amp; Thoại)</span>
            <button type="button" class="text-btn hhd-cprw-close" style="font-size:11.5px;color:#94a3b8;">Thu gọn ▲</button>
          </div>
          <div class="hhd-prw-controls">
            <select class="hhd-cprw-mode">
              <option value="cinematic_sync">🎬 Đồng Nhất Nhân Vật/Bối Cảnh Toàn Tập &amp; Điện Ảnh Hóa</option>
              <option value="policy_safe">🛡 Né Kiểm Duyệt Muse &amp; Làm Mượt (Giữ 100% Nội Dung)</option>
              <option value="concise_antihang">⚡ Tinh Gọn Chống Treo / Tránh Muse Trả Lời Chữ</option>
              <option value="camera_variation">🔄 Làm Mới Góc Máy Đa Dạng (Giữ Nguyên Nội Dung)</option>
            </select>
            <button type="button" class="hhd-prw-btn-run hhd-cprw-go">🚀 Chạy AI Sửa Ngay</button>
            <label class="hhd-prw-chk">
              <input type="checkbox" class="hhd-cprw-lock-dlg" checked>
              <span>🔒 Khóa thoại</span>
            </label>
          </div>
          <input type="text" class="hhd-prw-custom-inp hhd-cprw-custom"
            placeholder="✍️ Yêu cầu chung (tùy chọn): VD giữ đồng nhất bối cảnh xưởng điện tử 2010, ánh sáng điện ảnh 4K, chỉ sửa các dòng đang bôi đen...">
          <small style="color:#94a3b8;font-size:11px;">
            💡 Mẹo: Nếu anh <b>bôi đen một vài dòng</b> trong ô Prompt bên dưới, AI sẽ chỉ sửa đúng các dòng được chọn; nếu không bôi đen, AI sẽ đồng bộ toàn bộ các cảnh!
          </small>
        `;
        ta.parentNode.insertBefore(drawer, ta);

        const btnToggle = $id(triggerBtnId);
        const btnUndo = $id(undoBtnId);
        if (btnToggle) {
          btnToggle.onclick = () => {
            drawer.classList.toggle("hidden");
          };
        }
        drawer.querySelector(".hhd-cprw-close").onclick = () => drawer.classList.add("hidden");

        if (btnUndo) {
          btnUndo.onclick = () => {
            const prev = prwState.composerUndoMap[target.textareaId];
            if (typeof prev !== "string") return;
            ta.value = prev;
            ta.dispatchEvent(new Event("input", { bubbles: true }));
            btnUndo.classList.add("hidden");
            showToast("↩ Đã khôi phục danh sách Prompt trước khi AI sửa!");
          };
        }

        const customField = drawer.querySelector(".hhd-cprw-custom");
        const goBtn = drawer.querySelector(".hhd-cprw-go");
        if (customField) {
          customField.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              goBtn?.click();
            }
          });
        }

        if (goBtn) {
          goBtn.onclick = async () => {
            const fullText = ta.value || "";
            if (!fullText.trim()) {
              return showToast("Ô nhập Prompt đang trống!", true);
            }

            // Kiểm tra xem người dùng có đang bôi đen một vùng dòng cụ thể không
            const selStart = ta.selectionStart ?? 0;
            const selEnd = ta.selectionEnd ?? 0;
            const hasSelection = selEnd > selStart && fullText.slice(selStart, selEnd).trim().length > 0;

            let lineStartIdx = 0;
            let lineEndIdx = 0;
            const allLines = fullText.split(/\r?\n/);

            if (hasSelection) {
              const beforeStart = fullText.slice(0, selStart);
              const beforeEnd = fullText.slice(0, selEnd);
              lineStartIdx = beforeStart.split(/\r?\n/).length - 1;
              lineEndIdx = beforeEnd.split(/\r?\n/).length - 1;
            } else {
              lineStartIdx = 0;
              lineEndIdx = allLines.length - 1;
            }

            const targetSlice = allLines.slice(lineStartIdx, lineEndIdx + 1);
            const nonEmptyCnt = targetSlice.filter((x) => x.trim()).length;
            if (!nonEmptyCnt) {
              return showToast("Không có dòng Prompt nào hợp lệ để AI sửa!", true);
            }

            prwState.composerUndoMap[target.textareaId] = fullText;
            const origLbl = goBtn.textContent;
            try {
              goBtn.disabled = true;
              goBtn.textContent = `⏳ AI đang đồng bộ ${nonEmptyCnt} cảnh...`;

              const res = await apiJson("/api/hhd/prompt-rewriter/rewrite-batch", "POST", {
                prompts: targetSlice,
                mode: drawer.querySelector(".hhd-cprw-mode")?.value || "cinematic_sync",
                custom_instruction: (customField?.value || "").trim(),
                lock_dialogue: Boolean(drawer.querySelector(".hhd-cprw-lock-dlg")?.checked ?? true),
                kind: target.kind || "video",
              });

              const updatedSlice = Array.isArray(res.prompts) && res.prompts.length === targetSlice.length
                ? res.prompts
                : targetSlice;
              const mergedLines = [
                ...allLines.slice(0, lineStartIdx),
                ...updatedSlice,
                ...allLines.slice(lineEndIdx + 1),
              ];
              ta.value = mergedLines.join("\n");
              ta.dispatchEvent(new Event("input", { bubbles: true }));
              ta.classList.remove("hhd-prw-flash");
              void ta.offsetWidth;
              ta.classList.add("hhd-prw-flash");

              if (btnUndo) btnUndo.classList.remove("hidden");
              showToast(`✨ AI đã sửa & khóa đồng nhất thành công ${res.total || nonEmptyCnt} cảnh!`);
            } catch (e) {
              showToast(e.message, true);
            } finally {
              goBtn.disabled = false;
              goBtn.textContent = origLbl;
            }
          };
        }
      });
    }

    // -------------------------------------------------------------------------
    // C. TÍCH HỢP TRÊN THANH CÔNG CỤ HÀNG ĐỢI (AI SỬA & CHẠY LẠI HÀNG LOẠT TASK)
    // -------------------------------------------------------------------------
    function openBulkQueueRewriteModal(kind, targetTasks) {
      let dlg = $id("hhd-bulk-prw-dialog");
      if (dlg) dlg.remove();
      dlg = document.createElement("dialog");
      dlg.id = "hhd-bulk-prw-dialog";

      const seqPreview = targetTasks
        .slice(0, 8)
        .map((t) => `#${t.seq}`)
        .join(", ") + (targetTasks.length > 8 ? ` ... (+${targetTasks.length - 8} task)` : "");

      dlg.innerHTML = `
        <div class="modal" style="max-width:580px;width:95vw;padding:20px;">
          <div class="section-head" style="margin-bottom:10px;">
            <div>
              <span class="step" style="background:linear-gradient(135deg,#0284c7,#059669);color:#fff;">AI PROMPT DOCTOR</span>
              <h2 style="margin:0;font-size:16px;">✨ AI Sửa Lại &amp; Đồng Nhất Hàng Loạt (${targetTasks.length} Task)</h2>
            </div>
            <button type="button" class="icon-btn" id="hhd-bprw-close">✕</button>
          </div>

          <p class="hint" style="margin:0 0 12px 0;line-height:1.5;">
            Đang chọn <b>${targetTasks.length} task</b> (${escHtml(seqPreview)}). AI sẽ tự đọc lỗi từng task và đối chiếu cảnh liền kề để sửa lại Prompt mượt mà nhưng <b>giữ nguyên 100% nội dung, khóa ảnh nhân vật &amp; lời thoại gốc</b>.
          </p>

          <label style="font-size:12.5px;font-weight:700;margin-bottom:10px;">🎯 Chế độ AI sửa Prompt:
            <select id="hhd-bprw-mode" style="margin-top:5px;">
              <option value="policy_safe">🛡 Né Kiểm Duyệt &amp; Làm Mượt (Giữ 100% Nội Dung)</option>
              <option value="cinematic_sync">🎬 Tối Ưu Điện Ảnh &amp; Đồng Nhất Cảnh Trước/Sau</option>
              <option value="concise_antihang">⚡ Tinh Gọn Chống Treo / Tránh Muse Hỏi Lại</option>
              <option value="camera_variation">🔄 Làm Mới Góc Máy (Giữ Nguyên Nội Dung &amp; Thoại)</option>
            </select>
          </label>

          <label style="font-size:12.5px;font-weight:700;margin-bottom:10px;">✍️ Yêu cầu bổ sung (tùy chọn):
            <input type="text" id="hhd-bprw-custom" style="margin-top:5px;" placeholder="VD: cận cảnh rõ biểu cảm hơn, giữ tông màu ấm điện ảnh...">
          </label>

          <div style="display:flex;flex-direction:column;gap:8px;margin:10px 0 14px 0;padding:10px 12px;border-radius:8px;background:rgba(15,23,42,0.75);border:1px solid rgba(56,189,248,0.28);">
            <label class="hhd-prw-chk">
              <input type="checkbox" id="hhd-bprw-lock-dlg" checked>
              <span style="color:#bae6fd;">🔒 Khóa nguyên văn 100% lời thoại trong dấu ngoặc kép</span>
            </label>
            <label class="hhd-prw-chk">
              <input type="checkbox" id="hhd-bprw-rerun" checked>
              <span style="color:#6ee7b7;font-weight:700;">🚀 Tự động xếp hàng &amp; kích hoạt chạy lại ngay sau khi AI sửa xong</span>
            </label>
          </div>

          <div class="modal-actions">
            <button type="button" class="btn secondary" id="hhd-bprw-cancel">Hủy</button>
            <button type="button" class="btn primary" id="hhd-bprw-submit" style="background:linear-gradient(135deg,#0284c7,#059669);color:#fff;font-weight:800;padding:9px 18px;">
              ✨ Bắt Đầu AI Sửa ${targetTasks.length} Task
            </button>
          </div>
        </div>
      `;
      document.body.appendChild(dlg);

      const closeFn = () => dlg.close();
      dlg.querySelector("#hhd-bprw-close").onclick = closeFn;
      dlg.querySelector("#hhd-bprw-cancel").onclick = closeFn;

      dlg.querySelector("#hhd-bprw-submit").onclick = async () => {
        const subBtn = dlg.querySelector("#hhd-bprw-submit");
        const orig = subBtn.textContent;
        try {
          subBtn.disabled = true;
          subBtn.textContent = `⏳ AI đang sửa & đồng bộ ${targetTasks.length} task...`;
          const rerunNow = Boolean(dlg.querySelector("#hhd-bprw-rerun")?.checked ?? true);
          const res = await apiJson("/api/hhd/prompt-rewriter/rewrite-and-apply-tasks", "POST", {
            task_ids: targetTasks.map((t) => t.id),
            mode: dlg.querySelector("#hhd-bprw-mode")?.value || "policy_safe",
            custom_instruction: (dlg.querySelector("#hhd-bprw-custom")?.value || "").trim(),
            lock_dialogue: Boolean(dlg.querySelector("#hhd-bprw-lock-dlg")?.checked ?? true),
            rerun_now: rerunNow,
          });
          dlg.close();
          triggerNativeRefresh();
          showToast(
            rerunNow
              ? `🚀 AI đã sửa đồng nhất & kích hoạt chạy lại ${res.updated_count} task!`
              : `💾 AI đã sửa & cập nhật Prompt cho ${res.updated_count} task!`
          );
        } catch (e) {
          showToast(e.message, true);
          subBtn.disabled = false;
          subBtn.textContent = orig;
        }
      };

      if (dlg.showModal) dlg.showModal();
    }

    function injectQueueBulkRewriteButtons() {
      ["video", "image"].forEach((kind) => {
        const failBtn = $id(`hhd-qsel-fail-${kind}`);
        if (!failBtn || $id(`hhd-q-prw-btn-${kind}`)) return;

        failBtn.insertAdjacentHTML(
          "afterend",
          `<button type="button" class="text-btn" id="hhd-q-prw-btn-${kind}"
            style="padding:4px 10px;border-radius:7px;border:1px solid rgba(56,189,248,0.5);background:linear-gradient(135deg,rgba(2,132,199,0.22),rgba(5,150,105,0.22));color:#7dd3fc;font-weight:800;"
            title="Dùng AI viết lại Prompt (giữ nguyên nội dung &amp; đồng nhất nhân vật) cho các Task đã tích chọn hoặc các Task đang bị lỗi">
            ✨ AI Sửa &amp; Chạy Lại
          </button>`
        );

        const qBtn = $id(`hhd-q-prw-btn-${kind}`);
        if (qBtn) {
          qBtn.onclick = () => {
            const allTasks = (typeof window.state === "object" && Array.isArray(window.state?.tasks))
              ? window.state.tasks.filter((t) => (t.kind || "video") === kind && !t.archived)
              : [];
            let selIds = new Set();
            try {
              if (typeof selected !== "undefined" && selected && selected[kind]) {
                selIds = selected[kind];
              }
            } catch (_) {}

            let targets = allTasks.filter((t) => selIds.has(t.id));
            if (!targets.length) {
              targets = allTasks.filter((t) => ["failed", "needs_review"].includes(t.status));
            }
            if (!targets.length) {
              return showToast(
                "Hãy tích chọn ít nhất 1 Task (hoặc bấm vào từng Task → Chi tiết task) để AI sửa lại Prompt!",
                true
              );
            }
            openBulkQueueRewriteModal(kind, targets);
          };
        }
      });

      // Nút AI sửa nhanh các cảnh lỗi ngay trong Single Chat (#view-film)
      const filmStartBtn = $id("film-btn-start-run");
      if (filmStartBtn && !$id("hhd-film-prw-btn")) {
        filmStartBtn.insertAdjacentHTML(
          "beforebegin",
          `<button type="button" class="btn secondary" id="hhd-film-prw-btn"
            style="padding:4px 11px;font-size:12px;border-color:rgba(56,189,248,0.5);color:#7dd3fc;font-weight:800;"
            title="Dùng AI viết lại đồng nhất cho các cảnh đang bị lỗi / cần xử lý trong thư mục Single Chat này">
            ✨ AI Sửa Cảnh Lỗi
          </button>`
        );
        const fBtn = $id("hhd-film-prw-btn");
        if (fBtn) {
          fBtn.onclick = () => {
            const rowsBox = $id("film-tasks-rows");
            const visibleIds = rowsBox
              ? Array.from(rowsBox.querySelectorAll("[data-id],[data-task-id]"))
                  .map((el) => el.dataset.id || el.dataset.taskId || "")
                  .filter(Boolean)
              : [];
            const uniqIds = Array.from(new Set(visibleIds));
            const allTasks = Array.isArray(window.state?.tasks) ? window.state.tasks : [];
            const filmTasks = uniqIds.length
              ? allTasks.filter((t) => uniqIds.includes(t.id))
              : [];
            const errTasks = filmTasks.filter((t) => ["failed", "needs_review"].includes(t.status));
            if (!errTasks.length) {
              return showToast(
                "Hiện không có cảnh lỗi nào trong thư mục phim này (anh có thể bấm vào từng cảnh → Chi tiết task để sửa riêng)!",
                false
              );
            }
            openBulkQueueRewriteModal("video", errTasks);
          };
        }
      }
    }

    ensureEditDialogRewriterUi();
    injectComposerBatchRewriterBars();
    injectQueueBulkRewriteButtons();
  }


  function initSettingsDailyLimitSync() {
    const sChk = $id("daily-limit-enabled");
    const sInp = $id("daily-video-limit");
    const sBtn = $id("save-settings");
    if (!sChk || !sInp) return;

    let isSaving = false;

    function updateDailyUiIndicator(val, isEnabled) {
      val = Math.max(1, Math.min(1000, Number(val || 20)));
      let ind = $id("hhd-daily-status-indicator");
      if (!ind) {
        ensureDailyPresetsBar();
        ind = $id("hhd-daily-status-indicator");
      }
      if (ind) {
        if (isEnabled && val > 0) {
          ind.style.background = "rgba(16, 185, 129, 0.12)";
          ind.style.border = "1px solid rgba(16, 185, 129, 0.35)";
          ind.style.color = "#34d399";
          ind.innerHTML = `🟢 <b>Đang BẬT giới hạn:</b> Mỗi nick làm tối đa <b style="color:#fde047;font-size:13.5px;">${val} video / ngày</b>. Cứ đủ <b>${val}</b> video hoàn tất hôm nay thì nick sẽ nghỉ và hệ thống tự xoay sang nick khác.`;
        } else {
          ind.style.background = "rgba(148, 163, 184, 0.1)";
          ind.style.border = "1px solid rgba(148, 163, 184, 0.25)";
          ind.style.color = "#94a3b8";
          ind.innerHTML = `⚪ <b>Đang TẮT giới hạn:</b> Các nick chạy tự do không giới hạn số lượng video hôm nay (không tự tạm dừng theo ngày).`;
        }
      }

      document.querySelectorAll(".hhd-quota-preset-btn").forEach((btn) => {
        const bVal = Number(btn.dataset.val);
        if (!isEnabled && bVal === 0) {
          btn.style.background = "#475569";
          btn.style.borderColor = "#94a3b8";
          btn.style.color = "#ffffff";
          btn.style.boxShadow = "0 0 8px rgba(148, 163, 184, 0.4)";
        } else if (isEnabled && bVal === val) {
          btn.style.background = "#ca8a04";
          btn.style.borderColor = "#facc15";
          btn.style.color = "#000000";
          btn.style.fontWeight = "900";
          btn.style.boxShadow = "0 0 10px rgba(250, 204, 21, 0.5)";
        } else {
          const isUnl = bVal === 0;
          btn.style.background = isUnl ? "rgba(100,116,139,0.18)" : "rgba(234,179,8,0.12)";
          btn.style.borderColor = isUnl ? "rgba(148,163,184,0.3)" : "rgba(234,179,8,0.35)";
          btn.style.color = isUnl ? "#cbd5e1" : "#fef08a";
          btn.style.fontWeight = "700";
          btn.style.boxShadow = "none";
        }
      });
    }

    function ensureDailyPresetsBar() {
      if ($id("hhd-daily-presets-wrap")) return;
      const parentLabel = sInp.closest("label") || sInp.parentElement;
      if (!parentLabel) return;

      const wrap = document.createElement("div");
      wrap.id = "hhd-daily-presets-wrap";
      wrap.style.cssText = "margin-top:10px; padding:10px 12px; border-radius:8px; background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08);";

      const title = document.createElement("div");
      title.style.cssText = "display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; flex-wrap:wrap; gap:4px;";
      title.innerHTML = `
        <span style="font-size:12px; font-weight:700; color:#fde047;">⚡ Bấm chọn nhanh số video giới hạn theo ý muốn:</span>
        <span style="font-size:11px; color:#94a3b8;">(Bấm nút là tự động lưu ngay lập tức)</span>
      `;
      wrap.appendChild(title);

      const bar = document.createElement("div");
      bar.style.cssText = "display:flex; flex-wrap:wrap; gap:6px;";
      const presets = [
        { label: "10 video", val: 10 },
        { label: "15 video", val: 15 },
        { label: "20 video", val: 20 },
        { label: "25 video", val: 25 },
        { label: "30 video", val: 30 },
        { label: "50 video", val: 50 },
        { label: "100 video", val: 100 },
        { label: "⚪ Không giới hạn (Tắt)", val: 0, isUnl: true },
      ];

      presets.forEach((p) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `hhd-quota-preset-btn ${p.isUnl ? "unlimited" : ""}`;
        btn.dataset.val = String(p.val);
        btn.textContent = p.label;
        btn.style.cssText = `
          padding: 5px 12px;
          border-radius: 6px;
          font-size: 11.5px;
          font-weight: 700;
          cursor: pointer;
          background: ${p.isUnl ? "rgba(100,116,139,0.18)" : "rgba(234,179,8,0.12)"};
          border: 1px solid ${p.isUnl ? "rgba(148,163,184,0.3)" : "rgba(234,179,8,0.35)"};
          color: ${p.isUnl ? "#cbd5e1" : "#fef08a"};
          transition: all 0.15s ease;
        `;

        btn.onclick = async (e) => {
          e.preventDefault();
          const pVal = Number(p.val);
          const en = pVal > 0;
          const val = pVal > 0 ? pVal : 20;

          // 1. Cập nhật state in-memory ngay lập tức
          window.__hhdAccDailyLimitOn = en;
          window.__hhdAccDailyLimitVal = val;
          if (window.state && state.settings) {
            state.settings.daily_limit_enabled = en ? "1" : "0";
            state.settings["daily-limit-enabled"] = en ? "1" : "0";
            state.settings.daily_video_limit = String(val);
            state.settings["daily-video-limit"] = String(val);
          }

          // 2. Cập nhật DOM ngay lập tức
          sChk.checked = en;
          sInp.value = String(val);
          sChk.dataset.dirty = "1";
          sInp.dataset.dirty = "1";

          const qChk = $id("hhd-acc-qrot-enabled");
          const qInp = $id("hhd-acc-qrot-limit");
          if (qChk) qChk.checked = en;
          if (qInp) qInp.value = String(val);

          updateDailyUiIndicator(val, en);

          // 3. Tự động LƯU NGAY LẬP TỨC vào Database backend
          try {
            await apiJson("/api/hhd/accounts/quota-rotation", "POST", {
              daily_limit_enabled: en,
              daily_video_limit: val,
            });
            delete sChk.dataset.dirty;
            delete sInp.dataset.dirty;
            if (typeof decorateAccountTableRows === "function") {
              decorateAccountTableRows();
            }
            showToast(
              en
                ? `✅ Đã lưu và áp dụng hạn mức: ${val} video/nick/ngày!`
                : `⏸ Đã lưu: TẮT giới hạn (các nick chạy tự do).`
            );
          } catch (err) {
            showToast("Lỗi lưu hạn mức: " + (err.message || err), true);
          }
        };

        bar.appendChild(btn);
      });

      wrap.appendChild(bar);

      const ind = document.createElement("div");
      ind.id = "hhd-daily-status-indicator";
      ind.style.cssText = "margin-top:8px; font-size:12.5px; font-weight:700; line-height:1.5; padding:6px 10px; border-radius:6px;";
      wrap.appendChild(ind);

      parentLabel.appendChild(wrap);
    }

    ensureDailyPresetsBar();

    // Khi người dùng gõ số vào ô -> TỰ ĐỘNG BẬT CHECKBOX & cập nhật in-memory
    sInp.addEventListener("input", () => {
      sInp.dataset.dirty = "1";
      const val = Math.max(1, Math.min(1000, Number(sInp.value || 20)));
      window.__hhdAccDailyLimitVal = val;
      if (window.state && state.settings) {
        state.settings.daily_video_limit = String(val);
        state.settings["daily-video-limit"] = String(val);
      }
      if (!sChk.checked && val > 0) {
        sChk.checked = true;
        sChk.dataset.dirty = "1";
        window.__hhdAccDailyLimitOn = true;
        if (window.state && state.settings) {
          state.settings.daily_limit_enabled = "1";
          state.settings["daily-limit-enabled"] = "1";
        }
        const qChk = $id("hhd-acc-qrot-enabled");
        if (qChk) qChk.checked = true;
      }
      const qInp = $id("hhd-acc-qrot-limit");
      if (qInp && document.activeElement !== qInp) {
        qInp.value = String(val);
      }
      updateDailyUiIndicator(val, sChk.checked);
    });

    // Khi người dùng gõ xong (Enter hoặc bấm ra ngoài ô) -> TỰ ĐỘNG LƯU VÀO DATABASE
    sInp.addEventListener("change", async () => {
      const val = Math.max(1, Math.min(1000, Number(sInp.value || 20)));
      const en = Boolean(sChk.checked);
      window.__hhdAccDailyLimitOn = en;
      window.__hhdAccDailyLimitVal = val;
      if (window.state && state.settings) {
        state.settings.daily_video_limit = String(val);
        state.settings["daily-video-limit"] = String(val);
        state.settings.daily_limit_enabled = en ? "1" : "0";
        state.settings["daily-limit-enabled"] = en ? "1" : "0";
      }
      updateDailyUiIndicator(val, en);
      try {
        await apiJson("/api/hhd/accounts/quota-rotation", "POST", {
          daily_limit_enabled: en,
          daily_video_limit: val,
        });
        delete sInp.dataset.dirty;
        if (typeof decorateAccountTableRows === "function") {
          decorateAccountTableRows();
        }
        showToast(`✅ Đã lưu hạn mức: ${val} video/ngày!`);
      } catch (_) {}
    });

    sInp.addEventListener("focus", () => {
      if (!sChk.checked) {
        sChk.checked = true;
        sChk.dataset.dirty = "1";
        window.__hhdAccDailyLimitOn = true;
        if (window.state && state.settings) {
          state.settings.daily_limit_enabled = "1";
          state.settings["daily-limit-enabled"] = "1";
        }
        const qChk = $id("hhd-acc-qrot-enabled");
        if (qChk) qChk.checked = true;
        updateDailyUiIndicator(sInp.value, true);
      }
    });

    sChk.addEventListener("change", async () => {
      const en = Boolean(sChk.checked);
      const val = Math.max(1, Math.min(1000, Number(sInp.value || 20)));
      sChk.dataset.dirty = "1";
      window.__hhdAccDailyLimitOn = en;
      window.__hhdAccDailyLimitVal = val;
      if (window.state && state.settings) {
        state.settings.daily_limit_enabled = en ? "1" : "0";
        state.settings["daily-limit-enabled"] = en ? "1" : "0";
        state.settings.daily_video_limit = String(val);
        state.settings["daily-video-limit"] = String(val);
      }
      const qChk = $id("hhd-acc-qrot-enabled");
      if (qChk && document.activeElement !== qChk) {
        qChk.checked = window.__hhdAccDailyLimitOn;
      }
      updateDailyUiIndicator(val, en);
      try {
        await apiJson("/api/hhd/accounts/quota-rotation", "POST", {
          daily_limit_enabled: en,
          daily_video_limit: val,
        });
        delete sChk.dataset.dirty;
        if (typeof decorateAccountTableRows === "function") {
          decorateAccountTableRows();
        }
        showToast(en ? `✅ Đã BẬT hạn mức ${val} video/ngày!` : `⏸ Đã TẮT giới hạn số video.`);
      } catch (_) {}
    });

    async function applySavedSettingsToUi(force = false) {
      if (isSaving) return;
      if (!force && (sChk.dataset.dirty === "1" || sInp.dataset.dirty === "1" || document.activeElement === sInp)) {
        return;
      }
      try {
        let en = window.__hhdAccDailyLimitOn;
        let lim = window.__hhdAccDailyLimitVal;
        if (typeof en === "undefined") {
          const res = await apiJson("/api/settings");
          const st = res?.settings || {};
          const rawOn = st.daily_limit_enabled || st["daily-limit-enabled"] || "0";
          en = String(rawOn).trim().toLowerCase() in { "1": 1, "true": 1, "yes": 1, "on": 1 };
          lim = Math.max(1, Math.min(1000, Number(st.daily_video_limit || st["daily-video-limit"] || 20)));
          window.__hhdAccDailyLimitOn = Boolean(en);
          window.__hhdAccDailyLimitVal = Number(lim);
        }

        if (document.activeElement !== sChk && !sChk.dataset.dirty) {
          sChk.checked = Boolean(window.__hhdAccDailyLimitOn);
        }
        if (document.activeElement !== sInp && !sInp.dataset.dirty) {
          sInp.value = String(window.__hhdAccDailyLimitVal || 20);
        }

        const qChk = $id("hhd-acc-qrot-enabled");
        const qInp = $id("hhd-acc-qrot-limit");
        if (qChk && document.activeElement !== qChk && !qChk.dataset.dirty) {
          qChk.checked = Boolean(window.__hhdAccDailyLimitOn);
        }
        if (qInp && document.activeElement !== qInp && !qInp.dataset.dirty) {
          qInp.value = String(window.__hhdAccDailyLimitVal || 20);
        }

        ensureDailyPresetsBar();
        updateDailyUiIndicator(window.__hhdAccDailyLimitVal, window.__hhdAccDailyLimitOn);
      } catch (_) {}
    }

    applySavedSettingsToUi(true);
    setTimeout(() => applySavedSettingsToUi(true), 600);

    // Móc vào nút "💾 Lưu tất cả Cài đặt"
    if (sBtn && !sBtn.dataset.hhdDailyHooked) {
      sBtn.dataset.hhdDailyHooked = "1";
      sBtn.addEventListener("click", async () => {
        isSaving = true;
        try {
          const en = Boolean(sChk.checked);
          const lim = Math.max(1, Math.min(1000, Number(sInp.value || 20)));
          window.__hhdAccDailyLimitOn = en;
          window.__hhdAccDailyLimitVal = lim;
          if (window.state && state.settings) {
            state.settings.daily_limit_enabled = en ? "1" : "0";
            state.settings["daily-limit-enabled"] = en ? "1" : "0";
            state.settings.daily_video_limit = String(lim);
            state.settings["daily-video-limit"] = String(lim);
          }
          delete sChk.dataset.dirty;
          delete sInp.dataset.dirty;

          const r = await apiJson("/api/hhd/accounts/quota-rotation", "POST", {
            daily_limit_enabled: en,
            daily_video_limit: lim,
          });

          window.__hhdAccDailyLimitOn = Boolean(r.daily_limit_enabled);
          window.__hhdAccDailyLimitVal = Number(r.daily_video_limit || lim);

          sChk.checked = window.__hhdAccDailyLimitOn;
          sInp.value = String(window.__hhdAccDailyLimitVal);

          const qChk = $id("hhd-acc-qrot-enabled");
          const qInp = $id("hhd-acc-qrot-limit");
          if (qChk) qChk.checked = window.__hhdAccDailyLimitOn;
          if (qInp) qInp.value = String(window.__hhdAccDailyLimitVal);

          updateDailyUiIndicator(window.__hhdAccDailyLimitVal, window.__hhdAccDailyLimitOn);

          if (typeof decorateAccountTableRows === "function") {
            decorateAccountTableRows();
          }

          showToast(
            en
              ? `✅ Đã lưu cài đặt: BẬT tự xoay nick khi đủ ${lim} video/ngày!`
              : `⏸ Đã lưu cài đặt: TẮT giới hạn (các nick chạy tự do).`
          );
        } catch (e) {
          showToast("Lỗi lưu hạn mức: " + (e.message || e), true);
        } finally {
          isSaving = false;
        }
      });
    }
  }

  function initHhdPlus() {
    installStandaloneAffiliateSidebarTab();
    installGlobalContextDismiss();
    setTimeout(syncAllRichStyleButtons, 400);
    injectQuickStyleBars();
    injectAutoCharacterBars();
    loadAutoCharConfig();
    injectAccountSyncToolbar();
    installFinishLoginButtonHelper();
    installSmartLibraryMergeOrder();
    installQueuePercentageMonitor();
    installBulkSelectedMediaPurge();
    installPromptConsistencyRewriter();
    injectModernGeminiChips();
    bindStyleBankEvents();
    bindPostprodEvents();
    renderPostprodSelectedVideos();
    loadStylesAndChars();
    loadPostprodState();
    setTimeout(() => loadAccountDiagnostics(false), 800);

    // Khi bấm chuyển sang tab Hậu kỳ & Clone thì làm mới danh sách video thư viện
    const navPost = document.querySelector('.nav[data-view="postprod"]');
    if (navPost) {
      navPost.addEventListener("click", () => loadPostprodState());
    }
    const navAccounts = document.querySelector('.nav[data-view="accounts"]');
    if (navAccounts) {
      navAccounts.addEventListener("click", () => {
        pollAccountLiveLogs();
      });
    }
    // Prompt Writer có thể tạo DOM trễ nên kiểm tra bổ sung sau 1s
    setTimeout(injectModernGeminiChips, 1200);
    setTimeout(initSettingsDailyLimitSync, 200);
  }

  window.__hhdStudioBridge = {
    state,
    STYLE_CATEGORIES,
    showToast,
    apiJson,
    escHtml,
    loadStylesAndChars,
    getSelectedTemplate,
    getSelectedCharacters,
    resolveStyleCategory,
    getCategoryMeta,
    populateQuickStyleSelects,
    refreshAutoCharBars,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initHhdPlus);
  } else {
    initHhdPlus();
  }
})();
