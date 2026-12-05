/* -*- coding: utf-8 -*-
 * HHD Muse AI Studio Pro v4.0-dev.3 - Hệ Thống Menu Chuột Phải Chuyên Nghiệp & Lightbox Xem/Sửa Nhanh
 * Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
 *
 * Hỗ trợ Chuột Phải (Right-Click Context Menu) trên:
 *   1. Thẻ Phong Cách Lookbook (.studio-lookbook-card)
 *   2. Thẻ Diễn Viên & Tủ Phục Trang (.hhd-char-card)
 *   3. Thẻ Bối Cảnh Phim Trường Cố Định (.studio-set-card)
 *   4. Thẻ Phân Cảnh Storyboard (.studio-sb-card)
 *   5. Thẻ Thành Phẩm Thư Viện (#library-grid .media-card) & Dòng Hàng Đợi (#video-rows tr, #image-rows tr)
 */
(function () {
  "use strict";

  let menuEl = null;
  let activeHighlightedEl = null;
  let hiddenFilePicker = null;
  let hiddenJsonPicker = null;

  function $id(id) {
    return document.getElementById(id);
  }

  function bridge() {
    return window.__hhdStudioBridge || null;
  }

  function studio() {
    return window.HHDFilmStudio || null;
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
    if (typeof window.toast === "function") return window.toast(msg);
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

  async function copyText(txt, label = "nội dung") {
    const clean = String(txt || "").trim();
    if (!clean) return toast("Chưa có nội dung để sao chép!", true);
    try {
      await navigator.clipboard.writeText(clean);
      toast(`📋 Đã sao chép ${label} vào Clipboard!`);
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = clean;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast(`📋 Đã sao chép ${label}!`);
    }
  }

  function pickLocalImageBase64(onPicked) {
    if (!hiddenFilePicker) {
      hiddenFilePicker = document.createElement("input");
      hiddenFilePicker.type = "file";
      hiddenFilePicker.accept = "image/png,image/jpeg,image/webp";
      hiddenFilePicker.hidden = true;
      document.body.appendChild(hiddenFilePicker);
    }
    hiddenFilePicker.value = "";
    hiddenFilePicker.onchange = () => {
      const f = hiddenFilePicker.files && hiddenFilePicker.files[0];
      if (!f) return;
      const dot = f.name.lastIndexOf(".");
      const ext = dot >= 0 ? f.name.slice(dot) : ".png";
      const reader = new FileReader();
      reader.onload = () => onPicked(String(reader.result || ""), ext, f);
      reader.readAsDataURL(f);
    };
    hiddenFilePicker.click();
  }

  function pickJsonFile(onLoaded) {
    if (!hiddenJsonPicker) {
      hiddenJsonPicker = document.createElement("input");
      hiddenJsonPicker.type = "file";
      hiddenJsonPicker.accept = ".json,application/json";
      hiddenJsonPicker.hidden = true;
      document.body.appendChild(hiddenJsonPicker);
    }
    hiddenJsonPicker.value = "";
    hiddenJsonPicker.onchange = async () => {
      const f = hiddenJsonPicker.files && hiddenJsonPicker.files[0];
      if (!f) return;
      try {
        const txt = await f.text();
        onLoaded(JSON.parse(txt));
      } catch (e) {
        toast("File JSON không hợp lệ: " + e.message, true);
      }
    };
    hiddenJsonPicker.click();
  }

  // ===========================================================================
  // 1. BỘ KHUNG HIỂN THỊ CONTEXT MENU ĐA NĂNG (CHỐNG TRÀN MÀN HÌNH)
  // ===========================================================================

  function closeContextMenu() {
    if (menuEl) {
      menuEl.remove();
      menuEl = null;
    }
    if (activeHighlightedEl) {
      activeHighlightedEl.classList.remove("hhd-ctx-active-target");
      activeHighlightedEl = null;
    }
  }

  function showContextMenu(clientX, clientY, targetEl, headerBadge, headerTitle, items) {
    closeContextMenu();
    if (targetEl) {
      activeHighlightedEl = targetEl;
      targetEl.classList.add("hhd-ctx-active-target");
    }

    menuEl = document.createElement("div");
    menuEl.className = "hhd-ctx-menu";
    menuEl.innerHTML =
      `<div class="hhd-ctx-header">` +
      `<span class="hhd-ctx-header-badge">${esc(headerBadge)}</span>` +
      `<span class="hhd-ctx-header-title" title="${esc(headerTitle)}">${esc(headerTitle)}</span>` +
      `</div>` +
      items
        .map((it, idx) => {
          if (it.sep) return `<div class="hhd-ctx-sep"></div>`;
          const cls = [
            "hhd-ctx-item",
            it.danger ? "is-danger" : "",
            it.accent ? "is-accent" : "",
          ]
            .filter(Boolean)
            .join(" ");
          return `
            <button type="button" class="${cls}" data-ctx-idx="${idx}" ${it.disabled ? "disabled" : ""}>
              <span class="hhd-ctx-left">
                <span class="hhd-ctx-ico">${it.icon || "•"}</span>
                <span>${esc(it.label)}</span>
              </span>
              ${it.kbd ? `<span class="hhd-ctx-kbd">${esc(it.kbd)}</span>` : ""}
            </button>`;
        })
        .join("");

    document.body.appendChild(menuEl);

    // Đo kích thước thực tế để giữ menu luôn nằm gọn 100% trong khung cửa sổ
    const rect = menuEl.getBoundingClientRect();
    const pad = 10;
    let left = clientX;
    let top = clientY;
    if (left + rect.width > window.innerWidth - pad) {
      left = Math.max(pad, window.innerWidth - rect.width - pad);
    }
    if (top + rect.height > window.innerHeight - pad) {
      top = Math.max(pad, window.innerHeight - rect.height - pad);
    }
    menuEl.style.left = `${left}px`;
    menuEl.style.top = `${top}px`;

    menuEl.querySelectorAll(".hhd-ctx-item").forEach((btn) => {
      btn.onclick = async (ev) => {
        ev.stopPropagation();
        const item = items[Number(btn.dataset.ctxIdx)];
        closeContextMenu();
        if (item && typeof item.onClick === "function" && !item.disabled) {
          try {
            await item.onClick();
          } catch (e) {
            toast(e.message || String(e), true);
          }
        }
      };
    });
  }

  // ===========================================================================
  // 2. MODAL XEM CHI TIẾT (LIGHTBOX) & MODAL CHỈNH SỬA ĐẦY ĐỦ
  // ===========================================================================

  function openUniversalModal(titleHtml, bodyHtml, maxWidth = "720px", onMount = null) {
    let dlg = $id("hhd-ctx-universal-dialog");
    if (dlg) dlg.remove();

    dlg = document.createElement("dialog");
    dlg.id = "hhd-ctx-universal-dialog";
    dlg.style.maxWidth = maxWidth;
    dlg.style.width = "calc(100vw - 28px)";
    dlg.innerHTML = `
      <div class="modal" style="padding:20px 22px;">
        <div class="section-head" style="margin-bottom:12px;">
          <div style="display:flex;align-items:center;gap:8px;">${titleHtml}</div>
          <button type="button" class="icon-btn" id="hhd-ctx-dlg-close">✕</button>
        </div>
        <div id="hhd-ctx-dlg-body">${bodyHtml}</div>
      </div>
    `;
    document.body.appendChild(dlg);
    dlg.querySelector("#hhd-ctx-dlg-close").onclick = () => dlg.close();
    dlg.addEventListener("click", (ev) => {
      if (ev.target === dlg) dlg.close();
    });
    if (typeof onMount === "function") onMount(dlg);
    dlg.showModal();
    return dlg;
  }

  // --- A. XEM & SỬA PHONG CÁCH LOOKBOOK ---
  function openStyleDetailModal(tpl) {
    const thumbHtml = tpl.preview_ref
      ? `<img class="hhd-studio-lightbox-media" src="/api/hhd/studio/media/${encodeURIComponent(tpl.preview_ref)}" alt="${esc(tpl.name)}">`
      : `<div style="height:180px;border-radius:10px;background:linear-gradient(135deg,${(tpl.palette_colors || ["#064e3b", "#0284c7", "#d97706"]).slice(0, 3).join(",")});display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;border:1px solid rgba(255,255,255,0.18);">🎨 Bảng màu Phim Trường</div>`;

    const swatches = (tpl.palette_colors || [])
      .map(
        (c) =>
          `<span style="display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:6px;background:rgba(15,23,42,0.85);border:1px solid rgba(255,255,255,0.15);font-size:11px;font-family:Consolas,monospace;"><i style="width:12px;height:12px;border-radius:50%;background:${esc(c)};display:inline-block;"></i>${esc(c)}</span>`
      )
      .join(" ");

    openUniversalModal(
      `<span class="step">LOOKBOOK</span><h2 style="font-size:16.5px;color:#34d399;">👁 Hồ Sơ Phim Trường: ${esc(tpl.name)}</h2>`,
      `<div class="hhd-studio-modal-grid">
        <div>
          ${thumbHtml}
          <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:5px;">${swatches}</div>
        </div>
        <div style="max-height:430px;overflow-y:auto;padding-right:4px;">
          <div class="hhd-studio-kv"><small>🎨 1. Chất liệu Hình ảnh (Style Lock)</small><div>${esc(tpl.style_lock_text || "—")}</div></div>
          <div class="hhd-studio-kv"><small>🎥 2. Tổ Máy Quay DOP (Lens &amp; Movement)</small><div><b>Ống kính:</b> ${esc(tpl.camera_lens || "—")}<br><b>Chuyển động:</b> ${esc(tpl.camera_movement || "—")} · <b>Nhịp:</b> ${esc(tpl.camera_fps || "—")}</div></div>
          <div class="hhd-studio-kv"><small>💡 3. Ánh sáng &amp; Bảng màu</small><div>${esc(tpl.lighting_mood || "—")}<br><span style="color:#fde68a;">${esc(tpl.color_palette_text || "")}</span></div></div>
          <div class="hhd-studio-kv"><small>🎭 4. Tạo hình Nhân vật &amp; Diễn xuất</small><div><b>Nhân vật:</b> ${esc(tpl.char_lock_text || "Linh hoạt")}<br><b>Diễn xuất:</b> ${esc(tpl.motion_lock_text || "—")}</div></div>
          <div class="hhd-studio-kv"><small>🎞 5. Hậu Kỳ Màu FFmpeg &amp; Phụ đề</small><div><b>LUT Màu:</b> ${esc(tpl.post_grade_preset || "none")} · <b>Film Grain:</b> ${tpl.post_film_grain ? "Có" : "Không"} · <b>Phụ đề mặc định:</b> ${esc(tpl.default_sub_preset || "tiktok_gold")}</div></div>
          <div class="hhd-studio-kv"><small>🛡 Negative Shield</small><div style="color:#fca5a5;">${esc(tpl.negative_text || "—")}</div></div>
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
        <button type="button" class="btn secondary" id="ctx-sty-copy">📋 Sao chép trọn bộ lệnh</button>
        <button type="button" class="btn primary" id="ctx-sty-edit">✎ Sửa Hồ sơ này</button>
      </div>`,
      "800px",
      (dlg) => {
        dlg.querySelector("#ctx-sty-copy").onclick = () => {
          const st = studio();
          if (st) copyText(st.formatPromptWithStudioLocks("[Cảnh diễn xuất 0–10s]", tpl, [], "9:16"), `hồ sơ "${tpl.name}"`);
        };
        dlg.querySelector("#ctx-sty-edit").onclick = () => {
          dlg.close();
          jumpToEditStyle(tpl);
        };
      }
    );
  }

  function jumpToEditStyle(tpl) {
    const b = bridge();
    const st = studio();
    if (!b || !st) return;
    b.state.selectedTemplateId = tpl.template_id;
    st.switchDepartment("lookbook");
    st.renderLookbookGrid();
    st.syncStudioInspector();
    const nameInp = $id("hhd-tpl-name");
    if (nameInp) {
      nameInp.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => nameInp.focus(), 200);
    }
    toast(`✎ Đã nạp "${tpl.name}" xuống bảng Thiết Kế Hồ Sơ 5 Lớp bên dưới để chỉnh sửa!`);
  }

  // --- B. XEM & SỬA DIỄN VIÊN + THÊM TRANG PHỤC ---
  function openCharacterDetailModal(c) {
    const st = studio();
    const { ref: activeRef, outfit: activeOutfit } = st ? st.resolveCharRefAndOutfit(c) : { ref: c.ref, outfit: c.clothing };
    const mainImg = activeRef ? `/api/refs/${encodeURIComponent(activeRef)}` : "/static/k94_logo.png";
    const wardrobes =
      Array.isArray(c.wardrobes) && c.wardrobes.length
        ? c.wardrobes
        : c.clothing
        ? [{ id: "w_default", label: "Mặc định", clothing: c.clothing, ref: c.ref }]
        : [];

    const wardrobeHtml = wardrobes.length
      ? wardrobes
          .map(
            (w) => `
            <div class="hhd-studio-kv" style="display:flex;gap:10px;align-items:center;">
              ${w.ref ? `<img src="/api/refs/${encodeURIComponent(w.ref)}" style="width:46px;height:46px;border-radius:7px;object-fit:cover;border:1px solid #fbbf24;">` : `<div style="width:46px;height:46px;border-radius:7px;background:#0f172a;display:flex;align-items:center;justify-content:center;">👗</div>`}
              <div style="flex:1;min-width:0;">
                <small style="margin:0;color:#fbbf24;">${esc(w.label)} ${w.id === c.active_wardrobe_id ? "· (Đang mặc)" : ""}</small>
                <div>${esc(w.clothing || "")}</div>
              </div>
            </div>`
          )
          .join("")
      : `<div class="hint">Chưa có bộ trang phục nào trong Tủ đồ.</div>`;

    openUniversalModal(
      `<span class="step">ACTOR</span><h2 style="font-size:16.5px;color:#fbbf24;">🎭 Hồ Sơ Diễn Viên: ${esc(c.name)} (${esc(c.tag)})</h2>`,
      `<div class="hhd-studio-modal-grid">
        <div>
          <img class="hhd-studio-lightbox-media" src="${mainImg}" alt="${esc(c.name)}">
          <div style="margin-top:6px;text-align:center;font-size:11px;color:#94a3b8;">
            ${c.is_3view_sheet ? "✨ Bản Thiết Kế 5 Góc Điện Ảnh" : activeRef ? `📷 Tệp: ${esc(activeRef)}` : "Chưa có ảnh tham chiếu"}
          </div>
        </div>
        <div>
          <div class="hhd-studio-kv">
            <small>Trang phục &amp; Tạo hình đang kích hoạt</small>
            <div>${esc(activeOutfit || "Chưa khai báo")}</div>
          </div>
          <div style="font-size:12px;font-weight:800;color:#fde68a;margin:10px 0 6px;">👗 Tủ Phục Trang (${wardrobes.length} bộ):</div>
          <div style="max-height:250px;overflow-y:auto;">${wardrobeHtml}</div>
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
        <button type="button" class="btn secondary" id="ctx-char-add-w">👗 Thêm Bộ Đồ Mới</button>
        <button type="button" class="btn primary" id="ctx-char-edit">✎ Sửa Thông Tin Diễn Viên</button>
      </div>`,
      "760px",
      (dlg) => {
        dlg.querySelector("#ctx-char-add-w").onclick = () => {
          dlg.close();
          openAddWardrobeModal(c.id);
        };
        dlg.querySelector("#ctx-char-edit").onclick = () => {
          dlg.close();
          openEditCharacterModal(c);
        };
      }
    );
  }

  function openEditCharacterModal(c) {
    openUniversalModal(
      `<span class="step">EDIT</span><h2 style="font-size:16px;color:#fbbf24;">✎ Chỉnh Sửa Diễn Viên: ${esc(c.name)}</h2>`,
      `<div class="form-grid">
        <label>Tên Diễn Viên
          <input id="ctx-ed-cname" value="${esc(c.name || "")}">
        </label>
        <label>Mã Định Danh (TAG)
          <input id="ctx-ed-ctag" value="${esc(c.tag || "")}">
        </label>
      </div>
      <label style="margin-top:8px;">Mô tả Ngoại hình &amp; Trang phục mặc định
        <textarea id="ctx-ed-ccloth" rows="3">${esc(c.clothing || "")}</textarea>
      </label>
      <label style="margin-top:8px;">Thay Ảnh Chân Dung Mới Từ Máy (Để trống nếu giữ nguyên ảnh cũ)
        <input type="file" id="ctx-ed-cfile" accept="image/png,image/jpeg,image/webp">
      </label>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
        <button type="button" class="btn primary" id="ctx-ed-csave">💾 Lưu Thay Đổi</button>
      </div>`,
      "560px",
      (dlg) => {
        dlg.querySelector("#ctx-ed-csave").onclick = async () => {
          const name = dlg.querySelector("#ctx-ed-cname").value.trim();
          if (!name) return toast("Vui lòng nhập tên diễn viên!", true);
          const tag = dlg.querySelector("#ctx-ed-ctag").value.trim();
          const clothing = dlg.querySelector("#ctx-ed-ccloth").value.trim();
          const fInp = dlg.querySelector("#ctx-ed-cfile");
          let b64 = "";
          let ext = ".png";
          if (fInp.files && fInp.files[0]) {
            const f = fInp.files[0];
            const dot = f.name.lastIndexOf(".");
            if (dot >= 0) ext = f.name.slice(dot);
            b64 = await new Promise((res) => {
              const r = new FileReader();
              r.onload = () => res(String(r.result || ""));
              r.readAsDataURL(f);
            });
          }
          const resp = await apiJson("/api/hhd/character-bank", "POST", {
            id: c.id,
            name,
            tag,
            clothing,
            ref: b64 ? "" : c.ref || "",
            image_base64: b64,
            image_ext: ext,
          });
          const b = bridge();
          const st = studio();
          if (b) b.state.characters = resp.characters || [];
          if (st) {
            st.renderCastingBank();
            st.renderStoryboardList();
          }
          dlg.close();
          toast(`✅ Đã cập nhật diễn viên "${name}"!`);
        };
      }
    );
  }

  function openAddWardrobeModal(charId) {
    const b = bridge();
    const c = (b?.state.characters || []).find((x) => x.id === charId);
    if (!c) return;

    openUniversalModal(
      `<span class="step">WARDROBE</span><h2 style="font-size:16px;color:#fde68a;">👗 Thêm Phục Trang Cho "${esc(c.name)}"</h2>`,
      `<label>Tên Gọi Bộ Đồ (VD: Giáp Chiến / Hoàng Bào / Vest Đen / Lúc Nghèo)
        <input id="ctx-w-label" placeholder="Ví dụ: Cổ trang dạ hành đen">
      </label>
      <label style="margin-top:8px;">Mô Tả Chi Tiết Trang Phục &amp; Phụ Kiện
        <textarea id="ctx-w-cloth" rows="3" placeholder="Áo choàng lụa đen thêu chỉ bạc, đai lưng ngọc bội, kiếm đeo ngang hông..."></textarea>
      </label>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;flex-wrap:wrap;">
        <button type="button" class="btn secondary" id="ctx-w-save-only">💾 Lưu Vào Tủ Đồ</button>
        <button type="button" class="btn primary" id="ctx-w-save-tryon" style="background:linear-gradient(135deg,#d97706,#7c3aed);color:#fff;font-weight:800;">
          🪄 Lưu &amp; Thử Đồ Ngay Trên Muse (Giữ Mặt Gốc)
        </button>
      </div>`,
      "560px",
      (dlg) => {
        const submitFn = async (doTryOn) => {
          const label = dlg.querySelector("#ctx-w-label").value.trim() || "Bộ đồ mới";
          const clothing = dlg.querySelector("#ctx-w-cloth").value.trim();
          if (!clothing) return toast("Vui lòng nhập mô tả trang phục!", true);
          const resp = await apiJson("/api/hhd/studio/character-wardrobe", "POST", {
            char_id: charId,
            action: "add",
            label,
            clothing,
          });
          const st = studio();
          if (b) b.state.characters = resp.characters || [];
          if (st) {
            st.renderCastingBank();
            st.syncStoryboardToRawTextarea();
          }
          dlg.close();
          toast(`👗 Đã thêm phục trang "${label}"!`);
          if (doTryOn && st && resp.wardrobe_id) {
            await st.triggerMuseConceptGen("character", charId, null, "wardrobe_tryon", resp.wardrobe_id);
          }
        };
        dlg.querySelector("#ctx-w-save-only").onclick = () => submitFn(false);
        dlg.querySelector("#ctx-w-save-tryon").onclick = () => submitFn(true);
      }
    );
  }

  // --- C. XEM & SỬA BỐI CẢNH PHIM TRƯỜNG ---
  function openSetDetailModal(s) {
    const thumbHtml = s.ref
      ? `<img class="hhd-studio-lightbox-media" src="/api/refs/${encodeURIComponent(s.ref)}" alt="${esc(s.name)}">`
      : `<div style="height:180px;border-radius:10px;background:#0f172a;display:flex;align-items:center;justify-content:center;font-size:36px;border:1px solid rgba(56,189,248,0.3);">🏛</div>`;

    openUniversalModal(
      `<span class="step">SET PLATE</span><h2 style="font-size:16.5px;color:#38bdf8;">🏛 Bối Cảnh Phim Trường: ${esc(s.name)}</h2>`,
      `<div class="hhd-studio-modal-grid">
        <div>
          ${thumbHtml}
          <div style="margin-top:6px;text-align:center;font-size:11px;color:#38bdf8;font-family:Consolas,monospace;">${esc(s.tag)}</div>
        </div>
        <div>
          <div class="hhd-studio-kv"><small>🏛 Kiến trúc &amp; Không gian cố định</small><div>${esc(s.architecture || "—")}</div></div>
          <div class="hhd-studio-kv"><small>💡 Giờ quay &amp; Ánh sáng</small><div>${esc(s.lighting_time || "Theo phong cách chung")}</div></div>
          ${s.props_note ? `<div class="hhd-studio-kv"><small>🏺 Đạo cụ cố định</small><div>${esc(s.props_note)}</div></div>` : ""}
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
        <button type="button" class="btn secondary" id="ctx-set-gen">✨ Vẽ Ảnh Bối Cảnh Trên Muse</button>
        <button type="button" class="btn primary" id="ctx-set-edit">✎ Sửa Bối Cảnh Này</button>
      </div>`,
      "740px",
      (dlg) => {
        dlg.querySelector("#ctx-set-gen").onclick = async () => {
          dlg.close();
          const st = studio();
          if (st) await st.triggerMuseConceptGen("set", s.id, null, "portrait", "");
        };
        dlg.querySelector("#ctx-set-edit").onclick = () => {
          dlg.close();
          openEditSetModal(s);
        };
      }
    );
  }

  function openEditSetModal(s) {
    openUniversalModal(
      `<span class="step">EDIT SET</span><h2 style="font-size:16px;color:#38bdf8;">✎ Chỉnh Sửa Bối Cảnh: ${esc(s.name)}</h2>`,
      `<div class="form-grid">
        <label>Tên Bối Cảnh
          <input id="ctx-ed-sname" value="${esc(s.name || "")}">
        </label>
        <label>Mã Bối Cảnh (TAG)
          <input id="ctx-ed-stag" value="${esc(s.tag || "")}">
        </label>
      </div>
      <label style="margin-top:8px;">Kiến trúc &amp; Bố cục không gian cố định
        <textarea id="ctx-ed-sarch" rows="3">${esc(s.architecture || "")}</textarea>
      </label>
      <div class="form-grid" style="margin-top:8px;">
        <label>Giờ quay &amp; Ánh sáng
          <input id="ctx-ed-slight" value="${esc(s.lighting_time || "")}">
        </label>
        <label>Đạo cụ cố định (Props)
          <input id="ctx-ed-sprops" value="${esc(s.props_note || "")}">
        </label>
      </div>
      <label style="margin-top:8px;">Thay Ảnh Bối Cảnh Mới Từ Máy (Để trống nếu giữ ảnh cũ)
        <input type="file" id="ctx-ed-sfile" accept="image/png,image/jpeg,image/webp">
      </label>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
        <button type="button" class="btn primary" id="ctx-ed-ssave">💾 Lưu Bối Cảnh</button>
      </div>`,
      "600px",
      (dlg) => {
        dlg.querySelector("#ctx-ed-ssave").onclick = async () => {
          const name = dlg.querySelector("#ctx-ed-sname").value.trim();
          if (!name) return toast("Vui lòng nhập tên bối cảnh!", true);
          const fInp = dlg.querySelector("#ctx-ed-sfile");
          let b64 = "";
          let ext = ".png";
          if (fInp.files && fInp.files[0]) {
            const f = fInp.files[0];
            const dot = f.name.lastIndexOf(".");
            if (dot >= 0) ext = f.name.slice(dot);
            b64 = await new Promise((res) => {
              const r = new FileReader();
              r.onload = () => res(String(r.result || ""));
              r.readAsDataURL(f);
            });
          }
          const resp = await apiJson("/api/hhd/studio/set-bank", "POST", {
            id: s.id,
            name,
            tag: dlg.querySelector("#ctx-ed-stag").value.trim(),
            architecture: dlg.querySelector("#ctx-ed-sarch").value.trim(),
            lighting_time: dlg.querySelector("#ctx-ed-slight").value.trim(),
            props_note: dlg.querySelector("#ctx-ed-sprops").value.trim(),
            ref: b64 ? "" : s.ref || "",
            image_base64: b64,
            image_ext: ext,
          });
          const st = studio();
          if (st) {
            st.studioState.sets = resp.sets || [];
            st.renderSetBank();
            st.renderCrossTabSetPickers();
            st.renderStoryboardList();
          }
          dlg.close();
          toast(`🏛 Đã cập nhật bối cảnh "${name}"!`);
        };
      }
    );
  }

  // --- D. XEM & SỬA THẺ PHÂN CẢNH STORYBOARD ---
  function openStoryboardSceneModal(idx, editMode = false) {
    const st = studio();
    const b = bridge();
    if (!st || !b) return;
    const card = st.studioState.storyboardCards[idx];
    if (!card) return;

    const allItems = st.buildSceneItemsForQueue() || [];
    const compiled = allItems[idx] || { prompt: "", refs: [] };

    if (!editMode) {
      const refImgs = (compiled.refs || [])
        .map(
          (fn) =>
            `<img src="/api/refs/${encodeURIComponent(fn)}" title="${esc(fn)}" style="width:62px;height:62px;object-fit:cover;border-radius:8px;border:1px solid #38bdf8;">`
        )
        .join("");

      openUniversalModal(
        `<span class="step">SCENE #${idx + 1}</span><h2 style="font-size:16px;color:#34d399;">👁 Lệnh Quay Muse Hoàn Chỉnh — Cảnh #${idx + 1}</h2>`,
        `<div class="hhd-studio-kv">
          <small>📎 Ảnh Tham Chiếu Tự Động Đính Kèm Cho Riêng Cảnh #${idx + 1} (${(compiled.refs || []).length} ảnh)</small>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:5px;">
            ${refImgs || `<span class="hint">Không có ảnh tham chiếu đính kèm ở cảnh này.</span>`}
          </div>
        </div>
        <div class="hhd-studio-kv">
          <small>📜 Toàn Bộ Prompt Gửi Tới Meta Muse AI</small>
          <div style="max-height:220px;overflow-y:auto;font-family:Consolas,monospace;font-size:11.5px;background:rgba(0,0,0,0.35);padding:8px;border-radius:6px;">${esc(compiled.prompt)}</div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
          <button type="button" class="btn secondary" id="ctx-sb-copy-p">📋 Sao chép Prompt</button>
          <button type="button" class="btn primary" id="ctx-sb-switch-edit">✎ Sửa Chi Tiết Cảnh #${idx + 1}</button>
        </div>`,
        "700px",
        (dlg) => {
          dlg.querySelector("#ctx-sb-copy-p").onclick = () => copyText(compiled.prompt, `lệnh quay Cảnh #${idx + 1}`);
          dlg.querySelector("#ctx-sb-switch-edit").onclick = () => {
            dlg.close();
            openStoryboardSceneModal(idx, true);
          };
        }
      );
      return;
    }

    const shotOpts = st.SHOT_OPTIONS.map(
      (o) => `<option value="${esc(o.id)}" ${o.id === card.shot_type ? "selected" : ""}>${esc(o.label)}</option>`
    ).join("");
    const setOpts =
      `<option value="">🏛 Theo bối cảnh chung / Tự do</option>` +
      st.studioState.sets
        .map((s) => `<option value="${esc(s.id)}" ${s.id === card.set_id ? "selected" : ""}>🏛 ${esc(s.name)}</option>`)
        .join("");

    openUniversalModal(
      `<span class="step">EDIT #${idx + 1}</span><h2 style="font-size:16px;color:#38bdf8;">✎ Chỉnh Sửa Chi Tiết Phân Cảnh #${idx + 1}</h2>`,
      `<div class="form-grid">
        <label>Ngôn ngữ Góc máy
          <select id="ctx-sbe-shot">${shotOpts}</select>
        </label>
        <label>Bối cảnh Phim trường riêng
          <select id="ctx-sbe-set">${setOpts}</select>
        </label>
      </div>
      <label style="margin-top:8px;">0–2 giây (Mở cảnh / Bối cảnh)
        <textarea id="ctx-sbe-02" rows="2">${esc(card.s02 || "")}</textarea>
      </label>
      <label style="margin-top:6px;">2–5 giây (Hành động / Lời thoại chính)
        <textarea id="ctx-sbe-25" rows="2">${esc(card.s25 || "")}</textarea>
      </label>
      <label style="margin-top:6px;">5–8 giây (Cao trào / Phản ứng đặc tả)
        <textarea id="ctx-sbe-58" rows="2">${esc(card.s58 || "")}</textarea>
      </label>
      <label style="margin-top:6px;">8–10 giây (Thu cảnh)
        <textarea id="ctx-sbe-810" rows="2">${esc(card.s810 || "")}</textarea>
      </label>
      <label style="margin-top:6px;">End Frame (Khung hình cuối để nối cảnh kế tiếp)
        <input id="ctx-sbe-end" value="${esc(card.end_frame || "")}">
      </label>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
        <button type="button" class="btn primary" id="ctx-sbe-save">💾 Cập Nhật Cảnh #${idx + 1}</button>
      </div>`,
      "640px",
      (dlg) => {
        dlg.querySelector("#ctx-sbe-save").onclick = () => {
          card.shot_type = dlg.querySelector("#ctx-sbe-shot").value;
          card.set_id = dlg.querySelector("#ctx-sbe-set").value;
          card.s02 = dlg.querySelector("#ctx-sbe-02").value.trim();
          card.s25 = dlg.querySelector("#ctx-sbe-25").value.trim();
          card.s58 = dlg.querySelector("#ctx-sbe-58").value.trim();
          card.s810 = dlg.querySelector("#ctx-sbe-810").value.trim();
          card.end_frame = dlg.querySelector("#ctx-sbe-end").value.trim();
          st.renderStoryboardList();
          dlg.close();
          toast(`✅ Đã lưu chi tiết Cảnh #${idx + 1}!`);
        };
      }
    );
  }

  // ===========================================================================
  // 3. BẮT SỰ KIỆN CHUỘT PHẢI (CONTEXTMENU) TRÊN TOÀN BỘ GIAO DIỆN
  // ===========================================================================

  function buildStyleContextMenu(ev, cardEl) {
    const b = bridge();
    const st = studio();
    if (!b || !st) return;
    const tplId = cardEl.dataset.tplId;
    const tpl = (b.state.templates || []).find((t) => t.template_id === tplId);
    if (!tpl) return;

    const isSel = b.state.selectedTemplateId === tplId;
    showContextMenu(ev.clientX, ev.clientY, cardEl, "STYLE", tpl.name, [
      {
        icon: "👁",
        label: "Xem chi tiết Hồ sơ 5 Lớp & Ảnh lớn",
        onClick: () => openStyleDetailModal(tpl),
      },
      {
        icon: isSel ? "✔" : "🎯",
        label: isSel ? "Đang là Phong cách được chọn" : "Chọn áp dụng Phong cách này",
        accent: !isSel,
        onClick: () => {
          b.state.selectedTemplateId = tplId;
          st.renderLookbookGrid();
          st.syncStudioInspector();
          toast(`🎨 Đã chọn phong cách "${tpl.name}"!`);
        },
      },
      {
        icon: "✎",
        label: "Chỉnh sửa Hồ sơ Phong cách",
        onClick: () => jumpToEditStyle(tpl),
      },
      {
        icon: tpl.pinned ? "☆" : "★",
        label: tpl.pinned ? "Bỏ ghim khỏi đầu Lookbook" : "Ghim ưu tiên lên đầu Lookbook",
        accent: !tpl.pinned,
        onClick: async () => {
          const res = await apiJson("/api/hhd/style-templates", "POST", { ...tpl, pinned: !tpl.pinned });
          b.state.templates = res.templates || [];
          st.renderLookbookGrid();
          toast(res.template.pinned ? `★ Đã ghim "${tpl.name}"!` : `Đã bỏ ghim "${tpl.name}".`);
        },
      },
      { sep: true },
      {
        icon: "⧉",
        label: "Nhân bản thành Phong cách mới",
        onClick: async () => {
          const clonePayload = {
            ...tpl,
            template_id: "",
            name: `${tpl.name} (Bản sao)`,
            pinned: true,
          };
          const res = await apiJson("/api/hhd/style-templates", "POST", clonePayload);
          b.state.templates = res.templates || [];
          b.state.selectedTemplateId = res.template.template_id;
          b.populateQuickStyleSelects();
          st.renderLookbookGrid();
          toast(`⧉ Đã nhân bản thành "${res.template.name}"!`);
        },
      },
      {
        icon: "📷",
        label: "Đổi ảnh mẫu Lookbook từ máy...",
        onClick: () =>
          pickLocalImageBase64(async (b64, ext) => {
            const res = await apiJson("/api/hhd/studio/style-preview", "POST", {
              template_id: tplId,
              image_base64: b64,
              image_ext: ext,
            });
            b.state.templates = res.templates || [];
            st.renderLookbookGrid();
            toast(`📷 Đã cập nhật ảnh mẫu cho "${tpl.name}"!`);
          }),
      },
      {
        icon: "✨",
        label: "Nhờ Muse tự vẽ ảnh mẫu Lookbook",
        onClick: () => st.triggerMuseConceptGen("style_preview", tplId, null, "portrait", ""),
      },
      { sep: true },
      {
        icon: "🎙",
        label: "Đẩy sang dùng tại Xưởng Voice → Video",
        onClick: () => {
          const vsSel = $id("hhd-vs-style");
          if (vsSel) {
            vsSel.value = tplId;
            vsSel.dispatchEvent(new Event("change", { bubbles: true }));
          }
          document.querySelector('.nav[data-view="voice-slide"]')?.click();
        },
      },
      {
        icon: "⚡",
        label: "Đẩy sang dùng tại Auto-Movie 1-Click",
        onClick: () => {
          const amSel = $id("hhd-am-style");
          if (amSel) amSel.value = tplId;
          document.querySelector('.nav[data-view="automovie"]')?.click();
          toast(`⚡ Đã gắn phong cách "${tpl.name}" vào Auto-Movie!`);
        },
      },
      {
        icon: "📋",
        label: "Sao chép lệnh khóa Phong cách",
        onClick: () => copyText(st.formatPromptWithStudioLocks("[Scene Action]", tpl, [], ""), `lệnh khóa "${tpl.name}"`),
      },
      {
        icon: "📤",
        label: "Xuất file Preset (.json)",
        onClick: () => {
          const blob = new Blob([JSON.stringify(tpl, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `HHD_Style_${tpl.name.replace(/[^a-zA-Z0-9_\u00C0-\u1EF9-]+/g, "_")}.json`;
          a.click();
          setTimeout(() => URL.revokeObjectURL(url), 5000);
          toast(`📤 Đã xuất file JSON phong cách "${tpl.name}"!`);
        },
      },
      {
        icon: "📥",
        label: "Nhập file Preset Phong cách (.json)...",
        onClick: () =>
          pickJsonFile(async (obj) => {
            if (!obj || !obj.style_lock_text) throw new Error("File JSON không chứa dữ liệu Phong cách hợp lệ.");
            const res = await apiJson("/api/hhd/style-templates", "POST", {
              ...obj,
              template_id: "",
              name: obj.name || "Phong cách nhập ngoại",
              pinned: true,
            });
            b.state.templates = res.templates || [];
            b.state.selectedTemplateId = res.template.template_id;
            b.populateQuickStyleSelects();
            st.renderLookbookGrid();
            toast(`📥 Đã nhập thành công phong cách "${res.template.name}"!`);
          }),
      },
      { sep: true },
      {
        icon: "🗑",
        label: "Xóa Phong cách này",
        danger: true,
        onClick: async () => {
          if (!confirm(`Xóa vĩnh viễn phong cách "${tpl.name}"?`)) return;
          const res = await apiJson(`/api/hhd/style-templates/${encodeURIComponent(tplId)}`, "DELETE");
          b.state.templates = res.templates || [];
          if (b.state.selectedTemplateId === tplId) {
            b.state.selectedTemplateId = b.state.templates[0] ? b.state.templates[0].template_id : "";
          }
          b.populateQuickStyleSelects();
          st.renderLookbookGrid();
          toast(`🗑 Đã xóa phong cách "${tpl.name}".`);
        },
      },
    ]);
  }

  function buildCharContextMenu(ev, cardEl) {
    const b = bridge();
    const st = studio();
    if (!b || !st) return;
    const cid = cardEl.dataset.charId;
    const c = (b.state.characters || []).find((x) => x.id === cid);
    if (!c) return;

    const isChecked = b.state.selectedCharIds.has(cid);
    const { ref: activeRef } = st.resolveCharRefAndOutfit(c);
    const wardrobes = Array.isArray(c.wardrobes) ? c.wardrobes : [];
    const activeWid = c.active_wardrobe_id || (wardrobes[0] && wardrobes[0].id) || "";

    showContextMenu(ev.clientX, ev.clientY, cardEl, "ACTOR", `${c.name} (${c.tag})`, [
      {
        icon: "👁",
        label: "Xem Ảnh Lớn & Toàn Bộ Tủ Đồ",
        onClick: () => openCharacterDetailModal(c),
      },
      {
        icon: isChecked ? "☐" : "☑",
        label: isChecked ? "Bỏ chọn khỏi cảnh quay" : "Chọn đưa vào cảnh quay",
        accent: !isChecked,
        onClick: () => {
          if (isChecked) b.state.selectedCharIds.delete(cid);
          else b.state.selectedCharIds.add(cid);
          st.renderCastingBank();
          st.renderActiveStudioMonitor();
          st.renderStoryboardList();
        },
      },
      {
        icon: "✎",
        label: "Sửa thông tin Diễn viên (Tên, TAG, Đồ gốc)",
        onClick: () => openEditCharacterModal(c),
      },
      { sep: true },
      {
        icon: "👗",
        label: "Thêm bộ trang phục mới vào Tủ đồ...",
        accent: true,
        onClick: () => openAddWardrobeModal(cid),
      },
      {
        icon: "🪄",
        label: "Thử bộ đồ đang chọn trên Muse (Giữ mặt gốc)",
        onClick: () => st.triggerMuseConceptGen("character", cid, null, "wardrobe_tryon", activeWid),
      },
      {
        icon: "🕺",
        label: "Vẽ Character Sheet 3 Góc (Chính diện · 3/4 · Toàn thân)",
        onClick: () => st.triggerMuseConceptGen("character", cid, null, "turnaround_3view", ""),
      },
      {
        icon: "✨",
        label: "Vẽ lại ảnh Chân dung cận mặt trên Muse",
        onClick: () => st.triggerMuseConceptGen("character", cid, null, "portrait", ""),
      },
      {
        icon: "📷",
        label: "Thay ảnh chân dung từ máy tính...",
        onClick: () =>
          pickLocalImageBase64(async (b64, ext) => {
            const res = await apiJson("/api/hhd/character-bank", "POST", {
              id: c.id,
              name: c.name,
              tag: c.tag,
              clothing: c.clothing || "",
              image_base64: b64,
              image_ext: ext,
            });
            b.state.characters = res.characters || [];
            st.renderCastingBank();
            toast(`📷 Đã thay ảnh chân dung mới cho "${c.name}"!`);
          }),
      },
      { sep: true },
      {
        icon: "⧉",
        label: "Nhân bản Diễn viên này",
        onClick: async () => {
          const res = await apiJson("/api/hhd/character-bank", "POST", {
            name: `${c.name} (Bản sao)`,
            tag: `${c.tag}_2`,
            clothing: c.clothing || "",
            ref: c.ref || "",
          });
          b.state.characters = res.characters || [];
          st.renderCastingBank();
          toast(`⧉ Đã nhân bản diễn viên "${c.name}"!`);
        },
      },
      {
        icon: "📂",
        label: "Mở vị trí file ảnh trên máy tính",
        disabled: !activeRef,
        onClick: () => apiJson("/api/hhd/studio/reveal-ref", "POST", { filename: activeRef }),
      },
      ...(wardrobes.length > 1 && activeWid
        ? [
            {
              icon: "🧹",
              label: "Xóa bộ phục trang đang chọn khỏi Tủ đồ",
              danger: true,
              onClick: async () => {
                if (!confirm("Xóa bộ phục trang đang chọn khỏi tủ đồ của diễn viên này?")) return;
                const res = await apiJson("/api/hhd/studio/character-wardrobe", "POST", {
                  char_id: cid,
                  action: "delete",
                  wardrobe_id: activeWid,
                });
                b.state.characters = res.characters || [];
                st.renderCastingBank();
                toast("Đã xóa bộ phục trang.");
              },
            },
          ]
        : []),
      {
        icon: "🗑",
        label: "Xóa Diễn viên khỏi Ngân hàng",
        danger: true,
        onClick: async () => {
          if (!confirm(`Xóa vĩnh viễn diễn viên "${c.name}" khỏi Ngân hàng?`)) return;
          const res = await apiJson(`/api/hhd/character-bank/${encodeURIComponent(cid)}`, "DELETE");
          b.state.characters = res.characters || [];
          b.state.selectedCharIds.delete(cid);
          st.renderCastingBank();
          st.renderStoryboardList();
          toast(`🗑 Đã xóa diễn viên "${c.name}".`);
        },
      },
    ]);
  }

  function buildSetContextMenu(ev, cardEl) {
    const st = studio();
    if (!st) return;
    const sid = cardEl.dataset.setId;
    const s = (st.studioState.sets || []).find((x) => x.id === sid);
    if (!s) return;

    const isChecked = st.studioState.selectedSetIds.has(sid);

    showContextMenu(ev.clientX, ev.clientY, cardEl, "SET", s.name, [
      {
        icon: "👁",
        label: "Xem Ảnh Phim Trường Lớn & Kiến Trúc",
        onClick: () => openSetDetailModal(s),
      },
      {
        icon: isChecked ? "☐" : "☑",
        label: isChecked ? "Bỏ khóa Bối cảnh này" : "Chọn khóa Bối cảnh này",
        accent: !isChecked,
        onClick: () => {
          if (isChecked) st.studioState.selectedSetIds.delete(sid);
          else st.studioState.selectedSetIds.add(sid);
          st.renderSetBank();
          st.renderActiveStudioMonitor();
          st.syncStoryboardToRawTextarea();
        },
      },
      {
        icon: "✎",
        label: "Chỉnh sửa Bối cảnh (Tên, Kiến trúc, Ánh sáng)",
        onClick: () => openEditSetModal(s),
      },
      { sep: true },
      {
        icon: "✨",
        label: "Nhờ Muse vẽ ảnh Bối cảnh rỗng (Empty Set Plate)",
        accent: true,
        onClick: () => st.triggerMuseConceptGen("set", sid, null, "portrait", ""),
      },
      {
        icon: "📷",
        label: "Thay ảnh Bối cảnh từ máy tính...",
        onClick: () =>
          pickLocalImageBase64(async (b64, ext) => {
            const res = await apiJson("/api/hhd/studio/set-bank", "POST", {
              ...s,
              image_base64: b64,
              image_ext: ext,
            });
            st.studioState.sets = res.sets || [];
            st.renderSetBank();
            st.renderCrossTabSetPickers();
            toast(`📷 Đã cập nhật ảnh Set Plate cho "${s.name}"!`);
          }),
      },
      {
        icon: "⧉",
        label: "Nhân bản Bối cảnh (Tạo biến thể Ngày / Đêm)",
        onClick: async () => {
          const res = await apiJson("/api/hhd/studio/set-bank", "POST", {
            name: `${s.name} (Biến thể Đêm)`,
            tag: `${s.tag}_NIGHT`,
            architecture: s.architecture || "",
            lighting_time: "Moonlit night & warm practical lanterns",
            props_note: s.props_note || "",
            ref: "",
          });
          st.studioState.sets = res.sets || [];
          st.renderSetBank();
          st.renderCrossTabSetPickers();
          toast(`⧉ Đã nhân bản bối cảnh "${res.set.name}"!`);
        },
      },
      {
        icon: "📋",
        label: "Sao chép mô tả kiến trúc Bối cảnh",
        onClick: () => copyText(`${s.name} (${s.tag}): ${s.architecture || ""} ${s.lighting_time || ""}`, "mô tả bối cảnh"),
      },
      {
        icon: "📂",
        label: "Mở vị trí file ảnh Bối cảnh trên máy",
        disabled: !s.ref,
        onClick: () => apiJson("/api/hhd/studio/reveal-ref", "POST", { filename: s.ref }),
      },
      { sep: true },
      {
        icon: "🗑",
        label: "Xóa Bối cảnh khỏi Kho Phim Trường",
        danger: true,
        onClick: async () => {
          if (!confirm(`Xóa bối cảnh "${s.name}" khỏi Kho Phim Trường?`)) return;
          const res = await apiJson(`/api/hhd/studio/set-bank/${encodeURIComponent(sid)}`, "DELETE");
          st.studioState.sets = res.sets || [];
          st.studioState.selectedSetIds.delete(sid);
          st.renderSetBank();
          st.renderCrossTabSetPickers();
          st.renderStoryboardList();
          toast(`🗑 Đã xóa bối cảnh "${s.name}".`);
        },
      },
    ]);
  }

  function buildStoryboardCardContextMenu(ev, cardEl) {
    const st = studio();
    const b = bridge();
    if (!st || !b) return;
    const idx = Number(cardEl.dataset.sbCard);
    const cards = st.studioState.storyboardCards;
    const card = cards[idx];
    if (!card) return;

    const getCompiledThis = () => {
      const items = st.buildSceneItemsForQueue() || [];
      return items[idx] || { prompt: "", refs: [] };
    };

    showContextMenu(ev.clientX, ev.clientY, cardEl, `CẢNH #${idx + 1}`, "Phân cảnh Storyboard 10s", [
      {
        icon: "👁",
        label: `Xem Lệnh Quay Muse & Ảnh Tham Chiếu Cảnh #${idx + 1}`,
        onClick: () => openStoryboardSceneModal(idx, false),
      },
      {
        icon: "✎",
        label: `Sửa chi tiết Cảnh #${idx + 1} (Khung rộng)`,
        onClick: () => openStoryboardSceneModal(idx, true),
      },
      { sep: true },
      {
        icon: "▶",
        label: `Quay lẻ ngay Cảnh #${idx + 1} trên Muse Video`,
        accent: true,
        onClick: async () => {
          const item = getCompiledThis();
          if (!item.prompt) return toast("Cảnh này chưa có nội dung!", true);
          const ratio = $id("hhd-compose-ratio")?.value || "9:16";
          const tpl = b.getSelectedTemplate();
          const res = await apiJson("/api/hhd/push-tasks", "POST", {
            prompts: [item.prompt],
            scene_items: [item],
            ratio,
            duration: 10,
            chain_mode: false,
            title: `${tpl ? tpl.name : "Studio"}_Canh_${idx + 1}`,
          });
          if (typeof window.refreshState === "function") window.refreshState();
          toast(`🎬 Đã đẩy riêng Cảnh #${idx + 1} (${res.added_count} task) vào Hàng đợi Video!`);
        },
      },
      {
        icon: "🖼",
        label: `Vẽ thử Ảnh Concept cho Cảnh #${idx + 1} trên Muse Image`,
        onClick: async () => {
          const item = getCompiledThis();
          if (!item.prompt) return toast("Cảnh này chưa có nội dung!", true);
          const ratio = $id("hhd-compose-ratio")?.value || "9:16";
          await apiJson("/api/hhd/studio/preview-scene-image", "POST", {
            prompt: item.prompt,
            refs: item.refs || [],
            ratio,
            scene_no: idx + 1,
          });
          if (typeof window.refreshState === "function") window.refreshState();
          toast(`🖼 Đã gửi lệnh vẽ thử Ảnh Concept cho Cảnh #${idx + 1} sang Muse Image!`);
        },
      },
      { sep: true },
      {
        icon: "➕",
        label: "Chèn 1 cảnh mới lên phía trên",
        onClick: () => {
          cards.splice(idx, 0, {
            shot_type: "medium_action",
            set_id: card.set_id || "",
            char_ids: [...(card.char_ids || [])],
            s02: "",
            s25: "",
            s58: "",
            s810: "",
            end_frame: "",
          });
          st.renderStoryboardList();
        },
      },
      {
        icon: "➕",
        label: "Chèn 1 cảnh mới xuống phía dưới",
        onClick: () => {
          cards.splice(idx + 1, 0, {
            shot_type: "medium_action",
            set_id: card.set_id || "",
            char_ids: [...(card.char_ids || [])],
            s02: "",
            s25: "",
            s58: "",
            s810: "",
            end_frame: "",
          });
          st.renderStoryboardList();
        },
      },
      {
        icon: "⧉",
        label: `Nhân bản Cảnh #${idx + 1}`,
        onClick: () => {
          cards.splice(idx + 1, 0, JSON.parse(JSON.stringify(card)));
          st.renderStoryboardList();
          toast(`⧉ Đã nhân bản Cảnh #${idx + 1}!`);
        },
      },
      {
        icon: "↑",
        label: "Đẩy cảnh lên 1 bậc",
        disabled: idx === 0,
        onClick: () => {
          const t = cards[idx - 1];
          cards[idx - 1] = cards[idx];
          cards[idx] = t;
          st.renderStoryboardList();
        },
      },
      {
        icon: "↓",
        label: "Đẩy cảnh xuống 1 bậc",
        disabled: idx >= cards.length - 1,
        onClick: () => {
          const t = cards[idx + 1];
          cards[idx + 1] = cards[idx];
          cards[idx] = t;
          st.renderStoryboardList();
        },
      },
      {
        icon: "📋",
        label: `Sao chép Lệnh Quay Cảnh #${idx + 1}`,
        onClick: () => copyText(getCompiledThis().prompt, `lệnh quay Cảnh #${idx + 1}`),
      },
      {
        icon: "🧹",
        label: "Xóa trắng các ô mốc giây cảnh này",
        onClick: () => {
          card.s02 = "";
          card.s25 = "";
          card.s58 = "";
          card.s810 = "";
          card.end_frame = "";
          st.renderStoryboardList();
        },
      },
      { sep: true },
      {
        icon: "🗑",
        label: `Xóa Cảnh #${idx + 1} khỏi Storyboard`,
        danger: true,
        onClick: () => {
          cards.splice(idx, 1);
          st.renderStoryboardList();
          toast(`🗑 Đã xóa Cảnh #${idx + 1}.`);
        },
      },
    ]);
  }

  // --- E. CHUỘT PHẢI TRÊN THƯ VIỆN THÀNH PHẨM & HÀNG ĐỢI VIDEO/ẢNH ---
  function buildLibraryCardContextMenu(ev, cardEl) {
    const chk = cardEl.querySelector(".library-item-check");
    const libId = chk && chk.dataset ? chk.dataset.id : "";
    const globalState = window.state || {};
    const item = (globalState.library || []).find((x) => x.id === libId);
    if (!item) return;

    const mediaUrl = `/api/library/${encodeURIComponent(item.id)}/file`;

    showContextMenu(ev.clientX, ev.clientY, cardEl, item.kind === "video" ? "VIDEO" : "IMAGE", item.prompt || item.id, [
      {
        icon: "👁",
        label: item.kind === "video" ? "Xem phát thử Video lớn" : "Xem phóng to Ảnh thành phẩm",
        accent: true,
        onClick: () => {
          const mediaHtml =
            item.kind === "video"
              ? `<video src="${mediaUrl}" controls autoplay style="width:100%;max-height:68vh;border-radius:10px;background:#000;"></video>`
              : `<img src="${mediaUrl}" style="width:100%;max-height:68vh;object-fit:contain;border-radius:10px;background:#000;">`;
          openUniversalModal(
            `<span class="step">${esc(item.kind.toUpperCase())}</span><h2 style="font-size:15.5px;color:#38bdf8;">👁 Xem Thành Phẩm Thư Viện</h2>`,
            `${mediaHtml}
             <div class="hhd-studio-kv" style="margin-top:10px;"><small>Prompt gốc</small><div>${esc(item.prompt || "—")}</div></div>`,
            "760px"
          );
        },
      },
      {
        icon: chk && chk.checked ? "☐" : "☑",
        label: chk && chk.checked ? "Bỏ tích chọn thành phẩm" : "Tích chọn thành phẩm này",
        onClick: () => {
          if (chk) chk.click();
        },
      },
      {
        icon: "📂",
        label: "Mở vị trí file trên máy tính",
        disabled: !item.output_file,
        onClick: () => apiJson("/api/open-path", "POST", { path: item.output_file }),
      },
      {
        icon: "📋",
        label: "Sao chép Prompt gốc",
        onClick: () => copyText(item.prompt || "", "Prompt gốc"),
      },
      { sep: true },
      {
        icon: "🗑",
        label: "Xóa thành phẩm này khỏi Thư viện",
        danger: true,
        onClick: async () => {
          if (!confirm("Xóa thành phẩm này khỏi Thư viện?")) return;
          await apiJson("/api/library/delete-selected", "POST", { ids: [item.id] });
          if (typeof window.refresh === "function") await window.refresh();
          toast("🗑 Đã xóa thành phẩm khỏi Thư viện.");
        },
      },
    ]);
  }

  function buildQueueRowContextMenu(ev, trEl) {
    const actionBtn = trEl.querySelector("[data-id]");
    const chk = trEl.querySelector("input[type='checkbox'][data-id]");
    const taskId = (actionBtn && actionBtn.dataset.id) || (chk && chk.dataset.id) || "";
    const globalState = window.state || {};
    const task = (globalState.tasks || []).find((t) => t.id === taskId);
    if (!task) return;

    showContextMenu(ev.clientX, ev.clientY, trEl, `TASK #${task.seq || ""}`, task.prompt || task.id, [
      {
        icon: "👁",
        label: "Xem đầy đủ Prompt & Chi tiết Tác vụ",
        onClick: () => {
          openUniversalModal(
            `<span class="step">TASK #${esc(task.seq || "")}</span><h2 style="font-size:16px;color:#38bdf8;">Chi Tiết Tác Vụ Hàng Đợi (${esc(task.status)})</h2>`,
            `<div class="hhd-studio-kv"><small>Trạng thái hiện tại</small><div><b>${esc(task.status)}</b> ${task.error ? `— <span style="color:#fca5a5;">${esc(task.error)}</span>` : ""}</div></div>
             <div class="hhd-studio-kv"><small>Nội dung Prompt</small><div style="max-height:260px;overflow-y:auto;font-family:Consolas,monospace;font-size:12px;">${esc(task.prompt || "")}</div></div>`,
            "680px"
          );
        },
      },
      {
        icon: "📋",
        label: "Sao chép Prompt của tác vụ này",
        onClick: () => copyText(task.prompt || "", "Prompt tác vụ"),
      },
      {
        icon: "📂",
        label: "Mở file thành phẩm trên máy",
        disabled: !task.output_file,
        onClick: () => apiJson("/api/open-path", "POST", { path: task.output_file }),
      },
      {
        icon: "🔄",
        label: "Gửi chạy lại tác vụ này (Retry)",
        accent: ["failed", "cancelled"].includes(task.status),
        disabled: !["failed", "cancelled", "done"].includes(task.status),
        onClick: async () => {
          const retryBtn = trEl.querySelector('[data-action="retry"], [title*="lại"]');
          if (retryBtn) {
            retryBtn.click();
          } else {
            await apiJson(`/api/tasks/${encodeURIComponent(task.id)}/retry`, "POST");
            if (typeof window.refresh === "function") await window.refresh();
            toast("🔄 Đã xếp hàng chạy lại tác vụ!");
          }
        },
      },
      { sep: true },
      {
        icon: "🗑",
        label: "Xóa tác vụ này khỏi danh sách",
        danger: true,
        onClick: async () => {
          await apiJson("/api/hhd/tasks/purge-selected-media", "POST", { ids: [task.id], delete_files: false });
          if (typeof window.refresh === "function") await window.refresh();
          toast("🗑 Đã xóa tác vụ khỏi hàng đợi.");
        },
      },
    ]);
  }

  // ===========================================================================
  // 3F. CHUỘT PHẢI & HỘP SỬA PROMPT ĐỒNG NHẤT CHO CẢNH MV CA SĨ / VOICE → VIDEO
  // ===========================================================================

  let hiddenMediaPicker = null;

  function pickLocalMediaFile(onFilePicked) {
    if (!hiddenMediaPicker) {
      hiddenMediaPicker = document.createElement("input");
      hiddenMediaPicker.type = "file";
      hiddenMediaPicker.accept = "image/png,image/jpeg,image/webp,video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm";
      hiddenMediaPicker.hidden = true;
      document.body.appendChild(hiddenMediaPicker);
    }
    hiddenMediaPicker.value = "";
    hiddenMediaPicker.onchange = () => {
      const f = hiddenMediaPicker.files && hiddenMediaPicker.files[0];
      if (f) onFilePicked(f);
    };
    hiddenMediaPicker.click();
  }

  function fmtSceneTime(sec) {
    const v = Math.max(0, Math.floor(Number(sec || 0)));
    const m = Math.floor(v / 60);
    const s = v % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function lookupVsProjectSync(vsId) {
    const lsBridge = window.__hhdLipSyncBridge;
    if (lsBridge && typeof lsBridge.getProject === "function") {
      const p1 = lsBridge.getProject(vsId);
      if (p1) return p1;
    }
    const vsBridge = window.__hhdVoiceSlideBridge;
    if (vsBridge && typeof vsBridge.getProject === "function") {
      const p2 = vsBridge.getProject(vsId);
      if (p2) return p2;
    }
    return null;
  }

  function lookupAllBankCharsSync() {
    const map = new Map();
    const b = bridge();
    ((b && b.state && b.state.characters) || []).forEach((c) => {
      if (c && c.id) map.set(c.id, c);
    });
    const lsBridge = window.__hhdLipSyncBridge;
    if (lsBridge && typeof lsBridge.getCharacters === "function") {
      (lsBridge.getCharacters() || []).forEach((c) => {
        if (c && c.id) map.set(c.id, c);
      });
    }
    const vsBridge = window.__hhdVoiceSlideBridge;
    if (vsBridge && typeof vsBridge.getCharacters === "function") {
      (vsBridge.getCharacters() || []).forEach((c) => {
        if (c && c.id) map.set(c.id, c);
      });
    }
    return Array.from(map.values());
  }

  function notifyVsProjectChanged(updatedProj) {
    const lsBridge = window.__hhdLipSyncBridge;
    if (lsBridge) {
      if (updatedProj && typeof lsBridge.applyUpdatedProject === "function") {
        lsBridge.applyUpdatedProject(updatedProj);
      } else if (typeof lsBridge.refresh === "function") {
        lsBridge.refresh();
      }
    }
    const vsBridge = window.__hhdVoiceSlideBridge;
    if (vsBridge) {
      if (updatedProj && typeof vsBridge.applyUpdatedProject === "function") {
        vsBridge.applyUpdatedProject(updatedProj);
      } else if (typeof vsBridge.refresh === "function") {
        vsBridge.refresh();
      }
    }
    if (typeof window.refreshState === "function") {
      try {
        window.refreshState();
      } catch (_) {}
    }
  }

  function countFailedOrMissingScenes(proj) {
    const activeStates = ["queued", "waiting_image", "running", "connecting_account", "opening_chat", "sending", "generating", "downloading"];
    return (proj?.slides || []).filter((s) => {
      const isVid = String(s.media_type || "image").toLowerCase() === "video";
      if (isVid) return !s.video_path && !activeStates.includes(String(s.video_status || ""));
      return !s.image_path && !activeStates.includes(String(s.image_status || ""));
    }).length;
  }

  async function uploadReplacementMediaForScene(vsId, slideIdx, fileObj) {
    const fd = new FormData();
    fd.append("file", fileObj);
    const r = await fetch(`/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${slideIdx}/upload-image`, {
      method: "POST",
      body: fd,
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
    if (d.project) notifyVsProjectChanged(d.project);
    toast(`✅ Đã thay Cảnh #${slideIdx} bằng ${d.kind === "video" ? "Video" : "Ảnh"} từ máy tính!`);
  }

  function openMvScenePreviewModal(proj, s) {
    const idx = Number(s.index || 1);
    const vPath = s.video_path || "";
    const iPath = s.image_path || "";
    const errTxt = s.video_error || s.error || "";
    const mediaHtml = vPath
      ? `<video src="/api/hhd/postprod/stream?path=${encodeURIComponent(vPath)}" controls autoplay loop playsinline style="width:100%;max-height:56vh;border-radius:10px;background:#000;display:block;"></video>`
      : iPath
      ? `<img src="/api/hhd/postprod/stream?path=${encodeURIComponent(iPath)}" style="width:100%;max-height:56vh;object-fit:contain;border-radius:10px;background:#000;display:block;">`
      : `<div style="padding:28px;border-radius:10px;border:1px dashed rgba(248,113,113,0.45);background:rgba(15,23,42,0.85);text-align:center;color:#fca5a5;">
           ⚠️ Cảnh #${idx} chưa có Video hoàn tất${errTxt ? `<div style="margin-top:8px;font-size:12px;color:#fecdd3;">Chi tiết phản hồi Muse: ${esc(errTxt)}</div>` : ""}
         </div>`;

    openUniversalModal(
      `<span class="step">CẢNH #${idx}</span><h2 style="font-size:16px;color:#f472b6;">👁 Chi Tiết Cảnh #${idx} (${fmtSceneTime(s.start)} → ${fmtSceneTime(s.end)})</h2>`,
      `${mediaHtml}
       <div class="hhd-studio-kv" style="margin-top:10px;"><small>🎵 Lời hát / Phụ đề</small><div>${esc(s.subtitle || "(Nhạc dạo / Không lời)")}</div></div>
       <div class="hhd-studio-kv"><small>🖼 Prompt Bối cảnh</small><div style="font-size:12px;">${esc(s.prompt || "—")}</div></div>
       <div class="hhd-studio-kv"><small>🎥 Lệnh chuyển động Video Muse</small><div style="font-size:12px;">${esc(s.video_prompt || "—")}</div></div>
       <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;flex-wrap:wrap;">
         <button type="button" class="btn secondary" id="ctx-mv-prev-copy">📋 Copy Full Prompt</button>
         <button type="button" class="btn primary" id="ctx-mv-prev-edit" style="background:linear-gradient(135deg,#ec4899,#8b5cf6);color:#fff;font-weight:800;">✏️ Mở Hộp Sửa Đồng Nhất &amp; Tạo Lại Video</button>
       </div>`,
      "760px",
      (dlg) => {
        dlg.querySelector("#ctx-mv-prev-copy").onclick = () =>
          copyText(s.full_video_prompt || s.full_prompt || s.prompt || "", `Full Prompt Cảnh #${idx}`);
        dlg.querySelector("#ctx-mv-prev-edit").onclick = () => {
          dlg.close();
          openMvSceneConsistentEditorModal(proj.id, idx);
        };
      }
    );
  }

  async function openMvSceneConsistentEditorModal(vsId, slideIdx) {
    let proj = lookupVsProjectSync(vsId);
    if (!proj) {
      const res = await apiJson(`/api/hhd/voice-slide/${encodeURIComponent(vsId)}`);
      proj = res.project;
    }
    if (!proj) return toast("Không tìm thấy dữ liệu dự án!", true);

    const slides = proj.slides || [];
    const idx = Number(slideIdx);
    const curSlide = slides.find((x) => Number(x.index) === idx);
    if (!curSlide) return toast(`Không tìm thấy Cảnh #${idx}!`, true);

    const prevSlide = slides.find((x) => Number(x.index) === idx - 1) || null;
    const nextSlide = slides.find((x) => Number(x.index) === idx + 1) || null;

    const allChars = lookupAllBankCharsSync();
    const projChars = (proj.selected_char_ids || [])
      .map((cid) => allChars.find((c) => c.id === cid))
      .filter(Boolean);
    const leadChar = projChars[0] || null;
    const leadTag = leadChar ? String(leadChar.tag || "SINGER").toUpperCase() : "";
    const curTagsSet = new Set(
      (Array.isArray(curSlide.char_tags)
        ? curSlide.char_tags
        : leadChar && leadChar.tag
        ? [leadChar.tag]
        : []
      ).map((t) => String(t).toUpperCase())
    );
    const lockedWardrobe = proj.auto_singer_wardrobe || (leadChar && leadChar.clothing) || "Tự động đồng bộ theo Phong cách & Ánh sáng sân khấu";
    const errReason = String(curSlide.video_error || curSlide.error || "").trim();
    const isVidScene = String(curSlide.media_type || "video").toLowerCase() === "video";

    const b = bridge();
    const tplObj = ((b && b.state && b.state.templates) || []).find((t) => t.template_id === proj.template_id);
    const styleName = tplObj ? tplObj.name : proj.template_id || "Mặc định điện ảnh";

    const singerCheckboxesHtml = projChars.length
      ? projChars
          .map((c, idxC) => {
            const tg = String(c.tag || "SINGER").toUpperCase();
            const isOn = curTagsSet.has(tg);
            return `
              <label style="display:inline-flex;align-items:center;gap:6px;background:rgba(9,13,22,0.78);padding:5px 10px 5px 6px;border-radius:8px;border:1px solid ${idxC === 0 ? "rgba(236,72,153,0.45)" : "rgba(56,189,248,0.45)"};cursor:pointer;margin:0;">
                <input type="checkbox" class="ctx-mv-char-chk" data-tag="${esc(tg)}" ${isOn ? "checked" : ""} style="width:14px;height:14px;margin:0;">
                ${c.ref ? `<img src="/api/refs/${encodeURIComponent(c.ref)}" style="width:28px;height:28px;border-radius:5px;object-fit:cover;">` : "🎤"}
                <span style="font-size:11.5px;color:#f8fafc;font-weight:700;">${esc(c.name)} <code style="font-size:9.5px;color:#94a3b8;">${esc(tg)}</code></span>
              </label>`;
          })
          .join("")
      : `<span style="font-size:11.5px;color:#94a3b8;">Chưa khóa ảnh ca sĩ riêng (Đồng bộ theo Style &amp; Bối cảnh chung)</span>`;

    openUniversalModal(
      `<span class="step">CẢNH #${idx}/${slides.length}</span>
       <h2 style="font-size:16px;color:#f472b6;">✏️ Sửa Prompt Khóa Đồng Nhất &amp; Tạo Lại Video (${fmtSceneTime(curSlide.start)} → ${fmtSceneTime(curSlide.end)})</h2>`,
      `<div style="display:flex;flex-direction:column;gap:10px;">
        <!-- 1. HỘP MỎ NEO KHÓA ĐỒNG NHẤT TOÀN DỰ ÁN -->
        <div style="padding:10px 12px;border-radius:10px;background:rgba(16,185,129,0.1);border:1px solid rgba(52,211,153,0.4);">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
            <strong style="font-size:12px;color:#6ee7b7;">🔒 Mỏ Neo Đồng Nhất Toàn MV (Tích chọn 1 người = Hát Solo · Tích cả 2 = Hòa giọng Song ca · Bỏ tích hết = Sân khấu không người)</strong>
            <span class="badge" style="background:rgba(139,92,246,0.25);color:#e9d5ff;font-size:10.5px;">🎨 Style: ${esc(styleName)}</span>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            ${singerCheckboxesHtml}
            ${
              proj.master_stage_ref
                ? `<div style="display:inline-flex;align-items:center;gap:6px;padding:4px 9px;border-radius:8px;background:rgba(6,78,59,0.35);border:1px solid rgba(52,211,153,0.45);">
                     <img src="/api/refs/${encodeURIComponent(proj.master_stage_ref)}" style="width:28px;height:28px;border-radius:5px;object-fit:cover;">
                     <span style="font-size:11px;color:#6ee7b7;font-weight:700;">👗 Đã ghim Mẫu Đồ Sân Khấu</span>
                   </div>`
                : ""
            }
          </div>
          <div style="margin-top:6px;font-size:11px;color:#cbd5e1;line-height:1.4;">
            <b style="color:#fde68a;">👘 Trang phục khóa xuyên suốt:</b> ${esc(String(lockedWardrobe).slice(0, 190))}
          </div>
        </div>

        ${
          errReason
            ? `<div style="padding:8px 11px;border-radius:8px;background:rgba(244,63,94,0.13);border:1px solid rgba(248,113,113,0.45);font-size:11.5px;color:#fecdd3;">
                 <b>⚠️ Lý do Muse báo lỗi ở lần quay trước:</b> ${esc(errReason.slice(0, 260))}
                 <div style="color:#fde68a;margin-top:3px;font-size:11px;">💡 Bấm nút <b>🪄 AI Viết Lại Đồng Nhất</b> bên dưới để tự động đổi sang góc máy Trung cảnh 3/4 mượt &amp; gỡ cụm từ nhạy cảm của Muse!</div>
               </div>`
            : ""
        }

        <!-- 2. MẠCH CẢNH LIỀN KỀ TRƯỚC & SAU -->
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <div style="padding:7px 9px;border-radius:8px;background:rgba(15,23,42,0.82);border:1px solid rgba(148,163,184,0.2);font-size:11px;">
            <b style="color:#7dd3fc;">⬅ Cảnh trước ${prevSlide ? `#${prevSlide.index} (${fmtSceneTime(prevSlide.start)})` : "(Mở đầu MV)"}:</b>
            <div style="color:#cbd5e1;margin-top:2px;max-height:42px;overflow:hidden;">${esc(prevSlide ? `${prevSlide.subtitle ? `[${prevSlide.subtitle}] ` : ""}${prevSlide.prompt || ""}` : "Đây là phân cảnh mở đầu tiên của bài.")}</div>
          </div>
          <div style="padding:7px 9px;border-radius:8px;background:rgba(15,23,42,0.82);border:1px solid rgba(148,163,184,0.2);font-size:11px;">
            <b style="color:#7dd3fc;">➡ Cảnh sau ${nextSlide ? `#${nextSlide.index} (${fmtSceneTime(nextSlide.start)})` : "(Kết bài)"}:</b>
            <div style="color:#cbd5e1;margin-top:2px;max-height:42px;overflow:hidden;">${esc(nextSlide ? `${nextSlide.subtitle ? `[${nextSlide.subtitle}] ` : ""}${nextSlide.prompt || ""}` : "Đây là phân cảnh khép lại cuối bài.")}</div>
          </div>
        </div>

        <!-- 3. TRỢ LÝ AI VIẾT LẠI PROMPT ĐỒNG NHẤT -->
        <div style="padding:10px 12px;border-radius:10px;background:linear-gradient(135deg,rgba(236,72,153,0.13),rgba(139,92,246,0.13));border:1px solid rgba(236,72,153,0.42);">
          <div style="font-size:12px;font-weight:800;color:#fbcfe8;margin-bottom:6px;">🪄 Nhờ AI Viết Lại Prompt Đảm Bảo Đồng Nhất 100% Trang Phục · Gương Mặt · Mạch Cảnh</div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:6px;">
            <button type="button" class="studio-preset-chip ctx-mv-hint-chip" data-hint="Đổi sang góc máy trung cảnh 3/4 mượt mà, giữ nguyên ca sĩ và trang phục, tránh cận mặt quá sát để không lỗi Muse">📷 Trung cảnh 3/4 mượt (Khử lỗi Muse)</button>
            <button type="button" class="studio-preset-chip ctx-mv-hint-chip" data-hint="Quay góc máy xoay vòng orbital quanh sân khấu lung linh, ca sĩ biểu diễn truyền cảm giữa ánh đèn">🎥 Góc máy xoay vòng sân khấu</button>
            <button type="button" class="studio-preset-chip ctx-mv-hint-chip" data-scenery="1" data-hint="Chuyển thành đại cảnh sân khấu và ánh sáng nghệ thuật lung linh không có người (B-roll chuyển cảnh mượt)">🏮 Đại cảnh sân khấu (Không người)</button>
            <button type="button" class="studio-preset-chip ctx-mv-hint-chip" data-hint="Tăng hiệu ứng tia sáng sân khấu, hạt bokeh và cảm xúc cao trào đồng bộ với điệp khúc">🔥 Tăng ánh sáng Cao trào</button>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <input id="ctx-mv-ai-inst" type="text" placeholder="Nhập yêu cầu sửa bằng Tiếng Việt (hoặc để trống để AI tự sửa lỗi &amp; làm mượt đồng nhất)..." style="flex:1;min-width:220px;font-size:12px;padding:7px 10px;">
            <button type="button" class="btn primary" id="ctx-mv-btn-ai-rewrite" style="padding:7px 13px;font-size:12px;background:linear-gradient(135deg,#ec4899,#7c3aed);color:#fff;font-weight:800;white-space:nowrap;">
              🪄 AI Viết Lại Đồng Nhất
            </button>
          </div>
          <div id="ctx-mv-ai-note" class="hidden" style="margin-top:6px;font-size:11.5px;color:#6ee7b7;font-weight:700;"></div>
        </div>

        <!-- 4. CÁC Ô NỘI DUNG CHỈNH SỬA TRỰC TIẾP -->
        <label style="font-size:11.5px;color:#cbd5e1;margin:0;">🎵 Lời hát / Phụ đề cảnh này (Để trống nếu là đoạn Nhạc dạo / Giang tấu không lời):
          <input id="ctx-mv-sub" type="text" value="${esc(curSlide.subtitle || "")}" placeholder="(Nhạc dạo / Ánh sáng không lời)" style="font-size:12.5px;margin-top:3px;">
        </label>

        <label style="font-size:11.5px;color:#cbd5e1;margin:0;">🖼 Prompt Bối cảnh &amp; Tạo hình đồng nhất (Scene Prompt — Tiếng Anh):
          <textarea id="ctx-mv-prompt" rows="3" style="font-size:12px;margin-top:3px;font-family:Consolas,monospace;">${esc(curSlide.prompt || "")}</textarea>
        </label>

        <label style="font-size:11.5px;color:#f9a8d4;margin:0;">🎥 Lệnh Chuyển động Camera &amp; Diễn xuất trên Muse Video (Motion Prompt — Tiếng Anh):
          <textarea id="ctx-mv-vprompt" rows="3" style="font-size:12px;margin-top:3px;font-family:Consolas,monospace;">${esc(curSlide.video_prompt || "")}</textarea>
        </label>

        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;padding-top:6px;border-top:1px solid rgba(148,163,184,0.18);">
          <label style="font-size:11.5px;color:#94a3b8;margin:0;display:flex;align-items:center;gap:6px;">
            <span>Chế độ tạo lại:</span>
            <select id="ctx-mv-regen-mode" style="width:auto;font-size:12px;padding:5px 8px;font-weight:700;color:#fbcfe8;">
              <option value="t2v" ${isVidScene ? "selected" : ""}>🎬 Quay thẳng Video Muse (Khóa Mặt + Trang Phục)</option>
              ${idx > 1 ? `<option value="chain">🔗 Quay Nối Tiếp Từ Frame Cuối Cảnh #${idx - 1}</option>` : ""}
              <option value="i2v">🎯 Vẽ Ảnh Khóa Mặt Trước → Quay Video I2V (2 Bước)</option>
              <option value="image" ${!isVidScene ? "selected" : ""}>🖼 Chỉ Vẽ Ảnh Tĩnh Cho Cảnh Này</option>
            </select>
          </label>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn secondary" id="ctx-mv-btn-cancel">Đóng</button>
            <button type="button" class="btn secondary" id="ctx-mv-btn-save-only" style="border-color:#38bdf8;color:#7dd3fc;font-weight:700;">💾 Chỉ Lưu Prompt</button>
            <button type="button" class="btn primary" id="ctx-mv-btn-save-shoot" style="background:linear-gradient(135deg,#10b981,#0284c7);color:#fff;font-weight:800;padding:8px 14px;">
              🎬 Lưu Đồng Nhất &amp; Tạo Lại Ngay
            </button>
          </div>
        </div>
      </div>`,
      "840px",
      (dlg) => {
        const getSelectedTags = () => {
          const chks = Array.from(dlg.querySelectorAll(".ctx-mv-char-chk"));
          if (!chks.length) return Array.from(curTagsSet);
          return chks.filter((c) => c.checked).map((c) => c.dataset.tag);
        };
        const inpInst = dlg.querySelector("#ctx-mv-ai-inst");
        const btnAi = dlg.querySelector("#ctx-mv-btn-ai-rewrite");
        const aiNote = dlg.querySelector("#ctx-mv-ai-note");
        const inpSub = dlg.querySelector("#ctx-mv-sub");
        const inpPrompt = dlg.querySelector("#ctx-mv-prompt");
        const inpVPrompt = dlg.querySelector("#ctx-mv-vprompt");
        const selMode = dlg.querySelector("#ctx-mv-regen-mode");

        dlg.querySelectorAll(".ctx-mv-hint-chip").forEach((chip) => {
          chip.onclick = () => {
            inpInst.value = chip.dataset.hint || "";
            if (chip.dataset.scenery === "1") {
              dlg.querySelectorAll(".ctx-mv-char-chk").forEach((c) => {
                c.checked = false;
              });
            }
            btnAi.click();
          };
        });

        btnAi.onclick = async () => {
          const oldTxt = btnAi.textContent;
          try {
            btnAi.disabled = true;
            btnAi.textContent = "⏳ AI đang viết đồng nhất...";
            const charTagsToSend = getSelectedTags();
            const wantScenery = projChars.length > 0 && charTagsToSend.length === 0;
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${idx}/rewrite-consistent`,
              "POST",
              {
                user_instruction: inpInst.value.trim(),
                subtitle: inpSub.value.trim(),
                char_tags: charTagsToSend,
                force_scenery_only: wantScenery,
                save_changes: false,
                auto_regenerate: false,
              }
            );
            if (res.rewritten) {
              inpPrompt.value = res.rewritten.prompt || "";
              inpVPrompt.value = res.rewritten.video_prompt || "";
              if (aiNote) {
                aiNote.textContent = `✨ ${res.rewritten.continuity_note_vi || "Đã viết lại Prompt đồng nhất!"}`;
                aiNote.classList.remove("hidden");
              }
              toast(`✨ Đã gợi ý xong Prompt đồng nhất cho Cảnh #${idx}! Kiểm tra rồi bấm "Lưu Đồng Nhất & Tạo Lại Ngay".`);
            }
          } catch (e) {
            toast(e.message, true);
          } finally {
            btnAi.disabled = false;
            btnAi.textContent = oldTxt;
          }
        };

        const submitChanges = async (autoRegen) => {
          const btnSaveOnly = dlg.querySelector("#ctx-mv-btn-save-only");
          const btnShoot = dlg.querySelector("#ctx-mv-btn-save-shoot");
          try {
            btnSaveOnly.disabled = true;
            btnShoot.disabled = true;
            const charTagsFinal = getSelectedTags();
            const modeVal = selMode.value || "t2v";
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${idx}`,
              "PATCH",
              {
                subtitle: inpSub.value.trim(),
                prompt: inpPrompt.value.trim(),
                video_prompt: inpVPrompt.value.trim(),
                char_tags: charTagsFinal,
                media_type: modeVal === "image" ? "image" : "video",
                auto_regenerate: autoRegen,
                regen_mode: modeVal,
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            dlg.close();
            toast(
              autoRegen
                ? `🎬 Đã lưu Prompt đồng nhất & đẩy Cảnh #${idx} vào hàng đợi Muse tạo lại ngay!`
                : `💾 Đã lưu cập nhật Prompt đồng nhất cho Cảnh #${idx}!`
            );
          } catch (e) {
            toast(e.message, true);
            btnSaveOnly.disabled = false;
            btnShoot.disabled = false;
          }
        };

        dlg.querySelector("#ctx-mv-btn-cancel").onclick = () => dlg.close();
        dlg.querySelector("#ctx-mv-btn-save-only").onclick = () => submitChanges(false);
        dlg.querySelector("#ctx-mv-btn-save-shoot").onclick = () => submitChanges(true);
      }
    );
  }

  function buildMvOrVoiceSlideSceneContextMenu(clientX, clientY, cardEl) {
    const vsId =
      cardEl.dataset.vsId ||
      cardEl.closest("[data-rendered-proj-id]")?.dataset.renderedProjId ||
      window.__hhdLipSyncBridge?.getActiveProjId?.() ||
      "";
    const idx = Number(cardEl.dataset.sidx || cardEl.dataset.slideIdx || 0);
    if (!vsId || !idx) return;

    const proj = lookupVsProjectSync(vsId);
    const slides = proj?.slides || [];
    const s = slides.find((x) => Number(x.index) === idx) || { index: idx };
    const failedTotal = proj ? countFailedOrMissingScenes(proj) : 0;
    const isErr = s.video_status === "failed" || s.image_status === "failed";
    const hasMedia = Boolean(s.video_path || s.image_path);
    const headerState = isErr ? "⚠️ Lỗi cảnh" : s.video_path ? "✅ Đã có Video" : s.image_path ? "🖼 Đã có Ảnh" : "⏳ Đang chờ/quay";
    const timeRange = s.start !== undefined ? `${fmtSceneTime(s.start)} → ${fmtSceneTime(s.end)}` : "";

    showContextMenu(
      clientX,
      clientY,
      cardEl,
      `CẢNH #${idx}`,
      `${timeRange ? `${timeRange} · ` : ""}${headerState}`,
      [
        {
          icon: "🎯",
          label: `AI Sửa Đồng Nhất + Vẽ Ảnh Khóa Mặt ➔ Quay I2V (Chuẩn 95% ⭐)`,
          accent: true,
          onClick: async () => {
            toast(`🎯 Đang viết lại đồng nhất Cảnh #${idx} + Vẽ ảnh khóa mặt & đồ sân khấu trước rồi quay Video I2V...`);
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${idx}/rewrite-consistent`,
              "POST",
              {
                save_changes: true,
                auto_regenerate: true,
                regen_mode: "i2v",
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast(`🎯 Đã xếp hàng Cảnh #${idx} theo quy trình 2 bước [Ảnh Khóa Mặt ➔ Video I2V]!`);
          },
        },
        {
          icon: "✨",
          label: `AI Viết Lại Prompt Đồng Nhất & Quay Nhanh T2V`,
          onClick: async () => {
            toast(`🪄 AI đang viết lại Prompt đồng nhất (khử lỗi Muse) & đẩy quay lại Cảnh #${idx}...`);
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${idx}/rewrite-consistent`,
              "POST",
              {
                save_changes: true,
                auto_regenerate: true,
                regen_mode: "t2v",
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast(`🎬 Đã viết lại đồng nhất & xếp hàng quay lại Cảnh #${idx} trên Muse Video!`);
          },
        },
        {
          icon: "✏️",
          label: `Sửa Prompt Chi Tiết (Khóa Đồng Nhất) & Tạo Lại...`,
          onClick: () => openMvSceneConsistentEditorModal(vsId, idx),
        },
        {
          icon: "🎬",
          label: `Tạo lại Video ngay (Giữ nguyên Prompt hiện tại)`,
          onClick: async () => {
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/generate-videos`,
              "POST",
              {
                slide_indices: [idx],
                use_i2v: false,
                force: true,
                auto_render: true,
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast(`🎬 Đã đẩy Cảnh #${idx} vào hàng đợi Muse quay lại Video ngay!`);
          },
        },
        {
          icon: "🔗",
          label: idx > 1 ? `Tạo lại Video nối tiếp từ Frame cuối Cảnh #${idx - 1}` : "Quay nối Frame cảnh trước (Áp dụng từ Cảnh #2)",
          disabled: idx <= 1,
          onClick: async () => {
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/generate-videos`,
              "POST",
              {
                slide_indices: [idx],
                chain_frames: true,
                use_i2v: false,
                force: true,
                auto_render: true,
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast(`🔗 Đã gửi quay Cảnh #${idx} nối mượt từ Frame cuối của Cảnh #${idx - 1}!`);
          },
        },
        {
          icon: "🎯",
          label: `Vẽ Ảnh Khóa Mặt Trước → Quay Video I2V (2 Bước)`,
          onClick: async () => {
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/generate-videos`,
              "POST",
              {
                slide_indices: [idx],
                use_i2v: true,
                force: true,
                auto_render: true,
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast(
              res.waiting_image > 0
                ? `🎯 Đang vẽ Ảnh khóa mặt Cảnh #${idx} trước, xong sẽ tự động quay tiếp thành Video I2V!`
                : `🎥 Đã lấy Ảnh Cảnh #${idx} làm First-Frame quay Video I2V!`
            );
          },
        },
        {
          icon: "🏮",
          label: `Đổi sang Đại Cảnh Sân Khấu (Không Người) & Quay Lại`,
          onClick: async () => {
            toast(`🏮 Đang chuyển Cảnh #${idx} sang đại cảnh ánh sáng sân khấu đồng nhất & quay lại...`);
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${idx}/rewrite-consistent`,
              "POST",
              {
                force_scenery_only: true,
                user_instruction: "Chuyển thành đại cảnh sân khấu và ánh sáng nghệ thuật đồng nhất không có người",
                save_changes: true,
                auto_regenerate: true,
                regen_mode: "t2v",
              }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast(`🏮 Đã đổi Cảnh #${idx} sang đại cảnh sân khấu đồng nhất & đang quay trên Muse!`);
          },
        },
        {
          icon: "👗",
          label: proj?.master_stage_ref
            ? "Vẽ lại Ảnh Mẫu Trang Phục Sân Khấu (#2) cho toàn MV"
            : "Tạo Ảnh Mẫu Trang Phục Sân Khấu (#2) khóa đồng bộ 95%",
          onClick: async () => {
            const res = await apiJson(
              `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/generate-master-look`,
              "POST",
              { auto_continue: false }
            );
            if (res.project) notifyVsProjectChanged(res.project);
            toast("👗 Đang vẽ Ảnh Mẫu Trang Phục Sân Khấu Chuẩn (#2) trên Muse Image (~25 giây)!");
          },
        },
        ...(failedTotal > 0
          ? [
              { sep: true },
              {
                icon: "🎯",
                label: `Siêu Đồng Bộ 95%: Khóa Đồ & Quay Bù ${failedTotal} Cảnh Lỗi (I2V)`,
                accent: true,
                onClick: async () => {
                  toast(`🎯 Đang viết lại đồng nhất ${failedTotal} cảnh lỗi + Khóa Ảnh Mẫu Đồ Sân Khấu & quay bù I2V...`);
                  const res = await apiJson(
                    `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/retry-failed-consistent`,
                    "POST",
                    { rewrite_prompts: true, regen_mode: "i2v", ensure_master_look: true }
                  );
                  if (res.project) notifyVsProjectChanged(res.project);
                  toast(
                    res.generating_master_look_first
                      ? `👗 Đang tạo Ảnh Mẫu Đồ Sân Khấu trước (~25s), xong sẽ tự động vẽ ảnh khóa mặt & quay I2V cho ${failedTotal} cảnh!`
                      : `🎯 Đã làm mới đồng nhất ${res.rewritten_count || 0} cảnh & nạp vào quy trình 2 bước I2V!`
                  );
                },
              },
            ]
          : []),
        { sep: true },
        {
          icon: "👁",
          label: hasMedia ? `Xem phóng to Video/Ảnh & Chi tiết Cảnh #${idx}` : `Xem nguyên nhân lỗi & Prompt Cảnh #${idx}`,
          onClick: () => openMvScenePreviewModal(proj || { id: vsId }, s),
        },
        {
          icon: "📁",
          label: `Thay Cảnh #${idx} bằng Ảnh / Video từ máy tính...`,
          onClick: () =>
            pickLocalMediaFile((fileObj) => {
              uploadReplacementMediaForScene(vsId, idx, fileObj).catch((err) => toast(err.message, true));
            }),
        },
        {
          icon: "📋",
          label: `Sao chép Full Prompt Cảnh #${idx}`,
          onClick: () => copyText(s.full_video_prompt || s.full_prompt || s.prompt || "", `Prompt Cảnh #${idx}`),
        },
        {
          icon: "📂",
          label: `Mở vị trí file Cảnh #${idx} trên máy tính`,
          disabled: !hasMedia,
          onClick: () => apiJson("/api/open-path", "POST", { path: s.video_path || s.image_path }),
        },
      ]
    );
  }

  // ===========================================================================
  // 4. KHỞI TẠO LISTENER TOÀN CỤC
  // ===========================================================================

  function installContextMenuListeners() {
    document.addEventListener("contextmenu", (ev) => {
      // Giữ nguyên menu chuột phải gốc của hệ điều hành khi bôi đen / nhập chữ trong ô văn bản
      if (ev.target.closest("input, textarea, select, [contenteditable='true']")) {
        return;
      }

      const mvSceneCard = ev.target.closest(".ls-scene-card, .vs-slide-row");
      if (mvSceneCard) {
        ev.preventDefault();
        buildMvOrVoiceSlideSceneContextMenu(ev.clientX, ev.clientY, mvSceneCard);
        return;
      }

      const styleCard = ev.target.closest(".studio-lookbook-card");
      if (styleCard) {
        ev.preventDefault();
        buildStyleContextMenu(ev, styleCard);
        return;
      }

      const charCard = ev.target.closest(".hhd-char-card");
      if (charCard) {
        ev.preventDefault();
        buildCharContextMenu(ev, charCard);
        return;
      }

      const setCard = ev.target.closest(".studio-set-card");
      if (setCard) {
        ev.preventDefault();
        buildSetContextMenu(ev, setCard);
        return;
      }

      const sbCard = ev.target.closest(".studio-sb-card");
      if (sbCard) {
        ev.preventDefault();
        buildStoryboardCardContextMenu(ev, sbCard);
        return;
      }

      const libCard = ev.target.closest("#library-grid .media-card");
      if (libCard) {
        ev.preventDefault();
        buildLibraryCardContextMenu(ev, libCard);
        return;
      }

      const queueRow = ev.target.closest("#video-rows tr, #image-rows tr, #film-workspace-rows tr");
      if (queueRow) {
        ev.preventDefault();
        buildQueueRowContextMenu(ev, queueRow);
      }
    });

    document.addEventListener("click", (ev) => {
      if (menuEl && !ev.target.closest(".hhd-ctx-menu")) {
        closeContextMenu();
      }
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") closeContextMenu();
    });

    window.addEventListener("scroll", closeContextMenu, true);
    window.addEventListener("resize", closeContextMenu);
  }

  window.HHDContextMenu = {
    showContextMenu,
    openUniversalModal,
    openAddWardrobeModal,
    openStyleDetailModal,
    openCharacterDetailModal,
    openSetDetailModal,
    openMvSceneConsistentEditorModal,
    openMvSceneContextMenuAt: buildMvOrVoiceSlideSceneContextMenu,
    closeContextMenu,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", installContextMenuListeners);
  } else {
    installContextMenuListeners();
  }
})();
