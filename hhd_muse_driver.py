# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Meta Muse (muse.ai / Hatch) Browser & Video Engine Driver
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Khắc phục triệt để:
  1. Tự động nhận diện phiên đăng nhập Muse (/api/auth/check) ngay khi đăng nhập xong trên trình duyệt,
     tự lưu trạng thái 'valid' và giải phóng khóa profile (không bị treo "Đang đăng nhập Google").
  2. Tự động gỡ liên kết tài khoản cũ đã xóa (orphaned account_id) trên các task đang xếp hàng đợi.
  3. Tương thích 100% giao diện Meta Muse (Hatch / Lexical Editor) mới nhất:
     - Tự tạo Side Chat mới sạch sẽ cho từng cảnh độc lập
     - Đính kèm ảnh tham chiếu qua [data-hatch-composer-root] input[type="file"]
     - Nhập prompt chuẩn vào Lexical Editor + gửi Enter / nút Action Slot
     - Bắt chính xác cả thẻ <video>, <source> lẫn link tải https://muse.ai/files/... (.mp4/.mov/.webm/.png/.jpg/.webp)
     - Tải file ngay trong phiên trình duyệt có xác thực cookie & hỗ trợ cả blob: URL
"""

import os
import sys
import re
import time
import base64
import asyncio
import threading
import urllib.request
import socket
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

MUSE_HOME_URL = "https://muse.ai/"

SEL_COMPOSER_ROOT = "[data-hatch-composer-root]"
SEL_EDITOR = (
    '[data-hatch-composer-root] textarea, '
    '[data-lexical-editor="true"], '
    '[data-hatch-composer-root] [contenteditable="true"], '
    'textarea, [contenteditable="true"]'
)
SEL_STOP_BTN = '[data-testid="hatch-composer-stop-button"]'
SEL_ACTION_SLOT_BTN = '[data-hatch-composer-root] button[aria-label="Send"], [data-hatch-composer-action-slot] button, button[aria-label="Send"]'
SEL_FILE_INPUT = '[data-hatch-composer-root] input[type="file"], input[type="file"]'
SEL_ASSISTANT_MSG = '[data-message-item][data-message-role="assistant"]'
SEL_USER_MSG = '[data-message-item][data-message-role="user"]'
SEL_ERROR_NOTICE = '[data-testid="assistant-response-error-notice"]'


def _refresh_live_selectors() -> None:
    """Nạp nóng cấu hình CSS Selector mới nhất từ data/muse_selectors.json (nếu có)."""
    global MUSE_HOME_URL, SEL_COMPOSER_ROOT, SEL_EDITOR, SEL_STOP_BTN
    global SEL_ACTION_SLOT_BTN, SEL_FILE_INPUT, SEL_ASSISTANT_MSG, SEL_ERROR_NOTICE
    try:
        from hhd_core.muse_selectors import get_muse_selectors
        s = get_muse_selectors()
        MUSE_HOME_URL = s.get("muse_home_url") or MUSE_HOME_URL
        SEL_COMPOSER_ROOT = s.get("composer_root") or SEL_COMPOSER_ROOT
        SEL_EDITOR = s.get("editor") or SEL_EDITOR
        SEL_STOP_BTN = s.get("stop_btn") or SEL_STOP_BTN
        SEL_ACTION_SLOT_BTN = s.get("action_slot_btn") or SEL_ACTION_SLOT_BTN
        SEL_FILE_INPUT = s.get("file_input") or SEL_FILE_INPUT
        SEL_ASSISTANT_MSG = s.get("assistant_msg") or SEL_ASSISTANT_MSG
        SEL_ERROR_NOTICE = s.get("error_notice") or SEL_ERROR_NOTICE
    except Exception:
        pass


_refresh_live_selectors()

_PROXY_TZ_CACHE: Dict[str, str] = {}
_PROXY_ALIVE_CACHE: Dict[str, float] = {}


def _build_proxy_opener(pw_proxy: Dict[str, Any]):
    import urllib.parse as _up
    import urllib.request as _ur
    srv = str(pw_proxy.get("server") or "").strip()
    u = _up.urlparse(srv if "://" in srv else f"http://{srv}")
    user = pw_proxy.get("username") or u.username or ""
    pwd = pw_proxy.get("password") or u.password or ""
    host_port = f"{u.hostname}:{u.port}" if u.port else (u.hostname or "")
    scheme = u.scheme or "http"
    proxy_url = f"{scheme}://{_up.quote(user)}:{_up.quote(pwd)}@{host_port}" if user else f"{scheme}://{host_port}"
    return _ur.build_opener(_ur.ProxyHandler({"http": proxy_url, "https": proxy_url}))


def check_proxy_multi_probe(pw_proxy: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Kiểm tra Proxy đa nguồn:
      1. Thử lấy IP + Timezone từ nhiều trang (ip-api.com -> ipwho.is -> ipinfo.io).
      2. Nếu proxy chặn riêng các trang xem IP, thử kết nối thẳng tới muse.ai / google.com/generate_204
         để không báo nhầm 'không kết nối được'.
    """
    if not pw_proxy or not isinstance(pw_proxy, dict) or not str(pw_proxy.get("server") or "").strip():
        return {"ok": False, "error": "Chưa cấu hình proxy."}
    import json as _json
    srv = str(pw_proxy.get("server") or "").strip()
    try:
        _preflight_check_proxy(pw_proxy)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    if not srv.startswith("http"):
        return {"ok": True, "ip": "", "timezone": _PROXY_TZ_CACHE.get(srv, "America/New_York"), "via": "tcp_socket"}

    opener = _build_proxy_opener(pw_proxy)
    probes = [
        ("http://ip-api.com/json?fields=status,query,timezone", lambda d: (d.get("query", ""), d.get("timezone", "")) if d.get("status") == "success" else ("", "")),
        ("https://ipwho.is/", lambda d: (d.get("ip", ""), (d.get("timezone") or {}).get("id", "")) if d.get("success") is not False else ("", "")),
        ("https://ipinfo.io/json", lambda d: (d.get("ip", ""), d.get("timezone", ""))),
    ]
    for url, extractor in probes:
        try:
            with opener.open(url, timeout=4.0) as resp:
                data = _json.loads(resp.read().decode("utf-8", errors="ignore"))
            ip_val, tz_val = extractor(data if isinstance(data, dict) else {})
            if ip_val or tz_val:
                if tz_val:
                    _PROXY_TZ_CACHE[srv] = str(tz_val).strip()
                return {"ok": True, "ip": str(ip_val), "timezone": str(tz_val or "America/New_York"), "via": url}
        except Exception:
            continue

    for reach_url in ("https://muse.ai", "http://www.google.com/generate_204"):
        try:
            with opener.open(reach_url, timeout=5.0) as resp:
                if int(getattr(resp, "status", 200) or 200) < 500:
                    return {"ok": True, "ip": "", "timezone": _PROXY_TZ_CACHE.get(srv, "America/New_York"), "via": reach_url, "note": "Proxy chặn trang check IP nhưng kết nối mạng tốt"}
        except Exception:
            continue
    return {"ok": False, "error": "Proxy có mở cổng nhưng không thông ra được Internet / Muse."}


def _resolve_browser_timezone(custom_tz: str = "", pw_proxy: Optional[Dict[str, Any]] = None) -> str:
    """Ưu tiên múi giờ tùy chỉnh -> múi giờ thật của Proxy (đa nguồn) -> mặc định America/New_York."""
    tz = str(custom_tz or os.environ.get("HHD_BROWSER_TIMEZONE") or "").strip()
    if not tz:
        try:
            tz_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "browser_timezone.txt")
            if os.path.isfile(tz_file):
                tz = open(tz_file, "r", encoding="utf-8").read().strip()
        except Exception:
            tz = ""
    if not tz and pw_proxy and isinstance(pw_proxy, dict):
        srv = str(pw_proxy.get("server") or "").strip()
        if srv in _PROXY_TZ_CACHE:
            tz = _PROXY_TZ_CACHE[srv]
        elif srv.startswith("http"):
            res = check_proxy_multi_probe(pw_proxy)
            if res.get("ok") and res.get("timezone"):
                tz = str(res["timezone"]).strip()
    return tz or "America/New_York"


def _preflight_check_proxy(pw_proxy: Optional[Dict[str, Any]]) -> None:
    """Kiểm tra proxy còn sống trước khi mở Chrome — chặn mở nick nếu proxy chết để tránh lộ IP thật."""
    if not pw_proxy or not isinstance(pw_proxy, dict):
        return
    srv = str(pw_proxy.get("server") or "").strip()
    if not srv:
        return
    now = time.time()
    if (now - _PROXY_ALIVE_CACHE.get(srv, 0.0)) < 90.0:
        return
    import socket
    import urllib.parse as _up
    u = _up.urlparse(srv if "://" in srv else f"http://{srv}")
    host = u.hostname or ""
    port = int(u.port or 80)
    if not host:
        return
    try:
        with socket.create_connection((host, port), timeout=4.0):
            _PROXY_ALIVE_CACHE[srv] = now
    except Exception as exc:
        raise RuntimeError(f"Proxy {host}:{port} không phản hồi — đã chặn mở trình duyệt để tránh lộ IP thật ({exc}).") from exc


def _apply_proxy_security(launch_kwargs: Dict[str, Any]) -> None:
    """Gắn bảo vệ WebRTC anti-leak, kiểm tra proxy sống và tự khớp múi giờ theo proxy."""
    pw_proxy = launch_kwargs.get("proxy")
    if pw_proxy:
        _preflight_check_proxy(pw_proxy)
        args = list(launch_kwargs.get("args") or [])
        for flag in ("--webrtc-ip-handling-policy=disable_non_proxied_udp", "--force-webrtc-ip-handling-policy"):
            if flag not in args:
                args.append(flag)
        launch_kwargs["args"] = args
    launch_kwargs.setdefault("timezone_id", _resolve_browser_timezone(pw_proxy=pw_proxy))
    launch_kwargs.setdefault("locale", "en-US")


_VIDEO_EXT_RE = re.compile(r"\.(mp4|mov|webm|m4v)(?:$|[?#])", re.IGNORECASE)
_IMAGE_EXT_RE = re.compile(r"\.(png|jpe?g|webp)(?:$|[?#])", re.IGNORECASE)
_MUSE_FILES_URL_RE = re.compile(r"https://muse\.ai/files/[^\s\"'<>)\]]+", re.IGNORECASE)
_RENDERING_STATUS_RE = re.compile(
    r"\b(still rendering|still generating|rendering|generating|creating (?:the |your )?(?:video|image|portrait)|"
    r"making the .* now|working on|already on it|send the (?:mp4|video|image)|"
    r"as soon as it(?:'s ready| finishes)|stitching|in progress|almost ready|on the way)\b",
    re.IGNORECASE,
)
_QUESTION_CONFIRM_RE = re.compile(
    r"(\?\s*$|would you like|do you want|shall i|should i|please confirm|let me know if|want me to)",
    re.IGNORECASE,
)


def _set_account_auth_db(database_mod: Any, account_id: str, status: str, error_msg: str = "", quarantine: bool = False) -> None:
    now = database_mod.now_iso()
    with database_mod._db_lock:
        conn = database_mod.get_conn()
        try:
            if status == "valid":
                conn.execute(
                    "UPDATE accounts SET auth_status = ?, auth_checked_at = ?, auth_error = ?, enabled = 1 WHERE id = ?",
                    (status, now, error_msg or "", account_id),
                )
            elif quarantine and status == "expired":
                conn.execute(
                    "UPDATE accounts SET auth_status = ?, auth_checked_at = ?, auth_error = ?, enabled = 0 WHERE id = ?",
                    (status, now, error_msg or "", account_id),
                )
            else:
                conn.execute(
                    "UPDATE accounts SET auth_status = ?, auth_checked_at = ?, auth_error = ? WHERE id = ?",
                    (status, now, error_msg or "", account_id),
                )
            conn.commit()
        finally:
            conn.close()


def _is_task_cancelled(database_mod: Any, task_id: str) -> bool:
    if not task_id:
        return False
    try:
        with database_mod._db_lock:
            conn = database_mod.get_conn()
            try:
                row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
                return bool(row and row[0] == "cancelled")
            finally:
                conn.close()
    except Exception:
        return False


async def _probe_muse_auth_async(page: Any) -> bool:
    try:
        res = await page.evaluate(
            """async () => {
                try {
                    const r = await fetch('/api/auth/check', {
                        method: 'POST',
                        headers: { 'content-type': 'application/json' },
                        body: '{}',
                        credentials: 'same-origin'
                    });
                    const j = await r.json().catch(() => null);
                    return !!(j && j.ok);
                } catch (e) {
                    return false;
                }
            }"""
        )
        return bool(res)
    except Exception:
        return False


def _probe_muse_auth_sync(page: Any) -> bool:
    try:
        res = page.evaluate(
            """async () => {
                try {
                    const r = await fetch('/api/auth/check', {
                        method: 'POST',
                        headers: { 'content-type': 'application/json' },
                        body: '{}',
                        credentials: 'same-origin'
                    });
                    const j = await r.json().catch(() => null);
                    return !!(j && j.ok);
                } catch (e) {
                    return false;
                }
            }"""
        )
        return bool(res)
    except Exception:
        return False


async def _collect_all_media_urls(page: Any) -> Set[str]:
    try:
        urls = await page.evaluate(
            """() => {
                const out = [];
                document.querySelectorAll('a[href], video[src], source[src], img[src]').forEach(el => {
                    const u = el.href || el.currentSrc || el.src || el.getAttribute('src') || '';
                    if (u) out.push(u);
                });
                return out;
            }"""
        )
        return set(urls or [])
    except Exception:
        return set()


