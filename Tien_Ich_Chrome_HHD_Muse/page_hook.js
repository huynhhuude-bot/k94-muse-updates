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
