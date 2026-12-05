# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Hệ Thống Cập Nhật & Vá Lỗi Ký Số Bất Đối Xứng Ed25519 (.k94patch & GitHub OTA)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
"""

import io
import os
import re
import json
import time
import uuid
import base64
import struct
import hashlib
import zipfile
import socket
import ipaddress
import threading
import subprocess
import urllib.request
from datetime import datetime
from urllib.parse import urlparse
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, UploadFile, File, HTTPException
from hhd_core import (
    APP_DIR,
    DATA_DIR,
    VERSION_FILE,
    K94_DEFAULT_MANIFEST_URL,
    FALLBACK_VERSION_INFO,
    parse_semver_tuple,
    get_version_info,
    sync_hdsd_html,
)
from hhd_core.storage_backup import create_rotating_backup

_K94_UPDATE_PUB_B64 = "i4B103d2whJlGDqBe7QqF_tKjnHrGBqZeovjza9maNA"
_UPDATER_CFG_FILE: Path = DATA_DIR / "k94_updater_config.json"
_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_upd_lock = threading.RLock()
_UPDATE_HOST_ALLOWLIST = {
    "github.com",
    "raw.githubusercontent.com",
    "githubusercontent.com",
    "drive.google.com",
    "drive.usercontent.google.com",
    "dropbox.com",
    "www.dropbox.com",
}


def _read_json(path: Path, default: Any) -> Any:
    with _upd_lock:
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default


def _write_json(path: Path, data: Any) -> None:
    with _upd_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.replace(tmp, path)
        except OSError:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.unlink(missing_ok=True)


def validate_public_download_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="URL không hợp lệ.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443)}
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail="Không phân giải được tên miền máy chủ.") from exc
    if any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise HTTPException(status_code=400, detail="Không cho phép URL localhost, mạng nội bộ hoặc địa chỉ riêng.")
    host = parsed.hostname.lower().rstrip(".")
    if not any(host == allowed or host.endswith("." + allowed) for allowed in _UPDATE_HOST_ALLOWLIST):
        raise HTTPException(status_code=400, detail="Update URL khong nam trong danh sach kho phat hanh duoc phe duyet.")
    return value


def normalize_update_download_url(raw_url: str) -> str:
    u = (raw_url or "").strip() or K94_DEFAULT_MANIFEST_URL
    m_gd = re.search(r"drive\.google\.com/file/d/([a-zA-Z0-9_-]+)", u)
    if m_gd:
        u = f"https://drive.google.com/uc?export=download&confirm=t&id={m_gd.group(1)}"
    elif "dropbox.com/" in u and "dl=0" in u:
        u = u.replace("dl=0", "dl=1")
    elif "github.com/" in u and "/blob/" in u:
        u = u.replace("github.com/", "raw.githubusercontent.com/").replace("/blob/", "/")
    return validate_public_download_url(u)


def download_bytes_public(url: str, max_mb: int = 80) -> bytes:
    safe_url = normalize_update_download_url(url)
    if "k94_update_manifest.json" in safe_url and "?" not in safe_url:
        safe_url = f"{safe_url}?cb={int(time.time())}"
    req = urllib.request.Request(
        safe_url,
        headers={
            "User-Agent": f"HHD-Muse-Updater/{get_version_info().get('version', '3.9')} (K94-Media)",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
        },
    )
    max_bytes = max_mb * 1024 * 1024
    chunks: List[bytes] = []
    total = 0
    with urllib.request.urlopen(req, timeout=60) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        while True:
            buf = resp.read(256 * 1024)
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise ValueError(f"Gói tải về vượt quá giới hạn an toàn ({max_mb} MB).")
            chunks.append(buf)
    data = b"".join(chunks)
    if "text/html" in ctype and b"K94U" not in data[:16] and b"drive.usercontent.google.com/download" in data:
        m_act = re.search(rb'action="(https://drive\.usercontent\.google\.com/download[^"]*)"', data)
        if m_act:
            confirm_url = m_act.group(1).decode("utf-8", errors="ignore").replace("&amp;", "&")
            for k_inp, v_inp in re.findall(rb'name="([^"]+)"\s+value="([^"]*)"', data):
                sep = "&" if "?" in confirm_url else "?"
                confirm_url += f"{sep}{k_inp.decode()}={v_inp.decode()}"
            req2 = urllib.request.Request(confirm_url, headers={"User-Agent": "HHD-Muse-Updater/3.9 (K94-Media)"})
            with urllib.request.urlopen(req2, timeout=90) as resp2:
                data = resp2.read(max_bytes + 1)
    return data


def verify_and_install_k94patch_bytes(patch_bytes: bytes, app_root: Optional[Path] = None) -> Dict[str, Any]:
    """
    Xác thực chữ ký số Ed25519 của Admin K94 Media trên gói .k94patch, tự động sao lưu dự phòng trước khi cài
    và bảo vệ tuyệt đối 100% thư mục data/ cùng Key bản quyền khách hàng.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    target_root = (app_root or APP_DIR).resolve()
    if not patch_bytes or len(patch_bytes) < 80 or patch_bytes[:4] != b"K94U":
        raise ValueError(
            "File không đúng chuẩn gói cập nhật chính hãng (.k94patch) của Công ty truyền thông K94!"
        )

    sig_64 = patch_bytes[4:68]
    meta_len = struct.unpack(">I", patch_bytes[68:72])[0]
    if meta_len <= 2 or 72 + meta_len >= len(patch_bytes):
        raise ValueError("Cấu trúc gói cập nhật bị hỏng hoặc tải chưa hoàn tất.")

    pub_pad = "=" * ((4 - len(_K94_UPDATE_PUB_B64) % 4) % 4)
    pub_raw = base64.urlsafe_b64decode(_K94_UPDATE_PUB_B64 + pub_pad)
    try:
        pub_key = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub_key.verify(sig_64, b"K94_UPDATE_V1|" + patch_bytes[68:])
    except Exception as exc:
        raise ValueError("Chữ ký số bảo mật K94 không hợp lệ! Gói cập nhật đã bị thay đổi hoặc không chính hãng.") from exc

    meta_bytes = patch_bytes[72 : 72 + meta_len]
    zip_bytes = patch_bytes[72 + meta_len :]
    meta = json.loads(meta_bytes.decode("utf-8"))
    incoming_version = parse_semver_tuple(str(meta.get("version") or "0.0.0"))
    if incoming_version < parse_semver_tuple(get_app_version()) and not bool(meta.get("allow_downgrade", False)):
        raise ValueError("Goi update cu hon phien ban hien tai; da chan downgrade de tranh ghi de sai phien.")

    expected_sha = str(meta.get("sha256_zip") or "").strip().lower()
    if expected_sha and hashlib.sha256(zip_bytes).hexdigest().lower() != expected_sha:
        raise ValueError("Mã kiểm tra toàn vẹn SHA-256 không khớp (file tải bị lỗi mạng).")

    # Tự động sao lưu dự phòng an toàn trước khi nâng cấp
    try:
        create_rotating_backup(reason="pre_update")
    except Exception:
        pass

    updated_files: List[str] = []
    staged_files: List[str] = []
    pending_dir = target_root / "_pending_update"

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel_norm = info.filename.replace("\\", "/").lstrip("/")
            if not rel_norm or ".." in rel_norm.split("/") or ":" in rel_norm:
                continue
            top_seg = rel_norm.split("/")[0].lower()
            if top_seg in ("data", "__pycache__") or rel_norm.lower().startswith("pro_engine/data/"):
                continue
            if rel_norm.lower().endswith("k94_license.dat"):
                continue

            dest_path = (target_root / Path(rel_norm)).resolve()
            if not str(dest_path).startswith(str(target_root)):
                continue

            raw_content = zf.read(info.filename)
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = dest_path.with_name(dest_path.name + ".k94upd_tmp")
            try:
                tmp_path.write_bytes(raw_content)
                os.replace(tmp_path, dest_path)
                updated_files.append(rel_norm)
            except PermissionError:
                tmp_path.unlink(missing_ok=True)
                st_dest = pending_dir / Path(rel_norm)
                st_dest.parent.mkdir(parents=True, exist_ok=True)
                st_dest.write_bytes(raw_content)
                staged_files.append(rel_norm)

    new_ver_info = {
        "version": str(meta.get("version") or FALLBACK_VERSION_INFO["version"]),
        "released_at": str(meta.get("released_at") or datetime.now().strftime("%d/%m/%Y %H:%M")),
        "title": str(meta.get("title") or f"Bản cập nhật v{meta.get('version')}"),
        "changelog": list(meta.get("changelog") or []),
        "default_manifest_url": str(meta.get("default_manifest_url") or K94_DEFAULT_MANIFEST_URL),
        "updated_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }
    _write_json(target_root / "k94_version.json", new_ver_info)
    sync_hdsd_html()

    # Nếu trong manifest có kèm selectors mới thì tự áp dụng nóng
    if isinstance(meta.get("muse_selectors"), dict):
        try:
            from hhd_core.muse_selectors import save_muse_selectors
            save_muse_selectors(meta["muse_selectors"])
        except Exception:
            pass

    return {
        "ok": True,
        "version": new_ver_info["version"],
        "title": new_ver_info["title"],
        "changelog": new_ver_info["changelog"],
        "updated_count": len(updated_files) + len(staged_files),
        "staged_count": len(staged_files),
    }


def schedule_graceful_app_restart(app_root: Optional[Path] = None) -> None:
    target_root = (app_root or APP_DIR).resolve()
    pyw = target_root / "runtime" / "pythonw.exe"
    if not pyw.exists():
        pyw = target_root / "runtime" / "python.exe"
    if not pyw.exists():
        return

    cur_pid = os.getpid()
    helper_code = (
        "import os, time, shutil, signal, subprocess\n"
        "from pathlib import Path\n"
        f"root = Path(r'''{str(target_root)}''')\n"
        f"old_pid = {cur_pid}\n"
        "my_pid = os.getpid()\n"
        "time.sleep(0.9)\n"
        "try:\n"
        "    os.kill(old_pid, signal.SIGTERM)\n"
        "except Exception:\n"
        "    pass\n"
        "try:\n"
        "    ps_cmd = (\n"
        "        f\"$r = '{str(target_root).lower().replace(\"'\", \"''\")}'; \"\n"
        "        f\"Get-CimInstance Win32_Process | Where-Object {{ $_.ProcessId -ne {my_pid} -and (($_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith($r)) -or ($_.Name -eq 'chrome-headless-shell.exe' -and $_.CommandLine -and $_.CommandLine.ToLower().Contains($r))) }} | \"\n"
        "        \"ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\"\n"
        "    )\n"
        "    subprocess.run(['powershell', '-NoProfile', '-Command', ps_cmd], timeout=8, creationflags=0x08000000)\n"
        "except Exception:\n"
        "    pass\n"
        "time.sleep(0.8)\n"
        "pend = root / '_pending_update'\n"
        "if pend.is_dir():\n"
        "    for f in pend.rglob('*'):\n"
        "        if f.is_file():\n"
        "            rel = f.relative_to(pend)\n"
        "            dst = root / rel\n"
        "            dst.parent.mkdir(parents=True, exist_ok=True)\n"
        "            try:\n"
        "                shutil.copy2(f, dst)\n"
        "            except Exception:\n"
        "                pass\n"
        "    shutil.rmtree(pend, ignore_errors=True)\n"
        "exe = root / 'HHD Muse Studio.exe'\n"
        "if exe.exists():\n"
        "    subprocess.Popen([str(exe)], cwd=str(root))\n"
    )
    flags = 0
    if os.name == "nt":
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | _CREATE_NO_WINDOW
        )
    try:
        subprocess.Popen([str(pyw), "-X", "utf8", "-c", helper_code], cwd=str(target_root), creationflags=flags)
    except Exception:
        pass


