# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Bộ Cào Sản Phẩm Đa Sàn (TikTok Shop & Shopee) v3.0
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Đặc điểm nổi bật (v3.0 - Mở trực tiếp trên Trình Duyệt Đang Mở Sẵn):
  - KHÔNG mở trình duyệt Playwright lạ (không còn lỗi --no-sandbox hay bắt đăng nhập lại!).
  - Mở trực tiếp link sản phẩm thành Tab mới ngay trên trình duyệt Chrome / Edge / Cốc Cốc ĐANG MỞ SẴN của người dùng
    (tận dụng 100% tài khoản Shopee & TikTok đang đăng nhập sẵn).
  - Tự động sinh thư mục Tiện ích Chrome chính hãng `Tien_Ich_Chrome_HHD_Muse` (Manifest V3):
      + Cài 1 lần (10 giây): Tự động bắt gói dữ liệu gốc `/api/v4/pdp/get_pc` + Album ảnh Full-HD 1024px bắn thẳng về HHD Muse (0 thao tác!).
      + Có nút nổi [📥 Đẩy SP Này Sang HHD Muse] ngay góc dưới mọi trang Shopee & TikTok Shop trên Chrome.
      + Tùy chọn tự đóng tab sau khi hút xong ảnh để gọn trình duyệt khi quét hàng loạt.
  - Hỗ trợ song song Dấu trang Bookmarklet 1-Click + Tự động nhận Clipboard ngay khi quay lại cửa sổ HHD Muse.
