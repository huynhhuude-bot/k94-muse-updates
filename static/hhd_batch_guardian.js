/* -*- coding: utf-8 -*-
 * HHD Muse AI Studio Pro - Quản Gia Dự Án, Thư Mục Thư Viện, Tự Cứu Cảnh Lỗi (3x + AI) & Tự Ghép Phim
 * Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
 */
(function () {
  "use strict";

  if (window.__hhdBatchGuardianInstalled) return;
  window.__hhdBatchGuardianInstalled = true;

  const gState = {
    folderMode: localStorage.getItem("hhd_lib_folder_mode") !== "flat",
    activeFolderId: null,
    searchQuery: "",
    foldersByKind: { video: [], image: [] },
    lastFetchKey: "",
    loadingFolders: false,
    mergingFolderIds: new Set(),
  };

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

  function notify(msg, isError) {
    const t = $id("toast");
    if (t) {
      t.textContent = msg;
      t.classList.remove("hidden");
      t.style.borderColor = isError ? "#ef4444" : "#10b981";
      clearTimeout(window.__hhdToastTimer);
      window.__hhdToastTimer = setTimeout(() => t.classList.add("hidden"), 4500);
    } else if (typeof window.toast === "function") {
      window.toast(msg);
    } else {
      alert(msg);
    }
  }

  async function guardianApi(url, method = "GET", body = null) {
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

  function getCurrentLibKind() {
    try {
      if (typeof libraryKind === "string" && libraryKind) return libraryKind;
    } catch (_) {}
    const act = document.querySelector(".library-tab.active");
    return (act && act.dataset.libraryKind) || "video";
  }

  // ===========================================================================
  // 1. BỌC FETCH CHO /api/batches & /api/video-sets (GỬI TÊN DỰ ÁN & CỜ TỰ GHÉP)
  // ===========================================================================
  const origFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    try {
      const urlStr = typeof input === "string" ? input : (input && input.url) || "";
      const method = ((init && init.method) || "GET").toUpperCase();

      if (method === "POST" && /\/api\/batches(\?|$)/.test(urlStr)) {
        let isVideoBatch = true;
        if (init && typeof init.body === "string") {
          try {
            const parsed = JSON.parse(init.body);
            if (parsed && parsed.kind && parsed.kind !== "video") {
              isVideoBatch = false;
            }
          } catch (_) {}
        }
        if (isVideoBatch) {
          init = Object.assign({}, init || {});
          const hdrs = new Headers(init.headers || {});
          const nameEl = $id("hhd-video-project-name");
          const mergeEl = $id("hhd-video-auto-merge");
          const pName = nameEl ? nameEl.value.trim() : "";
          const autoM = mergeEl ? mergeEl.checked : true;
          if (pName) {
            hdrs.set("X-HHD-Project-Name", encodeURIComponent(pName));
          }
          hdrs.set("X-HHD-Auto-Merge", autoM ? "1" : "0");
          init.headers = hdrs;

          const res = await origFetch(input, init);
          if (res.ok && nameEl && pName) {
            nameEl.value = "";
            setTimeout(() => {
              notify(`📂 Đã tạo thư mục dự án riêng "${pName}" (Tự ghép phim & Tự cứu lỗi 3x + AI)!`);
            }, 350);
          }
          gState.lastFetchKey = "";
          return res;
        }
      } else if (method === "POST" && /\/api\/video-sets(\?|$)/.test(urlStr)) {
        init = Object.assign({}, init || {});
        const hdrs = new Headers(init.headers || {});
        const setMergeEl = $id("hhd-set-auto-merge");
        const autoM = setMergeEl ? setMergeEl.checked : true;
        hdrs.set("X-HHD-Auto-Merge", autoM ? "1" : "0");
        init.headers = hdrs;
        const res = await origFetch(input, init);
        gState.lastFetchKey = "";
        return res;
      }
    } catch (e) {
      console.warn("[Batch Guardian] fetch hook warning:", e);
    }
    return origFetch(input, init);
  };

  // ===========================================================================
  // 2. KHUNG ĐẶT TÊN DỰ ÁN RIÊNG & TỰ GHÉP Ở TAB TẠO VIDEO & CHẠY THEO SET
  // ===========================================================================
  function mountComposerGuardianControls() {
    // 2A. Tab Tạo Video (#view-video)
    const videoOut = $id("video-output");
    if (videoOut && videoOut.parentElement && !$id("hhd-video-project-box")) {
      const outLabel = videoOut.parentElement;
      const box = document.createElement("div");
      box.id = "hhd-video-project-box";
      box.className = "hhd-guardian-proj-box";
      box.innerHTML = `
        <div class="hhd-guardian-proj-head">
          <span class="hhd-guardian-proj-title">📂 Tên Dự Án / Tập Phim (Thư mục riêng ở Thư viện)</span>
          <span class="hhd-guardian-pill">🛡 Tự Cứu 3x + AI &amp; Tự Ghép</span>
        </div>
        <input id="hhd-video-project-name" type="text" maxlength="90" class="hhd-guardian-proj-input"
               placeholder="Nhập tên dự án (VD: Tập 01 - Hồi Ức 2010)... Để trống sẽ tự tạo thư mục theo giờ">
        <label class="hhd-guardian-toggle-row">
          <input type="checkbox" id="hhd-video-auto-merge" checked>
          <span>🔗 <b>Tự động ghép nối tất cả cảnh</b> chung dự án thành 1 video hoàn chỉnh ngay khi tạo xong</span>
        </label>
        <div class="hhd-guardian-subnote">
          ⚡ <b>Bảo vệ hoàn thành 100%:</b> Cảnh lỗi tự mở chat mới <b>Render lại 3 lần</b> ➔ Nếu vẫn kẹt, <b>AI tự tạo lại Prompt giữ nguyên nội dung &amp; nhân vật đồng nhất</b> rồi Render tiếp cho tới khi hoàn thành!
        </div>
      `;
      outLabel.parentElement.insertBefore(box, outLabel);
    }

    // 2B. Tab Chạy Theo Set (#view-video-sets)
    const setsOut = $id("sets-output");
    if (setsOut && setsOut.parentElement && !$id("hhd-set-guardian-box")) {
      const setOutLabel = setsOut.parentElement;
      const sbox = document.createElement("div");
      sbox.id = "hhd-set-guardian-box";
      sbox.className = "hhd-guardian-proj-box";
      sbox.innerHTML = `
        <div class="hhd-guardian-proj-head">
          <span class="hhd-guardian-proj-title">🎬 Tự Ghép Set &amp; Cứu Cảnh Lỗi Thông Minh</span>
          <span class="hhd-guardian-pill">Mỗi Set = 1 Thư Mục Riêng</span>
        </div>
        <label class="hhd-guardian-toggle-row">
          <input type="checkbox" id="hhd-set-auto-merge" checked>
          <span>🔗 <b>Tự động ghép các video trong cùng 1 Set</b> thành 1 phim dài ngay khi Set hoàn tất</span>
        </label>
        <div class="hhd-guardian-subnote">
          🛡 Cảnh lỗi trong Set tự động <b>Render lại 3 lần</b> ➔ Nếu không được, <b>AI tự sửa lại Prompt đồng nhất nội dung</b> và Render tiếp cho hoàn thành rồi mới ghép phim!
        </div>
      `;
      setOutLabel.insertAdjacentElement("afterend", sbox);
    }
  }

  // ===========================================================================
  // 3. NÚT 1-CLICK "TỰ CỨU CẢNH LỖI (3x + AI) & TỰ GHÉP" TRÊN HÀNG ĐỢI
  // ===========================================================================
  async function handleRescueErrorsClick(btnEl) {
    if (btnEl.disabled) return;
    const origHtml = btnEl.innerHTML;
    btnEl.disabled = true;
    btnEl.innerHTML = "⏳ Đang kích hoạt cứu lỗi 3x + AI...";
    try {
      const res = await guardianApi("/api/hhd/guardian/rescue-errors", "POST", { kind: "video" });
      if (res.rescued_count > 0) {
        notify(
          `🛡 Đã đưa ${res.rescued_count} cảnh lỗi vào dây chuyền Tự Render lại 3 lần ➔ AI sửa đồng nhất ➔ Tự ghép phim!`
        );
      } else {
        notify("✅ Hiện không có cảnh video nào bị kẹt lỗi! Chế độ bảo vệ tự động vẫn đang trực chiến.");
      }
      if (typeof window.refresh === "function") {
        await window.refresh();
      }
    } catch (err) {
      notify(`❌ Không thể kích hoạt cứu lỗi: ${err.message}`, true);
    } finally {
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
      syncQueueErrorCounts();
    }
  }

  function mountQueueRescueButtons() {
    // Hàng đợi Tạo Video
    const vToolbar = document.querySelector("#view-video .queue-toolbar");
    if (vToolbar && !$id("hhd-btn-rescue-video")) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "hhd-btn-rescue-video";
      btn.className = "hhd-btn-rescue-guardian";
      btn.title = "Tự động mở luồng sạch Render lại 3 lần các cảnh lỗi, nếu vẫn lỗi AI tự viết lại Prompt đồng nhất rồi Render tiếp & Tự ghép phim!";
      btn.innerHTML = "🛡 Tự Cứu Cảnh Lỗi (3x + AI)";
      btn.onclick = () => handleRescueErrorsClick(btn);
      const spacer = vToolbar.querySelector(".spacer");
      if (spacer) {
        vToolbar.insertBefore(btn, spacer);
      } else {
        vToolbar.appendChild(btn);
      }
    }

    // Hàng đợi Chạy Theo Set
    const sHead = document.querySelector("#view-video-sets .head-actions");
    if (sHead && !$id("hhd-btn-rescue-sets")) {
      const sBtn = document.createElement("button");
      sBtn.type = "button";
      sBtn.id = "hhd-btn-rescue-sets";
      sBtn.className = "hhd-btn-rescue-guardian";
      sBtn.innerHTML = "🛡 Tự Cứu Cảnh Lỗi (3x + AI)";
      sBtn.onclick = () => handleRescueErrorsClick(sBtn);
      sHead.prepend(sBtn);
    }

    // Hàng đợi Single Chat
    const fStop = $id("film-btn-stop-run");
    if (fStop && fStop.parentElement && !$id("hhd-btn-rescue-film")) {
      const fBtn = document.createElement("button");
      fBtn.type = "button";
      fBtn.id = "hhd-btn-rescue-film";
      fBtn.className = "hhd-btn-rescue-guardian";
      fBtn.innerHTML = "🛡 Cứu Cảnh Lỗi (3x + AI)";
      fBtn.onclick = () => handleRescueErrorsClick(fBtn);
      fStop.parentElement.appendChild(fBtn);
    }
  }

  function syncQueueErrorCounts() {
    let errCnt = 0;
    try {
      const tasks = (window.state && Array.isArray(window.state.tasks) && window.state.tasks) || [];
      errCnt = tasks.filter(
        (t) =>
          (!t.kind || t.kind === "video") &&
          (t.status === "failed" || t.status === "needs_review")
      ).length;
    } catch (_) {}

    ["hhd-btn-rescue-video", "hhd-btn-rescue-sets", "hhd-btn-rescue-film"].forEach((id) => {
      const btn = $id(id);
      if (!btn || btn.disabled) return;
      if (errCnt > 0) {
        btn.classList.add("has-errors");
        btn.innerHTML = `🛡 Tự Cứu ${errCnt} Cảnh Lỗi (3x + AI) &amp; Tự Ghép`;
      } else {
        btn.classList.remove("has-errors");
        btn.innerHTML = "🛡 Tự Cứu Cảnh Lỗi (3x + AI)";
      }
    });
  }

  // Bổ sung nút AI Sửa Prompt Đồng Nhất trong #edit-dialog nếu bản hiện tại chưa gắn
  function ensureEditDialogPromptDoctor() {
    const editPrompt = $id("edit-prompt");
    if (!editPrompt || !editPrompt.parentElement) return;
    if ($id("hhd-edit-prw-box") || $id("hhd-guardian-edit-prw")) return;

    const bar = document.createElement("div");
    bar.id = "hhd-guardian-edit-prw";
    bar.style.cssText =
      "margin:8px 0;padding:9px 11px;border-radius:8px;background:rgba(8,47,73,0.42);border:1px solid rgba(56,189,248,0.35);display:flex;gap:7px;align-items:center;flex-wrap:wrap;";
    bar.innerHTML = `
      <strong style="font-size:12px;color:#7dd3fc;">🩺 AI Sửa Prompt Đồng Nhất:</strong>
      <select id="hhd-gedit-prw-mode" style="font-size:11.5px;padding:4px 7px;flex:1;min-width:170px;">
        <option value="policy_safe">🛡 Né kiểm duyệt &amp; Chống treo Muse (Giữ 100% nội dung)</option>
        <option value="cinematic_sync">🎬 Nâng tầm điện ảnh mượt mà (Khóa chặt nhân vật)</option>
        <option value="concise_antihang">⚡ Rút gọn súc tích chuẩn 10s (Giữ thoại &amp; hành động)</option>
      </select>
      <button type="button" class="btn primary" id="hhd-gedit-prw-run" style="padding:5px 11px;font-size:12px;background:#0284c7;">
        ✨ AI Viết Lại Ngay
      </button>
    `;
    editPrompt.parentElement.insertAdjacentElement("afterend", bar);

    const runBtn = $id("hhd-gedit-prw-run");
    if (runBtn) {
      runBtn.onclick = async () => {
        const raw = (editPrompt.value || "").trim();
        if (!raw) {
          notify("Ô Prompt đang trống!", true);
          return;
        }
        let taskId = "";
        const metaTxt = ($id("edit-meta") && $id("edit-meta").textContent) || "";
        const mSeq = metaTxt.match(/Task\s+(\d+)/i);
        if (mSeq && window.state && Array.isArray(window.state.tasks)) {
          const seqNum = parseInt(mSeq[1], 10);
          const found = window.state.tasks.find((t) => Number(t.seq) === seqNum);
          if (found) taskId = found.id || "";
        }
        const mode = ($id("hhd-gedit-prw-mode") && $id("hhd-gedit-prw-mode").value) || "policy_safe";
        const oldTxt = runBtn.textContent;
        runBtn.disabled = true;
        runBtn.textContent = "⏳ Đang sửa đồng nhất...";
        try {
          const res = await guardianApi("/api/hhd/prompt-rewriter/rewrite-single", "POST", {
            prompt: raw,
            mode: mode,
            task_id: taskId,
          });
          if (res.rewritten_prompt) {
            editPrompt.value = res.rewritten_prompt;
            editPrompt.dispatchEvent(new Event("input", { bubbles: true }));
            notify("✅ AI đã tạo lại Prompt mới & giữ đồng nhất nhân vật, bối cảnh!");
          }
        } catch (e) {
          notify(`❌ Lỗi AI sửa Prompt: ${e.message}`, true);
        } finally {
          runBtn.disabled = false;
          runBtn.textContent = oldTxt;
        }
      };
    }
  }

  // ===========================================================================
  // 4. THƯ VIỆN THEO THƯ MỤC DỰ ÁN / SET RIÊNG BIỆT (#view-library)
  // ===========================================================================
  async function downloadGuardianMediaItem(item, fallbackName = "Phim_HHD_Muse.mp4") {
    if (!item) return;
    const suggested =
      item.filename ||
      (item.output_file ? String(item.output_file).split(/[\\/]/).pop() : "") ||
      fallbackName;

    // 1. Ưu tiên hộp thoại Save As gốc của PyWebView DesktopApi (nếu có item.id trong library_items)
    if (item.id && window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_library_file === "function") {
      try {
        const pyRes = await window.pywebview.api.save_library_file(item.id);
        if (pyRes && pyRes.saved) {
          notify(`💾 Đã lưu phim thành công vào: ${pyRes.path || suggested}`);
          return;
        }
        if (pyRes && pyRes.cancelled) return;
      } catch (ePy) {
        console.warn("[Batch Guardian] pywebview save_library_file fallback:", ePy);
      }
    }

    // 2. Hộp thoại Save As Windows gốc qua /api/hhd/save-file-as (hỗ trợ cả file nằm trực tiếp trên ổ cứng)
    if (item.output_file) {
      try {
        const svRes = await guardianApi("/api/hhd/save-file-as", "POST", {
          path: item.output_file,
          suggested_name: suggested,
          reveal: true,
        });
        if (svRes && svRes.cancelled) return;
        if (svRes && svRes.saved_path) {
          notify(`💾 Đã lưu phim về máy: ${svRes.saved_path}`);
          return;
        }
      } catch (eSv) {
        console.warn("[Batch Guardian] /api/hhd/save-file-as fallback:", eSv);
      }
    }

    // 3. Tải ngầm qua luồng Blob (/api/library/{id}/file) — tuyệt đối không chuyển hướng trang làm đen màn hình!
    if (!item.id) {
      notify("Không tìm thấy mã tệp để tải xuống. Anh bấm '🗁 Hiện File Trên Ổ Cứng' để lấy trực tiếp file gốc nhé!", true);
      return;
    }
    notify(`⏳ Đang chuẩn bị tải tệp "${suggested}"...`);
    try {
      const resp = await fetch(`/api/library/${encodeURIComponent(item.id)}/file`);
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${resp.status}`);
      }
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = suggested;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
      notify(`✅ Đã tải xuống "${suggested}"!`);
    } catch (err) {
      notify(`❌ Không thể tải tệp: ${err.message}`, true);
    }
  }

  function openMediaPreviewModal(item, customTitle) {
    const dlg = $id("preview-dialog");
    if (!dlg || !item) return;
    const titleEl = $id("preview-title");
    const mediaEl = $id("preview-media");
    const promptEl = $id("preview-prompt");
    const dlEl = $id("preview-download");
    const openDirBtn = $id("open-output-folder");

    if (titleEl) {
      titleEl.textContent =
        customTitle ||
        (Number(item.seq) === 0
          ? "🏆 Video Ghép Hoàn Chỉnh Của Dự Án"
          : `Xem thành phẩm · Cảnh #${item.seq || ""}`);
    }
    if (mediaEl) {
      const prevUrl = `/api/library/${encodeURIComponent(item.id)}/preview`;
      if (item.kind === "image") {
        mediaEl.innerHTML = `<img src="${prevUrl}" alt="Preview" style="max-height:72vh;max-width:100%;border-radius:10px;display:block;margin:0 auto;">`;
      } else {
        mediaEl.innerHTML = `<video src="${prevUrl}" controls autoplay style="max-height:72vh;max-width:100%;border-radius:10px;display:block;margin:0 auto;background:#000;"></video>`;
      }
    }
    if (promptEl) {
      promptEl.textContent = item.prompt || "";
    }
    if (dlEl) {
      dlEl.href = item.id ? `/api/library/${encodeURIComponent(item.id)}/file` : "#";
      dlEl.setAttribute("download", item.filename || "Video_HHD_Muse.mp4");
      delete dlEl.dataset.downloadTask;
      if (item.id) {
        dlEl.dataset.downloadLibrary = item.id;
      } else {
        delete dlEl.dataset.downloadLibrary;
      }
      dlEl.onclick = (ev) => {
        if (item.id && window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_library_file === "function") {
          return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        downloadGuardianMediaItem(item);
      };
    }
    if (openDirBtn) {
      openDirBtn.onclick = (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        openDiskPath(item.output_file || "");
      };
    }
    if (!dlg.open) dlg.showModal();
  }

  async function openDiskPath(pathStr) {
    if (!pathStr) {
      notify("Chưa có đường dẫn thư mục trên ổ đĩa.", true);
      return;
    }
    try {
      await guardianApi("/api/hhd/guardian/open-folder", "POST", { path: pathStr });
    } catch (err) {
      notify(`Không mở được thư mục: ${err.message}`, true);
    }
  }

  async function mergeFolderNow(folder) {
    if (!folder || gState.mergingFolderIds.has(folder.folder_id)) return;
    gState.mergingFolderIds.add(folder.folder_id);
    renderGuardianFoldersUI();
    notify(`🎬 Đang chuẩn hóa FFmpeg & ghép toàn bộ các cảnh của "${folder.title}"...`);
    try {
      const res = await guardianApi("/api/hhd/guardian/merge-folder", "POST", {
        batch_ids: folder.batch_ids || [],
        batch_id: folder.primary_batch_id || "",
        primary_batch_id: folder.primary_batch_id || "",
        title: folder.title || "Phim_Ghep",
      });
      notify(
        `🏆 Đã ghép xong video hoàn chỉnh (${res.scene_count || ""} cảnh · ${Math.round(res.duration || 0)}s) cho "${folder.title}"!`
      );
      gState.lastFetchKey = "";
      try {
        if (typeof librarySignature !== "undefined") librarySignature = null;
      } catch (_) {}
      if (typeof window.refresh === "function") {
        await window.refresh();
      }
      await loadLibraryFolders(true);
    } catch (err) {
      notify(`❌ Ghép video thất bại: ${err.message}`, true);
    } finally {
      gState.mergingFolderIds.delete(folder.folder_id);
      renderGuardianFoldersUI();
    }
  }

  function clearSelectionIds(ids) {
    try {
      if (typeof librarySelection !== "undefined" && librarySelection) {
        ["video", "image"].forEach((k) => {
          if (librarySelection[k] && typeof librarySelection[k].delete === "function") {
            (ids || []).forEach((id) => librarySelection[k].delete(id));
          }
        });
        if (typeof updateLibrarySelection === "function") updateLibrarySelection();
      }
    } catch (_) {}
  }

  async function downloadZipForIds(ids, zipNameHint) {
    if (!ids || !ids.length) return;
    if (typeof window.downloadLibraryZip === "function") {
      await window.downloadLibraryZip(ids);
      return;
    }
    notify(`⏳ Đang đóng gói ZIP (${ids.length} mục)...`);
    const res = await fetch("/api/library/download-selected", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `HTTP ${res.status}`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    const safeTitle = String(zipNameHint || "HHD_Du_An")
      .replace(/[\\/:*?"<>|]+/g, "_")
      .slice(0, 60);
    a.download = `${safeTitle}.zip`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    notify(`✅ Đã tải xuống gói ZIP "${safeTitle}.zip"!`);
  }

  async function deleteFolderFromLibrary(folder) {
    if (!folder) return;
    const idSet = new Set(Array.isArray(folder.all_item_ids) ? folder.all_item_ids.filter(Boolean) : []);
    if (folder.merged_item && folder.merged_item.id) idSet.add(folder.merged_item.id);
    (folder.scene_items || []).forEach((it) => {
      if (it && it.id) idSet.add(it.id);
    });
    const allIds = Array.from(idSet);
    const batchIds = folder.folder_id !== "__unassigned__" && Array.isArray(folder.batch_ids) ? folder.batch_ids : [];
    if (!allIds.length && !batchIds.length) return;
    const totalCount = allIds.length || folder.total_count || folder.scene_count || 1;
    if (
      !confirm(
        `Xóa thư mục "${folder.title}" (${totalCount} mục) khỏi danh sách Thư viện?\n(Các file gốc trên ổ cứng vẫn được giữ an toàn)`
      )
    ) {
      return;
    }
    try {
      try {
        await guardianApi("/api/hhd/guardian/delete-folder", "POST", {
          ids: allIds,
          batch_ids: batchIds,
          kind: getCurrentLibKind(),
        });
      } catch (_) {
        await guardianApi("/api/library/delete-selected", "POST", { ids: allIds });
      }
      clearSelectionIds(allIds);
      if (gState.activeFolderId === folder.folder_id) {
        gState.activeFolderId = null;
      }
      gState.lastFetchKey = "";
      try {
        if (typeof librarySignature !== "undefined") librarySignature = null;
      } catch (_) {}
      if (typeof window.refresh === "function") {
        await window.refresh();
      }
      await loadLibraryFolders(true);
      notify(`🗑 Đã xóa thư mục "${folder.title}" khỏi Thư viện.`);
    } catch (err) {
      notify(`❌ Lỗi khi xóa: ${err.message}`, true);
    }
  }

  async function deleteSingleItemFromFolder(folder, item) {
    if (!item || !item.id) return;
    const label = Number(item.seq) > 0 ? `Cảnh #${item.seq}` : item.filename || "mục này";
    if (!confirm(`Xóa ${label} khỏi danh sách Thư viện?\n(File gốc trên ổ cứng vẫn được giữ an toàn)`)) {
      return;
    }
    try {
      await guardianApi("/api/library/delete-selected", "POST", { ids: [item.id] });
      clearSelectionIds([item.id]);
      gState.lastFetchKey = "";
      try {
        if (typeof librarySignature !== "undefined") librarySignature = null;
      } catch (_) {}
      if (typeof window.refresh === "function") {
        await window.refresh();
      }
      await loadLibraryFolders(true);
      notify(`🗑 Đã xóa ${label} khỏi Thư viện.`);
    } catch (err) {
      notify(`❌ Lỗi khi xóa: ${err.message}`, true);
    }
  }

  function ensureLibraryFolderScaffolding() {
    const libView = $id("view-library");
    const libGrid = $id("library-grid");
    const libTabs = libView && libView.querySelector(".library-tabs");
    if (!libView || !libGrid || !libTabs) return false;

    if (!$id("hhd-lib-mode-bar")) {
      const bar = document.createElement("div");
      bar.id = "hhd-lib-mode-bar";
      bar.className = "hhd-lib-mode-bar";
      bar.innerHTML = `
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <div class="hhd-lib-mode-switch">
            <button type="button" class="hhd-lib-mode-btn" id="hhd-lib-btn-folders">
              📂 Thư Mục Dự Án / Set
            </button>
            <button type="button" class="hhd-lib-mode-btn" id="hhd-lib-btn-flat">
              ▦ Tất Cả Lưới Phẳng
            </button>
          </div>
          <span id="hhd-lib-folder-summary" class="hint" style="margin:0;font-size:12px;"></span>
        </div>
        <div class="hhd-lib-mode-right">
          <input type="search" id="hhd-lib-folder-search" class="hhd-lib-search-input"
                 placeholder="🔍 Tìm tên dự án, tên set, nội dung...">
          <button type="button" class="btn secondary" id="hhd-lib-folder-refresh" style="padding:6px 11px;font-size:12px;">
            🔄 Làm mới
          </button>
        </div>
      `;
      libTabs.insertAdjacentElement("afterend", bar);

      $id("hhd-lib-btn-folders").onclick = () => {
        gState.folderMode = true;
        localStorage.setItem("hhd_lib_folder_mode", "folders");
        syncLibraryViewMode(true);
      };
      $id("hhd-lib-btn-flat").onclick = () => {
        gState.folderMode = false;
        gState.activeFolderId = null;
        localStorage.setItem("hhd_lib_folder_mode", "flat");
        syncLibraryViewMode(false);
      };
      $id("hhd-lib-folder-search").addEventListener("input", (e) => {
        gState.searchQuery = (e.target.value || "").trim().toLowerCase();
        renderGuardianFoldersUI();
      });
      $id("hhd-lib-folder-refresh").onclick = () => {
        loadLibraryFolders(true);
      };
    }

    if (!$id("hhd-lib-folders-container")) {
      const wrap = document.createElement("div");
      wrap.id = "hhd-lib-folders-container";
      libGrid.parentElement.insertBefore(wrap, libGrid);
    }

    return true;
  }

  async function loadLibraryFolders(force = false) {
    const kind = getCurrentLibKind();
    const libLen = (window.state && Array.isArray(window.state.library) && window.state.library.length) || 0;
    const fetchKey = `${kind}:${libLen}`;
    if (!force && gState.lastFetchKey === fetchKey && gState.foldersByKind[kind].length > 0) {
      renderGuardianFoldersUI();
      return;
    }
    if (gState.loadingFolders && !force) return;
    gState.loadingFolders = true;
    try {
      const res = await guardianApi(`/api/hhd/guardian/library-folders?kind=${encodeURIComponent(kind)}`);
      gState.foldersByKind[kind] = res.folders || [];
      gState.lastFetchKey = fetchKey;
    } catch (err) {
      console.warn("[Batch Guardian] loadLibraryFolders error:", err);
    } finally {
      gState.loadingFolders = false;
      renderGuardianFoldersUI();
    }
  }

  function formatTypeLabel(folderType) {
    switch (folderType) {
      case "set": return "📦 Set Video";
      case "film": return "🎞 Single Chat";
      case "voiceslide": return "🎙 Voice / MV";
      case "automovie": return "⚡ Auto-Movie";
      case "affiliate": return "🛍 Affiliate";
      default: return "🎬 Dự Án Riêng";
    }
  }

  function renderGuardianFoldersUI() {
    const container = $id("hhd-lib-folders-container");
    const summaryEl = $id("hhd-lib-folder-summary");
    if (!container) return;

    const kind = getCurrentLibKind();
    const allFolders = gState.foldersByKind[kind] || [];
    const q = gState.searchQuery;

    const filtered = !q
      ? allFolders
      : allFolders.filter((f) => {
          if ((f.title || "").toLowerCase().includes(q)) return true;
          if ((f.folder_path || "").toLowerCase().includes(q)) return true;
          return (f.scene_items || []).some((it) => (it.prompt || "").toLowerCase().includes(q));
        });

    if (summaryEl) {
      summaryEl.textContent = gState.folderMode
        ? `${allFolders.length} thư mục dự án / set riêng biệt`
        : "Đang xem toàn bộ file dạng lưới phẳng";
    }

    if (!gState.folderMode) {
      container.classList.add("hhd-guardian-hidden");
      return;
    }
    container.classList.remove("hhd-guardian-hidden");

    // NẾU ĐANG MỞ BÊN TRONG 1 THƯ MỤC CỤ THỂ (LEVEL 2)
    if (gState.activeFolderId) {
      const activeFolder = allFolders.find((f) => f.folder_id === gState.activeFolderId);
      if (!activeFolder) {
        gState.activeFolderId = null;
      } else {
        renderSingleFolderDetail(container, activeFolder, kind, allFolders.length);
        return;
      }
    }

    // LEVEL 1: LƯỚI CÁC THƯ MỤC DỰ ÁN / SET RIÊNG BIỆT
    if (!filtered.length) {
      container.innerHTML = `
        <div class="card" style="text-align:center;padding:38px 20px;color:#94a3b8;">
          <div style="font-size:32px;margin-bottom:8px;">📂</div>
          <strong style="color:#e2e8f0;font-size:15px;">${
            gState.loadingFolders
              ? "Đang tải danh sách Thư mục Dự án / Set..."
              : q
              ? "Không tìm thấy thư mục dự án nào khớp từ khóa."
              : "Chưa có thư mục thành phẩm nào trong Thư viện."
          }</strong>
          <p class="hint" style="margin-top:6px;">Mỗi dự án ở tab Tạo Video hoặc mỗi Set ở tab Chạy Theo Set sẽ tự động tạo 1 thư mục riêng gọn gàng tại đây.</p>
        </div>
      `;
      return;
    }

    container.innerHTML = `<div class="hhd-folder-grid">${filtered
      .map((f) => {
        const isMerging = gState.mergingFolderIds.has(f.folder_id);
        const hasMerged = Boolean(f.merged_item && f.merged_item.id);
        const coverId = f.cover_item_id || "";
        const prevUrl = coverId ? `/api/library/${encodeURIComponent(coverId)}/preview` : "";
        const dateShort = String(f.created_at || "").replace("T", " ").slice(0, 16);
        const canMerge = kind === "video" && Number(f.scene_count || 0) >= 2 && f.folder_id !== "__unassigned__";

        return `
          <article class="hhd-folder-card ${hasMerged ? "is-merged" : ""}" data-fid="${escHtml(f.folder_id)}">
            <div class="hhd-folder-thumb" data-action="open-detail" data-fid="${escHtml(f.folder_id)}">
              ${
                prevUrl
                  ? kind === "image"
                    ? `<img src="${prevUrl}" loading="lazy" alt="">`
                    : `<video src="${prevUrl}#t=0.15" preload="metadata" muted loop playsinline></video>`
                  : `<div style="font-size:36px;">📂</div>`
              }
              <div class="hhd-folder-badges-top">
                <span class="hhd-fbadge type">${escHtml(formatTypeLabel(f.folder_type))}</span>
                ${
                  kind === "video"
                    ? hasMerged
                      ? `<span class="hhd-fbadge merged-ok">✅ Đã ghép phim</span>`
                      : f.scene_count >= 2
                      ? `<span class="hhd-fbadge merged-wait">${f.scene_count} cảnh rời</span>`
                      : ""
                    : ""
                }
              </div>
              <span class="hhd-folder-count-pill">
                ${kind === "image" ? `🖼 ${f.scene_count} ảnh` : `🎬 ${f.scene_count} cảnh${hasMerged ? " + 1 Phim ghép" : ""}`}
              </span>
            </div>

            <div class="hhd-folder-body">
              <h3 class="hhd-folder-title" data-action="open-detail" data-fid="${escHtml(f.folder_id)}" title="${escHtml(f.title)}">
                📂 ${escHtml(f.title)}
              </h3>
              <div class="hhd-folder-meta">
                <span>🕒 ${escHtml(dateShort || "Mới tạo")}</span>
                ${f.ratio && kind === "video" ? `<span>📐 ${escHtml(f.ratio)}</span>` : ""}
              </div>

              <div class="hhd-folder-actions">
                <button type="button" class="hhd-fbtn primary" data-action="open-detail" data-fid="${escHtml(f.folder_id)}">
                  📂 Mở (${f.total_count || f.scene_count})
                </button>
                ${
                  hasMerged
                    ? `<button type="button" class="hhd-fbtn emerald" data-action="play-merged" data-fid="${escHtml(f.folder_id)}" title="Xem ngay Video đã tự động ghép của dự án này">
                        ▶ Phim Ghép
                      </button>`
                    : ""
                }
                ${
                  canMerge
                    ? `<button type="button" class="hhd-fbtn" data-action="merge-folder" data-fid="${escHtml(f.folder_id)}" ${isMerging ? "disabled" : ""} title="Ghép / Ghép lại toàn bộ cảnh trong thư mục này thành 1 video dài">
                        ${isMerging ? "⏳..." : hasMerged ? "🔄 Ghép lại" : "🔗 Ghép phim"}
                      </button>`
                    : ""
                }
                ${
                  f.folder_path
                    ? `<button type="button" class="hhd-fbtn" data-action="open-disk" data-fid="${escHtml(f.folder_id)}" title="Mở thư mục lưu trên ổ cứng Windows">
                        🗁
                      </button>`
                    : ""
                }
                <button type="button" class="hhd-fbtn danger" data-action="delete-folder" data-fid="${escHtml(f.folder_id)}" title="Xóa thư mục dự án này khỏi Thư viện">
                  🗑
                </button>
              </div>
            </div>
          </article>
        `;
      })
      .join("")}</div>`;

    // Hover phát xem trước mượt mà trên thẻ thư mục
    container.querySelectorAll(".hhd-folder-thumb video").forEach((vid) => {
      const card = vid.closest(".hhd-folder-card");
      if (!card) return;
      card.addEventListener("mouseenter", () => {
        vid.play().catch(() => {});
      });
      card.addEventListener("mouseleave", () => {
        try {
          vid.pause();
          vid.currentTime = 0.15;
        } catch (_) {}
      });
    });
  }

  function renderSingleFolderDetail(container, folder, kind, totalFolders) {
    const isMerging = gState.mergingFolderIds.has(folder.folder_id);
    const merged = folder.merged_item;
    const scenes = folder.scene_items || [];
    const canMerge = kind === "video" && scenes.length >= 2 && folder.folder_id !== "__unassigned__";

    container.innerHTML = `
      <div class="hhd-folder-detail-head">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <button type="button" class="hhd-fbtn" data-action="back-folders">
              ← Tất cả Thư mục (${totalFolders})
            </button>
            <span class="hhd-fbadge type">${escHtml(formatTypeLabel(folder.folder_type))}</span>
            <strong style="font-size:16px;color:#f8fafc;">📂 ${escHtml(folder.title)}</strong>
          </div>
          ${
            folder.folder_path
              ? `<small style="color:#94a3b8;font-size:11.5px;">🗁 Đường dẫn ổ cứng: <code style="color:#7dd3fc;">${escHtml(folder.folder_path)}</code></small>`
              : ""
          }
        </div>

        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${
            canMerge
              ? `<button type="button" class="hhd-fbtn emerald" data-action="merge-folder" data-fid="${escHtml(folder.folder_id)}" ${isMerging ? "disabled" : ""}>
                  ${isMerging ? "⏳ Đang ghép FFmpeg..." : merged ? `🔄 Ghép lại toàn bộ (${scenes.length} cảnh)` : `🎬 Ghép toàn bộ ${scenes.length} cảnh thành 1 Video`}
                </button>`
              : ""
          }
          ${
            folder.folder_path
              ? `<button type="button" class="hhd-fbtn" data-action="open-disk" data-fid="${escHtml(folder.folder_id)}">
                  📂 Mở Thư Mục Ổ Cứng
                </button>`
              : ""
          }
          <button type="button" class="hhd-fbtn" data-action="zip-folder" data-fid="${escHtml(folder.folder_id)}">
            ↓ Tải ZIP Dự Án
          </button>
          <button type="button" class="hhd-fbtn danger" data-action="delete-folder" data-fid="${escHtml(folder.folder_id)}">
            🗑 Xóa Khỏi Thư Viện
          </button>
        </div>
      </div>

      ${
        merged
          ? `
        <div class="hhd-master-merged-card">
          <video src="/api/library/${encodeURIComponent(merged.id)}/preview" controls preload="metadata"></video>
          <div style="display:flex;flex-direction:column;gap:9px;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="hhd-fbadge merged-ok" style="font-size:11.5px;padding:4px 10px;">🏆 VIDEO GHÉP HOÀN CHỈNH CỦA DỰ ÁN / SET</span>
            </div>
            <strong style="font-size:15px;color:#ecfdf5;line-height:1.4;">${escHtml(merged.prompt || folder.title)}</strong>
            <small style="color:#94a3b8;font-size:12px;">File: <code>${escHtml(merged.output_file || "")}</code></small>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
              <button type="button" class="hhd-fbtn emerald" data-action="preview-item" data-iid="${escHtml(merged.id)}" data-fid="${escHtml(folder.folder_id)}">
                🔍 Mở Màn Hình Lớn
              </button>
              <button type="button" class="hhd-fbtn primary" data-action="download-item" data-iid="${escHtml(merged.id)}" data-fid="${escHtml(folder.folder_id)}">
                ↓ Tải Phim Ghép (.MP4)
              </button>
              <button type="button" class="hhd-fbtn" data-action="reveal-item" data-iid="${escHtml(merged.id)}" data-fid="${escHtml(folder.folder_id)}">
                🗁 Hiện File Trên Ổ Cứng
              </button>
            </div>
          </div>
        </div>
      `
          : ""
      }

      <div style="margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;">
        <strong style="font-size:13.5px;color:#cbd5e1;">
          🎞 Danh sách phân cảnh thành phần (${scenes.length} ${kind === "image" ? "ảnh" : "cảnh"} · Sắp xếp đúng thứ tự Cảnh #1 ➔ #${scenes.length})
        </strong>
      </div>

      <div class="hhd-scene-grid">
        ${scenes
          .map((it, idx) => {
            const pUrl = `/api/library/${encodeURIComponent(it.id)}/preview`;
            const seqLabel = Number(it.seq) > 0 ? `Cảnh #${it.seq}` : `#${idx + 1}`;
            return `
              <div class="hhd-scene-card">
                <div class="hhd-scene-media">
                  ${
                    kind === "image"
                      ? `<img src="${pUrl}" loading="lazy" alt="">`
                      : `<video src="${pUrl}#t=0.1" preload="metadata" controls playsinline></video>`
                  }
                  <span class="hhd-scene-seq-badge">${escHtml(seqLabel)}</span>
                </div>
                <div class="hhd-scene-body">
                  <p class="hhd-scene-prompt" title="${escHtml(it.prompt || "")}">${escHtml(it.prompt || "(Không có mô tả)")}</p>
                  <div class="hhd-folder-actions">
                    <button type="button" class="hhd-fbtn primary" data-action="preview-item" data-iid="${escHtml(it.id)}" data-fid="${escHtml(folder.folder_id)}">
                      🔍 Phóng to
                    </button>
                    <button type="button" class="hhd-fbtn" data-action="download-item" data-iid="${escHtml(it.id)}" data-fid="${escHtml(folder.folder_id)}" title="Tải file này về máy">
                      ↓ Tải
                    </button>
                    <button type="button" class="hhd-fbtn" data-action="reveal-item" data-iid="${escHtml(it.id)}" data-fid="${escHtml(folder.folder_id)}" title="Mở vị trí file trên ổ cứng">
                      🗁
                    </button>
                    <button type="button" class="hhd-fbtn danger" data-action="delete-item" data-iid="${escHtml(it.id)}" data-fid="${escHtml(folder.folder_id)}" title="Xóa cảnh này khỏi Thư viện">
                      🗑
                    </button>
                  </div>
                </div>
              </div>
            `;
          })
          .join("")}
      </div>
    `;
  }

  // Bắt sự kiện click bên trong khu vực Thư Mục Thư Viện
  document.addEventListener("click", async (ev) => {
    const actEl = ev.target.closest("#hhd-lib-folders-container [data-action]");
    if (!actEl) return;
    const action = actEl.dataset.action;
    const fid = actEl.dataset.fid || "";
    const kind = getCurrentLibKind();
    const folders = gState.foldersByKind[kind] || [];
    const folder = folders.find((f) => f.folder_id === fid) || null;

    if (action === "back-folders") {
      gState.activeFolderId = null;
      renderGuardianFoldersUI();
      return;
    }
    if (action === "open-detail" && folder) {
      gState.activeFolderId = folder.folder_id;
      renderGuardianFoldersUI();
      return;
    }
    if (action === "play-merged" && folder && folder.merged_item) {
      openMediaPreviewModal(folder.merged_item, `🏆 ${folder.title} (Phim Đã Ghép Hoàn Chỉnh)`);
      return;
    }
    if (action === "merge-folder" && folder) {
      await mergeFolderNow(folder);
      return;
    }
    if (action === "open-disk" && folder) {
      await openDiskPath(folder.folder_path || "");
      return;
    }
    if (action === "delete-folder" && folder) {
      await deleteFolderFromLibrary(folder);
      return;
    }
    if (action === "zip-folder" && folder) {
      const ids = [];
      if (folder.merged_item && folder.merged_item.id) ids.push(folder.merged_item.id);
      (folder.scene_items || []).forEach((it) => {
        if (it && it.id) ids.push(it.id);
      });
      if (ids.length) {
        try {
          await downloadZipForIds(ids, folder.title || "HHD_Du_An");
        } catch (err) {
          notify(`Lỗi tải ZIP: ${err.message}`, true);
        }
      }
      return;
    }
    if ((action === "preview-item" || action === "reveal-item" || action === "delete-item" || action === "download-item") && folder) {
      const iid = actEl.dataset.iid || "";
      const allItems = (folder.merged_item ? [folder.merged_item] : []).concat(folder.scene_items || []);
      const item = allItems.find((x) => x && String(x.id || "") === iid) || (iid === "" ? folder.merged_item : null);
      if (!item) return;
      if (action === "preview-item") {
        openMediaPreviewModal(item);
      } else if (action === "download-item") {
        await downloadGuardianMediaItem(item, `${folder.title || "Video_HHD"}.mp4`);
      } else if (action === "delete-item") {
        await deleteSingleItemFromFolder(folder, item);
      } else {
        await openDiskPath(item.output_file || folder.folder_path || "");
      }
    }
  });

  // Khiên bảo vệ toàn cục: Chặn mọi thẻ <a> tải file (/api/library/... hoặc /api/files/...) tự điều hướng làm đen màn hình WebView!
  document.addEventListener("click", async (ev) => {
    const aEl = ev.target.closest('a[href^="/api/library/"], a[href^="/api/files/"]');
    if (!aEl) return;
    if (
      (aEl.dataset.downloadTask || aEl.dataset.downloadLibrary) &&
      window.pywebview &&
      window.pywebview.api &&
      typeof window.pywebview.api.save_task_file === "function"
    ) {
      return;
    }
    ev.preventDefault();
    ev.stopPropagation();
    let rawHref = aEl.getAttribute("href") || "";
    if (!rawHref || rawHref === "#") return;
    rawHref = rawHref.replace(/\/download$/, "/file");
    const fallbackFn = aEl.getAttribute("download") || rawHref.split("/").filter(Boolean).pop() || "HHD_Muse_Output.mp4";
    try {
      const resp = await fetch(rawHref);
      if (!resp.ok) {
        const errJson = await resp.json().catch(() => ({}));
        throw new Error(errJson.detail || `Không tìm thấy tệp trên máy chủ (HTTP ${resp.status})`);
      }
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const tmpA = document.createElement("a");
      tmpA.href = objUrl;
      tmpA.download = fallbackFn.includes(".") ? fallbackFn : `${fallbackFn}.mp4`;
      document.body.appendChild(tmpA);
      tmpA.click();
      tmpA.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
      notify("✅ Đã tải tệp thành phẩm về máy!");
    } catch (err) {
      notify(`❌ Lỗi tải tệp: ${err.message}`, true);
    }
  });

  function syncLibraryViewMode(triggerReload) {
    if (!ensureLibraryFolderScaffolding()) return;
    const btnFolders = $id("hhd-lib-btn-folders");
    const btnFlat = $id("hhd-lib-btn-flat");
    const searchInput = $id("hhd-lib-folder-search");
    const refreshBtn = $id("hhd-lib-folder-refresh");
    const libGrid = $id("library-grid");
    const bulkBar = document.querySelector("#view-library .library-bulk-bar");
    const folderWrap = $id("hhd-lib-folders-container");

    if (btnFolders) btnFolders.classList.toggle("active", gState.folderMode);
    if (btnFlat) btnFlat.classList.toggle("active", !gState.folderMode);
    if (searchInput) searchInput.classList.toggle("hhd-guardian-hidden", !gState.folderMode);
    if (refreshBtn) refreshBtn.classList.toggle("hhd-guardian-hidden", !gState.folderMode);

    if (gState.folderMode) {
      if (libGrid) libGrid.classList.add("hhd-guardian-hidden");
      if (bulkBar) bulkBar.classList.add("hhd-guardian-hidden");
      if (folderWrap) folderWrap.classList.remove("hhd-guardian-hidden");
      if (triggerReload) loadLibraryFolders(false);
      else renderGuardianFoldersUI();
    } else {
      if (folderWrap) folderWrap.classList.add("hhd-guardian-hidden");
      if (libGrid) libGrid.classList.remove("hhd-guardian-hidden");
      if (bulkBar) bulkBar.classList.remove("hhd-guardian-hidden");
    }
  }

  function installRenderLibraryHook() {
    if (typeof window.renderLibrary !== "function" || window.__hhdGuardianLibHooked) return;
    window.__hhdGuardianLibHooked = true;
    const prevRenderLibrary = window.renderLibrary;

    window.renderLibrary = function () {
      prevRenderLibrary.apply(this, arguments);
      const libView = $id("view-library");
      if (!libView || libView.classList.contains("hidden")) return;
      syncLibraryViewMode(true);
    };

    // Khi chuyển tab Video / Ảnh trong Thư viện thì quay về danh sách thư mục gốc của loại đó
    document.querySelectorAll("#view-library .library-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        gState.activeFolderId = null;
        setTimeout(() => {
          if (gState.folderMode) loadLibraryFolders(true);
        }, 60);
      });
    });
  }

  function bootBatchGuardianUI() {
    mountComposerGuardianControls();
    mountQueueRescueButtons();
    ensureEditDialogPromptDoctor();
    installRenderLibraryHook();
    syncQueueErrorCounts();

    const libView = $id("view-library");
    if (libView && !libView.classList.contains("hidden")) {
      syncLibraryViewMode(true);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootBatchGuardianUI);
  } else {
    bootBatchGuardianUI();
  }

  // Đồng bộ định kỳ số lượng cảnh lỗi trên nút Cứu Lỗi & cập nhật thư mục khi hoàn tất mới
  setInterval(() => {
    mountComposerGuardianControls();
    mountQueueRescueButtons();
    installRenderLibraryHook();
    syncQueueErrorCounts();
    const libView = $id("view-library");
    if (libView && !libView.classList.contains("hidden") && gState.folderMode) {
      loadLibraryFolders(false);
    }
  }, 2500);
})();