def find_local_dropped_patches(app_root: Optional[Path] = None) -> List[Dict[str, Any]]:
    target_root = (app_root or APP_DIR).resolve()
    candidates: List[Path] = []
    for folder in (target_root, target_root / "Updates"):
        if folder.is_dir():
            candidates.extend(folder.glob("*.k94patch"))
    found: List[Dict[str, Any]] = []
    seen = set()
    for p in sorted(candidates, key=lambda x: x.stat().st_mtime, reverse=True):
        rp = str(p.resolve())
        if rp in seen:
            continue
        seen.add(rp)
        meta_ver = ""
        meta_title = ""
        try:
            with p.open("rb") as fh:
                hdr = fh.read(72)
                if len(hdr) == 72 and hdr[:4] == b"K94U":
                    mlen = struct.unpack(">I", hdr[68:72])[0]
                    if 2 < mlen < 65536:
                        mobj = json.loads(fh.read(mlen).decode("utf-8"))
                        meta_ver = str(mobj.get("version") or "")
                        meta_title = str(mobj.get("title") or "")
        except Exception:
            pass
        found.append({
            "name": p.name,
            "size_kb": round(p.stat().st_size / 1024.0, 1),
            "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m/%Y %H:%M"),
            "version": meta_ver,
            "title": meta_title,
        })
    return found


