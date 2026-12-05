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