async def _extract_new_assistant_media(
    page: Any,
    before_count: int,
    existing_urls: Set[str],
    kind: str,
) -> Tuple[Optional[str], str, bool, bool]:
    """Return (media_url, latest_assistant_text, has_pending_media, has_new_assistant) immune to virtualized list unmounting."""
    try:
        payload = await asyncio.wait_for(
            page.evaluate(
                """({ sel, startIdx }) => {
                    const allMsgItems = Array.from(document.querySelectorAll('[data-message-item]'));
                    if (allMsgItems.length > 0) {
                        try {
                            allMsgItems[allMsgItems.length - 1].scrollIntoView({ block: 'end' });
                        } catch (e) {}
                    }
                    let lastUserIdx = -1;
                    for (let i = allMsgItems.length - 1; i >= 0; i--) {
                        if (allMsgItems[i].getAttribute('data-message-role') === 'user') {
                            lastUserIdx = i;
                            break;
                        }
                    }
                    const els = lastUserIdx >= 0
                        ? allMsgItems.slice(lastUserIdx + 1).filter(e => e.getAttribute('data-message-role') === 'assistant')
                        : Array.from(document.querySelectorAll(sel)).slice(startIdx);

                    const items = els.map(el => {
                        const text = (el.innerText || '').trim();
                        const html = el.innerHTML || '';
                        const videos = [];
                        const links = [];
                        const images = [];
                        let videoTagCount = 0;
                        let openImgBtnCount = el.querySelectorAll('button[aria-label*="Open generated image" i], [data-testid*="attachment-presentation-image" i]').length;
                        let busyCount = el.querySelectorAll(
                            '[aria-busy="true"], [role="progressbar"], [data-loading="true"], [class*="skeleton" i], [class*="shimmer" i], [class*="spinner" i]'
                        ).length;
                        el.querySelectorAll('video').forEach(v => {
                            videoTagCount += 1;
                            const u = v.currentSrc || v.src || v.getAttribute('src') || v.getAttribute('data-src') || '';
                            if (u) videos.push(u);
                        });
                        el.querySelectorAll('video source, source').forEach(n => {
                            const u = n.currentSrc || n.src || n.getAttribute('src') || n.getAttribute('data-src') || '';
                            if (u) videos.push(u);
                        });
                        el.querySelectorAll('a[href], [data-download-url]').forEach(n => {
                            const u = n.href || n.getAttribute('href') || n.getAttribute('data-download-url') || '';
                            if (u) links.push(u);
                        });
                        el.querySelectorAll('img[src]').forEach(n => {
                            const u = n.currentSrc || n.src || n.getAttribute('src') || '';
                            const w = n.naturalWidth || n.width || 0;
                            const cls = (n.className || '') + ' ' + (n.alt || '');
                            if (u && !/avatar|icon|emoji|logo/i.test(cls) && (w === 0 || w >= 128)) {
                                images.push(u);
                            }
                        });
                        return { text, html, videos, links, images, videoTagCount, openImgBtnCount, busyCount };
                    });

                    const globalBusy = document.querySelectorAll(
                        '[aria-busy="true"], [role="progressbar"], [data-testid*="loading" i], [data-testid*="progress" i]'
                    ).length;
                    return { items, globalBusy };
                }""",
                {"sel": SEL_ASSISTANT_MSG, "startIdx": before_count},
            ),
            timeout=15.0,
        )
    except Exception:
        return None, "", False, False

    if not payload:
        return None, "", False, False

    data = payload.get("items") or []
    has_new_assistant = len(data) > 0
    latest_text = ""
    has_pending_media = bool((payload.get("globalBusy") or 0) > 0)
    for item in data:
        if item.get("text"):
            latest_text = item["text"]
        if (item.get("busyCount") or 0) > 0:
            has_pending_media = True
        if kind == "video" and (item.get("videoTagCount") or 0) > 0 and not (item.get("videos") or []):
            has_pending_media = True
        if kind != "video" and (item.get("openImgBtnCount") or 0) > 0 and not (item.get("images") or []):
            has_pending_media = True
    if latest_text and _RENDERING_STATUS_RE.search(latest_text):
        has_pending_media = True

    # Quét từ tin nhắn mới nhất trở về trước (chỉ trong các tin nhắn assistant sau tin nhắn user cuối cùng)
    for item in reversed(data):
        raw_text_urls = _MUSE_FILES_URL_RE.findall((item.get("text") or "") + "\n" + (item.get("html") or ""))
        all_links = list(item.get("links") or []) + raw_text_urls

        if kind == "video":
            for v in item.get("videos") or []:
                if (
                    v not in existing_urls
                    and "/videos/avatars/" not in v.lower()
                    and v.startswith(("http://", "https://", "blob:"))
                ):
                    return v, latest_text, False, True
            for u in all_links:
                if (
                    u not in existing_urls
                    and "/videos/avatars/" not in u.lower()
                    and (
                        _VIDEO_EXT_RE.search(u)
                        or ("muse.ai/files/" in u.lower() and not _IMAGE_EXT_RE.search(u))
                    )
                ):
                    return u, latest_text, False, True
        else:
            for u in all_links:
                if u not in existing_urls and (_IMAGE_EXT_RE.search(u) or "muse.ai/files/" in u.lower()):
                    return u, latest_text, False, True
            for im in item.get("images") or []:
                if im not in existing_urls and im.startswith(("http://", "https://", "blob:")):
                    return im, latest_text, False, True

    return None, latest_text, has_pending_media, has_new_assistant


async def _download_media_authenticated(context: Any, page: Any, media_url: str, output_path: Path, min_bytes: int = 2048) -> bool:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Cách 1: Tải qua context.request (tự mang toàn bộ cookie phiên Muse, không giới hạn kích thước RAM base64)
    if media_url.startswith(("http://", "https://")):
        try:
            resp = await context.request.get(media_url, timeout=120000)
            if resp.ok:
                body = await resp.body()
                if len(body) >= min_bytes:
                    output_path.write_bytes(body)
                    return True
        except Exception:
            pass

    # Cách 2: Tải bên trong trang qua fetch() (hỗ trợ cả blob: URL và same-origin)
    try:
        res = await page.evaluate(
            """async (url) => {
                try {
                    const r = await fetch(url, { credentials: 'include' });
                    if (!r.ok) return { ok: false, status: r.status };
                    const ab = await r.arrayBuffer();
                    const bytes = new Uint8Array(ab);
                    let bin = '';
                    const CHUNK = 0x8000;
                    for (let i = 0; i < bytes.length; i += CHUNK) {
                        bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
                    }
                    return { ok: true, b64: btoa(bin), len: bytes.length };
                } catch (e) {
                    return { ok: false, error: String(e) };
                }
            }""",
            media_url,
        )
        if res and res.get("ok") and res.get("b64"):
            raw = base64.b64decode(res["b64"])
            if len(raw) >= min_bytes:
                output_path.write_bytes(raw)
                return True
    except Exception:
        pass

    # Cách 3: Fallback urllib trực tiếp (nếu là link public CDN)
    if media_url.startswith(("http://", "https://")):
        try:
            urllib.request.urlretrieve(media_url, str(output_path))
            if output_path.exists() and output_path.stat().st_size >= min_bytes:
                return True
        except Exception:
            pass

    return False


async def _composer_text(page: Any) -> str:
    try:
        loc = page.locator(SEL_EDITOR).first
        tag = await asyncio.wait_for(loc.evaluate("e => e.tagName"), timeout=5.0)
        if tag in ("TEXTAREA", "INPUT"):
            return (await loc.input_value(timeout=5000)) or ""
        return (await loc.inner_text(timeout=5000)) or ""
    except Exception:
        return ""


async def _wait_for_composer_ready(page: Any, timeout_ms: int = 30000) -> bool:
    _refresh_live_selectors()
    try:
        deadline_hyd = time.time() + (timeout_ms / 1000.0)
        composer_mounted_at: Optional[float] = None
        # Đợi React hydrate hoàn tất (đã gắn ô nhập hiển thị + nút/input đính kèm file và không đang bận)
        while time.time() < deadline_hyd:
            ready_state = await asyncio.wait_for(
                page.evaluate(
                    """() => {
                        const root = document.querySelector('[data-hatch-composer-root]');
                        if (!root) return { ok: false, connected: false };
                        const ed = root.querySelector('textarea, [data-lexical-editor="true"], [contenteditable="true"]');
                        const attach = root.querySelector('input[type="file"], button[aria-label*="Attach" i]');
                        const busy = root.getAttribute('aria-busy') === 'true';
                        const edReady = !!ed && !ed.disabled && ed.offsetParent !== null;
                        const bodyTxt = (document.body && document.body.innerText) || '';
                        const connected = /(^|\\n)Connected(\\n|$)/i.test(bodyTxt) || !location.pathname.endsWith('/thread/new');
                        return { ok: edReady && !!attach && !busy, connected };
                    }"""
                ),
                timeout=6.0,
            )
            if ready_state and ready_state.get("ok"):
                if ready_state.get("connected"):
                    await asyncio.sleep(0.25)
                    return True
                if composer_mounted_at is None:
                    composer_mounted_at = time.time()
                elif (time.time() - composer_mounted_at) >= 2.5:
                    return True
            await asyncio.sleep(0.3)
        await page.locator(SEL_EDITOR).first.wait_for(state="visible", timeout=5000)
        return True
    except Exception:
        return False


