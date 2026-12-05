# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Quản Gia Dự Án, Thư Mục Thư Viện, Tự Cứu Cảnh Lỗi (3x + AI) & Tự Ghép Phim (Batch Guardian)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

3 Trụ cột tự động hóa khép kín:
  1. Phân Chia Thư Mục Riêng Cho Từng Dự Án / Từng Set (Trên Ổ Cứng & Trong Tab Thư Viện):
     - Hỗ trợ đặt tên Dự án ngay ở tab Tạo video, giữ nguyên tên Set ở Chạy theo set & tên Phim ở Single Chat.
     - Gom nhóm gọn gàng toàn bộ video/ảnh trong Thư viện vào từng Thư mục Dự án / Set riêng biệt (không bị trộn lẫn lộn xộn).
  2. Tự Cứu Cảnh Lỗi 2 Tầng Đảm Bảo Hoàn Thành 100%:
     - Tầng 1: Khi cảnh lỗi / treo / không trả file MP4 -> Tự động mở luồng chat Muse sạch mới & Render lại tối đa 3 lần (1/3 -> 2/3 -> 3/3).
     - Tầng 2: Nếu sau 3 lần vẫn chưa tạo được -> Gọi AI Prompt Doctor tự tạo lại Prompt mới (né kiểm duyệt/chống treo nhưng KHÓA ĐỒNG NHẤT 100% nội dung, nhân vật, trang phục, lời thoại & cảnh trước/sau), sau đó tự động Render lại cho đến khi hoàn thành!
  3. Tự Động Ghép Toàn Bộ Cảnh Chung 1 Dự Án / 1 Set Thành 1 Phim Dài Ngay Khi Hoàn Tất:
     - Đợi 100% các cảnh trong Dự án / Set (bao gồm các cảnh đang được cứu lỗi) hoàn tất -> Tự chuẩn hóa FFmpeg (độ phân giải, 30fps, âm thanh Stereo đồng bộ) và ghép theo đúng thứ tự Cảnh 1 -> Cảnh N thành 1 file MP4 hoàn chỉnh nằm ngay đầu Thư mục Dự án trong Thư viện!
