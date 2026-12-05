# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Xưởng Ca Sĩ AI Lip-Sync Offline GPU (RTX CUDA · Wav2Lip-GAN + GFPGAN v1.4 + MDX Kim_Vocal_2)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Tính năng cốt lõi:
  1. Úp 1 tấm Ảnh Ca Sĩ (hoặc chọn từ Ngân hàng Diễn viên) + 1 Bài nhạc MP3/WAV/M4A -> Xuất thẳng MV Ca Sĩ Hát Khớp Miệng 100% từng chữ trên GPU NVIDIA Offline miễn phí!
  2. Hỗ trợ 3 chế độ sản xuất:
     - `offline_photo`: Ảnh Tĩnh -> Tự tạo nhịp thở, chớp mắt tự nhiên, lia máy sân khấu + Tách Vocal MDX-Net + Wav2Lip-GAN + GFPGAN Full HD (Không tốn nick Muse!).
     - `muse_i2v_hybrid`: Điện Ảnh Kép -> Tự đẩy Ảnh lên Meta Muse quay Video Sân Khấu chuyển động thật 10s (I2V) -> Đưa xuống GPU RTX nhép môi khớp từng chữ suốt bài hát!
     - `custom_video`: Lấy Video MP4 có sẵn bất kỳ + Nhạc MP3 -> Thay khẩu hình hát khớp miệng Full HD.
  3. Tích hợp Cổng Ngắt Nhạc Dạo (Vocal Activity Gate): Tự động ngậm miệng tự nhiên ở đoạn Intro, Giang tấu, Solo nhạc cụ & Kết bài không lời.
  4. Tích hợp đốt Lời Bài Hát Karaoke (.ASS / .SRT) + Màu Hậu Kỳ Phim Trường FFmpeg LUT + Âm thanh Stereo AAC 320kbps.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import FastAPI, File, HTTPException, Request, UploadFile

from . import APP_DIR, DATA_DIR, OUTPUTS_DIR
from .film_studio import build_ffmpeg_studio_grade_filter, load_enriched_style_templates
from .subtitle_studio import (
    SUBTITLE_PRESETS,
    normalize_subtitle_style,
    write_ass_subtitles,
)

FONTS_DIR: Path = APP_DIR / "static" / "fonts"

LIPSYNC_ENV_DIR: Path = DATA_DIR / "gpu_lipsync_env"
LIPSYNC_MODELS_DIR: Path = DATA_DIR / "lipsync_models"
LIPSYNC_UPLOADS_DIR: Path = DATA_DIR / "postprod_uploads" / "lipsync"
LIPSYNC_OUT_ROOT: Path = OUTPUTS_DIR / "CaSi_LipSync_HHD"
LIPSYNC_JOBS_FILE: Path = DATA_DIR / "lipsync_jobs.json"
WORKER_SCRIPT_PATH: Path = Path(__file__).resolve().parent / "lipsync_gpu_worker.py"
FFMPEG_BIN_DIR: Path = APP_DIR / "ffmpeg" / "bin"

for _d in (LIPSYNC_MODELS_DIR, LIPSYNC_UPLOADS_DIR, LIPSYNC_OUT_ROOT):
    _d.mkdir(parents=True, exist_ok=True)

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_ls_lock = threading.RLock()
_active_job_ids: set[str] = set()
_install_lock = threading.Lock()
_install_state: Dict[str, Any] = {
    "running": False,
    "pct": 0.0,
    "label": "",
    "error": "",
}
_gpu_run_semaphore = threading.Semaphore(1)

MODEL_MANIFEST: List[Dict[str, Any]] = [
    {
        "filename": "face_detection_yunet_2023mar.onnx",
        "label": "YuNet Face & 5-Landmark Detector",
        "min_bytes": 100_000,
        "urls": [
            "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
        ],
    },
    {
        "filename": "wav2lip_gan.onnx",
        "label": "Wav2Lip-GAN Phoneme Lip-Sync",
        "min_bytes": 80_000_000,
        "urls": [
            "https://huggingface.co/crj/dl-ws/resolve/main/wav2lip_gan.onnx",
        ],
    },
    {
        "filename": "GFPGANv1.4.onnx",
        "label": "GFPGAN v1.4 512x512 HD Face Restorer",
        "min_bytes": 200_000_000,
        "urls": [
            "https://huggingface.co/Neus/GFPGANv1.4/resolve/main/GFPGANv1.4.onnx",
        ],
    },
    {
        "filename": "Kim_Vocal_2.onnx",
        "label": "UVR MDX-Net Kim_Vocal_2 (Tách giọng ca sĩ)",
        "min_bytes": 40_000_000,
        "urls": [
            "https://huggingface.co/seanghay/uvr_models/resolve/main/Kim_Vocal_2.onnx",
            "https://huggingface.co/Derur/UVR-models/resolve/main/Kim_Vocal_2.onnx",
        ],
    },
]


def _get_bin(name: str) -> str:
    cand = FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.is_file():
        return str(cand)
    cand2 = APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.is_file():
        return str(cand2)
    return name


def _safe_slug(text: str, default: str = "CaSi_MV_K94") -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:65] if s else default


def _probe_duration(file_path: str) -> float:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                file_path,
            ],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=20,
        ).decode("utf-8", errors="ignore").strip()
        return max(0.0, float(out))
    except Exception:
        return 0.0


def get_worker_python() -> Optional[Path]:
    cand = LIPSYNC_ENV_DIR / "Scripts" / "python.exe"
    return cand if cand.is_file() else None


def detect_gpu_and_engine_status() -> Dict[str, Any]:
    gpu_name = ""
    vram_mb = 0
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
            timeout=5,
        ).decode("utf-8", errors="ignore").strip().splitlines()
        if out:
            parts = [x.strip() for x in out[0].split(",")]
            gpu_name = parts[0]
            if len(parts) > 1 and parts[1].isdigit():
                vram_mb = int(parts[1])
    except Exception:
        pass

    worker_py = get_worker_python()
    venv_ready = worker_py is not None
    models_status = []
    missing_models = []
    for m in MODEL_MANIFEST:
        fp = LIPSYNC_MODELS_DIR / m["filename"]
        ok_m = fp.is_file() and fp.stat().st_size >= m["min_bytes"]
        models_status.append({
            "filename": m["filename"],
            "label": m["label"],
            "ready": ok_m,
            "size_mb": round(fp.stat().st_size / 1048576.0, 1) if fp.is_file() else 0.0,
        })
        if not ok_m:
            missing_models.append(m["filename"])

    core_ready = venv_ready and all(
        (LIPSYNC_MODELS_DIR / fn).is_file()
        for fn in ("face_detection_yunet_2023mar.onnx", "wav2lip_gan.onnx")
    )
    full_ready = venv_ready and len(missing_models) == 0
    return {
        "ok": True,
        "gpu_detected": bool(gpu_name),
        "gpu_name": gpu_name or "Chưa phát hiện GPU NVIDIA (Chạy CPU dự phòng)",
        "vram_gb": round(vram_mb / 1024.0, 1) if vram_mb else 0.0,
        "venv_ready": venv_ready,
        "core_ready": core_ready,
        "full_ready": full_ready,
        "models": models_status,
        "missing_models": missing_models,
        "install_state": dict(_install_state),
        "env_dir": str(LIPSYNC_ENV_DIR),
        "models_dir": str(LIPSYNC_MODELS_DIR),
    }


