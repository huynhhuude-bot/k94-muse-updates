# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Bộ Đăng & Lên Lịch Video Lên TikTok Studio Tự Động (v4.2.0)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Kiến trúc An Toàn Chống Bóp Tương Tác (Zero-Shadowban):
  - TUYỆT ĐỐI KHÔNG dùng Playwright / Selenium ẩn hay API lậu.
  - Đẩy trực tiếp gói thành phẩm (01_Video_Hoan_Chinh.mp4 + 02_Anh_Bia_Thumbnail.jpg + 03_Caption)
    sang Tab `tiktok.com/tiktokstudio/upload` trên chính trình duyệt Chrome thật đang mở của người dùng
    thông qua Tiện ích Cầu nối `Tien_Ich_Chrome_HHD_Muse` (v4.2.0).
  - Hỗ trợ:
      1. 3 Chế độ xuất bản:
         + `assist_cart`: Điền sẵn 99% (Video + Ảnh bìa + Caption + Hashtag + Nhãn AI + Mở gắn SP) chờ người dùng bấm Đăng.
         + `auto_post`: Tự động bấm Đăng / Hẹn giờ 100% ngay khi tải lên xong.
         + `save_draft`: Lưu Nháp / Chỉ mình tôi để mở nhanh trên App TikTok điện thoại.
      2. Tự gạt công tắc "Nội dung do AI tạo (AIGC)" chuẩn chính sách TikTok 2026.
      3. Bộ Rải Lịch Khung Giờ Vàng tự động (07:30 · 11:30 · 15:30 · 19:30 · 21:15).
      4. Chọn đúng Profile Chrome cho người nuôi nhiều kênh TikTok.
"""

import os
import re
import json
import time
import uuid
import asyncio
import threading
import subprocess
import webbrowser
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

_APP_DIR = Path(os.path.abspath(__file__)).resolve().parent.parent
_DATA_DIR = _APP_DIR / "data"
_JOBS_PATH = _DATA_DIR / "tiktok_publish_jobs.json"
_DATA_DIR.mkdir(parents=True, exist_ok=True)

_pub_lock = threading.RLock()

_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Private-Network": "true",
}

GOLDEN_HOURS_VN = [
    (7, 30),
    (11, 30),
    (15, 30),
    (19, 30),
    (21, 15),
]


# ==============================================================================
# CONTENT SCRIPT CHẠY TRÊN TIKTOK STUDIO UPLOAD (TÍCH HỢP VÀO TIỆN ÍCH CHROME v4.2.0)
# ==============================================================================
TIKTOK_STUDIO_CONTENT_JS = r"""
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
"""


# ==============================================================================
# QUẢN LÝ PROFILE CHROME, KHUNG GIỜ VÀNG & HÀNG ĐỢI ĐĂNG TIKTOK
# ==============================================================================
def list_chrome_profiles() -> List[Dict[str, str]]:
    """Đọc danh sách các Profile Chrome thật trên máy người dùng (chỉ đọc Local State) để hỗ trợ nuôi nhiều kênh."""
    profiles: List[Dict[str, str]] = [
        {"id": "active", "name": "🌐 Cửa sổ trình duyệt đang mở sẵn (Mặc định)"},
    ]
    local_state = Path(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Local State"))
    if not local_state.is_file():
        return profiles
    try:
        raw = json.loads(local_state.read_text(encoding="utf-8", errors="ignore"))
        info_cache = (raw.get("profile") or {}).get("info_cache") or {}
        for prof_dir, meta in sorted(info_cache.items(), key=lambda kv: kv[0]):
            if not isinstance(meta, dict):
                continue
            disp_name = str(meta.get("name") or prof_dir).strip()
            gaia_name = str(meta.get("gaia_name") or "").strip()
            label = f"👤 Chrome: {disp_name}" + (f" ({gaia_name})" if gaia_name and gaia_name != disp_name else "")
            profiles.append({"id": prof_dir, "name": label})
    except Exception:
        pass
    return profiles


def compute_golden_hour_slots(count: int, min_lead_minutes: int = 25) -> List[Dict[str, str]]:
    """
    Tính toán danh sách `count` mốc Khung Giờ Vàng kế tiếp (07:30, 11:30, 15:30, 19:30, 21:15)
    đảm bảo cách thời điểm hiện tại tối thiểu `min_lead_minutes` phút.
    """
    now = datetime.now()
    earliest = now + timedelta(minutes=max(20, min_lead_minutes))
    slots: List[Dict[str, str]] = []
    day_offset = 0
    while len(slots) < max(1, count) and day_offset < 14:
        base_date = (now + timedelta(days=day_offset)).date()
        for hh, mm in GOLDEN_HOURS_VN:
            cand = datetime(base_date.year, base_date.month, base_date.day, hh, mm)
            if cand >= earliest:
                slots.append({
                    "iso": cand.strftime("%Y-%m-%dT%H:%M"),
                    "date": cand.strftime("%Y-%m-%d"),
                    "time": cand.strftime("%H:%M"),
                    "display": cand.strftime("%H:%M ngày %d/%m/%Y"),
                })
                if len(slots) >= count:
                    break
        day_offset += 1
    return slots


def extract_clean_tiktok_caption(raw_caption_txt: str, fallback_title: str = "") -> str:
    """Lọc bỏ phần tiêu đề ghi chú nội bộ trong file 03_Caption_Hashtag_LinkAff.txt để lấy đúng câu Caption + #Hashtag sạch."""
    txt = (raw_caption_txt or "").strip()
    if not txt:
        return f"Trải nghiệm thực tế {fallback_title} chuẩn đẹp như hình! #review #tiktokshop #xuhuong"
    marker = "=== CAPTION & HASHTAG ĐĂNG KÊNH (COPY DÁN NGAY) ==="
    if marker in txt:
        txt = txt.split(marker, 1)[1].strip()
    elif "CAPTION ĐĂNG BÀI:" in txt:
        txt = txt.split("CAPTION ĐĂNG BÀI:", 1)[1].strip()
    # Bỏ dòng link Shopee thô trên caption TikTok để tránh vi phạm điều hướng ngoài sàn của TikTok
    cleaned_lines: List[str] = []
    for ln in txt.splitlines():
        low = ln.strip().lower()
        if low.startswith(("sản phẩm:", "link gốc:", "link sản phẩm gốc:", "link mua hàng affiliate:")):
            continue
        if "shopee.vn" in low or "shope.ee" in low:
            continue
        cleaned_lines.append(ln)
    res = "\n".join(cleaned_lines).strip()
    return res[:2100] if res else f"Review chân thực {fallback_title}! #review #tiktokshop #xuhuong"