"""

import asyncio
import inspect
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from . import APP_DIR, DATA_DIR

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_guardian_lock = threading.RLock()
_merge_exec_lock = threading.Lock()
_merging_batch_ids: Set[str] = set()
_watcher_started = False

DEFAULT_GUARDIAN_CONFIG: Dict[str, Any] = {
    "auto_merge_on_complete": True,
    "raw_retry_limit": 3,
    "ai_rewrite_after_retries": True,
    "ai_max_rewrite_rounds": 3,
    "post_ai_attempts_per_round": 2,
    "library_folder_view": True,
}


def _get_state_file_path() -> Path:
    try:
        from backend import database
        d_dir = Path(getattr(database, "DATA_DIR", DATA_DIR))
    except Exception:
        d_dir = Path(DATA_DIR)
    d_dir.mkdir(parents=True, exist_ok=True)
    return d_dir / "batch_guardian_state.json"


def _get_ffmpeg_bin(name: str) -> str:
    cand1 = APP_DIR / "ffmpeg" / "bin" / f"{name}.exe"
    if cand1.is_file():
        return str(cand1)
    cand2 = APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.is_file():
        return str(cand2)
    return name


def _safe_folder_slug(text: str, default: str = "Du_An_Video") -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:75] if s else default


def _load_guardian_store() -> Dict[str, Any]:
    fp = _get_state_file_path()
    base = {
        "config": dict(DEFAULT_GUARDIAN_CONFIG),
        "task_states": {},
        "merged_batches": {},
        "batch_auto_merge": {},
    }
    with _guardian_lock:
        if not fp.is_file():
            return base
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if isinstance(raw.get("config"), dict):
                    base["config"].update(raw["config"])
                for k in ("task_states", "merged_batches", "batch_auto_merge"):
                    if isinstance(raw.get(k), dict):
                        base[k] = raw[k]
        except Exception:
            pass
    return base


def _save_guardian_store(store: Dict[str, Any]) -> None:
    fp = _get_state_file_path()
    with _guardian_lock:
        # Giữ gọn bộ nhớ task_states tối đa 800 task gần nhất
        ts = store.get("task_states")
        if isinstance(ts, dict) and len(ts) > 800:
            sorted_keys = sorted(ts.keys(), key=lambda k: float((ts[k] or {}).get("updated_at") or 0), reverse=True)[:600]
            store["task_states"] = {k: ts[k] for k in sorted_keys}
        tmp = fp.with_name(f"{fp.stem}.{uuid.uuid4().hex[:6]}.tmp")
        try:
            tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
            for _ in range(5):
                try:
                    os.replace(str(tmp), str(fp))
                    break
                except OSError:
                    time.sleep(0.03)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass


def get_guardian_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_GUARDIAN_CONFIG)
    cfg.update(_load_guardian_store().get("config") or {})
    cfg["auto_merge_on_complete"] = bool(cfg.get("auto_merge_on_complete", True))
    cfg["raw_retry_limit"] = max(1, min(10, int(cfg.get("raw_retry_limit") or 3)))
    cfg["ai_rewrite_after_retries"] = bool(cfg.get("ai_rewrite_after_retries", True))
    cfg["ai_max_rewrite_rounds"] = max(1, min(5, int(cfg.get("ai_max_rewrite_rounds") or 3)))
    cfg["post_ai_attempts_per_round"] = max(1, min(4, int(cfg.get("post_ai_attempts_per_round") or 2)))
    cfg["library_folder_view"] = bool(cfg.get("library_folder_view", True))
    return cfg


def save_guardian_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _guardian_lock:
        store = _load_guardian_store()
        cur = dict(DEFAULT_GUARDIAN_CONFIG)
        cur.update(store.get("config") or {})
        for k in DEFAULT_GUARDIAN_CONFIG:
            if k in patch:
                cur[k] = patch[k]
        store["config"] = cur
        _save_guardian_store(store)
    return get_guardian_config()


def _probe_duration(file_path: str) -> float:
    ffprobe = _get_ffmpeg_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", file_path],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=15,
        ).decode("utf-8", errors="ignore").strip()
        val = float(out)
        return val if val > 0 else 0.0
    except Exception:
        return 0.0


def _probe_has_audio(file_path: str) -> bool:
    ffprobe = _get_ffmpeg_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", file_path],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=10,
        ).decode("utf-8", errors="ignore").strip()
        return "audio" in out.lower()
    except Exception:
        return False


def merge_project_videos_ffmpeg(videos: List[str], out_path: Path, ratio: str = "9:16") -> bool:
    """Ghép nối toàn bộ cảnh của Dự án / Set theo chuẩn 2 bước không lệch tiếng, chịu tải 100+ cảnh."""
    valid_vids = [v for v in videos if v and os.path.isfile(v) and os.path.getsize(v) >= 4096]
    if not valid_vids:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if len(valid_vids) == 1:
        shutil.copy2(valid_vids[0], out_path)
        return out_path.is_file()

    w, h = (1080, 1920) if str(ratio).strip() != "16:9" else (1920, 1080)
    ffmpeg = _get_ffmpeg_bin("ffmpeg")
    tmp_dir = out_path.parent / f"_gmerge_{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        norm_files: List[Path] = []
        vf_str = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p"
        )
        for idx, vp in enumerate(valid_vids):
            has_a = _probe_has_audio(vp)
            seg_out = tmp_dir / f"seg_{idx:04d}.mp4"
            if has_a:
                cmd_seg = [
                    ffmpeg, "-y", "-i", vp,
                    "-vf", vf_str,
                    "-af", "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-video_track_timescale", "30000",
                    str(seg_out),
                ]
            else:
                dur = max(0.5, _probe_duration(vp) or 10.0)
                cmd_seg = [
                    ffmpeg, "-y", "-i", vp,
                    "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-vf", vf_str,
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-shortest",
                    "-video_track_timescale", "30000",
                    str(seg_out),
                ]
            r_seg = subprocess.run(cmd_seg, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=240)
            if r_seg.returncode == 0 and seg_out.is_file() and seg_out.stat().st_size > 1024:
                norm_files.append(seg_out)

        if not norm_files:
            return False
        if len(norm_files) == 1:
            shutil.copy2(norm_files[0], out_path)
            return out_path.is_file()

        concat_txt = tmp_dir / "concat_list.txt"
        concat_lines = ["file '" + str(nf.resolve()).replace("'", "'\\''") + "'" for nf in norm_files]
        concat_txt.write_text("\n".join(concat_lines), encoding="utf-8")

        tmp_final = out_path.with_name(f"_tmp_{out_path.name}")
        cmd_concat = [
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c", "copy",
            "-movflags", "+faststart",
            str(tmp_final),
        ]
        proc = subprocess.run(cmd_concat, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=600)
        if proc.returncode == 0 and tmp_final.is_file() and tmp_final.stat().st_size > 4096:
            os.replace(str(tmp_final), str(out_path))
            return True
        tmp_final.unlink(missing_ok=True)
        return False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _is_specialized_external_merger_batch(batch_id: str, set_name: str) -> bool:
    """Các lô Affiliate / VoiceSlide / MV / Auto-Movie đã có bộ lồng nhạc/TTS/Sub riêng thì để bộ riêng ghép tránh đè."""
    bid = str(batch_id or "")
    sn = str(set_name or "")
    if sn.startswith("AFF ·") or bid.startswith("aff_"):
        return True
    if bid.startswith(("batch_vsvid_", "batch_vsimg_", "batch_apvid_", "batch_am_")):
        return True
    return False


def _resolve_batch_display_title_and_type(
    conn: Any,
    batch_id: str,
    b_row: Optional[Dict[str, Any]],
    sample_file: str = "",
) -> Tuple[str, str, str]:
    """
    Xác định `(folder_key, folder_title, badge_type)` chuẩn xác để gom nhóm Thư viện theo từng Dự án / từng Set riêng biệt!
    """
    bid = str(batch_id or "").strip()
    if not bid or bid == "hhd_postprod":
        return ("folder_postprod", "✂ Xưởng Hậu Kỳ & Video Đã Ghép", "postprod")

    sname = str((b_row or {}).get("set_name") or "").strip()
    multi_set = bool((b_row or {}).get("multi_set"))
    odir = str((b_row or {}).get("output_dir") or "").strip()

    # 1. Kiểm tra dự án Single Chat (Film Project)
    try:
        fp_link = conn.execute("SELECT project_id FROM film_batch_projects WHERE batch_id = ? LIMIT 1", (bid,)).fetchone()
        pid_val = fp_link["project_id"] if isinstance(fp_link, dict) else (fp_link[0] if fp_link else None)
        if pid_val:
            pid = str(pid_val)
            fp_row = conn.execute("SELECT name FROM film_projects WHERE id = ?", (pid,)).fetchone()
            nm_val = fp_row["name"] if isinstance(fp_row, dict) else (fp_row[0] if fp_row else None)
            fp_name = str(nm_val or sname or pid).strip()
            return (f"film_{pid}", f"🎬 Single Chat · {fp_name}", "film")
    except Exception:
        pass

    # 2. Dự án Voice -> Video / MV Ca Sĩ (gom các sub-batch cùng thư mục dự án cha vào chung 1 Thư mục!)
    if bid.startswith(("batch_vsvid_", "batch_vsimg_", "batch_apvid_")):
        clean_vs = re.sub(r"^\[[^\]]+\]\s*", "", sname).strip()
        if odir:
            p_odir = Path(odir)
            proj_folder = p_odir.parent if p_odir.name.lower() in ("videos", "images", "clips") else p_odir
            return (f"vs_{proj_folder.name}", f"🎙 Dự án Voice/MV · {clean_vs or proj_folder.name}", "voiceslide")
        return (f"vs_{bid}", f"🎙 Dự án Voice/MV · {clean_vs or bid}", "voiceslide")

    # 3. Auto-Movie 1-Click
    if bid.startswith("batch_am_") or sname.startswith("[Auto-Movie]"):
        clean_am = re.sub(r"^\[Auto-Movie\]\s*", "", sname).strip() or bid
        return (f"am_{bid}", f"⚡ Auto-Movie · {clean_am}", "automovie")

    # 4. Video Affiliate
    if sname.startswith("AFF ·") or bid.startswith("aff_"):
        clean_aff = re.sub(r"^AFF\s*·\s*", "", sname).strip() or bid
        return (f"aff_{bid}", f"🛍 Affiliate · {clean_aff}", "affiliate")

    # 5. Chạy theo Set
    if multi_set:
        return (f"set_{bid}", f"📦 Set Video · {sname or f'Set #{bid[:6]}'}", "set")

    # 6. Tạo Video / Tạo Ảnh theo Đợt Dự Án
    if sname:
        return (f"batch_{bid}", f"🎥 Dự án · {sname}", "project")

    # Fallback tên đẹp từ tên thư mục hoặc thời gian tạo
    if odir:
        dn = Path(odir).name
        if dn and not dn.startswith("batch_"):
            return (f"batch_{bid}", f"🎥 Dự án · {dn}", "project")

    cat = str((b_row or {}).get("created_at") or "")
    dt_lbl = ""
    if cat:
        try:
            dt = datetime.fromisoformat(cat.replace("Z", "+00:00")).astimezone()
            dt_lbl = dt.strftime("%d/%m %H:%M")
        except Exception:
            dt_lbl = cat[:16]
    return (f"batch_{bid}", f"🎥 Đợt tạo #{bid[:6]}" + (f" ({dt_lbl})" if dt_lbl else ""), "project")


def merge_batch_now(batch_id: str, force_partial: bool = False) -> Optional[Dict[str, Any]]:
    """
    Thực hiện ghép nối toàn bộ các cảnh `done` của `batch_id` theo đúng thứ tự `seq ASC` thành 1 file MP4 hoàn chỉnh,
    lưu ngay trong thư mục riêng của Dự án/Set đó và đưa lên đầu Thư mục trong Thư viện!
    """
    from backend import database

    bid = str(batch_id or "").strip()
    if not bid:
        return None

    with _guardian_lock:
        if bid in _merging_batch_ids:
            return None
        _merging_batch_ids.add(bid)

    try:
        with database._db_lock:
            conn = database.get_conn()
            conn.row_factory = lambda c, r: {col[0]: r[i] for i, col in enumerate(c.description)}
            try:
                b_row = conn.execute("SELECT * FROM batches WHERE id = ?", (bid,)).fetchone()
                if not b_row or str(b_row.get("kind") or "video").lower() != "video":
                    return None
                t_rows = conn.execute(
                    """
                    SELECT id, seq, scene_no, status, output_file, prompt
                    FROM tasks
                    WHERE batch_id = ? AND archived = 0
                    ORDER BY seq ASC
                    """,
                    (bid,),
                ).fetchall()
                lib_fallback_rows = (
                    conn.execute(
                        """
                        SELECT id, seq, output_file
                        FROM library_items
                        WHERE batch_id = ? AND archived = 0 AND kind = 'video'
                        ORDER BY CASE WHEN seq > 0 THEN seq ELSE 999999 END ASC, created_at ASC
                        """,
                        (bid,),
                    ).fetchall()
                    if force_partial
                    else []
                )
                _, disp_title, _ = _resolve_batch_display_title_and_type(conn, bid, b_row)
            finally:
                conn.close()

        if not t_rows and not force_partial:
            return None

        non_cancelled = [t for t in (t_rows or []) if str(t.get("status") or "") != "cancelled"]
        done_clips: List[str] = []
        for t in non_cancelled:
            of = str(t.get("output_file") or "").strip()
            if (
                t.get("status") == "done"
                and of
                and os.path.isfile(of)
                and os.path.getsize(of) >= 4096
                and not os.path.basename(of).startswith(("00_VIDEO_GHEP_", "01_Video_Hoan_Chinh", "PHIM_HOAN_CHINH_"))
            ):
                done_clips.append(of)

        if force_partial and len(done_clips) < 2 and lib_fallback_rows:
            for lr in lib_fallback_rows:
                of = str(lr.get("output_file") or "").strip()
                if (
                    int(lr.get("seq") or 0) != 0
                    and of
                    and of not in done_clips
                    and os.path.isfile(of)
                    and os.path.getsize(of) >= 4096
                    and not os.path.basename(of).startswith(("00_VIDEO_GHEP_", "01_Video_Hoan_Chinh", "PHIM_HOAN_CHINH_"))
                ):
                    done_clips.append(of)

        if not force_partial:
            # Chế độ tự động: Đảm bảo 100% các cảnh trong Dự án/Set đã xong đủ (tối thiểu 2 cảnh) mới tự ghép!
            if len(non_cancelled) < 2 or len(done_clips) < len(non_cancelled):
                return None
        else:
            if len(done_clips) < 2:
                raise ValueError("Cần tối thiểu 2 cảnh video đã hoàn tất trong dự án/set này để ghép nối!")

        clips_sig = "|".join(f"{os.path.basename(p)}:{os.path.getsize(p)}" for p in done_clips)
        store = _load_guardian_store()
        prev_merged = (store.get("merged_batches") or {}).get(bid) or {}
        if (
            not force_partial
            and prev_merged.get("clips_sig") == clips_sig
            and prev_merged.get("merged_file")
            and os.path.isfile(str(prev_merged["merged_file"]))
        ):
            return prev_merged

        clean_label = re.sub(r"^(?:🎬|📦|🎥|🎙|⚡|🛍)\s*(?:Single Chat|Set Video|Dự án|Đợt tạo|Affiliate|Auto-Movie)\s*·?\s*", "", disp_title).strip()
        safe_name = _safe_folder_slug(clean_label or bid, f"Set_{bid[:6]}")

        out_dir_raw = str(b_row.get("output_dir") or "").strip()
        out_dir = Path(out_dir_raw) if out_dir_raw else Path(done_clips[0]).parent
        out_dir.mkdir(parents=True, exist_ok=True)

        merged_mp4 = out_dir / f"00_VIDEO_GHEP_{safe_name}.mp4"
        ratio = str(b_row.get("ratio") or "9:16")

        with _merge_exec_lock:
            ok = merge_project_videos_ffmpeg(done_clips, merged_mp4, ratio=ratio)
        if not ok or not merged_mp4.is_file():
            return None

        total_dur = round(_probe_duration(str(merged_mp4)), 2)
        lib_id = f"lib_gmerge_{bid[:16]}"
        now_iso = database.now_iso()
        lib_prompt = f"🎬 [VIDEO GHÉP HOÀN CHỈNH · {len(done_clips)} cảnh · {round(total_dur)}s] {clean_label or bid}"

        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute("DELETE FROM library_items WHERE id = ?", (lib_id,))
                conn.execute(
                    """
                    INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived)
                    VALUES (?, ?, ?, 0, 'video', ?, ?, ?, 0)
                    """,
                    (lib_id, f"merged_{bid[:12]}", bid, lib_prompt, str(merged_mp4), now_iso),
                )
                conn.commit()
            finally:
                conn.close()

        merge_info = {
            "batch_id": bid,
            "title": clean_label or bid,
            "merged_file": str(merged_mp4),
            "scene_count": len(done_clips),
            "duration": total_dur,
            "clips_sig": clips_sig,
            "merged_at": now_iso,
        }
        with _guardian_lock:
            st2 = _load_guardian_store()
            st2.setdefault("merged_batches", {})[bid] = merge_info
            _save_guardian_store(st2)

        database.log_event(
            f"🎬 [Tự Ghép Dự Án/Set] Đã tự động ghép nối {len(done_clips)} cảnh của '{clean_label or bid}' ({total_dur}s) thành 1 video hoàn chỉnh trong Thư viện!",
            "info",
        )
        try:
            import hhd_pro_upgrades
            hhd_pro_upgrades.send_notification_bg(
                f"🎉 Dự án / Set '{clean_label or bid}' đã hoàn tất 100% ({len(done_clips)} cảnh) và tự động ghép xong file MP4 dài {total_dur}s!\n📂 Lưu tại: {merged_mp4}"
            )
        except Exception:
            pass
        return merge_info
    finally:
        with _guardian_lock:
            _merging_batch_ids.discard(bid)


def _attempt_two_stage_task_recovery(task_id: str, acc_id: str = "", acc_name: str = "") -> bool:
    """
    Thực thi chuẩn xác quy trình Tự Cứu Cảnh Lỗi 2 Tầng:
      - Tầng 1: Render lại nguyên bản tối đa 3 lần (trên phòng chat Muse sạch mới + xoay sang nick khỏe nếu nick cũ lỗi).
      - Tầng 2: Nếu sau 3 lần vẫn lỗi -> Gọi AI tạo lại Prompt (giữ nguyên 100% nội dung, nhân vật, lời thoại & đồng nhất cảnh trước/sau) rồi Render lại cho hoàn thành!
    Trả về True nếu task đã được xếp hàng chạy lại, False nếu không cần hoặc đã chạm trần bảo vệ tối đa.
    """
    from backend import database, muse_worker

    qm = muse_worker.queue_manager
    if qm._stop_event.is_set() or not task_id:
        return False

    cfg = get_guardian_config()
    raw_limit = int(cfg.get("raw_retry_limit") or 3)
    ai_enabled = bool(cfg.get("ai_rewrite_after_retries", True))
    max_ai_rounds = int(cfg.get("ai_max_rewrite_rounds") or 3)
    post_ai_cap = int(cfg.get("post_ai_attempts_per_round") or 2)

    with database._db_lock:
        conn = database.get_conn()
        conn.row_factory = lambda c, r: {col[0]: r[i] for i, col in enumerate(c.description)}
        try:
            t_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not t_row:
                return False
            b_id = str(t_row.get("batch_id") or "")
            b_row = conn.execute("SELECT * FROM batches WHERE id = ?", (b_id,)).fetchone() if b_id else None
            fp_link = (
                conn.execute("SELECT project_id FROM film_batch_projects WHERE batch_id = ? LIMIT 1", (b_id,)).fetchone()
                if b_id
                else None
            )
            is_film_batch = bool(fp_link and fp_link.get("project_id"))

            a_row = conn.execute("SELECT auth_status, enabled FROM accounts WHERE id = ?", (acc_id,)).fetchone() if acc_id else None
            r_other = conn.execute(
                "SELECT COUNT(*) AS cnt FROM accounts WHERE archived = 0 AND enabled = 1 AND id != ? AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')",
                (acc_id or "",),
            ).fetchone()
            other_live_cnt = int((r_other or {}).get("cnt") or 0)
            r_any = conn.execute(
                "SELECT COUNT(*) AS cnt FROM accounts WHERE archived = 0 AND enabled = 1 AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')"
            ).fetchone()
            any_live_cnt = int((r_any or {}).get("cnt") or 0)
        finally:
            conn.close()

    t_status = str(t_row.get("status") or "")
    t_seq = t_row.get("seq") or task_id
    kind = str((b_row or {}).get("kind") or "video").lower()
    ratio = str((b_row or {}).get("ratio") or "9:16")
    t_out = str(t_row.get("output_file") or "")

    # Nếu đã hoàn tất -> xóa bộ đếm lỗi
    if t_status == "done":
        with _guardian_lock:
            st = _load_guardian_store()
            if task_id in st.get("task_states", {}):
                st["task_states"].pop(task_id, None)
                _save_guardian_store(st)
        return False

    if t_status not in ("failed", "needs_review"):
        return False

    # Kiểm tra file thực tế đã tải xong trên ổ cứng chưa
    min_bytes = 1024 if kind == "image" else 4096
    if t_out and os.path.isfile(t_out) and os.path.getsize(t_out) >= min_bytes:
        qm._update_task_state(task_id, status="done", phase="done", error="", output_file=t_out)
        try:
            qm._check_batch_completion(b_id)
        except Exception:
            pass
        return False

    err_str = str(t_row.get("error") or "")
    low_err = err_str.lower()

    # Không retry nếu lỗi chặn vùng địa lý cố định hoặc không còn bất kỳ tài khoản Muse nào sống
    if "unavailable for this account in your region" in low_err or "not available in your region" in low_err:
        return False
    if any_live_cnt <= 0:
        return False

    # Xử lý Cooldown nick lỗi thông qua hhd_pro_upgrades nếu có
    a_auth = str((a_row or {}).get("auth_status") or "")
    try:
        import hhd_pro_upgrades

        if acc_id and hhd_pro_upgrades._is_failover_worthy_error(err_str, a_auth):
            adv_cfg = hhd_pro_upgrades.load_adv_config()
            cd_mins = int(adv_cfg.get("account_cooldown_minutes") or 15)
            is_quota = any(q in low_err for q in ("no credit", "insufficient credit", "hết credit", "hết lượt", "quota", "daily limit", "limit reached"))
            is_hard_unauth = any(p in low_err for p in ("unauthorized", "chưa đăng nhập", "đã hết phiên", "logged_out")) or a_auth.lower() == "expired"
            cd_sec = max(cd_mins, 60 if is_quota else cd_mins) * 60 if (is_hard_unauth or is_quota) else 45
            with hhd_pro_upgrades._runtime_lock:
                hhd_pro_upgrades._account_cooldown_until[acc_id] = time.time() + cd_sec
                hhd_pro_upgrades._account_cooldown_reason[acc_id] = (err_str or a_auth)[:120]
            if is_hard_unauth and a_auth.lower() == "expired" and other_live_cnt > 0:
                with database._db_lock:
                    c_dis = database.get_conn()
                    try:
                        c_dis.execute("UPDATE accounts SET enabled = 0 WHERE id = ?", (acc_id,))
                        c_dis.commit()
                    finally:
                        c_dis.close()
                # Không tính lỗi chết phiên nick vào 3 lượt thử render của cảnh!
                now_iso = database.now_iso()
                keep_th = t_row.get("thread_url") if is_film_batch else None
                with database._db_lock:
                    c_rq = database.get_conn()
                    try:
                        c_rq.execute(
                            "UPDATE tasks SET status = 'queued', phase = 'failover_requeued', account_id = NULL, thread_url = ?, error = '', updated_at = ? WHERE id = ?",
                            (keep_th, now_iso, task_id),
                        )
                        c_rq.commit()
                    finally:
                        c_rq.close()
                database.log_event(
                    f"[Auto-Failover] Nick '{acc_name or acc_id}' hết phiên -> Đã chuyển Cảnh #{t_seq} sang nick sống khác (không mất lượt thử)!",
                    "warning",
                    task_id,
                )
                return True
    except Exception:
        pass

    with _guardian_lock:
        store = _load_guardian_store()
        t_state = dict((store.get("task_states") or {}).get(task_id) or {
            "raw_retries": 0,
            "ai_rewrites": 0,
            "post_ai_retries": 0,
            "original_prompt": str(t_row.get("prompt") or ""),
        })

    raw_retries = int(t_state.get("raw_retries") or 0)
    ai_rewrites = int(t_state.get("ai_rewrites") or 0)
    post_ai_retries = int(t_state.get("post_ai_retries") or 0)
    keep_thread = t_row.get("thread_url") if is_film_batch else None
    now_iso = database.now_iso()

    # =========================================================================
    # TẦNG 1: TỰ ĐỘNG RENDER LẠI NGUYÊN BẢN ĐỦ 3 LẦN (TRÊN PHÒNG CHAT SẠCH MỚI)
    # =========================================================================
    if raw_retries < raw_limit:
        raw_retries += 1
        t_state["raw_retries"] = raw_retries
        t_state["updated_at"] = time.time()
        with _guardian_lock:
            store = _load_guardian_store()
            store.setdefault("task_states", {})[task_id] = t_state
            _save_guardian_store(store)

        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'queued',
                        phase = ?,
                        phase_at = ?,
                        account_id = NULL,
                        thread_url = ?,
                        sent_prompt = NULL,
                        error = '',
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (f"retry_{raw_retries}_of_{raw_limit}", now_iso, keep_thread, now_iso, task_id),
                )
                conn.execute("DELETE FROM task_segments WHERE task_id = ? AND status != 'done'", (task_id,))
                conn.commit()
            finally:
                conn.close()

        short_e = (err_str or "Chưa nhận được video").replace("\n", " ")[:95]
        database.log_event(
            f"🔁 [Tự Render Lại {raw_retries}/{raw_limit}] Cảnh #{t_seq} lỗi ({short_e}) → Đang tự động render lại lần {raw_retries}/{raw_limit} trên luồng sạch!",
            "warning",
            task_id,
        )
        return True

    # =========================================================================
    # TẦNG 2: SAU 3 LẦN VẪN LỖI -> AI TỰ VIẾT LẠI PROMPT (GIỮ NỘI DUNG & ĐỒNG NHẤT) RỒI RENDER TIẾP
    # =========================================================================
    if not ai_enabled:
        return False

    # Nếu đang trong một đợt AI đã viết lại và còn lượt thử phụ của đợt đó (VD thử lần 2 với bản AI vừa viết)
    if ai_rewrites > 0 and post_ai_retries < post_ai_cap:
        post_ai_retries += 1
        t_state["post_ai_retries"] = post_ai_retries
        t_state["updated_at"] = time.time()
        with _guardian_lock:
            store = _load_guardian_store()
            store.setdefault("task_states", {})[task_id] = t_state
            _save_guardian_store(store)

        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'queued',
                        phase = ?,
                        phase_at = ?,
                        account_id = NULL,
                        thread_url = ?,
                        sent_prompt = NULL,
                        error = '',
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (f"ai_retry_{ai_rewrites}_{post_ai_retries}", now_iso, keep_thread, now_iso, task_id),
                )
                conn.execute("DELETE FROM task_segments WHERE task_id = ? AND status != 'done'", (task_id,))
                conn.commit()
            finally:
                conn.close()

        database.log_event(
            f"🔁 [Render Lại Bản AI · Đợt {ai_rewrites}] Cảnh #{t_seq} thử lại lần {post_ai_retries}/{post_ai_cap} với Prompt đồng nhất AI đã tối ưu...",
            "warning",
            task_id,
        )
        return True

    if ai_rewrites >= max_ai_rounds:
        database.log_event(
            f"⚠️ Cảnh #{t_seq} đã thử đủ {raw_limit} lần gốc + {max_ai_rounds} đợt AI viết lại mà Muse vẫn từ chối. Tạm dừng cảnh này để kiểm tra tay.",
            "error",
            task_id,
        )
        return False

    # Bắt đầu đợt AI tạo lại Prompt đồng nhất mới!
    ai_rewrites += 1
    post_ai_retries = 1
    cur_prompt = str(t_row.get("prompt") or "").strip()

    database.log_event(
        f"🧠 [AI Cứu Cảnh Tự Động · Đợt {ai_rewrites}/{max_ai_rounds}] Cảnh #{t_seq} chưa qua sau {raw_limit} lần render → AI đang viết lại Prompt mới (khóa 100% nội dung & đồng nhất nhân vật)...",
        "warning",
        task_id,
    )

    rewritten_prompt = cur_prompt
    try:
        from .prompt_rewriter import load_task_continuity_context, rewrite_single_prompt_consistent

        ctx = load_task_continuity_context(database, task_id=task_id)
        is_timeout_or_hang = any(k in low_err for k in ("timeout", "quá thời gian", "không có phản hồi media", "already rendering"))
        chosen_mode = "concise_antihang" if is_timeout_or_hang else "policy_safe"
        extra_inst = (
            "Meta Muse failed to render this exact scene 3 times in a row. "
            "Keep 100% of the exact story event, character identities, outfits, setting, and quoted spoken dialogue, "
            "but simplify overly complex multi-stage camera movements into ONE smooth, steady, natural cinematic shot "
            "and soften any sensitive/moderation-triggering words so Meta Muse renders the MP4 reliably on the first try."
        )
        if ai_rewrites >= 2:
            extra_inst += " Make the visual action even cleaner, calmer, and more straightforward (medium or close-up shot with gentle motion)."

        rw_res = rewrite_single_prompt_consistent(
            prompt_text=cur_prompt,
            mode=chosen_mode,
            custom_instruction=extra_inst,
            lock_dialogue=True,
            prev_scenes=ctx.get("prev_scenes") or [],
            next_scenes=ctx.get("next_scenes") or [],
            task_error=err_str,
            film_rules=str(ctx.get("film_rules") or ""),
            kind=kind,
            ratio=ratio,
            duration=int((b_row or {}).get("duration") or 10),
        )
        if rw_res.get("rewritten_prompt"):
            rewritten_prompt = str(rw_res["rewritten_prompt"]).strip()
    except Exception as ai_exc:
        database.log_event(f"[AI Cứu Cảnh] Cảnh báo gọi AI viết lại Cảnh #{t_seq}: {ai_exc}", "warning", task_id)

    t_state["ai_rewrites"] = ai_rewrites
    t_state["post_ai_retries"] = post_ai_retries
    t_state["updated_at"] = time.time()
    with _guardian_lock:
        store = _load_guardian_store()
        store.setdefault("task_states", {})[task_id] = t_state
        _save_guardian_store(store)

    with database._db_lock:
        conn = database.get_conn()
        try:
            conn.execute(
                """
                UPDATE tasks
                SET prompt = ?,
                    sent_prompt = NULL,
                    effective_refs_json = NULL,
                    effective_ref_plan_json = NULL,
                    status = 'queued',
                    phase = ?,
                    phase_at = ?,
                    account_id = NULL,
                    thread_url = ?,
                    error = '',
                    updated_at = ?
                WHERE id = ?
                """,
                (rewritten_prompt, f"ai_rewritten_round_{ai_rewrites}", now_iso, keep_thread, now_iso, task_id),
            )
            conn.execute("DELETE FROM task_segments WHERE task_id = ?", (task_id,))
            conn.commit()
        finally:
            conn.close()

    database.log_event(
        f"✨ [AI Đã Tạo Lại Prompt Đồng Nhất · Đợt {ai_rewrites}] Đã cập nhật Prompt mới cho Cảnh #{t_seq} & xếp hàng render lại ngay cho hoàn thành!",
        "info",
        task_id,
    )
    return True


def _guardian_background_loop() -> None:
    """
    Luồng canh gác ngầm thông minh (chạy mỗi 5 giây):
      1. Khi hàng đợi đang chạy (`qm.running`): tự động quét cứu các task `failed / needs_review` bị sót (VD do trình duyệt ngầm tắt đột ngột).
      2. Kiểm tra mọi Dự án / Set video đã hoàn tất 100% số cảnh -> Tự động ghép nối thành 1 video MP4 dài nằm ngay đầu Thư mục Dự án trong Thư viện!
    """
    from backend import database, muse_worker

    while True:
        time.sleep(5.0)
        try:
            cfg = get_guardian_config()
            qm = muse_worker.queue_manager

            # 1. Tự quét cứu các task bị kẹt needs_review / failed khi QueueManager đang bật chạy
            if qm.running and not qm._stop_event.is_set():
                stuck_ids: List[str] = []
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        rows = conn.execute(
                            """
                            SELECT id, account_id FROM tasks
                            WHERE archived = 0 AND status IN ('failed', 'needs_review')
                            ORDER BY seq ASC LIMIT 6
                            """
                        ).fetchall()
                        stuck_ids = [(str(r[0]), str(r[1] or "")) for r in (rows or [])]
                    finally:
                        conn.close()

                for s_tid, s_acc in stuck_ids:
                    if qm._stop_event.is_set():
                        break
                    _attempt_two_stage_task_recovery(s_tid, acc_id=s_acc)

            # 2. Tự động ghép nối các Dự án / Set đã hoàn tất 100% các cảnh
            if cfg.get("auto_merge_on_complete", True):
                store = _load_guardian_store()
                overrides = store.get("batch_auto_merge") or {}
                already_merged = store.get("merged_batches") or {}

                candidate_batches: List[str] = []
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        b_rows = conn.execute(
                            """
                            SELECT id, set_name FROM batches
                            WHERE kind = 'video'
                            ORDER BY created_at DESC LIMIT 35
                            """
                        ).fetchall()
                        for br in (b_rows or []):
                            bid, sname = str(br[0]), str(br[1] or "")
                            if _is_specialized_external_merger_batch(bid, sname):
                                continue
                            if overrides.get(bid) is False:
                                continue
                            t_stats = conn.execute(
                                """
                                SELECT
                                    COUNT(*),
                                    SUM(CASE WHEN status = 'done' AND output_file IS NOT NULL AND output_file != '' THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END)
                                FROM tasks
                                WHERE batch_id = ? AND archived = 0
                                """,
                                (bid,),
                            ).fetchone()
                            if not t_stats:
                                continue
                            total_cnt = int(t_stats[0] or 0)
                            done_cnt = int(t_stats[1] or 0)
                            canc_cnt = int(t_stats[2] or 0)
                            effective_total = total_cnt - canc_cnt
                            if effective_total >= 2 and done_cnt == effective_total:
                                prev_m = already_merged.get(bid)
                                if not prev_m or int(prev_m.get("scene_count") or 0) != done_cnt or not os.path.isfile(str(prev_m.get("merged_file") or "")):
                                    candidate_batches.append(bid)
                    finally:
                        conn.close()

                for c_bid in candidate_batches[:2]:
                    try:
                        merge_batch_now(c_bid, force_partial=False)
                    except Exception:
                        pass
        except Exception:
            pass


def build_library_project_folders(kind: str = "video") -> List[Dict[str, Any]]:
    """
    Gom toàn bộ `library_items` thành danh sách Thư mục Dự án / Set ngăn nắp,
    mỗi Dự án hoặc Set nằm gọn trong 1 thư mục riêng kèm Video Ghép Hoàn Chỉnh trên đầu!
    """
    from backend import database

    k_norm = str(kind or "video").strip().lower()
    store = _load_guardian_store()
    merged_map = store.get("merged_batches") or {}

    with database._db_lock:
        conn = database.get_conn()
        conn.row_factory = lambda c, r: {col[0]: r[i] for i, col in enumerate(c.description)}
        try:
            items = conn.execute(
                """
                SELECT id, task_id, batch_id, seq, kind, prompt, output_file, created_at
                FROM library_items
                WHERE archived = 0 AND kind = ?
                ORDER BY created_at DESC
                """,
                (k_norm,),
            ).fetchall()

            batches_by_id: Dict[str, Dict[str, Any]] = {}
            for br in conn.execute("SELECT * FROM batches").fetchall():
                batches_by_id[str(br["id"])] = br

            # Đếm tiến độ thực tế trên bảng tasks cho từng batch_id
            task_progress_by_batch: Dict[str, Tuple[int, int, int]] = {}
            for tr in conn.execute(
                """
                SELECT batch_id,
                       COUNT(*) as total_cnt,
                       SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) as done_cnt,
                       SUM(CASE WHEN status IN ('failed', 'needs_review') THEN 1 ELSE 0 END) as err_cnt
                FROM tasks WHERE archived = 0 GROUP BY batch_id
                """
            ).fetchall():
                if tr["batch_id"]:
                    task_progress_by_batch[str(tr["batch_id"])] = (
                        int(tr["total_cnt"] or 0),
                        int(tr["done_cnt"] or 0),
                        int(tr["err_cnt"] or 0),
                    )

            folders_dict: Dict[str, Dict[str, Any]] = {}
            for it in items:
                of = str(it.get("output_file") or "")
                bid = str(it.get("batch_id") or "")
                b_obj = batches_by_id.get(bid)
                f_key, f_title, f_type = _resolve_batch_display_title_and_type(conn, bid, b_obj, sample_file=of)

                grp = folders_dict.get(f_key)
                if grp is None:
                    out_dir_guess = str((b_obj or {}).get("output_dir") or "")
                    if not out_dir_guess and of:
                        out_dir_guess = str(Path(of).parent)
                    grp = {
                        "folder_id": f_key,
                        "folder_key": f_key,
                        "title": f_title,
                        "folder_type": f_type,
                        "batch_ids": [],
                        "primary_batch_id": bid,
                        "ratio": str((b_obj or {}).get("ratio") or "9:16"),
                        "folder_path": out_dir_guess,
                        "output_dir": out_dir_guess,
                        "created_at": str(it.get("created_at") or ""),
                        "merged_item": None,
                        "scene_items": [],
                        "all_item_ids": [],
                        "total_tasks": 0,
                        "done_tasks": 0,
                        "error_tasks": 0,
                    }
                    folders_dict[f_key] = grp

                if bid and bid not in grp["batch_ids"]:
                    grp["batch_ids"].append(bid)
                    tp = task_progress_by_batch.get(bid)
                    if tp:
                        grp["total_tasks"] += tp[0]
                        grp["done_tasks"] += tp[1]
                        grp["error_tasks"] += tp[2]

                if str(it.get("created_at") or "") > grp["created_at"]:
                    grp["created_at"] = str(it.get("created_at") or "")

                bname = os.path.basename(of)
                is_master_merged = (
                    int(it.get("seq") or 0) in (0, 999)
                    or str(it.get("id") or "").startswith(("lib_gmerge_", "lib_aff_", "lib_am_", "lib_vs_"))
                    or bname.startswith(("00_VIDEO_GHEP_", "01_Video_Hoan_Chinh", "PHIM_HOAN_CHINH_", "VIDEO_HOAN_CHINH_"))
                )
                item_public = {
                    "id": it["id"],
                    "task_id": it["task_id"],
                    "batch_id": bid,
                    "seq": int(it.get("seq") or 0),
                    "kind": it["kind"],
                    "prompt": it.get("prompt") or "",
                    "output_file": of,
                    "filename": bname,
                    "exists": bool(of and os.path.isfile(of)),
                    "created_at": it.get("created_at") or "",
                    "is_merged_master": is_master_merged,
                }
                grp["all_item_ids"].append(it["id"])
                if is_master_merged and grp["merged_item"] is None and item_public["exists"]:
                    grp["merged_item"] = item_public
                else:
                    grp["scene_items"].append(item_public)
        finally:
            conn.close()

    out_folders = list(folders_dict.values())
    for g in out_folders:
        # Sắp xếp các cảnh con theo đúng thứ tự Cảnh 1 -> Cảnh N (seq ASC)
        g["scene_items"].sort(key=lambda x: (x["seq"] if x["seq"] > 0 else 999999, x["created_at"]))
        if g["merged_item"] is None and g["primary_batch_id"] in merged_map:
            m_info = merged_map[g["primary_batch_id"]]
            mf = str(m_info.get("merged_file") or "")
            if mf and os.path.isfile(mf):
                auto_lib_id = f"lib_gmerge_{g['primary_batch_id'][:16]}"
                try:
                    with database._db_lock:
                        c2 = database.get_conn()
                        try:
                            ex = c2.execute("SELECT id FROM library_items WHERE id = ?", (auto_lib_id,)).fetchone()
                            if not ex:
                                c2.execute(
                                    "INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived) VALUES (?, ?, ?, 0, 'video', ?, ?, ?, 0)",
                                    (
                                        auto_lib_id,
                                        f"merged_{g['primary_batch_id'][:12]}",
                                        g["primary_batch_id"],
                                        f"🎬 [VIDEO GHÉP HOÀN CHỈNH · {m_info.get('scene_count', 0)} cảnh] {m_info.get('title', '')}",
                                        mf,
                                        m_info.get("merged_at") or g["created_at"] or database.now_iso(),
                                    ),
                                )
                                c2.commit()
                        finally:
                            c2.close()
                except Exception:
                    pass
                g["merged_item"] = {
                    "id": auto_lib_id,
                    "batch_id": g["primary_batch_id"],
                    "seq": 0,
                    "kind": "video",
                    "prompt": f"🎬 [VIDEO GHÉP HOÀN CHỈNH · {m_info.get('scene_count', 0)} cảnh]",
                    "output_file": mf,
                    "filename": os.path.basename(mf),
                    "exists": True,
                    "created_at": m_info.get("merged_at") or g["created_at"],
                    "is_merged_master": True,
                }
        g["scene_count"] = len(g["scene_items"])
        g["total_count"] = len(g["scene_items"]) + (1 if g["merged_item"] else 0)
        cover_item = g["merged_item"] or (g["scene_items"][0] if g["scene_items"] else None)
        g["cover_item_id"] = cover_item["id"] if cover_item else ""

    out_folders.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out_folders


def install_batch_guardian(app: Any) -> None:
    global _watcher_started
    from fastapi import HTTPException, Request
    from backend import database, muse_worker

    qm = muse_worker.queue_manager

    # 1. Hook thực thi Task: Báo cho hhd_pro_upgrades nhường Bước C cho Batch Guardian để đếm chuẩn 3 lần Retry -> AI Viết Lại Đồng Nhất!
    if not getattr(qm, "_hhd_batch_guardian_active", False):
        prev_exec = qm._execute_task

        async def guardian_wrapped_execute_task(task: Dict[str, Any], account: Dict[str, Any]) -> None:
            await prev_exec(task, account)
            tid = str(task.get("id") or "")
            aid = str(account.get("id") or "")
            aname = str(account.get("name") or aid)
            if tid and not qm._stop_event.is_set():
                await asyncio.to_thread(_attempt_two_stage_task_recovery, tid, aid, aname)

        qm._execute_task = guardian_wrapped_execute_task
        setattr(qm, "_hhd_batch_guardian_active", True)

    # 2. Hook POST /api/batches để gán Tên Dự Án & tạo Thư mục riêng cho mỗi dự án ở tab Tạo video!
    for route in app.router.routes:
        r_path = getattr(route, "path", "")
        r_methods = getattr(route, "methods", set()) or set()
        if "POST" in r_methods and r_path in ("/api/batches", "/api/video-sets"):
            orig_ep = getattr(route, "endpoint", None)
            if orig_ep is None or getattr(orig_ep, "_hhd_guardian_batch_wrapped", False):
                continue

            def _make_batch_wrap(_orig, _path):
                async def _wrapped(*args, **kwargs):
                    req_obj: Optional[Request] = None
                    for v in list(args) + list(kwargs.values()):
                        if isinstance(v, Request):
                            req_obj = v
                            break

                    proj_name_hdr = ""
                    auto_merge_hdr = ""
                    if req_obj is not None:
                        raw_hdr = req_obj.headers.get("x-hhd-project-name") or ""
                        if raw_hdr:
                            try:
                                proj_name_hdr = urllib.parse.unquote(raw_hdr).strip()[:95]
                            except Exception:
                                proj_name_hdr = raw_hdr.strip()[:95]
                        auto_merge_hdr = (req_obj.headers.get("x-hhd-auto-merge") or "").strip()

                    existing_bids: Set[str] = set()
                    try:
                        with database._db_lock:
                            c0 = database.get_conn()
                            try:
                                existing_bids = {str(r[0]) for r in c0.execute("SELECT id FROM batches").fetchall()}
                            finally:
                                c0.close()
                    except Exception:
                        pass

                    if inspect.iscoroutinefunction(_orig):
                        res = await _orig(*args, **kwargs)
                    else:
                        res = _orig(*args, **kwargs)

                    try:
                        new_bids: List[Tuple[str, str, str, str]] = []
                        with database._db_lock:
                            conn = database.get_conn()
                            try:
                                rows_after = conn.execute("SELECT id, kind, set_name, output_dir FROM batches").fetchall()
                                for r_b in rows_after:
                                    b_id = str(r_b[0])
                                    if b_id not in existing_bids:
                                        new_bids.append((b_id, str(r_b[1] or "video"), str(r_b[2] or ""), str(r_b[3] or "")))

                                for b_id, b_kind, b_sname, b_odir in new_bids:
                                    final_sname = b_sname.strip() or proj_name_hdr
                                    if not final_sname and b_kind == "video":
                                        final_sname = f"Dự án Video {datetime.now().strftime('%d-%m %H:%M')}"

                                    final_odir = b_odir
                                    if final_sname and b_odir:
                                        cur_p = Path(b_odir)
                                        # Nếu thư mục mặc định chỉ là batch_<id> -> đổi sang thư mục riêng mang tên Dự án!
                                        if cur_p.name == f"batch_{b_id}" or cur_p.name == b_id:
                                            named_dir = cur_p.parent / f"{_safe_folder_slug(final_sname)}_{b_id[:6]}"
                                            try:
                                                if cur_p.is_dir() and not any(cur_p.iterdir()):
                                                    cur_p.rmdir()
                                                named_dir.mkdir(parents=True, exist_ok=True)
                                                final_odir = str(named_dir)
                                            except Exception:
                                                pass

                                    if final_sname != b_sname or final_odir != b_odir:
                                        conn.execute(
                                            "UPDATE batches SET set_name = ?, output_dir = ? WHERE id = ?",
                                            (final_sname, final_odir, b_id),
                                        )
                                conn.commit()
                            finally:
                                conn.close()

                        if new_bids and auto_merge_hdr in ("0", "1"):
                            with _guardian_lock:
                                st = _load_guardian_store()
                                for b_id, _, _, _ in new_bids:
                                    st.setdefault("batch_auto_merge", {})[b_id] = (auto_merge_hdr == "1")
                                _save_guardian_store(st)
                    except Exception:
                        pass

                    return res

                _wrapped._hhd_guardian_batch_wrapped = True
                _wrapped.__signature__ = inspect.signature(_orig)
                return _wrapped

            w_ep = _make_batch_wrap(orig_ep, r_path)
            route.endpoint = w_ep
            if hasattr(route, "dependant") and hasattr(route.dependant, "call"):
                route.dependant.call = w_ep

    # 3. Đăng ký các API điều khiển Batch Guardian & Thư mục Thư viện
    @app.get("/api/library/{item_id}/download")
    async def api_library_download_alias(item_id: str):
        from fastapi.responses import FileResponse
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute(
                    "SELECT output_file, kind FROM library_items WHERE id = ? AND archived = 0",
                    (item_id,),
                ).fetchone()
            finally:
                conn.close()
        if not row or not row[0] or not os.path.isfile(str(row[0])):
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp thành phẩm trên ổ cứng.")
        fp = Path(str(row[0]))
        mt = "image/png" if str(row[1] or "") == "image" else "video/mp4"
        return FileResponse(str(fp), filename=fp.name, media_type=mt)

    @app.get("/api/hhd/guardian/config")
    async def api_get_guardian_config():
        return {"ok": True, "config": get_guardian_config()}

    @app.post("/api/hhd/guardian/config")
    async def api_save_guardian_config(req: Request):
        body = await req.json()
        saved = save_guardian_config(body if isinstance(body, dict) else {})
        return {"ok": True, "config": saved}

    @app.get("/api/hhd/guardian/library-folders")
    async def api_get_library_folders(kind: str = "video"):
        folders = await asyncio.to_thread(build_library_project_folders, kind)
        return {"ok": True, "kind": kind, "folders": folders, "config": get_guardian_config()}

    @app.post("/api/hhd/guardian/merge-folder")
    async def api_merge_folder_now(req: Request):
        body = await req.json()
        batch_ids = body.get("batch_ids") or []
        primary_bid = str(body.get("batch_id") or body.get("primary_batch_id") or (batch_ids[0] if batch_ids else "")).strip()
        if not primary_bid:
            raise HTTPException(status_code=400, detail="Không xác định được mã Dự án / Set cần ghép.")

        # Nếu thư mục gồm nhiều sub-batch (VD VoiceSlide hoặc Single Chat nhiều đợt), gom chung tất cả file MP4 cảnh theo thứ tự
        if isinstance(batch_ids, list) and len(batch_ids) > 1:
            def _merge_multi() -> Dict[str, Any]:
                clips: List[str] = []
                ratio = "9:16"
                out_dir_str = ""
                disp_title = str(body.get("title") or "Du_An_Tong_Hop")
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        ph = ",".join("?" for _ in batch_ids)
                        b0 = conn.execute(f"SELECT ratio, output_dir FROM batches WHERE id IN ({ph}) LIMIT 1", tuple(batch_ids)).fetchone()
                        if b0:
                            ratio = str(b0[0] or "9:16")
                            out_dir_str = str(b0[1] or "")
                        rows = conn.execute(
                            f"SELECT output_file FROM tasks WHERE batch_id IN ({ph}) AND archived = 0 AND status = 'done' ORDER BY seq ASC",
                            tuple(batch_ids),
                        ).fetchall()
                        for r in rows:
                            of = str(r[0] or "")
                            if of and os.path.isfile(of) and os.path.getsize(of) >= 4096 and not os.path.basename(of).startswith(("00_VIDEO_GHEP_", "01_Video_Hoan_Chinh", "PHIM_HOAN_CHINH_")):
                                clips.append(of)
                        if len(clips) < 2:
                            lrows = conn.execute(
                                f"SELECT seq, output_file FROM library_items WHERE batch_id IN ({ph}) AND archived = 0 AND kind = 'video' ORDER BY CASE WHEN seq > 0 THEN seq ELSE 999999 END ASC, created_at ASC",
                                tuple(batch_ids),
                            ).fetchall()
                            for lr in lrows:
                                of = str(lr[1] or "")
                                if int(lr[0] or 0) != 0 and of and of not in clips and os.path.isfile(of) and os.path.getsize(of) >= 4096 and not os.path.basename(of).startswith(("00_VIDEO_GHEP_", "01_Video_Hoan_Chinh", "PHIM_HOAN_CHINH_")):
                                    clips.append(of)
                    finally:
                        conn.close()
                if len(clips) < 2:
                    raise ValueError("Cần ít nhất 2 cảnh video đã hoàn tất trong thư mục dự án này để ghép nối!")
                out_dir = Path(out_dir_str) if out_dir_str else Path(clips[0]).parent
                safe_n = _safe_folder_slug(disp_title, "Phim_Ghep")
                out_mp4 = out_dir / f"00_VIDEO_GHEP_{safe_n}.mp4"
                with _merge_exec_lock:
                    ok = merge_project_videos_ffmpeg(clips, out_mp4, ratio=ratio)
                if not ok:
                    raise RuntimeError("FFmpeg không thể ghép các cảnh của dự án này.")
                dur = round(_probe_duration(str(out_mp4)), 2)
                lib_id = f"lib_gmerge_{primary_bid[:16]}"
                now_iso = database.now_iso()
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        conn.execute("DELETE FROM library_items WHERE id = ?", (lib_id,))
                        conn.execute(
                            "INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived) VALUES (?, ?, ?, 0, 'video', ?, ?, ?, 0)",
                            (lib_id, f"merged_{primary_bid[:12]}", primary_bid, f"🎬 [VIDEO GHÉP HOÀN CHỈNH · {len(clips)} cảnh · {round(dur)}s] {disp_title}", str(out_mp4), now_iso),
                        )
                        conn.commit()
                    finally:
                        conn.close()
                return {"ok": True, "merged_file": str(out_mp4), "scene_count": len(clips), "duration": dur}

            try:
                return await asyncio.to_thread(_merge_multi)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            res = await asyncio.to_thread(merge_batch_now, primary_bid, True)
            if not res:
                raise HTTPException(status_code=400, detail="Chưa đủ cảnh hoàn tất để ghép nối.")
            return {"ok": True, **res}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/hhd/guardian/rescue-errors")
    async def api_rescue_all_error_tasks(req: Request):
        """
        Kích hoạt cứu ngay lập tức các cảnh đang nằm ở trạng thái Lỗi / Cần kiểm tra (VD 6 cảnh bị dừng giữa chừng):
        Đặt lại bộ đếm 3x Retry + AI Viết Lại Đồng Nhất, xóa luồng chat lỗi cũ và bật QueueManager chạy cho tới khi hoàn thành + tự ghép phim!
        """
        body = await req.json()
        batch_id_filter = str(body.get("batch_id") or "").strip()
        kind_filter = str(body.get("kind") or "video").strip().lower()

        rescued_ids: List[str] = []
        now_iso = database.now_iso()
        with database._db_lock:
            conn = database.get_conn()
            try:
                if batch_id_filter:
                    rows = conn.execute(
                        "SELECT t.id, t.batch_id FROM tasks t WHERE t.archived = 0 AND t.batch_id = ? AND t.status IN ('failed', 'needs_review')",
                        (batch_id_filter,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT t.id, t.batch_id FROM tasks t
                        JOIN batches b ON b.id = t.batch_id
                        WHERE t.archived = 0 AND b.kind = ? AND t.status IN ('failed', 'needs_review')
                        """,
                        (kind_filter,),
                    ).fetchall()

                film_bids = {str(r[0]) for r in conn.execute("SELECT batch_id FROM film_batch_projects").fetchall()}
                for r in (rows or []):
                    tid, bid = str(r[0]), str(r[1] or "")
                    rescued_ids.append(tid)
                    if bid in film_bids:
                        conn.execute(
                            "UPDATE tasks SET status = 'queued', phase = 'queued', account_id = NULL, sent_prompt = NULL, error = '', updated_at = ? WHERE id = ?",
                            (now_iso, tid),
                        )
                    else:
                        conn.execute(
                            "UPDATE tasks SET status = 'queued', phase = 'queued', account_id = NULL, thread_url = NULL, sent_prompt = NULL, error = '', updated_at = ? WHERE id = ?",
                            (now_iso, tid),
                        )
                    conn.execute("DELETE FROM task_segments WHERE task_id = ? AND status != 'done'", (tid,))
                conn.commit()
            finally:
                conn.close()

        if rescued_ids:
            with _guardian_lock:
                store = _load_guardian_store()
                for tid in rescued_ids:
                    store.get("task_states", {}).pop(tid, None)
                _save_guardian_store(store)

            database.log_event(
                f"🛡 [Tự Cứu Cảnh Lỗi] Đã nạp lại {len(rescued_ids)} cảnh lỗi vào chu trình (Tự Render 3 lần → AI Sửa Đồng Nhất → Tự Ghép Hoàn Chỉnh)!",
                "info",
            )
            qm.retry_only = False
            qm._target_batch_ids = None
            qm._target_project_id = None
            if not qm.running:
                try:
                    qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                except Exception:
                    pass
            else:
                qm.scope = "all"

        return {"ok": True, "rescued_count": len(rescued_ids)}

    @app.post("/api/hhd/guardian/open-folder")
    async def api_guardian_open_folder(req: Request):
        body = await req.json()
        raw_p = str(body.get("path") or "").strip()
        if not raw_p:
            raise HTTPException(status_code=400, detail="Không có đường dẫn thư mục.")
        p = Path(raw_p).expanduser().resolve()
        allowed_roots = [Path(DATA_DIR).resolve(), Path(APP_DIR).resolve()]
        try:
            d_dir = getattr(database, "DATA_DIR", None)
            if d_dir:
                allowed_roots.append(Path(d_dir).resolve())
            out_r = getattr(database, "OUTPUTS_DIR", None)
            if out_r:
                allowed_roots.append(Path(out_r).resolve())
            with database._db_lock:
                conn = database.get_conn()
                try:
                    for (od,) in conn.execute("SELECT DISTINCT output_dir FROM batches WHERE output_dir IS NOT NULL AND output_dir != ''").fetchall():
                        try:
                            allowed_roots.append(Path(str(od)).resolve())
                        except Exception:
                            pass
                    for (of,) in conn.execute("SELECT DISTINCT output_file FROM library_items WHERE output_file IS NOT NULL AND output_file != ''").fetchall():
                        try:
                            allowed_roots.append(Path(str(of)).resolve().parent)
                        except Exception:
                            pass
                finally:
                    conn.close()
        except Exception:
            pass
        if not any(p == rt or rt in p.parents for rt in allowed_roots):
            raise HTTPException(status_code=403, detail="Đường dẫn nằm ngoài kho lưu trữ của ứng dụng.")
        if p.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{p}"])
        elif p.is_dir():
            subprocess.Popen(["explorer.exe", str(p)])
        else:
            parent_p = p.parent
            if parent_p.is_dir():
                subprocess.Popen(["explorer.exe", str(parent_p)])
            else:
                raise HTTPException(status_code=404, detail="Thư mục chưa tồn tại trên ổ đĩa.")
        return {"ok": True}

    def _archive_library_items(ids: List[str], batch_ids: Optional[List[str]] = None, kind: str = "") -> int:
        clean_ids = [str(x).strip() for x in (ids or []) if str(x).strip()]
        clean_bids = [str(x).strip() for x in (batch_ids or []) if str(x).strip() and str(x).strip() != "__unassigned__"]
        deleted_cnt = 0
        with database._db_lock:
            conn = database.get_conn()
            try:
                if clean_ids:
                    ph = ",".join("?" for _ in clean_ids)
                    cur = conn.execute(
                        f"UPDATE library_items SET archived = 1 WHERE id IN ({ph}) AND archived = 0",
                        tuple(clean_ids),
                    )
                    deleted_cnt += int(cur.rowcount or 0)
                if clean_bids:
                    ph_b = ",".join("?" for _ in clean_bids)
                    if kind in ("video", "image"):
                        cur_b = conn.execute(
                            f"UPDATE library_items SET archived = 1 WHERE batch_id IN ({ph_b}) AND kind = ? AND archived = 0",
                            (*clean_bids, kind),
                        )
                    else:
                        cur_b = conn.execute(
                            f"UPDATE library_items SET archived = 1 WHERE batch_id IN ({ph_b}) AND archived = 0",
                            tuple(clean_bids),
                        )
                    deleted_cnt += int(cur_b.rowcount or 0)
                conn.commit()
            finally:
                conn.close()

        if clean_bids:
            with _guardian_lock:
                store = _load_guardian_store()
                merged_map = store.get("merged_batches") or {}
                changed = False
                for bid in clean_bids:
                    if bid in merged_map:
                        merged_map.pop(bid, None)
                        changed = True
                if changed:
                    _save_guardian_store(store)
        return deleted_cnt

    @app.post("/api/hhd/guardian/delete-folder")
    async def api_guardian_delete_folder(req: Request):
        body = await req.json()
        ids = body.get("ids") if isinstance(body.get("ids"), list) else []
        batch_ids = body.get("batch_ids") if isinstance(body.get("batch_ids"), list) else []
        kind = str(body.get("kind") or "").strip().lower()
        if not ids and not batch_ids:
            raise HTTPException(status_code=400, detail="Không có mục nào để xóa khỏi Thư viện.")
        deleted = await asyncio.to_thread(_archive_library_items, ids, batch_ids, kind)
        return {"ok": True, "deleted": deleted}

    # Route tương thích ngược cho /api/library/delete và /api/library/{item_id}/download
    existing_paths = {getattr(r, "path", "") for r in app.router.routes}
    if "/api/library/delete" not in existing_paths:
        @app.post("/api/library/delete")
        async def api_library_delete_compat(req: Request):
            body = await req.json()
            ids = body.get("ids") if isinstance(body.get("ids"), list) else []
            deleted = await asyncio.to_thread(_archive_library_items, ids, None, "")
            return {"ok": True, "deleted": deleted}

    if "/api/library/{item_id}/download" not in existing_paths:
        @app.get("/api/library/{item_id}/download")
        async def api_library_download_compat(item_id: str):
            from fastapi.responses import FileResponse
            with database._db_lock:
                conn = database.get_conn()
                try:
                    row = conn.execute(
                        "SELECT output_file FROM library_items WHERE id = ? AND archived = 0",
                        (str(item_id or "").strip(),),
                    ).fetchone()
                finally:
                    conn.close()
            if not row or not row[0] or not os.path.isfile(str(row[0])):
                raise HTTPException(status_code=404, detail="Không tìm thấy tệp thành phẩm.")
            fpath = Path(str(row[0])).resolve()
            return FileResponse(str(fpath), filename=fpath.name)

    if not _watcher_started:
        _watcher_started = True
        threading.Thread(target=_guardian_background_loop, daemon=True, name="hhd_batch_guardian").start()