def _read_jobs() -> List[Dict[str, Any]]:
    with _ls_lock:
        if not LIPSYNC_JOBS_FILE.is_file():
            return []
        try:
            data = json.loads(LIPSYNC_JOBS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _write_jobs(items: List[Dict[str, Any]]) -> None:
    with _ls_lock:
        LIPSYNC_JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = LIPSYNC_JOBS_FILE.with_name(f"lipsync_jobs.{uuid.uuid4().hex[:6]}.tmp")
        payload = json.dumps(items[:60], ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.replace(tmp, LIPSYNC_JOBS_FILE)
        except OSError:
            LIPSYNC_JOBS_FILE.write_text(payload, encoding="utf-8")
            tmp.unlink(missing_ok=True)


def _update_job(job_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _ls_lock:
        jobs = _read_jobs()
        updated = None
        for j in jobs:
            if str(j.get("id") or "") == job_id:
                j.update(patch)
                j["updated_at"] = time.strftime("%d/%m/%Y %H:%M:%S")
                j["heartbeat_ts"] = round(time.time(), 2)
                updated = dict(j)
                break
        if updated is not None:
            _write_jobs(jobs)
        return updated


# ==============================================================================
# CÀI ĐẶT / KHÔI PHỤC TỰ ĐỘNG GÓI GPU OFFLINE 1-CLICK (CHO MÁY MỚI)
# ==============================================================================

def _run_install_engine_bg() -> None:
    with _install_lock:
        _install_state.update({"running": True, "pct": 2.0, "label": "Đang kiểm tra môi trường Python 3.12 & GPU...", "error": ""})
    try:
        worker_py = get_worker_python()
        if not worker_py:
            _install_state.update({"pct": 8.0, "label": "Đang khởi tạo môi trường ảo gpu_lipsync_env độc lập..."})
            uv_cand = shutil.which("uv")
            if uv_cand:
                subprocess.run([uv_cand, "venv", "--python", "3.12", "--seed", str(LIPSYNC_ENV_DIR)], check=True, creationflags=_CREATE_NO_WINDOW)
            else:
                sys_py = shutil.which("python") or sys.executable
                subprocess.run([sys_py, "-m", "venv", str(LIPSYNC_ENV_DIR)], check=True, creationflags=_CREATE_NO_WINDOW)
            worker_py = get_worker_python()
            if not worker_py:
                raise RuntimeError("Không tạo được môi trường Python gpu_lipsync_env.")

        _install_state.update({"pct": 20.0, "label": "Đang cài đặt thư viện ONNXRuntime-GPU CUDA 13 & Librosa..."})
        pkgs = [
            "onnxruntime-gpu", "nvidia-cublas", "nvidia-cuda-runtime", "nvidia-cuda-nvrtc",
            "nvidia-cufft", "nvidia-curand", "nvidia-cudnn-cu13",
            "opencv-python-headless", "numpy", "scipy", "librosa", "soundfile",
        ]
        uv_cand = shutil.which("uv")
        if uv_cand:
            subprocess.run([uv_cand, "pip", "install", "--python", str(worker_py), *pkgs], check=True, creationflags=_CREATE_NO_WINDOW)
        else:
            pip_exe = LIPSYNC_ENV_DIR / "Scripts" / "pip.exe"
            subprocess.run([str(pip_exe), "install", *pkgs], check=True, creationflags=_CREATE_NO_WINDOW)

        pip_exe = LIPSYNC_ENV_DIR / "Scripts" / "pip.exe"
        if pip_exe.is_file():
            frz = subprocess.check_output([str(pip_exe), "freeze"], creationflags=_CREATE_NO_WINDOW).decode("utf-8", errors="ignore")
            (LIPSYNC_ENV_DIR / "requirements.txt").write_text(frz, encoding="utf-8")

        n_m = len(MODEL_MANIFEST)
        for idx, m in enumerate(MODEL_MANIFEST):
            dest = LIPSYNC_MODELS_DIR / m["filename"]
            if dest.is_file() and dest.stat().st_size >= m["min_bytes"]:
                continue
            pct_base = 45.0 + (idx / n_m) * 50.0
            _install_state.update({"pct": round(pct_base, 1), "label": f"Đang tải Model Offline ({idx + 1}/{n_m}): {m['label']}..."})
            part = dest.with_suffix(".onnx.part")
            ok_dl = False
            for u in m["urls"]:
                curl_exe = shutil.which("curl.exe") or "curl"
                p_dl = subprocess.run([curl_exe, "-L", "--fail", "--retry", "2", "-o", str(part), u], creationflags=_CREATE_NO_WINDOW)
                if p_dl.returncode == 0 and part.is_file() and part.stat().st_size >= m["min_bytes"]:
                    os.replace(part, dest)
                    ok_dl = True
                    break
            if not ok_dl:
                raise RuntimeError(f"Không tải được model {m['filename']}. Vui lòng kiểm tra kết nối mạng.")

        _install_state.update({"running": False, "pct": 100.0, "label": "✅ Đã cài đặt hoàn tất trọn bộ GPU Lip-Sync Offline!", "error": ""})
    except Exception as exc:
        _install_state.update({"running": False, "error": str(exc), "label": f"⚠ Lỗi cài đặt: {exc}"})


# ==============================================================================
# CHẠY WORKER GPU LIP-SYNC TRỰC TIẾP (DÙNG CHUNG CHO STUDIO & VOICE -> VIDEO)
# ==============================================================================

def invoke_gpu_lipsync_worker_blocking(
    source_media: str,
    audio_path: str,
    output_mp4: str,
    work_dir: Path,
    *,
    is_static_image: bool = False,
    ratio: str = "9:16",
    fps: float = 25.0,
    separate_vocals: bool = True,
    enable_vocal_gate: bool = True,
    enable_hd_restore: bool = True,
    preserve_source_res: bool = False,
    ass_subtitle_path: str = "",
    studio_grade_vf: str = "",
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    worker_py = get_worker_python()
    if not worker_py:
        raise RuntimeError(
            "Chưa cài đặt môi trường GPU Lip-Sync Offline (`gpu_lipsync_env`). Hãy mở tab '🎤 Ca Sĩ AI Lip-Sync' bấm Cài đặt 1-Click!"
        )
    work_dir.mkdir(parents=True, exist_ok=True)
    job_spec_file = work_dir / f"job_spec_{uuid.uuid4().hex[:6]}.json"
    spec_payload = {
        "ffmpeg_bin": _get_bin("ffmpeg"),
        "models_dir": str(LIPSYNC_MODELS_DIR),
        "work_dir": str(work_dir),
        "source_media": str(source_media),
        "audio_path": str(audio_path),
        "output_mp4": str(output_mp4),
        "is_static_image": bool(is_static_image),
        "ratio": ratio,
        "fps": fps,
        "separate_vocals": separate_vocals,
        "enable_vocal_gate": enable_vocal_gate,
        "enable_hd_restore": enable_hd_restore,
        "preserve_source_res": preserve_source_res,
        "prefer_gpu": True,
        "ass_subtitle_path": ass_subtitle_path,
        "studio_grade_vf": studio_grade_vf,
        "fonts_dir": str(FONTS_DIR) if FONTS_DIR.is_dir() else "",
    }
    job_spec_file.write_text(json.dumps(spec_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with _gpu_run_semaphore:
        proc = subprocess.Popen(
            [str(worker_py), str(WORKER_SCRIPT_PATH), "--job-json", str(job_spec_file)],
            cwd=str(APP_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_CREATE_NO_WINDOW,
        )
        final_res: Optional[Dict[str, Any]] = None
        tail_lines: List[str] = []
        assert proc.stdout is not None
        for raw_ln in proc.stdout:
            ln = raw_ln.strip()
            if not ln:
                continue
            if ln.startswith("PROGRESS:"):
                try:
                    p_obj = json.loads(ln[len("PROGRESS:"):])
                    if on_progress:
                        on_progress(float(p_obj.get("pct") or 0.0), str(p_obj.get("label") or ""))
                except Exception:
                    pass
            elif ln.startswith("RESULT:"):
                try:
                    final_res = json.loads(ln[len("RESULT:"):])
                except Exception:
                    pass
            else:
                tail_lines.append(ln)
                if len(tail_lines) > 25:
                    tail_lines.pop(0)
        rc = proc.wait(timeout=3600)

    try:
        job_spec_file.unlink(missing_ok=True)
    except Exception:
        pass

    if final_res and final_res.get("ok") and os.path.isfile(output_mp4):
        return final_res
    err_detail = (final_res or {}).get("error") or (" | ".join(tail_lines[-5:]) if tail_lines else f"Exit code {rc}")
    raise RuntimeError(err_detail)


def try_lipsync_scene_clip_for_voiceslide(
    source_media_path: str,
    is_static_image: bool,
    master_audio_path: str,
    start_sec: float,
    end_sec: float,
    ratio: str,
    work_dir: Path,
    slide_idx: int,
) -> Optional[str]:
    """
    Hàm tích hợp trực tiếp cho Tab `Voice → Video & Slide`:
      - Cắt đoạn nhạc [start_sec, end_sec] của phân cảnh có lời hát.
      - Kiểm tra nhanh xem trong Ảnh/Video phân cảnh này có khuôn mặt Ca Sĩ không;
        nếu có mặt -> chạy GPU Lip-Sync + GFPGAN HD và trả về đường dẫn MP4 đã nhép môi khớp 100%!
        nếu cảnh là B-Roll bầu trời / Drone Light Show không có mặt người -> trả None để giữ nguyên cảnh đại cảnh!
    """
    if get_worker_python() is None:
        return None
    dur = max(0.8, float(end_sec) - float(start_sec))
    ls_dir = work_dir / f"_vs_lipsync_{slide_idx:03d}"
    ls_dir.mkdir(parents=True, exist_ok=True)
    slice_wav = ls_dir / "slice_audio.wav"
    out_synced = ls_dir / f"synced_singer_{slide_idx:03d}.mp4"
    ffmpeg = _get_bin("ffmpeg")
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{start_sec:.3f}", "-t", f"{dur:.3f}",
                "-i", master_audio_path,
                "-vn", "-ac", "2", "-ar", "44100",
                str(slice_wav),
            ],
            check=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=45,
        )
        invoke_gpu_lipsync_worker_blocking(
            source_media=source_media_path,
            audio_path=str(slice_wav),
            output_mp4=str(out_synced),
            work_dir=ls_dir,
            is_static_image=is_static_image,
            ratio=ratio,
            fps=30.0,
            separate_vocals=True,
            enable_vocal_gate=True,
            enable_hd_restore=True,
            preserve_source_res=False,
        )
        if out_synced.is_file() and out_synced.stat().st_size > 4096:
            return str(out_synced)
    except Exception:
        return None
    finally:
        try:
            slice_wav.unlink(missing_ok=True)
        except Exception:
            pass
    return None


# ==============================================================================
# DÂY CHUYỀN XỬ LÝ DỰ ÁN CA SĨ AI LIP-SYNC (OFFLINE PHOTO / MUSE I2V / VIDEO)
# ==============================================================================

def _build_lyrics_ass_if_provided(
    lyrics_text: str,
    total_dur: float,
    ratio: str,
    sub_preset_id: str,
    title: str,
    out_ass: Path,
) -> bool:
    import hhd_extensions
    import hhd_voice_slide

    cleaned = hhd_voice_slide._strip_song_section_headers_from_script(lyrics_text)
    if not cleaned:
        return False
    cues = hhd_extensions.parse_srt_or_vtt(cleaned)
    if not cues:
        return False
    max_end = max(float(c.get("end") or 0.0) for c in cues) or total_dur
    has_explicit_srt = "-->" in cleaned
    scale = 1.0 if (has_explicit_srt and max_end <= total_dur * 1.15) else (total_dur / max_end if max_end > 0 else 1.0)

    slides_for_ass = []
    for c in cues:
        line = hhd_voice_slide._clean_music_mv_lyric_line(str(c.get("dialogue") or c.get("text") or ""))
        if not line:
            continue
        slides_for_ass.append({
            "start": round(float(c["start"]) * scale, 2),
            "end": round(min(total_dur, float(c["end"]) * scale), 2),
            "subtitle": line,
        })
    if not slides_for_ass:
        return False
    preset_cfg = SUBTITLE_PRESETS.get(sub_preset_id) or SUBTITLE_PRESETS["tiktok_gold"]
    sub_style = normalize_subtitle_style({"preset": sub_preset_id, **preset_cfg, "show_intro_card": False})
    return write_ass_subtitles(
        slides_for_ass,
        out_ass,
        ratio=ratio,
        subtitle_style=sub_style,
        project_title=title,
        total_duration=total_dur,
    )


def _generate_muse_i2v_stage_clip_blocking(
    job_id: str,
    singer_img_path: Path,
    ratio: str,
    stage_prompt_hint: str,
    out_dir: Path,
) -> Optional[Path]:
    """Đẩy ảnh Ca Sĩ lên Meta Muse quay 1 clip sân khấu 10s (I2V) làm nền chuyển động cơ thể tự nhiên trước khi GPU nhép môi."""
    from backend import database, muse_worker, server

    muse_out_dir = out_dir / "_muse_stage"
    muse_out_dir.mkdir(parents=True, exist_ok=True)
    # Nếu trong thư mục dự án đã quay xong sẵn clip sân khấu 10s (VD: sau khi mở lại App), tái sử dụng ngay tức thì!
    existing_mp4s = sorted(
        [p for p in muse_out_dir.glob("*.mp4") if p.is_file() and p.stat().st_size > 8192],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if existing_mp4s:
        return existing_mp4s[0]

    with database._db_lock:
        conn_chk = database.get_conn()
        try:
            row_acc = conn_chk.execute("SELECT COUNT(*) FROM accounts WHERE enabled = 1").fetchone()
            enabled_acc_cnt = int(row_acc[0] or 0) if row_acc else 0
        except Exception:
            enabled_acc_cnt = 0
        finally:
            conn_chk.close()

    if enabled_acc_cnt <= 0:
        return None

    database.REFS_DIR.mkdir(parents=True, exist_ok=True)
    ext = singer_img_path.suffix.lower() if singer_img_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    ref_name = f"SINGER_{uuid.uuid4().hex[:8]}{ext}"
    ref_dest = (database.REFS_DIR / ref_name).resolve()
    shutil.copy2(singer_img_path, ref_dest)

    orient = "vertical 9:16 portrait" if ratio == "9:16" else "horizontal 16:9 widescreen"
    stage_desc = (stage_prompt_hint or "").strip() or (
        "Atmospheric live concert stage lighting with warm golden and neon bokeh spotlights, subtle drifting stage mist"
    )
    full_prompt = (
        f"Create a 10-second photorealistic music video performance clip in {orient} ({ratio}) aspect ratio. "
        "FIRST-FRAME IMAGE-TO-VIDEO ANCHOR: Use the attached starting frame image and preserve 100% of the singer's exact face, hairstyle, and outfit. "
        f"Setting & Atmosphere: {stage_desc}. "
        "Motion: The singer sways gently and naturally to music rhythm with soulful expressive eyes, natural blinking, subtle head movement, and soft hair motion, "
        "keeping lips gently relaxed/closed (NO exaggerated random talking). Smooth cinematic handheld camera breathing, zero text, zero watermark."
    )

    batch_id = f"batch_ls_{uuid.uuid4().hex[:8]}"
    task_id = f"task_{uuid.uuid4().hex[:10]}"
    now = database.now_iso()

    with database._db_lock:
        conn = database.get_conn()
        try:
            conn.execute(
                """
                INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                VALUES (?, 'video', 10, ?, 2, 15, ?, ?, 0, ?)
                """,
                (batch_id, ratio, str(muse_out_dir), now, f"[Singer-I2V] {job_id}"),
            )
            seq_no = server._next_task_seq(conn)
            conn.execute(
                """
                INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived, scene_no, start_image)
                VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, 1, ?)
                """,
                (task_id, batch_id, seq_no, full_prompt, json.dumps([ref_name]), now, now, str(ref_dest)),
            )
            conn.commit()
        finally:
            conn.close()

    qm = muse_worker.queue_manager
    if not qm.running:
        qm.start({"scope": "video", "retry_only": False, "batch_ids": [], "project_id": None})
    elif getattr(qm, "scope", "") != "video" and not (getattr(qm, "active_tasks", None)):
        qm.scope = "video"

    t_wait0 = time.time()
    while time.time() - t_wait0 < 480:
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute("SELECT status, output_file, error FROM tasks WHERE id = ?", (task_id,)).fetchone()
            finally:
                conn.close()
        if not row:
            break
        st_val, out_f, err_f = str(row[0] or ""), str(row[1] or ""), str(row[2] or "")
        if st_val == "done" and out_f and os.path.isfile(out_f) and os.path.getsize(out_f) > 8192:
            return Path(out_f)
        if st_val in ("failed", "needs_review", "cancelled"):
            raise RuntimeError(f"Muse I2V báo lỗi: {err_f or st_val}")
        elapsed_w = int(time.time() - t_wait0)
        pct_m = min(20.0, 3.0 + elapsed_w * 0.14)
        _update_job(job_id, {
            "progress_pct": round(pct_m, 1),
            "step_label": f"🎬 Bước 1/2: Meta Muse đang quay Video Sân Khấu I2V từ ảnh Ca Sĩ ({st_val} · {elapsed_w}s)...",
        })
        time.sleep(2.0)

    raise RuntimeError("Quá thời gian chờ Meta Muse quay clip sân khấu I2V.")


def _start_job_thread_if_needed(job_id: str) -> bool:
    with _ls_lock:
        if job_id in _active_job_ids:
            return False
        _active_job_ids.add(job_id)
    threading.Thread(target=_run_singer_lipsync_pipeline_bg, args=(job_id,), daemon=True).start()
    return True


def _auto_resume_unfinished_jobs() -> None:
    jobs = _read_jobs()
    for j in jobs:
        jid = str(j.get("id") or "")
        st = str(j.get("status") or "")
        if jid and st in ("starting", "generating_stage", "lipsyncing"):
            with _ls_lock:
                already = jid in _active_job_ids
            if not already:
                _start_job_thread_if_needed(jid)


def _run_singer_lipsync_pipeline_bg(job_id: str) -> None:
    try:
        jobs = _read_jobs()
        job = next((j for j in jobs if str(j.get("id") or "") == job_id), None)
        if not job:
            return
        work_dir = Path(job["job_dir"])
        work_dir.mkdir(parents=True, exist_ok=True)
        mode = str(job.get("mode") or "offline_photo")
        source_path = Path(job["source_media_path"])
        audio_path = Path(job["audio_path"])
        ratio = str(job.get("ratio") or "9:16")
        title = str(job.get("title") or "CaSi_LipSync_K94")

        effective_visual_source = source_path
        effective_is_static = bool(job.get("is_static_image", True))

        # Nếu chọn Chế độ Điện Ảnh Kép (Muse I2V + GPU Lip-Sync) từ ảnh tĩnh
        if mode == "muse_i2v_hybrid" and effective_is_static:
            _update_job(job_id, {
                "status": "generating_stage",
                "progress_pct": 3.0,
                "step_label": "🎬 Bước 1/2: Đang gửi ảnh Ca Sĩ lên Meta Muse quay Video Sân Khấu chuyển động thật (I2V)...",
            })
            try:
                stage_mp4 = _generate_muse_i2v_stage_clip_blocking(
                    job_id=job_id,
                    singer_img_path=source_path,
                    ratio=ratio,
                    stage_prompt_hint=str(job.get("stage_hint") or ""),
                    out_dir=work_dir,
                )
                if stage_mp4 is not None and stage_mp4.is_file():
                    effective_visual_source = stage_mp4
                    effective_is_static = False
                else:
                    mode = "offline_photo"
                    _update_job(job_id, {
                        "mode": "offline_photo",
                        "step_label": "⚡ Chưa bật nick Muse -> Tự động chuyển sang Diễn xuất Offline GPU RTX 100%...",
                    })
            except Exception as muse_exc:
                mode = "offline_photo"
                _update_job(job_id, {
                    "mode": "offline_photo",
                    "step_label": f"⚡ Muse I2V bận ({str(muse_exc)[:60]}) -> Tự chuyển sang Offline GPU RTX 100%...",
                })

        _update_job(job_id, {
            "status": "lipsyncing",
            "progress_pct": 21.0 if mode == "muse_i2v_hybrid" else 3.0,
            "step_label": "🎤 Đang khởi chạy GPU CUDA tách Vocal & đồng bộ khẩu hình Ca Sĩ...",
        })

        # Chuẩn bị file phụ đề Karaoke .ASS nếu có dán Lyrics/SRT
        ass_path_str = ""
        lyrics_raw = str(job.get("lyrics_text") or "").strip()
        if job.get("burn_lyrics") and lyrics_raw:
            ass_candidate = work_dir / "singer_lyrics.ass"
            if _build_lyrics_ass_if_provided(
                lyrics_text=lyrics_raw,
                total_dur=float(job.get("audio_duration") or 30.0),
                ratio=ratio,
                sub_preset_id=str(job.get("sub_preset") or "tiktok_gold"),
                title=title,
                out_ass=ass_candidate,
            ):
                ass_path_str = str(ass_candidate)

        # Bộ lọc màu Phim Trường FFmpeg LUT (nếu chọn)
        grade_vf = ""
        tpl_id = str(job.get("template_id") or "").strip()
        if tpl_id:
            tpl = next((t for t in load_enriched_style_templates() if t.get("template_id") == tpl_id), None)
            if tpl:
                grade_vf = build_ffmpeg_studio_grade_filter(tpl, ratio)

        final_mp4 = work_dir / f"{_safe_slug(title)}_{int(time.time()) % 100000}.mp4"

        def _prog_cb(pct_val: float, lbl_val: str) -> None:
            mapped_pct = (20.0 + pct_val * 0.80) if mode == "muse_i2v_hybrid" else pct_val
            _update_job(job_id, {"progress_pct": round(mapped_pct, 1), "step_label": lbl_val})

        worker_res = invoke_gpu_lipsync_worker_blocking(
            source_media=str(effective_visual_source),
            audio_path=str(audio_path),
            output_mp4=str(final_mp4),
            work_dir=work_dir / "_gpu_work",
            is_static_image=effective_is_static,
            ratio=ratio,
            fps=25.0,
            separate_vocals=bool(job.get("separate_vocals", True)),
            enable_vocal_gate=bool(job.get("enable_vocal_gate", True)),
            enable_hd_restore=bool(job.get("enable_hd_restore", True)),
            preserve_source_res=(mode == "custom_video"),
            ass_subtitle_path=ass_path_str,
            studio_grade_vf=grade_vf,
            on_progress=_prog_cb,
        )

        shutil.rmtree(work_dir / "_gpu_work", ignore_errors=True)

        # Ghi nhận vào Thư viện trung tâm của HHD Muse Studio
        try:
            from backend import database
            with database._db_lock:
                conn = database.get_conn()
                try:
                    conn.execute(
                        """
                        INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived)
                        VALUES (?, ?, ?, 1, 'video', ?, ?, ?, 0)
                        """,
                        (
                            f"lib_ls_{uuid.uuid4().hex[:8]}",
                            f"ls_{job_id}",
                            f"batch_ls_{job_id}",
                            f"[Ca Sĩ Lip-Sync GPU · {worker_res.get('duration')}s] {title}",
                            str(final_mp4),
                            database.now_iso(),
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            pass

        _update_job(job_id, {
            "status": "done",
            "progress_pct": 100.0,
            "final_video": str(final_mp4),
            "final_duration": worker_res.get("duration") or job.get("audio_duration"),
            "provider": worker_res.get("provider", "CUDAExecutionProvider"),
            "vocal_engine": worker_res.get("vocal_engine", ""),
            "elapsed_sec": worker_res.get("elapsed_sec", 0),
            "step_label": f"✅ Đã xuất xong MV Ca Sĩ Hát Khớp Miệng ({worker_res.get('duration')}s · {worker_res.get('provider', '').replace('ExecutionProvider', '')})!",
            "error": "",
        })
    except Exception as exc:
        _update_job(job_id, {
            "status": "failed",
            "error": str(exc),
            "step_label": f"⚠ Lỗi tạo MV Ca Sĩ Lip-Sync: {exc}",
        })
    finally:
        with _ls_lock:
            _active_job_ids.discard(job_id)


# ==============================================================================
# ĐĂNG KÝ FASTAPI ROUTES CHO XƯỞNG CA SĨ AI LIP-SYNC
# ==============================================================================

def register_lipsync_routes(app: FastAPI) -> None:
    if getattr(app.state, "hhd_lipsync_routes_registered", False):
        return

    @app.get("/api/hhd/lipsync/status")
    async def api_lipsync_status():
        _auto_resume_unfinished_jobs()
        st = await asyncio.to_thread(detect_gpu_and_engine_status)
        st["jobs"] = _read_jobs()
        return st

    @app.post("/api/hhd/lipsync/install")
    async def api_lipsync_install():
        if _install_state.get("running"):
            return {"ok": True, "already_running": True, "install_state": dict(_install_state)}
        threading.Thread(target=_run_install_engine_bg, daemon=True).start()
        return {"ok": True, "started": True, "install_state": dict(_install_state)}

    @app.post("/api/hhd/lipsync/upload")
    async def api_lipsync_upload(file: UploadFile = File(...)):
        orig = file.filename or "upload.bin"
        ext = os.path.splitext(orig)[1].lower()
        allowed_img = (".png", ".jpg", ".jpeg", ".webp")
        allowed_vid = (".mp4", ".mov", ".webm", ".mkv")
        allowed_aud = (".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg")
        if ext not in (*allowed_img, *allowed_vid, *allowed_aud):
            raise HTTPException(status_code=400, detail=f"Định dạng file {ext} không được hỗ trợ.")
        LIPSYNC_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        dest = LIPSYNC_UPLOADS_DIR / f"{_safe_slug(os.path.splitext(orig)[0], 'media')}_{uuid.uuid4().hex[:6]}{ext}"
        with open(dest, "wb") as fh:
            while chunk := await file.read(1024 * 1024):
                fh.write(chunk)
        kind = "image" if ext in allowed_img else ("video" if ext in allowed_vid else "audio")
        dur = round(_probe_duration(str(dest)), 2) if kind in ("audio", "video") else 0.0
        return {
            "ok": True,
            "file": {
                "path": str(dest),
                "name": orig,
                "kind": kind,
                "duration": dur,
            },
        }

    @app.post("/api/hhd/lipsync/create")
    async def api_lipsync_create(request: Request):
        import hhd_extensions

        body = await request.json()
        raw_visual = str(body.get("source_media_path") or "").strip()
        raw_audio = str(body.get("audio_path") or "").strip()
        if not raw_visual:
            raise HTTPException(status_code=400, detail="Vui lòng tải lên Ảnh Ca Sĩ (hoặc chọn Nhân vật / Video nền) trước!")
        if not raw_audio:
            raise HTTPException(status_code=400, detail="Vui lòng chọn file Bài Hát / Nhạc (.mp3 / .wav / .m4a) trước!")

        src_vis = hhd_extensions._resolve_allowed_file(raw_visual)
        src_aud = hhd_extensions._resolve_allowed_file(raw_audio)
        aud_dur = round(_probe_duration(str(src_aud)), 2)
        if aud_dur < 0.8:
            raise HTTPException(status_code=400, detail="File nhạc quá ngắn hoặc lỗi định dạng âm thanh.")

        max_dur_req = float(body.get("max_duration_sec") or 0.0)
        eff_dur = round(min(aud_dur, max_dur_req), 2) if max_dur_req > 1.0 else aud_dur

        vis_ext = src_vis.suffix.lower()
        is_static = vis_ext in (".png", ".jpg", ".jpeg", ".webp")
        raw_mode = str(body.get("mode") or ("offline_photo" if is_static else "custom_video")).strip().lower()
        if not is_static:
            raw_mode = "custom_video"
        elif raw_mode not in ("offline_photo", "muse_i2v_hybrid"):
            raw_mode = "offline_photo"

        job_id = uuid.uuid4().hex[:10]
        title = str(body.get("title") or "").strip() or _safe_slug(src_aud.stem, f"CaSi_MV_{time.strftime('%H%M')}")
        job_dir = LIPSYNC_OUT_ROOT / f"{_safe_slug(title)}_{job_id}"
        job_dir.mkdir(parents=True, exist_ok=True)

        local_vis = job_dir / f"singer_source{vis_ext}"
        local_aud = job_dir / f"song_source{src_aud.suffix.lower() or '.mp3'}"
        shutil.copy2(src_vis, local_vis)
        shutil.copy2(src_aud, local_aud)

        if max_dur_req > 1.0 and max_dur_req < aud_dur:
            trimmed_aud = job_dir / f"song_trimmed{local_aud.suffix}"
            subprocess.run(
                [_get_bin("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-t", f"{eff_dur:.2f}", "-i", str(local_aud), "-c", "copy", str(trimmed_aud)],
                creationflags=_CREATE_NO_WINDOW,
                timeout=60,
            )
            if trimmed_aud.is_file() and trimmed_aud.stat().st_size > 1024:
                local_aud = trimmed_aud

        job_obj: Dict[str, Any] = {
            "id": job_id,
            "title": title,
            "job_dir": str(job_dir),
            "mode": raw_mode,
            "is_static_image": is_static,
            "source_media_path": str(local_vis),
            "source_media_name": src_vis.name,
            "audio_path": str(local_aud),
            "audio_name": src_aud.name,
            "audio_duration": eff_dur,
            "ratio": body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16",
            "separate_vocals": bool(body.get("separate_vocals", True)),
            "enable_vocal_gate": bool(body.get("enable_vocal_gate", True)),
            "enable_hd_restore": bool(body.get("enable_hd_restore", True)),
            "burn_lyrics": bool(body.get("burn_lyrics", True)),
            "sub_preset": str(body.get("sub_preset") or "tiktok_gold"),
            "lyrics_text": str(body.get("lyrics_text") or "").strip(),
            "stage_hint": str(body.get("stage_hint") or "").strip(),
            "template_id": str(body.get("template_id") or "").strip(),
            "status": "starting",
            "progress_pct": 1.0,
            "step_label": "🚀 Đang khởi tạo dây chuyền Ca Sĩ AI Lip-Sync GPU...",
            "final_video": "",
            "final_duration": eff_dur,
            "provider": "",
            "error": "",
            "created_at": time.strftime("%d/%m/%Y %H:%M:%S"),
            "updated_at": time.strftime("%d/%m/%Y %H:%M:%S"),
            "heartbeat_ts": round(time.time(), 2),
        }

        jobs = _read_jobs()
        jobs.insert(0, job_obj)
        _write_jobs(jobs)

        _start_job_thread_if_needed(job_id)
        return {"ok": True, "job": job_obj}

    @app.post("/api/hhd/lipsync/jobs/{job_id}/retry")
    async def api_lipsync_retry(job_id: str, request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        jobs = _read_jobs()
        target = next((j for j in jobs if str(j.get("id") or "") == job_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án MV Ca Sĩ này.")
        override_mode = str(body.get("mode") or "").strip().lower()
        patch: Dict[str, Any] = {
            "status": "starting",
            "progress_pct": 1.0,
            "error": "",
            "final_video": "",
            "step_label": "🔄 Đang khởi chạy lại dây chuyền Ca Sĩ AI Lip-Sync GPU...",
        }
        if override_mode in ("offline_photo", "muse_i2v_hybrid", "custom_video"):
            patch["mode"] = override_mode
        updated = _update_job(job_id, patch)
        _start_job_thread_if_needed(job_id)
        return {"ok": True, "job": updated, "jobs": _read_jobs()}

    @app.get("/api/hhd/lipsync/muse-mv-status")
    async def api_muse_mv_status():
        import hhd_voice_slide

        total_en, live_cnt = hhd_voice_slide._count_live_muse_accounts()
        bank = [c for c in hhd_voice_slide._read_char_bank() if c.get("ref")]
        all_projs = hhd_voice_slide._read_projects()
        mv_projs = [
            p
            for p in all_projs
            if p.get("from_singer_mv_studio") or p.get("singer_muse_mode") or p.get("music_mv_mode")
        ]
        presets = [
            {"id": k, "label": v["label"]}
            for k, v in hhd_voice_slide.STAGE_LIGHTING_PRESETS.items()
        ]
        return {
            "ok": True,
            "total_accounts": total_en,
            "live_accounts": live_cnt,
            "characters": bank[:24],
            "stage_presets": presets,
            "projects": mv_projs[:30],
        }

    @app.post("/api/hhd/lipsync/create-muse-mv")
    async def api_create_muse_mv(request: Request):
        import hhd_extensions
        import hhd_voice_slide
        from backend import database

        body = await request.json()
        raw_audio = str(body.get("audio_path") or "").strip()
        if not raw_audio:
            raise HTTPException(status_code=400, detail="Vui lòng chọn file Bài Hát / Nhạc (.mp3 / .wav / .m4a) trước!")

        src_aud = hhd_extensions._resolve_allowed_file(raw_audio)
        dur = round(_probe_duration(str(src_aud)), 2)
        if dur < 1.0:
            raise HTTPException(status_code=400, detail="Không đọc được thời lượng bài nhạc (file quá ngắn hoặc lỗi định dạng).")

        # Xác định hoặc tự động nạp Ảnh Ca Sĩ (Hỗ trợ cả Đơn Ca 1 người & Song Ca Nam-Nữ 2 người!) vào Kho Nhân Vật (REFS_DIR)
        duet_mode = bool(body.get("duet_mode", False))

        def _resolve_or_import_singer(
            cid_req: str,
            vis_path_req: str,
            name_req: str,
            cloth_req: str,
            default_label: str,
            bank_list: List[Dict[str, Any]],
        ) -> str:
            if cid_req and any(c.get("id") == cid_req and c.get("ref") for c in bank_list):
                if cloth_req:
                    for c in bank_list:
                        if c.get("id") == cid_req:
                            c["clothing"] = cloth_req[:240]
                            hhd_voice_slide._write_char_bank(bank_list)
                            break
                return cid_req
            if vis_path_req:
                src_v = hhd_extensions._resolve_allowed_file(vis_path_req)
                ext_v = src_v.suffix.lower()
                if ext_v not in (".png", ".jpg", ".jpeg", ".webp"):
                    raise HTTPException(status_code=400, detail="Vui lòng chọn file Ảnh chân dung Ca Sĩ (.png, .jpg, .webp)!")
                database.REFS_DIR.mkdir(parents=True, exist_ok=True)
                raw_stem = re.sub(r"[_-]+", " ", src_v.stem).strip()
                if not name_req:
                    digits_cnt = sum(ch.isdigit() for ch in raw_stem)
                    if not raw_stem or digits_cnt >= max(5, int(len(raw_stem) * 0.45)) or raw_stem.lower().startswith(("img ", "z5", "z6", "screenshot", "media ")):
                        c_name = default_label
                    else:
                        c_name = raw_stem
                else:
                    c_name = name_req
                c_tag = hhd_voice_slide._slug_char_tag(c_name)
                existing_tags = {str(x.get("tag") or "").upper() for x in bank_list}
                if c_tag in existing_tags:
                    c_tag = f"{c_tag[:15]}_{uuid.uuid4().hex[:3].upper()}"
                ref_fn = f"{c_tag}_{uuid.uuid4().hex[:6]}{ext_v}"
                shutil.copy2(src_v, database.REFS_DIR / ref_fn)
                new_cid = f"char_{uuid.uuid4().hex[:8]}"
                bank_list.insert(0, {
                    "id": new_cid,
                    "name": c_name[:40],
                    "tag": c_tag,
                    "ref": ref_fn,
                    "clothing": cloth_req[:240],
                    "voice_note": "Ca Sĩ MV Muse",
                    "draft_session_id": "",
                    "project_id": "",
                    "gen_status": "ready",
                    "created_at": database.now_iso(),
                })
                hhd_voice_slide._write_char_bank(bank_list)
                return new_cid
            return ""

        bank = hhd_voice_slide._read_char_bank()
        selected_char_ids: List[str] = []
        cid_1 = _resolve_or_import_singer(
            str(body.get("singer_char_id") or "").strip(),
            str(body.get("source_media_path") or "").strip(),
            str(body.get("singer_name") or "").strip(),
            str(body.get("singer_clothing") or "").strip(),
            "Ca Sĩ Nam" if duet_mode else "Ca Sĩ Chính",
            bank,
        )
        if cid_1:
            selected_char_ids.append(cid_1)

        if duet_mode:
            cid_2 = _resolve_or_import_singer(
                str(body.get("singer2_char_id") or "").strip(),
                str(body.get("source_media_path_2") or "").strip(),
                str(body.get("singer2_name") or "").strip(),
                str(body.get("singer2_clothing") or "").strip(),
                "Ca Sĩ Nữ",
                bank,
            )
            if cid_2 and cid_2 not in selected_char_ids:
                selected_char_ids.append(cid_2)
            elif len(selected_char_ids) < 2:
                raise HTTPException(
                    status_code=400,
                    detail="Chế độ Song Ca cần chọn đủ 2 Ảnh Ca Sĩ (Ca Sĩ #1 và Ca Sĩ #2 khác nhau)!",
                )

        vs_id = uuid.uuid4().hex[:10]
        title = str(body.get("title") or "").strip() or _safe_slug(src_aud.stem, f"MV_CaSi_{time.strftime('%H%M')}")
        proj_dir = hhd_voice_slide._VS_OUT_ROOT / f"{hhd_voice_slide._safe_filename(title)}_{vs_id}"
        proj_dir.mkdir(parents=True, exist_ok=True)

        local_voice = proj_dir / f"voice_source{src_aud.suffix.lower() or '.mp3'}"
        if src_aud.resolve() != local_voice.resolve():
            shutil.copy2(src_aud, local_voice)

        raw_pmode = str(body.get("production_mode") or "full_video").strip().lower()
        production_mode = raw_pmode if raw_pmode in ("full_video", "hybrid", "slide") else "full_video"
        raw_vwf = str(body.get("video_workflow") or "direct_t2v").strip().lower()
        video_workflow = raw_vwf if raw_vwf in ("direct_t2v", "frame_chain", "storyboard_i2v") else "direct_t2v"
        video_clip_dur = 5 if int(body.get("video_clip_dur") or 10) <= 5 else 10
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        stage_preset = str(body.get("stage_lighting_preset") or "concert_laser").strip()
        tpl_id = str(body.get("template_id") or "").strip()
        trans_mode = str(body.get("transition_mode") or "beat_flash").strip()
        burn_lyrics = bool(body.get("burn_lyrics", True))
        sub_preset = str(body.get("sub_preset") or "tiktok_gold").strip()
        auto_run = bool(body.get("auto_run", True))
        use_master_stage_look = bool(body.get("use_master_stage_look", True))

        preset_cfg = SUBTITLE_PRESETS.get(sub_preset) or SUBTITLE_PRESETS["tiktok_gold"]
        sub_style = hhd_voice_slide._normalize_subtitle_style(
            {"preset": sub_preset, **preset_cfg, **({"speaker_colors": True} if duet_mode else {})},
            base_style=hhd_voice_slide._read_saved_subtitle_defaults(),
        )
        est_total = hhd_voice_slide._estimate_slide_count(dur, 0.0, production_mode, video_clip_dur, 30.0, True)
        now_ts = round(time.time(), 2)

        proj = {
            "id": vs_id,
            "title": title,
            "project_dir": str(proj_dir),
            "voice_path": str(local_voice),
            "voice_name": src_aud.name,
            "voice_duration": dur,
            "bgm_path": "",
            "bgm_volume": 0.12,
            "music_mv_mode": True,
            "singer_muse_mode": True,
            "duet_mode": duet_mode,
            "use_master_stage_look": use_master_stage_look,
            "master_stage_ref": "",
            "master_stage_status": "pending" if use_master_stage_look else "off",
            "master_stage_task_id": "",
            "stage_lighting_preset": stage_preset,
            "from_singer_mv_studio": True,
            "singer_lipsync": False,
            "production_mode": production_mode,
            "video_workflow": video_workflow,
            "video_clip_dur": video_clip_dur,
            "hybrid_hook_sec": 35.0,
            "sec_per_slide": 0.0,
            "gen_mode": "grid_2x2",
            "ratio": ratio,
            "template_id": tpl_id,
            "selected_char_ids": selected_char_ids,
            "selected_set_ids": [],
            "story_hint": str(body.get("story_hint") or "").strip(),
            "script_text": str(body.get("lyrics_text") or "").strip(),
            "motion_mode": "ken_burns",
            "transition_mode": trans_mode,
            "burn_subtitles": burn_lyrics,
            "subtitle_style": sub_style,
            "auto_render_on_images_done": True,
            "auto_run": auto_run,
            "status": "analyzing",
            "progress_pct": 1.0,
            "started_ts": now_ts,
            "heartbeat_ts": now_ts,
            "queue_running": True,
            "step_label": "🎵 Đạo diễn MV đang quét phách Trống/Drop & chia góc máy Ca Sĩ trên Meta Muse...",
            "done_slides": 0,
            "done_images": 0,
            "done_videos": 0,
            "total_video_scenes": est_total if production_mode == "full_video" else 0,
            "total_image_scenes": 0 if production_mode == "full_video" else est_total,
            "running_slides": 0,
            "total_slides": est_total,
            "slides": [],
            "final_video": "",
            "final_duration": 0,
            "error": "",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

        if selected_char_ids:
            bank_now = hhd_voice_slide._read_char_bank()
            for c_it in bank_now:
                if str(c_it.get("id") or "") in selected_char_ids:
                    c_it["project_id"] = vs_id
            hhd_voice_slide._write_char_bank(bank_now)

        items = hhd_voice_slide._read_projects()
        items.insert(0, proj)
        hhd_voice_slide._write_projects(items)

        threading.Thread(target=hhd_voice_slide._run_voice_analysis_bg, args=(vs_id, auto_run), daemon=True).start()
        return {"ok": True, "project": proj}

    def _cancel_vs_project_muse_tasks(proj: Dict[str, Any]) -> int:
        from backend import database

        tids = [
            str(tid)
            for s in (proj.get("slides") or [])
            for tid in (s.get("video_task_id"), s.get("image_task_id"))
            if tid
        ]
        if not tids:
            return 0
        with database._db_lock:
            conn = database.get_conn()
            try:
                ph = ",".join("?" for _ in tids)
                cur = conn.execute(
                    f"UPDATE tasks SET status = 'cancelled', archived = 1 WHERE id IN ({ph}) AND status != 'done'",
                    tids,
                )
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()

    @app.post("/api/hhd/lipsync/muse-mv/{vs_id}/stop")
    async def api_stop_muse_mv(vs_id: str):
        import hhd_voice_slide

        proj = hhd_voice_slide._get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án MV.")
        cancelled_cnt = _cancel_vs_project_muse_tasks(proj)
        hhd_voice_slide._update_project(vs_id, {
            "queue_running": False,
            "status": "ready_to_render" if int(proj.get("done_slides") or 0) > 0 else "storyboard_ready",
            "step_label": f"⏹ Đã dừng hàng đợi quay Muse của dự án này (Đã hủy {cancelled_cnt} cảnh đang chờ).",
        })
        return {"ok": True, "cancelled": cancelled_cnt}

    @app.post("/api/hhd/lipsync/muse-mv/{vs_id}/remake")
    async def api_remake_muse_mv_with_locked_singer(vs_id: str, request: Request):
        import hhd_voice_slide

        proj = hhd_voice_slide._get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án MV.")
        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        _cancel_vs_project_muse_tasks(proj)
        patch_fields: Dict[str, Any] = {
            "music_mv_mode": True,
            "singer_muse_mode": True,
            "use_master_stage_look": True,
            "master_stage_ref": "",
            "master_stage_status": "pending",
            "master_stage_task_id": "",
            "video_workflow": str(body.get("video_workflow") or proj.get("video_workflow") or "storyboard_i2v"),
            "status": "analyzing",
            "progress_pct": 1.0,
            "done_slides": 0,
            "done_images": 0,
            "done_videos": 0,
            "running_slides": 0,
            "slides": [],
            "final_video": "",
            "error": "",
            "queue_running": True,
            "heartbeat_ts": round(time.time(), 2),
            "step_label": "🔄 Đang phân tích lại + Tạo Ảnh Mẫu Trang Phục Sân Khấu & quay MV đồng bộ 95%...",
        }
        if body.get("singer_char_id"):
            patch_fields["selected_char_ids"] = [str(body["singer_char_id"])]
        hhd_voice_slide._update_project(vs_id, patch_fields)
        threading.Thread(target=hhd_voice_slide._run_voice_analysis_bg, args=(vs_id, True), daemon=True).start()
        return {"ok": True}

    @app.delete("/api/hhd/lipsync/muse-mv/{vs_id}")
    async def api_delete_muse_mv(vs_id: str):
        import hhd_voice_slide

        items = hhd_voice_slide._read_projects()
        target = next((x for x in items if str(x.get("id") or "") == vs_id), None)
        if target:
            _cancel_vs_project_muse_tasks(target)
        kept = [x for x in items if str(x.get("id") or "") != vs_id]
        hhd_voice_slide._write_projects(kept)
        if target and target.get("project_dir"):
            try:
                rp = Path(target["project_dir"]).resolve()
                if hhd_voice_slide._VS_OUT_ROOT.resolve() in rp.parents and rp.is_dir():
                    shutil.rmtree(rp, ignore_errors=True)
            except Exception:
                pass
        return {"ok": True}

    @app.delete("/api/hhd/lipsync/jobs/{job_id}")
    async def api_lipsync_delete(job_id: str):
        jobs = _read_jobs()
        target = next((j for j in jobs if str(j.get("id") or "") == job_id), None)
        kept = [j for j in jobs if str(j.get("id") or "") != job_id]
        _write_jobs(kept)
        if target and target.get("job_dir"):
            try:
                rp = Path(target["job_dir"]).resolve()
                if LIPSYNC_OUT_ROOT.resolve() in rp.parents and rp.is_dir():
                    shutil.rmtree(rp, ignore_errors=True)
            except Exception:
                pass
        return {"ok": True, "jobs": kept}

    app.state.hhd_lipsync_routes_registered = True
    threading.Timer(1.5, _auto_resume_unfinished_jobs).start()