def _read_pub_jobs() -> Dict[str, Dict[str, Any]]:
    with _pub_lock:
        if not _JOBS_PATH.is_file():
            return {}
        try:
            d = json.loads(_JOBS_PATH.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}


def _save_pub_jobs(jobs: Dict[str, Dict[str, Any]]) -> None:
    with _pub_lock:
        tmp = _JOBS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _JOBS_PATH)


def _open_tiktok_studio_tab(job_id: str, chrome_profile: str = "active", app_port: int = 5173) -> None:
    from hhd_core.shop_crawler import _find_running_browser_exe

    upload_url = f"https://www.tiktok.com/tiktokstudio/upload?lang=vi-VN#hhd_tt_job={urllib.parse.quote(job_id)}&hhd_port={int(app_port)}"
    chrome_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    chrome_exe = next((p for p in chrome_candidates if p and os.path.isfile(p)), None)

    if chrome_profile and chrome_profile != "active" and chrome_exe:
        # Mở đúng Profile Chrome của kênh TikTok được chỉ định
        subprocess.Popen([chrome_exe, f"--profile-directory={chrome_profile}", upload_url], close_fds=True)
        return

    running_exe = _find_running_browser_exe() or chrome_exe
    if running_exe:
        subprocess.Popen([running_exe, upload_url], close_fds=True)
        return

    try:
        os.startfile(upload_url)  # type: ignore[attr-defined]
    except Exception:
        webbrowser.open_new_tab(upload_url)


