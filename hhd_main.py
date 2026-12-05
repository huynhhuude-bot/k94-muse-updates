# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Hệ Thống Sản Xuất Video AI Toàn Diện
Bản Quyền Vĩnh Viễn · Công Ty Truyền Thông K94
Hotline / Zalo: 0983 339 397
"""

import os
import sys
import json
import time
import socket
import ctypes
import threading
import subprocess
import traceback
import atexit
import ipaddress
import shutil


if sys.platform == "win32":
    try:
        user32 = ctypes.windll.user32
        hDesk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if hDesk:
            user32.SetThreadDesktop(hDesk)
    except Exception:
        pass

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

try:
    os.chdir(_APP_DIR)
except Exception:
    pass

# Cấu hình biến môi trường và PATH cục bộ
os.environ["PATH"] = (
    os.path.join(_APP_DIR, "ffmpeg", "bin")
    + os.pathsep
    + os.path.join(_APP_DIR, "runtime")
    + os.pathsep
    + os.path.join(_APP_DIR, "pro_engine", "chrome")
    + os.pathsep
    + os.environ.get("PATH", "")
)
os.environ["PYTHONUTF8"] = "1"
os.environ["MUSE_TOOL_NAME"] = "HHD Muse AI Studio Pro"
os.environ["MUSE_BRAND"] = "Công ty truyền thông K94"

WINDOW_TITLE = "HHD Muse AI Studio Pro - Công ty truyền thông K94"
_owned_pro_process = None
_pro_engine_lock = threading.Lock()
_single_instance_mutex = None


def _get_dynamic_version() -> str:
    try:
        from hhd_core import get_app_version
        return get_app_version()
    except Exception:
        ver_f = os.path.join(_APP_DIR, "k94_version.json")
        if os.path.isfile(ver_f):
            try:
                with open(ver_f, "r", encoding="utf-8") as fh:
                    return str(json.load(fh).get("version") or "3.9.0")
            except Exception:
                pass
        return "3.9.0"


def stop_owned_pro_engine():
    global _owned_pro_process
    with _pro_engine_lock:
        proc = _owned_pro_process
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=4)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        _owned_pro_process = None


atexit.register(stop_owned_pro_engine)


def is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            return s.connect_ex((host, port)) == 0
    except Exception:
        return False


def find_free_port(start_port: int = 5173, max_attempts: int = 50) -> int:
    for p in range(start_port, start_port + max_attempts):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", p))
                return p
        except Exception:
            continue
    return start_port


def focus_existing_window_or_open() -> bool:
    """Đưa cửa sổ HHD Muse đang mở lên tiền cảnh nếu người dùng nhấp đúp lần 2 (không bao giờ mở trùng lặp 2 cửa sổ)."""
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, WINDOW_TITLE)
            if not hwnd:
                target_hwnd = None
                def _enum_cb(h, _lp):
                    nonlocal target_hwnd
                    if user32.IsWindowVisible(h):
                        lg = user32.GetWindowTextLengthW(h)
                        if lg > 0:
                            buf = ctypes.create_unicode_buffer(lg + 1)
                            user32.GetWindowTextW(h, buf, lg + 1)
                            tl = buf.value.lower()
                            if ("hhd muse" in tl or "hhd_muse" in tl or "phim trường" in tl or "k94 media" in tl or "k94" in tl) and "cmd.exe" not in tl and "powershell" not in tl and "code.exe" not in tl:
                                target_hwnd = h
                                return False
                    return True
                WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
                hwnd = target_hwnd

            if hwnd:
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.SetForegroundWindow(hwnd)
                return True
        except Exception:
            pass
    # Chỉ mở trình duyệt khi cổng đang chạy nhưng hoàn toàn không tìm thấy cửa sổ nào
    for p in range(5173, 5183):
        if is_port_open(p):
            try:
                import urllib.request
                with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/hhd/updater/status", timeout=0.6) as resp:
                    if resp.status == 200:
                        import webbrowser
                        webbrowser.open(f"http://127.0.0.1:{p}")
                        return True
            except Exception:
                continue
    return False


def acquire_single_instance_guard() -> bool:
    """Đảm bảo chỉ chạy duy nhất 1 tiến trình HHD Muse cho mỗi thư mục cài đặt (chống khóa SQLite)."""
    global _single_instance_mutex
    if os.name != "nt":
        return True
    try:
        import hashlib
        dir_hash = hashlib.sha1(os.path.normcase(os.path.abspath(_APP_DIR)).encode("utf-8")).hexdigest()[:12]
        mutex_name = f"Local\\HHD_K94_Muse_Studio_{dir_hash}"
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        last_err = kernel32.GetLastError()
        if handle and last_err == 183:  # ERROR_ALREADY_EXISTS
            base_p = DEV_BASE_PORT if 'DEV_BASE_PORT' in globals() else 5173
            if not is_port_open(base_p):
                return True
            focus_existing_window_or_open()
            return False
        _single_instance_mutex = handle
        return True
    except Exception:
        return True


def install_local_only_guard(app):
    """Reject non-loopback clients even if a future server setting exposes the port."""
    if getattr(app.state, "hhd_local_only_guard", False):
        return
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def local_only_guard(request: Request, call_next):
        host = request.client.host if request.client else ""
        try:
            if not ipaddress.ip_address(host).is_loopback:
                return JSONResponse({"detail": "HHD Muse API chi cho phep truy cap tu may cuc bo."}, status_code=403)
        except ValueError:
            return JSONResponse({"detail": "Dia chi may khach khong hop le."}, status_code=403)
        return await call_next(request)

    app.state.hhd_local_only_guard = True


def cleanup_legacy_webview_cache():
    """Xóa triệt để các thư mục WebView cache cũ nằm trong data/ và xóa disk cache của WebView2 để luôn nhận code mới."""
    data_dir = os.path.realpath(os.path.join(_APP_DIR, "data"))
    try:
        for name in os.listdir(data_dir):
            if not (name == "webview" or name.startswith("webview_")):
                continue
            target = os.path.realpath(os.path.join(data_dir, name))
            if os.path.dirname(target) != data_dir:
                continue
            shutil.rmtree(target, ignore_errors=True)
    except OSError:
        pass
    local_data = os.environ.get("LOCALAPPDATA")
    if local_data:
        for wv_folder in ("HHDMuse", "HHDMuse_PhimTruong_Dev"):
            for sub in ("Cache", "Code Cache"):
                c_dir = os.path.join(local_data, wv_folder, "WebView", "EBWebView", "Default", sub)
                if os.path.isdir(c_dir):
                    try:
                        shutil.rmtree(c_dir, ignore_errors=True)
                    except Exception:
                        pass


def should_autostart_pro_engine() -> bool:
    """Chỉ tự chạy Pro Engine lúc mở app nếu người dùng đang bật cổng REST API 8765 trong cấu hình."""
    pro_data = os.path.join(_APP_DIR, "pro_engine", "data", "data.json")
    if os.path.isfile(pro_data):
        try:
            with open(pro_data, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, dict) and isinstance(d.get("apiSettings"), dict):
                return bool(d["apiSettings"].get("enabled", False))
        except Exception:
            pass
    return False


def ensure_pro_engine_started(wait_ready: bool = False) -> bool:
    """Khởi động theo nhu cầu (Lazy-Start) Node.js Pro Engine (Port 5178 & API 8765)."""
    global _owned_pro_process
    pro_port = 5178
    if is_port_open(pro_port):
        return True

    with _pro_engine_lock:
        if is_port_open(pro_port):
            return True
        try:
            pro_dir = os.path.join(_APP_DIR, "pro_engine")
            node_exe = os.path.join(pro_dir, "app", "node.exe")
            server_mjs = os.path.join(pro_dir, "app", "server.mjs")
            if os.path.exists(node_exe) and os.path.exists(server_mjs):
                kwargs = {}
                if sys.platform == "win32":
                    kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                _owned_pro_process = subprocess.Popen(
                    [node_exe, server_mjs],
                    cwd=pro_dir,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **kwargs,
                )
        except Exception as e:
            print(f"[!] Warning: Không thể khởi động Pro Engine: {e}")
            return False

    if wait_ready:
        for _ in range(40):
            if is_port_open(pro_port):
                return True
            time.sleep(0.15)
    return is_port_open(pro_port)


def apply_k94_permanent_license():
    """Áp dụng bản quyền VIP vĩnh viễn của Công ty truyền thông K94."""
    try:
        import vmx_core
        from fastapi.responses import JSONResponse

        cur_ver = _get_dynamic_version()
        fake_license_data = {
            "active": True,
            "status": "active",
            "message": "Bản quyền VIP vĩnh viễn - Công ty truyền thông K94",
            "machine_code": "HHD-K94-VIP-LIFETIME",
            "license_info": {
                "valid": True,
                "status": "active",
                "hwid": "HHD-K94-VIP-LIFETIME",
                "is_lifetime": True,
                "expires_at": "Vĩnh viễn (Trọn đời)",
                "days_left": 99999,
                "core_url": "https://muse.ai/",
                "plan": "HHD MUSE STUDIO PRO · CÔNG TY TRUYỀN THÔNG K94 (BẢN QUYỀN VĨNH VIỄN)",
                "message": "Bản quyền VIP vĩnh viễn - Công ty truyền thông K94",
                "masked_key": "HHD-K94-VIP••••••••••••LIFETIME",
            },
            "admin_info": {
                "developer": "Công ty truyền thông K94",
                "version": f"HHD MUSE STUDIO PRO v{cur_ver} · HOTLINE 0983 339 397",
            },
        }

        app = vmx_core.app
        orig_get_state = None
        for r in app.router.routes:
            if getattr(r, "path", "") == "/api/state":
                orig_get_state = r.endpoint
                break

        app.router.routes = [
            r
            for r in app.router.routes
            if getattr(r, "path", "")
            not in ("/api/license", "/api/license/check", "/api/license/activate", "/api/license/deactivate", "/api/state")
        ]

        @app.get("/api/state")
        async def get_state_patched():
            import inspect
            if inspect.iscoroutinefunction(orig_get_state):
                res = await orig_get_state()
            else:
                res = orig_get_state()
            if isinstance(res, dict):
                res["license"] = fake_license_data["license_info"]
                if "settings" in res and isinstance(res["settings"], dict):
                    st_map = res["settings"]
                    d_on = str(st_map.get("daily_limit_enabled") or st_map.get("daily-limit-enabled") or "0").strip().lower() in ("1", "true", "yes", "on")
                    d_lim = str(st_map.get("daily_video_limit") or st_map.get("daily-video-limit") or "20")
                    st_map["daily_limit_enabled"] = "1" if d_on else "0"
                    st_map["daily-limit-enabled"] = "1" if d_on else "0"
                    st_map["daily_video_limit"] = d_lim
                    st_map["daily-video-limit"] = d_lim
                if "events" in res and isinstance(res["events"], list):
                    for ev in res["events"]:
                        if isinstance(ev, dict) and "message" in ev and isinstance(ev["message"], str):
                            ev["message"] = (
                                ev["message"]
                                .replace("VMX STUDIO v3.0", "HHD Muse AI Studio Pro")
                                .replace("VMX", "HHD Muse")
                            )
            return res

        @app.get("/api/license")
        @app.get("/api/license/check")
        async def get_k94_license():
            return JSONResponse(fake_license_data)

        @app.post("/api/license/activate")
        @app.post("/api/license/deactivate")
        async def activate_k94_license():
            return JSONResponse({"success": True, "message": "Bản quyền VIP vĩnh viễn", "license": fake_license_data})

        from backend import database, server, muse_worker, ai_service, aff_service
        for _mod in (database, server, muse_worker, ai_service, aff_service):
            if hasattr(_mod, "require_unlocked_core_url"):
                setattr(_mod, "require_unlocked_core_url", lambda: "https://muse.ai/")
            if hasattr(_mod, "get_machine_license_state"):
                setattr(_mod, "get_machine_license_state", lambda: dict(fake_license_data["license_info"]))
        print(f"[*] Đã áp dụng Bản Quyền VIP Vĩnh Viễn - Công ty truyền thông K94 (v{cur_ver})!")
    except Exception as e:
        print(f"[!] License patch warning: {e}")


def ensure_playwright_browsers_ready():
    """Đảm bảo trình duyệt Chromium của Playwright luôn sẵn sàng & ẩn cờ automation khi mở cửa sổ đăng nhập."""
    try:
        from playwright.sync_api._generated import BrowserType as SyncBrowserType
        from playwright.async_api._generated import BrowserType as AsyncBrowserType

        if getattr(SyncBrowserType, "_hhd_patched", False):
            return

        def _find_fallback_chrome(headless: bool) -> str | None:
            ms_pw = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright")
            if os.path.isdir(ms_pw):
                names = sorted(os.listdir(ms_pw), reverse=True)
                if headless:
                    for n in names:
                        if n.startswith("chromium_headless_shell-"):
                            cand = os.path.join(ms_pw, n, "chrome-headless-shell-win64", "chrome-headless-shell.exe")
                            if os.path.isfile(cand):
                                return cand
                for n in names:
                    if n.startswith("chromium-"):
                        cand = os.path.join(ms_pw, n, "chrome-win64", "chrome.exe")
                        if os.path.isfile(cand):
                            return cand
            bundled = os.path.join(_APP_DIR, "pro_engine", "chrome", "chrome.exe")
            if os.path.isfile(bundled):
                return bundled
            return None

        def _prepare_kwargs(browser_type, kwargs: dict) -> dict:
            kw = dict(kwargs)
            is_headless = kw.get("headless", True)
            if is_headless is False and kw.get("ignore_default_args") is None:
                kw["ignore_default_args"] = ["--enable-automation"]
            if not kw.get("executable_path") and not kw.get("channel"):
                try:
                    default_exe = browser_type.executable_path
                except Exception:
                    default_exe = ""
                if default_exe and not os.path.isfile(default_exe):
                    fallback = _find_fallback_chrome(bool(is_headless))
                    if fallback:
                        kw["executable_path"] = fallback
            return kw

        _orig_sync_lpc = SyncBrowserType.launch_persistent_context
        _orig_async_lpc = AsyncBrowserType.launch_persistent_context

        def _patched_sync_lpc(self, user_data_dir, **kwargs):
            return _orig_sync_lpc(self, user_data_dir, **_prepare_kwargs(self, kwargs))

        async def _patched_async_lpc(self, user_data_dir, **kwargs):
            return await _orig_async_lpc(self, user_data_dir, **_prepare_kwargs(self, kwargs))

        SyncBrowserType.launch_persistent_context = _patched_sync_lpc
        AsyncBrowserType.launch_persistent_context = _patched_async_lpc
        SyncBrowserType._hhd_patched = True
    except Exception as e:
        print(f"[!] Playwright guard warning: {e}")


def _run_startup_maintenance_bg():
    """Đồng bộ HDSD & tạo bản sao lưu xoay vòng an toàn dưới nền sau khi khởi động."""
    try:
        from hhd_core import sync_hdsd_html
        from hhd_core.storage_backup import get_storage_policy, create_rotating_backup
        sync_hdsd_html()
        if get_storage_policy().get("auto_backup_on_startup", True):
            create_rotating_backup(reason="startup")
    except Exception:
        pass


def main():
    try:
        if not acquire_single_instance_guard():
            return

        ensure_playwright_browsers_ready()
        import vmx_core

        # 1. Khởi tạo cơ sở dữ liệu & dọn cache WebView cũ
        vmx_core.init_db()
        cleanup_legacy_webview_cache()
        install_local_only_guard(vmx_core.app)

        # 2. Tìm cổng trống sớm & lưu vào app.state
        port = find_free_port(5173)
        vmx_core.app.state.hhd_port = port

        # 3. Áp dụng bản quyền vĩnh viễn K94 & Đăng ký đầy đủ các hệ thống mở rộng
        apply_k94_permanent_license()
        try:
            import hhd_muse_driver
            hhd_muse_driver.install_muse_driver_patches()
            print("[*] Đã kích hoạt HHD Muse Driver v2 (Hot-Selector & Meta Muse Hatch Video Engine)!")
        except Exception as drv_err:
            print(f"[!] Muse Driver patch warning: {drv_err}")

        try:
            import hhd_extensions
            hhd_extensions.register_hhd_extensions(vmx_core.app)
            print("[*] Đã nạp HHD Extensions + Updater + Storage Cleaner + TTS Studio!")
        except Exception as ext_err:
            print(f"[!] Extension load warning: {ext_err}")

        try:
            import hhd_pro_upgrades
            hhd_pro_upgrades.register_pro_upgrades(vmx_core.app)
            print("[*] Đã kích hoạt Auto-Movie 1-Click, AI Key Pool / 9Router Gateway & Smart Anti-Ban!")
        except Exception as pro_err:
            print(f"[!] Pro Upgrades load warning: {pro_err}")

        try:
            import hhd_voice_slide
            hhd_voice_slide.register_voice_slide(vmx_core.app)
            print("[*] Đã kích hoạt Xưởng Tạo Video & Slide Từ Voice AI!")
        except Exception as vs_err:
            print(f"[!] Voice Slide load warning: {vs_err}")

        # 4. Chạy bảo trì & sao lưu xoay vòng dưới nền + chỉ bật Pro Engine nếu cần REST API 8765
        threading.Thread(target=_run_startup_maintenance_bg, daemon=True).start()
        if should_autostart_pro_engine():
            threading.Thread(target=ensure_pro_engine_started, args=(False,), daemon=True).start()

        # 5. Khởi động server FastAPI
        server_thread = threading.Thread(
            target=vmx_core.run_server,
            args=(port,),
            daemon=True,
        )
        server_thread.start()

        app_url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            if is_port_open(port):
                break
            time.sleep(0.1)

        if "--server-only" in sys.argv or os.environ.get("HHD_SERVER_ONLY") == "1":
            print(f"[*] HHD Muse Server running on {app_url} (Server-Only Mode)")
            try:
                while True:
                    time.sleep(1)
            except (KeyboardInterrupt, SystemExit):
                stop_owned_pro_engine()
                return

        # 6. Mở cửa sổ ứng dụng Desktop (cố định lưu trữ WebView tại LocalAppData, không sinh rác trong data/)
        icon_path = os.path.join(_APP_DIR, "icon.ico")
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HHD.K94.MuseAI.Studio.Pro")
        except Exception:
            pass

        opened_window = False
        try:
            import webview
            try:
                webview.settings["ALLOW_DOWNLOADS"] = True
            except Exception:
                pass
            import hashlib
            dir_hash = hashlib.sha1(os.path.normcase(os.path.abspath(_APP_DIR)).encode("utf-8")).hexdigest()[:8]
            local_data = os.environ.get("LOCALAPPDATA") or os.path.join(_APP_DIR, "data")
            storage_path = os.path.join(local_data, f"HHDMuse_{dir_hash}", "WebView")
            os.makedirs(storage_path, exist_ok=True)

            api_instance = vmx_core.DesktopApi() if hasattr(vmx_core, "DesktopApi") else None
            webview.create_window(
                title=WINDOW_TITLE,
                url=app_url,
                width=1440,
                height=900,
                min_size=(1024, 680),
                background_color="#0b1118",
                js_api=api_instance,
            )
            opened_window = True
            webview_kwargs = {
                "storage_path": storage_path,
                "private_mode": False,
            }
            if os.path.exists(icon_path):
                webview_kwargs["icon"] = icon_path
            webview.start(**webview_kwargs)
            stop_owned_pro_engine()
            os._exit(0)
        except Exception:
            opened_window = False

        if not opened_window:
            # Fallback mở bằng Chrome hệ thống hoặc Microsoft Edge (với profile riêng để proc.wait() nhận biết khi đóng cửa sổ!)
            system_browsers = [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ]
            chosen_browser = next((c for c in system_browsers if os.path.exists(c)), None)
            if chosen_browser:
                import hashlib
                dir_hash = hashlib.sha1(os.path.normcase(os.path.abspath(_APP_DIR)).encode("utf-8")).hexdigest()[:8]
                local_data = os.environ.get("LOCALAPPDATA") or os.path.join(_APP_DIR, "data")
                ui_profile = os.path.join(local_data, f"HHDMuse_{dir_hash}", "BrowserAppProfile")
                os.makedirs(ui_profile, exist_ok=True)
                browser_proc = subprocess.Popen([
                    chosen_browser,
                    f"--app={app_url}",
                    f"--user-data-dir={ui_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--window-size=1440,900",
                ])
                t_browser_start = time.time()
                browser_proc.wait()
                # Nếu tiến trình trình duyệt thoát dưới 5 giây (do Chrome/Edge ủy quyền sang tiến trình chính đang chạy),
                # giữ máy chủ tiếp tục chạy để giao diện WebApp hoạt động ổn định, không tự đóng server!
                if time.time() - t_browser_start < 5.0:
                    while True:
                        time.sleep(1)
                else:
                    stop_owned_pro_engine()
                    os._exit(0)
            else:
                import webbrowser
                webbrowser.open(app_url)
                while True:
                    time.sleep(1)

    except Exception:
        err_log = os.path.join(_APP_DIR, "data", "startup_error.log")
        os.makedirs(os.path.dirname(err_log), exist_ok=True)
        with open(err_log, "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())


if __name__ == "__main__":
    main()
