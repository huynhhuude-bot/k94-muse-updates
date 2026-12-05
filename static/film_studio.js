/* -*- coding: utf-8 -*-
 * HHD Muse AI Studio Pro v4.0-dev.2 - Động Cơ Phim Trường Ảo Hoàn Chỉnh (Giai Đoạn 1 + 2 + 3)
 * Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
 */
(function () {
  "use strict";

  const studioState = {
    activeDept: "lookbook",
    activeRigTab: "art",
    sbViewMode: "cards", // "cards" | "raw"
    sets: [],
    selectedSetIds: new Set(),
    storyboardCards: [],
    clonerMode: "upload",
    clonerFiles: [],
  };

  const SHOT_OPTIONS = [
    { id: "establishing_wide", label: "🎥 Đại cảnh mở màn (Establishing Wide)" },
    { id: "medium_action", label: "🎬 Trung cảnh hành động (Medium Tracking)" },
    { id: "ots_dialogue", label: "🗣 Góc qua vai đối thoại (Over-the-Shoulder)" },
    { id: "closeup_emotion", label: "👁 Đặc tả cận mặt cao trào (Push-in Close-up)" },
    { id: "low_angle_hero", label: "⚡ Góc thấp uy nghi (Low-Angle Hero)" },
    { id: "insert_detail", label: "🔍 Cận cảnh đạo cụ ẩn dụ (Macro Insert)" },
  ];

  const GRADE_SHORT_LABELS = {
    none: "",
    cinema_teal_amber: "LUT Chiếu rạp",
    wuxia_jade_gold: "LUT Cổ trang",
    vn_golden_nostalgia: "LUT Quê hương",
    ink_wash_bw: "LUT Thủy mặc",
    noir_thriller: "LUT Hắc ám",
    vibrant_pop_3d: "LUT 3D Rực rỡ",
    night_neon_glow: "LUT Đêm Neon",
  };

  function $id(id) {
    return document.getElementById(id);
  }

  function bridge() {
    return window.__hhdStudioBridge || null;
  }

  function esc(s) {
    const b = bridge();
    if (b && b.escHtml) return b.escHtml(s);
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, isErr) {
    const b = bridge();
    if (b && b.showToast) return b.showToast(msg, isErr);
    alert(msg);
  }

  async function apiJson(url, method = "GET", body = null) {
    const b = bridge();
    if (b && b.apiJson) return b.apiJson(url, method, body);
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(url, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.message || `HTTP ${r.status}`);
    return d;
  }

  function resolveCharRefAndOutfit(c) {
    if (!c) return { ref: "", outfit: "" };
    const baseRef = String(c.ref || "").trim();
    const baseOutfit = String(c.clothing || "").trim();
    if (Array.isArray(c.wardrobes) && c.active_wardrobe_id) {
      const w = c.wardrobes.find((x) => x && x.id === c.active_wardrobe_id);
      if (w) {
        return {
          ref: String(w.ref || "").trim() || baseRef,
          outfit: String(w.clothing || "").trim() || baseOutfit,
        };
      }
    }
    return { ref: baseRef, outfit: baseOutfit };
  }

  function resolveCharOutfit(c) {
    return resolveCharRefAndOutfit(c).outfit;
  }

  function getSelectedSets() {
    return studioState.sets.filter((s) => studioState.selectedSetIds.has(s.id));
  }

  function getSelectedSetRefs() {
    return getSelectedSets()
      .map((s) => (s.ref || "").trim())
      .filter(Boolean);
  }

  // ===========================================================================
  // 1. BỘ BIÊN DỊCH LỆNH PHIM TRƯỜNG 5 LỚP (HỖ TRỢ GÁN RIÊNG TỪNG CẢNH)
  // ===========================================================================

  function compilePromptAndRefsForScene(rawCoreText, tpl, sceneChars, sceneSets, ratio) {
    const clean = String(rawCoreText || "").trim();
    if (!clean) return { prompt: "", refs: [] };

    const parts = [];
    const refs = [];

    if (tpl) {
      if (tpl.style_lock_enabled !== false && tpl.style_lock_text) {
        parts.push(`STYLE LOCK: ${tpl.style_lock_text.trim()}`);
      }
      if (tpl.camera_enabled !== false) {
        const camBits = [];
        if (tpl.camera_lens) camBits.push(`Lens: ${tpl.camera_lens.trim()}`);
        if (tpl.camera_movement) camBits.push(`Camera movement: ${tpl.camera_movement.trim()}`);
        if (tpl.camera_fps) camBits.push(`Cadence: ${tpl.camera_fps.trim()}`);
        if (camBits.length) parts.push(`CAMERA & DOP RIG: ${camBits.join("; ")}.`);
      }
      if (tpl.lighting_enabled !== false) {
        const lightBits = [];
        if (tpl.lighting_mood) lightBits.push(tpl.lighting_mood.trim());
        if (tpl.color_palette_text) lightBits.push(`Color palette: ${tpl.color_palette_text.trim()}`);
        if (lightBits.length) parts.push(`LIGHTING & COLOR GRADE: ${lightBits.join(" — ")}.`);
      }
      if (tpl.char_lock_enabled && tpl.char_lock_text) {
        parts.push(`CHARACTER LOCK: ${tpl.char_lock_text.trim()}`);
      }
      if (tpl.bg_lock_enabled && tpl.bg_lock_text) {
        parts.push(`ENVIRONMENT LOCK: ${tpl.bg_lock_text.trim()}`);
      }
    }

    if (sceneSets && sceneSets.length > 0) {
      const setDescs = [];
      const setRefSpecs = [];
      sceneSets.forEach((st) => {
        if (!st || !st.name) return;
        const detail = [
          (st.architecture || "").trim(),
          st.lighting_time ? `Lighting: ${st.lighting_time.trim()}` : "",
          st.props_note ? `Key props: ${st.props_note.trim()}` : "",
        ]
          .filter(Boolean)
          .join(". ");
        if (detail) setDescs.push(`[${st.name} (${st.tag})]: ${detail}`);
        if (st.ref) {
          setRefSpecs.push(`${st.name} (${st.tag}) = ${st.ref}`);
          if (!refs.includes(st.ref)) refs.push(st.ref);
        }
      });
      if (setDescs.length) {
        parts.push(`STANDING SET CONTINUITY (keep identical room/location geometry across scenes): ${setDescs.join(" | ")}`);
      }
      if (setRefSpecs.length) {
        parts.push(`SET PLATE REFERENCES: ${setRefSpecs.join("; ")}. Match the exact architecture, layout, and lighting of the reference set plate.`);
      }
    }

    if (sceneChars && sceneChars.length > 0) {
      const specs = sceneChars
        .filter((c) => c && c.name)
        .map((c) => {
          const { ref, outfit } = resolveCharRefAndOutfit(c);
          if (ref) {
            if (!refs.includes(ref)) refs.push(ref);
            return `${c.name} (${c.tag}) = ${ref}${outfit ? " [Wardrobe: " + outfit + "]" : ""}`;
          }
          return outfit ? `${c.name} (${c.tag}) [Wardrobe: ${outfit}]` : "";
        })
        .filter(Boolean);
      if (specs.length > 0) {
        parts.push(
          `CHARACTER REFERENCES: ${specs.join("; ")}. Preserve their exact facial identity, hair, age, and specified wardrobe throughout.`
        );
      }
    }

    parts.push(clean);

    if (tpl && tpl.motion_enabled !== false && tpl.motion_lock_text) {
      parts.push(`ACTING & MOTION PHYSICS: ${tpl.motion_lock_text.trim()}.`);
    }
    if (tpl && tpl.negative_enabled && tpl.negative_text) {
      parts.push(`Avoid: ${tpl.negative_text.trim()}.`);
    }
    if (ratio) {
      parts.push(`Aspect ratio ${ratio}.`);
    }
    return {
      prompt: parts.join(" "),
      refs: refs.slice(0, 8),
    };
  }

  function formatPromptWithStudioLocks(rawLine, tpl, chars, ratio) {
    return compilePromptAndRefsForScene(rawLine, tpl, chars, getSelectedSets(), ratio).prompt;
  }

  // ===========================================================================
  // 2. LOOKBOOK GRID & HỒ SƠ THIẾT BỊ 5 LỚP (BAO GỒM HẬU KỲ LUT & SUB)
  // ===========================================================================

  function ensureCategorySelectPopulated() {
    const b = bridge();
    const sel = $id("hhd-tpl-cat");
    if (!b || !sel || sel.options.length > 0) return;
    sel.innerHTML = b.STYLE_CATEGORIES.map(
      (c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`
    ).join("");
  }

  function renderCategoryBar(kw) {
    const b = bridge();
    const grid = $id("hhd-style-grid");
    if (!b || !grid || !grid.parentElement) return;
    let bar = $id("hhd-style-cat-bar");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "hhd-style-cat-bar";
      bar.className = "hhd-style-cat-bar";
      grid.parentElement.insertBefore(bar, grid);
    }

    const templates = b.state.templates || [];
    const kwFiltered = templates.filter((t) => {
      if (!kw) return true;
      const catMeta = b.getCategoryMeta(b.resolveStyleCategory(t));
      return (
        (t.name || "").toLowerCase().includes(kw) ||
        (t.style_lock_text || "").toLowerCase().includes(kw) ||
        (t.camera_lens || "").toLowerCase().includes(kw) ||
        catMeta.label.toLowerCase().includes(kw)
      );
    });

    const activeCat = b.state.activeStyleCategory || "all";
    const pinnedCnt = kwFiltered.filter((t) => t.pinned).length;

    const pills = [
      `<button type="button" class="hhd-cat-pill ${activeCat === "all" ? "active" : ""}" data-cat="all">` +
        `Tất cả <span class="cnt">${kwFiltered.length}</span></button>`,
    ];
    if (pinnedCnt > 0 || activeCat === "pinned") {
      pills.push(
        `<button type="button" class="hhd-cat-pill ${activeCat === "pinned" ? "active" : ""}" data-cat="pinned">` +
          `★ Đã ghim <span class="cnt">${pinnedCnt}</span></button>`
      );
    }

    b.STYLE_CATEGORIES.forEach((cat) => {
      const cnt = kwFiltered.filter((t) => b.resolveStyleCategory(t) === cat.id).length;
      if (cat.id === "custom" && cnt === 0 && activeCat !== "custom") return;
      pills.push(
        `<button type="button" class="hhd-cat-pill ${activeCat === cat.id ? "active" : ""}" data-cat="${esc(cat.id)}">` +
          `${esc(cat.short)} <span class="cnt">${cnt}</span></button>`
      );
    });

    bar.innerHTML = pills.join("");
    bar.querySelectorAll(".hhd-cat-pill").forEach((btn) => {
      btn.onclick = () => {
        b.state.activeStyleCategory = btn.dataset.cat || "all";
        renderLookbookGrid();
      };
    });
  }

  function buildBannerGradient(colors) {
    const arr = Array.isArray(colors) && colors.length >= 2 ? colors : ["#064e3b", "#0284c7", "#d97706", "#0f172a"];
    return `linear-gradient(135deg, ${arr[0] || "#064e3b"} 0%, ${arr[1] || "#0284c7"} 52%, ${arr[2] || "#d97706"} 100%)`;
  }

  function renderLookbookGrid() {
    const b = bridge();
    if (!b) return;
    ensureCategorySelectPopulated();
    const grid = $id("hhd-style-grid");
    if (!grid) return;

    const kw = (($id("hhd-style-search") && $id("hhd-style-search").value) || "").trim().toLowerCase();
    renderCategoryBar(kw);

    const activeCat = b.state.activeStyleCategory || "all";
    const rawList = (b.state.templates || []).filter((t) => {
      const catId = b.resolveStyleCategory(t);
      if (activeCat === "pinned" && !t.pinned) return false;
      if (activeCat !== "all" && activeCat !== "pinned" && catId !== activeCat) return false;
      if (!kw) return true;
      const catMeta = b.getCategoryMeta(catId);
      return (
        (t.name || "").toLowerCase().includes(kw) ||
        (t.style_lock_text || "").toLowerCase().includes(kw) ||
        (t.camera_lens || "").toLowerCase().includes(kw) ||
        catMeta.label.toLowerCase().includes(kw)
      );
    });

    const list = [...rawList].sort((a, z) => Number(Boolean(z.pinned)) - Number(Boolean(a.pinned)));

    const countEl = $id("hhd-style-count");
    if (countEl) countEl.textContent = `${list.length}`;

    if (list.length === 0) {
      grid.innerHTML = `<div class="hint" style="grid-column:1/-1;padding:18px;text-align:center;">Không tìm thấy hồ sơ phong cách phù hợp.</div>`;
      syncStudioInspector();
      renderActiveStudioMonitor();
      return;
    }

    grid.innerHTML = list
      .map((t) => {
        const isSel = t.template_id === b.state.selectedTemplateId;
        const catMeta = b.getCategoryMeta(b.resolveStyleCategory(t));
        const colors = Array.isArray(t.palette_colors) && t.palette_colors.length ? t.palette_colors : ["#10b981", "#0284c7", "#f59e0b", "#f8fafc"];
        const bgGrad = buildBannerGradient(colors);
        const shortLens = (t.camera_lens || "35mm Cinema").split(",")[0].trim();
        const lutShort = t.post_enabled !== false ? GRADE_SHORT_LABELS[t.post_grade_preset] || "" : "";
        const thumbHtml = t.preview_ref
          ? `<img class="lookbook-thumb" src="/api/hhd/studio/media/${encodeURIComponent(t.preview_ref)}" alt="${esc(t.name)}" loading="lazy">`
          : "";
        const dotsHtml = colors
          .slice(0, 4)
          .map((c) => `<span style="background:${esc(c)};"></span>`)
          .join("");

        return `
        <div class="studio-lookbook-card ${isSel ? "selected" : ""}" data-tpl-id="${esc(t.template_id)}">
          <div class="studio-lookbook-banner" style="background:${esc(bgGrad)};">
            ${thumbHtml}
            <div class="studio-banner-top">
              <span class="hhd-tag cat" style="background:rgba(9,14,23,0.75);backdrop-filter:blur(4px);">${esc(catMeta.short)}</span>
              <button type="button" class="studio-pin-btn ${t.pinned ? "pinned" : ""}" data-pin-id="${esc(t.template_id)}" title="Ghim phong cách này lên đầu">
                ${t.pinned ? "★ Ghim" : "☆"}
              </button>
            </div>
            <span class="studio-lens-badge" title="${esc(t.camera_lens || "")}">🎥 ${esc(shortLens)}</span>
            <div class="studio-swatch-dots" title="Bảng màu Color Grading">${dotsHtml}</div>
          </div>
          <div class="studio-lookbook-body">
            <h4>
              <span>${esc(t.name)}</span>
              ${isSel ? `<span style="color:#34d399;font-size:11.5px;flex-shrink:0;">✔ Đang dùng</span>` : ""}
            </h4>
            <p>${esc(t.style_lock_text || "Chưa có mô tả chất liệu")}</p>
            <div class="hhd-pill-row">
              ${t.camera_enabled !== false ? `<span class="hhd-tag">🎥 DOP</span>` : ""}
              ${t.lighting_enabled !== false ? `<span class="hhd-tag">💡 Light</span>` : ""}
              ${lutShort ? `<span class="hhd-tag" style="background:rgba(192,132,252,0.18);color:#e9d5ff;">🎞 ${esc(lutShort)}</span>` : ""}
              ${t.char_lock_enabled && t.char_lock_text ? `<span class="hhd-tag char">🎭 Char</span>` : ""}
            </div>
          </div>
        </div>`;
      })
      .join("");

    grid.querySelectorAll(".studio-lookbook-card").forEach((card) => {
      card.onclick = (ev) => {
        if (ev.target.closest(".studio-pin-btn")) return;
        b.state.selectedTemplateId = card.dataset.tplId;
        renderLookbookGrid();
        syncStudioInspector();
        renderActiveStudioMonitor();
        syncStoryboardToRawTextarea();
      };
    });

    grid.querySelectorAll(".studio-pin-btn").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const id = btn.dataset.pinId;
        const tpl = (b.state.templates || []).find((x) => x.template_id === id);
        if (!tpl) return;
        try {
          const res = await apiJson("/api/hhd/style-templates", "POST", { ...tpl, pinned: !tpl.pinned });
          b.state.templates = res.templates || [];
          renderLookbookGrid();
          toast(res.template.pinned ? `★ Đã ghim "${tpl.name}" lên đầu Lookbook!` : `Đã bỏ ghim "${tpl.name}".`);
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    syncStudioInspector();
    renderActiveStudioMonitor();
  }

  function syncStudioInspector() {
    const b = bridge();
    if (!b || !$id("hhd-tpl-name")) return;
    ensureCategorySelectPopulated();
    const tpl = b.getSelectedTemplate();

    if (!tpl) {
      $id("hhd-tpl-name").value = "";
      if ($id("hhd-tpl-cat")) $id("hhd-tpl-cat").value = "custom";
      $id("hhd-tpl-style").value = "";
      $id("hhd-tpl-char").value = "";
      if ($id("hhd-tpl-bg")) $id("hhd-tpl-bg").value = "";
      $id("hhd-tpl-neg").value = "";
      if ($id("studio-cam-enabled")) $id("studio-cam-enabled").checked = true;
      if ($id("studio-cam-lens")) $id("studio-cam-lens").value = "";
      if ($id("studio-cam-move")) $id("studio-cam-move").value = "";
      if ($id("studio-cam-fps")) $id("studio-cam-fps").value = "24fps cinematic motion blur";
      if ($id("studio-light-enabled")) $id("studio-light-enabled").checked = true;
      if ($id("studio-light-mood")) $id("studio-light-mood").value = "";
      if ($id("studio-color-text")) $id("studio-color-text").value = "";
      if ($id("studio-motion-enabled")) $id("studio-motion-enabled").checked = true;
      if ($id("studio-motion-text")) $id("studio-motion-text").value = "";
      if ($id("studio-post-enabled")) $id("studio-post-enabled").checked = true;
      if ($id("studio-post-grade")) $id("studio-post-grade").value = "none";
      if ($id("studio-sub-preset")) $id("studio-sub-preset").value = "tiktok_gold";
      if ($id("studio-post-grain")) $id("studio-post-grain").checked = false;
      if ($id("studio-post-letterbox")) $id("studio-post-letterbox").checked = false;
      return;
    }

    $id("hhd-tpl-name").value = tpl.name || "";
    if ($id("hhd-tpl-cat")) $id("hhd-tpl-cat").value = b.resolveStyleCategory(tpl);
    $id("hhd-tpl-style").value = tpl.style_lock_text || "";
    $id("hhd-tpl-char").value = tpl.char_lock_text || "";
    if ($id("hhd-tpl-bg")) $id("hhd-tpl-bg").value = tpl.bg_lock_text || "";
    $id("hhd-tpl-neg").value = tpl.negative_text || "";

    if ($id("studio-cam-enabled")) $id("studio-cam-enabled").checked = tpl.camera_enabled !== false;
    if ($id("studio-cam-lens")) $id("studio-cam-lens").value = tpl.camera_lens || "";
    if ($id("studio-cam-move")) $id("studio-cam-move").value = tpl.camera_movement || "";
    if ($id("studio-cam-fps")) $id("studio-cam-fps").value = tpl.camera_fps || "";

    if ($id("studio-light-enabled")) $id("studio-light-enabled").checked = tpl.lighting_enabled !== false;
    if ($id("studio-light-mood")) $id("studio-light-mood").value = tpl.lighting_mood || "";
    if ($id("studio-color-text")) $id("studio-color-text").value = tpl.color_palette_text || "";

    const cols = Array.isArray(tpl.palette_colors) ? tpl.palette_colors : [];
    const defCols = ["#10b981", "#0284c7", "#f59e0b", "#f8fafc"];
    ["studio-c1", "studio-c2", "studio-c3", "studio-c4"].forEach((cid, idx) => {
      const el = $id(cid);
      const hex = cols[idx] || defCols[idx];
      if (el && /^#[0-9a-fA-F]{6}$/.test(hex)) el.value = hex;
    });

    if ($id("studio-motion-enabled")) $id("studio-motion-enabled").checked = tpl.motion_enabled !== false;
    if ($id("studio-motion-text")) $id("studio-motion-text").value = tpl.motion_lock_text || "";

    if ($id("studio-post-enabled")) $id("studio-post-enabled").checked = tpl.post_enabled !== false;
    if ($id("studio-post-grade")) $id("studio-post-grade").value = tpl.post_grade_preset || "none";
    if ($id("studio-sub-preset")) $id("studio-sub-preset").value = tpl.default_sub_preset || "tiktok_gold";
    if ($id("studio-post-grain")) $id("studio-post-grain").checked = Boolean(tpl.post_film_grain);
    if ($id("studio-post-letterbox")) $id("studio-post-letterbox").checked = Boolean(tpl.post_letterbox);
  }

  function resetNewTemplateForm() {
    renderLookbookGrid();
    syncStudioInspector();
    switchDepartment("lookbook");
    if ($id("hhd-tpl-name")) $id("hhd-tpl-name").focus();
  }

  function collectStudioTemplateFields() {
    const bgTxt = ($id("hhd-tpl-bg") && $id("hhd-tpl-bg").value.trim()) || "";
    const motionTxt = ($id("studio-motion-text") && $id("studio-motion-text").value.trim()) || "";
    const palette = ["studio-c1", "studio-c2", "studio-c3", "studio-c4"]
      .map((id) => ($id(id) && $id(id).value) || "")
      .filter(Boolean);

    return {
      bg_lock_enabled: Boolean(bgTxt),
      bg_lock_text: bgTxt,
      camera_enabled: $id("studio-cam-enabled") ? $id("studio-cam-enabled").checked : true,
      camera_lens: ($id("studio-cam-lens") && $id("studio-cam-lens").value.trim()) || "",
      camera_movement: ($id("studio-cam-move") && $id("studio-cam-move").value.trim()) || "",
      camera_fps: ($id("studio-cam-fps") && $id("studio-cam-fps").value.trim()) || "",
      lighting_enabled: $id("studio-light-enabled") ? $id("studio-light-enabled").checked : true,
      lighting_mood: ($id("studio-light-mood") && $id("studio-light-mood").value.trim()) || "",
      color_palette_text: ($id("studio-color-text") && $id("studio-color-text").value.trim()) || "",
      palette_colors: palette,
      motion_enabled: $id("studio-motion-enabled") ? $id("studio-motion-enabled").checked : true,
      motion_lock_text: motionTxt,
      post_enabled: $id("studio-post-enabled") ? $id("studio-post-enabled").checked : true,
      post_grade_preset: ($id("studio-post-grade") && $id("studio-post-grade").value) || "none",
      default_sub_preset: ($id("studio-sub-preset") && $id("studio-sub-preset").value) || "tiktok_gold",
      post_film_grain: $id("studio-post-grain") ? $id("studio-post-grain").checked : false,
      post_letterbox: $id("studio-post-letterbox") ? $id("studio-post-letterbox").checked : false,
    };
  }

  // ===========================================================================
  // 3. DIỄN VIÊN + CHARACTER SHEET 3 GÓC + THỬ ĐỒ NHANH GIỮ MẶT GỐC
  // ===========================================================================

  function renderCastingBank() {
    const b = bridge();
    const wrap = $id("hhd-char-list");
    if (!b || !wrap) return;

    const chars = b.state.characters || [];
    const selIds = b.state.selectedCharIds;
    const countEl = $id("hhd-char-count");
    if (countEl) {
      countEl.textContent = selIds.size > 0 ? `${selIds.size}/${chars.length}` : `${chars.length}`;
    }

    let bulkBar = $id("hhd-char-bulk-bar");
    if (!bulkBar && wrap.parentElement) {
      bulkBar = document.createElement("div");
      bulkBar.id = "hhd-char-bulk-bar";
      bulkBar.style.cssText = "display:flex;gap:6px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:8px;";
      wrap.parentElement.insertBefore(bulkBar, wrap);
    }
    if (bulkBar) {
      if (!chars.length) {
        bulkBar.innerHTML = "";
      } else {
        const selCnt = selIds.size;
        const allSelected = selCnt > 0 && chars.every((c) => selIds.has(c.id));
        bulkBar.innerHTML = `
          <button type="button" class="btn secondary" id="hhd-char-sel-all-btn" style="padding:4px 9px;font-size:11.5px;">
            ${allSelected ? "☐ Bỏ chọn tất cả" : "☑ Chọn tất cả diễn viên"}
          </button>
          <button type="button" class="btn secondary" id="hhd-char-del-sel-btn" ${selCnt === 0 ? "disabled" : ""}
            style="padding:4px 10px;font-size:11.5px;border-color:rgba(239,68,68,0.55);color:${selCnt > 0 ? "#fecaca" : "#94a3b8"};background:${selCnt > 0 ? "rgba(185,28,28,0.28)" : "transparent"};font-weight:700;">
            🗑 Xóa đã chọn${selCnt > 0 ? ` (${selCnt})` : ""}
          </button>
        `;
        $id("hhd-char-sel-all-btn").onclick = () => {
          if (allSelected) selIds.clear();
          else chars.forEach((c) => selIds.add(c.id));
          renderCastingBank();
          renderActiveStudioMonitor();
          renderStoryboardList();
        };
        $id("hhd-char-del-sel-btn").onclick = async () => {
          const ids = Array.from(selIds);
          if (!ids.length || !confirm(`Xóa vĩnh viễn ${ids.length} diễn viên đã chọn khỏi Ngân hàng?`)) return;
          try {
            const res = await apiJson("/api/hhd/character-bank/delete-selected", "POST", { ids });
            b.state.characters = res.characters || [];
            selIds.clear();
            renderCastingBank();
            renderActiveStudioMonitor();
            renderStoryboardList();
            toast(`✅ Đã xóa ${res.deleted || ids.length} diễn viên!`);
          } catch (e) {
            toast(e.message, true);
          }
        };
      }
    }

    if (chars.length === 0) {
      wrap.innerHTML = `<div class="hint" style="grid-column:1/-1;padding:14px;">Chưa có diễn viên nào. Nhập tên + phục trang ở trên rồi bấm <b>🕺 Vẽ Sheet 3 Góc</b> để tạo diễn viên chuẩn 99.9% mọi góc quay!</div>`;
      renderActiveStudioMonitor();
      return;
    }

    wrap.innerHTML = chars
      .map((c) => {
        const checked = selIds.has(c.id);
        const { ref: activeRef, outfit: outfitNow } = resolveCharRefAndOutfit(c);
        const imgSrc = activeRef ? `/api/refs/${encodeURIComponent(activeRef)}` : "/static/k94_logo.png";
        const wardrobes =
          Array.isArray(c.wardrobes) && c.wardrobes.length
            ? c.wardrobes
            : c.clothing
            ? [{ id: "w_default", label: "Mặc định", clothing: c.clothing }]
            : [];
        const activeWid = c.active_wardrobe_id || (wardrobes[0] && wardrobes[0].id) || "";

        const wOpts = wardrobes.length
          ? wardrobes
              .map(
                (w) =>
                  `<option value="${esc(w.id)}" ${w.id === activeWid ? "selected" : ""}>👗 ${esc(w.label)}${w.ref ? " (Đã thử đồ)" : ""}: ${esc((w.clothing || "").slice(0, 28))}</option>`
              )
              .join("")
          : `<option value="">👗 Chưa khai báo phục trang</option>`;

        const aliasesArr = Array.isArray(c.aliases) ? c.aliases.filter(Boolean) : [];
        const aliasesLabel = aliasesArr.length ? `🎯 Biệt danh: ${aliasesArr.join(", ")}` : "";

        return `
        <div class="hhd-char-card ${checked ? "checked" : ""}" data-char-id="${esc(c.id)}" style="align-items:flex-start;flex-direction:column;gap:6px;">
          <div style="display:flex;align-items:center;gap:9px;width:100%;">
            <img src="${imgSrc}" alt="${esc(c.name)}" style="${activeRef ? "" : "opacity:0.45;filter:grayscale(0.6);"}">
            <div class="hhd-char-meta">
              <strong>${checked ? "☑ " : "☐ "}${esc(c.name)}</strong>
              <small>${esc(c.tag)} ${c.is_3view_sheet ? "· ✨ Sheet 5 Góc" : activeRef ? "" : "· Chưa có ảnh"}</small>
              ${aliasesLabel ? `<span style="font-size:10px;color:#6ee7b7;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(aliasesLabel)}">${esc(aliasesLabel)}</span>` : ""}
              <span style="font-size:10.5px;color:#94a3b8;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(outfitNow)}">
                ${esc(outfitNow || "Chưa mô tả trang phục")}
              </span>
            </div>
            <button type="button" class="studio-mini-icon-btn studio-edit-aliases-btn" data-cid="${esc(c.id)}" title="Sửa biệt danh / tên gọi tự bắt trong Prompt" style="padding:2px 6px;font-size:10.5px;">🎯 Tên</button>
            <button type="button" class="icon-btn hhd-del-char" data-del-id="${esc(c.id)}" title="Xóa diễn viên" style="font-size:12px;">✕</button>
          </div>
          <div class="studio-char-wardrobe" style="width:100%;">
            <select class="studio-wardrobe-sel" data-cid="${esc(c.id)}" title="Đổi trang phục cho diễn viên này">${wOpts}</select>
            <button type="button" class="studio-mini-icon-btn studio-add-outfit-btn" data-cid="${esc(c.id)}" title="Thêm bộ phục trang mới vào tủ đồ">＋ Đồ</button>
          </div>
          <div style="display:flex;gap:4px;width:100%;flex-wrap:wrap;">
            <button type="button" class="studio-mini-icon-btn studio-3view-char-btn" data-cid="${esc(c.id)}" style="flex:1;border-color:rgba(168,85,247,0.5);color:#e9d5ff;background:rgba(124,58,237,0.2);" title="Dựng Character Sheet 5 Góc Điện Ảnh (Chính diện nửa người · Nửa mặt trái · Nửa mặt phải · Toàn thân chính diện · Toàn thân sau lưng) giữ nguyên khuôn mặt gốc">
              ✨ Sheet 5 Góc
            </button>
            <button type="button" class="studio-mini-icon-btn studio-tryon-char-btn" data-cid="${esc(c.id)}" data-wid="${esc(activeWid)}" style="flex:1;border-color:rgba(251,191,36,0.45);color:#fde68a;background:rgba(217,119,6,0.18);" title="Thử bộ đồ đang chọn lên người diễn viên này (Giữ 100% khuôn mặt gốc)">
              🪄 Thử Đồ
            </button>
            <button type="button" class="studio-mini-icon-btn studio-gen-char-btn" data-cid="${esc(c.id)}" title="Vẽ lại chân dung cận mặt">
              ✨ Mặt
            </button>
          </div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".hhd-char-card").forEach((el) => {
      el.onclick = (ev) => {
        if (
          ev.target.closest(".hhd-del-char") ||
          ev.target.closest(".studio-edit-aliases-btn") ||
          ev.target.closest(".studio-wardrobe-sel") ||
          ev.target.closest(".studio-add-outfit-btn") ||
          ev.target.closest(".studio-gen-char-btn") ||
          ev.target.closest(".studio-3view-char-btn") ||
          ev.target.closest(".studio-tryon-char-btn")
        ) {
          return;
        }
        const id = el.dataset.charId;
        if (selIds.has(id)) selIds.delete(id);
        else selIds.add(id);
        renderCastingBank();
        renderActiveStudioMonitor();
        renderStoryboardList();
      };
    });

    wrap.querySelectorAll(".studio-edit-aliases-btn").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const cid = btn.dataset.cid;
        const charObj = (b.state.characters || []).find((x) => x.id === cid);
        if (!charObj) return;
        const curAliases = Array.isArray(charObj.aliases) ? charObj.aliases.join(", ") : "";
        const nextVal = prompt(
          `Nhập các tên gọi khác / biệt danh cho "${charObj.name}" (phân cách bằng dấu phẩy).\nKhi câu Prompt nhắc tới tên chính, @${charObj.tag} hoặc một trong các biệt danh này, tool sẽ tự rút ảnh của ${charObj.name} từ Kho:`,
          curAliases
        );
        if (nextVal === null) return;
        try {
          const res = await apiJson("/api/hhd/character-bank/aliases", "POST", {
            id: cid,
            aliases: nextVal,
          });
          b.state.characters = res.characters || [];
          renderCastingBank();
          if (typeof b.refreshAutoCharBars === "function") b.refreshAutoCharBars();
          toast(`🎯 Đã lưu biệt danh tự bắt cho "${charObj.name}"!`);
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    wrap.querySelectorAll(".hhd-del-char").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const id = btn.dataset.delId;
        try {
          const res = await apiJson(`/api/hhd/character-bank/${encodeURIComponent(id)}`, "DELETE");
          b.state.characters = res.characters || [];
          selIds.delete(id);
          renderCastingBank();
          renderActiveStudioMonitor();
          renderStoryboardList();
          toast("Đã xóa diễn viên khỏi Ngân hàng.");
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    wrap.querySelectorAll(".studio-wardrobe-sel").forEach((sel) => {
      sel.onchange = async (ev) => {
        ev.stopPropagation();
        const cid = sel.dataset.cid;
        const wid = sel.value;
        if (!wid) return;
        try {
          const res = await apiJson("/api/hhd/studio/character-wardrobe", "POST", {
            char_id: cid,
            action: "select",
            wardrobe_id: wid,
          });
          b.state.characters = res.characters || [];
          renderCastingBank();
          renderActiveStudioMonitor();
          syncStoryboardToRawTextarea();
          toast("👗 Đã đổi phục trang (và tự đồng bộ ảnh tham chiếu bộ đồ)!");
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    wrap.querySelectorAll(".studio-add-outfit-btn").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const cid = btn.dataset.cid;
        if (window.HHDContextMenu && typeof window.HHDContextMenu.openAddWardrobeModal === "function") {
          window.HHDContextMenu.openAddWardrobeModal(cid);
          return;
        }
        const label = prompt("Nhập tên bộ phục trang mới (VD: Giáp Tướng Quân / Vest Tổng Tài / Áo Bà Ba):", "Bộ đồ mới");
        if (!label) return;
        const clothing = prompt("Nhập mô tả trang phục & phụ kiện chi tiết:", "");
        if (!clothing || !clothing.trim()) return;
        try {
          const res = await apiJson("/api/hhd/studio/character-wardrobe", "POST", {
            char_id: cid,
            action: "add",
            label: label.trim(),
            clothing: clothing.trim(),
          });
          b.state.characters = res.characters || [];
          renderCastingBank();
          renderActiveStudioMonitor();
          syncStoryboardToRawTextarea();
          toast(`👗 Đã thêm "${label.trim()}"! Bấm nút "🪄 Thử Đồ" để Muse mặc bộ đồ này lên đúng khuôn mặt gốc của diễn viên.`);
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    wrap.querySelectorAll(".studio-gen-char-btn").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        await triggerMuseConceptGen("character", btn.dataset.cid, btn, "portrait", "");
      };
    });

    wrap.querySelectorAll(".studio-3view-char-btn").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        await triggerMuseConceptGen("character", btn.dataset.cid, btn, "turnaround_3view", "");
      };
    });

    wrap.querySelectorAll(".studio-tryon-char-btn").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        await triggerMuseConceptGen("character", btn.dataset.cid, btn, "wardrobe_tryon", btn.dataset.wid || "");
      };
    });

    renderActiveStudioMonitor();
  }

  // ===========================================================================
  // 4. KHO BỐI CẢNH CỐ ĐỊNH & ĐỒNG BỘ SANG AUTO-MOVIE / VOICE -> VIDEO
  // ===========================================================================

  async function loadSetBank() {
    try {
      const res = await apiJson("/api/hhd/studio/set-bank");
      studioState.sets = res.sets || [];
      renderSetBank();
      renderCrossTabSetPickers();
      renderStoryboardList();
    } catch (e) {
      console.warn("[FilmStudio] loadSetBank warning:", e);
    }
  }

  function renderCrossTabSetPickers() {
    const targets = [
      { wrapId: "hhd-vs-bank-sets", cls: "hhd-vs-set-chk" },
      { wrapId: "hhd-am-bank-sets", cls: "hhd-am-set-chk" },
    ];
    targets.forEach(({ wrapId, cls }) => {
      const wrap = $id(wrapId);
      if (!wrap) return;
      const prevChecked = new Set(
        Array.from(wrap.querySelectorAll(`.${cls}:checked`)).map((el) => el.value)
      );
      if (!studioState.sets.length) {
        wrap.innerHTML = `<span class="hint" style="margin:0;">Chưa có bối cảnh cố định nào.</span>`;
        return;
      }
      wrap.innerHTML = studioState.sets
        .map(
          (s) => `
          <label class="studio-set-chk-pill" title="${esc(s.architecture || "")}">
            <input type="checkbox" class="${cls}" value="${esc(s.id)}" ${prevChecked.has(s.id) ? "checked" : ""}>
            <span>🏛 ${esc(s.name)} ${s.ref ? "📷" : ""}</span>
          </label>`
        )
        .join("");
    });
  }

  function renderSetBank() {
    const wrap = $id("studio-set-list");
    const cntEl = $id("studio-set-count");
    if (cntEl) {
      cntEl.textContent =
        studioState.selectedSetIds.size > 0
          ? `${studioState.selectedSetIds.size}/${studioState.sets.length}`
          : `${studioState.sets.length}`;
    }
    if (!wrap) return;

    if (studioState.sets.length === 0) {
      wrap.innerHTML = `<div class="hint" style="grid-column:1/-1;padding:14px;">Chưa có bối cảnh nào trong Kho Phim Trường.</div>`;
      renderActiveStudioMonitor();
      return;
    }

    wrap.innerHTML = studioState.sets
      .map((s) => {
        const checked = studioState.selectedSetIds.has(s.id);
        const thumb = s.ref
          ? `<img class="studio-set-thumb" src="/api/refs/${encodeURIComponent(s.ref)}" alt="${esc(s.name)}">`
          : `<div class="studio-set-thumb" title="Chưa có ảnh Set Plate — bấm ✨ Vẽ Muse để tạo ảnh bối cảnh gốc">🏛</div>`;
        return `
        <div class="studio-set-card ${checked ? "checked" : ""}" data-set-id="${esc(s.id)}">
          <div class="studio-set-top">
            ${thumb}
            <div style="flex:1;min-width:0;">
              <strong style="display:block;font-size:12.5px;color:#f8fafc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                ${checked ? "☑ " : "☐ "}${esc(s.name)}
              </strong>
              <small style="color:#38bdf8;font-family:Consolas,monospace;font-size:10.5px;">
                ${esc(s.tag)} ${s.ref ? "· Có ảnh Set Plate" : "· Khóa kiến trúc"}
              </small>
              ${s.lighting_time ? `<span style="display:block;font-size:10.5px;color:#fde68a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">💡 ${esc(s.lighting_time)}</span>` : ""}
            </div>
            <button type="button" class="icon-btn studio-del-set" data-del-set="${esc(s.id)}" title="Xóa bối cảnh" style="font-size:12px;">✕</button>
          </div>
          <div style="font-size:11px;color:#94a3b8;line-height:1.35;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">
            ${esc(s.architecture || "")}
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <button type="button" class="studio-mini-icon-btn studio-edit-set" data-edit-set="${esc(s.id)}">✎ Sửa</button>
            <button type="button" class="studio-mini-icon-btn studio-gen-set" data-gen-set="${esc(s.id)}" title="Nhờ Muse vẽ ảnh Bối cảnh rỗng (Empty Set Plate) theo Phong cách đang chọn">
              ✨ Vẽ ảnh Bối cảnh Muse
            </button>
          </div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".studio-set-card").forEach((card) => {
      card.onclick = (ev) => {
        if (
          ev.target.closest(".studio-del-set") ||
          ev.target.closest(".studio-edit-set") ||
          ev.target.closest(".studio-gen-set")
        ) {
          return;
        }
        const id = card.dataset.setId;
        if (studioState.selectedSetIds.has(id)) studioState.selectedSetIds.delete(id);
        else studioState.selectedSetIds.add(id);
        renderSetBank();
        renderActiveStudioMonitor();
        syncStoryboardToRawTextarea();
      };
    });

    wrap.querySelectorAll(".studio-del-set").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const id = btn.dataset.delSet;
        if (!confirm("Xóa bối cảnh này khỏi Kho Phim Trường?")) return;
        try {
          const res = await apiJson(`/api/hhd/studio/set-bank/${encodeURIComponent(id)}`, "DELETE");
          studioState.sets = res.sets || [];
          studioState.selectedSetIds.delete(id);
          renderSetBank();
          renderCrossTabSetPickers();
          renderStoryboardList();
          toast("Đã xóa bối cảnh.");
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    wrap.querySelectorAll(".studio-edit-set").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        const st = studioState.sets.find((x) => x.id === btn.dataset.editSet);
        if (!st) return;
        $id("studio-set-name").value = st.name || "";
        $id("studio-set-name").dataset.editingId = st.id;
        $id("studio-set-tag").value = st.tag || "";
        $id("studio-set-arch").value = st.architecture || "";
        $id("studio-set-light").value = st.lighting_time || "";
        $id("studio-set-name").focus();
        toast(`Đang nạp "${st.name}" lên khung chỉnh sửa bối cảnh.`);
      };
    });

    wrap.querySelectorAll(".studio-gen-set").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        await triggerMuseConceptGen("set", btn.dataset.genSet, btn, "portrait", "");
      };
    });

    renderActiveStudioMonitor();
  }

  // ===========================================================================
  // 5. BẢNG STORYBOARD TRỰC QUAN & AI ĐẠO DIỄN ĐA BỐI CẢNH
  // ===========================================================================

  function buildSingleCardCorePrompt(card, ratio) {
    const shotMeta = SHOT_OPTIONS.find((x) => x.id === card.shot_type);
    const shotPrefix = shotMeta ? shotMeta.label.replace(/^[^\s]+\s/, "") : "Cinematic shot";
    const segs = [`Create an exactly 10-second cinematic scene (${shotPrefix}), aspect ratio ${ratio}.`];
    if (card.s02) segs.push(`0–2 seconds: ${card.s02.trim()}`);
    if (card.s25) segs.push(`2–5 seconds: ${card.s25.trim()}`);
    if (card.s58) segs.push(`5–8 seconds: ${card.s58.trim()}`);
    if (card.s810) segs.push(`8–10 seconds: ${card.s810.trim()}`);
    if (card.end_frame) segs.push(`End frame: ${card.end_frame.trim()}`);
    segs.push("No subtitles, no watermark, natural physics.");
    return segs.join(" ");
  }

  function buildSceneItemsForQueue() {
    const b = bridge();
    if (!b || !studioState.storyboardCards.length) return null;
    const tpl = b.getSelectedTemplate();
    const ratio = ($id("hhd-compose-ratio") && $id("hhd-compose-ratio").value) || "9:16";
    const allChars = b.state.characters || [];

    return studioState.storyboardCards
      .map((card) => {
        const core = buildSingleCardCorePrompt(card, ratio);
        const cardChars = Array.isArray(card.char_ids)
          ? allChars.filter((c) => card.char_ids.includes(c.id))
          : b.getSelectedCharacters();
        const cardSets = card.set_id
          ? studioState.sets.filter((s) => s.id === card.set_id)
          : getSelectedSets();
        return compilePromptAndRefsForScene(core, tpl, cardChars, cardSets, "");
      })
      .filter((x) => x.prompt);
  }

  function syncStoryboardToRawTextarea() {
    const outBox = $id("hhd-composed-prompts");
    const totalEl = $id("studio-sb-total");
    if (!outBox) return;

    if (!studioState.storyboardCards.length) {
      const linesCnt = outBox.value
        .split(/\r?\n/)
        .map((x) => x.trim())
        .filter(Boolean).length;
      if (totalEl) totalEl.textContent = String(linesCnt);
      return;
    }

    const items = buildSceneItemsForQueue() || [];
    outBox.value = items.map((it) => it.prompt).join("\n");
    if (totalEl) totalEl.textContent = String(items.length);
  }

  function renderStoryboardList() {
    const wrap = $id("studio-storyboard-list");
    const b = bridge();
    if (!wrap || !b) return;

    const allChars = b.state.characters || [];
    const cards = studioState.storyboardCards;

    if (!cards.length) {
      wrap.innerHTML = `
        <div class="hint" style="padding:16px;text-align:center;border:1px dashed rgba(148,163,184,0.28);border-radius:10px;background:rgba(9,14,23,0.45);">
          🎬 Bảng Storyboard đang chờ kịch bản!<br>
          Nhập cốt truyện vào ô <b>🧠 AI Đạo Diễn Phân Cảnh Tự Động</b> ở trên rồi bấm nút để AI tự chia cảnh 10s, hoặc bấm <b>＋ Thêm thẻ cảnh</b> để tự dựng từng cảnh.
        </div>`;
      syncStoryboardToRawTextarea();
      return;
    }

    wrap.innerHTML = cards
      .map((card, idx) => {
        const shotOpts = SHOT_OPTIONS.map(
          (o) => `<option value="${esc(o.id)}" ${o.id === card.shot_type ? "selected" : ""}>${esc(o.label)}</option>`
        ).join("");
        const setOpts =
          `<option value="">🏛 Bối cảnh: Theo lựa chọn chung / Tự do</option>` +
          studioState.sets
            .map(
              (s) =>
                `<option value="${esc(s.id)}" ${s.id === card.set_id ? "selected" : ""}>🏛 ${esc(s.name)} (${esc(s.tag)})</option>`
            )
            .join("");

        const actorPills = allChars.length
          ? allChars
              .map((c) => {
                const isOn = Array.isArray(card.char_ids) && card.char_ids.includes(c.id);
                return `<button type="button" class="studio-sb-actor-pill ${isOn ? "on" : ""}" data-sb-idx="${idx}" data-cid="${esc(c.id)}">${isOn ? "☑ " : "＋ "}${esc(c.name)}</button>`;
              })
              .join("")
          : `<span style="font-size:10.5px;color:#64748b;">(Chưa có diễn viên trong Ngân hàng)</span>`;

        return `
        <div class="studio-sb-card" data-sb-card="${idx}">
          <div class="studio-sb-head">
            <span class="studio-sb-num">🎬 CẢNH #${idx + 1} · 10 GIÂY</span>
            <div style="display:flex;gap:4px;">
              <button type="button" class="studio-mini-icon-btn sb-up" data-idx="${idx}" ${idx === 0 ? "disabled" : ""} title="Đẩy cảnh lên">↑</button>
              <button type="button" class="studio-mini-icon-btn sb-down" data-idx="${idx}" ${idx === cards.length - 1 ? "disabled" : ""} title="Đẩy cảnh xuống">↓</button>
              <button type="button" class="studio-mini-icon-btn sb-dup" data-idx="${idx}" title="Nhân bản cảnh này">⧉</button>
              <button type="button" class="studio-mini-icon-btn sb-del" data-idx="${idx}" style="border-color:rgba(239,68,68,0.45);color:#fca5a5;" title="Xóa cảnh này">✕</button>
            </div>
          </div>

          <div class="studio-sb-meta-row">
            <select class="sb-shot-sel" data-idx="${idx}" title="Ngôn ngữ Góc máy của cảnh này">${shotOpts}</select>
            <select class="sb-set-sel" data-idx="${idx}" title="Bối cảnh Phim Trường riêng của cảnh này">${setOpts}</select>
          </div>

          <div class="studio-sb-actors">
            <span style="font-size:10.5px;color:#94a3b8;font-weight:700;">🎭 Diễn viên trong cảnh:</span>
            ${actorPills}
          </div>

          <div class="studio-sb-beats">
            <input class="sb-inp" data-idx="${idx}" data-field="s02" value="${esc(card.s02 || "")}" placeholder="0–2s: Mở cảnh...">
            <input class="sb-inp" data-idx="${idx}" data-field="s25" value="${esc(card.s25 || "")}" placeholder="2–5s: Hành động / thoại...">
            <input class="sb-inp" data-idx="${idx}" data-field="s58" value="${esc(card.s58 || "")}" placeholder="5–8s: Cao trào...">
            <input class="sb-inp" data-idx="${idx}" data-field="s810" value="${esc(card.s810 || "")}" placeholder="8–10s: Kết cảnh...">
          </div>
          <input class="sb-inp" data-idx="${idx}" data-field="end_frame" value="${esc(card.end_frame || "")}" placeholder="End frame: Khung hình cuối ổn định để nối sang cảnh #${idx + 2}..." style="height:27px;font-size:11px;padding:3px 7px;">
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".sb-shot-sel").forEach((sel) => {
      sel.onchange = () => {
        const c = studioState.storyboardCards[Number(sel.dataset.idx)];
        if (c) c.shot_type = sel.value;
        syncStoryboardToRawTextarea();
      };
    });

    wrap.querySelectorAll(".sb-set-sel").forEach((sel) => {
      sel.onchange = () => {
        const c = studioState.storyboardCards[Number(sel.dataset.idx)];
        if (c) c.set_id = sel.value;
        syncStoryboardToRawTextarea();
      };
    });

    wrap.querySelectorAll(".studio-sb-actor-pill").forEach((btn) => {
      btn.onclick = () => {
        const c = studioState.storyboardCards[Number(btn.dataset.sbIdx)];
        if (!c) return;
        const cid = btn.dataset.cid;
        c.char_ids = Array.isArray(c.char_ids) ? c.char_ids : [];
        if (c.char_ids.includes(cid)) {
          c.char_ids = c.char_ids.filter((x) => x !== cid);
        } else {
          c.char_ids.push(cid);
        }
        renderStoryboardList();
      };
    });

    wrap.querySelectorAll(".sb-inp").forEach((inp) => {
      inp.oninput = () => {
        const c = studioState.storyboardCards[Number(inp.dataset.idx)];
        if (c) c[inp.dataset.field] = inp.value;
        syncStoryboardToRawTextarea();
      };
    });

    wrap.querySelectorAll(".sb-up").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.idx);
        if (i <= 0) return;
        const tmp = studioState.storyboardCards[i - 1];
        studioState.storyboardCards[i - 1] = studioState.storyboardCards[i];
        studioState.storyboardCards[i] = tmp;
        renderStoryboardList();
      };
    });

    wrap.querySelectorAll(".sb-down").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.idx);
        if (i >= studioState.storyboardCards.length - 1) return;
        const tmp = studioState.storyboardCards[i + 1];
        studioState.storyboardCards[i + 1] = studioState.storyboardCards[i];
        studioState.storyboardCards[i] = tmp;
        renderStoryboardList();
      };
    });

    wrap.querySelectorAll(".sb-dup").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.idx);
        const orig = studioState.storyboardCards[i];
        if (!orig) return;
        studioState.storyboardCards.splice(i + 1, 0, JSON.parse(JSON.stringify(orig)));
        renderStoryboardList();
      };
    });

    wrap.querySelectorAll(".sb-del").forEach((btn) => {
      btn.onclick = () => {
        studioState.storyboardCards.splice(Number(btn.dataset.idx), 1);
        renderStoryboardList();
      };
    });

    syncStoryboardToRawTextarea();
  }

  function appendCardFromManualComposer() {
    const b = bridge();
    const s02 = ($id("hhd-s-02")?.value || "").trim();
    const s25 = ($id("hhd-s-25")?.value || "").trim();
    const s58 = ($id("hhd-s-58")?.value || "").trim();
    const s810 = ($id("hhd-s-810")?.value || "").trim();
    const sEnd = ($id("hhd-s-end")?.value || "").trim();

    if (!s02 && !s25 && !s58 && !s810) {
      return toast("Hãy nhập ít nhất 1 phân đoạn hành động theo mốc giây!", true);
    }

    const selChars = b ? b.getSelectedCharacters().map((c) => c.id) : [];
    const selSets = getSelectedSets();
    studioState.storyboardCards.push({
      shot_type: "medium_action",
      set_id: selSets[0] ? selSets[0].id : "",
      char_ids: selChars,
      s02,
      s25,
      s58,
      s810,
      end_frame: sEnd,
    });

    ["hhd-s-02", "hhd-s-25", "hhd-s-58", "hhd-s-810", "hhd-s-end"].forEach((id) => {
      if ($id(id)) $id(id).value = "";
    });
    switchStoryboardView("cards");
    renderStoryboardList();
    toast("🎬 Đã thêm thẻ cảnh 10s mới vào Bảng Storyboard!");
  }

  function switchStoryboardView(mode) {
    studioState.sbViewMode = mode;
    $id("studio-view-cards-btn")?.classList.toggle("active", mode === "cards");
    $id("studio-view-raw-btn")?.classList.toggle("active", mode === "raw");
    $id("studio-storyboard-list")?.classList.toggle("hidden", mode !== "cards");
    $id("hhd-composed-prompts")?.classList.toggle("hidden", mode !== "raw");
  }

  // ===========================================================================
  // 6. VẼ TRÊN MUSE IMAGE (3-VIEW SHEET / VIRTUAL TRY-ON / SET PLATE)
  // ===========================================================================

  async function triggerMuseConceptGen(targetType, targetId, btnEl, genVariant = "portrait", wardrobeId = "") {
    const b = bridge();
    const tpl = b ? b.getSelectedTemplate() : null;
    const ratio = ($id("hhd-compose-ratio") && $id("hhd-compose-ratio").value) || "9:16";
    const origLabel = btnEl ? btnEl.textContent : "";

    try {
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.textContent = "⏳ Đang gửi...";
      }
      const res = await apiJson("/api/hhd/studio/generate-ref-on-muse", "POST", {
        target_type: targetType,
        target_id: targetId,
        gen_variant: genVariant,
        wardrobe_id: wardrobeId,
        template_id: tpl ? tpl.template_id : "",
        ratio,
      });
      const msgMap = {
        turnaround_3view: "✨ Đã gửi lệnh vẽ Character Sheet 5 Góc Điện Ảnh (16:9) sang Muse Image! Vẽ xong sẽ tự gắn vào diễn viên.",
        turnaround_5view: "✨ Đã gửi lệnh vẽ Character Sheet 5 Góc Điện Ảnh (16:9) sang Muse Image! Vẽ xong sẽ tự gắn vào diễn viên.",
        wardrobe_tryon: "🪄 Đã gửi lệnh Thử Đồ Nhanh (khóa nguyên khuôn mặt gốc) sang Muse Image!",
        portrait: "🎨 Đã gửi lệnh vẽ phác thảo sang Muse Image! Vẽ xong sẽ tự động gắn ảnh.",
      };
      toast(msgMap[genVariant] || msgMap.portrait);
      if (typeof window.refreshState === "function") {
        try { window.refreshState(); } catch (_) {}
      }
      pollConceptWatcher(res.watch_id, targetType, btnEl, origLabel);
    } catch (e) {
      toast(e.message, true);
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = origLabel;
      }
    }
  }

  function pollConceptWatcher(watchId, targetType, btnEl, origLabel) {
    if (!watchId) return;
    const timer = setInterval(async () => {
      try {
        const st = await apiJson(`/api/hhd/studio/gen-status/${encodeURIComponent(watchId)}`);
        if (btnEl && st.status && !["done", "failed"].includes(st.status)) {
          btnEl.textContent = "⏳ Đang vẽ...";
        }
        if (st.status === "done") {
          clearInterval(timer);
          if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = origLabel || "✨ Xong";
          }
          const b = bridge();
          if (targetType === "set") {
            await loadSetBank();
          } else if (b && b.loadStylesAndChars) {
            await b.loadStylesAndChars();
          }
          toast("✅ Muse đã vẽ xong và tự động lưu ảnh vào Hồ sơ Phim Trường!");
        } else if (st.status === "failed") {
          clearInterval(timer);
          if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = origLabel || "✨ Vẽ lại";
          }
          toast(st.error || "Tác vụ vẽ ảnh trên Muse không thành công.", true);
        }
      } catch (_) {
        clearInterval(timer);
        if (btnEl) {
          btnEl.disabled = false;
          btnEl.textContent = origLabel || "✨ Vẽ";
        }
      }
    }, 3000);
  }

  // ===========================================================================
  // 7. MÀN HÌNH MONITOR TỔ QUAY & ĐỒNG BỘ KIỂU PHỤ ĐỀ TỰ ĐỘNG
  // ===========================================================================

  function renderActiveStudioMonitor() {
    const mon = $id("studio-active-monitor");
    const b = bridge();
    if (!mon || !b) return;

    const tpl = b.getSelectedTemplate();
    const chars = b.getSelectedCharacters();
    const sets = getSelectedSets();

    const styleName = tpl ? tpl.name : "Chưa chọn";
    const lensShort = tpl && tpl.camera_enabled !== false && tpl.camera_lens ? tpl.camera_lens.split(",")[0] : "Tắt DOP";
    const lutName = tpl && tpl.post_enabled !== false ? GRADE_SHORT_LABELS[tpl.post_grade_preset] || "Màu gốc" : "Màu gốc";
    const charLabel = chars.length ? chars.map((c) => c.name).join(", ") : "Chưa gắn";
    const setLabel = sets.length ? sets.map((s) => s.name).join(", ") : "Linh hoạt";

    mon.innerHTML = `
      <span class="studio-mon-badge">🎨 Style: <b>${esc(styleName)}</b></span>
      <span class="studio-mon-badge">🎥 DOP: <b>${esc(lensShort)}</b></span>
      <span class="studio-mon-badge">🎞 Hậu kỳ: <b style="color:#e9d5ff;">${esc(lutName)}</b></span>
      <span class="studio-mon-badge">🎭 Diễn viên (${chars.length}): <b style="color:#fbbf24;">${esc(charLabel)}</b></span>
      <span class="studio-mon-badge">🏛 Bối cảnh (${sets.length}): <b style="color:#38bdf8;">${esc(setLabel)}</b></span>
    `;
  }

  const SHOT_ARC_TEMPLATES = {
    cinema: {
      s02: "Wide establishing shot: Mở đại cảnh không gian phim trường, nhân vật xuất hiện nổi bật dưới ánh sáng chủ đạo",
      s25: "Medium tracking shot: Máy tiến mượt về trung cảnh, nhân vật thực hiện hành động chính với biểu cảm tự nhiên",
      s58: "Slow dolly push-in close-up: Đặc tả cận cảnh ánh mắt và cảm xúc cao trào, hậu cảnh xóa phông mịn",
      s810: "Composed cinematic hold: Máy quay dừng êm, nhân vật giữ ánh nhìn sâu lắng tạo nhịp nghỉ điện ảnh",
      sEnd: "Nhân vật đứng ổn định trong ánh sáng chính, bố cục sạch để nối mượt sang cảnh tiếp theo",
    },
    dialogue: {
      s02: "Medium two-shot: Thiết lập vị trí hai nhân vật đối diện nhau trong không gian bối cảnh",
      s25: "Over-the-shoulder shot (OTS): Góc máy qua vai tập trung vào nhân vật chính đang cất lời với biểu cảm chân thực",
      s58: "Tight reaction close-up: Cắt cận phản ứng ánh mắt và nét mặt lắng nghe đầy kịch tính",
      s810: "Subtle pull-back medium frame: Giữ bầu không khí căng thẳng tinh tế giữa hai nhân vật",
      sEnd: "Hai nhân vật giữ nguyên vị trí đối diện, ánh sáng và trang phục đồng nhất tuyệt đối",
    },
    action: {
      s02: "Dramatic low-angle wide shot: Góc máy thấp tôn dáng uy nghi của nhân vật giữa gió và sương mù",
      s25: "Fluid dynamic Steadicam tracking: Máy chạy bám sát chuyển động thân pháp / chiêu thức dứt khoát",
      s58: "High-impact slow-motion close-up: Khoảnh khắc tung chiêu cao trào, tà áo và tia sáng chuyển động vật lý chân thực",
      s810: "Sweeping orbit settle: Nhân vật thu thế vững chãi, tà áo khẽ đáp xuống",
      sEnd: "Tư thế đứng kiên định sau đòn thế, ánh mắt sắc lạnh nhìn thẳng phía trước",
    },
    wisdom: {
      s02: "Atmospheric wide shot: Khung cảnh thiên nhiên / làng quê yên bình dưới nắng ấm, giàu chiều sâu",
      s25: "Gentle side-tracking shot: Nhân vật bước đi chậm rãi, dáng vẻ trầm tư chiêm nghiệm cuộc sống",
      s58: "Warm backlit close-up: Ánh nắng chiều viền nhẹ qua mái tóc, nụ cười nhẹ thanh thản nơi khóe mắt",
      s810: "Quiet poetic horizon shot: Nhân vật dừng bước ngắm nhìn khoảng không rộng mở",
      sEnd: "Bóng lưng hoặc góc nghiêng tĩnh lặng của nhân vật hòa cùng nắng chiều êm dịu",
    },
  };

  // ===========================================================================
  // 8. MODAL AI STYLE CLONER
  // ===========================================================================

  function ensureClonerDialog() {
    let dlg = $id("studio-cloner-dialog");
    if (dlg) return dlg;

    dlg = document.createElement("dialog");
    dlg.id = "studio-cloner-dialog";
    dlg.style.maxWidth = "640px";
    dlg.style.width = "calc(100vw - 28px)";
    dlg.innerHTML = `
      <div class="modal" style="padding:20px 22px;">
        <div class="section-head" style="margin-bottom:10px;">
          <div>
            <span class="step">AI DNA</span>
            <h2 style="font-size:16.5px;color:#38bdf8;">🧬 AI Bóc Tách Hồ Sơ Phim Trường (Style Cloner)</h2>
          </div>
          <button type="button" class="icon-btn" id="studio-cloner-close">✕</button>
        </div>
        <p class="hint" style="margin-top:0;">
          Đưa <b>1–3 ảnh khung hình mẫu</b>, <b>file video MP4</b> hoặc <b>dán link TikTok / YouTube / Douyin đối thủ</b>: AI DOP sẽ giải mã trọn bộ <b>5 lớp Phim Trường (Chất liệu · Ống kính · Ánh sáng · Diễn xuất · Màu LUT &amp; Phụ đề)</b> và cắt ảnh Thumbnail lưu thẳng vào Lookbook!
        </p>

        <div class="studio-dept-tabs" style="grid-template-columns:1fr 1fr;margin-bottom:12px;">
          <button type="button" class="studio-dept-btn active" data-cmode="upload">📁 Ảnh Mẫu / Video MP4 (Hỗ trợ Ctrl+V)</button>
          <button type="button" class="studio-dept-btn" data-cmode="url">🔗 Dán Link Video Đối Thủ</button>
        </div>

        <div id="studio-cloner-upload-box">
          <div class="studio-dropzone" id="studio-cloner-dropzone">
            <div style="font-size:26px;margin-bottom:4px;">🎞️</div>
            <strong style="color:#f8fafc;font-size:13px;">Nhấp chọn tệp, Kéo thả vào đây, hoặc bấm Ctrl+V để dán ảnh chụp màn hình</strong>
            <div class="hint" style="margin-top:4px;">Hỗ trợ PNG, JPG, WebP (tối đa 3 ảnh) hoặc Video MP4/MOV/WebM</div>
            <input type="file" id="studio-cloner-files" accept="image/png,image/jpeg,image/webp,video/mp4,video/webm,video/quicktime" multiple hidden>
          </div>
          <div id="studio-cloner-file-chips" class="chips" style="margin-top:8px;"></div>
        </div>

        <div id="studio-cloner-url-box" class="hidden">
          <label>Đường dẫn Video mẫu (TikTok, YouTube, Shorts, Douyin, Facebook Reels)
            <input id="studio-cloner-url" placeholder="https://www.tiktok.com/... hoặc https://www.youtube.com/shorts/...">
          </label>
        </div>

        <div class="form-grid" style="margin-top:10px;">
          <label>Tên Phong Cách muốn đặt (Tùy chọn — để trống AI tự đặt)
            <input id="studio-cloner-name" placeholder="Ví dụ: Cổ trang đèn lồng đỏ triệu view">
          </label>
          <label>Ghi chú nhấn mạnh cho AI DOP (Tùy chọn)
            <input id="studio-cloner-note" placeholder="VD: Lấy kỹ chất màu phim nhựa và góc máy cận...">
          </label>
        </div>

        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">
          <button type="button" class="btn secondary" id="studio-cloner-cancel">Hủy</button>
          <button type="button" class="btn primary" id="studio-cloner-submit" style="background:linear-gradient(135deg,#0284c7,#7c3aed);color:#fff;font-weight:800;">
            🧬 Phân Tích &amp; Lưu Vào Phim Trường
          </button>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);

    const closeFn = () => dlg.close();
    $id("studio-cloner-close").onclick = closeFn;
    $id("studio-cloner-cancel").onclick = closeFn;

    dlg.querySelectorAll("[data-cmode]").forEach((btn) => {
      btn.onclick = () => {
        studioState.clonerMode = btn.dataset.cmode;
        dlg.querySelectorAll("[data-cmode]").forEach((x) => x.classList.toggle("active", x === btn));
        $id("studio-cloner-upload-box").classList.toggle("hidden", studioState.clonerMode !== "upload");
        $id("studio-cloner-url-box").classList.toggle("hidden", studioState.clonerMode !== "url");
      };
    });

    const dz = $id("studio-cloner-dropzone");
    const fInput = $id("studio-cloner-files");
    const renderClonerChips = () => {
      const box = $id("studio-cloner-file-chips");
      if (!box) return;
      box.innerHTML = studioState.clonerFiles
        .map(
          (f, i) =>
            `<span class="chip">📎 ${esc(f.name)} <button type="button" class="icon-btn" data-rm-cf="${i}" style="font-size:11px;">✕</button></span>`
        )
        .join("");
      box.querySelectorAll("[data-rm-cf]").forEach((b) => {
        b.onclick = () => {
          studioState.clonerFiles.splice(Number(b.dataset.rmCf), 1);
          renderClonerChips();
        };
      });
    };

    dz.onclick = () => fInput.click();
    fInput.onchange = () => {
      studioState.clonerFiles = Array.from(fInput.files || []).slice(0, 4);
      renderClonerChips();
    };
    dz.ondragover = (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer && e.dataTransfer.files) {
        studioState.clonerFiles = Array.from(e.dataTransfer.files).slice(0, 4);
        renderClonerChips();
      }
    };

    dlg.addEventListener("paste", (e) => {
      const items = (e.clipboardData && e.clipboardData.items) || [];
      for (const it of items) {
        if (it.kind === "file" && it.type.startsWith("image/")) {
          const f = it.getAsFile();
          if (f && studioState.clonerFiles.length < 4) {
            studioState.clonerFiles.push(new File([f], `paste_${Date.now()}.png`, { type: f.type }));
            renderClonerChips();
            toast("📋 Đã nhận ảnh dán từ Clipboard!");
          }
        }
      }
    });

    $id("studio-cloner-submit").onclick = async () => {
      const btn = $id("studio-cloner-submit");
      const fd = new FormData();
      fd.append("source_mode", studioState.clonerMode);
      fd.append("hint_name", ($id("studio-cloner-name").value || "").trim());
      fd.append("user_note", ($id("studio-cloner-note").value || "").trim());
      fd.append("auto_save", "true");

      if (studioState.clonerMode === "url") {
        const u = ($id("studio-cloner-url").value || "").trim();
        if (!u) return toast("Vui lòng dán đường dẫn video mẫu!", true);
        fd.append("video_url", u);
      } else {
        if (!studioState.clonerFiles.length) {
          return toast("Vui lòng chọn hoặc dán (Ctrl+V) ít nhất 1 ảnh khung hình hoặc video MP4!", true);
        }
        studioState.clonerFiles.forEach((f) => fd.append("files", f));
      }

      const origTxt = btn.innerHTML;
      try {
        btn.disabled = true;
        btn.textContent = "⏳ AI DOP đang giải mã 5 lớp Phim Trường...";
        const resp = await fetch("/api/hhd/studio/clone-style", { method: "POST", body: fd });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);

        const b = bridge();
        if (b) {
          b.state.templates = data.templates || [];
          b.state.activeStyleCategory = "all";
          b.state.selectedTemplateId = data.template.template_id;
          b.populateQuickStyleSelects();
        }
        studioState.clonerFiles = [];
        renderClonerChips();
        $id("studio-cloner-url").value = "";
        $id("studio-cloner-name").value = "";
        $id("studio-cloner-note").value = "";
        dlg.close();

        switchDepartment("lookbook");
        renderLookbookGrid();
        syncStudioInspector();
        toast(`🧬 Đã bóc tách thành công phong cách "${data.template.name}" vào Phim Trường!`);
      } catch (e) {
        toast(e.message, true);
      } finally {
        btn.disabled = false;
        btn.innerHTML = origTxt;
      }
    };

    return dlg;
  }

  // ===========================================================================
  // 9. ĐIỀU HƯỚNG & GẮN SỰ KIỆN TƯƠNG TÁC TOÀN HỆ THỐNG
  // ===========================================================================

  function switchDepartment(deptId) {
    studioState.activeDept = deptId;
    document.querySelectorAll("#studio-dept-tabs .studio-dept-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.dept === deptId);
    });
    const map = {
      lookbook: "studio-pane-lookbook",
      casting: "studio-pane-casting",
      sets: "studio-pane-sets",
    };
    Object.entries(map).forEach(([k, domId]) => {
      const el = $id(domId);
      if (el) el.classList.toggle("hidden", k !== deptId);
    });
  }

  function switchRigTab(rigId) {
    studioState.activeRigTab = rigId;
    document.querySelectorAll("#studio-rig-tabs .studio-rig-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.rig === rigId);
    });
    ["art", "camera", "light", "motion", "post"].forEach((k) => {
      const el = $id(`studio-rig-${k}`);
      if (el) el.classList.toggle("hidden", k !== rigId);
    });
  }

  async function saveCharAndMuseGen(genVariant, btnEl) {
    const b = bridge();
    const name = ($id("hhd-char-name").value || "").trim();
    if (!name) return toast("Vui lòng nhập tên diễn viên!", true);
    const tag = ($id("hhd-char-tag").value || "").trim();
    const aliases = ($id("hhd-char-aliases")?.value || "").trim();
    const clothing = ($id("hhd-char-clothing").value || "").trim();
    const fileInput = $id("hhd-char-file");

    let b64 = "";
    let ext = ".png";
    if (fileInput && fileInput.files && fileInput.files[0]) {
      const file = fileInput.files[0];
      const dot = file.name.lastIndexOf(".");
      if (dot >= 0) ext = file.name.slice(dot);
      b64 = await new Promise((resolve) => {
        const r = new FileReader();
        r.onload = () => resolve(String(r.result || ""));
        r.readAsDataURL(file);
      });
    }

    try {
      if (btnEl) btnEl.disabled = true;
      const res = await apiJson("/api/hhd/character-bank", "POST", {
        name,
        tag,
        aliases,
        clothing: clothing || "Consistent cinematic signature wardrobe",
        image_base64: b64,
        image_ext: ext,
      });
      if (b) {
        b.state.characters = res.characters || [];
        if (res.character && res.character.id) b.state.selectedCharIds.add(res.character.id);
      }
      $id("hhd-char-name").value = "";
      $id("hhd-char-tag").value = "";
      if ($id("hhd-char-aliases")) $id("hhd-char-aliases").value = "";
      $id("hhd-char-clothing").value = "";
      if (fileInput) fileInput.value = "";
      renderCastingBank();
      renderStoryboardList();
      if (b && typeof b.refreshAutoCharBars === "function") b.refreshAutoCharBars();
      if (res.character && res.character.id) {
        await triggerMuseConceptGen("character", res.character.id, btnEl, genVariant, "");
      }
    } catch (e) {
      toast(e.message, true);
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function saveSetFromForm(andGenerateMuse) {
    const nameEl = $id("studio-set-name");
    const name = (nameEl.value || "").trim();
    if (!name) return toast("Vui lòng nhập tên bối cảnh phim trường!", true);

    const tag = ($id("studio-set-tag").value || "").trim();
    const architecture = ($id("studio-set-arch").value || "").trim();
    const lighting_time = ($id("studio-set-light").value || "").trim();
    const fileInput = $id("studio-set-file");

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
      const editingId = nameEl.dataset.editingId || "";
      const res = await apiJson("/api/hhd/studio/set-bank", "POST", {
        id: editingId,
        name,
        tag,
        architecture,
        lighting_time,
        image_base64: b64,
        image_ext: ext,
      });
      studioState.sets = res.sets || [];
      if (res.set && res.set.id) {
        studioState.selectedSetIds.add(res.set.id);
      }
      nameEl.value = "";
      delete nameEl.dataset.editingId;
      $id("studio-set-tag").value = "";
      $id("studio-set-arch").value = "";
      $id("studio-set-light").value = "";
      if (fileInput) fileInput.value = "";

      renderSetBank();
      renderCrossTabSetPickers();
      renderStoryboardList();
      toast(`🏛 Đã lưu bối cảnh "${name}" vào Kho Phim Trường!`);

      if (andGenerateMuse && res.set && res.set.id) {
        await triggerMuseConceptGen("set", res.set.id, $id("studio-btn-add-gen-set"), "portrait", "");
      }
    } catch (e) {
      toast(e.message, true);
    }
  }

  function bindStudioEvents() {
    document.querySelectorAll("#studio-dept-tabs .studio-dept-btn").forEach((btn) => {
      btn.onclick = () => switchDepartment(btn.dataset.dept);
    });

    document.querySelectorAll("#studio-rig-tabs .studio-rig-tab").forEach((btn) => {
      btn.onclick = () => switchRigTab(btn.dataset.rig);
    });

    document.querySelectorAll(".studio-chip-group[data-target-input]").forEach((grp) => {
      const targetId = grp.dataset.targetInput;
      grp.querySelectorAll(".studio-preset-chip").forEach((chip) => {
        chip.onclick = () => {
          const inp = $id(targetId);
          if (!inp) return;
          inp.value = chip.dataset.val || "";
          toast("⚡ Đã điền thông số thiết bị vào Hồ sơ Phim Trường (Bấm Lưu để áp dụng lâu dài)!");
        };
      });
    });

    // Đổi ảnh mẫu Lookbook
    const prevInput = $id("studio-tpl-preview-file");
    if (prevInput) {
      prevInput.onchange = async () => {
        const b = bridge();
        const tpl = b ? b.getSelectedTemplate() : null;
        if (!tpl) return toast("Hãy chọn 1 Phong cách trước khi đổi ảnh mẫu!", true);
        const f = prevInput.files && prevInput.files[0];
        if (!f) return;
        const dot = f.name.lastIndexOf(".");
        const ext = dot >= 0 ? f.name.slice(dot) : ".jpg";
        const b64 = await new Promise((resolve) => {
          const r = new FileReader();
          r.onload = () => resolve(String(r.result || ""));
          r.readAsDataURL(f);
        });
        try {
          const res = await apiJson("/api/hhd/studio/style-preview", "POST", {
            template_id: tpl.template_id,
            image_base64: b64,
            image_ext: ext,
          });
          b.state.templates = res.templates || [];
          renderLookbookGrid();
          toast(`📷 Đã cập nhật ảnh đại diện Lookbook cho "${tpl.name}"!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          prevInput.value = "";
        }
      };
    }

    const btnMusePrev = $id("studio-btn-muse-preview");
    if (btnMusePrev) {
      btnMusePrev.onclick = async () => {
        const b = bridge();
        const tpl = b ? b.getSelectedTemplate() : null;
        if (!tpl) return toast("Hãy chọn 1 Phong cách trước!", true);
        await triggerMuseConceptGen("style_preview", tpl.template_id, btnMusePrev, "portrait", "");
      };
    }

    // Casting: Chân dung & Sheet 3 Góc
    const btnAddGenChar = $id("studio-btn-add-gen-char");
    if (btnAddGenChar) btnAddGenChar.onclick = () => saveCharAndMuseGen("portrait", btnAddGenChar);

    const btnAdd3View = $id("studio-btn-add-3view");
    if (btnAdd3View) btnAdd3View.onclick = () => saveCharAndMuseGen("turnaround_3view", btnAdd3View);

    // Sets
    const btnAddSet = $id("studio-btn-add-set");
    if (btnAddSet) btnAddSet.onclick = () => saveSetFromForm(false);

    const btnAddGenSet = $id("studio-btn-add-gen-set");
    if (btnAddGenSet) btnAddGenSet.onclick = () => saveSetFromForm(true);

    // Cloner Modal
    const btnCloner = $id("hhd-btn-open-cloner");
    if (btnCloner) btnCloner.onclick = () => ensureClonerDialog().showModal();

    // Shot Arc Presets
    document.querySelectorAll("#studio-shot-arc-chips [data-arc]").forEach((btn) => {
      btn.onclick = () => {
        const arc = SHOT_ARC_TEMPLATES[btn.dataset.arc];
        if (!arc) return;
        $id("hhd-s-02").value = arc.s02;
        $id("hhd-s-25").value = arc.s25;
        $id("hhd-s-58").value = arc.s58;
        $id("hhd-s-810").value = arc.s810;
        $id("hhd-s-end").value = arc.sEnd;
        toast("🎬 Đã nạp khung nhịp cắt cảnh Đạo diễn 0–10s!");
      };
    });

    // Storyboard View Switcher & Empty Card
    $id("studio-view-cards-btn")?.addEventListener("click", () => switchStoryboardView("cards"));
    $id("studio-view-raw-btn")?.addEventListener("click", () => switchStoryboardView("raw"));
    $id("hhd-compose-ratio")?.addEventListener("change", syncStoryboardToRawTextarea);

    $id("studio-btn-auto-detect-actors")?.addEventListener("click", async () => {
      if (!studioState.storyboardCards.length) {
        return toast("Bảng Storyboard đang trống — hãy thêm cảnh hoặc dùng AI Đạo Diễn trước!", true);
      }
      try {
        const cardTexts = studioState.storyboardCards.map((c) =>
          [c.s02, c.s25, c.s58, c.s810, c.end_frame].filter(Boolean).join(" ")
        );
        const res = await apiJson("/api/hhd/char-auto-match/preview", "POST", {
          prompts: cardTexts,
          kind: "video",
          carry_over_pronouns: true,
        });
        let hitCards = 0;
        (res.scenes || []).forEach((sc, idx) => {
          const card = studioState.storyboardCards[idx];
          if (!card) return;
          const matchedIds = (sc.matched_characters || []).map((m) => m.id).filter(Boolean);
          if (matchedIds.length) {
            card.char_ids = matchedIds.slice(0, 4);
            hitCards++;
          }
        });
        renderStoryboardList();
        toast(
          hitCards > 0
            ? `🎯 Đã tự động bắt tên & gắn đúng Diễn viên cho ${hitCards}/${studioState.storyboardCards.length} thẻ Storyboard!`
            : "Không tìm thấy tên diễn viên nào khớp với Kho trong nội dung các thẻ cảnh.",
          hitCards === 0
        );
      } catch (e) {
        toast(e.message, true);
      }
    });

    $id("studio-btn-add-empty-card")?.addEventListener("click", () => {
      const b = bridge();
      const selChars = b ? b.getSelectedCharacters().map((c) => c.id) : [];
      const selSets = getSelectedSets();
      studioState.storyboardCards.push({
        shot_type: studioState.storyboardCards.length === 0 ? "establishing_wide" : "medium_action",
        set_id: selSets[0] ? selSets[0].id : "",
        char_ids: selChars,
        s02: "",
        s25: "",
        s58: "",
        s810: "",
        end_frame: "",
      });
      switchStoryboardView("cards");
      renderStoryboardList();
    });

    // AI Đạo Diễn Chia Cảnh Storyboard Tự Động
    const btnAiSb = $id("studio-btn-ai-storyboard");
    if (btnAiSb) {
      btnAiSb.onclick = async () => {
        const b = bridge();
        const story = ($id("studio-ai-story")?.value || "").trim();
        if (!story) return toast("Hãy nhập ý tưởng cốt truyện hoặc kịch bản thô vào ô AI Đạo Diễn!", true);
        const count = Math.max(2, Math.min(25, parseInt($id("studio-ai-count")?.value || "4", 10)));
        const ratio = $id("hhd-compose-ratio")?.value || "9:16";
        const tpl = b ? b.getSelectedTemplate() : null;
        const selChars = b ? b.getSelectedCharacters().map((c) => c.id) : [];
        const selSets = Array.from(studioState.selectedSetIds);

        const orig = btnAiSb.innerHTML;
        try {
          btnAiSb.disabled = true;
          btnAiSb.textContent = "⏳ AI Đạo Diễn đang phân cảnh, chọn góc máy & gán bối cảnh...";
          const res = await apiJson("/api/hhd/studio/ai-storyboard", "POST", {
            story_idea: story,
            scene_count: count,
            ratio,
            template_id: tpl ? tpl.template_id : "",
            char_ids: selChars,
            set_ids: selSets,
          });
          studioState.storyboardCards = res.scenes || [];
          switchStoryboardView("cards");
          renderStoryboardList();
          toast(
            `🎬 Đã dàn dựng xong ${studioState.storyboardCards.length} cảnh Storyboard! Bạn có thể đổi riêng Diễn viên / Bối cảnh / Góc máy ngay trên từng thẻ.`
          );
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnAiSb.disabled = false;
          btnAiSb.innerHTML = orig;
        }
      };
    }

    // Tự động đồng bộ Kiểu Phụ Đề khi chọn Phong Cách ở Xưởng Voice -> Video & Slide
    const vsStyleSel = $id("hhd-vs-style");
    if (vsStyleSel) {
      vsStyleSel.addEventListener("change", () => {
        const b = bridge();
        if (!b) return;
        const tpl = (b.state.templates || []).find((t) => t.template_id === vsStyleSel.value);
        if (!tpl) return;
        const subSel = $id("hhd-vs-quick-sub-preset");
        if (subSel && tpl.default_sub_preset && Array.from(subSel.options).some((o) => o.value === tpl.default_sub_preset)) {
          subSel.value = tpl.default_sub_preset;
          subSel.dispatchEvent(new Event("change", { bubbles: true }));
          const lutLabel = tpl.post_enabled !== false ? GRADE_SHORT_LABELS[tpl.post_grade_preset] || "Màu gốc" : "Màu gốc";
          toast(`🎬 Đã đồng bộ Phim Trường "${tpl.name}": Phụ đề [${tpl.default_sub_preset}] + Hậu kỳ [${lutLabel}]!`);
        }
      });
    }
  }

  window.HHDFilmStudio = {
    studioState,
    SHOT_OPTIONS,
    resolveCharRefAndOutfit,
    compilePromptAndRefsForScene,
    formatPromptWithStudioLocks,
    renderLookbookGrid,
    syncStudioInspector,
    resetNewTemplateForm,
    collectStudioTemplateFields,
    renderCastingBank,
    loadSetBank,
    renderSetBank,
    getSelectedSets,
    getSelectedSetRefs,
    renderActiveStudioMonitor,
    appendCardFromManualComposer,
    buildSceneItemsForQueue,
    renderStoryboardList,
    syncStoryboardToRawTextarea,
    switchDepartment,
    switchRigTab,
    switchStoryboardView,
    triggerMuseConceptGen,
    renderCrossTabSetPickers,
  };

  function initFilmStudio() {
    bindStudioEvents();
    loadSetBank();
    renderStoryboardList();
    const b = bridge();
    if (b) {
      renderLookbookGrid();
      renderCastingBank();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initFilmStudio);
  } else {
    initFilmStudio();
  }
})();