def create_and_dispatch_tiktok_jobs(
    items: List[Dict[str, Any]],
    publish_mode: str = "assist_cart",
    chrome_profile: str = "active",
    aigc_label: bool = True,
    upload_cover: bool = True,
    use_Golden_schedule: bool = False,
    custom_schedule_iso: str = "",
    app_port: int = 5173,
) -> List[Dict[str, Any]]:
    from hhd_core.aff_music_merger import get_recent_aff_batches_summary

    recent_map = {b["batch_id"]: b for b in get_recent_aff_batches_summary(50)}
    golden_slots = compute_golden_hour_slots(len(items)) if use_Golden_schedule else []

    jobs = _read_pub_jobs()
    created: List[Dict[str, Any]] = []

    for idx, req_item in enumerate(items):
        bid = str(req_item.get("batch_id") or "").strip()
        b_summary = recent_map.get(bid) or {}

        video_path = str(req_item.get("video_path") or b_summary.get("final_video") or "").strip()
        if not video_path or not os.path.isfile(video_path):
            raise ValueError(
                f"Lô '{b_summary.get('title') or bid}' chưa có file 01_Video_Hoan_Chinh.mp4! Hãy bấm [🎵 Xuất Gói 3 File] trước khi đăng."
            )

        thumb_path = str(req_item.get("thumbnail_path") or b_summary.get("thumbnail_file") or "").strip()
        title = str(req_item.get("title") or b_summary.get("title") or "Sản phẩm Affiliate").strip()
        raw_cap = str(req_item.get("caption") or b_summary.get("caption") or "").strip()
        caption_clean = extract_clean_tiktok_caption(raw_cap, title)

        sched_date, sched_time = "", ""
        if custom_schedule_iso and len(items) == 1 and "T" in custom_schedule_iso:
            sched_date, sched_time = custom_schedule_iso.split("T", 1)
            sched_time = sched_time[:5]
        elif use_Golden_schedule and idx < len(golden_slots):
            sched_date = golden_slots[idx]["date"]
            sched_time = golden_slots[idx]["time"]

        jid = f"ttjob_{uuid.uuid4().hex[:10]}"
        job_obj = {
            "job_id": jid,
            "batch_id": bid,
            "product_title": title,
            "video_path": str(Path(video_path).resolve()),
            "thumbnail_path": str(Path(thumb_path).resolve()) if (thumb_path and os.path.isfile(thumb_path)) else "",
            "caption_clean": caption_clean,
            "publish_mode": publish_mode if publish_mode in ("assist_cart", "auto_post", "save_draft") else "assist_cart",
            "chrome_profile": chrome_profile or "active",
            "aigc_label": bool(aigc_label),
            "upload_cover": bool(upload_cover),
            "schedule_date": sched_date,
            "schedule_time": sched_time,
            "status": "dispatched" if idx == 0 else "queued_next",
            "status_detail": "Đã mở TikTok Studio trên Chrome — đang bơm Video..." if idx == 0 else "Đang chờ tới lượt mở tab...",
            "app_port": int(app_port),
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        jobs[jid] = job_obj
        created.append(job_obj)

    _save_pub_jobs(jobs)

    if created:
        first = created[0]
        _open_tiktok_studio_tab(first["job_id"], first["chrome_profile"], app_port=app_port)

    return created


# ==============================================================================
# FASTAPI ROUTES CHO BỘ ĐĂNG & LÊN LỊCH TIKTOK STUDIO
# ==============================================================================
def register_tiktok_publisher_routes(app: FastAPI) -> None:
    @app.options("/api/hhd/shop/tiktok-upload/job/{job_id}")
    @app.options("/api/hhd/shop/tiktok-upload/next-pending")
    @app.options("/api/hhd/shop/tiktok-upload/media/{job_id}")
    @app.options("/api/hhd/shop/tiktok-upload/status")
    async def api_tt_cors_options(job_id: str = ""):
        return Response(status_code=204, headers=_CORS_HEADERS)

    @app.get("/api/hhd/shop/tiktok-upload/profiles")
    async def api_tt_profiles():
        from hhd_core.shop_crawler import _ext_state, _live_lock

        profs = await asyncio.to_thread(list_chrome_profiles)
        slots = compute_golden_hour_slots(5)
        with _live_lock:
            ext_alive = (time.time() - float(_ext_state.get("last_heartbeat") or 0)) < 65.0
            ext_ver = str(_ext_state.get("ext_version") or "")
        return {
            "ok": True,
            "profiles": profs,
            "golden_slots": slots,
            "ext_connected": ext_alive,
            "ext_version": ext_ver,
            "ext_ready_v42": ext_ver >= "4.2.0",
        }

    @app.post("/api/hhd/shop/tiktok-upload/create")
    async def api_tt_create(request: Request):
        body = await request.json()
        items = body.get("items") or []
        if not items and body.get("batch_id"):
            items = [{"batch_id": body["batch_id"], "caption": body.get("caption") or ""}]
        if not items:
            raise HTTPException(status_code=400, detail="Chưa chọn thành phẩm nào để đăng lên TikTok.")

        publish_mode = str(body.get("publish_mode") or "assist_cart").strip()
        chrome_profile = str(body.get("chrome_profile") or "active").strip()
        aigc_label = bool(body.get("aigc_label", True))
        upload_cover = bool(body.get("upload_cover", True))
        use_golden = bool(body.get("use_golden_schedule", False))
        custom_iso = str(body.get("custom_schedule_iso") or "").strip()
        app_port = request.url.port or 5173

        try:
            created = await asyncio.to_thread(
                create_and_dispatch_tiktok_jobs,
                items,
                publish_mode,
                chrome_profile,
                aigc_label,
                upload_cover,
                use_golden,
                custom_iso,
                app_port,
            )
            return {"ok": True, "created_count": len(created), "jobs": created}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/hhd/shop/tiktok-upload/jobs")
    async def api_tt_list_jobs():
        jobs = _read_pub_jobs()
        sorted_list = sorted(jobs.values(), key=lambda x: float(x.get("created_at") or 0), reverse=True)[:20]
        return {"ok": True, "jobs": sorted_list}

    @app.get("/api/hhd/shop/tiktok-upload/job/{job_id}")
    async def api_tt_get_job(job_id: str):
        jobs = _read_pub_jobs()
        job = jobs.get(job_id)
        if not job:
            return JSONResponse({"ok": False, "error": "Không tìm thấy lệnh đăng TikTok này."}, status_code=404, headers=_CORS_HEADERS)
        return JSONResponse({"ok": True, "job": job}, headers=_CORS_HEADERS)

    @app.get("/api/hhd/shop/tiktok-upload/next-pending")
    async def api_tt_next_pending():
        now = time.time()
        jobs = _read_pub_jobs()
        cands = [
            j for j in jobs.values()
            if j.get("status") == "dispatched" and (now - float(j.get("updated_at") or 0)) <= 300.0
        ]
        cands.sort(key=lambda x: float(x.get("updated_at") or 0), reverse=True)
        if not cands:
            return JSONResponse({"ok": True, "job": None}, headers=_CORS_HEADERS)
        return JSONResponse({"ok": True, "job": cands[0]}, headers=_CORS_HEADERS)

    @app.get("/api/hhd/shop/tiktok-upload/media/{job_id}")
    async def api_tt_stream_media(job_id: str, kind: str = "video"):
        jobs = _read_pub_jobs()
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy job.")
        target_p = job.get("thumbnail_path") if kind == "thumb" else job.get("video_path")
        if not target_p or not os.path.isfile(target_p):
            raise HTTPException(status_code=404, detail="Tệp phương tiện không tồn tại.")
        resolved = Path(target_p).resolve()
        data_root = _DATA_DIR.resolve()
        if resolved != data_root and data_root not in resolved.parents:
            raise HTTPException(status_code=403, detail="Từ chối truy cập tệp ngoài vùng dữ liệu.")
        mtype = "image/jpeg" if kind == "thumb" else "video/mp4"
        return FileResponse(str(resolved), media_type=mtype, filename=resolved.name, headers=_CORS_HEADERS)

    @app.post("/api/hhd/shop/tiktok-upload/status")
    async def api_tt_report_status(request: Request):
        body = await request.json()
        jid = str(body.get("job_id") or "").strip()
        st = str(body.get("status") or "").strip()
        detail = str(body.get("detail") or "").strip()

        next_to_open: Optional[Dict[str, Any]] = None
        with _pub_lock:
            jobs = _read_pub_jobs()
            if jid in jobs:
                jobs[jid]["status"] = st
                if detail:
                    jobs[jid]["status_detail"] = detail
                jobs[jid]["updated_at"] = time.time()

                # Nếu đăng tự động / lưu nháp xong 1 bài trong lô hàng loạt -> Tự mở tiếp bài kế tiếp!
                if st in ("posted", "draft_saved"):
                    queued = sorted(
                        [j for j in jobs.values() if j.get("status") == "queued_next"],
                        key=lambda x: float(x.get("created_at") or 0),
                    )
                    if queued:
                        nxt = queued[0]
                        nxt["status"] = "dispatched"
                        nxt["status_detail"] = "Đang mở tab TikTok Studio kế tiếp..."
                        nxt["updated_at"] = time.time()
                        next_to_open = dict(nxt)

                _save_pub_jobs(jobs)

        if next_to_open:
            await asyncio.to_thread(
                _open_tiktok_studio_tab,
                next_to_open["job_id"],
                str(next_to_open.get("chrome_profile") or "active"),
                int(next_to_open.get("app_port") or 5173),
            )

        return JSONResponse({"ok": True}, headers=_CORS_HEADERS)