def install_muse_driver_patches() -> None:
    """Nâng cấp trực tiếp QueueManager để nhận đăng nhập tự động & tạo video Muse chuẩn xác."""
    from backend import database, muse_worker

    qm = muse_worker.queue_manager
    if getattr(qm, "_hhd_muse_driver_installed", False):
        return

    orig_pick = qm._pick_runnable_tasks
    orig_async_scheduler = getattr(qm, "_async_scheduler", None)
    login_signals: Dict[str, Tuple[threading.Event, threading.Event]] = {}
    login_signals_lock = threading.Lock()

    # ==========================================================================
    # BỘ ĐỆM TRÌNH DUYỆT ĐA TAB DÙNG CHUNG (SHARED PERSISTENT BROWSER POOL)
    # Giúp chạy 3-4 luồng/tài khoản trên các Tab độc lập của CÙNG 1 phiên Chrome:
    #   - Triệt tiêu 100% lỗi xung đột khóa profile (fake 'unauthorized' / SingletonLock / IndexedDB deadlock)
    #   - Tự động đóng sạch toàn bộ phiên trình duyệt ngay khi vòng lặp hàng đợi kết thúc!
    # ==========================================================================
    _ctx_pool: Dict[Tuple[int, str], Dict[str, Any]] = {}
    _ctx_locks: Dict[Tuple[int, str], asyncio.Lock] = {}
    _force_close_accounts: Set[str] = set()
    _account_last_auth_ok: Dict[str, float] = {}
    _account_auth_fail_streak: Dict[str, int] = {}
    _pool_meta_lock = threading.Lock()

    def _resolve_sandboxed_profile_dir(account_id: str, stored_path: Any = None) -> str:
        """Return an account profile path that cannot escape PROFILES_DIR."""
        profiles_root = Path(database.PROFILES_DIR).resolve()
        safe_account_id = str(account_id or "").strip()
        if not safe_account_id or not re.fullmatch(r"[A-Za-z0-9_.-]+", safe_account_id):
            raise ValueError("ID tài khoản không hợp lệ.")

        raw_path = str(stored_path or "").strip()
        candidate = Path(raw_path) if raw_path else profiles_root / safe_account_id
        if not candidate.is_absolute():
            candidate = profiles_root / candidate.name
        resolved = candidate.resolve()
        try:
            resolved.relative_to(profiles_root)
        except ValueError as exc:
            raise ValueError("Đường dẫn profile tài khoản nằm ngoài thư mục an toàn.") from exc
        return str(resolved)

    def _is_profile_file_locked(profile_dir: str) -> bool:
        if not profile_dir or not os.path.isdir(profile_dir):
            return False
        probe_rels = (
            "lockfile",
            os.path.join("Default", "Network", "Cookies"),
            os.path.join("Default", "Local Storage", "leveldb", "LOCK"),
            os.path.join("Default", "IndexedDB", "https_muse.ai_0.indexeddb.leveldb", "LOCK"),
        )
        for rel in probe_rels:
            fp = os.path.join(profile_dir, rel)
            if os.path.exists(fp):
                try:
                    with open(fp, "r+b"):
                        pass
                except PermissionError:
                    return True
                except Exception:
                    pass
        return False

    def _ensure_profile_unlocked(profile_dir: str) -> None:
        """Đảm bảo không còn tiến trình chrome-headless-shell mồ côi nào khóa chặt Cookies/IndexedDB trước khi mở mới."""
        import subprocess as _sp

        if not profile_dir or not os.path.isdir(profile_dir):
            return
        if _is_profile_file_locked(profile_dir):
            norm_p = os.path.abspath(profile_dir).replace("'", "''")
            ps_cmd = (
                f"$target = '{norm_p}'; "
                "Get-CimInstance Win32_Process -Filter \"Name = 'chrome-headless-shell.exe' OR Name = 'chrome.exe'\" -ErrorAction SilentlyContinue | "
                "Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($target, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 } | "
                "ForEach-Object { "
                "  $ppid = $_.ParentProcessId; "
                "  Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "
                "  if ($ppid) { "
                "    $par = Get-Process -Id $ppid -ErrorAction SilentlyContinue; "
                "    if ($par -and $par.ProcessName -eq 'node') { Stop-Process -Id $ppid -Force -ErrorAction SilentlyContinue } "
                "  } "
                "}"
            )
            try:
                _sp.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                    timeout=8,
                    creationflags=0x08000000,
                    stdout=_sp.DEVNULL,
                    stderr=_sp.DEVNULL,
                )
            except Exception:
                pass
            for _ in range(10):
                if not _is_profile_file_locked(profile_dir):
                    break
                time.sleep(0.2)

        for stale_lock in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
            lf = os.path.join(profile_dir, stale_lock)
            if os.path.exists(lf):
                try:
                    os.remove(lf)
                except Exception:
                    pass

    def _purge_dead_loop_entries() -> None:
        for k, v in list(_ctx_pool.items()):
            lp = (v or {}).get("loop")
            if lp is not None and (lp.is_closed() or not lp.is_running()):
                _ctx_pool.pop(k, None)
                _ctx_locks.pop(k, None)

    def _get_pool_lock(loop_id: int, acc_id: str) -> asyncio.Lock:
        key = (loop_id, acc_id)
        lk = _ctx_locks.get(key)
        if lk is None:
            lk = asyncio.Lock()
            _ctx_locks[key] = lk
        return lk

    async def _close_pool_entry_locked(key: Tuple[int, str]) -> None:
        entry = _ctx_pool.pop(key, None)
        if not entry:
            return
        try:
            await asyncio.wait_for(entry["ctx"].close(), timeout=8.0)
        except Exception:
            pass
        try:
            await asyncio.wait_for(entry["pw"].stop(), timeout=6.0)
        except Exception:
            pass
        pdir = str(entry.get("profile_dir") or "")
        if pdir:
            await asyncio.to_thread(_ensure_profile_unlocked, pdir)

    async def _close_all_pool_entries_for_loop(target_loop_id: int) -> None:
        keys = [k for k in list(_ctx_pool.keys()) if k[0] == target_loop_id]
        for k in keys:
            lk = _get_pool_lock(k[0], k[1])
            async with lk:
                _force_close_accounts.discard(k[1])
                await _close_pool_entry_locked(k)
            _ctx_locks.pop(k, None)

    async def _pool_reaper_task(loop_id: int, acc_id: str) -> None:
        key = (loop_id, acc_id)
        while True:
            await asyncio.sleep(2.0)
            lk = _get_pool_lock(loop_id, acc_id)
            async with lk:
                entry = _ctx_pool.get(key)
                if not entry:
                    return
                force_now = acc_id in _force_close_accounts or acc_id in qm.login_accounts or qm._stop_event.is_set()
                idle_sec = time.time() - float(entry.get("last_used") or 0.0)
                if int(entry.get("active_tabs") or 0) <= 0 and (force_now or not qm.running or idle_sec >= 45.0):
                    _force_close_accounts.discard(acc_id)
                    await _close_pool_entry_locked(key)
                    return

    async def _acquire_pooled_page(acc_id: str, launch_kwargs: Dict[str, Any]) -> Tuple[Any, Any, Tuple[int, str]]:
        from playwright.async_api import async_playwright

        _purge_dead_loop_entries()
        loop = asyncio.get_running_loop()
        loop_id = id(loop)
        key = (loop_id, acc_id)
        lk = _get_pool_lock(loop_id, acc_id)
        async with lk:
            force_recycle = acc_id in _force_close_accounts
            _force_close_accounts.discard(acc_id)
            entry = _ctx_pool.get(key)
            if entry is not None:
                if force_recycle and int(entry.get("active_tabs") or 0) <= 0:
                    await _close_pool_entry_locked(key)
                    entry = None
                else:
                    try:
                        page = await entry["ctx"].new_page()
                        entry["active_tabs"] = int(entry.get("active_tabs") or 0) + 1
                        entry["last_used"] = time.time()
                        return entry["ctx"], page, key
                    except Exception:
                        await _close_pool_entry_locked(key)

            pdir = str(launch_kwargs.get("user_data_dir") or "")
            if pdir:
                await asyncio.to_thread(_ensure_profile_unlocked, pdir)

            pw = await async_playwright().start()
            try:
                ctx = await pw.chromium.launch_persistent_context(**launch_kwargs)
            except Exception:
                try:
                    await pw.stop()
                except Exception:
                    pass
                raise

            keeper = ctx.pages[0] if ctx.pages else await ctx.new_page()
            page = await ctx.new_page()
            entry = {
                "pw": pw,
                "ctx": ctx,
                "keeper": keeper,
                "loop": loop,
                "profile_dir": pdir,
                "active_tabs": 1,
                "last_used": time.time(),
            }
            _ctx_pool[key] = entry
            asyncio.create_task(_pool_reaper_task(loop_id, acc_id))
            return ctx, page, key

    async def _release_pooled_page(key: Tuple[int, str], page: Any) -> None:
        lk = _get_pool_lock(key[0], key[1])
        try:
            if page is not None and not page.is_closed():
                await asyncio.wait_for(page.close(), timeout=6.0)
        except Exception:
            pass
        async with lk:
            entry = _ctx_pool.get(key)
            if entry is not None:
                rem_tabs = max(0, int(entry.get("active_tabs") or 1) - 1)
                entry["active_tabs"] = rem_tabs
                entry["last_used"] = time.time()
                acc_id = key[1]
                if rem_tabs <= 0 and (
                    acc_id in _force_close_accounts or acc_id in qm.login_accounts or qm._stop_event.is_set()
                ):
                    _force_close_accounts.discard(acc_id)
                    await _close_pool_entry_locked(key)

    async def _request_close_pooled_account(account_id: str) -> None:
        _purge_dead_loop_entries()
        _force_close_accounts.add(account_id)
        loop_id = id(asyncio.get_running_loop())
        same_key = (loop_id, account_id)
        if same_key in _ctx_pool:
            lk = _get_pool_lock(loop_id, account_id)
            async with lk:
                if int((_ctx_pool.get(same_key) or {}).get("active_tabs") or 0) <= 0:
                    await _close_pool_entry_locked(same_key)
                    _force_close_accounts.discard(account_id)
                    return
        # Nếu context đang nằm ở event loop của worker_thread, đợi tối đa 4s cho reaper đóng gọn
        end_wait = time.time() + 4.0
        while any(k[1] == account_id for k in list(_ctx_pool.keys())) and time.time() < end_wait:
            _purge_dead_loop_entries()
            await asyncio.sleep(0.25)

    async def _release_open_login_window(account_id: str) -> None:
        pair = None
        with login_signals_lock:
            pair = login_signals.get(account_id)
        if pair is not None:
            stop_ev, done_ev = pair
            stop_ev.set()
            end_t = time.time() + 8.0
            while not done_ev.is_set() and time.time() < end_t:
                await asyncio.sleep(0.2)
        qm.login_accounts.discard(account_id)
        qm._login_contexts.pop(account_id, None)

    # ==========================================================================
    # KHO TRẠNG THÁI 3 LỚP CHUẨN HHD AUTOMATION:
    #   data/muse_state/<account_id>/device.json  (Khóa cố định device_id & UA)
    #   data/muse_state/<account_id>/cookies.json (Kho Cookie sống tự hút ngược & Auto-Heal)
    # ==========================================================================
    def _get_muse_state_dir(account_id: str) -> Path:
        import json as _json
        import uuid as _uuid

        st_root = Path(getattr(database, "DATA_DIR", Path("data"))) / "muse_state" / str(account_id)
        st_root.mkdir(parents=True, exist_ok=True)
        dev_f = st_root / "device.json"
        if not dev_f.exists():
            try:
                dev_f.write_text(
                    _json.dumps(
                        {
                            "device_id": str(_uuid.uuid4()),
                            "created_at": database.now_iso(),
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except Exception:
                pass
        return st_root

    def _save_cookie_vault_list(account_id: str, raw_cookies: List[Dict[str, Any]]) -> int:
        import json as _json

        if not account_id or not raw_cookies:
            return 0
        cleaned: List[Dict[str, Any]] = []
        has_hatch_sess = False
        for ck in raw_cookies:
            if not isinstance(ck, dict):
                continue
            cname = str(ck.get("name") or "").strip()
            cval = str(ck.get("value") if ck.get("value") is not None else "")
            dom = str(ck.get("domain") or "").strip()
            if not cname or not cval:
                continue
            if dom and ("muse.ai" not in dom.lower()) and not cname.startswith(("hatch", "__Host-hatch")):
                continue
            if cname == "hatch_sess":
                has_hatch_sess = True
            entry: Dict[str, Any] = {
                "name": cname,
                "value": cval,
                "domain": dom or ("" if cname.startswith("__Host-") else ".muse.ai"),
                "path": str(ck.get("path") or "/"),
                "secure": bool(ck.get("secure", True)),
                "httpOnly": bool(ck.get("httpOnly", False)),
            }
            if ck.get("sameSite"):
                entry["sameSite"] = ck["sameSite"]
            exp_v = ck.get("expires") if ck.get("expires") is not None else ck.get("expirationDate")
            if exp_v is not None:
                try:
                    if float(exp_v) > 0:
                        entry["expires"] = float(exp_v)
                except Exception:
                    pass
            cleaned.append(entry)

        if not cleaned or not has_hatch_sess:
            return 0
        st_dir = _get_muse_state_dir(account_id)
        ck_path = st_dir / "cookies.json"
        tmp_path = st_dir / "cookies.json.tmp"
        try:
            tmp_path.write_text(_json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_path, ck_path)
            return len(cleaned)
        except Exception:
            try:
                ck_path.write_text(_json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
                return len(cleaned)
            except Exception:
                return 0

    def _load_cookie_vault_raw(account_id: str) -> List[Dict[str, Any]]:
        import json as _json

        st_dir = Path(getattr(database, "DATA_DIR", Path("data"))) / "muse_state" / str(account_id)
        ck_path = st_dir / "cookies.json"
        if not ck_path.exists():
            return []
        try:
            arr = _json.loads(ck_path.read_text(encoding="utf-8"))
            return arr if isinstance(arr, list) else []
        except Exception:
            return []

    def _clean_profile_temp_junk(profile_dir: str) -> None:
        import shutil as _shutil

        if not profile_dir or not os.path.isdir(profile_dir):
            return
        p_root = Path(profile_dir)
        junk_rels = [
            Path("Default") / "Cache",
            Path("Default") / "Code Cache",
            Path("Default") / "GPUCache",
            Path("GrShaderCache"),
            Path("ShaderCache"),
            Path("Crashpad") / "reports",
        ]
        for rel in junk_rels:
            target = p_root / rel
            if target.exists():
                try:
                    _shutil.rmtree(target, ignore_errors=True)
                except Exception:
                    pass

    def _parse_universal_cookies(raw_input: Any) -> List[Dict[str, Any]]:
        import json as _json

        if isinstance(raw_input, list):
            raw_list = raw_input
        else:
            txt = str(raw_input or "").strip()
            if not txt:
                return []
            if "|" in txt and not txt.startswith("["):
                cols = [c.strip() for c in txt.split("|") if c.strip()]
                picked = ""
                for col in cols[1:]:
                    if (col.startswith("[") and col.endswith("]")) or ("=" in col and not col.startswith(("http://", "https://", "socks"))):
                        picked = col
                        break
                if picked:
                    txt = picked
            if txt.lower().startswith("cookie:"):
                txt = txt[7:].strip()

            raw_list = None
            if txt.startswith("[") and txt.endswith("]"):
                try:
                    arr = _json.loads(txt)
                    if isinstance(arr, list):
                        raw_list = arr
                except Exception:
                    raw_list = None
            elif txt.startswith("{") and txt.endswith("}"):
                try:
                    obj = _json.loads(txt)
                    if isinstance(obj, dict) and isinstance(obj.get("cookies"), list):
                        raw_list = obj["cookies"]
                except Exception:
                    raw_list = None

            if raw_list is None:
                raw_list = []
                lines = [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith("#")]
                has_netscape = any(ln.count("\t") >= 6 for ln in lines)
                if has_netscape:
                    for ln in lines:
                        parts_t = ln.split("\t")
                        if len(parts_t) >= 7:
                            dom, _, path_v, sec_str, exp_str, cname, cval = parts_t[:7]
                            cname = cname.strip()
                            if not cname:
                                continue
                            c_item: Dict[str, Any] = {
                                "name": cname,
                                "value": cval.strip(),
                                "domain": dom.strip() or ".muse.ai",
                                "path": path_v.strip() or "/",
                                "secure": sec_str.strip().upper() == "TRUE",
                            }
                            try:
                                exp_num = int(float(exp_str.strip()))
                                if exp_num > 0:
                                    c_item["expires"] = exp_num
                            except Exception:
                                pass
                            raw_list.append(c_item)
                else:
                    joined = "; ".join(lines)
                    for seg in joined.split(";"):
                        seg = seg.strip()
                        if not seg or "=" not in seg:
                            continue
                        k, v = seg.split("=", 1)
                        k = k.strip()
                        v = v.strip()
                        if not k or k.lower() in ("path", "domain", "expires", "max-age", "samesite", "secure", "httponly"):
                            continue
                        raw_list.append({
                            "name": k,
                            "value": v,
                            "domain": "muse.ai" if k.startswith(("__Host-", "hatch_native_")) else ".muse.ai",
                            "path": "/",
                            "secure": True,
                        })

        norm_cookies: List[Dict[str, Any]] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            cname = str(item.get("name") or "").strip()
            if not cname:
                continue
            cval = str(item.get("value") if item.get("value") is not None else "")
            dom = str(item.get("domain") or ".muse.ai").strip()
            path_v = str(item.get("path") or "/").strip() or "/"
            is_host_only = cname.startswith("__Host-") or (bool(dom) and not dom.startswith("."))

            # Theo chuẩn RFC của Chromium CDP: cookie __Host- hoặc host-only (muse.ai không có dấu chấm đầu)
            # phải truyền qua url="https://muse.ai/" không kèm domain để không bị Chromium từ chối!
            if is_host_only:
                c_obj: Dict[str, Any] = {
                    "name": cname,
                    "value": cval,
                    "url": "https://muse.ai/",
                    "secure": True,
                    "httpOnly": bool(item.get("httpOnly", False)),
                }
            else:
                c_obj = {
                    "name": cname,
                    "value": cval,
                    "domain": dom or ".muse.ai",
                    "path": path_v,
                    "secure": True if cname.startswith("__Secure-") else bool(item.get("secure", True)),
                    "httpOnly": bool(item.get("httpOnly", False)),
                }
            ss = str(item.get("sameSite") or "").strip().lower()
            if ss == "strict":
                c_obj["sameSite"] = "Strict"
            elif ss == "lax":
                c_obj["sameSite"] = "Lax"
            elif ss in ("none", "no_restriction"):
                c_obj["sameSite"] = "None"
                c_obj["secure"] = True
            exp_raw = item.get("expirationDate") if item.get("expirationDate") is not None else item.get("expires")
            if exp_raw is not None:
                try:
                    exp_f = float(exp_raw)
                    if exp_f > 0:
                        c_obj["expires"] = exp_f
                except Exception:
                    pass
            norm_cookies.append(c_obj)
        return norm_cookies

    async def patched_check_account(account_id: str) -> Dict[str, Any]:
        # Nếu tài khoản đang bận chạy task tạo video/ảnh trên tab trình duyệt ngầm, KHÔNG mở đè profile hay xóa temp!
        if any(k[1] == account_id and int((v or {}).get("active_tabs") or 0) > 0 for k, v in list(_ctx_pool.items())):
            with database._db_lock:
                conn = database.get_conn()
                try:
                    acc_busy = conn.execute("SELECT name FROM accounts WHERE id = ?", (account_id,)).fetchone()
                finally:
                    conn.close()
            b_name = (acc_busy[0] if acc_busy else None) or account_id
            _set_account_auth_db(database, account_id, "valid", "")
            database.log_event(
                f"✅ [{b_name}] Tài khoản đang vận hành tạo cảnh trực tiếp (Phiên sống 100% — bỏ qua mở đè để không ngắt tiến trình)!",
                "info",
            )
            return {"status": "valid", "error": None, "busy": True}

        await _release_open_login_window(account_id)
        await _request_close_pooled_account(account_id)

        with database._db_lock:
            conn = database.get_conn()
            try:
                acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            finally:
                conn.close()
        if not acc:
            return {"status": "error", "error": "Không tìm thấy tài khoản."}

        acc_dict = dict(acc)
        acc_name = acc_dict.get("name") or account_id
        profile_dir = acc_dict.get("profile_path") or str(database.PROFILES_DIR / account_id)
        os.makedirs(profile_dir, exist_ok=True)
        _get_muse_state_dir(account_id)
        pw_proxy = muse_worker.get_account_playwright_proxy(acc_dict)

        database.log_event(f"[{acc_name}] 🔎 Đang mở ngầm kiểm tra phiên thật trên Muse AI...", "info")

        launch_kwargs: Dict[str, Any] = {
            "user_data_dir": profile_dir,
            "headless": True,
            "ignore_default_args": ["--enable-automation"],
            "args": [
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--mute-audio",
            ],
        }
        if pw_proxy:
            launch_kwargs["proxy"] = pw_proxy

        from playwright.async_api import async_playwright

        status = "expired"
        err_msg = ""
        saved_cnt = 0
        try:
            await asyncio.to_thread(_ensure_profile_unlocked, profile_dir)
            async with async_playwright() as p:
                _apply_proxy_security(launch_kwargs)
                ctx = await p.chromium.launch_persistent_context(**launch_kwargs)
                try:
                    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
                    await page.goto(MUSE_HOME_URL, wait_until="domcontentloaded", timeout=45000)
                    is_auth = await _probe_muse_auth_async(page)
                    if not is_auth:
                        await asyncio.sleep(2.0)
                        is_auth = await _probe_muse_auth_async(page)

                    # AUTO-HEAL: Nếu profile Chromium mất phiên nhưng kho cookies.json còn sống -> tự bơm phục hồi ngay!
                    if not is_auth:
                        vault_raw = _load_cookie_vault_raw(account_id)
                        if vault_raw:
                            pw_vault = _parse_universal_cookies(vault_raw)
                            if pw_vault:
                                try:
                                    await ctx.add_cookies(pw_vault)
                                    await page.goto(MUSE_HOME_URL, wait_until="domcontentloaded", timeout=35000)
                                    is_auth = await _probe_muse_auth_async(page)
                                    if not is_auth:
                                        await asyncio.sleep(1.5)
                                        is_auth = await _probe_muse_auth_async(page)
                                    if is_auth:
                                        database.log_event(
                                            f"[{acc_name}] ♻️ Đã tự động khôi phục phiên sống từ kho Cookie dự phòng (Auto-Heal)!",
                                            "info",
                                        )
                                except Exception:
                                    pass

                    if is_auth:
                        status = "valid"
                        err_msg = ""
                        try:
                            live_cks = await ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                            saved_cnt = _save_cookie_vault_list(account_id, live_cks)
                        except Exception:
                            pass
                    else:
                        status = "expired"
                        err_msg = "Chưa đăng nhập Muse hoặc phiên cookie đã hết hạn."
                finally:
                    await ctx.close()
        except Exception as e:
            status = "error"
            err_msg = str(e)

        _clean_profile_temp_junk(profile_dir)
        _set_account_auth_db(database, account_id, status, err_msg)
        if status == "valid":
            database.log_event(
                f"✅ [{acc_name}] Tài khoản hoạt động tốt! (Đã tự hút & lưu {saved_cnt} cookie sống · Đã xóa sạch temp)",
                "info",
            )
        else:
            database.log_event(f"⚠️ [{acc_name}] Kiểm tra phiên: {err_msg}", "warning")
        return {"status": status, "error": err_msg or None, "saved_cookies": saved_cnt}

    async def patched_finish_login(account_id: str) -> bool:
        await _release_open_login_window(account_id)
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute("SELECT auth_status FROM accounts WHERE id = ?", (account_id,)).fetchone()
            finally:
                conn.close()
        if row and str(row[0] or "").lower() == "valid":
            return True
        res = await patched_check_account(account_id)
        return res.get("status") == "valid"

    def _find_free_cdp_port(start_p: int = 9310) -> int:
        for p in range(start_p, start_p + 150):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.08)
                if s.connect_ex(("127.0.0.1", p)) != 0:
                    return p
        return 9310

    async def patched_open_login_browser(account_id: str) -> bool:
        await _release_open_login_window(account_id)
        await _request_close_pooled_account(account_id)

        with database._db_lock:
            conn = database.get_conn()
            try:
                acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            finally:
                conn.close()
        if not acc:
            raise ValueError("Không tìm thấy tài khoản.")

        acc_dict = dict(acc)
        acc_name = acc_dict.get("name") or account_id
        profile_dir = _resolve_sandboxed_profile_dir(account_id, acc_dict.get("profile_path"))
        os.makedirs(profile_dir, exist_ok=True)
        _get_muse_state_dir(account_id)
        pw_proxy = muse_worker.get_account_playwright_proxy(acc_dict)

        stop_ev = threading.Event()
        done_ev = threading.Event()
        with login_signals_lock:
            login_signals[account_id] = (stop_ev, done_ev)
        qm.login_accounts.add(account_id)

        def _launch_visible() -> None:
            if sys.platform == "win32":
                try:
                    import ctypes
                    user32 = ctypes.windll.user32
                    hDesk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
                    if hDesk:
                        user32.SetThreadDesktop(hDesk)
                except Exception:
                    pass

            from playwright.sync_api import sync_playwright
            import tempfile

            auto_verified = False
            saw_hatch_cookie_logged = False
            saved_cnt = 0
            open_start_ts = time.time()
            deadline_ts = open_start_ts + 360.0  # Chờ 6 phút

            real_browser_exe = None
            for cand in [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ]:
                if os.path.isfile(cand):
                    real_browser_exe = cand
                    break

            _ensure_profile_unlocked(profile_dir)
            database.log_event(f"[{acc_name}] 🔥 Trình duyệt tài khoản đã bật (cửa sổ hiển thị)", "info")

            browser = None
            ctx = None
            cdp_port = None
            tn = None
            sch_created = False
            browser_proc = None

            try:
                if real_browser_exe:
                    cdp_port = _find_free_cdp_port(9320)
                    tn = f"HHD_Muse_Login_{account_id}_{cdp_port}"
                    bat_dir = os.path.join(tempfile.gettempdir(), "hhd_muse_login")
                    os.makedirs(bat_dir, exist_ok=True)
                    bat_path = os.path.join(bat_dir, f"open_{account_id}.bat")

                    launch_args = [
                        real_browser_exe,
                        f'--remote-debugging-port={cdp_port}',
                        f'--user-data-dir={profile_dir}',
                        '--no-first-run',
                        '--no-default-browser-check',
                        '--disable-blink-features=AutomationControlled',
                        '--window-position=120,80',
                        '--window-size=1240,850',
                    ]
                    if pw_proxy and isinstance(pw_proxy, dict):
                        server = pw_proxy.get("server") or ""
                        if server:
                            launch_args.append(f'--proxy-server={server}')
                    launch_args.append(MUSE_HOME_URL)

                    with open(bat_path, "w", encoding="utf-8") as bf:
                        bf.write("@echo off\r\n" + " ".join(launch_args) + "\r\n")

                    try:
                        res_c = subprocess.run(
                            ["schtasks", "/create", "/tn", tn, "/tr", f'"{bat_path}"', "/sc", "once", "/st", "00:00", "/f", "/it"],
                            capture_output=True, text=True,
                        )
                        if res_c.returncode == 0:
                            subprocess.run(["schtasks", "/run", "/tn", tn], capture_output=True, text=True)
                            sch_created = True
                    except Exception:
                        sch_created = False

                    if not sch_created:
                        si = None
                        if sys.platform == "win32":
                            try:
                                si = subprocess.STARTUPINFO()
                                si.lpDesktop = r"WinSta0\Default"
                            except Exception:
                                si = None
                        browser_proc = subprocess.Popen(launch_args, startupinfo=si)

                    with sync_playwright() as p:
                        for _ in range(40):
                            if stop_ev.is_set():
                                break
                            try:
                                browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
                                break
                            except Exception:
                                time.sleep(0.3)

                        if browser and browser.contexts:
                            ctx = browser.contexts[0]
                            if not ctx.pages:
                                page = ctx.new_page()
                                try:
                                    page.goto(MUSE_HOME_URL, wait_until="domcontentloaded", timeout=60000)
                                except Exception:
                                    pass
                            else:
                                page = ctx.pages[0]

                            database.log_event(
                                f"[{acc_name}] 🌐 Đã mở muse.ai — đăng nhập tay trong cửa sổ (kể cả mã OTP, tự phát hiện & đóng sau khi xong)...",
                                "info",
                            )

                            last_probe = 0.0
                            auth_confirm_streak = 0
                            while not stop_ev.is_set() and time.time() < deadline_ts:
                                open_pages = [pg for pg in ctx.pages if not pg.is_closed()]
                                if not open_pages:
                                    break

                                now_t = time.time()
                                if now_t - last_probe >= 2.0:
                                    last_probe = now_t
                                    has_sess_cookie = False
                                    try:
                                        cur_cks = ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                                        has_sess_cookie = any(
                                            c.get("name") == "hatch_sess" and bool(c.get("value"))
                                            for c in cur_cks
                                        )
                                    except Exception:
                                        has_sess_cookie = False

                                    if has_sess_cookie and not saw_hatch_cookie_logged:
                                        saw_hatch_cookie_logged = True
                                        database.log_event(
                                            f"[{acc_name}] 🍪 Đã thấy cookie đăng nhập (hatch_sess) — chờ Muse xác nhận phiên...",
                                            "info",
                                        )

                                    muse_pg = next(
                                        (pg for pg in open_pages if "muse.ai" in (pg.url or "")),
                                        None,
                                    )
                                    # Hiển thị tối thiểu 8 giây để người dùng kịp quan sát
                                    if (now_t - open_start_ts >= 8.0) and has_sess_cookie and muse_pg is not None and _probe_muse_auth_sync(muse_pg):
                                        auth_confirm_streak += 1
                                        if auth_confirm_streak >= 2:
                                            time.sleep(1.5)
                                            try:
                                                final_cks = ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                                                saved_cnt = _save_cookie_vault_list(account_id, final_cks)
                                            except Exception:
                                                pass
                                            auto_verified = True
                                            _set_account_auth_db(database, account_id, "valid", "")
                                            database.log_event(
                                                f"[{acc_name}] ✅ Muse đã xác nhận đăng nhập — đã tự hút {saved_cnt} cookie vào kho & đóng cửa sổ!",
                                                "info",
                                            )
                                            break
                                    else:
                                        auth_confirm_streak = 0

                                time.sleep(0.5)

                            if not auto_verified and ctx:
                                try:
                                    final_cks = ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                                    if any(c.get("name") == "hatch_sess" and bool(c.get("value")) for c in final_cks):
                                        saved_cnt = _save_cookie_vault_list(account_id, final_cks)
                                        auto_verified = True
                                        _set_account_auth_db(database, account_id, "valid", "")
                                        database.log_event(
                                            f"[{acc_name}] ✅ Đã lưu {saved_cnt} cookie phiên đăng nhập vào kho!",
                                            "info",
                                        )
                                except Exception:
                                    pass
                else:
                    launch_kwargs: Dict[str, Any] = {
                        "user_data_dir": profile_dir,
                        "headless": False,
                        "no_viewport": True,
                        "ignore_default_args": ["--enable-automation"],
                        "args": [
                            "--no-first-run",
                            "--no-default-browser-check",
                            "--disable-blink-features=AutomationControlled",
                            "--window-position=120,80",
                            "--window-size=1240,850",
                        ],
                    }
                    if pw_proxy:
                        launch_kwargs["proxy"] = pw_proxy
                    with sync_playwright() as p:
                        ctx = p.chromium.launch_persistent_context(**launch_kwargs)
                        try:
                            page = ctx.pages[0] if ctx.pages else ctx.new_page()
                            try:
                                page.goto(MUSE_HOME_URL, wait_until="domcontentloaded", timeout=60000)
                            except Exception:
                                pass

                            database.log_event(
                                f"[{acc_name}] 🌐 Đã mở muse.ai — đăng nhập tay trong cửa sổ (kể cả mã OTP, tự phát hiện & đóng sau khi xong)...",
                                "info",
                            )

                            last_probe = 0.0
                            auth_confirm_streak = 0
                            while not stop_ev.is_set() and time.time() < deadline_ts:
                                open_pages = [pg for pg in ctx.pages if not pg.is_closed()]
                                if not open_pages:
                                    break

                                now_t = time.time()
                                if now_t - last_probe >= 2.0:
                                    last_probe = now_t
                                    has_sess_cookie = False
                                    cur_cks: List[Dict[str, Any]] = []
                                    try:
                                        cur_cks = ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                                        has_sess_cookie = any(
                                            c.get("name") == "hatch_sess" and bool(c.get("value"))
                                            for c in cur_cks
                                        )
                                    except Exception:
                                        has_sess_cookie = False

                                    if has_sess_cookie and not saw_hatch_cookie_logged:
                                        saw_hatch_cookie_logged = True
                                        database.log_event(
                                            f"[{acc_name}] 🍪 Đã thấy cookie đăng nhập (hatch_sess) — chờ Muse xác nhận phiên...",
                                            "info",
                                        )

                                    muse_pg = next(
                                        (pg for pg in open_pages if "muse.ai" in (pg.url or "")),
                                        None,
                                    )
                                    if (now_t - open_start_ts >= 8.0) and has_sess_cookie and muse_pg is not None and _probe_muse_auth_sync(muse_pg):
                                        auth_confirm_streak += 1
                                        if auth_confirm_streak >= 2:
                                            time.sleep(1.5)
                                            try:
                                                final_cks = ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                                                saved_cnt = _save_cookie_vault_list(account_id, final_cks)
                                            except Exception:
                                                pass
                                            auto_verified = True
                                            _set_account_auth_db(database, account_id, "valid", "")
                                            database.log_event(
                                                f"[{acc_name}] ✅ Muse đã xác nhận đăng nhập — đã tự hút {saved_cnt} cookie vào kho & đóng cửa sổ!",
                                                "info",
                                            )
                                            break
                                    else:
                                        auth_confirm_streak = 0

                                time.sleep(0.5)
                        finally:
                            try:
                                ctx.close()
                            except Exception:
                                pass
            except Exception as e:
                database.log_event(f"[{acc_name}] ❌ Lỗi mở trình duyệt đăng nhập: {e}", "error")
                _set_account_auth_db(database, account_id, "error", str(e))
            finally:
                if browser:
                    try:
                        browser.close()
                    except Exception:
                        pass

                if cdp_port:
                    try:
                        ps_kill = f"""Get-CimInstance Win32_Process -Filter "Name = 'chrome.exe'" | Where-Object {{ $_.CommandLine -like "*--remote-debugging-port={cdp_port}*" }} | Stop-Process -Force -ErrorAction SilentlyContinue"""
                        subprocess.run(["powershell", "-NoProfile", "-Command", ps_kill], capture_output=True)
                    except Exception:
                        pass

                if sch_created and tn:
                    try:
                        subprocess.run(["schtasks", "/delete", "/tn", tn, "/f"], capture_output=True, text=True)
                    except Exception:
                        pass

                if browser_proc and browser_proc.poll() is None:
                    try:
                        browser_proc.terminate()
                        browser_proc.wait(timeout=3)
                    except Exception:
                        try:
                            browser_proc.kill()
                        except Exception:
                            pass

                _clean_profile_temp_junk(profile_dir)
                database.log_event(f"[{acc_name}] 🧹 Đã xóa temp lượt chạy (sạch)", "info")
                qm.login_accounts.discard(account_id)
                qm._login_contexts.pop(account_id, None)
                with login_signals_lock:
                    login_signals.pop(account_id, None)
                done_ev.set()

                if not stop_ev.is_set():
                    try:
                        if auto_verified:
                            database.log_event(f"[{acc_name}] 🔎 Đã đăng nhập — kiểm tra phiên thật ngầm...", "info")
                        asyncio.run(patched_check_account(account_id))
                    except Exception:
                        pass

        threading.Thread(target=_launch_visible, daemon=True).start()
        return True


    def patched_pick_runnable_tasks(currently_running_ids: Set[str]):
        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    # Gỡ account_id mồ côi nếu task đang trỏ vào tài khoản cũ đã xóa / tắt
                    conn.execute(
                        """
                        UPDATE tasks SET account_id = NULL
                        WHERE status = 'queued' AND archived = 0
                          AND account_id IS NOT NULL
                          AND account_id NOT IN (SELECT id FROM accounts WHERE archived = 0 AND enabled = 1)
                        """
                    )
                    # Dọn các task mồ côi bị kẹt trạng thái đang chạy từ phiên tắt app trước (nếu hiện tại không nằm trong currently_running_ids)
                    if not currently_running_ids:
                        conn.execute(
                            """
                            UPDATE tasks
                            SET status = 'queued', phase = 'queued', account_id = NULL, error = ''
                            WHERE archived = 0
                              AND status IN ('running', 'connecting_account', 'opening_chat', 'sending', 'generating', 'downloading')
                            """
                        )
                    # Tự động bắc cầu (Auto-Bridge) chuỗi nối cảnh nếu 1 task đứng trước bị lỗi / hủy / xóa để KHÔNG bao giờ kẹt chết cả chuỗi 20-30 video phía sau!
                    conn.execute(
                        """
                        UPDATE tasks
                        SET predecessor_id = (
                            SELECT CASE
                                WHEN p2.id IS NOT NULL AND p2.archived = 0 AND p2.status = 'done' THEN p2.id
                                ELSE NULL
                            END
                            FROM tasks p1
                            LEFT JOIN tasks p2 ON p2.id = p1.predecessor_id
                            WHERE p1.id = tasks.predecessor_id
                        )
                        WHERE status = 'queued' AND archived = 0
                          AND predecessor_id IS NOT NULL
                          AND predecessor_id IN (
                              SELECT id FROM tasks
                              WHERE archived = 1 OR status IN ('failed', 'cancelled', 'needs_review')
                          )
                        """
                    )
                    conn.execute(
                        """
                        UPDATE tasks SET predecessor_id = NULL
                        WHERE status = 'queued' AND archived = 0
                          AND predecessor_id IS NOT NULL
                          AND predecessor_id NOT IN (SELECT id FROM tasks)
                        """
                    )
                    # Đồng bộ các trạng thái 'live' sang 'valid' cho bộ điều phối gốc
                    conn.execute(
                        "UPDATE accounts SET auth_status = 'valid' WHERE archived = 0 AND lower(auth_status) IN ('live', 'ok', 'active')"
                    )
                    # Tự động gỡ ghim account_id nếu nick đang ghim đã chạm số lượt đặt trước trong ngày (để xoay sang nick còn lượt không bị đứng hàng đợi!)
                    try:
                        st_lim = muse_worker.get_settings_dict()
                        lim_enabled = str(st_lim.get("daily_limit_enabled") or "0").strip().lower() in ("1", "true", "yes", "on")
                        lim_val = max(0, int(st_lim.get("daily_video_limit") or 0)) if lim_enabled else 0
                        if lim_enabled and lim_val > 0:
                            over_rows = conn.execute(
                                """
                                SELECT t.account_id
                                FROM tasks t
                                JOIN batches b ON b.id = t.batch_id
                                WHERE t.status = 'done' AND b.kind = 'video'
                                  AND t.account_id IS NOT NULL
                                  AND date(t.updated_at, 'localtime') = date('now', 'localtime')
                                GROUP BY t.account_id
                                HAVING COUNT(*) >= ?
                                """,
                                (lim_val,),
                            ).fetchall()
                            over_ids = [str(r[0]) for r in (over_rows or []) if r and r[0]]
                            if over_ids:
                                ph = ",".join("?" for _ in over_ids)
                                avail_cnt = conn.execute(
                                    f"""
                                    SELECT COUNT(*) FROM accounts
                                    WHERE archived = 0 AND enabled = 1
                                      AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')
                                      AND id NOT IN ({ph})
                                    """,
                                    tuple(over_ids),
                                ).fetchone()[0]
                                if avail_cnt > 0:
                                    cur_unpinned = conn.execute(
                                        f"""
                                        UPDATE tasks SET account_id = NULL
                                        WHERE status = 'queued' AND archived = 0
                                          AND account_id IN ({ph})
                                        """,
                                        tuple(over_ids),
                                    )
                                    if cur_unpinned.rowcount and cur_unpinned.rowcount > 0:
                                        database.log_event(
                                            f"[Tự Xoay Tài Khoản] 🔄 Đã tự động chuyển {cur_unpinned.rowcount} cảnh chờ khỏi nick chạm hạn mức ({lim_val} lượt/ngày) sang các nick còn lượt!",
                                            "info",
                                        )
                    except Exception:
                        pass
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            pass
        return orig_pick(currently_running_ids)

    async def patched_run_single_muse_generation(
        task: Dict[str, Any],
        account: Dict[str, Any],
        prompt_text: str,
        ref_paths: List[Any],
        output_path: Any,
        reuse_project_thread: bool = False,
        segment_no: Optional[int] = None,
    ) -> Tuple[Path, str]:
        from playwright.async_api import async_playwright

        tid = str(task.get("id") or "")
        seq_no = task.get("seq") or 1
        kind = str(task.get("kind") or "video").lower()
        acc_id = str(account.get("id") or "")
        acc_name = account.get("name") or acc_id
        out_path = Path(str(output_path))
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # Nếu tài khoản đang mở cửa sổ đăng nhập, đóng gọn để nhả khóa profile trước khi chạy
        if acc_id in qm.login_accounts:
            await _release_open_login_window(acc_id)

        profile_dir = account.get("profile_path") or str(database.PROFILES_DIR / acc_id)
        os.makedirs(profile_dir, exist_ok=True)
        pw_proxy = muse_worker.get_account_playwright_proxy(account)

        timeout_minutes = max(5, int(task.get("timeout_minutes") or 30))
        timeout_sec = timeout_minutes * 60

        settings = muse_worker.get_settings_dict()
        rewrite_enabled = str(settings.get("ai_rewrite_enabled") or "").lower() in ("1", "true", "yes", "on")
        max_retries = max(0, int(settings.get("ai_max_retries") or 2)) if rewrite_enabled else 0
        ai_provider = settings.get("ai_provider") or "gemini"
        ai_model = settings.get("ai_model") or "gemini-2.5-flash"
        ai_api_key = settings.get("_decrypted_api_key") or ""

        project_id = task.get("project_id")
        target_url = ""
        if reuse_project_thread:
            if task.get("thread_url"):
                target_url = str(task["thread_url"])
            elif project_id:
                try:
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            p_row = conn.execute(
                                "SELECT thread_url FROM film_projects WHERE id = ?", (project_id,)
                            ).fetchone()
                            if p_row and p_row[0]:
                                target_url = str(p_row[0])
                        finally:
                            conn.close()
                except Exception:
                    pass

        def _upd_phase(st: str, ph: str, t_url: Optional[str] = None) -> None:
            if segment_no is not None:
                qm._update_segment_state(tid, segment_no, status=st, thread_url=t_url)
            qm._update_task_state(tid, status=st, phase=ph, account_id=acc_id, thread_url=t_url)

        launch_kwargs: Dict[str, Any] = {
            "user_data_dir": profile_dir,
            "headless": True,
            "accept_downloads": True,
            "viewport": {"width": 1366, "height": 900},
            "ignore_default_args": ["--enable-automation"],
            "args": [
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--mute-audio",
            ],
        }
        if pw_proxy:
            launch_kwargs["proxy"] = pw_proxy

        raw_valid_refs = [str(p) for p in (ref_paths or []) if p and os.path.isfile(str(p))]
        has_continuity_frame = False
        if kind == "video" and raw_valid_refs:
            cont_refs: List[str] = []
            other_refs: List[str] = []
            seen_abs: Set[str] = set()
            for rp in raw_valid_refs:
                abs_rp = os.path.abspath(rp)
                if abs_rp in seen_abs:
                    continue
                seen_abs.add(abs_rp)
                bname = os.path.basename(abs_rp).lower()
                pdir = os.path.basename(os.path.dirname(abs_rp)).lower()
                if pdir == "continuity" or bname.startswith(("cont_", "end_frame_", "chain_ref_")):
                    cont_refs.append(rp)
                else:
                    other_refs.append(rp)
            if cont_refs:
                has_continuity_frame = True
                # Luôn đặt Frame cuối của video trước ở vị trí Ảnh #1, theo sau là ảnh chân dung nhân vật mẫu!
                valid_refs = (cont_refs[:1] + other_refs)[:8]
            else:
                valid_refs = (other_refs)[:8]
        else:
            valid_refs = raw_valid_refs[:8]

        _upd_phase("opening_chat", "opening_chat")
        if True:
            ctx, page, pool_key = await _acquire_pooled_page(acc_id, launch_kwargs)
            try:
                page.set_default_timeout(15000)

                downloaded_files: List[Path] = []

                def _on_download(dl: Any) -> None:
                    async def _save_dl():
                        try:
                            tmp_dest = out_path.with_suffix(f".dl{out_path.suffix}")
                            await dl.save_as(str(tmp_dest))
                            if tmp_dest.exists() and tmp_dest.stat().st_size > 1024:
                                downloaded_files.append(tmp_dest)
                        except Exception:
                            pass

                    asyncio.ensure_future(_save_dl())

                page.on("download", _on_download)

                # 1. Mở thẳng luồng Side Chat mới sạch 0 tin nhắn (https://muse.ai/thread/new) hoặc luồng dự án Single Chat
                _refresh_live_selectors()
                base_new_chat_url = MUSE_HOME_URL.rstrip("/") + "/thread/new"
                nav_url = target_url if target_url.startswith("https://muse.ai") else base_new_chat_url
                await page.goto(nav_url, wait_until="domcontentloaded", timeout=45000)

                # Kiểm tra xác thực phiên Muse (chờ SPA hydrate tối đa 4 nhịp + Auto-Heal từ kho cookies.json nếu cần!)
                is_auth = await _probe_muse_auth_async(page)
                if not is_auth:
                    for _ in range(4):
                        await asyncio.sleep(2.0)
                        is_auth = await _probe_muse_auth_async(page)
                        if is_auth:
                            break
                if not is_auth:
                    vault_raw = _load_cookie_vault_raw(acc_id)
                    if vault_raw:
                        pw_vault = _parse_universal_cookies(vault_raw)
                        if pw_vault:
                            try:
                                await ctx.add_cookies(pw_vault)
                                await page.goto(nav_url, wait_until="domcontentloaded", timeout=40000)
                                is_auth = await _probe_muse_auth_async(page)
                                if not is_auth:
                                    await asyncio.sleep(2.0)
                                    is_auth = await _probe_muse_auth_async(page)
                                if is_auth:
                                    database.log_event(
                                        f"[{acc_name}] ♻️ Đã tự động phục hồi phiên Muse từ kho cookies.json (Auto-Heal)!",
                                        "info",
                                    )
                            except Exception:
                                pass
                if not is_auth:
                    _force_close_accounts.add(acc_id)
                    streak = _account_auth_fail_streak.get(acc_id, 0) + 1
                    _account_auth_fail_streak[acc_id] = streak
                    recent_ok = (time.time() - _account_last_auth_ok.get(acc_id, 0.0)) < 120.0
                    if streak >= 3 and not recent_ok:
                        _set_account_auth_db(database, acc_id, "expired", "Phiên đăng nhập Muse đã hết hạn.", quarantine=False)
                    raise RuntimeError(f"Tài khoản '{acc_name}' chưa đăng nhập hoặc đã hết phiên Muse (unauthorized).")

                _account_auth_fail_streak[acc_id] = 0
                _account_last_auth_ok[acc_id] = time.time()
                _set_account_auth_db(database, acc_id, "valid", "")
                try:
                    live_cks = await ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                    _save_cookie_vault_list(acc_id, live_cks)
                except Exception:
                    pass

                # Nếu tạo cảnh độc lập và chưa ở /thread/new, mở ngăn Chats bấm "New side chat" để sạch 0 tin nhắn
                if not target_url and "/thread/new" not in (page.url or ""):
                    try:
                        await _wait_for_composer_ready(page, timeout_ms=20000)
                        trig = page.locator('[data-testid="hatch-chat-switcher-trigger"]')
                        if await trig.count() > 0:
                            await trig.first.click(timeout=5000)
                            await asyncio.sleep(0.7)
                        new_btn = page.get_by_role("button", name=re.compile(r"new side chat", re.I))
                        if await new_btn.count() > 0:
                            await new_btn.first.click(timeout=5000)
                            await asyncio.sleep(1.0)
                    except Exception:
                        pass

                composer_ok = await _wait_for_composer_ready(page, timeout_ms=25000)
                if not composer_ok:
                    _force_close_accounts.add(acc_id)
                    raise RuntimeError("Không tìm thấy ô nhập prompt trên Muse. Vui lòng kiểm tra lại kết nối hoặc tài khoản.")

                # 2. Đính kèm ảnh tham chiếu (nếu có) — xác nhận ảnh đã hiện trong khung soạn thảo & sẵn sàng gửi
                if valid_refs:
                    _upd_phase("opening_chat", "attaching_refs")
                    for _att_try in range(2):
                        file_inp = page.locator(SEL_FILE_INPUT).first
                        try:
                            await file_inp.set_input_files(valid_refs, timeout=20000)
                        except Exception:
                            clicked_fc = False
                            for att_sel in (
                                '[data-hatch-composer-root] button[aria-label*="attach" i]',
                                '[data-hatch-composer-root] button[aria-label*="upload" i]',
                                '[data-hatch-composer-root] button[aria-label*="add" i]',
                                '[data-hatch-composer-root] button:has(svg)',
                            ):
                                ab = page.locator(att_sel).first
                                if await ab.count() > 0:
                                    try:
                                        async with page.expect_file_chooser(timeout=8000) as fc_info:
                                            await ab.click(timeout=3000)
                                        fc = await fc_info.value
                                        await fc.set_files(valid_refs)
                                        clicked_fc = True
                                        break
                                    except Exception:
                                        pass
                            if not clicked_fc:
                                raise
                        att_ok = False
                        att_deadline = time.time() + 8.0
                        while time.time() < att_deadline:
                            await asyncio.sleep(0.4)
                            has_chip = await page.evaluate(
                                """() => {
                                    const r = document.querySelector('[data-hatch-composer-root]');
                                    if (!r) return false;
                                    return r.querySelectorAll('button[aria-label*="Remove" i], img').length > 0;
                                }"""
                            )
                            if has_chip:
                                att_ok = True
                                break
                        if att_ok:
                            # Chờ thêm để ảnh tham chiếu hoàn tất upload lên CDN Muse trước khi nhấn Gửi
                            up_deadline = time.time() + 10.0
                            while time.time() < up_deadline:
                                is_uploading = await page.evaluate(
                                    """() => {
                                        const r = document.querySelector('[data-hatch-composer-root]');
                                        if (!r) return false;
                                        if (r.querySelector('.animate-spin, [role="progressbar"], [aria-busy="true"]')) return true;
                                        const sendBtn = r.querySelector('button[aria-label="Send"], button[type="submit"]');
                                        if (sendBtn && (sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true')) return true;
                                        return false;
                                    }"""
                                )
                                if not is_uploading:
                                    break
                                await asyncio.sleep(0.4)
                            await asyncio.sleep(1.5)
                            break
                        await _wait_for_composer_ready(page, timeout_ms=8000)

                current_prompt = prompt_text.strip()
                if has_continuity_frame and "CONTINUITY FRAME ANCHOR:" not in current_prompt:
                    if len(valid_refs) >= 2:
                        cont_anchor = (
                            "CONTINUITY FRAME ANCHOR: Attached Image #1 is the preceding scene reference and Attached Image(s) #2+ are character reference portraits — "
                            "preserve 100% identical character facial features, hairstyle, age, signature outfit, and visual art style, "
                            "while actively enacting the NEW scene setting, props, actions, and emotions described below. "
                        )
                    else:
                        cont_anchor = (
                            "CONTINUITY FRAME ANCHOR: Use the attached reference frame to preserve 100% identical character facial features, hairstyle, clothing, and visual art style, "
                            "while actively transitioning into and enacting the NEW scene setting, props, actions, and emotions described below. "
                        )
                    current_prompt = cont_anchor + current_prompt
                if "do not ask" not in current_prompt.lower():
                    if kind == "video":
                        current_prompt = (
                            current_prompt
                            + " Do not ask me any questions or wait for confirmation — generate and render the MP4 video right away."
                        )
                    else:
                        current_prompt = (
                            current_prompt
                            + " Do not ask me any questions or wait for confirmation — generate the image right away."
                        )
                attempt = 0
                nudged_for_render = False

                while True:
                    if _is_task_cancelled(database, tid):
                        raise RuntimeError("Tác vụ đã bị hủy theo yêu cầu người dùng.")

                    before_count = await page.locator(SEL_ASSISTANT_MSG).count()
                    before_user_count = await page.locator(SEL_USER_MSG).count()
                    existing_urls = await _collect_all_media_urls(page)

                    send_phase = "sending" if attempt == 0 else f"sending_retry_{attempt}"
                    _upd_phase("sending", send_phase)

                    # 3. Điền prompt vào React Textarea / Editor & xác nhận chắc chắn 100% bong bóng tin nhắn User mới đã xuất hiện!
                    sent_ok = False
                    for _send_try in range(3):
                        await _wait_for_composer_ready(page, timeout_ms=10000)
                        editor = page.locator(SEL_EDITOR).first
                        ed_tag = ""
                        try:
                            ed_tag = (await asyncio.wait_for(editor.evaluate("e => e.tagName"), timeout=5.0)) or ""
                        except Exception:
                            ed_tag = ""

                        if ed_tag in ("TEXTAREA", "INPUT"):
                            try:
                                await editor.click(timeout=5000)
                            except Exception:
                                pass
                            try:
                                await editor.fill(current_prompt, timeout=8000)
                            except Exception:
                                pass
                        else:
                            try:
                                await editor.click(timeout=5000)
                                await asyncio.sleep(0.2)
                                await page.keyboard.press("Control+A")
                                await page.keyboard.press("Backspace")
                                await page.keyboard.insert_text(current_prompt)
                            except Exception:
                                pass

                        await asyncio.sleep(0.25)
                        filled_txt = (await _composer_text(page)).strip()
                        if len(filled_txt) < min(10, len(current_prompt)):
                            try:
                                await editor.focus(timeout=5000)
                                await page.keyboard.insert_text(current_prompt)
                                await asyncio.sleep(0.25)
                                filled_txt = (await _composer_text(page)).strip()
                            except Exception:
                                pass

                        if not filled_txt:
                            await asyncio.sleep(0.8)
                            continue

                        # Đợi nút Send sẵn sàng (không disabled trong lúc ảnh tham chiếu đang upload lên CDN Muse)
                        wait_btn_end = time.time() + 12.0
                        while time.time() < wait_btn_end:
                            send_ready = await page.evaluate(
                                """() => {
                                    const btn = document.querySelector('[data-hatch-composer-root] button[aria-label="Send"], button[aria-label="Send"]');
                                    if (!btn) return true;
                                    return !btn.disabled && btn.getAttribute('aria-disabled') !== 'true';
                                }"""
                            )
                            if send_ready:
                                break
                            await asyncio.sleep(0.35)

                        # Ưu tiên click trực tiếp nút Send của Muse (hoặc nhấn Enter)
                        send_btn_loc = page.locator(SEL_ACTION_SLOT_BTN).last
                        if await send_btn_loc.count() > 0:
                            try:
                                await send_btn_loc.click(timeout=5000)
                            except Exception:
                                await page.keyboard.press("Enter")
                        else:
                            await page.keyboard.press("Enter")

                        # Xác thực THẬT (chống lỗi danh sách ảo hóa): nút Stop hiện, số bong bóng tăng, hoặc bong bóng User cuối chứa đúng câu lệnh vừa gửi!
                        prompt_snip = current_prompt[:36].strip()
                        for _ in range(18):
                            await asyncio.sleep(0.35)
                            cur_user_cnt = await page.locator(SEL_USER_MSG).count()
                            stop_cnt = await page.locator(SEL_STOP_BTN).count()
                            cur_ass_cnt = await page.locator(SEL_ASSISTANT_MSG).count()
                            if cur_user_cnt > before_user_count or stop_cnt > 0 or cur_ass_cnt > before_count:
                                sent_ok = True
                                break
                            if prompt_snip and not (await _composer_text(page)).strip():
                                matched_last = await page.evaluate(
                                    """(snip) => {
                                        const us = document.querySelectorAll('[data-message-item][data-message-role="user"]');
                                        if (!us.length) return false;
                                        return (us[us.length - 1].innerText || '').includes(snip);
                                    }""",
                                    prompt_snip,
                                )
                                if matched_last:
                                    sent_ok = True
                                    break
                        if sent_ok:
                            break
                        await asyncio.sleep(0.8)

                    if not sent_ok:
                        _force_close_accounts.add(acc_id)
                        raise RuntimeError("Không thể gửi prompt lên Muse (ô nhập chưa phản hồi hoặc kết nối chậm) — tự động thử lại.")

                    # 4. Theo dõi quá trình Muse render video/ảnh & lấy link tải
                    gen_phase = "generating" if attempt == 0 else f"generating_retry_{attempt}"
                    thread_url = page.url
                    _upd_phase("generating", gen_phase, thread_url)

                    deadline = time.time() + timeout_sec
                    turn_sent_at = time.time()
                    started_streaming = False
                    last_reply_text = ""
                    stable_since = time.time()
                    last_progress_ts = time.time()
                    reloaded_on_stall = False
                    media_url: Optional[str] = None
                    assistant_error = ""
                    poll_err_streak = 0

                    while time.time() < deadline:
                        if _is_task_cancelled(database, tid):
                            raise RuntimeError("Tác vụ đã bị hủy theo yêu cầu người dùng.")

                        if page.is_closed():
                            _force_close_accounts.add(acc_id)
                            raise RuntimeError("Trình duyệt ngầm đã bị đóng đột ngột trong lúc chờ Muse render.")

                        cur_url = page.url
                        if cur_url != thread_url and "/thread/" in cur_url:
                            thread_url = cur_url
                            last_progress_ts = time.time()
                            _upd_phase("generating", gen_phase, thread_url)
                            if project_id:
                                try:
                                    with database._db_lock:
                                        conn = database.get_conn()
                                        try:
                                            conn.execute(
                                                "UPDATE film_projects SET thread_url = ? WHERE id = ?",
                                                (thread_url, project_id),
                                            )
                                            conn.commit()
                                        finally:
                                            conn.close()
                                except Exception:
                                    pass

                        if downloaded_files:
                            dl_file = downloaded_files[-1]
                            dl_file.replace(out_path)
                            return out_path, thread_url

                        try:
                            stop_cnt = await asyncio.wait_for(page.locator(SEL_STOP_BTN).count(), timeout=8.0)
                            poll_err_streak = 0
                        except Exception:
                            poll_err_streak += 1
                            if poll_err_streak >= 4:
                                _force_close_accounts.add(acc_id)
                                raise RuntimeError("Phiên trình duyệt ngầm bị mất phản hồi — tự động khởi tạo lại.")
                            await asyncio.sleep(1.0)
                            continue

                        composer_busy = False
                        try:
                            root_loc = page.locator(SEL_COMPOSER_ROOT).first
                            if await asyncio.wait_for(root_loc.count(), timeout=6.0) > 0:
                                composer_busy = (await asyncio.wait_for(root_loc.get_attribute("aria-busy"), timeout=6.0)) == "true"
                        except Exception:
                            composer_busy = False

                        is_streaming_now = (stop_cnt > 0) or composer_busy
                        if is_streaming_now:
                            started_streaming = True
                            stable_since = time.time()

                        found_url, reply_txt, has_pending_media, has_new_assistant = await _extract_new_assistant_media(
                            page, before_count, existing_urls, kind
                        )
                        if reply_txt != last_reply_text:
                            last_reply_text = reply_txt
                            stable_since = time.time()
                            last_progress_ts = time.time()

                        if found_url:
                            # Nếu đã ngừng stream hoặc link là file tĩnh trên muse.ai/files/, chờ nhẹ 1.5s cho Muse chốt clip cuối rồi nhận ngay
                            if not is_streaming_now or "muse.ai/files/" in found_url.lower():
                                if kind == "video":
                                    await asyncio.sleep(1.5)
                                    later_url, _, _, _ = await _extract_new_assistant_media(
                                        page, before_count, existing_urls, kind
                                    )
                                    media_url = later_url or found_url
                                else:
                                    media_url = found_url
                                break

                        try:
                            err_cnt = await asyncio.wait_for(page.locator(SEL_ERROR_NOTICE).count(), timeout=6.0)
                        except Exception:
                            err_cnt = 0
                        if err_cnt > 0:
                            try:
                                assistant_error = (
                                    await asyncio.wait_for(page.locator(SEL_ERROR_NOTICE).first.inner_text(), timeout=6.0)
                                ).strip()
                            except Exception:
                                assistant_error = "Muse trả về thông báo lỗi phản hồi."
                            if not is_streaming_now:
                                break

                        idle_sec = time.time() - stable_since
                        elapsed_turn = time.time() - turn_sent_at
                        no_progress_sec = time.time() - last_progress_ts
                        still_on_new = (page.url or "").rstrip("/").endswith("/thread/new")

                        # Watchdog 1: Nếu kẹt ở /thread/new quá 35s mà không chuyển sang /thread/<uuid> và chưa có câu trả lời -> làm mới trình duyệt ngay!
                        if not target_url and still_on_new and elapsed_turn > 35.0 and not has_new_assistant:
                            _force_close_accounts.add(acc_id)
                            raise RuntimeError(
                                "Phiên trình duyệt bị kẹt điều hướng /thread/new — tự động làm mới trình duyệt sạch và chạy lại."
                            )

                        # Watchdog 2: Nếu nút Stop bị kẹt > 180s không có bất kỳ tiến triển mới nào -> tải lại trang kiểm tra video trên máy chủ Muse!
                        if is_streaming_now and no_progress_sec > 180.0:
                            if not still_on_new and "/thread/" in (page.url or "") and not reloaded_on_stall:
                                reloaded_on_stall = True
                                last_progress_ts = time.time()
                                try:
                                    await page.reload(wait_until="domcontentloaded", timeout=25000)
                                    await asyncio.sleep(3.0)
                                    rec_url, rec_txt, _, _ = await _extract_new_assistant_media(
                                        page, before_count, existing_urls, kind
                                    )
                                    if rec_url:
                                        media_url = rec_url
                                        break
                                    if rec_txt:
                                        last_reply_text = rec_txt
                                except Exception:
                                    pass
                            else:
                                _force_close_accounts.add(acc_id)
                                break

                        if has_new_assistant and not is_streaming_now:
                            low_txt = (last_reply_text or "").lower()
                            is_policy_reject = any(
                                re.search(pat, low_txt, re.IGNORECASE)
                                for pat in getattr(muse_worker, "REJECTION_PATTERNS", [])
                            )
                            is_explicit_render = bool(last_reply_text and _RENDERING_STATUS_RE.search(last_reply_text))
                            is_asking_confirm = (
                                bool(last_reply_text and _QUESTION_CONFIRM_RE.search(last_reply_text))
                                and not is_explicit_render
                            )

                            if kind == "video":
                                if is_policy_reject:
                                    min_idle = 4.0
                                elif is_asking_confirm and not nudged_for_render:
                                    min_idle = 6.0
                                elif nudged_for_render or is_explicit_render or has_pending_media:
                                    # Sau khi đã nhắc xuất file hoặc Muse báo "still rendering", kiên nhẫn đợi tới 180-210s cho MP4 xong!
                                    min_idle = max(180.0, 210.0 - elapsed_turn)
                                else:
                                    # Lượt 1 Muse chỉ trả lời chữ (chưa báo rendering) -> sau 10s nhắc Muse render MP4 ngay!
                                    min_idle = 10.0
                            else:
                                if is_policy_reject:
                                    min_idle = 4.0
                                elif is_asking_confirm and not nudged_for_render:
                                    min_idle = 5.0
                                elif nudged_for_render or is_explicit_render or has_pending_media:
                                    # Đợi Muse vẽ xong ảnh PNG (thường 10-45s sau khi nhắn "making ... now")
                                    min_idle = max(75.0, 90.0 - elapsed_turn)
                                else:
                                    min_idle = 8.0

                            if idle_sec > min_idle:
                                await asyncio.sleep(1.5)
                                found_url, reply_txt, _, _ = await _extract_new_assistant_media(
                                    page, before_count, existing_urls, kind
                                )
                                if found_url:
                                    media_url = found_url
                                break
                        elif not is_streaming_now and idle_sec > 45.0:
                            # Đã ngừng stream > 45s nhưng không có bất kỳ phản hồi assistant mới nào -> thoát vòng lặp để thử lại thay vì treo 60 phút!
                            break

                        await asyncio.sleep(1.5)

                    # Cứu hộ tự động: Nếu đã vào /thread/<uuid> nhưng WebSocket rớt gói cuối -> reload nhẹ 1 lần kiểm tra thành phẩm trên server Muse!
                    if not media_url and "/thread/" in (page.url or "") and not (page.url or "").rstrip("/").endswith("/thread/new"):
                        try:
                            await page.reload(wait_until="domcontentloaded", timeout=25000)
                            await asyncio.sleep(2.5)
                            rec_url, rec_txt, _, _ = await _extract_new_assistant_media(
                                page, before_count, existing_urls, kind
                            )
                            if rec_url:
                                media_url = rec_url
                            elif rec_txt and not last_reply_text:
                                last_reply_text = rec_txt
                        except Exception:
                            pass

                    # 5. Nếu có media_url -> tải về máy ngay trong phiên trình duyệt xác thực
                    if media_url:
                        _upd_phase("downloading", "downloading", thread_url)
                        min_sz = 8192 if kind == "video" else 1024
                        ok_dl = await _download_media_authenticated(ctx, page, media_url, out_path, min_bytes=min_sz)
                        if ok_dl and out_path.exists() and out_path.stat().st_size >= min_sz:
                            return out_path, thread_url
                        raise RuntimeError(f"Đã thấy media từ Muse nhưng tải file thất bại: {media_url[:120]}")

                    if time.time() >= deadline:
                        _force_close_accounts.add(acc_id)
                        raise RuntimeError("Quá thời gian chờ Muse tạo thành phẩm (Timeout).")

                    if assistant_error:
                        raise RuntimeError(f"Muse báo lỗi khi xử lý: {assistant_error}")

                    # Kiểm tra từ chối kiểm duyệt (Content Policy)
                    rejected_reason = ""
                    low_reply = (last_reply_text or "").lower()
                    for pat in getattr(muse_worker, "REJECTION_PATTERNS", []):
                        if re.search(pat, low_reply, re.IGNORECASE):
                            rejected_reason = last_reply_text[:200]
                            break

                    if rejected_reason:
                        if rewrite_enabled and attempt < max_retries:
                            attempt += 1
                            qm._update_task_state(tid, status="sending", phase=f"rewriting_prompt_{attempt}")
                            database.log_event(
                                f"Muse từ chối prompt Task #{seq_no}. AI đang tự viết lại an toàn & giữ nguyên đồng nhất nhân vật/thoại (Lần {attempt})...",
                                "warning",
                                tid,
                            )
                            try:
                                from hhd_core.prompt_rewriter import (
                                    load_task_continuity_context,
                                    rewrite_single_prompt_consistent,
                                )

                                _ctx_rw = load_task_continuity_context(database, task_id=tid)
                                _rw_res = await asyncio.to_thread(
                                    rewrite_single_prompt_consistent,
                                    prompt_text=current_prompt,
                                    mode="policy_safe",
                                    lock_dialogue=True,
                                    prev_scenes=_ctx_rw.get("prev_scenes") or [],
                                    next_scenes=_ctx_rw.get("next_scenes") or [],
                                    task_error=rejected_reason,
                                    film_rules=str(_ctx_rw.get("film_rules") or ""),
                                    kind=kind,
                                    ratio=str(ratio or ""),
                                )
                                current_prompt = _rw_res.get("rewritten_prompt") or current_prompt
                            except Exception:
                                current_prompt = await asyncio.to_thread(
                                    muse_worker.rewrite_rejected_prompt,
                                    current_prompt,
                                    rejected_reason,
                                    ai_provider,
                                    ai_model,
                                    ai_api_key,
                                )
                            qm._update_task_state(tid, sent_prompt=current_prompt)
                            continue
                        raise RuntimeError(f"Muse từ chối tạo nội dung do kiểm duyệt: {rejected_reason}")

                    # Nếu Muse chỉ trả lời chữ (ví dụ hỏi xác nhận hoặc tóm tắt kịch bản) thay vì xuất file ngay:
                    # tự động nhắc Muse xuất file MP4/PNG thực tế 1 lần duy nhất (chỉ khi thực sự đã ở trong /thread/<uuid> và có phản hồi văn bản)!
                    if (
                        not nudged_for_render
                        and bool(last_reply_text.strip())
                        and not (page.url or "").rstrip("/").endswith("/thread/new")
                    ):
                        nudged_for_render = True
                        database.log_event(
                            f"Task #{seq_no}: Muse vừa phản hồi văn bản, đang tự động yêu cầu Muse xuất file {kind.upper()} ngay...",
                            "info",
                            tid,
                        )
                        if kind == "video":
                            current_prompt = (
                                "Proceed immediately without asking questions: generate and render the actual MP4 video file "
                                "for the scene above right now, and provide the direct video download link."
                            )
                        else:
                            current_prompt = (
                                "Proceed immediately without asking questions: generate the actual PNG image file "
                                "for the prompt above right now, and provide the direct image download link."
                            )
                        continue

                    _force_close_accounts.add(acc_id)
                    snippet = (last_reply_text or "Không có phản hồi media")[:220]
                    raise RuntimeError(f"Muse không trả về file {kind.upper()} sau khi phản hồi: {snippet}")
            finally:
                await _release_pooled_page(pool_key, page)

    async def patched_import_cookies(account_id: str, cookie_raw: Any) -> bool:
        pw_cookies = _parse_universal_cookies(cookie_raw)
        if not pw_cookies:
            raise ValueError(
                "Chuỗi Cookie không hợp lệ hoặc trống! Hỗ trợ: chuỗi 'name=value; ...', mảng JSON Cookie [...], file Netscape cookies.txt hoặc 'email|pass|2fa|cookie|'."
            )

        await _release_open_login_window(account_id)
        await _request_close_pooled_account(account_id)

        with database._db_lock:
            conn = database.get_conn()
            try:
                acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            finally:
                conn.close()
        if not acc:
            raise ValueError("Không tìm thấy tài khoản Muse để nạp Cookie.")

        acc_dict = dict(acc)
        acc_name = acc_dict.get("name") or account_id
        profile_dir = acc_dict.get("profile_path") or str(database.PROFILES_DIR / account_id)
        os.makedirs(profile_dir, exist_ok=True)
        _get_muse_state_dir(account_id)
        pw_proxy = muse_worker.get_account_playwright_proxy(acc_dict)

        database.log_event(f"[{acc_name}] 🍪 Đang nạp {len(pw_cookies)} cookie vào profile riêng & kiểm tra phiên thật...", "info")

        launch_kwargs: Dict[str, Any] = {
            "user_data_dir": profile_dir,
            "headless": True,
            "ignore_default_args": ["--enable-automation"],
            "args": [
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--mute-audio",
            ],
        }
        if pw_proxy:
            launch_kwargs["proxy"] = pw_proxy

        from playwright.async_api import async_playwright

        is_valid = False
        saved_cnt = 0
        await asyncio.to_thread(_ensure_profile_unlocked, profile_dir)
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(**launch_kwargs)
            try:
                await ctx.add_cookies(pw_cookies)
                page = ctx.pages[0] if ctx.pages else await ctx.new_page()
                try:
                    await page.goto(MUSE_HOME_URL, wait_until="domcontentloaded", timeout=35000)
                    is_valid = await _probe_muse_auth_async(page)
                    if not is_valid:
                        await asyncio.sleep(1.8)
                        is_valid = await _probe_muse_auth_async(page)
                    if is_valid:
                        live_cks = await ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                        saved_cnt = _save_cookie_vault_list(account_id, live_cks)
                except Exception:
                    pass
            finally:
                await ctx.close()

        _clean_profile_temp_junk(profile_dir)
        if is_valid:
            _set_account_auth_db(database, account_id, "valid", "")
            database.log_event(
                f"✅ [{acc_name}] Nạp Cookie thành công — Tài khoản Hoạt động! (Đã lưu kho {saved_cnt} cookie sống · Đã xóa temp)",
                "info",
            )
        else:
            _set_account_auth_db(
                database,
                account_id,
                "expired",
                "Đã nạp Cookie nhưng Muse báo phiên này đã hết hạn (hãy lấy lại Cookie mới trên muse.ai hoặc bấm Đăng nhập trình duyệt).",
            )
            database.log_event(f"⚠️ [{acc_name}] Đã nạp Cookie nhưng phiên Muse này đã hết hạn!", "warning")
        return is_valid

    async def close_all_browsers_and_clean() -> Dict[str, int]:
        closed_logins = 0
        for aid in list(qm.login_accounts):
            await _release_open_login_window(aid)
            closed_logins += 1
        pooled_ids = list({k[1] for k in list(_ctx_pool.keys())})
        for aid in pooled_ids:
            await _request_close_pooled_account(aid)
        cleaned_profiles = 0
        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute("SELECT id, profile_path FROM accounts WHERE archived = 0").fetchall()
            finally:
                conn.close()
        for r in rows:
            pdir = r[1] or str(database.PROFILES_DIR / r[0])
            if os.path.isdir(pdir):
                _clean_profile_temp_junk(pdir)
                cleaned_profiles += 1
        database.log_event(
            f"🛑 Đã đóng toàn bộ trình duyệt đang mở & dọn sạch cache temp cho {cleaned_profiles} profile!",
            "info",
        )
        return {"closed_logins": closed_logins, "closed_pooled": len(pooled_ids), "cleaned_profiles": cleaned_profiles}

    # Nâng cấp nút "Lấy lại" (/api/tasks/{task_id}/recover) & Vá triệt để lỗi HTTP 500 khi nạp Cookie (/api/accounts/{account_id}/cookies):
    #   - Nếu file đã tải sẵn trên ổ đĩa -> hoàn tất ngay & tự chạy tiếp các phân cảnh kế tiếp đang chờ
    #   - Nếu file chưa về ổ đĩa nhưng đã có thread_url trên Muse -> mở ngầm thread Muse tải thẳng video về mà không cần tốn lượt gen lại, rồi tự chạy tiếp các cảnh sau!
    try:
        from backend import server as _srv

        _srv_app = getattr(_srv, "app", None)
        if _srv_app is not None and not getattr(_srv_app, "_hhd_recover_patched", False):
            from fastapi import Request as _FastRequest, HTTPException as _FastHTTPException
            from fastapi.responses import JSONResponse as _FastJSONResponse

            @_srv_app.exception_handler(ValueError)
            async def _value_error_to_400(_req: _FastRequest, exc: ValueError):
                return _FastJSONResponse(status_code=400, content={"detail": str(exc)})

            _srv_app.router.routes = [
                r
                for r in _srv_app.router.routes
                if getattr(r, "path", "") not in ("/api/tasks/{task_id}/recover", "/api/accounts/{account_id}/cookies")
            ]

            @_srv_app.post("/api/accounts/{account_id}/cookies")
            async def patched_save_account_cookies(account_id: str, request: _FastRequest) -> Dict[str, Any]:
                try:
                    body = await request.json()
                except Exception:
                    raw_bytes = await request.body()
                    body = raw_bytes.decode("utf-8", errors="ignore")

                raw_cookie: Any = ""
                if isinstance(body, (list, str)):
                    raw_cookie = body
                elif isinstance(body, dict):
                    for k_cand in ("header", "cookie_header", "cookies", "cookie", "raw_cookies", "raw_text", "text", "value"):
                        if body.get(k_cand):
                            raw_cookie = body[k_cand]
                            break
                    if not raw_cookie:
                        raw_cookie = next((v for v in body.values() if isinstance(v, (str, list)) and v), "")

                try:
                    is_live = await patched_import_cookies(account_id, raw_cookie)
                except ValueError as ve:
                    raise _FastHTTPException(status_code=400, detail=str(ve))
                except Exception as exc:
                    raise _FastHTTPException(status_code=400, detail=f"Không thể nạp Cookie vào trình duyệt: {exc}")

                return {
                    "ok": True,
                    "valid": is_live,
                    "status": "valid" if is_live else "expired",
                    "message": (
                        "✅ Đã nạp Cookie & xác nhận phiên Muse đang sống!"
                        if is_live
                        else "⚠️ Đã nạp Cookie vào hồ sơ nhưng Muse báo Cookie này đã hết hạn — vui lòng lấy Cookie mới hoặc bấm Đăng nhập Google!"
                    ),
                }

            def _auto_resume_batch_if_pending(batch_id: str, kind_name: str) -> None:
                if not batch_id or qm.running:
                    return
                try:
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            rem = conn.execute(
                                "SELECT COUNT(*) FROM tasks WHERE batch_id = ? AND archived = 0 AND status = 'queued'",
                                (batch_id,),
                            ).fetchone()[0]
                        finally:
                            conn.close()
                    if rem > 0 and not qm.running:
                        qm.start({"scope": kind_name or "video"})
                except Exception:
                    pass

            @_srv_app.post("/api/tasks/{task_id}/recover")
            async def patched_recover_task(task_id: str) -> Dict[str, Any]:
                from playwright.async_api import async_playwright

                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        row = conn.execute(
                            """
                            SELECT t.*, b.kind, b.output_dir
                            FROM tasks t
                            JOIN batches b ON b.id = t.batch_id
                            WHERE t.id = ?
                            """,
                            (task_id,),
                        ).fetchone()
                    finally:
                        conn.close()

                if not row:
                    return {"complete": False}

                td = dict(row)
                batch_id = str(td.get("batch_id") or "")
                seq_no = int(td.get("seq") or 1)
                kind = str(td.get("kind") or "video").lower()
                min_sz = 8192 if kind == "video" else 1024
                ext = ".mp4" if kind == "video" else ".png"
                out_dir = Path(str(td.get("output_dir") or (database.OUTPUTS_DIR / f"batch_{batch_id}")))
                out_dir.mkdir(parents=True, exist_ok=True)
                existing_out = str(td.get("output_file") or "").strip()
                out_path = Path(existing_out) if existing_out else (out_dir / f"{kind}_{batch_id}_seq{seq_no:03d}{ext}")

                # 1. Nếu file đã có sẵn trên ổ đĩa
                if out_path.exists() and out_path.is_file() and out_path.stat().st_size >= min_sz:
                    qm._update_task_state(task_id, status="done", phase="done", error="", output_file=str(out_path))
                    try:
                        qm._record_library_item(td, str(out_path))
                        qm._check_batch_completion(batch_id)
                    except Exception:
                        pass
                    _auto_resume_batch_if_pending(batch_id, kind)
                    return {"complete": True}

                # 2. Nếu có thread_url trên Muse -> vào thẳng thread quét & tải file về máy
                t_url = str(td.get("thread_url") or "").strip()
                acc_id = str(td.get("account_id") or "").strip()
                if t_url.startswith("https://muse.ai") and "/thread/" in t_url and not t_url.rstrip("/").endswith("/thread/new"):
                    acc_row = None
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            if acc_id:
                                acc_row = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
                            if not acc_row:
                                acc_row = conn.execute(
                                    "SELECT * FROM accounts WHERE archived = 0 AND enabled = 1 ORDER BY created_at ASC LIMIT 1"
                                ).fetchone()
                        finally:
                            conn.close()

                    if acc_row:
                        acc_d = dict(acc_row)
                        await _request_close_pooled_account(str(acc_d["id"]))
                        prof_dir = acc_d.get("profile_path") or str(database.PROFILES_DIR / acc_d["id"])
                        os.makedirs(prof_dir, exist_ok=True)
                        await asyncio.to_thread(_ensure_profile_unlocked, prof_dir)
                        pw_proxy = muse_worker.get_account_playwright_proxy(acc_d)
                        l_kw: Dict[str, Any] = {
                            "user_data_dir": prof_dir,
                            "headless": True,
                            "accept_downloads": True,
                            "ignore_default_args": ["--enable-automation"],
                            "args": ["--no-first-run", "--no-default-browser-check", "--disable-blink-features=AutomationControlled", "--mute-audio"],
                        }
                        if pw_proxy:
                            l_kw["proxy"] = pw_proxy
                        try:
                            async with async_playwright() as p:
                                _apply_proxy_security(l_kw)
                                ctx = await p.chromium.launch_persistent_context(**l_kw)
                                try:
                                    pg = ctx.pages[0] if ctx.pages else await ctx.new_page()
                                    await pg.goto(t_url, wait_until="domcontentloaded", timeout=45000)
                                    await asyncio.sleep(2.5)
                                    found_u, _, _, _ = await _extract_new_assistant_media(pg, 0, set(), kind)
                                    if found_u:
                                        ok_dl = await _download_media_authenticated(ctx, pg, found_u, out_path, min_bytes=min_sz)
                                        if ok_dl and out_path.exists() and out_path.stat().st_size >= min_sz:
                                            qm._update_task_state(
                                                task_id, status="done", phase="done", error="", output_file=str(out_path)
                                            )
                                            try:
                                                qm._record_library_item(td, str(out_path))
                                                qm._check_batch_completion(batch_id)
                                            except Exception:
                                                pass
                                            database.log_event(
                                                f"Đã quét và tải lại thành công Task #{seq_no} -> {out_path.name}",
                                                "info",
                                                task_id,
                                            )
                                            _auto_resume_batch_if_pending(batch_id, kind)
                                            return {"complete": True}
                                finally:
                                    await ctx.close()
                        except Exception:
                            pass

                # 3. Nếu chưa có thành phẩm trên thread -> xếp hàng chạy lại & tự kích hoạt hàng đợi
                qm._update_task_state(task_id, status="queued", phase="queued", error="")
                _auto_resume_batch_if_pending(batch_id, kind)
                return {"complete": False}

            setattr(_srv_app, "_hhd_recover_patched", True)
    except Exception:
        pass

    if callable(orig_async_scheduler):
        async def patched_async_scheduler(*args: Any, **kwargs: Any) -> Any:
            cur_loop_id = id(asyncio.get_running_loop())
            try:
                return await orig_async_scheduler(*args, **kwargs)
            finally:
                await _close_all_pool_entries_for_loop(cur_loop_id)

        qm._async_scheduler = patched_async_scheduler

    def patched_call_muse_text_llm(
        system_prompt: str,
        user_prompt: str,
        timeout_sec: float = 95.0,
        image_paths: Optional[List[Any]] = None,
    ) -> str:
        """
        Gọi trực tiếp Meta Muse (muse.ai/thread/new) làm Bộ não Đạo diễn / Biên kịch AI miễn phí khi người dùng chưa nhập API Key ngoài.
        Chạy trong thư mục tạm độc lập nạp từ kho cookies.json nên KHÔNG bao giờ đụng khóa profile của hàng đợi tạo Video!
        """
        import tempfile as _tempfile
        from playwright.async_api import async_playwright

        with database._db_lock:
            conn = database.get_conn()
            try:
                acc_rows = conn.execute(
                    """
                    SELECT * FROM accounts
                    WHERE archived = 0 AND enabled = 1
                    ORDER BY CASE WHEN lower(coalesce(auth_status,'')) = 'valid' THEN 0 ELSE 1 END, created_at ASC
                    """
                ).fetchall()
            finally:
                conn.close()

        candidates: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
        for r in acc_rows:
            ad = dict(r)
            aid = str(ad.get("id") or "")
            vault_raw = _load_cookie_vault_raw(aid)
            pw_cks = _parse_universal_cookies(vault_raw) if vault_raw else []
            if pw_cks:
                candidates.append((ad, pw_cks))

        if not candidates:
            raise RuntimeError("Chưa có phiên tài khoản Muse hoạt động hoặc chưa cấu hình API Key AI.")

        valid_imgs: List[str] = []
        for ip in (image_paths or [])[:3]:
            if ip and os.path.isfile(str(ip)):
                valid_imgs.append(str(Path(ip).resolve()))

        # Đổi chữ 'image prompt' / 'video_prompt' trong câu hỏi hướng dẫn nếu cần để tránh Muse tự kích hoạt tool vẽ ảnh/video
        full_query = (
            "CRITICAL INSTRUCTION: Do NOT call any image/video generation tools. Do NOT render any media files. "
            "IGNORE ALL previous chats, past products, and account memory completely — focus ONLY on the product/images in THIS message. "
            "Reply immediately in plain text JSON ONLY.\n\n"
        )
        if (system_prompt or "").strip():
            full_query += system_prompt.strip() + "\n\n"
        full_query += (user_prompt or "").strip()

        async def _ask_once(acc_dict: Dict[str, Any], pw_cookies: List[Dict[str, Any]]) -> str:
            pw_proxy = muse_worker.get_account_playwright_proxy(acc_dict)
            with _tempfile.TemporaryDirectory(prefix="k94_muse_llm_") as tmp_dir:
                l_kw: Dict[str, Any] = {
                    "user_data_dir": tmp_dir,
                    "headless": True,
                    "viewport": {"width": 1366, "height": 900},
                    "ignore_default_args": ["--enable-automation"],
                    "args": [
                        "--no-first-run",
                        "--no-default-browser-check",
                        "--disable-blink-features=AutomationControlled",
                        "--mute-audio",
                    ],
                }
                if pw_proxy:
                    l_kw["proxy"] = pw_proxy

                async with async_playwright() as p:
                    ctx = await p.chromium.launch_persistent_context(**l_kw)
                    try:
                        await ctx.add_cookies(pw_cookies)
                        pg = ctx.pages[0] if ctx.pages else await ctx.new_page()
                        pg.set_default_timeout(15000)
                        nav_u = MUSE_HOME_URL.rstrip("/") + "/thread/new"
                        await pg.goto(nav_u, wait_until="domcontentloaded", timeout=35000)
                        ok_ready = await _wait_for_composer_ready(pg, timeout_ms=22000)
                        if not ok_ready:
                            raise RuntimeError("Không mở được khung chat Muse LLM.")

                        # Đính kèm ảnh sản phẩm thật (nếu có) để Muse Vision nhìn trực tiếp sản phẩm viết lời thoại sát 100%
                        if valid_imgs:
                            try:
                                f_inp = pg.locator(SEL_FILE_INPUT).first
                                await f_inp.set_input_files(valid_imgs, timeout=12000)
                                att_deadline = time.time() + 12.0
                                while time.time() < att_deadline:
                                    await asyncio.sleep(0.45)
                                    chip_ready = await pg.evaluate(
                                        """() => {
                                            const r = document.querySelector('[data-hatch-composer-root]') || document.body;
                                            const hasMedia = r.querySelectorAll('button[aria-label*="Remove" i], img[src^="blob:"], img[src*="muse.ai"]').length > 0;
                                            const uploading = r.querySelectorAll('[role="progressbar"], [data-uploading="true"], svg.animate-spin').length > 0;
                                            return hasMedia && !uploading;
                                        }"""
                                    )
                                    if chip_ready:
                                        await asyncio.sleep(0.9)
                                        break
                            except Exception:
                                pass

                        before_u_cnt = await pg.locator(SEL_USER_MSG).count()
                        ed = pg.locator(SEL_EDITOR).first
                        ed_tag = ""
                        try:
                            ed_tag = (await asyncio.wait_for(ed.evaluate("e => e.tagName"), timeout=5.0)) or ""
                        except Exception:
                            ed_tag = ""
                        if ed_tag in ("TEXTAREA", "INPUT"):
                            await ed.click(timeout=5000)
                            await ed.fill(full_query, timeout=10000)
                        else:
                            await ed.click(timeout=5000)
                            await pg.keyboard.insert_text(full_query)
                        await asyncio.sleep(0.35)

                        # Chờ nút Send / Action Slot thực sự mở khóa (đảm bảo ảnh tham chiếu đã upload 100% lên CDN Muse trước khi gửi!)
                        wait_send_end = time.time() + (12.0 if valid_imgs else 3.0)
                        while time.time() < wait_send_end:
                            can_send = await pg.evaluate(
                                """() => {
                                    const btns = Array.from(document.querySelectorAll('[data-hatch-composer-root] button[aria-label="Send"], [data-hatch-composer-action-slot] button, button[aria-label="Send"]'));
                                    const btn = btns.length ? btns[btns.length - 1] : null;
                                    if (!btn) return true;
                                    return !btn.disabled && btn.getAttribute('aria-disabled') !== 'true';
                                }"""
                            )
                            if can_send:
                                break
                            await asyncio.sleep(0.35)

                        s_btn = pg.locator(SEL_ACTION_SLOT_BTN).last
                        if await s_btn.count() > 0:
                            try:
                                await s_btn.click(timeout=5000)
                            except Exception:
                                await ed.focus(timeout=3000)
                                await pg.keyboard.press("Enter")
                        else:
                            await ed.focus(timeout=3000)
                            await pg.keyboard.press("Enter")

                        for _ in range(10):
                            await asyncio.sleep(0.35)
                            if await pg.locator(SEL_USER_MSG).count() > before_u_cnt:
                                break

                        end_t = time.time() + max(25.0, float(timeout_sec))
                        prev_txt = ""
                        stable_ticks = 0
                        while time.time() < end_t:
                            await asyncio.sleep(1.1)
                            poll = await asyncio.wait_for(
                                pg.evaluate(
                                    """() => {
                                        const stopCnt = document.querySelectorAll('[data-testid="hatch-composer-stop-button"]').length;
                                        const root = document.querySelector('[data-hatch-composer-root]');
                                        const busy = root ? root.getAttribute('aria-busy') === 'true' : false;
                                        const msgs = Array.from(document.querySelectorAll('[data-message-item][data-message-role="assistant"]'))
                                            .map(m => (m.textContent || '').trim())
                                            .filter(Boolean);
                                        return { busy: (stopCnt > 0) || busy, text: msgs.join('\\n') };
                                    }"""
                                ),
                                timeout=8.0,
                            )
                            cur_txt = str((poll or {}).get("text") or "").strip()
                            is_busy = bool((poll or {}).get("busy"))
                            if not is_busy and len(cur_txt) >= 12:
                                if cur_txt == prev_txt:
                                    stable_ticks += 1
                                    if stable_ticks >= 2:
                                        return cur_txt
                                else:
                                    prev_txt = cur_txt
                                    stable_ticks = 0
                            else:
                                prev_txt = cur_txt
                                stable_ticks = 0

                        if len(prev_txt) >= 20:
                            return prev_txt
                        raise RuntimeError("Hết thời gian chờ phản hồi văn bản từ Muse LLM.")
                    finally:
                        try:
                            await asyncio.wait_for(ctx.close(), timeout=6.0)
                        except Exception:
                            pass

        def _run_in_thread(coro_fn):
            box: Dict[str, Any] = {}

            def _t():
                try:
                    box["res"] = asyncio.run(coro_fn())
                except Exception as exc:
                    box["err"] = exc

            th = threading.Thread(target=_t, daemon=True)
            th.start()
            th.join(timeout=max(35.0, float(timeout_sec) + 20.0))
            if "err" in box:
                raise box["err"]
            if "res" not in box:
                raise RuntimeError("Quá thời gian xử lý Muse Text LLM.")
            return str(box["res"])

        last_exc: Optional[Exception] = None
        for acc_d, cks in candidates[:2]:
            try:
                return _run_in_thread(lambda a=acc_d, c=cks: _ask_once(a, c))
            except Exception as e:
                last_exc = e
                continue
        if last_exc:
            raise last_exc
        raise RuntimeError("Không thể gọi Muse Text LLM.")

    qm.check_account = patched_check_account
    qm.finish_login = patched_finish_login
    qm.open_login_browser = patched_open_login_browser
    qm.import_cookies = patched_import_cookies
    qm.close_all_browsers_and_clean = close_all_browsers_and_clean
    qm.parse_universal_cookies = _parse_universal_cookies
    qm.call_muse_text_llm = patched_call_muse_text_llm
    qm._pick_runnable_tasks = patched_pick_runnable_tasks
    qm._run_single_muse_generation = patched_run_single_muse_generation
    qm._hhd_muse_driver_installed = True