"""

import os
import re
import json
import time
import uuid
import shutil
import base64
import socket
import hashlib
import asyncio
import ipaddress
import threading
import subprocess
import webbrowser
import concurrent.futures
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response, JSONResponse

_APP_DIR = Path(os.path.abspath(__file__)).resolve().parent.parent
_DATA_DIR = _APP_DIR / "data"
_IMG_CACHE_DIR = _DATA_DIR / "shop_img_cache"
_AFF_CAPTIONS_DIR = _DATA_DIR / "outputs" / "Affiliate_Captions"
_CHROME_EXT_DIR = _APP_DIR / "Tien_Ich_Chrome_HHD_Muse"

for _d in (_IMG_CACHE_DIR, _AFF_CAPTIONS_DIR, _CHROME_EXT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_live_lock = threading.Lock()
_live_captured_items: List[Dict[str, Any]] = []
_ext_state: Dict[str, Any] = {
    "last_heartbeat": 0.0,
    "ext_version": "",
    "expecting_until": 0.0,
    "expected_keys": {},  # product_key -> card_id
    "pending_card_ids": [],
    "auto_close_tabs": False,
}
_sync_pool = concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="hhd_shop_v3")

_UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# ==============================================================================
# TỰ ĐỘNG KHỞI TẠO TIỆN ÍCH CHROME CHÍNH HÃNG (Tien_Ich_Chrome_HHD_Muse)
# ==============================================================================
_EXT_MANIFEST_JSON = {
    "manifest_version": 3,
    "name": "HHD Muse - Tự Hút Ảnh Sàn & Tự Đăng TikTok Studio",
    "version": "4.5.0",
    "description": "Cầu nối chính hãng K94 Media: Tự hút Album ảnh Full-HD Shopee/TikTok Shop & Tự nạp Video + Ảnh bìa + Caption đăng thẳng lên TikTok Studio.",
    "permissions": ["tabs", "alarms", "scripting"],
    "host_permissions": [
        "http://127.0.0.1/*",
        "https://shopee.vn/*",
        "https://*.shopee.vn/*",
        "https://www.tiktok.com/*",
        "https://*.tiktok.com/*",
    ],
    "background": {
        "service_worker": "background.js",
    },
    "content_scripts": [
        {
            "matches": [
                "https://shopee.vn/*",
                "https://*.shopee.vn/*",
                "https://www.tiktok.com/*",
                "https://*.tiktok.com/*",
            ],
            "js": ["page_hook.js"],
            "run_at": "document_start",
            "world": "MAIN",
        },
        {
            "matches": [
                "https://shopee.vn/*",
                "https://*.shopee.vn/*",
                "https://www.tiktok.com/*",
                "https://*.tiktok.com/*",
            ],
            "js": ["content.js"],
            "run_at": "document_idle",
        },
        {
            "matches": [
                "https://www.tiktok.com/tiktokstudio/*",
                "https://*.tiktok.com/tiktokstudio/*",
                "https://www.tiktok.com/creator-center/*",
                "https://*.tiktok.com/creator-center/*",
            ],
            "js": ["tiktok_studio.js"],
            "run_at": "document_idle",
            "all_frames": True,
        },
    ],
}

_EXT_PAGE_HOOK_JS = r"""
(() => {
  if (window.__hhdMuseMainHooked) return;
  window.__hhdMuseMainHooked = true;

  const emitApiData = (source, data) => {
    try {
      window.postMessage({ __hhd_muse_pdp_api__: true, source, data }, '*');
    } catch (_) {}
  };

  const isTargetApi = (u) => {
    if (!u || typeof u !== 'string') return false;
    return (
      u.includes('/api/v4/pdp/') ||
      u.includes('/api/v4/item/get') ||
      u.includes('/api/v2/item/get') ||
      u.includes('/get_ratings') ||
      u.includes('/get_rw') ||
      (u.includes('tiktok.com') && (u.includes('/api/shop/') || u.includes('product_info') || u.includes('pdp') || u.includes('review')))
    );
  };

  const origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = async function (...args) {
      const resp = await origFetch.apply(this, args);
      try {
        const reqUrl = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
        if (isTargetApi(reqUrl) && resp && resp.status === 200) {
          resp.clone().json().then((j) => emitApiData(reqUrl, j)).catch(() => {});
        }
      } catch (_) {}
      return resp;
    };
  }

  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    this.__hhdUrl = typeof url === 'string' ? url : String(url || '');
    return origOpen.call(this, method, url, ...rest);
  };
  XMLHttpRequest.prototype.send = function (...args) {
    if (this.__hhdUrl && isTargetApi(this.__hhdUrl)) {
      this.addEventListener('load', function () {
        try {
          if (this.status === 200 && this.responseText) {
            emitApiData(this.__hhdUrl, JSON.parse(this.responseText));
          }
        } catch (_) {}
      });
    }
    return origSend.apply(this, args);
  };
})();
"""

_EXT_CONTENT_JS = r"""
(() => {
  if (window.__hhdMuseContentLoaded) {
    if (typeof window.__hhdForceRescanNow === 'function') window.__hhdForceRescanNow();
    return;
  }
  window.__hhdMuseContentLoaded = true;

  let latestApiProduct = { title: '', price: '', description: '', sold: '', rating: '', reviews: [], images: [] };
  let bestSentCountByKey = {};

  const upgradeUrl = (raw) => {
    let u = String(raw || '').trim();
    if (!u) return '';
    if (u.startsWith('//')) u = 'https:' + u;
    const mBg = u.match(/^url\(["']?(https?:\/\/[^"')]+)["']?\)$/i);
    if (mBg) u = mBg[1];
    if (u.includes('susercontent.com/file/') || u.includes('shopee.vn/file/') || u.includes('cf.shopee')) {
      u = u.replace(/@resize_[^/?#"'\s]+/gi, '');
      u = u.replace(/_tn(?=\.(jpg|jpeg|png|webp)|$)/gi, '');
    }
    if (u.includes('ibyteimg.com') || u.includes('tiktokcdn')) {
      u = u.replace(/:(64|80|100|120|150|160|200):(64|80|100|120|150|160|200)(?=\.)/g, ':800:800');
    }
    return u;
  };

  const isJunk = (u, el) => {
    const low = String(u || '').toLowerCase();
    if (!low.startsWith('http')) return true;
    const bad = [
      'avatar', 'logo', 'icon', 'badge', 'sprite', 'banner_bg', 'play-button',
      'star-filled', 'voucher', 'freeship', '1x1', 'blank.gif', '.svg', '.gif',
      'tiktok-logo', 'shopee-pcmall-live-sg/assets', 'deo.shopeemobile.com',
      'pcmall-fe', 'flag_', 'payment', 'qr_code', 'qrcode', 'live_tag'
    ];
    if (bad.some(t => low.includes(t))) return true;
    if (el && el.closest) {
      if (el.closest('header, footer, nav, .page-product__shop, [class*="shop-page"], [class*="seller-info"], [class*="avatar"], [class*="recommend"], [class*="hot-sales"], [class*="product-ratings"], [class*="review-media"]')) {
        return true;
      }
    }
    return false;
  };

  const formatVnd = (v) => {
    if (!v) return '';
    let n = Number(v);
    if (!Number.isNaN(n) && n > 0) {
      if (n >= 100000000 && n % 100000 === 0) n = Math.floor(n / 100000);
      return n.toLocaleString('vi-VN') + '₫';
    }
    return String(v);
  };

  const parseShopeeOrTikTokApiPayload = (payload) => {
    if (!payload || typeof payload !== 'object') return;
    const data = (payload.data && typeof payload.data === 'object') ? payload.data : payload;
    const item = (data.item && typeof data.item === 'object') ? data.item : data;

    if (item && typeof item === 'object') {
      if (item.title || item.name) latestApiProduct.title = String(item.title || item.name).trim();
      if (item.description) latestApiProduct.description = String(item.description).trim().slice(0, 2500);
      const pr = item.price || item.price_min || (data.product_price && data.product_price.price && data.product_price.price.single_value);
      if (pr) latestApiProduct.price = formatVnd(pr);
      const sCnt = item.historical_sold || item.sold || (data.product_review && data.product_review.historical_sold);
      if (sCnt && Number(sCnt) > 0) {
        const nS = Number(sCnt);
        latestApiProduct.sold = nS >= 1000 ? ('Đã bán ' + (nS / 1000).toFixed(1).replace('.0', '') + 'k') : ('Đã bán ' + nS);
      }
      const rStar = (item.item_rating && item.item_rating.rating_star) || (data.product_review && data.product_review.rating_star);
      if (rStar && Number(rStar) > 0) {
        latestApiProduct.rating = Number(rStar).toFixed(1);
      }
    }

    // Tự bắt luôn danh sách đánh giá 4-5 sao & bình luận thật của khách mua từ API Shopee / TikTok Shop
    const rawRatings =
      (data && Array.isArray(data.ratings) && data.ratings) ||
      (data && data.data && Array.isArray(data.data.ratings) && data.data.ratings) ||
      (data && Array.isArray(data.reviews) && data.reviews) ||
      (data && data.product_review && Array.isArray(data.product_review.reviews) && data.product_review.reviews) ||
      [];
    if (Array.isArray(rawRatings) && rawRatings.length > 0) {
      for (const rtObj of rawRatings) {
        if (!rtObj || typeof rtObj !== 'object') continue;
        const starVal = Number(rtObj.rating_star || rtObj.star || rtObj.rating || 5);
        if (starVal < 4) continue;
        const cmt = String(rtObj.comment || rtObj.review_text || (rtObj.review_info && rtObj.review_info.text) || '')
          .replace(/\s+/g, ' ')
          .trim();
        if (cmt.length >= 18 && cmt.length <= 240 && !latestApiProduct.reviews.includes(cmt)) {
          latestApiProduct.reviews.push(cmt);
          if (latestApiProduct.reviews.length >= 5) break;
        }
      }
    }

    const hashes = [];
    const addHash = (h) => {
      if (typeof h !== 'string') return;
      const s = h.trim();
      if (!s || hashes.includes(s)) return;
      if (s.startsWith('http') || /^[a-z0-9_-]{20,}$/i.test(s)) hashes.push(s);
    };

    if (item && typeof item === 'object') {
      addHash(item.image);
      if (Array.isArray(item.images)) item.images.forEach(addHash);
      if (Array.isArray(item.tier_variations)) {
        item.tier_variations.forEach(tv => { if (tv && Array.isArray(tv.images)) tv.images.forEach(addHash); });
      }
    }
    if (data && data.product_images && Array.isArray(data.product_images.images)) {
      data.product_images.images.forEach(addHash);
    }

    const imgs = [];
    hashes.slice(0, 15).forEach(h => {
      const full = upgradeUrl(h.startsWith('http') ? h : ('https://down-vn.img.susercontent.com/file/' + h));
      if (full && !isJunk(full, null) && !imgs.includes(full)) imgs.push(full);
    });
    if (imgs.length > 0) latestApiProduct.images = imgs;
  };

  window.addEventListener('message', (ev) => {
    if (!ev.data || !ev.data.__hhd_muse_pdp_api__) return;
    try {
      parseShopeeOrTikTokApiPayload(ev.data.data);
      setTimeout(() => tryAutoSendIfExpected(), 300);
    } catch (_) {}
  });

  const isProductPage = () => {
    const u = location.href || '';
    const low = u.toLowerCase();
    if (['/buyer/login', '/verify/', 'sec_verify', '/login?', 'captcha'].some(k => low.includes(k))) return false;
    return (
      /-i\.\d+\.\d+/.test(u) ||
      /\/(?:product|opaanlp)\/\d+\/\d+/.test(u) ||
      /\/product\/\d{8,}/.test(u) ||
      u.includes('#hhd_sync=1')
    );
  };

  const getProductKey = () => {
    const u = location.href || '';
    const m1 = u.match(/-i\.(\d+)\.(\d+)/);
    if (m1) return 'shopee:' + m1[2];
    const m2 = u.match(/\/(?:product|opaanlp)\/\d+\/(\d+)/);
    if (m2) return 'shopee:' + m2[1];
    const m3 = u.match(/\/product\/(\d{8,})/);
    if (m3) return 'tiktok:' + m3[1];
    return u.split('?')[0].split('#')[0];
  };

  const isBadTitleText = (s) => {
    const low = String(s || '').trim().toLowerCase();
    if (low.length < 5) return true;
    const badExact = ['shopee', 'tiktok', 'tiktok shop', 'make your day', 'tiktok - make your day', 'shopee việt nam'];
    if (badExact.includes(low)) return true;
    const badSub = ['make your day', 'khám phá video', 'mua sắm trực tuyến', 'just a moment', 'đang chờ nhận tên'];
    return badSub.some((k) => low.includes(k));
  };

  const cleanPlatformSuffix = (s) =>
    String(s || '')
      .replace(/\s*[|\-–—]\s*(?:Shopee|TikTok).*$/i, '')
      .replace(/^TikTok\s*[-|:]\s*/i, '')
      .trim();

  const findBestDomTitle = () => {
    const sels = [
      '[data-e2e*="product-title"]',
      '[data-e2e*="anchor-title"]',
      '[class*="anchor"] [class*="title"]',
      '.WBVL_7',
      '.attM6y',
      '._44qnta',
      '.vR6K3w',
      '[class*="product-title"]',
      'h1',
      '[data-e2e="browse-video-desc"]',
      '[data-e2e="video-desc"]',
    ];
    for (const sel of sels) {
      for (const el of document.querySelectorAll(sel)) {
        const t = cleanPlatformSuffix((el.innerText || '').replace(/\s+/g, ' ').trim());
        if (!isBadTitleText(t)) {
          return t.slice(0, 160);
        }
      }
    }
    const ogt = document.querySelector('meta[property="og:title"]');
    if (ogt && ogt.content) {
      const cleanOg = cleanPlatformSuffix(ogt.content);
      if (!isBadTitleText(cleanOg)) return cleanOg.slice(0, 160);
    }
    if (document.title) {
      const cleanDoc = cleanPlatformSuffix(document.title);
      if (!isBadTitleText(cleanDoc)) return cleanDoc.slice(0, 160);
    }
    try {
      const p = decodeURIComponent(location.pathname || '').replace(/^\//, '');
      const m = p.match(/^(.+?)-i\.\d+\.\d+/);
      if (m) return m[1].replace(/-/g, ' ').trim();
    } catch (_) {}
    return '';
  };

  const extractMergedProduct = () => {
    const out = {
      url: location.href.split('#')[0],
      product_key: getProductKey(),
      platform: location.hostname.includes('tiktok') ? 'tiktok' : 'shopee',
      title: latestApiProduct.title || findBestDomTitle(),
      price: latestApiProduct.price || '',
      description: latestApiProduct.description || '',
      sold: latestApiProduct.sold || '',
      rating: latestApiProduct.rating || '',
      reviews: [...(latestApiProduct.reviews || [])],
      images: [...(latestApiProduct.images || [])],
    };

    if (!out.price) {
      const pSels = ['[data-e2e*="price"]', '.IZPeQz', '.pqTWkA', '.G27FPf', '[class*="product-price"]', '[class*="price"]'];
      for (const s of pSels) {
        for (const el of document.querySelectorAll(s)) {
          const compact = (el.innerText || '').replace(/\s+/g, ' ').trim();
          if ((compact.includes('₫') || compact.toLowerCase().includes('đ')) && /\d/.test(compact) && compact.length <= 36) {
            out.price = compact;
            break;
          }
        }
        if (out.price) break;
      }
      // Fallback quét vùng đầu trang tìm chuỗi giá tiền VNĐ (VD: ₫159.000)
      if (!out.price) {
        for (const el of document.querySelectorAll('div, span')) {
          if (el.children.length > 2) continue;
          const r = el.getBoundingClientRect();
          if ((r.top + (window.scrollY || 0)) > 900) continue;
          const compact = (el.innerText || '').replace(/\s+/g, '').trim();
          if (/^(?:₫\d{1,3}(?:[.,]\d{3})+|\d{1,3}(?:[.,]\d{3})+[₫đ])$/i.test(compact)) {
            out.price = compact;
            break;
          }
        }
      }
    }

    if (!out.description) {
      const dSels = ['[data-e2e*="description"]', '.irIKAp', '.f7AU53', 'section.page-product__detail', '[class*="product-detail"]', '[class*="description"]'];
      for (const s of dSels) {
        for (const el of document.querySelectorAll(s)) {
          const dt = (el.innerText || '').trim();
          if (dt.length > out.description.length) out.description = dt.slice(0, 2500);
        }
      }
    }

    // [Đề xuất 3] Tự động hút Lượt bán, Điểm sao & Đánh giá thật của khách mua
    if (!out.sold) {
      const soldSels = ['[data-e2e*="sold"]', '.P3CdcB', '.e9sAa2', '.aca9MM', '[class*="sold"]'];
      for (const s of soldSels) {
        for (const el of document.querySelectorAll(s)) {
          const st = (el.innerText || '').replace(/\s+/g, ' ').trim();
          if (st.length >= 3 && st.length <= 32 && (/\b(?:đã bán|sold)\b/i.test(st) || /^\d[\d.,]*[kKmMtr+]*$/.test(st))) {
            out.sold = /đã bán|sold/i.test(st) ? st : ('Đã bán ' + st);
            break;
          }
        }
        if (out.sold) break;
      }
    }
    if (!out.rating) {
      const rateSels = ['[data-e2e*="rating"]', '.dQEiAI', '._046PXf', '[class*="rating-score"]', '[class*="star-score"]'];
      for (const s of rateSels) {
        for (const el of document.querySelectorAll(s)) {
          const rt = (el.innerText || '').trim();
          const mR = rt.match(/^([45](?:[.,]\d)?)(?:\s*\/\s*5)?$/);
          if (mR) {
            out.rating = mR[1].replace(',', '.');
            break;
          }
        }
        if (out.rating) break;
      }
    }
    if (out.reviews.length < 3) {
      const revSels = ['.Em3Qhp', '.shopee-product-rating__content', '[data-e2e*="review-item"] [class*="text"]', '[class*="review-comment"]', '[class*="comment-content"]'];
      for (const s of revSels) {
        for (const el of document.querySelectorAll(s)) {
          const rv = (el.innerText || '').replace(/\s+/g, ' ').trim();
          if (rv.length >= 18 && rv.length <= 240 && !out.reviews.includes(rv)) {
            out.reviews.push(rv);
            if (out.reviews.length >= 4) break;
          }
        }
        if (out.reviews.length >= 4) break;
      }
    }

    const seen = new Set(out.images);
    const pushImg = (raw, el) => {
      const c = upgradeUrl(raw);
      if (!c || seen.has(c) || isJunk(c, el)) return;
      seen.add(c);
      out.images.push(c);
    };

    for (const im of document.querySelectorAll('img')) {
      const r = im.getBoundingClientRect();
      const topY = r.top + (window.scrollY || 0);
      const w = Math.max(im.naturalWidth || 0, r.width || 0, im.width || 0);
      const h = Math.max(im.naturalHeight || 0, r.height || 0, im.height || 0);
      const raw = im.currentSrc || im.src || im.getAttribute('data-src') || '';
      if (!raw) continue;
      const isShopCdn = raw.includes('susercontent.com/file/') || raw.includes('ibyteimg.com') || raw.includes('tiktokcdn');
      if (topY <= 1450 && ((w >= 24 && h >= 24) || (isShopCdn && w === 0))) {
        pushImg(raw, im);
      }
    }

    for (const srcEl of document.querySelectorAll('picture source[srcset]')) {
      const pic = srcEl.closest('picture');
      if (pic) {
        const r = pic.getBoundingClientRect();
        if ((r.top + (window.scrollY || 0)) <= 1450) {
          const first = (srcEl.getAttribute('srcset') || '').split(',')[0].trim().split(/\s+/)[0];
          pushImg(first, pic);
        }
      }
    }

    for (const bg of document.querySelectorAll('[style*="background-image"]')) {
      const r = bg.getBoundingClientRect();
      if ((r.top + (window.scrollY || 0)) <= 1450 && r.width >= 24 && r.height >= 24) {
        const m = (bg.getAttribute('style') || '').match(/url\(["']?(https?:\/\/[^"')]+)["']?\)/i);
        if (m) pushImg(m[1], bg);
      }
    }

    // Kiểm tra thêm URL query param image_ids nếu có
    try {
      const spParams = new URLSearchParams(location.search || '');
      const imIds = (spParams.get('image_ids') || '').split(',').map(x => x.trim()).filter(Boolean);
      imIds.forEach(hid => {
        if (/^[a-z0-9_-]{20,}$/i.test(hid)) {
          pushImg('https://down-vn.img.susercontent.com/file/' + hid, null);
        }
      });
    } catch (_) {}

    if (out.platform === 'tiktok' && out.images.length < 2) {
      const uni = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
      if (uni && uni.textContent) {
        const txt = uni.textContent.replace(/\\u002F/g, '/').replace(/\\\//g, '/');
        const matches = txt.match(/https:\/\/[a-zA-Z0-9._-]+?(?:ibyteimg\.com|tiktokcdn[a-zA-Z0-9._-]*)[^\s"'<>\\]+/g) || [];
        matches.forEach(u => {
          if (u.includes('tos-') || u.includes('product') || u.includes('tplv-')) pushImg(u, null);
        });
      }
    }

    out.images = out.images.slice(0, 15);
    return out;
  };

  const showFloatingToast = (msg, ok = true) => {
    const t = document.getElementById('hhd-ext-toast');
    if (!t) return;
    t.style.display = 'block';
    t.style.borderColor = ok ? '#34d399' : '#f87171';
    t.style.color = ok ? '#6ee7b7' : '#fca5a5';
    t.textContent = msg;
    clearTimeout(t.__timer);
    t.__timer = setTimeout(() => { t.style.display = 'none'; }, 4500);
  };

  const sendToHhdMuse = (manualClick) => {
    if (!isProductPage()) return;
    const prod = extractMergedProduct();
    if (!manualClick && prod.images.length === 0) return;

    const hashParams = new URLSearchParams((location.hash || '').replace(/^#/, ''));
    const cardId = hashParams.get('hhd_card') || '';
    const portHint = hashParams.get('hhd_port') || '';

    chrome.runtime.sendMessage(
      {
        type: 'HHD_MUSE_PUSH_PRODUCT',
        manual: Boolean(manualClick),
        portHint,
        payload: { ...prod, target_card_id: cardId },
      },
      (resp) => {
        if (resp && resp.ok && resp.accepted) {
          bestSentCountByKey[prod.product_key] = Math.max(bestSentCountByKey[prod.product_key] || 0, prod.images.length);
          showFloatingToast(`✅ Đã gửi sang HHD Muse (${prod.images.length} ảnh gốc Full-HD)!`, true);
        } else if (manualClick) {
          showFloatingToast('❌ Không kết nối được HHD Muse (Hãy mở phần mềm HHD Muse trước)!', false);
        }
      }
    );
  };

  const tryAutoSendIfExpected = (forceManual = false) => {
    if (!isProductPage()) return;
    const pk = getProductKey();
    const prod = extractMergedProduct();
    const prevCnt = bestSentCountByKey[pk] || 0;
    // Tự động gửi ngay khi có ảnh đầu tiên, VÀ tự động gửi bù nếu sau 1-2 giây trang tải thêm được nhiều ảnh hơn!
    if (prod.images.length >= 1 && (forceManual || prevCnt === 0 || prod.images.length > prevCnt)) {
      sendToHhdMuse(forceManual);
    }
  };

  window.__hhdForceRescanNow = () => {
    bestSentCountByKey = {};
    tryAutoSendIfExpected(true);
  };

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === 'HHD_FORCE_SCAN_TAB') {
      bestSentCountByKey = {};
      tryAutoSendIfExpected(Boolean(msg.manual));
    }
  });

  const ensureFloatingBtn = () => {
    let wrap = document.getElementById('hhd-ext-floating-wrap');
    if (!isProductPage()) {
      if (wrap) wrap.style.display = 'none';
      return;
    }
    if (wrap) {
      wrap.style.display = 'flex';
      return;
    }
    wrap = document.createElement('div');
    wrap.id = 'hhd-ext-floating-wrap';
    wrap.style.cssText = 'position:fixed;right:18px;bottom:22px;z-index:2147483647;display:flex;flex-direction:column;align-items:flex-end;gap:6px;font-family:system-ui,-apple-system,sans-serif;';
    wrap.innerHTML = `
      <div id="hhd-ext-toast" style="display:none;background:rgba(6,78,59,0.95);color:#6ee7b7;border:1.5px solid #34d399;padding:7px 13px;border-radius:9px;font-size:12.5px;font-weight:700;box-shadow:0 8px 24px rgba(0,0,0,0.45);"></div>
      <button id="hhd-ext-push-btn" type="button" style="cursor:pointer;border:2px solid #fde68a;border-radius:999px;padding:9px 16px;font-size:12.5px;font-weight:900;color:#0f172a;background:linear-gradient(135deg,#fbbf24,#f59e0b);box-shadow:0 8px 24px rgba(245,158,11,0.45);">
        📥 Đẩy SP Này Sang HHD Muse
      </button>
    `;
    document.body.appendChild(wrap);
    document.getElementById('hhd-ext-push-btn').onclick = () => sendToHhdMuse(true);
  };

  setInterval(() => {
    ensureFloatingBtn();
    tryAutoSendIfExpected(false);
  }, 1400);
  setTimeout(() => {
    ensureFloatingBtn();
    tryAutoSendIfExpected(false);
  }, 900);
})();
"""

_EXT_BACKGROUND_JS = r"""
let cachedPort = 5173;
const CANDIDATE_PORTS = [5173, 5174, 5175, 5176, 5177, 8000];

async function findActiveHhdPort(portHint) {
  const tryList = [];
  if (portHint && Number(portHint) > 0) tryList.push(Number(portHint));
  if (!tryList.includes(cachedPort)) tryList.push(cachedPort);
  for (const p of CANDIDATE_PORTS) {
    if (!tryList.includes(p)) tryList.push(p);
  }
  for (const p of tryList) {
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 900);
      const r = await fetch(`http://127.0.0.1:${p}/api/hhd/shop/ext-heartbeat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version: '4.2.0' }),
        signal: ctrl.signal,
      });
      clearTimeout(t);
      if (r.ok) {
        const data = await r.json().catch(() => ({}));
        cachedPort = p;
        if (data && data.scan_open_tabs) {
          injectAndScanAllShopTabs(true);
        }
        return p;
      }
    } catch (_) {}
  }
  return null;
}

async function injectAndScanAllShopTabs(forceManual = false) {
  try {
    const tabs = await chrome.tabs.query({
      url: ['*://shopee.vn/*', '*://*.shopee.vn/*', '*://www.tiktok.com/*', '*://*.tiktok.com/*'],
    });
    for (const tab of tabs) {
      if (!tab.id) continue;
      if (tab.url && (tab.url.includes('/tiktokstudio/') || tab.url.includes('/creator-center/'))) {
        try {
          await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ['tiktok_studio.js'] });
        } catch (_) {}
        continue;
      }
      try {
        await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          files: ['content.js'],
        });
      } catch (_) {}
      try {
        chrome.tabs.sendMessage(tab.id, { type: 'HHD_FORCE_SCAN_TAB', manual: forceManual });
      } catch (_) {}
    }
  } catch (_) {}
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create('hhd_muse_heartbeat', { periodInMinutes: 0.4 });
  findActiveHhdPort();
  setTimeout(() => injectAndScanAllShopTabs(true), 600);
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create('hhd_muse_heartbeat', { periodInMinutes: 0.4 });
  findActiveHhdPort();
});

chrome.alarms.create('hhd_muse_heartbeat', { periodInMinutes: 0.4 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === 'hhd_muse_heartbeat') {
    findActiveHhdPort();
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === 'complete' && tab && tab.url) {
    if (tab.url.includes('/tiktokstudio/') || tab.url.includes('/creator-center/')) {
      findActiveHhdPort();
      try {
        chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files: ['tiktok_studio.js'] });
      } catch (_) {}
      return;
    }
    if (tab.url.includes('shopee.vn') || tab.url.includes('tiktok.com')) {
      findActiveHhdPort();
      setTimeout(() => {
        try { chrome.tabs.sendMessage(tabId, { type: 'HHD_FORCE_SCAN_TAB', manual: false }); } catch (_) {}
      }, 900);
      setTimeout(() => {
        try { chrome.tabs.sendMessage(tabId, { type: 'HHD_FORCE_SCAN_TAB', manual: false }); } catch (_) {}
      }, 2600);
    }
  }
});

setInterval(() => { findActiveHhdPort(); }, 6000);
findActiveHhdPort();

// Stream file nhị phân (MP4 / JPG) từ HHD Muse qua cổng nội bộ cho tiktok_studio.js
chrome.runtime.onConnect.addListener((port) => {
  if (!port || port.name !== 'hhd_tiktok_media_stream') return;
  port.onMessage.addListener(async (msg) => {
    try {
      const activeP = (await findActiveHhdPort(msg && msg.portHint)) || cachedPort;
      const jobId = encodeURIComponent((msg && msg.jobId) || '');
      const kind = encodeURIComponent((msg && msg.kind) || 'video');
      const r = await fetch(`http://127.0.0.1:${activeP}/api/hhd/shop/tiktok-upload/media/${jobId}?kind=${kind}`);
      if (!r.ok) {
        port.postMessage({ type: 'ERROR', error: `HTTP ${r.status} khi đọc file từ HHD Muse` });
        return;
      }
      const mime = r.headers.get('content-type') || (kind === 'thumb' ? 'image/jpeg' : 'video/mp4');
      const fname = kind === 'thumb' ? '02_Anh_Bia_Thumbnail.jpg' : '01_Video_Hoan_Chinh.mp4';
      port.postMessage({ type: 'META', mime, filename: fname });

      const buf = await r.arrayBuffer();
      const u8 = new Uint8Array(buf);
      const CHUNK_SIZE = 2 * 1024 * 1024;
      for (let offset = 0; offset < u8.length; offset += CHUNK_SIZE) {
        const slice = u8.subarray(offset, Math.min(offset + CHUNK_SIZE, u8.length));
        let binStr = '';
        for (let k = 0; k < slice.length; k += 32768) {
          binStr += String.fromCharCode.apply(null, slice.subarray(k, Math.min(k + 32768, slice.length)));
        }
        port.postMessage({ type: 'CHUNK', b64: btoa(binStr) });
      }
      port.postMessage({ type: 'DONE' });
    } catch (err) {
      try { port.postMessage({ type: 'ERROR', error: err.message || String(err) }); } catch (_) {}
    }
  });
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return false;

  if (msg.type === 'HHD_TT_FETCH_JOB') {
    (async () => {
      const port = await findActiveHhdPort(msg.portHint);
      if (!port) return sendResponse({ ok: false });
      try {
        const url = msg.jobId
          ? `http://127.0.0.1:${port}/api/hhd/shop/tiktok-upload/job/${encodeURIComponent(msg.jobId)}`
          : `http://127.0.0.1:${port}/api/hhd/shop/tiktok-upload/next-pending`;
        const r = await fetch(url);
        const data = await r.json();
        sendResponse({ ...data, port });
      } catch (e) {
        sendResponse({ ok: false, error: e.message });
      }
    })();
    return true;
  }

  if (msg.type === 'HHD_TT_REPORT_STATUS') {
    (async () => {
      const port = (await findActiveHhdPort(msg.portHint)) || cachedPort;
      try {
        await fetch(`http://127.0.0.1:${port}/api/hhd/shop/tiktok-upload/status`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ job_id: msg.jobId, status: msg.status, detail: msg.detail || '' }),
        });
      } catch (_) {}
      sendResponse({ ok: true });
    })();
    return true;
  }

  if (msg.type === 'HHD_MUSE_PUSH_PRODUCT') {
    (async () => {
      const port = await findActiveHhdPort(msg.portHint);
      if (!port) {
        sendResponse({ ok: false });
        return;
      }
      try {
        const r = await fetch(`http://127.0.0.1:${port}/api/hhd/shop/browser-push`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            manual: Boolean(msg.manual),
            product: msg.payload,
          }),
        });
        const data = await r.json();
        sendResponse(data);
        if (data && data.accepted && data.auto_close_tab && !msg.manual && sender.tab && sender.tab.id) {
          setTimeout(() => {
            try { chrome.tabs.remove(sender.tab.id); } catch (_) {}
          }, 1200);
        }
      } catch (e) {
        sendResponse({ ok: false, error: e.message });
      }
    })();
    return true;
  }

  return false;
});
"""


def ensure_chrome_extension_files() -> Path:
    """Đảm bảo thư mục Tien_Ich_Chrome_HHD_Muse luôn tồn tại đầy đủ trên ổ đĩa (cả bản Dev & Thương Mại)."""
    from hhd_core.tiktok_publisher import TIKTOK_STUDIO_CONTENT_JS

    _CHROME_EXT_DIR.mkdir(parents=True, exist_ok=True)
    (_CHROME_EXT_DIR / "manifest.json").write_text(
        json.dumps(_EXT_MANIFEST_JSON, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (_CHROME_EXT_DIR / "page_hook.js").write_text(_EXT_PAGE_HOOK_JS.strip() + "\n", encoding="utf-8")
    (_CHROME_EXT_DIR / "content.js").write_text(_EXT_CONTENT_JS.strip() + "\n", encoding="utf-8")
    (_CHROME_EXT_DIR / "tiktok_studio.js").write_text(TIKTOK_STUDIO_CONTENT_JS.strip() + "\n", encoding="utf-8")
    (_CHROME_EXT_DIR / "background.js").write_text(_EXT_BACKGROUND_JS.strip() + "\n", encoding="utf-8")
    readme_txt = (
        "HƯỚNG DẪN GẮN / CẬP NHẬT TIỆN ÍCH CẦU NỐI HHD MUSE v4.2.0 (CHỈ 10 GIÂY)\n"
        "==================================================================================\n"
        "1. Trên trình duyệt Chrome / Edge / Cốc Cốc ĐANG MỞ SẴN của anh, gõ lên thanh địa chỉ:\n"
        "      chrome://extensions\n"
        "2. Bật công tắc [Chế độ dành cho nhà phát triển] (Developer mode) ở góc trên bên phải.\n"
        "3. Nếu lần đầu cài: Bấm [Tải tiện ích đã giải nén] (Load unpacked) -> Chọn thư mục:\n"
        f"      {_CHROME_EXT_DIR}\n"
        "   Nếu đã cài bản trước: Chỉ cần bấm nút [🔄 Tải lại] trên thẻ Tiện ích HHD Muse!\n\n"
        "TÍNH NĂNG TỰ ĐỘNG:\n"
        "- Tự hút 10+ Ảnh gốc Full-HD + Giá + Mô tả từ Shopee & TikTok Shop về HHD Muse.\n"
        "- Tự bơm Video MP4 + Ảnh Bìa + Caption + Hashtag + Nhãn AI thẳng lên TikTok Studio!\n"
    )
    (_CHROME_EXT_DIR / "HUONG_DAN_10_GIAY.txt").write_text(readme_txt, encoding="utf-8")
    return _CHROME_EXT_DIR


# Sinh sẵn ngay khi nạp module
try:
    ensure_chrome_extension_files()
except Exception:
    pass


# ==============================================================================
# MỞ TAB TRỰC TIẾP TRÊN TRÌNH DUYỆT ĐANG MỞ SẴN CỦA NGƯỜI DÙNG (KHÔNG DÙNG PLAYWRIGHT)
# ==============================================================================
def _find_running_browser_exe() -> Optional[str]:
    """
    Kiểm tra trình duyệt nào người dùng ĐANG MỞ SẴN trên máy (Chrome / Cốc Cốc / Edge / Brave)
    để mở đúng tab mới ngay trong cửa sổ đang mở đó (tận dụng 100% phiên Shopee đã đăng nhập)!
    """
    candidates = [
        ("chrome.exe", [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]),
        ("browser.exe", [
            os.path.expandvars(r"%LOCALAPPDATA%\CocCoc\Browser\Application\browser.exe"),
            r"C:\Program Files\CocCoc\Browser\Application\browser.exe",
        ]),
        ("msedge.exe", [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]),
    ]
    try:
        out = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=3,
        ).decode("utf-8", errors="ignore").lower()
        for proc_name, paths in candidates:
            if f'"{proc_name}"' in out:
                for p in paths:
                    if p and os.path.isfile(p):
                        return p
    except Exception:
        pass
    return None


def open_url_in_existing_user_browser(url: str, app_port: int = 5173, card_id: str = "") -> None:
    """
    Mở URL thành 1 TAB MỚI ngay trong trình duyệt ĐANG MỞ SẴN của người dùng (TUYỆT ĐỐI KHÔNG truyền
    --user-data-dir hay --no-sandbox để trình duyệt nhận đúng cửa sổ đang đăng nhập sẵn Shopee/TikTok!).
    """
    valid = _validate_public_https_url(url)
    # Gắn thông tin cổng & mã thẻ vào #hash (server Shopee/TikTok bỏ qua #hash nhưng Tiện ích/Bookmarklet đọc được ngay)
    base_no_hash = valid.split("#")[0]
    frag_params = f"hhd_sync=1&hhd_port={int(app_port)}"
    if card_id:
        frag_params += f"&hhd_card={urllib.parse.quote(card_id)}"
    target_with_hash = f"{base_no_hash}#{frag_params}"

    pkey = extract_product_key(base_no_hash)
    with _live_lock:
        _ext_state["expecting_until"] = time.time() + 120.0
        if pkey and card_id:
            _ext_state["expected_keys"][pkey] = card_id
        elif card_id and card_id not in _ext_state["pending_card_ids"]:
            _ext_state["pending_card_ids"].append(card_id)

    running_exe = _find_running_browser_exe()
    if running_exe:
        # Gọi thẳng chrome.exe <url> KHÔNG KÈM FLAG NÀO -> Chrome tự gộp thành Tab mới trên cửa sổ đang mở sẵn!
        subprocess.Popen([running_exe, target_with_hash], close_fds=True)
        return

    try:
        os.startfile(target_with_hash)  # type: ignore[attr-defined]
    except Exception:
        webbrowser.open_new_tab(target_with_hash)


# ==============================================================================
# CÁC HÀM XỬ LÝ DỮ LIỆU & TẦNG 1 SSR
# ==============================================================================
def _validate_public_https_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("URL không hợp lệ (chỉ hỗ trợ http/https công khai).")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
        addrs = {item[4][0] for item in infos}
    except socket.gaierror as exc:
        raise ValueError(f"Không phân giải được tên miền {parsed.hostname}.") from exc
    for addr in addrs:
        ip_obj = ipaddress.ip_address(addr)
        if not ip_obj.is_global:
            raise ValueError("Từ chối kết nối tới địa chỉ mạng nội bộ hoặc riêng tư.")
    return url


def detect_shop_platform(url: str) -> str:
    low = (url or "").lower()
    if any(k in low for k in ("tiktok.com", "tiktokv.com", "tiktokshop")):
        return "tiktok"
    if any(k in low for k in ("shopee.", "shp.ee", "s.shopee")):
        return "shopee"
    return "other"


def extract_product_key(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    m_sp1 = re.search(r"-i\.(\d+)\.(\d+)", u)
    if m_sp1:
        return f"shopee:{m_sp1.group(2)}"
    m_sp2 = re.search(r"/(?:product|opaanlp)/\d+/(\d+)", u)
    if m_sp2:
        return f"shopee:{m_sp2.group(1)}"
    m_tk = re.search(r"/product/(\d{10,})", u)
    if m_tk:
        return f"tiktok:{m_tk.group(1)}"
    return ""


def _upgrade_shop_img(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    m_bg = re.match(r'^url\(["\']?(https?://[^"\')]+)["\']?\)$', u, flags=re.I)
    if m_bg:
        u = m_bg.group(1)
    if "susercontent.com/file/" in u or "shopee.vn/file/" in u or "cf.shopee" in u:
        u = re.sub(r"@resize_[^/?#\"'\s]+", "", u, flags=re.I)
        u = re.sub(r"_tn(?=\.(?:jpg|jpeg|png|webp)|$)", "", u, flags=re.I)
    if "ibyteimg.com" in u or "tiktokcdn" in u:
        u = re.sub(r":(?:64|80|100|120|150|160|200):(?:64|80|100|120|150|160|200)(?=\.)", ":800:800", u)
    return u


def _is_junk_image(url: str) -> bool:
    low = (url or "").lower()
    if not low.startswith(("http://", "https://")):
        return True
    junk_tokens = (
        "avatar", "logo", "icon", "badge", "sprite", "banner_bg",
        "play-button", "star-filled", "voucher", "freeship", "1x1", "blank.gif",
        ".svg", ".gif", "tiktok-logo", "shopee-pcmall-live-sg/assets",
        "deo.shopeemobile.com", "pcmall-fe", "search_icon", "cart_icon",
        "flag_", "payment", "qr_code", "qrcode", "live_tag",
    )
    return any(tok in low for tok in junk_tokens)


def _clean_shopee_slug_title(url: str) -> str:
    try:
        path = urllib.parse.unquote(urllib.parse.urlparse(url).path or "").strip("/")
        m = re.match(r"^(.+?)-i\.\d+\.\d+", path)
        slug = m.group(1) if m else path
        if not slug or slug in ("product", "item", "view"):
            return ""
        words = slug.replace("-", " ").replace("_", " ").strip()
        return words if len(words) >= 5 else ""
    except Exception:
        return ""


def _format_vnd_price(raw_val: Any) -> str:
    if raw_val is None or raw_val == "":
        return ""
    if isinstance(raw_val, (int, float)):
        val = int(raw_val)
        if val >= 100_000_000 and val % 100_000 == 0:
            val = val // 100_000
        if val > 0:
            return f"{val:,}".replace(",", ".") + "₫"
    s = str(raw_val).strip()
    if s.isdigit() and len(s) >= 4:
        val = int(s)
        if val >= 100_000_000 and val % 100_000 == 0:
            val = val // 100_000
        return f"{val:,}".replace(",", ".") + "₫"
    if s and "₫" not in s and "đ" not in s.lower() and any(ch.isdigit() for ch in s):
        return s + "₫"
    return s


def _parse_tiktok_pdp_json_text(raw_text: str) -> Dict[str, Any]:
    res: Dict[str, Any] = {"title": "", "price": "", "description": "", "images": []}
    if not raw_text:
        return res
    unescaped = (
        raw_text.replace(r"\u002F", "/")
        .replace(r"\/", "/")
        .replace(r"\u0026", "&")
    )
    m_t = re.search(r'"product_base"\s*:\s*\{[^{}]*?"title"\s*:\s*"([^"]{5,300})"', unescaped)
    if not m_t:
        m_t = re.search(r'"product_name"\s*:\s*"([^"]{5,300})"', unescaped)
    if m_t:
        try:
            res["title"] = json.loads(f'"{m_t.group(1)}"')
        except Exception:
            res["title"] = m_t.group(1)

    m_p = re.search(r'"(?:sale_price_format|real_price|price_str|min_price_str)"\s*:\s*"([^"]{2,40})"', unescaped)
    if m_p:
        res["price"] = m_p.group(1)

    imgs: List[str] = []
    for m_u in re.finditer(r'https://[a-zA-Z0-9._-]+?(?:ibyteimg\.com|tiktokcdn[a-zA-Z0-9._-]*)[^\s"\'<>\\]+', unescaped):
        cand = _upgrade_shop_img(m_u.group(0))
        if not _is_junk_image(cand) and any(k in cand for k in ("tos-", "obj/", "product", "tplv-")):
            if cand not in imgs:
                imgs.append(cand)
    res["images"] = imgs[:15]
    return res


_JUNK_TITLE_SUBSTRINGS = (
    "tiktok - make your day",
    "make your day",
    "khám phá video",
    "shopee việt nam",
    "mua sắm trực tuyến",
    "mua hàng qua mạng",
    "đang chờ nhận tên",
    "sản phẩm nhập tay mới",
    "sản phẩm từ trình duyệt",
    "sản phẩm mới hút từ trình duyệt",
    "sản phẩm affiliate",
    "sản phẩm hot",
    "mẫu sản phẩm đang hot",
    "không đọc được link",
    "chưa xác định được sản phẩm",
    "không có ảnh đính kèm",
    "chưa thấy ảnh",
    "just a moment",
    "security check",
)


def _is_junk_product_title(raw_t: str) -> bool:
    s = re.sub(r"\s+", " ", (raw_t or "").strip())
    low = s.lower()
    if len(low) < 4:
        return True
    if low in ("shopee", "tiktok", "tiktok shop", "login", "verify", "captcha"):
        return True
    return any(tok in low for tok in _JUNK_TITLE_SUBSTRINGS)


def _extract_from_ssr_html(html: str, final_url: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"title": "", "price": "", "description": "", "images": [], "shop": ""}
    if not html:
        return out

    m_og_t = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html, re.I)
    if not m_og_t:
        m_og_t = re.search(r"<title[^>]*>([^<]+)</title>", html, re.I)
    if m_og_t:
        t = re.sub(r"\s*[|\-–—]\s*(?:Shopee|TikTok).*$", "", m_og_t.group(1).strip(), flags=re.I).strip()
        if not _is_junk_product_title(t):
            out["title"] = t

    m_og_d = re.search(
        r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)["\']',
        html,
        re.I,
    )
    if m_og_d:
        out["description"] = m_og_d.group(1).strip()

    imgs: List[str] = []
    for m_im in re.finditer(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html, re.I):
        cand = _upgrade_shop_img(m_im.group(1))
        if cand and not _is_junk_image(cand) and cand not in imgs:
            imgs.append(cand)

    for m_ld in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.I | re.S):
        try:
            ld = json.loads(m_ld.group(1).strip())
            items = ld if isinstance(ld, list) else [ld]
            for obj in items:
                if not isinstance(obj, dict):
                    continue
                if str(obj.get("@type", "")).lower() == "product":
                    if obj.get("name") and not out["title"]:
                        out["title"] = str(obj["name"]).strip()
                    if obj.get("description") and len(str(obj["description"])) > len(out["description"]):
                        out["description"] = str(obj["description"]).strip()
                    ld_imgs = obj.get("image") or []
                    if isinstance(ld_imgs, str):
                        ld_imgs = [ld_imgs]
                    for im in ld_imgs:
                        cu = _upgrade_shop_img(str(im))
                        if cu and not _is_junk_image(cu) and cu not in imgs:
                            imgs.append(cu)
                    offers = obj.get("offers")
                    if isinstance(offers, dict):
                        pr = offers.get("price") or offers.get("lowPrice")
                        if pr and not out["price"]:
                            out["price"] = _format_vnd_price(pr)
                    agg = obj.get("aggregateRating")
                    if isinstance(agg, dict) and agg.get("ratingValue") and not out.get("rating"):
                        out["rating"] = str(agg.get("ratingValue"))[:4]
        except Exception:
            pass

    for script_id in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE", "__NEXT_DATA__"):
        m_uni = re.search(rf'<script[^>]+id=["\']{script_id}["\'][^>]*>(.*?)</script>', html, re.I | re.S)
        if m_uni:
            tk_parsed = _parse_tiktok_pdp_json_text(m_uni.group(1))
            if tk_parsed["title"] and not out["title"]:
                out["title"] = tk_parsed["title"]
            if tk_parsed["price"] and not out["price"]:
                out["price"] = tk_parsed["price"]
            for tim in tk_parsed["images"]:
                if tim not in imgs:
                    imgs.append(tim)

    out["images"] = imgs[:15]
    if not out["title"] and "shopee." in final_url.lower():
        out["title"] = _clean_shopee_slug_title(final_url)
    return out


def _layer1_fast_http(url: str) -> Tuple[str, Dict[str, Any]]:
    """Giải nén nhanh link rút gọn (vt.tiktok.com, s.shopee.vn) & đọc dữ liệu SSR nếu trang cho phép."""
    valid_url = _validate_public_https_url(url)
    req = urllib.request.Request(
        valid_url,
        headers={
            "User-Agent": _UA_DESKTOP,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
        },
    )
    final_url = valid_url
    html = ""
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            cand_final = resp.geturl() or valid_url
            # Không lấy link redirect nếu bị đẩy sang trang /verify/ hoặc /buyer/login
            if not any(g in cand_final.lower() for g in ("/verify/", "/buyer/login", "sec_verify")):
                final_url = _validate_public_https_url(cand_final)
            raw_bytes = resp.read(2_200_000)
            html = raw_bytes.decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as he:
        if he.url and not any(g in he.url.lower() for g in ("/verify/", "/buyer/login", "sec_verify")):
            try:
                final_url = _validate_public_https_url(he.url)
            except Exception:
                pass
    except Exception:
        pass

    parsed = _extract_from_ssr_html(html, final_url)
    return final_url, parsed


def _push_live_captured_item(item: Dict[str, Any]) -> None:
    with _live_lock:
        pkey = item.get("product_key") or ""
        cid = item.get("target_card_id") or ""
        filtered = [
            x for x in _live_captured_items
            if not ((cid and x.get("target_card_id") == cid) or (pkey and x.get("product_key") == pkey))
        ]
        filtered.append(item)
        _live_captured_items[:] = filtered[-30:]


_CROSSBORDER_KEYWORDS = (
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
    "pinduoduo",
    "douyin",
    "xiaohongshu",
)


def is_crossborder_product(prod: Dict[str, Any]) -> bool:
    """Nhận diện tự động sản phẩm Xuyên biên giới / Nội địa Trung / có ký tự chữ Hán."""
    blob = " ".join(
        str(prod.get(k) or "")
        for k in ("title", "description", "input_url", "final_url", "url", "price")
    )
    if re.search(r"[\u4e00-\u9fff]", blob):
        return True
    low = blob.lower()
    return any(kw in low for kw in _CROSSBORDER_KEYWORDS)


def scrape_single_product_url(raw_url: str, auto_open_tab: bool = True, app_port: int = 5173) -> Dict[str, Any]:
    """
    Đọc link sản phẩm:
      - Nếu SSR đã trả đủ ảnh (VD: nhiều link TikTok Shop): lấy ngay không cần mở tab!
      - Nếu sàn (Shopee / TikTok) yêu cầu mở trên trình duyệt đã đăng nhập:
        TỰ ĐỘNG MỞ THẲNG TAB MỚI TRÊN TRÌNH DUYỆT CHROME ĐANG MỞ SẴN CỦA NGƯỜI DÙNG (không dùng Playwright!)
        để Tiện ích Chrome / Bookmarklet bắn trọn Album ảnh Full-HD về thẻ sản phẩm!
    """
    clean_url = (raw_url or "").strip()
    valid_url = _validate_public_https_url(clean_url)
    platform = detect_shop_platform(valid_url)

    final_url, data1 = _layer1_fast_http(valid_url)
    if platform == "other":
        platform = detect_shop_platform(final_url)

    title = data1.get("title") or ""
    price = data1.get("price") or ""
    desc = data1.get("description") or ""
    imgs = list(data1.get("images") or [])

    if not title and platform == "shopee":
        title = _clean_shopee_slug_title(final_url) or _clean_shopee_slug_title(clean_url)

    card_id = f"sp_{uuid.uuid4().hex[:8]}"
    pkey = extract_product_key(final_url) or extract_product_key(clean_url)
    no_images = len(imgs) == 0
    opened_in_chrome = False

    if no_images and auto_open_tab:
        try:
            open_url_in_existing_user_browser(final_url or clean_url, app_port=app_port, card_id=card_id)
            with _live_lock:
                _ext_state["request_scan_open_tabs"] = True
            opened_in_chrome = True
        except Exception:
            pass

    ext_connected = (time.time() - float(_ext_state.get("last_heartbeat") or 0)) < 65.0
    if no_images:
        if opened_in_chrome and ext_connected:
            msg = "⏳ Đã mở tab trên Chrome đang mở sẵn — Tiện ích HHD Muse đang tự động hút trọn Album ảnh Full-HD về đây..."
        elif opened_in_chrome:
            msg = (
                "🌐 Đã mở sản phẩm trên trình duyệt đang mở sẵn của anh! "
                "Hãy gắn Tiện ích Chrome 1 lần (nút 🧩 cột trái) để tự động hút 100%, hoặc bấm dấu trang [🔖 Hút SP] trên Chrome!"
            )
        else:
            msg = "Chưa có ảnh — Bấm [🌐 Mở Tab Trên Trình Duyệt Đang Mở] để lấy trọn bộ ảnh gốc từ phiên Shopee/TikTok sẵn có!"
    else:
        msg = ""

    probe_dict = {
        "title": title,
        "description": desc,
        "input_url": clean_url,
        "final_url": final_url,
        "price": price,
    }
    cross_flag = is_crossborder_product(probe_dict)

    return {
        "id": card_id,
        "product_key": pkey,
        "platform": platform,
        "input_url": clean_url,
        "final_url": final_url,
        "title": title or "Đang chờ nhận tên & ảnh từ tab trình duyệt đang mở...",
        "price": price,
        "description": desc,
        "sold": str(data1.get("sold") or ""),
        "rating": str(data1.get("rating") or ""),
        "reviews": list(data1.get("reviews") or []),
        "images": imgs[:15],
        "selected_images": imgs[: min(5, len(imgs))],
        "is_crossborder": cross_flag,
        "clean_crossborder": cross_flag,
        "aff_link": "",
        "needs_verify": no_images,
        "opened_in_existing_browser": opened_in_chrome,
        "verify_message": msg,
    }


def download_image_bytes(img_url: str) -> Tuple[bytes, str]:
    upgraded = _upgrade_shop_img(img_url)
    valid = _validate_public_https_url(upgraded)
    cache_key = hashlib.sha256(valid.encode("utf-8")).hexdigest()[:24]
    cached_bin = _IMG_CACHE_DIR / f"{cache_key}.bin"
    cached_mime = _IMG_CACHE_DIR / f"{cache_key}.mime"
    if cached_bin.is_file() and cached_bin.stat().st_size > 200:
        mime = cached_mime.read_text(encoding="utf-8").strip() if cached_mime.is_file() else "image/jpeg"
        return cached_bin.read_bytes(), mime

    plat = detect_shop_platform(valid)
    referer = "https://www.tiktok.com/" if plat == "tiktok" else "https://shopee.vn/"
    req = urllib.request.Request(
        valid,
        headers={
            "User-Agent": _UA_DESKTOP,
            "Referer": referer,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = resp.read(15 * 1024 * 1024)
        ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
    if len(data) > 200:
        cached_bin.write_bytes(data)
        cached_mime.write_text(ctype, encoding="utf-8")
    return data, ctype


def _save_url_or_b64_to_refs(src: str, refs_dir: Path, clean_border: bool = False) -> Optional[str]:
    from hhd_core.aff_music_merger import clean_crossborder_product_image_bytes

    refs_dir.mkdir(parents=True, exist_ok=True)
    s = (src or "").strip()
    if not s:
        return None

    # Trường hợp chọn nhân vật từ Ngân hàng Nhân vật (đã nằm sẵn trong data/refs/)
    if s.startswith("/api/refs/"):
        s = urllib.parse.unquote(s.split("/api/refs/", 1)[1].split("?")[0]).strip()
    if "/" not in s and "\\" not in s and not s.startswith("data:"):
        cand_existing = (refs_dir / s).resolve()
        if cand_existing.parent == refs_dir.resolve() and cand_existing.is_file():
            return cand_existing.name

    if s.startswith("data:image/"):
        header, b64_part = s.split(",", 1)
        ext = ".png" if "png" in header else ".webp" if "webp" in header else ".jpg"
        raw = base64.b64decode(b64_part)
        if clean_border:
            raw, ext = clean_crossborder_product_image_bytes(raw)
        suffix_tag = "_cb" if clean_border else ""
        fname = f"shopref_{hashlib.md5(raw).hexdigest()[:12]}{suffix_tag}{ext}"
        (refs_dir / fname).write_bytes(raw)
        return fname

    if s.startswith(("http://", "https://")):
        raw, ctype = download_image_bytes(s)
        ext = ".png" if "png" in ctype else ".webp" if "webp" in ctype else ".jpg"
        if clean_border:
            raw, ext = clean_crossborder_product_image_bytes(raw)
        suffix_tag = "_cb" if clean_border else ""
        fname = f"shopref_{hashlib.md5(s.encode('utf-8')).hexdigest()[:12]}{suffix_tag}{ext}"
        (refs_dir / fname).write_bytes(raw)
        return fname
    return None


AFF_SCRIPT_FORMULAS: Dict[str, Dict[str, str]] = {
    "review": {
        "label": "1. Review mở hộp & Trên tay chân thực",
        "guide": "Cảnh 1 mở hộp ấn tượng ban đầu -> Cảnh 2 soi cận chất liệu & hoàn thiện -> Cảnh 3 trải nghiệm thực tế -> Cảnh cuối chốt ưu điểm + bấm giỏ hàng góc trái.",
    },
    "pain_solution": {
        "label": "2. Nêu nỗi đau ➔ Giải pháp cứu cánh",
        "guide": "Cảnh 1 nêu đúng bất tiện/nỗi khổ hay gặp -> Cảnh 2 đưa sản phẩm vào giải quyết gọn lẹ -> Cảnh 3 chứng minh hiệu quả -> Cảnh cuối kêu gọi bấm giỏ hàng.",
    },
    "top3_reasons": {
        "label": "3. Top 3 lý do đáng mua nhất",
        "guide": "Cảnh 1 tuyên bố 3 điểm ăn tiền nhất -> Cảnh 2 Điểm cộng #1 & #2 (chất liệu/thiết kế) -> Cảnh 3 Điểm cộng #3 (độ bền/tiện ích) -> Cảnh cuối chốt deal giỏ hàng.",
    },
    "daily_story": {
        "label": "4. Tình huống đời thường gần gũi",
        "guide": "Kể câu chuyện sử dụng tự nhiên trong sinh hoạt hàng ngày (đi làm, ở nhà, dạo phố), lời thoại tâm sự chân thật không sặc mùi quảng cáo, kết lại chỉ chỗ mua ở giỏ hàng.",
    },
    "before_after": {
        "label": "5. So sánh Trước & Sau khi dùng",
        "guide": "Cảnh 1 cho thấy sự khác biệt rõ rệt khi có sản phẩm -> Cảnh giữa soi chi tiết phom dáng/công năng vượt trội so với trước -> Cảnh cuối rủ bấm giỏ hàng.",
    },
    "flash_sale": {
        "label": "6. Săn Deal Flash Sale / Giỏ hàng gấp",
        "guide": "Nhịp nhanh dồn dập, Hook báo deal hời freeship hiếm có -> Lướt nhanh ngoại hình đẹp chuẩn shop -> Nhắc số lượng ưu đãi sắp hết, bấm ngay giỏ hàng góc trái.",
    },
    "reply_comment": {
        "label": "7. Trả lời bình luận khách hỏi (Cắn đề xuất)",
        "guide": "Cảnh 1 mở đầu tự nhiên như đang giải đáp thắc mắc thực tế của người xem ('Hôm qua nhiều bạn hỏi...', 'Có bác hỏi cao 1m6 mặc sao...') -> Cảnh 2 & 3 quay cận chứng minh câu trả lời -> Cảnh cuối chỉ giỏ hàng góc trái.",
    },
    "reverse_hook": {
        "label": "8. Cảnh báo ngược: 'Khoan mua nếu...' (Giữ chân x2)",
        "guide": "Cảnh 1 gây tò mò tâm lý ngược ('Khoan vội chốt món này nếu chưa biết điểm này...') -> Cảnh 2 lật kèo khen chất lượng vượt mong đợi -> Cảnh 3 chứng minh thực tế -> Cảnh cuối chốt giỏ hàng.",
    },
    "vs_cheap": {
        "label": "9. Đặt lên bàn cân: Hàng chuẩn vs Hàng chợ mỏng nhão",
        "guide": "Cảnh 1 đánh trúng tâm lý sợ mua mạng dính hàng mỏng dỏm -> Cảnh 2 zoom sát đường may/vật liệu dày dặn vượt trội hàng trôi nổi -> Cảnh 3 lên dáng/vận hành êm -> Cảnh cuối chỉ chỗ mua uy tín ở giỏ hàng.",
    },
    "stress_test": {
        "label": "10. Test thực chiến cận cảnh (Soi kỹ / Vò / Kéo / Độ bền)",
        "guide": "Cảnh 1 tuyên bố test thẳng tay không khoan nhượng -> Cảnh 2 soi cận macro bề mặt, độ dày, độ đàn hồi, độ chắc chắn -> Cảnh 3 kiểm chứng công năng thực tế -> Cảnh cuối chốt uy tín bấm giỏ hàng.",
    },
    "gift_combo": {
        "label": "11. Gợi ý Phối đồ / Mua làm Quà tặng tinh tế",
        "guide": "Cảnh 1 gợi mở món quà hoặc bản phối tinh tế ai nhận cũng ưng -> Cảnh 2 khoe ngoại hình chỉn chu lịch sự -> Cảnh 3 ứng dụng đa dịp (đi làm, hẹn hò, tặng người thân) -> Cảnh cuối rủ săn ưu đãi ở giỏ hàng.",
    },
    "insider_tip": {
        "label": "12. Góc khuất người trong nghề chỉ mẹo chọn đồ chuẩn",
        "guide": "Cảnh 1 chia sẻ kinh nghiệm nhà nghề cách nhìn 1 chi tiết nhỏ để biết hàng xịn -> Cảnh 2 chỉ thẳng vào chi tiết đắt giá đó trên sản phẩm -> Cảnh 3 tổng kết giá trị vượt tầm -> Cảnh cuối gắn giỏ hàng.",
    },
}

AFF_TARGET_AUDIENCES: Dict[str, Dict[str, str]] = {
    "auto": {
        "label": "Tự nhận diện tệp khách & xưng hô theo sản phẩm",
        "guide": "Tự động phân tích sản phẩm dành cho Nữ trẻ, Nam giới, Dân công sở hay Gia đình để chọn cách xưng hô và tử huyệt mua hàng phù hợp nhất.",
    },
    "genz": {
        "label": "Gen-Z / Sinh viên (Xưng 'tui - mấy bà / mấy ông')",
        "guide": "Ngôn từ trẻ trung bắt trend, thân mật ('tui - mấy bà' cho đồ nữ hoặc 'tui - mấy ông' cho đồ nam), nhấn mạnh độ xinh, dễ phối, hợp túi tiền sinh viên.",
    },
    "office": {
        "label": "Dân công sở 25–35 tuổi (Xưng 'em - các chị / anh chị')",
        "guide": "Ngôn từ lịch sự, tinh tế ('em - các chị / anh chị'), nhấn mạnh vẻ thanh lịch, chỉn chu khi đi làm, tiết kiệm thời gian và chất lượng xứng đáng.",
    },
    "family": {
        "label": "Gia đình / Mẹ bỉm 30–50 tuổi (Xưng 'em - các chị / cả nhà')",
        "guide": "Ngôn từ ấm áp, đáng tin cậy ('em - các chị / cả nhà'), nhấn mạnh độ bền bỉ, an toàn sức khỏe, tiện lợi cho nhà cửa và tiết kiệm chi tiêu.",
    },
    "men_pro": {
        "label": "Phái mạnh / Đồ Nam - Công nghệ - Thể thao (Xưng 'mình - anh em')",
        "guide": "Ngôn từ nam tính, gãy gọn, dứt khoát ('mình - anh em'), đi thẳng vào thông số, chất liệu thoáng mát, độ hoàn thiện cứng cáp và thực dụng.",
    },
}

# [Đề xuất 2] Bộ quy tắc làm sạch "Từ cấm TikTok Shop 2026" chống bóp tương tác (flop) & khóa giỏ hàng
_TIKTOK_POLICY_REPLACEMENTS: List[Tuple[re.Pattern, str, str]] = [
    (re.compile(r"\b(?:đặc trị\s*(?:mụn|nám|tàn nhang|thâm)?|chữa khỏi hoàn toàn|chữa dứt điểm|trị dứt điểm|trị tận gốc|khỏi hẳn\s*100%)", re.I), "hỗ trợ cải thiện rõ rệt", "Từ y khoa tuyệt đối"),
    (re.compile(r"\b(?:trị mụn|trị nám|trị tàn nhang|trị thâm|trị rụng tóc)\b", re.I), "hỗ trợ giảm và làm mờ khuyết điểm", "Từ điều trị nhạy cảm"),
    (re.compile(r"\b(?:trắng bật\s*\d*\s*tông tức thì|trắng ngay lập tức|lột xác tức thì|trẻ ra\s*\d+\s*tuổi)\b", re.I), "giúp da sáng mịn rạng rỡ tự nhiên", "Phóng đại hiệu quả tức thì"),
    (re.compile(r"\b(?:cam kết\s*100%|đảm bảo\s*100%|hiệu quả\s*100%|an toàn tuyệt đối(?:\s*100%)?)", re.I), "cực kỳ yên tâm khi sử dụng", "Cam kết tuyệt đối 100%"),
    (re.compile(r"\b(?:rẻ nhất\s*(?:tiktok|shopee|thị trường|việt nam|sàn)|rẻ vô địch|giá hủy diệt)\b", re.I), "mức ưu đãi cực hời hiếm có", "So sánh giá nhất/tuyệt đối"),
    (re.compile(r"\b(?:số\s*1\s*(?:việt nam|thế giới|thị trường)|tốt nhất\s*(?:thế giới|thị trường|hiện nay)|đỉnh nhất thế giới)\b", re.I), "được săn đón hàng đầu hiện nay", "Tuyên bố Số 1 / Tốt nhất"),
    (re.compile(r"\b(?:hàng\s*auth|chuẩn\s*auth|like\s*auth|rep\s*1\s*:\s*1|super\s*fake|hàng\s*fake|hàng\s*nhái)\b", re.I), "hàng chuẩn đẹp sắc nét từ shop uy tín", "Từ khóa nhạy cảm bản quyền"),
    (re.compile(r"\b(?:nhắn\s*zalo|inbox\s*zalo|kết\s*bạn\s*zalo|chuyển\s*khoản\s*riêng|mua\s*ngoài\s*sàn)\b", re.I), "bấm ngay vào giỏ hàng góc trái", "Điều hướng giao dịch ngoài sàn"),
    (re.compile(r"\b(?:hoàn\s*tiền\s*gấp\s*\d+|đền\s*gấp\s*\d+\s*lần)\b", re.I), "đổi trả minh bạch theo chính sách sàn", "Cam kết đền tiền phóng đại"),
]


def sanitize_tiktok_shop_policy_vi(text: str) -> Tuple[str, List[str]]:
    """Tự động quét và chuyển mượt các từ cấm TikTok Shop 2026 sang ngôn từ bán hàng an toàn."""
    out = str(text or "")
    triggered: List[str] = []
    if not out:
        return out, triggered
    for pat, safe_rep, reason in _TIKTOK_POLICY_REPLACEMENTS:
        if pat.search(out):
            out = pat.sub(safe_rep, out)
            if reason not in triggered:
                triggered.append(reason)
    return re.sub(r"\s{2,}", " ", out).strip(), triggered


def infer_audience_and_recommended_voice(title: str, desc: str = "", formula: str = "review", target_audience: str = "auto") -> Dict[str, str]:
    """[Đề xuất 4] Tự động suy luận Tệp khách hàng & Giọng đọc TTS Nam/Nữ ăn khớp nhất với sản phẩm."""
    blob = f"{title} {desc}".lower()
    is_male_prod = (
        any(k in blob for k in ("nam", "men", "quý ông", "bạn trai", "chồng", "anh em", "cạo râu", "ví nam", "thắt lưng nam", "đồ bộ nam", "áo thun nam", "sơ mi nam", "giày nam", "tập gym nam"))
        and not any(fk in blob for fk in ("nam nữ", "unisex", "cặp đôi", "áo đôi", "nữ"))
    )
    is_tech_prod = any(k in blob for k in ("tai nghe", "loa", "sạc", "cáp", "chuột", "bàn phím", "máy khoan", "ô tô", "xe máy", "camera", "router", "pin dự phòng"))
    is_family_prod = any(k in blob for k in ("nồi", "bếp", "chảo", "máy xay", "hút bụi", "lau nhà", "mẹ và bé", "cho bé", "gia đình", "nhà tắm", "kệ bếp", "chăn ga"))
    is_beauty_lux = any(k in blob for k in ("serum", "kem dưỡng", "chống nắng", "nước hoa", "son", "mặt nạ", "collagen", "skincare", "lụa", "cao cấp", "công sở"))

    eff_aud = target_audience if target_audience in AFF_TARGET_AUDIENCES and target_audience != "auto" else (
        "men_pro" if (is_male_prod or is_tech_prod) else ("family" if is_family_prod else ("office" if is_beauty_lux else "genz"))
    )

    if eff_aud == "men_pro" or is_male_prod:
        rec_voice = "edge:vi-VN-NamMinhNeural:tech_fast" if (is_tech_prod or formula == "flash_sale") else "edge:vi-VN-NamMinhNeural"
        rec_label = "🇻🇳 Nam Hoàng Nam (Năng động dứt khoát)" if "tech_fast" in rec_voice else "🇻🇳 Nam Nam Minh (Trầm ấm uy tín)"
        gender_vibe = "male"
    elif formula == "flash_sale":
        rec_voice = "edge:vi-VN-HoaiMyNeural:flash_sale"
        rec_label = "🇻🇳 Nữ Bảo Ngọc (Chốt Deal Flash Sale)"
        gender_vibe = "female"
    elif eff_aud == "family":
        rec_voice = "edge:vi-VN-HoaiMyNeural:soft_healing"
        rec_label = "🇻🇳 Nữ Thảo Tâm (Dịu dàng Gia đình / Mẹ & Bé)"
        gender_vibe = "female"
    elif eff_aud == "office" and is_beauty_lux:
        rec_voice = "edge:vi-VN-HoaiMyNeural:luxury"
        rec_label = "🇻🇳 Nữ Minh Châu (Sang trọng Skincare / Công sở)"
        gender_vibe = "female"
    else:
        rec_voice = "edge:vi-VN-HoaiMyNeural:koc_energetic"
        rec_label = "🇻🇳 Nữ Khánh Vy (Trẻ trung bắt trend)"
        gender_vibe = "female"

    return {
        "effective_audience": eff_aud,
        "gender_vibe": gender_vibe,
        "recommended_tts_voice": rec_voice,
        "recommended_voice_label": rec_label,
    }


def _build_hook_variants_fallback(short_t: str, first_scene_dlg: str, sold_txt: str = "") -> List[Dict[str, str]]:
    """[Đề xuất 5] Sinh 3 biến thể câu mồi Hook A/B/C để chủ kênh chọn câu đắt nhất hoặc tách 3 video test win."""
    t32 = short_t[:32].strip()
    social_bit = f" ({sold_txt})" if sold_txt else ""
    return [
        {
            "id": "A",
            "tag": "🎯 Hook A · Trực diện ăn tiền",
            "hook_banner": f"Soi thực tế: {t32}",
            "scene1_dialogue": first_scene_dlg,
        },
        {
            "id": "B",
            "tag": "🛑 Hook B · Cảnh báo ngược giữ chân",
            "hook_banner": f"Khoan mua {t32[:26]} nếu chưa biết!",
            "scene1_dialogue": f"Khoan vội lướt qua hay bấm mua {short_t} nếu mọi người chưa xem kỹ cận cảnh chất thật ngoài đời của em nó nha!",
        },
        {
            "id": "C",
            "tag": "💬 Hook C · Trả lời khách & Uy tín",
            "hook_banner": f"Vì sao {t32[:26]} cháy hàng?{social_bit[:12]}",
            "scene1_dialogue": f"Hôm qua nhiều bạn hỏi {short_t}{social_bit} bên ngoài có đẹp chuẩn như lời đồn không thì nay lên sóng cận cảnh luôn nè!",
        },
    ]


def _detect_product_category_traits(title: str, desc: str = "") -> Tuple[str, str, str]:
    """Nhận diện nhóm ngành hàng thực tế từ tên & mô tả để ngay cả kịch bản dự phòng cũng bám sát đặc thù từng sản phẩm."""
    blob = f"{title} {desc}".lower()
    if any(k in blob for k in ("áo", "váy", "đầm", "quần", "set đồ", "đồ bộ", "sơ mi", "khoác", "len", "gile", "chân váy", "thời trang", "unisex")):
        return (
            "lên phom tôn dáng cực xinh, đường kim mũi chỉ gọn gàng tỉ mỉ",
            "chất vải mềm thoáng dễ chịu, mặc đi làm, đi chơi hay dạo phố đều sang hết nấc",
            "Đủ màu đủ size cực dễ phối đồ",
        )
    if any(k in blob for k in ("kem", "serum", "son", "sữa rửa mặt", "toner", "mặt nạ", "chống nắng", "dầu gội", "nước hoa", "dưỡng", "skincare", "mỹ phẩm")):
        return (
            "kết cấu mỏng nhẹ thấm êm lên da, mùi hương dễ chịu không hề bết rít",
            "bảng thành phần lành tính dịu nhẹ, chăm sóc da mướt mịn rạng rỡ mỗi ngày",
            "Hàng chính hãng date mới tinh",
        )
    if any(k in blob for k in ("tai nghe", "loa", "sạc", "cáp", "chuột", "bàn phím", "ốp lưng", "giá đỡ", "pin", "bluetooth", "điện thoại", "máy tính")):
        return (
            "ngoại hình hoàn thiện cứng cáp hiện đại, kết nối nhạy mượt mà ngay khi mở hộp",
            "pin bền bỉ ổn định, mang đi học đi làm hay giải trí hàng ngày đều cực tiện",
            "Bảo hành uy tín, đóng gói chống sốc kỹ",
        )
    if any(k in blob for k in ("nồi", "máy", "bình", "kệ", "hộp", "đèn", "chổi", "khăn", "ly", "cốc", "bếp", "gia dụng", "nhà cửa")):
        return (
            "chất liệu dày dặn an toàn, thiết kế thông minh gọn gàng tiết kiệm diện tích",
            "giúp việc dọn dẹp bếp núc và sinh hoạt gia đình nhàn tênh nhanh gọn gấp đôi",
            "Dễ tháo lắp vệ sinh, dùng bền lâu dài",
        )
    if any(k in blob for k in ("bánh", "kẹo", "trà", "cà phê", "hạt", "khô", "ăn vặt", "sốt", "gia vị", "sữa", "ngũ cốc")):
        return (
            "đóng gói sạch sẽ kín đáo, vừa mở ra đã thơm lừng hấp dẫn cực kỳ",
            "hương vị đậm đà vừa miệng, nhâm nhi ăn vặt hay đãi cả nhà đều mê tít",
            "Nguyên liệu tuyển chọn, hạn sử dụng mới",
        )
    return (
        "chất liệu hoàn thiện cực kỳ chắc chắn, từng chi tiết chuẩn đẹp y như ảnh",
        "công năng thiết thực tiện lợi, giải quyết gọn lẹ nhu cầu sử dụng hàng ngày",
        "Đóng gói kỹ càng, đáng đồng tiền bát gạo",
    )


def _build_formula_fallback_scenes(
    title: str,
    formula: str,
    scene_count: int,
    num_imgs: int,
    desc: str = "",
) -> Tuple[str, List[Dict[str, Any]]]:
    short_t = title[:54].strip()
    n_im = max(1, num_imgs)
    trait_detail, trait_use, trait_trust = _detect_product_category_traits(title, desc)

    templates: Dict[str, Tuple[str, List[Tuple[str, str]]]] = {
        "review": (
            f"Review thực tế: {short_t[:35]}",
            [
                (
                    f"Mới khui hộp {short_t} ưng quá chừng luôn mọi người ơi, nhìn thực tế bên ngoài nét căng!",
                    f'Close-up unboxing and lifting "{short_t}" into warm natural daylight, crisp focus on overall form.',
                ),
                (
                    f"Soi kỹ gần hơn mới thấy {trait_detail} nha.",
                    f'Macro close-up panning across the material texture and fine details of "{short_t}".',
                ),
                (
                    f"Trải nghiệm thực tế thì {trait_use} luôn ạ.",
                    f'Medium handheld shot demonstrating "{short_t}" naturally in real-life use.',
                ),
                (
                    f"{trait_trust}, đang có ưu đãi hời ở giỏ hàng góc trái, mọi người bấm vào chốt liền nha!",
                    f'Hero showcase angle holding "{short_t}" clearly in frame with warm lighting.',
                ),
            ],
        ),
        "pain_solution": (
            f"Giải pháp cực ưng: {short_t[:33]}",
            [
                (
                    f"Ai đang tìm {short_t} chuẩn đẹp dễ dùng thì dừng lại xem ngay mẫu này nha!",
                    f'Dynamic opening shot introducing "{short_t}" immediately in clean natural light.',
                ),
                (
                    f"Điểm ăn tiền nhất là {trait_detail}, khác hẳn hàng mỏng nhẹ đại trà.",
                    f'Detailed close-up showcasing the craftsmanship and key features of "{short_t}".',
                ),
                (
                    f"Dùng vào mới thấy {trait_use}, tiện hơn hẳn mỗi ngày.",
                    f'Smooth camera movement showing "{short_t}" in practical daily action.',
                ),
                (
                    f"{trait_trust}, mình gắn sẵn ở giỏ hàng góc trái màn hình, bấm vào săn ưu đãi ngay nhé!",
                    f'Clean hero shot presenting "{short_t}" sharply.',
                ),
            ],
        ),
        "top3_reasons": (
            f"Top 3 điểm mê ở {short_t[:30]}",
            [
                (
                    f"Ba lý do khiến mẫu {short_t} này được săn đón liên tục mấy hôm nay trên giỏ hàng!",
                    f'Eye-catching hero reveal of "{short_t}" on a tidy sunlit surface.',
                ),
                (
                    f"Thứ nhất là {trait_detail}.",
                    f'Close-up tactile inspection of the material and finish of "{short_t}".',
                ),
                (
                    f"Thứ hai là {trait_use}.",
                    f'Medium lifestyle angle showcasing "{short_t}" from multiple clean angles.',
                ),
                (
                    f"Thứ ba là {trait_trust}, lại đang trợ giá ở giỏ hàng góc trái, bấm vào chọn ngay nha!",
                    f'Final polished beauty shot of "{short_t}" under soft golden light.',
                ),
            ],
        ),
        "daily_story": (
            f"Trải nghiệm {short_t[:36]}",
            [
                (
                    f"Dạo này dùng {short_t} ai gặp cũng hỏi mình săn ở đâu mà nhìn ưng mắt thế!",
                    f'Cozy natural morning shot picking up "{short_t}" in a bright Vietnamese room.',
                ),
                (
                    f"Cầm tận tay mới mê vì {trait_detail}.",
                    f'Close-up natural sunlight shot highlighting authentic colors and texture of "{short_t}".',
                ),
                (
                    f"Đặc biệt là {trait_use} suốt cả ngày dài luôn.",
                    f'Natural candid motion enjoying "{short_t}" in an everyday routine.',
                ),
                (
                    "Mình để sẵn link chính hãng ngay giỏ hàng góc trái rồi đó, mọi người bấm vào tham khảo nha!",
                    f'Warm closing shot holding "{short_t}" neatly toward the camera.',
                ),
            ],
        ),
        "before_after": (
            f"Khác biệt rõ rệt: {short_t[:32]}",
            [
                (
                    f"Chuyển sang dùng {short_t} này đúng là quyết định sáng suốt nhất tháng luôn mọi người ạ!",
                    f'Crisp reveal transitioning straight into a clean hero view of "{short_t}".',
                ),
                (
                    f"Nhìn cận cảnh mới thấy {trait_detail}.",
                    f'Extreme close-up showing fine texture and neat finish of "{short_t}".',
                ),
                (
                    f"Nhờ vậy mà {trait_use}, tự tin hơn hẳn trước đây.",
                    f'Smooth medium tracking shot demonstrating "{short_t}" effortlessly.',
                ),
                (
                    f"{trait_trust}, bấm ngay giỏ hàng góc trái kẻo lỡ đợt ưu đãi hôm nay nhé!",
                    f'Steady showcase shot keeping "{short_t}" centered and sharp.',
                ),
            ],
        ),
        "flash_sale": (
            f"🔥 Săn Deal Gấp: {short_t[:33]}",
            [
                (
                    f"Khoan lướt qua! Mẫu {short_t} cực hot đang tung deal trợ giá siêu hời ngay lúc này!",
                    f'Fast energetic zoom onto "{short_t}" under vibrant daylight.',
                ),
                (
                    f"Hàng chuẩn chỉnh {trait_detail} y đúc trên tay mình nha.",
                    f'Crisp close-up sweeping across key details of "{short_t}".',
                ),
                (
                    f"Mà {trait_use}, nhận hàng kiểm tra thoải mái luôn ạ.",
                    f'Dynamic multi-angle turn showing front and side profile of "{short_t}".',
                ),
                (
                    "Số lượng suất ưu đãi có hạn thôi, bấm lẹ vào giỏ hàng màu vàng góc trái chốt ngay kẻo hết!",
                    f'High-impact hero close-up of "{short_t}" with upbeat energy.',
                ),
            ],
        ),
        "reply_comment": (
            f"💬 Giải đáp thật: {short_t[:32]}",
            [
                (
                    f"Hôm qua nhiều bạn nhắn hỏi mẫu {short_t} bên ngoài có chuẩn đẹp không, nay mình quay cận cảnh giải đáp luôn nè!",
                    f'Authentic handheld opening holding "{short_t}" naturally toward the camera in daylight.',
                ),
                (
                    f"Nhìn sát từng góc sẽ thấy {trait_detail} nha mọi người.",
                    f'Extreme macro close-up inspecting the surface texture and neat finish of "{short_t}".',
                ),
                (
                    f"Khi dùng thực tế thì {trait_use}, cực kỳ ưng cái bụng luôn.",
                    f'Medium shot demonstrating "{short_t}" smoothly in real-life use.',
                ),
                (
                    f"{trait_trust}, mình gắn đúng link shop uy tín ngay giỏ hàng góc trái cho mọi người dễ tìm nha!",
                    f'Warm hero shot showcasing "{short_t}" clearly in frame.',
                ),
            ],
        ),
        "reverse_hook": (
            f"🛑 Khoan chốt {short_t[:30]}!",
            [
                (
                    f"Khoan vội mua {short_t} nếu mọi người chưa biết điểm đắt giá bất ngờ này của em nó nha!",
                    f'Intriguing close-up reveal of "{short_t}" under crisp natural light.',
                ),
                (
                    f"Cứ tưởng bình thường mà cầm lên tay {trait_detail}, vượt xa kỳ vọng luôn.",
                    f'Detailed macro pan across the material quality and craftsmanship of "{short_t}".',
                ),
                (
                    f"Chưa kể {trait_use}, dùng một lần là ghiền thiệt sự.",
                    f'Natural lifestyle demonstration of "{short_t}" in smooth motion.',
                ),
                (
                    f"{trait_trust}, đang có mã trợ giá hời ở giỏ hàng góc trái, bấm xem liền nha!",
                    f'Clean hero angle presenting "{short_t}" sharply.',
                ),
            ],
        ),
        "vs_cheap": (
            f"⚖️ Khác hẳn hàng rẻ: {short_t[:28]}",
            [
                (
                    f"Mua mạng sợ nhất dính hàng mỏng nhão, nên khi cầm em {short_t} bản chuẩn này lên là thấy khác một trời một vực!",
                    f'Sharp clear showcase lifting "{short_t}" to highlight solid structure and quality.',
                ),
                (
                    f"Soi sát vào mới thấy {trait_detail}, dày dặn chắc tay hơn hẳn hàng trôi nổi.",
                    f'Macro tactile close-up touching and flexing the material of "{short_t}" to prove durability.',
                ),
                (
                    f"Nhờ chất chuẩn nên {trait_use} cực kỳ ưng mắt.",
                    f'Smooth medium tracking shot demonstrating "{short_t}" in real use.',
                ),
                (
                    f"{trait_trust}, bấm đúng giỏ hàng góc trái màn hình để lấy chuẩn bản loại đẹp nha!",
                    f'Hero showcase shot holding "{short_t}" steadily in natural light.',
                ),
            ],
        ),
        "stress_test": (
            f"🔍 Test cận cảnh: {short_t[:31]}",
            [
                (
                    f"Hôm nay test thực chiến cận cảnh em {short_t} xem chất lượng thật tới đâu nha mọi người!",
                    f'Crisp overhead and front unboxing reveal of "{short_t}" on a bright clean table.',
                ),
                (
                    f"Zoom sát hết cỡ nè: {trait_detail}, hoàn thiện cực kỳ kỹ lưỡng.",
                    f'Extreme close-up hands testing elasticity, sturdiness, and fine details of "{short_t}".',
                ),
                (
                    f"Thử vào thực tế luôn thì {trait_use}, vượt bài kiểm tra xuất sắc!",
                    f'Active hands-on demonstration putting "{short_t}" through real practical use.',
                ),
                (
                    f"{trait_trust}, yên tâm bấm ngay giỏ hàng góc trái chốt đơn nha!",
                    f'Polished final hero shot of "{short_t}".',
                ),
            ],
        ),
        "gift_combo": (
            f"🎁 Gợi ý cực tinh tế: {short_t[:29]}",
            [
                (
                    f"Đang tìm món đồ vừa sang vừa thiết thực cho bản thân hay tặng người thương thì ngắm ngay {short_t} này nha!",
                    f'Warm aesthetic reveal of "{short_t}" in soft golden morning light.',
                ),
                (
                    f"Ấn tượng đầu tiên là {trait_detail}, cầm lên nhìn chỉn chu sang xịn lắm.",
                    f'Close-up panning smoothly across the elegant finish and details of "{short_t}".',
                ),
                (
                    f"Hay ở chỗ {trait_use}, ai nhận được cũng mê tít luôn.",
                    f'Lifestyle medium shot styling and using "{short_t}" naturally.',
                ),
                (
                    f"{trait_trust}, ghé ngay giỏ hàng góc trái săn ưu đãi hời hôm nay nhé!",
                    f'Hero beauty shot holding "{short_t}" cleanly toward the lens.',
                ),
            ],
        ),
        "insider_tip": (
            f"🤫 Mẹo nhìn hàng chuẩn: {short_t[:27]}",
            [
                (
                    f"Chỉ cần nhìn đúng một chi tiết nhỏ này trên {short_t} là biết ngay hàng tâm huyết hay hàng làm ẩu nha mọi người!",
                    f'Focused close-up pointing naturally at the signature craftsmanship detail of "{short_t}".',
                ),
                (
                    f"Chính là phần hoàn thiện {trait_detail}, nhìn ngoài đời sắc sảo từng milimet.",
                    f'Macro lens glide across seams, edges, and premium texture of "{short_t}".',
                ),
                (
                    f"Nhờ làm chuẩn từ gốc nên {trait_use} bền đẹp dài lâu.",
                    f'Medium real-world action shot demonstrating "{short_t}" effortlessly.',
                ),
                (
                    f"{trait_trust}, mình để sẵn chỗ mua chuẩn ở giỏ hàng góc trái cho mọi người rồi đó!",
                    f'Clean confident hero presentation of "{short_t}".',
                ),
            ],
        ),
    }

    hook_txt, base_rows = templates.get(formula, templates["review"])
    extra_rows = [
        (
            f"{trait_trust}, giao hàng nhanh gọn làm mình cực kỳ hài lòng luôn ạ.",
            f'Neat close-up highlighting clean finish of "{short_t}".',
        ),
        (
            "Nhanh tay bấm ngay giỏ hàng góc trái để áp mã freeship trong hôm nay mọi người nhé!",
            f'Final hero shot of "{short_t}" with warm natural lighting.',
        ),
    ]
    all_rows = base_rows[:3] + extra_rows[: max(0, scene_count - 4)] + [base_rows[3]]
    if scene_count <= 3:
        all_rows = base_rows[: scene_count - 1] + [base_rows[3]]

    scenes_out: List[Dict[str, Any]] = []
    for idx_s in range(scene_count):
        dlg, vis = all_rows[min(idx_s, len(all_rows) - 1)]
        scenes_out.append({
            "scene_no": idx_s + 1,
            "dialogue_vi": dlg.strip(),
            "visual_action": vis,
            "image_index": idx_s % n_im,
        })
    return hook_txt, scenes_out


def _compose_muse_scene_prompt(
    title: str,
    scene_obj: Dict[str, Any],
    scene_no: int,
    scene_count: int,
    host_mode: str = "pov",
    has_kol_ref: bool = False,
    kol_desc: str = "",
    accent: str = "south",
    voice_mode: str = "muse_native",
    ratio: str = "9:16",
    clean_crossborder: bool = True,
) -> str:
    accent_map = {
        "north": "natural Northern Vietnamese Hanoi accent",
        "south": "natural Southern Vietnamese Saigon accent",
        "west": "warm friendly Mekong Delta Southern Vietnamese accent",
        "central": "sincere warm Central Vietnamese Da Nang / Hue accent",
        "genz": "energetic trendy Vietnamese Gen-Z TikTok KOC accent",
    }
    acc_en = accent_map.get(accent, accent_map["south"])

    dlg = str(scene_obj.get("dialogue_vi") or "").strip()
    vis = str(scene_obj.get("visual_action") or scene_obj.get("muse_prompt") or "").strip()
    if not vis:
        vis = f"Scene {scene_no}/{scene_count}: Smooth handheld close-up & medium showcase demonstrating the product under natural daylight."

    if host_mode == "pov":
        framing_rule = (
            "STRICT FIRST-PERSON POV HANDHELD DEMO: Show ONLY realistic human hands unboxing, holding, touching, and demonstrating "
            "the exact product from the attached reference photo; NO human face on screen, realistic 5-finger anatomy."
        )
    elif has_kol_ref:
        extra_kol = f" ({kol_desc})" if kol_desc else ""
        framing_rule = (
            f"CHARACTER & PRODUCT LOCK: Preserve 100% of the exact facial identity, hairstyle, and appearance of the reviewer in the FIRST reference image{extra_kol}, "
            "naturally holding and reviewing the exact product from the product reference image in a bright modern Vietnamese room."
        )
    else:
        framing_rule = (
            "Authentic young Vietnamese KOC reviewer naturally holding and demonstrating the exact product from the attached reference photo "
            "in a cozy sunlit Vietnamese room."
        )

    if voice_mode == "tts_viet":
        # Khi bật Khóa Giọng TTS Việt 100%: tránh Muse tự đọc giọng lệch/đổi nam-nữ, tập trung diễn xuất trực quan mượt mà
        audio_clause = (
            "AUDIO & PERFORMANCE: Gentle natural room Foley sound only, expressive product demonstration gestures; "
            f'(intended pacing matches: "{dlg}").'
        )
    else:
        audio_clause = f'Vietnamese voiceover ({acc_en}) with natural lip-sync: "{dlg}".'

    anti_cn_clause = (
        "STRICT CLEAN PACKAGING & ANTI-FOREIGN-TEXT LOCK: Completely ignore any sale borders, promotional stickers, price banners, "
        "or Chinese/foreign characters from reference images; render ONLY the clean physical product itself in a modern Vietnamese setting; "
        "ZERO Chinese characters, ZERO garbled text, ZERO watermarks anywhere on screen."
        if clean_crossborder
        else "No text overlay, no subtitles, no watermarks, ultra-sharp product focus."
    )

    # [Đề xuất 6] Đồng bộ Góc máy điện ảnh khớp đúng vai trò từng phân cảnh (Visual Cue Sync)
    if scene_no == 1:
        role_cue = "SCENE 1 VISUAL HOOK CUE: Immediate eye-catching reveal of the full product within the first second, dynamic crisp focus."
    elif scene_no == scene_count:
        role_cue = "FINAL SCENE CTA CUE: Confident hero angle showcasing the complete product clearly with a natural welcoming gesture toward the bottom-left corner."
    elif scene_no == 2:
        role_cue = "SCENE 2 MACRO PROOF CUE: Tactile close-up / macro inspection highlighting material texture, stitching/build quality, and fine physical details."
    else:
        role_cue = "SCENE 3 REAL-LIFE DEMO CUE: Smooth medium lifestyle / functional demonstration showing how the product looks and performs in everyday use."

    return (
        f"Create an exactly 10-second realistic {ratio} TikTok UGC product video (Scene {scene_no}/{scene_count}). "
        f'PRODUCT FIDELITY LOCK: Preserve 100% of the exact design, colors, material, and shape of "{title[:70]}" from the attached product reference photo. '
        f"{role_cue} "
        f"FRAMING: {framing_rule} "
        f"ACTION: {vis} "
        f"{audio_clause} "
        f"{anti_cn_clause}"
    )


def _compute_plan_source_sig(
    title: str,
    formula: str,
    scene_count: int,
    accent: str,
    first_img: str = "",
    target_audience: str = "auto",
) -> str:
    clean_t = "" if _is_junk_product_title(title) else re.sub(r"\s+", " ", (title or "").strip().lower())[:60]
    img_sig = hashlib.md5(str(first_img or "")[:400].encode("utf-8", errors="ignore")).hexdigest()[:10] if first_img else ""
    return f"{clean_t}|{img_sig}|{formula}|{int(scene_count)}|{accent}|{target_audience}"


def _generate_affiliate_muse_plan(
    product: Dict[str, Any],
    formula: str = "review",
    host_mode: str = "pov",
    accent: str = "south",
    scene_count: int = 4,
    no_price: bool = True,
    ratio: str = "9:16",
    image_paths: Optional[List[Path]] = None,
    target_audience: str = "auto",
    policy_safe: bool = True,
) -> Dict[str, Any]:
    from backend import database

    raw_title = str(product.get("title") or "").strip()
    title_is_junk = _is_junk_product_title(raw_title)
    if title_is_junk:
        raw_title = _clean_shopee_slug_title(str(product.get("final_url") or product.get("input_url") or "")) or ""
        title_is_junk = _is_junk_product_title(raw_title)

    title = raw_title
    price = str(product.get("price") or "").strip()
    desc = str(product.get("description") or "").strip()[:1400]
    note = str(product.get("note") or "").strip()
    sold_str = str(product.get("sold") or "").strip()
    rating_str = str(product.get("rating") or "").strip()
    reviews_list = [str(rv).strip() for rv in (product.get("reviews") or []) if str(rv).strip()][:4]
    social_proof_summary = " · ".join(x for x in (sold_str, f"{rating_str} sao" if rating_str else "") if x)
    if reviews_list:
        social_proof_summary += (" | Khách khen thật: " + " ; ".join(reviews_list[:3]))

    sel_imgs = (product.get("selected_images") or product.get("images") or [])[:5]
    num_imgs = max(1, min(5, len(sel_imgs)))

    # Chuẩn bị tối đa 3 ảnh sản phẩm thực tế cho AI Vision nhìn trực tiếp để viết lời thoại đúng 100% từng chi tiết sản phẩm!
    vision_paths: List[Path] = [Path(p) for p in (image_paths or []) if p and Path(p).is_file()][:3]
    if not vision_paths and sel_imgs:
        for im_src in sel_imgs[:3]:
            try:
                rf = _save_url_or_b64_to_refs(str(im_src), database.REFS_DIR, clean_border=False)
                if rf and (database.REFS_DIR / rf).is_file():
                    vision_paths.append(database.REFS_DIR / rf)
            except Exception:
                pass

    f_meta = AFF_SCRIPT_FORMULAS.get(formula, AFF_SCRIPT_FORMULAS["review"])
    aud_meta = AFF_TARGET_AUDIENCES.get(target_audience, AFF_TARGET_AUDIENCES["auto"])
    accent_vi_map = {
        "north": "Miền Bắc (Hà Nội - chuẩn mực, rõ ràng, thanh lịch)",
        "south": "Miền Nam (Sài Gòn - trẻ trung, tự nhiên, bắt trend)",
        "west": "Miền Tây Nam Bộ (thân thiện, chân chất, dễ mến)",
        "central": "Miền Trung (Đà Nẵng / Huế - mộc mạc, chân tình, đáng tin cậy)",
        "genz": "Gen-Z TikTok Bắt Trend (nhiệt huyết, dí dỏm, nhịp nhanh cuốn hút triệu view)",
    }
    acc_vi = accent_vi_map.get(accent, accent_vi_map["south"])

    price_rule = (
        "TUYỆT ĐỐI KHÔNG nhắc con số giá tiền cụ thể trong lời thoại (chỉ nói ưu đãi hời ở giỏ hàng góc trái)."
        if no_price
        else (f"Có thể nhấn mạnh mức giá hời {price}." if price else "")
    )

    sys_prompt = (
        "Bạn là Đạo diễn & Biên kịch Video Affiliate TikTok Shop / Shopee triệu view hàng đầu Việt Nam năm 2026. "
        "QUY TẮC SỐNG CÒN (BẮT BUỘC TUÂN THỦ 100%):\n"
        "1. BỎ QUA HOÀN TOÀN mọi cuộc trò chuyện cũ, bộ nhớ cũ hoặc các sản phẩm trước đó. CHỈ phân tích DUY NHẤT sản phẩm trong Ảnh đính kèm + thông tin bên dưới.\n"
        "2. Nhìn thật kỹ Ảnh sản phẩm đính kèm để xác định chính xác đây là món đồ gì, màu sắc, kiểu dáng, chất liệu, chi tiết nổi bật và đối tượng sử dụng.\n"
        "3. Lời thoại tiếng Việt (`dialogue_vi`) của TỪNG CẢNH PHẢI ĐƯỢC ĐO NI ĐÓNG GIÀY RIÊNG CHO ĐÚNG SẢN PHẨM NÀY (gọi đúng tên sản phẩm, tả đúng đặc điểm thiết kế/chất liệu/công dụng thực tế nhìn thấy trong ảnh & mô tả — TUYỆT ĐỐI CẤM dùng văn mẫu chung chung!).\n"
        f"4. TỆP KHÁCH HÀNG & XƯNG HÔ: {aud_meta['label']} — {aud_meta['guide']}\n"
        "5. CHỐNG VI PHẠM CHÍNH SÁCH TIKTOK SHOP 2026: TUYỆT ĐỐI CẤM dùng từ y khoa tuyệt đối ('đặc trị', 'chữa khỏi', 'trị dứt điểm'), từ phóng đại ('cam kết 100%', 'rẻ nhất TikTok', 'số 1 Việt Nam', 'trắng tức thì'), từ hàng nhái ('auth', 'rep 1:1', 'fake') hoặc rủ mua ngoài sàn ('Zalo', 'chuyển khoản').\n"
        "6. ĐỒNG BỘ GÓC MÁY KHỚP LỜI THOẠI (`visual_action` bằng tiếng Anh): Cảnh 1 = Hook reveal bắt mắt; Cảnh 2 = Macro zoom cận chất liệu/chi tiết vừa nhắc trong thoại; Cảnh 3 = Trải nghiệm/phối đồ/vận hành thực tế (+ lồng khéo Lượt bán/Đánh giá khách thật nếu có); Cảnh cuối = Toàn cảnh đẹp + cử chỉ hướng xuống giỏ hàng góc trái.\n"
        "7. TẠO KÈM 3 BIẾN THỂ CÂU MỒI A/B/C (`hook_variants`): Phương án A (Trực diện điểm ăn tiền), Phương án B (Cảnh báo ngược / Nỗi đau kích thích tò mò), Phương án C (Trả lời bình luận khách hỏi / Bằng chứng lượt bán).\n"
        "8. Hãy trả về DUY NHẤT 1 JSON object hợp lệ theo đúng cấu trúc:\n"
        '{"detected_product_name": "Tên tiếng Việt chuẩn xác, ngắn gọn, hấp dẫn của sản phẩm nhìn thấy trong ảnh", '
        '"hook_banner": "Tiêu đề Hook ngắn <= 42 ký tự đánh trúng điểm ăn tiền", '
        '"hook_variants": ['
        '{"id": "A", "tag": "🎯 Hook A · Điểm ăn tiền", "hook_banner": "Tiêu đề <= 40 ký tự", "scene1_dialogue": "Câu mở đầu Cảnh 1 (~24-30 chữ) phương án A"}, '
        '{"id": "B", "tag": "🛑 Hook B · Cảnh báo ngược", "hook_banner": "Tiêu đề <= 40 ký tự", "scene1_dialogue": "Câu mở đầu Cảnh 1 (~24-30 chữ) phương án B"}, '
        '{"id": "C", "tag": "💬 Hook C · Trả lời khách", "hook_banner": "Tiêu đề <= 40 ký tự", "scene1_dialogue": "Câu mở đầu Cảnh 1 (~24-30 chữ) phương án C"}'
        '], '
        '"scenes": [{"scene_no": 1, "dialogue_vi": "Câu thoại tiếng Việt tự nhiên ~22-30 chữ đọc vừa khít 9-10 giây", '
        '"visual_action": "Detailed English camera & action prompt matching this exact scene dialogue without any text overlay", "image_index": 0}], '
        '"caption": "Caption bán hàng cuốn hút chuẩn chính sách TikTok Shop", "hashtags": ["#review", "#tiktokshop"]}.\n'
        f"9. Chia đúng {scene_count} cảnh (tỉ lệ {ratio}). Công thức kịch bản: {f_meta['label']} ({f_meta['guide']}). Văn phong vùng miền: {acc_vi}.\n"
        f"10. Sản phẩm có {num_imgs} ảnh góc chụp (image_index từ 0 đến {num_imgs - 1}): hãy gán image_index khớp góc ảnh phù hợp từng cảnh. "
        "TUYỆT ĐỐI KHÔNG chèn tiếng Trung Quốc hay ký tự lạ vào bất kỳ trường nào."
    )
    user_prompt = (
        f"Tên sản phẩm hiện có: {title if not title_is_junk else '(Chưa có tên chuẩn - BẮT BUỘC nhìn Ảnh đính kèm để đặt lại detected_product_name chính xác!)'}\n"
        f"Giá tham khảo: {price}\n"
        f"Bằng chứng xã hội (Lượt bán / Sao / Đánh giá thật của khách): {social_proof_summary or '(Chưa có số liệu lượt bán - tập trung vào chất lượng thực tế trên ảnh)'}\n"
        f"Mô tả chi tiết sản phẩm: {desc or '(Hãy quan sát trực tiếp kiểu dáng, màu sắc, chất liệu và chi tiết trên Ảnh đính kèm)'}\n"
        f"Lưu ý riêng của chủ kênh: {note}\n"
        f"Quy tắc giá: {price_rule}\n"
    )

    try:
        import hhd_pro_upgrades

        raw_ai = hhd_pro_upgrades.call_ai_any(
            sys_prompt,
            user_prompt,
            json_mode=True,
            image_paths=vision_paths or None,
        )
        first_img_sig = str(sel_imgs[0]) if sel_imgs else ""
        m_json = re.search(r"\{.*\}", raw_ai, flags=re.S)
        parsed = json.loads(m_json.group(0) if m_json else raw_ai)
        detected_name = str(parsed.get("detected_product_name") or "").strip()
        ai_scenes = parsed.get("scenes") or []
        first_dlg_low = str((ai_scenes[0] if ai_scenes and isinstance(ai_scenes, list) else {}).get("dialogue_vi") or "").lower()
        if any(
            bad_tok in (detected_name.lower() + " " + first_dlg_low)
            for bad_tok in ("chưa xác định", "không có ảnh", "chưa thấy ảnh", "no image", "cannot see")
        ):
            raise RuntimeError("AI Vision chưa nhận được ảnh đính kèm, từ chối kịch bản lỗi.")

        effective_title = title if (title and not title_is_junk) else (detected_name if not _is_junk_product_title(detected_name) else "Sản phẩm hot")
        voice_match = infer_audience_and_recommended_voice(effective_title, desc, formula, target_audience)
        all_policy_fixes: List[str] = []

        if isinstance(ai_scenes, list) and len(ai_scenes) >= 1:
            norm_scenes: List[Dict[str, Any]] = []
            for idx_s, sc in enumerate(ai_scenes[:scene_count]):
                dlg = str(sc.get("dialogue_vi") or "").strip()
                if policy_safe:
                    dlg, fixes_s = sanitize_tiktok_shop_policy_vi(dlg)
                    for fx in fixes_s:
                        if fx not in all_policy_fixes:
                            all_policy_fixes.append(fx)
                vis = str(sc.get("visual_action") or sc.get("muse_prompt") or "").strip()
                try:
                    im_idx = int(sc.get("image_index", idx_s % num_imgs))
                except Exception:
                    im_idx = idx_s % num_imgs
                if im_idx < -1 or im_idx >= num_imgs:
                    im_idx = idx_s % num_imgs
                norm_scenes.append({
                    "scene_no": idx_s + 1,
                    "dialogue_vi": dlg,
                    "visual_action": vis,
                    "image_index": im_idx,
                })
            if len(norm_scenes) < scene_count:
                _, fb_sc = _build_formula_fallback_scenes(effective_title, formula, scene_count, num_imgs, desc=desc)
                for extra_i in range(len(norm_scenes), scene_count):
                    norm_scenes.append(fb_sc[extra_i])

            hook_b = str(parsed.get("hook_banner") or effective_title[:45]).strip()
            cap_out = str(parsed.get("caption") or f"Trải nghiệm thực tế {effective_title} đang cực hot trên giỏ hàng!")
            if policy_safe:
                hook_b, fixes_h = sanitize_tiktok_shop_policy_vi(hook_b)
                cap_out, fixes_c = sanitize_tiktok_shop_policy_vi(cap_out)
                for fx in (fixes_h + fixes_c):
                    if fx not in all_policy_fixes:
                        all_policy_fixes.append(fx)

            raw_variants = parsed.get("hook_variants")
            norm_variants: List[Dict[str, str]] = []
            if isinstance(raw_variants, list) and len(raw_variants) >= 2:
                default_tags = ["🎯 Hook A · Điểm ăn tiền", "🛑 Hook B · Cảnh báo ngược", "💬 Hook C · Trả lời khách"]
                for v_i, rv_obj in enumerate(raw_variants[:3]):
                    if not isinstance(rv_obj, dict):
                        continue
                    vh = str(rv_obj.get("hook_banner") or hook_b).strip()
                    vd = str(rv_obj.get("scene1_dialogue") or norm_scenes[0]["dialogue_vi"]).strip()
                    if policy_safe:
                        vh, _ = sanitize_tiktok_shop_policy_vi(vh)
                        vd, _ = sanitize_tiktok_shop_policy_vi(vd)
                    norm_variants.append({
                        "id": chr(65 + v_i),
                        "tag": str(rv_obj.get("tag") or default_tags[min(v_i, 2)]),
                        "hook_banner": vh[:48],
                        "scene1_dialogue": vd,
                    })
            if len(norm_variants) < 2:
                norm_variants = _build_hook_variants_fallback(effective_title, norm_scenes[0]["dialogue_vi"], sold_str)

            return {
                "formula": formula,
                "target_audience": target_audience,
                "effective_audience": voice_match["effective_audience"],
                "recommended_tts_voice": voice_match["recommended_tts_voice"],
                "recommended_voice_label": voice_match["recommended_voice_label"],
                "gender_vibe": voice_match["gender_vibe"],
                "detected_product_name": effective_title,
                "hook_banner": hook_b,
                "hook_variants": norm_variants,
                "scenes": norm_scenes,
                "caption": cap_out,
                "hashtags": parsed.get("hashtags") or ["#review", "#tiktokshop", "#shopeehaul", "#xuhuong"],
                "policy_safe": bool(policy_safe),
                "policy_fixes_count": len(all_policy_fixes),
                "policy_fixes": all_policy_fixes,
                "_source_sig": _compute_plan_source_sig(effective_title, formula, scene_count, accent, first_img_sig, target_audience),
            }
    except Exception:
        pass

    first_img_fb = str(sel_imgs[0]) if sel_imgs else ""
    fallback_title = title if (title and not title_is_junk) else "Mẫu sản phẩm đang hot"
    fb_voice_match = infer_audience_and_recommended_voice(fallback_title, desc, formula, target_audience)
    fb_hook, fb_scenes = _build_formula_fallback_scenes(fallback_title, formula, scene_count, num_imgs, desc=desc)
    fb_variants = _build_hook_variants_fallback(fallback_title, fb_scenes[0]["dialogue_vi"], sold_str)
    return {
        "formula": formula,
        "target_audience": target_audience,
        "effective_audience": fb_voice_match["effective_audience"],
        "recommended_tts_voice": fb_voice_match["recommended_tts_voice"],
        "recommended_voice_label": fb_voice_match["recommended_voice_label"],
        "gender_vibe": fb_voice_match["gender_vibe"],
        "detected_product_name": fallback_title,
        "hook_banner": fb_hook,
        "hook_variants": fb_variants,
        "scenes": fb_scenes,
        "caption": f"Review chân thực {fallback_title} — Hàng đẹp chuẩn hình, bấm ngay giỏ hàng góc trái kẻo lỡ ưu đãi nha!",
        "hashtags": ["#reviewchat", "#tiktokshopvn", "#shopeehaul", "#xuhuong"],
        "policy_safe": bool(policy_safe),
        "policy_fixes_count": 0,
        "policy_fixes": [],
        "_source_sig": _compute_plan_source_sig(fallback_title, formula, scene_count, accent, first_img_fb, target_audience),
    }


def _run_scrape_safe_from_any_thread(url: str) -> Dict[str, Any]:
    try:
        asyncio.get_running_loop()
        in_loop = True
    except RuntimeError:
        in_loop = False
    if in_loop:
        return _sync_pool.submit(scrape_single_product_url, url, False, 5173).result(timeout=30)
    return scrape_single_product_url(url, auto_open_tab=False)


def install_aff_service_multiplatform_patch() -> None:
    try:
        from backend import aff_service

        if getattr(aff_service, "_hhd_multiplatform_patched", False):
            return

        orig_check = aff_service.check_shopee_link

        def _patched_check_link(raw_text: str):
            txt = (raw_text or "").strip()
            m_url = re.search(r"https?://[^\s\"'<>]+", txt)
            if m_url:
                u = m_url.group(0)
                plat = detect_shop_platform(u)
                if plat in ("tiktok", "shopee"):
                    data = _run_scrape_safe_from_any_thread(u)
                    return {
                        "ok": True,
                        "is_shopee": True,
                        "platform": plat,
                        "url": data["final_url"],
                        "title": data["title"],
                        "price": data["price"],
                        "description": data["description"],
                        "images": data["images"],
                        "needs_verify": data["needs_verify"],
                        "message": data["verify_message"]
                        or f"Đã đọc thành công sản phẩm từ {plat.upper()} ({len(data['images'])} ảnh)!",
                    }
            return orig_check(raw_text)

        def _patched_try_fetch(url: str):
            data = _run_scrape_safe_from_any_thread(url)
            return {
                "title": data["title"],
                "price": data["price"],
                "description": data["description"],
                "url": data["final_url"],
                "images": data["images"],
            }

        aff_service.check_shopee_link = _patched_check_link
        aff_service.try_fetch_shopee_url_info = _patched_try_fetch
        aff_service._hhd_multiplatform_patched = True
    except Exception:
        pass


_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Private-Network": "true",
}


def register_shop_crawler_routes(app: FastAPI) -> None:
    from backend import database, aff_service
    from hhd_core.aff_music_merger import register_aff_bgm_routes, register_aff_batch_bgm_job
    from hhd_core.tiktok_publisher import register_tiktok_publisher_routes

    ensure_chrome_extension_files()
    install_aff_service_multiplatform_patch()
    register_aff_bgm_routes(app)
    register_tiktok_publisher_routes(app)

    @app.options("/api/hhd/shop/ext-heartbeat")
    @app.options("/api/hhd/shop/browser-push")
    async def api_shop_cors_options():
        return Response(status_code=204, headers=_CORS_HEADERS)

    @app.post("/api/hhd/shop/ext-heartbeat")
    async def api_shop_ext_heartbeat(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        with _live_lock:
            _ext_state["last_heartbeat"] = time.time()
            _ext_state["ext_version"] = str(body.get("version") or "4.0.4")
            scan_now = bool(_ext_state.pop("request_scan_open_tabs", False))
        return JSONResponse(
            {"ok": True, "app": "HHD Muse AI Studio Pro", "scan_open_tabs": scan_now},
            headers=_CORS_HEADERS,
        )

    @app.post("/api/hhd/shop/request-scan-open-tabs")
    async def api_shop_request_scan_open_tabs():
        with _live_lock:
            _ext_state["expecting_until"] = time.time() + 90.0
            _ext_state["request_scan_open_tabs"] = True
            ext_alive = (time.time() - float(_ext_state.get("last_heartbeat") or 0)) < 65.0
        return {
            "ok": True,
            "ext_connected": ext_alive,
            "message": (
                "⚡ Đã phát lệnh quét toàn bộ Tab Shopee & TikTok đang mở trên Chrome!"
                if ext_alive
                else "Chưa phát hiện Tiện ích Chrome kết nối — Hãy gắn Tiện ích 1 lần (nút 🧩 cột trái) để hút tự động!"
            ),
        }

    @app.post("/api/hhd/shop/browser-push")
    async def api_shop_browser_push(request: Request):
        """Nhận trực tiếp Ảnh gốc Full-HD + Giá + Mô tả từ tab trình duyệt đang mở của người dùng (Tiện ích Chrome hoặc Bookmarklet)."""
        body = await request.json()
        manual = bool(body.get("manual", False))
        prod = body.get("product") if isinstance(body.get("product"), dict) else body
        raw_url = str(prod.get("url") or prod.get("final_url") or prod.get("input_url") or "").strip()
        pkey = str(prod.get("product_key") or extract_product_key(raw_url)).strip()
        card_id = str(prod.get("target_card_id") or "").strip()

        with _live_lock:
            _ext_state["last_heartbeat"] = time.time()
            expected_cid = _ext_state["expected_keys"].get(pkey, "")
            if not card_id and expected_cid:
                card_id = expected_cid
            if not card_id and not manual and _ext_state["pending_card_ids"]:
                card_id = _ext_state["pending_card_ids"].pop(0)

            is_expected = bool(
                manual
                or card_id
                or (pkey and pkey in _ext_state["expected_keys"])
                or (time.time() <= float(_ext_state.get("expecting_until") or 0))
            )
            auto_close = bool(_ext_state.get("auto_close_tabs", False))

        if not is_expected:
            return JSONResponse({"ok": True, "accepted": False}, headers=_CORS_HEADERS)

        clean_imgs: List[str] = []
        for im in prod.get("images") or []:
            cu = _upgrade_shop_img(str(im))
            if cu and not _is_junk_image(cu) and cu not in clean_imgs:
                clean_imgs.append(cu)

        if not clean_imgs and not manual:
            return JSONResponse({"ok": True, "accepted": False}, headers=_CORS_HEADERS)

        title_clean = str(prod.get("title") or _clean_shopee_slug_title(raw_url) or "Sản phẩm từ trình duyệt").strip()
        desc_clean = str(prod.get("description") or "").strip()
        price_clean = str(prod.get("price") or "").strip()
        cross_flag = is_crossborder_product({
            "title": title_clean,
            "description": desc_clean,
            "url": raw_url,
            "price": price_clean,
        })

        sold_clean = str(prod.get("sold") or "").strip()[:40]
        rating_clean = str(prod.get("rating") or "").strip()[:10]
        reviews_clean = [str(r).strip()[:240] for r in (prod.get("reviews") or []) if str(r).strip()][:4]

        item_obj = {
            "id": card_id or f"sp_{uuid.uuid4().hex[:8]}",
            "target_card_id": card_id,
            "product_key": pkey,
            "platform": detect_shop_platform(raw_url),
            "input_url": raw_url.split("#")[0],
            "final_url": raw_url.split("#")[0],
            "title": title_clean,
            "price": price_clean,
            "description": desc_clean,
            "sold": sold_clean,
            "rating": rating_clean,
            "reviews": reviews_clean,
            "images": clean_imgs[:15],
            "selected_images": clean_imgs[: min(5, len(clean_imgs))],
            "is_crossborder": cross_flag,
            "clean_crossborder": cross_flag,
            "aff_link": "",
            "needs_verify": False,
            "verify_message": "",
        }
        _push_live_captured_item(item_obj)
        with _live_lock:
            if pkey in _ext_state["expected_keys"]:
                _ext_state["expected_keys"].pop(pkey, None)

        return JSONResponse(
            {
                "ok": True,
                "accepted": True,
                "images_count": len(clean_imgs),
                "auto_close_tab": auto_close,
            },
            headers=_CORS_HEADERS,
        )

    @app.get("/api/hhd/shop/session-status")
    async def api_shop_session_status():
        ext_dir = ensure_chrome_extension_files()
        running_browser = await asyncio.to_thread(_find_running_browser_exe)
        with _live_lock:
            ext_alive = (time.time() - float(_ext_state.get("last_heartbeat") or 0)) < 65.0
            auto_close = bool(_ext_state.get("auto_close_tabs", False))
        return {
            "ok": True,
            "ext_connected": ext_alive,
            "ext_dir": str(ext_dir),
            "running_browser": os.path.basename(running_browser) if running_browser else "Trình duyệt mặc định",
            "auto_close_tabs": auto_close,
        }

    @app.post("/api/hhd/shop/settings")
    async def api_shop_settings(request: Request):
        body = await request.json()
        with _live_lock:
            if "auto_close_tabs" in body:
                _ext_state["auto_close_tabs"] = bool(body["auto_close_tabs"])
        return {"ok": True, "auto_close_tabs": _ext_state["auto_close_tabs"]}

    @app.post("/api/hhd/shop/open-ext-folder")
    async def api_shop_open_ext_folder():
        ext_dir = ensure_chrome_extension_files()
        try:
            subprocess.Popen(["explorer.exe", str(ext_dir)])
        except Exception:
            pass
        return {
            "ok": True,
            "ext_dir": str(ext_dir),
            "message": f"Đã mở thư mục Tiện ích Chrome ({ext_dir}) & sao chép sẵn đường dẫn!",
        }

    @app.get("/api/hhd/shop/live-captured")
    async def api_shop_live_captured():
        with _live_lock:
            if not _live_captured_items:
                return {"ok": True, "items": []}
            pulled = list(_live_captured_items)
            _live_captured_items.clear()
        return {"ok": True, "items": pulled}

    @app.post("/api/hhd/shop/open-browser")
    async def api_shop_open_browser(request: Request):
        """Mở thẳng URL thành Tab mới trên trình duyệt Chrome / Edge / Cốc Cốc ĐANG MỞ SẴN của người dùng."""
        body = await request.json()
        plat = str(body.get("platform") or "shopee").lower().strip()
        url = str(body.get("url") or "").strip()
        card_id = str(body.get("card_id") or "").strip()
        if not url:
            url = "https://shopee.vn/" if plat != "tiktok" else "https://www.tiktok.com/"
        app_port = request.url.port or 5173
        await asyncio.to_thread(open_url_in_existing_user_browser, url, app_port, card_id)
        return {
            "ok": True,
            "platform": plat,
            "message": "🌐 Đã mở Tab mới ngay trên trình duyệt đang mở sẵn của anh (dùng thẳng tài khoản Shopee/TikTok đã đăng nhập)!",
        }

    @app.post("/api/hhd/shop/scrape")
    async def api_shop_scrape(request: Request):
        body = await request.json()
        raw_urls = body.get("urls") or []
        auto_open = bool(body.get("auto_open_browser", True))
        with _live_lock:
            if "auto_close_tabs" in body:
                _ext_state["auto_close_tabs"] = bool(body["auto_close_tabs"])

        if isinstance(raw_urls, str):
            raw_urls = [x.strip() for x in raw_urls.splitlines() if x.strip()]
        urls: List[str] = []
        for line in raw_urls[:10]:
            m = re.search(r"https?://[^\s\"'<>]+", str(line))
            if m:
                urls.append(m.group(0))
        if not urls:
            raise HTTPException(status_code=400, detail="Vui lòng dán ít nhất 1 đường link sản phẩm hợp lệ (https://...).")

        app_port = request.url.port or 5173

        def _scrape_batch_worker() -> List[Dict[str, Any]]:
            out_list: List[Dict[str, Any]] = []
            for idx_u, u in enumerate(urls):
                try:
                    if idx_u > 0 and auto_open:
                        time.sleep(0.35)
                    out_list.append(scrape_single_product_url(u, auto_open_tab=auto_open, app_port=app_port))
                except Exception as exc:
                    out_list.append({
                        "id": f"sp_{uuid.uuid4().hex[:8]}",
                        "product_key": extract_product_key(u),
                        "platform": detect_shop_platform(u),
                        "input_url": u,
                        "final_url": u,
                        "title": "Không đọc được link này",
                        "price": "",
                        "description": "",
                        "images": [],
                        "selected_images": [],
                        "needs_verify": True,
                        "verify_message": str(exc),
                    })
            return out_list

        items = await asyncio.to_thread(_scrape_batch_worker)
        return {"ok": True, "items": items}

    @app.get("/api/hhd/shop/proxy-img")
    async def api_shop_proxy_img(u: str = ""):
        if not u:
            raise HTTPException(status_code=400, detail="Thiếu URL ảnh.")
        try:
            data, ctype = await asyncio.to_thread(download_image_bytes, u)
            return Response(content=data, media_type=ctype, headers={"Cache-Control": "public, max-age=86400"})
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/hhd/shop/push-to-aff-studio")
    async def api_shop_push_to_aff_studio(request: Request):
        body = await request.json()
        products = body.get("products") or []
        auto_start = bool(body.get("auto_start", False))
        if not products:
            raise HTTPException(status_code=400, detail="Chưa có sản phẩm nào để chuyển sang Xưởng A→Z.")

        def _push_worker() -> List[str]:
            created_ids: List[str] = []
            for prod in products:
                title = str(prod.get("title") or "Sản phẩm Affiliate").strip()
                price = str(prod.get("price") or "").strip()
                desc = str(prod.get("description") or "").strip()
                note = str(prod.get("note") or "").strip()
                url = str(prod.get("final_url") or prod.get("input_url") or "").strip()
                sel_imgs = (prod.get("selected_images") or prod.get("images") or [])[:5]

                proj = aff_service.create_aff_project({"name": title[:80]})
                aid = proj["id"]
                downloaded_local_paths: List[str] = []
                for im_src in sel_imgs:
                    try:
                        fname = _save_url_or_b64_to_refs(str(im_src), database.REFS_DIR)
                        if fname:
                            downloaded_local_paths.append(str(database.REFS_DIR / fname))
                    except Exception:
                        pass

                saved_photos = (
                    aff_service._save_product_photos(aid, downloaded_local_paths, [])
                    if downloaded_local_paths
                    else []
                )
                aff_service.update_aff_project_fields(
                    aid,
                    name=title[:80],
                    product_json=json.dumps(
                        {
                            "title": title,
                            "price": price,
                            "description": (desc + ("\nLưu ý: " + note if note else "")).strip(),
                            "url": url,
                            "shop": str(prod.get("platform") or "").upper(),
                            "sold": "",
                            "rating": "",
                            "highlights": [],
                        },
                        ensure_ascii=False,
                    ),
                    photos_json=json.dumps(saved_photos, ensure_ascii=False),
                )
                created_ids.append(aid)

            if auto_start and created_ids:
                try:
                    aff_service.aff_queue_action("start")
                except Exception:
                    pass
            return created_ids

        created_ids = await asyncio.to_thread(_push_worker)
        return {"ok": True, "created_count": len(created_ids), "project_ids": created_ids}

    @app.post("/api/hhd/shop/preview-plan")
    async def api_shop_preview_plan(request: Request):
        """[Ưu tiên 2 + 6 Đề xuất Pro] 1-Click lên Kịch bản 12 công thức, 3 Hook A/B/C, Lọc từ cấm & Gán góc ảnh."""
        body = await request.json()
        prod = body.get("product") if isinstance(body.get("product"), dict) else {}
        if not prod:
            raise HTTPException(status_code=400, detail="Thiếu dữ liệu sản phẩm để lên kịch bản.")
        formula = str(body.get("formula") or "review").strip()
        host_mode = str(body.get("host_mode") or "pov").strip()
        accent = str(body.get("accent") or "south").strip()
        target_audience = str(body.get("target_audience") or "auto").strip()
        policy_safe = bool(body.get("policy_safe", True))
        scene_count = max(2, min(8, int(body.get("scene_count") or 4)))
        no_price = bool(body.get("no_price", True))
        ratio = "16:9" if body.get("ratio") == "16:9" else "9:16"

        plan = await asyncio.to_thread(
            _generate_affiliate_muse_plan,
            prod,
            formula,
            host_mode,
            accent,
            scene_count,
            no_price,
            ratio,
            None,
            target_audience,
            policy_safe,
        )
        return {
            "ok": True,
            "plan": plan,
            "is_crossborder": is_crossborder_product(prod),
        }

    @app.post("/api/hhd/shop/batch-muse-create")
    async def api_shop_batch_muse_create(request: Request):
        from backend import server
        from hhd_core.aff_music_merger import generate_affiliate_thumbnail_jpg

        body = await request.json()
        products = body.get("products") or []
        if not products:
            raise HTTPException(status_code=400, detail="Danh sách sản phẩm trống.")

        formula = str(body.get("formula") or "review").strip()
        host_mode = str(body.get("host_mode") or "pov").strip()
        kol_info = body.get("kol_ref") if isinstance(body.get("kol_ref"), dict) else {}
        accent = str(body.get("accent") or "south").strip()
        target_audience = str(body.get("target_audience") or "auto").strip()
        policy_safe = bool(body.get("policy_safe", True))
        auto_voice_match = bool(body.get("auto_voice_match", True))
        voice_mode = str(body.get("voice_mode") or "muse_native").strip()
        tts_voice = str(body.get("tts_voice") or "edge:vi-VN-HoaiMyNeural").strip()
        tts_speed = max(0.75, min(1.45, float(body.get("tts_speed") or 1.04)))
        scene_count = max(2, min(8, int(body.get("scene_count") or 4)))
        no_price = bool(body.get("no_price", True))
        ratio = "16:9" if body.get("ratio") == "16:9" else "9:16"
        chain_mode = bool(body.get("chain_mode", False))
        global_clean_cb = bool(body.get("clean_crossborder", True))

        bgm_id = str(body.get("bgm_id") or "preset_upbeat_pop").strip()
        bgm_volume = max(0.02, min(0.80, float(body.get("bgm_volume") or 0.18)))
        auto_ducking = bool(body.get("auto_ducking", True))
        burn_subs = bool(body.get("burn_subs", True))
        sub_preset = str(body.get("sub_preset") or "tiktok_gold").strip()
        cart_cta_enabled = bool(body.get("cart_cta_enabled", True))
        cta_banner = str(body.get("cta_banner") or "🛒 Bấm ngay Giỏ Hàng góc trái săn ưu đãi hôm nay!").strip()
        auto_merge = bool(body.get("auto_merge", True))

        def _batch_muse_worker() -> Tuple[int, List[Dict[str, Any]]]:
            results = []
            total_tasks = 0

            # [Ưu tiên 1] Nạp Ảnh Mẫu KOL / Nhân Vật nếu người dùng chọn chế độ Có người Review
            kol_ref_fname: Optional[str] = None
            kol_desc_txt = ""
            if host_mode == "koc" and kol_info:
                kol_src = str(kol_info.get("src") or kol_info.get("ref") or "").strip()
                if kol_src:
                    try:
                        kol_ref_fname = _save_url_or_b64_to_refs(kol_src, database.REFS_DIR, clean_border=False)
                    except Exception:
                        kol_ref_fname = None
                kol_name = str(kol_info.get("name") or "").strip()
                kol_cloth = str(kol_info.get("clothing") or "").strip()
                kol_desc_txt = ", ".join(x for x in (kol_name, kol_cloth) if x)

            for idx_p, prod in enumerate(products, start=1):
                raw_title = str(prod.get("title") or "").strip()
                title_was_junk = _is_junk_product_title(raw_title)
                if title_was_junk:
                    slug_fb = _clean_shopee_slug_title(str(prod.get("final_url") or prod.get("input_url") or ""))
                    title = slug_fb or ""
                    title_was_junk = _is_junk_product_title(title)
                    prod = dict(prod, title=title)
                else:
                    title = raw_title

                # [Ưu tiên 5] Xác định chế độ Làm sạch viền Sale & Cấm chữ Trung Quốc cho hàng Xuyên biên giới
                item_is_cb = bool(prod.get("is_crossborder") or is_crossborder_product(prod))
                item_clean_border = bool(
                    prod.get("clean_crossborder")
                    if "clean_crossborder" in prod
                    else (global_clean_cb and item_is_cb)
                )
                if not global_clean_cb and not prod.get("force_clean_border"):
                    item_clean_border = False
                apply_anti_cn_lock = bool(global_clean_cb or item_clean_border or item_is_cb)

                sel_imgs = (prod.get("selected_images") or prod.get("images") or [])[:5]
                prod_ref_files: List[str] = []
                for src in sel_imgs:
                    try:
                        rf = _save_url_or_b64_to_refs(str(src), database.REFS_DIR, clean_border=item_clean_border)
                        if rf and rf not in prod_ref_files:
                            prod_ref_files.append(rf)
                    except Exception:
                        pass

                prod_vision_paths = [database.REFS_DIR / fn for fn in prod_ref_files[:3] if (database.REFS_DIR / fn).is_file()]

                # [Ưu tiên 2] Chỉ dùng lại kịch bản cũ nếu đúng cùng sản phẩm/công thức HOẶC người dùng đã chủ động gõ sửa tay (_user_edited)
                pre_plan = prod.get("plan") if isinstance(prod.get("plan"), dict) else None
                cur_sig = _compute_plan_source_sig(
                    title, formula, scene_count, accent, str(sel_imgs[0]) if sel_imgs else "", target_audience
                )
                can_reuse_pre_plan = bool(
                    pre_plan
                    and isinstance(pre_plan.get("scenes"), list)
                    and len(pre_plan["scenes"]) >= 1
                    and (pre_plan.get("_user_edited") or (pre_plan.get("_source_sig") and pre_plan.get("_source_sig") == cur_sig))
                )
                if can_reuse_pre_plan:
                    plan = pre_plan  # type: ignore[assignment]
                else:
                    plan = _generate_affiliate_muse_plan(
                        prod,
                        formula=formula,
                        host_mode=host_mode,
                        accent=accent,
                        scene_count=scene_count,
                        no_price=no_price,
                        ratio=ratio,
                        image_paths=prod_vision_paths,
                        target_audience=target_audience,
                        policy_safe=policy_safe,
                    )

                # Nếu người dùng chỉnh sửa tay câu thoại nhưng vẫn bật Lọc từ cấm TikTok Shop -> bảo vệ an toàn 100%
                plan_scenes = []
                for sc_raw in list(plan.get("scenes") or []):
                    sc_copy = dict(sc_raw)
                    if policy_safe and sc_copy.get("dialogue_vi"):
                        sc_copy["dialogue_vi"], _ = sanitize_tiktok_shop_policy_vi(str(sc_copy["dialogue_vi"]))
                    plan_scenes.append(sc_copy)

                # Nếu tên cũ bị rỗng hoặc dính slogan rác ("TikTok - Make Your Day"), tự lấy tên sản phẩm thật do AI Vision đọc từ ảnh!
                det_name = str(plan.get("detected_product_name") or "").strip()
                if title_was_junk and det_name and not _is_junk_product_title(det_name):
                    title = det_name
                elif not title or title_was_junk:
                    title = f"Sản phẩm Affiliate {idx_p}"

                hook_banner = str(plan.get("hook_banner") or title[:48]).strip()
                if policy_safe:
                    hook_banner, _ = sanitize_tiktok_shop_policy_vi(hook_banner)
                hashtags = plan.get("hashtags") or ["#review", "#tiktokshop", "#shopeehaul", "#xuhuong"]
                raw_cap = str(plan.get("caption") or f"Trải nghiệm thực tế {title}!").strip()
                if policy_safe:
                    raw_cap, _ = sanitize_tiktok_shop_policy_vi(raw_cap)

                # [Đề xuất 4] Tự động khớp Giọng Nam / Nữ theo sản phẩm khi bật Tự khớp giọng & người dùng đang để giọng mặc định
                item_tts_voice = str(prod.get("tts_voice_override") or "").strip() or tts_voice
                if (
                    auto_voice_match
                    and not prod.get("tts_voice_override")
                    and tts_voice == "edge:vi-VN-HoaiMyNeural"
                    and plan.get("recommended_tts_voice")
                    and plan.get("gender_vibe") == "male"
                ):
                    item_tts_voice = str(plan["recommended_tts_voice"])
                caption_full = raw_cap if "#" in raw_cap else (raw_cap + "\n\n" + " ".join(hashtags))
                aff_link = str(prod.get("aff_link") or "").strip()

                prompts_and_refs: List[Tuple[str, List[str], str]] = []
                for s_idx, sc_obj in enumerate(plan_scenes, start=1):
                    dlg_vi = str(sc_obj.get("dialogue_vi") or "").strip()
                    pr_txt = _compose_muse_scene_prompt(
                        title=title,
                        scene_obj=sc_obj,
                        scene_no=s_idx,
                        scene_count=len(plan_scenes),
                        host_mode=host_mode,
                        has_kol_ref=bool(kol_ref_fname),
                        kol_desc=kol_desc_txt,
                        accent=accent,
                        voice_mode=voice_mode,
                        ratio=ratio,
                        clean_crossborder=apply_anti_cn_lock,
                    )
                    # Gán chính xác ảnh góc chụp đã chỉ định cho cảnh này (thay vì ném chung cả 5 ảnh gây rối AI)
                    try:
                        assigned_idx = int(sc_obj.get("image_index", -1))
                    except Exception:
                        assigned_idx = -1
                    if 0 <= assigned_idx < len(prod_ref_files):
                        scene_prod_refs = [prod_ref_files[assigned_idx]]
                    else:
                        scene_prod_refs = list(prod_ref_files)

                    scene_refs: List[str] = []
                    if host_mode == "koc" and kol_ref_fname:
                        scene_refs.append(kol_ref_fname)
                    for rfn in scene_prod_refs:
                        if rfn not in scene_refs:
                            scene_refs.append(rfn)
                    prompts_and_refs.append((pr_txt, scene_refs, dlg_vi))

                # [Ưu tiên 6] Khởi tạo Gói Đăng Kênh chuẩn (1 Sản phẩm = 1 Folder gọn gàng 3 File)
                safe_slug = re.sub(r'[\\/:*?"<>|]+', "_", title)[:55].strip("._ ") or "SP_Aff"
                batch_id = f"batch_{uuid.uuid4().hex[:10]}"
                out_dir = database.OUTPUTS_DIR / f"AFF_{idx_p:02d}_{safe_slug}_{int(time.time()) % 100000}"
                out_dir.mkdir(parents=True, exist_ok=True)

                prod_abs_paths = [str(database.REFS_DIR / fn) for fn in prod_ref_files if (database.REFS_DIR / fn).is_file()]
                out_thumb = out_dir / "02_Anh_Bia_Thumbnail.jpg"
                thumb_path = generate_affiliate_thumbnail_jpg(
                    out_jpg=out_thumb,
                    product_img_paths=prod_abs_paths,
                    hook_title=hook_banner or title[:48],
                    cta_badge=cta_banner,
                    ratio=ratio,
                )

                cap_file = out_dir / "03_Caption_Hashtag_LinkAff.txt"
                cap_lines = [
                    f"SẢN PHẨM: {title}",
                    f"LINK SẢN PHẨM GỐC: {prod.get('final_url') or prod.get('input_url') or ''}",
                ]
                if aff_link:
                    cap_lines.append(f"LINK MUA HÀNG AFFILIATE: {aff_link}")
                cap_lines.extend([
                    "",
                    "=== CAPTION & HASHTAG ĐĂNG KÊNH (COPY DÁN NGAY) ===",
                    caption_full,
                ])
                if aff_link and aff_link not in caption_full:
                    cap_lines.append(f"\n👉 Mua chính hãng ưu đãi tại: {aff_link}")
                cap_content = "\n".join(cap_lines) + "\n"
                cap_file.write_text(cap_content, encoding="utf-8")
                (_AFF_CAPTIONS_DIR / f"{safe_slug}_{uuid.uuid4().hex[:4]}_caption.txt").write_text(
                    cap_content, encoding="utf-8"
                )

                now_iso = database.now_iso()
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        conn.execute(
                            """
                            INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                            VALUES (?, 'video', 10, ?, 3, 60, ?, ?, 0, ?)
                            """,
                            (batch_id, ratio, str(out_dir), now_iso, f"AFF · {title[:45]}"),
                        )
                        prev_id: Optional[str] = None
                        for seq_idx, (pr_text, sc_refs, _dlg) in enumerate(prompts_and_refs, start=1):
                            tid = f"task_{uuid.uuid4().hex[:10]}"
                            seq_no = server._next_task_seq(conn)
                            conn.execute(
                                """
                                INSERT INTO tasks (
                                    id, batch_id, seq, prompt, refs_json, status, account_id, attempts,
                                    created_at, updated_at, archived, scene_no, predecessor_id, continuity_offset
                                )
                                VALUES (?, ?, ?, ?, ?, 'queued', NULL, 0, ?, ?, 0, ?, ?, 0.25)
                                """,
                                (
                                    tid,
                                    batch_id,
                                    seq_no,
                                    pr_text,
                                    json.dumps(sc_refs, ensure_ascii=False),
                                    now_iso,
                                    now_iso,
                                    seq_idx if chain_mode else None,
                                    prev_id if chain_mode else None,
                                ),
                            )
                            prev_id = tid
                        conn.commit()
                        added_n = len(prompts_and_refs)
                    finally:
                        conn.close()

                register_aff_batch_bgm_job(
                    batch_id=batch_id,
                    title=title,
                    bgm_id=bgm_id,
                    bgm_volume=bgm_volume,
                    auto_ducking=auto_ducking,
                    auto_merge=auto_merge,
                    ratio=ratio,
                    output_dir=str(out_dir),
                    caption=caption_full,
                    dialogues=[d for (_, _, d) in prompts_and_refs],
                    hook_banner=hook_banner,
                    cta_banner=cta_banner,
                    voice_mode=voice_mode,
                    tts_voice=item_tts_voice,
                    tts_speed=tts_speed,
                    burn_subs=burn_subs,
                    sub_preset=sub_preset,
                    cart_cta_enabled=cart_cta_enabled,
                    product_ref_paths=prod_abs_paths,
                    aff_link=aff_link,
                )

                database.log_event(
                    f"[Affiliate Studio Pro] Đã nạp {added_n} cảnh ({formula}, Voice: {voice_mode}, Nhạc: {bgm_id}) & xuất sẵn Ảnh bìa + Caption cho '{title[:40]}'.",
                    "info",
                )
                total_tasks += added_n
                results.append({
                    "batch_id": batch_id,
                    "title": title,
                    "scenes": added_n,
                    "refs_count": len(prod_ref_files),
                    "caption": caption_full,
                    "caption_file": str(cap_file),
                    "thumbnail_file": thumb_path or "",
                    "output_dir": str(out_dir),
                })

            # Tự động bật chạy Hàng đợi Muse ngay lập tức
            try:
                from backend import muse_worker
                qm = muse_worker.queue_manager
                qm.retry_only = False
                qm._target_batch_ids = None
                qm._target_project_id = None
                if not qm.running:
                    qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                else:
                    qm.scope = "all"
            except Exception:
                pass

            return total_tasks, results

        total_tasks, results = await asyncio.to_thread(_batch_muse_worker)
        return {"ok": True, "products_count": len(results), "total_tasks": total_tasks, "results": results}
