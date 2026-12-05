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
