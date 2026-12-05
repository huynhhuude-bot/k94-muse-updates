(() => {
  if (window.__hhdTikTokStudioLoaded) return;
  window.__hhdTikTokStudioLoaded = true;

  let activeJob = null;
  let jobRunning = false;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const ensureHud = () => {
    let hud = document.getElementById('hhd-tt-hud');
    if (hud) return hud;
    hud = document.createElement('div');
    hud.id = 'hhd-tt-hud';
    hud.style.cssText = [
      'position:fixed',
      'right:18px',
      'top:72px',
      'z-index:2147483647',
      'width:330px',
      'background:linear-gradient(180deg,#0f172a 0%,#090e17 100%)',
      'border:2px solid #fbbf24',
      'border-radius:12px',
      'padding:12px 14px',
      'color:#f8fafc',
      'font-family:system-ui,-apple-system,Segoe UI,sans-serif',
      'font-size:12.5px',
      'box-shadow:0 14px 36px rgba(0,0,0,0.65)',
      'display:none',
    ].join(';');
    hud.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
        <strong style="color:#fbbf24;font-size:13px;">🚀 HHD Muse · Auto TikTok Studio</strong>
        <button id="hhd-tt-hud-close" type="button" style="background:transparent;border:0;color:#94a3b8;cursor:pointer;font-size:14px;">✕</button>
      </div>
      <div id="hhd-tt-hud-title" style="font-weight:700;color:#e2e8f0;margin-bottom:5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"></div>
      <div id="hhd-tt-hud-step" style="padding:7px 9px;border-radius:8px;background:rgba(16,185,129,0.16);border:1px solid rgba(52,211,153,0.45);color:#6ee7b7;line-height:1.45;font-weight:600;">
        ⏳ Đang kết nối HHD Muse...
      </div>
      <div id="hhd-tt-hud-actions" style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">
        <button id="hhd-tt-copy-cap" type="button" style="flex:1;padding:5px 8px;border-radius:7px;border:1px solid rgba(56,189,248,0.45);background:rgba(2,132,199,0.2);color:#7dd3fc;font-size:11.5px;font-weight:700;cursor:pointer;">📋 Copy Caption</button>
        <button id="hhd-tt-copy-prod" type="button" style="flex:1;padding:5px 8px;border-radius:7px;border:1px solid rgba(251,191,36,0.45);background:rgba(245,158,11,0.18);color:#fde68a;font-size:11.5px;font-weight:700;cursor:pointer;">🏷 Copy Tên SP</button>
        <button id="hhd-tt-apply-cover" type="button" style="flex:1;padding:5px 8px;border-radius:7px;border:1px solid rgba(244,114,182,0.45);background:rgba(219,39,119,0.18);color:#fbcfe8;font-size:11.5px;font-weight:700;cursor:pointer;">🖼 Nạp Ảnh Bìa</button>
      </div>
    `;
    document.body.appendChild(hud);
    document.getElementById('hhd-tt-hud-close').onclick = () => { hud.style.display = 'none'; };
    document.getElementById('hhd-tt-copy-cap').onclick = async () => {
      if (activeJob && activeJob.caption_clean) {
        try { await navigator.clipboard.writeText(activeJob.caption_clean); } catch (_) {}
        setHudStep('✅ Đã copy lại Caption + Hashtag vào Clipboard!');
      }
    };
    document.getElementById('hhd-tt-copy-prod').onclick = async () => {
      if (activeJob && activeJob.product_title) {
        try { await navigator.clipboard.writeText(activeJob.product_title); } catch (_) {}
        setHudStep('🏷 Đã copy Tên sản phẩm để dán tìm nhanh trong Giỏ hàng!');
      }
    };
    document.getElementById('hhd-tt-apply-cover').onclick = async () => {
      if (activeJob && activeJob.thumbnail_path) {
        setHudStep('🖼 Đang nạp 02_Anh_Bia_Thumbnail.jpg vào ô Ảnh bìa...');
        const ok = await tryUploadCustomCover(activeJob.job_id, activeJob.app_port || 5173);
        setHudStep(ok ? '✅ Đã gắn Ảnh bìa 02_Anh_Bia_Thumbnail.jpg thành công!' : '💡 Hãy mở popup [Sửa ảnh bìa] -> [Tải ảnh bìa lên] rồi bấm lại nút [🖼 Nạp Ảnh Bìa]!');
      }
    };
    return hud;
  };

  const setHudStep = (msg, isError = false) => {
    const hud = ensureHud();
    hud.style.display = 'block';
    const st = document.getElementById('hhd-tt-hud-step');
    if (st) {
      st.textContent = msg;
      st.style.borderColor = isError ? 'rgba(248,113,113,0.6)' : 'rgba(52,211,153,0.45)';
      st.style.background = isError ? 'rgba(127,29,29,0.35)' : 'rgba(16,185,129,0.16)';
      st.style.color = isError ? '#fecaca' : '#6ee7b7';
    }
  };

  const reportJobStatus = (jobId, status, detail = '') => {
    chrome.runtime.sendMessage({
      type: 'HHD_TT_REPORT_STATUS',
      jobId,
      status,
      detail,
    });
  };

  // Tải file nhị phân (MP4 / JPG) qua cổng chunked streaming từ Service Worker background.js
  const fetchMediaBytesFromBg = (jobId, kind, portHint) => {
    return new Promise((resolve, reject) => {
      const chunks = [];
      let mime = kind === 'thumb' ? 'image/jpeg' : 'video/mp4';
      let filename = kind === 'thumb' ? '02_Anh_Bia_Thumbnail.jpg' : '01_Video_Hoan_Chinh.mp4';
      const port = chrome.runtime.connect({ name: 'hhd_tiktok_media_stream' });
      const timer = setTimeout(() => {
        try { port.disconnect(); } catch (_) {}
        reject(new Error('Quá thời gian tải tệp từ HHD Muse'));
      }, 45000);

      port.onMessage.addListener((msg) => {
        if (!msg) return;
        if (msg.type === 'META') {
          if (msg.mime) mime = msg.mime;
          if (msg.filename) filename = msg.filename;
        } else if (msg.type === 'CHUNK' && msg.b64) {
          const bin = atob(msg.b64);
          const u8 = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
          chunks.push(u8);
        } else if (msg.type === 'DONE') {
          clearTimeout(timer);
          try { port.disconnect(); } catch (_) {}
          const blob = new Blob(chunks, { type: mime });
          resolve(new File([blob], filename, { type: mime, lastModified: Date.now() }));
        } else if (msg.type === 'ERROR') {
          clearTimeout(timer);
          try { port.disconnect(); } catch (_) {}
          reject(new Error(msg.error || 'Lỗi đọc file'));
        }
      });

      port.postMessage({ jobId, kind, portHint });
    });
  };

  const waitForElement = async (finderFn, timeoutMs = 25000, intervalMs = 400) => {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const el = finderFn();
      if (el) return el;
      await sleep(intervalMs);
    }
    return null;
  };

  const findVideoFileInput = () => {
    const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
    return (
      inputs.find((el) => (el.accept || '').includes('video') || (el.accept || '').includes('.mp4')) ||
      inputs[0] ||
      null
    );
  };

  const findCaptionEditor = () => {
    const sels = [
      '[data-e2e*="caption"] [contenteditable="true"]',
      '.caption-editor [contenteditable="true"]',
      '.public-DraftEditor-content[contenteditable="true"]',
      '[contenteditable="true"][role="combobox"]',
      '.notranslate[contenteditable="true"]',
      'div[contenteditable="true"]',
    ];
    for (const s of sels) {
      const el = document.querySelector(s);
      if (el && el.offsetParent !== null) return el;
    }
    return null;
  };

  const fillTikTokCaptionNative = async (editor, captionText) => {
    if (!editor || !captionText) return false;
    editor.scrollIntoView({ behavior: 'smooth', block: 'center' });
    editor.focus();
    await sleep(250);

    // Xóa tên file mặc định (01_Video_Hoan_Chinh) do TikTok tự điền
    try {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(editor);
      sel.removeAllRanges();
      sel.addRange(range);
      await sleep(120);
      document.execCommand('selectAll', false, null);
      document.execCommand('delete', false, null);
      editor.dispatchEvent(new InputEvent('beforeinput', { inputType: 'deleteContentBackward', bubbles: true, cancelable: true }));
    } catch (_) {}
    await sleep(200);

    // Dán nội dung Caption + Hashtag qua ClipboardEvent chuẩn Lexical/DraftJS
    let inserted = false;
    try {
      const dt = new DataTransfer();
      dt.setData('text/plain', captionText);
      const pasteEv = new ClipboardEvent('paste', {
        clipboardData: dt,
        bubbles: true,
        cancelable: true,
      });
      editor.dispatchEvent(pasteEv);
      await sleep(350);
      if ((editor.innerText || '').trim().length >= Math.min(12, captionText.length)) {
        inserted = true;
      }
    } catch (_) {}

    if (!inserted) {
      try {
        editor.focus();
        document.execCommand('insertText', false, captionText);
        await sleep(250);
      } catch (_) {}
    }

    // Nhấn phím Space nhẹ ở cuối để TikTok đóng tag hashtag cuối cùng
    try {
      editor.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', code: 'Space', keyCode: 32, bubbles: true }));
      editor.dispatchEvent(new KeyboardEvent('keyup', { key: ' ', code: 'Space', keyCode: 32, bubbles: true }));
    } catch (_) {}
    return true;
  };

  const tryEnableAigcToggle = async () => {
    try {
      // Mở rộng mục "Xem thêm" / "Show more" nếu đang đóng
      const moreTexts = ['xem thêm', 'hiển thị thêm', 'show more', 'more options', 'cài đặt nâng cao'];
      for (const el of document.querySelectorAll('button, div, span')) {
        if (el.children.length > 2) continue;
        const t = (el.innerText || '').trim().toLowerCase();
        if (moreTexts.some((k) => t === k || t.startsWith(k))) {
          el.click();
          await sleep(450);
          break;
        }
      }

      // Tìm dòng "Nội dung do AI tạo" / "AI-generated content"
      const aigcKeys = ['nội dung do ai tạo', 'ai-generated content', 'ai generated content'];
      for (const labelEl of document.querySelectorAll('div, span, label, p')) {
        if (labelEl.children.length > 3) continue;
        const txt = (labelEl.innerText || '').trim().toLowerCase();
        if (aigcKeys.some((k) => txt.includes(k))) {
          let container = labelEl.parentElement;
          for (let depth = 0; depth < 5 && container; depth++) {
            const sw = container.querySelector('button[role="switch"], input[type="checkbox"], [aria-checked]');
            if (sw) {
              const isOn =
                sw.getAttribute('aria-checked') === 'true' ||
                sw.checked === true ||
                sw.classList.contains('checked');
              if (!isOn) {
                sw.click();
                await sleep(350);
                // Nếu có popup xác nhận "Bật" / "Turn on", bấm xác nhận
                for (const btn of document.querySelectorAll('button')) {
                  const bt = (btn.innerText || '').trim().toLowerCase();
                  if (bt === 'bật' || bt === 'turn on' || bt === 'xác nhận' || bt === 'confirm') {
                    btn.click();
                    break;
                  }
                }
              }
              return true;
            }
            container = container.parentElement;
          }
        }
      }
    } catch (_) {}
    return false;
  };

  const tryOpenProductLinkHelper = async (productTitle) => {
    if (!productTitle) return;
    try {
      try { await navigator.clipboard.writeText(productTitle); } catch (_) {}
      const addKeys = ['thêm liên kết', 'add link', 'gắn sản phẩm', 'thêm sản phẩm'];
      for (const btn of document.querySelectorAll('button, [role="button"]')) {
        const t = (btn.innerText || '').trim().toLowerCase();
        if (addKeys.some((k) => t.includes(k))) {
          btn.scrollIntoView({ behavior: 'smooth', block: 'center' });
          btn.style.boxShadow = '0 0 0 3px #fbbf24';
          break;
        }
      }
    } catch (_) {}
  };

  const findPostOrDraftButton = (mode) => {
    if (mode === 'save_draft') {
      const dBtn = document.querySelector('[data-e2e="save_draft_button"]');
      if (dBtn) return dBtn;
      for (const b of document.querySelectorAll('button')) {
        const t = (b.innerText || '').trim().toLowerCase();
        if (t.includes('lưu nháp') || t.includes('nháp') || t.includes('save to drafts') || t === 'draft') {
          return b;
        }
      }
    }
    const pBtn = document.querySelector('[data-e2e="post_video_button"]');
    if (pBtn) return pBtn;
    for (const b of document.querySelectorAll('button')) {
      const t = (b.innerText || '').trim().toLowerCase();
      if (t === 'đăng' || t === 'lên lịch' || t === 'post' || t === 'schedule') {
        return b;
      }
    }
    return null;
  };

  const waitUntilVideoUploadReady = async (mode, timeoutMs = 120000) => {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const btn = findPostOrDraftButton(mode);
      if (btn) {
        const disabled =
          btn.disabled ||
          btn.getAttribute('aria-disabled') === 'true' ||
          btn.classList.contains('disabled') ||
          getComputedStyle(btn).pointerEvents === 'none';
        if (!disabled) return btn;
      }
      await sleep(1200);
    }
    return null;
  };

  const tryUploadCustomCover = async (jobId, portHint) => {
    try {
      // Nếu chưa mở popup Sửa ảnh bìa, tự tìm và bấm "Sửa ảnh bìa" / "Chỉnh sửa ảnh bìa" / "Edit cover"
      let imgInput = Array.from(document.querySelectorAll('input[type="file"]')).find((el) =>
        (el.accept || '').toLowerCase().includes('image')
      );
      if (!imgInput) {
        const editKeys = ['sửa ảnh bìa', 'chỉnh sửa ảnh bìa', 'edit cover'];
        for (const el of document.querySelectorAll('div, span, button')) {
          if (el.children.length > 2) continue;
          const t = (el.innerText || '').trim().toLowerCase();
          if (editKeys.some((k) => t === k)) {
            el.click();
            await sleep(750);
            break;
          }
        }
        const upTabKeys = ['tải ảnh bìa lên', 'tải lên ảnh bìa', 'upload cover'];
        for (const el of document.querySelectorAll('div, span, button')) {
          if (el.children.length > 2) continue;
          const t = (el.innerText || '').trim().toLowerCase();
          if (upTabKeys.some((k) => t.includes(k))) {
            el.click();
            await sleep(550);
            break;
          }
        }
        imgInput = Array.from(document.querySelectorAll('input[type="file"]')).find((el) =>
          (el.accept || '').toLowerCase().includes('image')
        );
      }
      if (!imgInput) return false;

      const thumbFile = await fetchMediaBytesFromBg(jobId, 'thumb', portHint);
      const dt = new DataTransfer();
      dt.items.add(thumbFile);
      imgInput.files = dt.files;
      imgInput.dispatchEvent(new Event('change', { bubbles: true }));
      await sleep(1100);

      const confirmKeys = ['xác nhận', 'hoàn tất', 'confirm', 'apply', 'lưu'];
      for (const btn of document.querySelectorAll('button')) {
        const bt = (btn.innerText || '').trim().toLowerCase();
        if (confirmKeys.some((k) => bt === k) && !btn.disabled) {
          btn.click();
          await sleep(450);
          break;
        }
      }
      return true;
    } catch (_) {
      return false;
    }
  };

  const tryApplyScheduleOption = async (scheduleDateStr, scheduleTimeStr) => {
    if (!scheduleDateStr || !scheduleTimeStr) return false;
    try {
      for (const el of document.querySelectorAll('label, span, div, input[type="radio"]')) {
        if (el.children && el.children.length > 3) continue;
        const t = (el.innerText || '').trim().toLowerCase();
        if (t === 'lên lịch' || t === 'schedule') {
          el.click();
          await sleep(700);
          break;
        }
      }
      // Bấm chọn giờ & phút trong timepicker nếu có
      const [hh, mm] = scheduleTimeStr.split(':');
      const timeInputs = Array.from(document.querySelectorAll('input[readonly], [class*="time"] input'));
      const tInp = timeInputs.find((i) => /\d{1,2}:\d{2}/.test(i.value || ''));
      if (tInp) {
        tInp.click();
        await sleep(450);
        const opts = Array.from(document.querySelectorAll('[class*="timepicker"] span, [class*="time-picker"] li, [role="option"]'));
        const hOpt = opts.find((o) => (o.innerText || '').trim() === hh);
        if (hOpt) { hOpt.click(); await sleep(200); }
        const mOpt = opts.slice().reverse().find((o) => (o.innerText || '').trim() === mm);
        if (mOpt) { mOpt.click(); await sleep(200); }
        document.body.click();
      }
      return true;
    } catch (_) {
      return false;
    }
  };

  const executeUploadJob = async (job, portHint) => {
    if (!job || jobRunning) return;
    jobRunning = true;
    activeJob = job;

    const hud = ensureHud();
    hud.style.display = 'block';
    const titleEl = document.getElementById('hhd-tt-hud-title');
    if (titleEl) titleEl.textContent = '🛍 ' + (job.product_title || 'Video Affiliate');

    try {
      setHudStep('⏳ Bước 1/4: Đang nạp 01_Video_Hoan_Chinh.mp4 từ HHD Muse...');
      reportJobStatus(job.job_id, 'uploading_video', 'Đang bơm file MP4 vào TikTok Studio');

      const fileInp = await waitForElement(findVideoFileInput, 25000);
      if (!fileInp) {
        throw new Error('Không tìm thấy khung tải video (Hãy kiểm tra anh đã đăng nhập TikTok trên Chrome chưa)!');
      }

      const videoFile = await fetchMediaBytesFromBg(job.job_id, 'video', portHint);
      const dt = new DataTransfer();
      dt.items.add(videoFile);
      fileInp.files = dt.files;
      fileInp.dispatchEvent(new Event('change', { bubbles: true }));
      fileInp.dispatchEvent(new Event('input', { bubbles: true }));

      setHudStep('⏳ Bước 2/4: Đang chờ TikTok nhận Video & điền Caption + #Hashtag...');
      const editor = await waitForElement(findCaptionEditor, 35000);
      if (editor && job.caption_clean) {
        await sleep(900);
        await fillTikTokCaptionNative(editor, job.caption_clean);
      }
      reportJobStatus(job.job_id, 'filling_caption', 'Đã điền Caption & Hashtag');

      if (job.upload_cover && job.thumbnail_path) {
        setHudStep('🖼 Đang gắn tự động Ảnh bìa 02_Anh_Bia_Thumbnail.jpg...');
        await sleep(800);
        await tryUploadCustomCover(job.job_id, portHint);
      }

      if (job.aigc_label) {
        setHudStep('⏳ Bước 3/4: Đang bật nhãn Nội dung AI (AIGC) an toàn kênh...');
        await sleep(500);
        await tryEnableAigcToggle();
      }

      if (job.schedule_date && job.schedule_time) {
        setHudStep(`⏰ Đang bật chế độ Hẹn giờ (${job.schedule_time} · ${job.schedule_date})...`);
        await tryApplyScheduleOption(job.schedule_date, job.schedule_time);
      }

      if (job.publish_mode === 'assist_cart') {
        await tryOpenProductLinkHelper(job.product_title);
        const postBtn = await waitUntilVideoUploadReady('assist_cart', 90000);
        if (postBtn) {
          postBtn.style.boxShadow = '0 0 0 4px #fbbf24, 0 0 22px rgba(251,191,36,0.85)';
          postBtn.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
        const schedHint = job.schedule_time ? ` (Giờ vàng gợi ý: ${job.schedule_time} ${job.schedule_date})` : '';
        setHudStep(`✅ Đã điền xong Video + Caption + Nhãn AI!${schedHint} Anh kiểm tra/gắn Giỏ hàng rồi bấm [Đăng] nhé!`);
        reportJobStatus(job.job_id, 'ready_for_user', 'Đã điền sẵn 99% — Chờ bấm Đăng');
      } else if (job.publish_mode === 'save_draft') {
        setHudStep('⏳ Bước 4/4: Đang đợi tải lên 100% để tự bấm Lưu Nháp...');
        const draftBtn = await waitUntilVideoUploadReady('save_draft', 120000);
        if (!draftBtn) throw new Error('Nút Lưu nháp chưa sáng sau 2 phút tải video.');
        await sleep(800);
        draftBtn.click();
        setHudStep('📱 Đã Lưu Nháp thành công! Mở App TikTok trên điện thoại là thấy ngay!');
        reportJobStatus(job.job_id, 'draft_saved', 'Đã lưu vào Nháp TikTok');
      } else if (job.publish_mode === 'auto_post') {
        setHudStep('⏳ Bước 4/4: Đang đợi TikTok tải lên 100% để tự động bấm Đăng...');
        const postBtn = await waitUntilVideoUploadReady('auto_post', 120000);
        if (!postBtn) throw new Error('Nút Đăng chưa sẵn sàng sau 2 phút tải video.');
        await sleep(1000);
        postBtn.click();
        setHudStep('🎉 ĐÃ TỰ ĐỘNG BẤM ĐĂNG VIDEO LÊN TIKTOK THÀNH CÔNG!');
        reportJobStatus(job.job_id, 'posted', 'Đã tự động bấm Đăng thành công');
      }
    } catch (err) {
      setHudStep('⚠️ ' + (err.message || String(err)), true);
      reportJobStatus(job.job_id, 'error', err.message || String(err));
    } finally {
      jobRunning = false;
    }
  };

  const bootCheckPendingJob = () => {
    const hashParams = new URLSearchParams((location.hash || '').replace(/^#/, ''));
    const jobIdFromHash = hashParams.get('hhd_tt_job') || '';
    const portHint = hashParams.get('hhd_port') || '';

    chrome.runtime.sendMessage(
      {
        type: 'HHD_TT_FETCH_JOB',
        jobId: jobIdFromHash,
        portHint,
      },
      (resp) => {
        if (resp && resp.ok && resp.job) {
          executeUploadJob(resp.job, resp.port || portHint);
        }
      }
    );
  };

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === 'HHD_TT_TRIGGER_JOB' && msg.job) {
      executeUploadJob(msg.job, msg.port || '');
    }
  });

  setTimeout(bootCheckPendingJob, 1100);
})();
