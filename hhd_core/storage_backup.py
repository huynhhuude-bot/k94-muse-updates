# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Quản Lý Dung Lượng, Dọn File Tạm Tự Động & Sao Lưu Dự Phòng (Auto-Backup)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
"""

import io
import os
import json
import time
import shutil
import sqlite3
import zipfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, Request, HTTPException
from hhd_core import APP_DIR, DATA_DIR, get_app_version

BACKUPS_DIR: Path = DATA_DIR / "backups"
STORAGE_CFG_FILE: Path = DATA_DIR / "hhd_storage_policy.json"
_storage_lock = threading.RLock()

DEFAULT_STORAGE_POLICY: Dict[str, Any] = {
    "auto_clean_temp_after_render": True,   # Tự xóa _clip_cache & _audio_chunks ngay khi xuất xong MP4
    "auto_backup_on_startup": True,         # Tự tạo bản sao lưu xoay vòng khi mở app
    "max_backups_keep": 5,                  # Giữ tối đa 5 bản sao lưu gần nhất
    "temp_retention_days": 7,               # Số ngày gợi ý dọn file tạm cũ
}

_CRITICAL_JSON_FILES = (
    "voice_slide_projects.json",
    "voice_slide_subtitle_defaults.json",
    "character_bank.json",
    "style_templates.json",
    "hhd_advanced_config.json",
    "automovie_projects.json",
    "hhd_storage_policy.json",
    "k94_updater_config.json",
)


def get_storage_policy() -> Dict[str, Any]:
    with _storage_lock:
        pol = dict(DEFAULT_STORAGE_POLICY)
        if STORAGE_CFG_FILE.is_file():
            try:
                saved = json.loads(STORAGE_CFG_FILE.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    pol.update(saved)
            except Exception:
                pass
        pol["auto_clean_temp_after_render"] = bool(pol.get("auto_clean_temp_after_render", True))
        pol["auto_backup_on_startup"] = bool(pol.get("auto_backup_on_startup", True))
        pol["max_backups_keep"] = max(2, min(20, int(pol.get("max_backups_keep") or 5)))
        pol["temp_retention_days"] = max(1, min(90, int(pol.get("temp_retention_days") or 7)))
        return pol


def save_storage_policy(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _storage_lock:
        cur = get_storage_policy()
        for k in DEFAULT_STORAGE_POLICY:
            if k in (patch or {}):
                cur[k] = patch[k]
        cur = {
            "auto_clean_temp_after_render": bool(cur.get("auto_clean_temp_after_render", True)),
            "auto_backup_on_startup": bool(cur.get("auto_backup_on_startup", True)),
            "max_backups_keep": max(2, min(20, int(cur.get("max_backups_keep") or 5))),
            "temp_retention_days": max(1, min(90, int(cur.get("temp_retention_days") or 7))),
        }
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STORAGE_CFG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STORAGE_CFG_FILE)
        return cur


def _dir_size_bytes(folder: Path) -> Tuple[int, int]:
    total = 0
    count = 0
    if not folder.exists():
        return 0, 0
    for root, _, files in os.walk(folder):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
                count += 1
            except OSError:
                pass
    return total, count


def clean_project_temp_dir(project_dir: Path) -> Dict[str, Any]:
    """
    Dọn sạch thư mục tạm (_clip_cache, _audio_chunks, _grid_raw, slides_concat.txt) của 1 dự án Voice-Slide
    sau khi đã xuất thành công MP4 hoàn chỉnh — GIỮ NGUYÊN 100% file MP4, SRT/ASS, ảnh slides, videos & voice gốc!
    """
    freed = 0
    removed_files = 0
    if not project_dir.is_dir():
        return {"freed_bytes": 0, "removed_files": 0}

    for temp_sub in ("_clip_cache", "_audio_chunks", "_grid_raw"):
        sub_p = project_dir / temp_sub
        if sub_p.is_dir():
            sz, cnt = _dir_size_bytes(sub_p)
            try:
                shutil.rmtree(sub_p, ignore_errors=True)
                freed += sz
                removed_files += cnt
            except Exception:
                pass

    concat_txt = project_dir / "slides_concat.txt"
    if concat_txt.is_file():
        try:
            freed += concat_txt.stat().st_size
            concat_txt.unlink()
            removed_files += 1
        except Exception:
            pass

    return {"freed_bytes": freed, "removed_files": removed_files}


def scan_storage_stats() -> Dict[str, Any]:
    outputs_dir = DATA_DIR / "outputs"
    vs_root = outputs_dir / "VoiceSlide_HHD"
    profiles_dir = DATA_DIR / "profiles"

    out_bytes, out_files = _dir_size_bytes(outputs_dir)
    prof_bytes, _ = _dir_size_bytes(profiles_dir)
    bkp_bytes, bkp_files = _dir_size_bytes(BACKUPS_DIR)

    reclaimable_bytes = 0
    reclaimable_files = 0

    # 1. Rác _clip_cache & _audio_chunks trong VoiceSlide_HHD
    if vs_root.is_dir():
        for proj_d in vs_root.iterdir():
            if not proj_d.is_dir():
                continue
            for tname in ("_clip_cache", "_audio_chunks", "_grid_raw"):
                tp = proj_d / tname
                if tp.is_dir():
                    b, c = _dir_size_bytes(tp)
                    reclaimable_bytes += b
                    reclaimable_files += c

    # 2. Rác webview_* cũ hoặc postprod_uploads / continuity tạm
    for extra_d in (DATA_DIR / "postprod_uploads", DATA_DIR / "ui_live_view"):
        if extra_d.is_dir():
            b, c = _dir_size_bytes(extra_d)
            reclaimable_bytes += b
            reclaimable_files += c

    if DATA_DIR.is_dir():
        for child in DATA_DIR.iterdir():
            if child.is_dir() and (child.name.startswith("webview") or child.name == "ui_profile"):
                b, c = _dir_size_bytes(child)
                reclaimable_bytes += b
                reclaimable_files += c

    disk_free_gb = 0.0
    disk_total_gb = 0.0
    try:
        du = shutil.disk_usage(str(DATA_DIR if DATA_DIR.exists() else APP_DIR))
        disk_free_gb = round(du.free / (1024 ** 3), 2)
        disk_total_gb = round(du.total / (1024 ** 3), 2)
    except Exception:
        pass

    return {
        "ok": True,
        "outputs_mb": round(out_bytes / (1024 * 1024), 1),
        "outputs_files": out_files,
        "profiles_mb": round(prof_bytes / (1024 * 1024), 1),
        "reclaimable_mb": round(reclaimable_bytes / (1024 * 1024), 1),
        "reclaimable_files": reclaimable_files,
        "backups_mb": round(bkp_bytes / (1024 * 1024), 2),
        "backups_count": bkp_files,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "policy": get_storage_policy(),
    }


def clean_temp_storage(
    clean_vs_temp: bool = True,
    clean_uploads_temp: bool = True,
    clean_legacy_webview: bool = True,
    older_than_days: int = 0,
) -> Dict[str, Any]:
    """
    Dọn dẹp toàn bộ file đệm trung gian an toàn 100% (không bao giờ xóa thành phẩm .mp4, .srt, .ass,
    ảnh phân cảnh slides/, videos/, voice gốc hoặc dữ liệu tài khoản).
    """
    freed_bytes = 0
    removed_files = 0
    cutoff_ts = (time.time() - older_than_days * 86400) if older_than_days > 0 else 0.0

    # Đọc danh sách dự án Voice-Slide đang chạy để tránh chạm vào project đang render dở
    active_dirs = set()
    vs_json = DATA_DIR / "voice_slide_projects.json"
    if vs_json.is_file():
        try:
            projs = json.loads(vs_json.read_text(encoding="utf-8"))
            if isinstance(projs, list):
                for p in projs:
                    if str(p.get("status") or "") in ("analyzing", "generating_images", "rendering"):
                        wd = str(p.get("work_dir") or "").strip()
                        if wd:
                            active_dirs.add(os.path.normcase(os.path.abspath(wd)))
        except Exception:
            pass

    if clean_vs_temp:
        vs_root = DATA_DIR / "outputs" / "VoiceSlide_HHD"
        if vs_root.is_dir():
            for proj_d in vs_root.iterdir():
                if not proj_d.is_dir():
                    continue
                if os.path.normcase(os.path.abspath(str(proj_d))) in active_dirs:
                    continue
                if cutoff_ts > 0 and proj_d.stat().st_mtime > cutoff_ts:
                    continue
                res = clean_project_temp_dir(proj_d)
                freed_bytes += res["freed_bytes"]
                removed_files += res["removed_files"]

    if clean_uploads_temp:
        for temp_folder in (DATA_DIR / "postprod_uploads", DATA_DIR / "ui_live_view"):
            if temp_folder.is_dir():
                for item in temp_folder.iterdir():
                    try:
                        if cutoff_ts > 0 and item.stat().st_mtime > cutoff_ts:
                            continue
                        if item.is_file():
                            freed_bytes += item.stat().st_size
                            item.unlink()
                            removed_files += 1
                        elif item.is_dir():
                            b, c = _dir_size_bytes(item)
                            shutil.rmtree(item, ignore_errors=True)
                            freed_bytes += b
                            removed_files += c
                    except Exception:
                        pass

    if clean_legacy_webview and DATA_DIR.is_dir():
        for child in DATA_DIR.iterdir():
            if child.is_dir() and (child.name.startswith("webview") or child.name == "ui_profile"):
                b, c = _dir_size_bytes(child)
                try:
                    shutil.rmtree(child, ignore_errors=True)
                    if not child.exists():
                        freed_bytes += b
                        removed_files += c
                except Exception:
                    pass

    return {
        "ok": True,
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "removed_files": removed_files,
        "stats": scan_storage_stats(),
    }


def create_rotating_backup(reason: str = "manual", max_keep: Optional[int] = None) -> Dict[str, Any]:
    """
    Sao lưu an toàn cơ sở dữ liệu SQLite (bằng sqlite3.backup API chuẩn không sợ khóa WAL)
    kèm toàn bộ các file JSON cấu hình/dự án vào data/backups/*.zip.
    """
    with _storage_lock:
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        policy = get_storage_policy()
        keep = max(2, int(max_keep or policy.get("max_backups_keep") or 5))

        # Tránh tạo quá nhiều bản startup trong cùng 1 giờ
        if reason == "startup":
            existing_startup = sorted(BACKUPS_DIR.glob("k94_backup_*_startup.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
            if existing_startup and (time.time() - existing_startup[0].stat().st_mtime) < 3600:
                return {
                    "ok": True,
                    "skipped": True,
                    "backup_file": existing_startup[0].name,
                }

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_reason = "".join(ch for ch in (reason or "manual") if ch.isalnum() or ch in ("_", "-"))[:20] or "manual"
        zip_name = f"k94_backup_{ts}_{safe_reason}.zip"
        zip_path = BACKUPS_DIR / zip_name

        sqlite_src = DATA_DIR / "muse_tool.sqlite3"
        tmp_sqlite = BACKUPS_DIR / f"_tmp_db_{ts}.sqlite3"

        included: List[str] = []
        try:
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                # 1. Sao lưu nóng SQLite an toàn
                if sqlite_src.is_file():
                    try:
                        src_conn = sqlite3.connect(f"file:{sqlite_src}?mode=ro", uri=True, timeout=5.0)
                        dst_conn = sqlite3.connect(str(tmp_sqlite))
                        try:
                            src_conn.backup(dst_conn)
                        finally:
                            dst_conn.close()
                            src_conn.close()
                        if tmp_sqlite.is_file():
                            zf.write(tmp_sqlite, arcname="data/muse_tool.sqlite3")
                            included.append("muse_tool.sqlite3")
                    except Exception:
                        zf.write(sqlite_src, arcname="data/muse_tool.sqlite3")
                        included.append("muse_tool.sqlite3")

                # 2. Sao lưu các file cấu hình & dự án JSON
                for jname in _CRITICAL_JSON_FILES:
                    jf = DATA_DIR / jname
                    if jf.is_file():
                        zf.write(jf, arcname=f"data/{jname}")
                        included.append(jname)

                # 3. Sao lưu dữ liệu Pro Engine nếu có
                for p_rel in ("pro_engine/data/data.json", "pro_engine/data/secrets.json"):
                    pf = APP_DIR / Path(p_rel)
                    if pf.is_file():
                        zf.write(pf, arcname=p_rel)
                        included.append(p_rel)

                meta = {
                    "created_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                    "version": get_app_version(),
                    "reason": safe_reason,
                    "files": included,
                }
                zf.writestr("backup_meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
        finally:
            if tmp_sqlite.exists():
                try:
                    tmp_sqlite.unlink()
                except Exception:
                    pass

        # Xoay vòng giữ đúng số lượng bản mới nhất
        all_bkps = sorted(BACKUPS_DIR.glob("k94_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_b in all_bkps[keep:]:
            try:
                old_b.unlink()
            except Exception:
                pass

        return {
            "ok": True,
            "backup_file": zip_path.name,
            "size_kb": round(zip_path.stat().st_size / 1024.0, 1) if zip_path.exists() else 0.0,
            "files_count": len(included),
        }


def list_backups() -> List[Dict[str, Any]]:
    if not BACKUPS_DIR.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    for p in sorted(BACKUPS_DIR.glob("k94_backup_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
        meta: Dict[str, Any] = {}
        try:
            with zipfile.ZipFile(p, "r") as zf:
                if "backup_meta.json" in zf.namelist():
                    meta = json.loads(zf.read("backup_meta.json").decode("utf-8"))
        except Exception:
            pass
        out.append({
            "name": p.name,
            "size_kb": round(p.stat().st_size / 1024.0, 1),
            "created_at": meta.get("created_at") or datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m/%Y %H:%M:%S"),
            "version": meta.get("version") or "",
            "reason": meta.get("reason") or "",
            "files_count": len(meta.get("files") or []),
        })
    return out


def restore_backup(backup_name: str, restore_db: bool = False) -> Dict[str, Any]:
    """Khôi phục các file cấu hình/dự án JSON (và tùy chọn cả SQLite DB) từ bản sao lưu."""
    safe_name = os.path.basename(str(backup_name or "").strip())
    target_zip = (BACKUPS_DIR / safe_name).resolve()
    if not target_zip.is_file() or target_zip.parent != BACKUPS_DIR.resolve():
        raise ValueError("Không tìm thấy gói sao lưu hợp lệ.")

    restored: List[str] = []
    with _storage_lock:
        with zipfile.ZipFile(target_zip, "r") as zf:
            for member in zf.namelist():
                norm = member.replace("\\", "/").lstrip("/")
                if norm == "backup_meta.json" or ".." in norm.split("/"):
                    continue
                if norm == "data/muse_tool.sqlite3" and not restore_db:
                    continue
                dest = (APP_DIR / Path(norm)).resolve()
                if not str(dest).startswith(str(APP_DIR.resolve())):
                    continue
                raw = zf.read(member)
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".restore_tmp")
                tmp.write_bytes(raw)
                try:
                    os.replace(tmp, dest)
                    restored.append(norm)
                except PermissionError:
                    if tmp.exists():
                        tmp.unlink(missing_ok=True)
    return {"ok": True, "restored": restored, "restored_count": len(restored)}


def register_storage_backup_routes(app: FastAPI) -> None:
    if getattr(app.state, "hhd_storage_routes_registered", False):
        return

    @app.get("/api/hhd/storage/stats")
    async def api_storage_stats():
        return scan_storage_stats()

    @app.post("/api/hhd/storage/policy")
    async def api_storage_policy(req: Request):
        body = await req.json()
        pol = save_storage_policy(body if isinstance(body, dict) else {})
        return {"ok": True, "policy": pol}

    @app.post("/api/hhd/storage/clean")
    async def api_storage_clean(req: Request):
        body = {}
        try:
            body = await req.json()
        except Exception:
            pass
        days = int((body or {}).get("older_than_days") or 0)
        return clean_temp_storage(
            clean_vs_temp=bool((body or {}).get("clean_vs_temp", True)),
            clean_uploads_temp=bool((body or {}).get("clean_uploads_temp", True)),
            clean_legacy_webview=bool((body or {}).get("clean_legacy_webview", True)),
            older_than_days=max(0, days),
        )

    @app.get("/api/hhd/backups")
    async def api_list_backups():
        return {"ok": True, "backups": list_backups()}

    @app.post("/api/hhd/backups/create")
    async def api_create_backup():
        res = create_rotating_backup(reason="manual")
        return {**res, "backups": list_backups()}

    @app.post("/api/hhd/backups/restore")
    async def api_restore_backup(req: Request):
        body = await req.json()
        bname = str((body or {}).get("name") or "").strip()
        inc_db = bool((body or {}).get("restore_db", False))
        try:
            res = restore_backup(bname, restore_db=inc_db)
            return {**res, "backups": list_backups()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    app.state.hhd_storage_routes_registered = True