def register_updater_routes(app: FastAPI) -> None:
    if getattr(app.state, "hhd_updater_routes_registered", False):
        return

    @app.get("/api/hhd/updater/status")
    async def api_updater_status():
        cur_info = get_version_info()
        cfg = _read_json(_UPDATER_CFG_FILE, {})
        saved_url = (cfg.get("update_url") if isinstance(cfg, dict) else "") or cur_info.get("default_manifest_url") or ""
        return {
            "ok": True,
            "current": cur_info,
            "update_url": saved_url,
            "local_patches": find_local_dropped_patches(),
        }

    @app.post("/api/hhd/updater/check-online")
    async def api_updater_check_online(req: Request):
        body = {}
        try:
            body = await req.json()
        except Exception:
            pass
        cur_info = get_version_info()
        cfg = _read_json(_UPDATER_CFG_FILE, {})
        raw_url = str((body or {}).get("url") or "").strip()
        if not raw_url:
            raw_url = str((cfg.get("update_url") if isinstance(cfg, dict) else "") or cur_info.get("default_manifest_url") or "").strip()
        if not raw_url:
            raise HTTPException(
                status_code=400,
                detail="Chưa có đường dẫn kiểm tra bản mới. Bạn có thể chọn trực tiếp file .k94patch từ máy tính!",
            )

        _write_json(_UPDATER_CFG_FILE, {"update_url": raw_url, "checked_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S")})
        try:
            raw_bytes = download_bytes_public(raw_url, max_mb=75)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Không thể kết nối tải thông tin cập nhật: {exc}") from exc

        if raw_bytes[:4] == b"K94U":
            mlen = struct.unpack(">I", raw_bytes[68:72])[0]
            meta = json.loads(raw_bytes[72 : 72 + mlen].decode("utf-8"))
            remote_ver = str(meta.get("version") or "")
            has_new = parse_semver_tuple(remote_ver) > parse_semver_tuple(str(cur_info.get("version") or "0.0.0"))
            return {
                "ok": True,
                "mode": "direct_patch",
                "has_update": has_new,
                "current_version": cur_info.get("version"),
                "remote_version": remote_ver,
                "title": meta.get("title") or f"Bản cập nhật v{remote_ver}",
                "changelog": meta.get("changelog") or [],
                "download_url": raw_url,
                "size_kb": round(len(raw_bytes) / 1024.0, 1),
            }

        try:
            manifest = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail="Đường dẫn không trả về file Manifest JSON hoặc gói .k94patch hợp lệ (hãy kiểm tra quyền chia sẻ Công khai).",
            ) from exc

        # Cập nhật nóng muse_selectors nếu manifest có kèm theo
        if isinstance(manifest.get("muse_selectors"), dict):
            try:
                from hhd_core.muse_selectors import save_muse_selectors
                save_muse_selectors(manifest["muse_selectors"])
            except Exception:
                pass

        remote_ver = str(manifest.get("version") or "")
        dl_url = str(manifest.get("download_url") or manifest.get("patch_url") or "").strip()
        has_new = parse_semver_tuple(remote_ver) > parse_semver_tuple(str(cur_info.get("version") or "0.0.0"))
        return {
            "ok": True,
            "mode": "manifest",
            "has_update": has_new,
            "current_version": cur_info.get("version"),
            "remote_version": remote_ver,
            "released_at": manifest.get("released_at") or "",
            "title": manifest.get("title") or f"Bản cập nhật v{remote_ver}",
            "changelog": manifest.get("changelog") or [],
            "download_url": dl_url,
            "size_kb": manifest.get("size_kb") or 0,
        }

    @app.post("/api/hhd/updater/install-online")
    async def api_updater_install_online(req: Request):
        body = await req.json()
        dl_url = str((body or {}).get("download_url") or (body or {}).get("url") or "").strip()
        auto_restart = bool((body or {}).get("auto_restart", True))
        if not dl_url:
            raise HTTPException(status_code=400, detail="Thiếu đường dẫn tải gói .k94patch.")
        try:
            raw_bytes = download_bytes_public(dl_url, max_mb=85)
            if raw_bytes[:4] != b"K94U":
                manifest = json.loads(raw_bytes.decode("utf-8"))
                real_dl = str(manifest.get("download_url") or manifest.get("patch_url") or "").strip()
                if not real_dl:
                    raise ValueError("Manifest không chứa link tải file .k94patch.")
                raw_bytes = download_bytes_public(real_dl, max_mb=85)
            res = verify_and_install_k94patch_bytes(raw_bytes)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        manifest_save = str((body or {}).get("manifest_url") or "").strip()
        if manifest_save:
            _write_json(_UPDATER_CFG_FILE, {"update_url": manifest_save, "updated_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S")})
        if auto_restart:
            schedule_graceful_app_restart()
        return {**res, "restarting": auto_restart}

    @app.post("/api/hhd/updater/install-file")
    async def api_updater_install_file(file: UploadFile = File(...), auto_restart: bool = True):
        raw_bytes = await file.read(90 * 1024 * 1024)
        try:
            res = verify_and_install_k94patch_bytes(raw_bytes)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if auto_restart:
            schedule_graceful_app_restart()
        return {**res, "restarting": auto_restart}

    @app.post("/api/hhd/updater/install-local-drop")
    async def api_updater_install_local_drop(req: Request):
        body = await req.json()
        fname = os.path.basename(str((body or {}).get("name") or "").strip())
        auto_restart = bool((body or {}).get("auto_restart", True))
        if not fname or not fname.lower().endswith(".k94patch"):
            raise HTTPException(status_code=400, detail="Tên file bản vá không hợp lệ.")
        cand_paths = [APP_DIR / fname, APP_DIR / "Updates" / fname]
        chosen = next((p for p in cand_paths if p.is_file()), None)
        if not chosen:
            raise HTTPException(status_code=404, detail="Không tìm thấy file .k94patch trong thư mục phần mềm.")
        try:
            res = verify_and_install_k94patch_bytes(chosen.read_bytes())
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if auto_restart:
            schedule_graceful_app_restart()
        return {**res, "restarting": auto_restart}

    app.state.hhd_updater_routes_registered = True
