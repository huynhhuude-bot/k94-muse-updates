# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Động Cơ GPU Offline Lip-Sync & Tách Vocal Ca Sĩ (CUDA ONNX Worker)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Quy trình xử lý khép kín 100% Offline trên GPU NVIDIA (CUDAExecutionProvider):
  1. Tách riêng đường giọng hát (Vocal Stem) khỏi trống/bass/nhạc cụ bằng UVR MDX-Net (`Kim_Vocal_2.onnx`).
  2. Tính cổng hoạt động giọng hát (Vocal Activity Gate) để tự động NGẬM MIỆNG tự nhiên ở đoạn Intro / Giang tấu / Outro.
  3. Chuyển động chân dung sống động (Organic Sway + Natural Eye Blink + Beat Vignette) khi nguồn là 1 Ảnh Tĩnh,
     hoặc đọc trực tiếp từng khung hình từ Video nền (Muse I2V / Video có sẵn) với chế độ Ping-Pong Loop mượt mà.
  4. Nhận diện mặt & 5 điểm mốc (YuNet) + làm mượt EMA chống rung khung miệng.
  5. Đồng bộ khẩu hình theo Mel-Spectrogram 80 dải tần (`wav2lip_gan.onnx`) + Phục hồi nét mặt Full HD 512x512 (`GFPGANv1.4.onnx`).
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import site
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _bootstrap_nvidia_dlls() -> None:
    """Nạp toàn bộ thư mục chứa DLL CUDA/cuDNN trong venv trước khi import onnxruntime."""
    candidates: List[str] = []
    try:
        candidates.extend(site.getsitepackages())
    except Exception:
        pass
    exe_dir = Path(sys.executable).resolve().parent
    sp_win = exe_dir.parent / "Lib" / "site-packages"
    if str(sp_win) not in candidates:
        candidates.insert(0, str(sp_win))

    added = set()
    for sp in candidates:
        nv_root = os.path.join(sp, "nvidia")
        if not os.path.isdir(nv_root):
            continue
        for root_d, _, files in os.walk(nv_root):
            if any(f.lower().endswith(".dll") for f in files) and root_d not in added:
                added.add(root_d)
                try:
                    os.add_dll_directory(root_d)
                except Exception:
                    pass
                os.environ["PATH"] = root_d + os.pathsep + os.environ.get("PATH", "")


_bootstrap_nvidia_dlls()

import cv2  # noqa: E402
import librosa  # noqa: E402
import numpy as np  # noqa: E402
import onnxruntime as ort  # noqa: E402
import scipy.ndimage  # noqa: E402
import scipy.signal  # noqa: E402
import soundfile as sf  # noqa: E402

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

# Tọa độ 5 điểm chuẩn FFHQ 512x512 cho GFPGAN v1.4 (Right Eye, Left Eye, Nose, Right Mouth, Left Mouth)
FFHQ_5PTS = np.array(
    [
        [192.98138, 239.94708],
        [318.90277, 240.19360],
        [256.63416, 314.01935],
        [201.26117, 371.41043],
        [313.08905, 371.15118],
    ],
    dtype=np.float32,
)


def emit_progress(pct: float, label: str, extra: Optional[Dict[str, Any]] = None) -> None:
    payload: Dict[str, Any] = {"pct": round(float(pct), 1), "label": label}
    if extra:
        payload.update(extra)
    print("PROGRESS:" + json.dumps(payload, ensure_ascii=False), flush=True)


def create_ort_session(model_path: str, prefer_gpu: bool = True) -> Tuple[ort.InferenceSession, str]:
    sess_opts = ort.SessionOptions()
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    providers: List[Any] = (
        [
            ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"}),
            "CPUExecutionProvider",
        ]
        if prefer_gpu
        else ["CPUExecutionProvider"]
    )
    sess = ort.InferenceSession(model_path, sess_options=sess_opts, providers=providers)
    active = sess.get_providers()[0] if sess.get_providers() else "CPUExecutionProvider"
    return sess, active


# ==============================================================================
# 1. TÁCH LỜI HÁT KHỎI NHẠC ĐỆM (UVR MDX-NET KIM_VOCAL_2 ONNX)
# ==============================================================================

def separate_vocals_mdx_onnx(
    ffmpeg_bin: str,
    audio_path: str,
    mdx_model_path: str,
    out_vocal_16k_wav: str,
    prefer_gpu: bool = True,
) -> Tuple[bool, str]:
    """
    Tách riêng giọng hát ca sĩ (Vocal Stem) khỏi tiếng trống/bass/nhạc nền bằng Kim_Vocal_2.onnx,
    xuất ra WAV mono 16kHz chuẩn cho Wav2Lip. Nếu thiếu model hoặc lỗi, dùng bộ lọc phổ giọng hát dự phòng.
    """
    tmp_stereo_44k = out_vocal_16k_wav + ".tmp44k.wav"
    try:
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-i", audio_path,
                "-vn", "-ac", "2", "-ar", "44100",
                "-c:a", "pcm_f32le",
                tmp_stereo_44k,
            ],
            check=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=120,
        )
        if os.path.isfile(mdx_model_path) and os.path.getsize(mdx_model_path) > 1_000_000:
            sess, prov = create_ort_session(mdx_model_path, prefer_gpu=prefer_gpu)
            in_name = sess.get_inputs()[0].name
            wav_st, sr = sf.read(tmp_stereo_44k, dtype="float32", always_2d=True)
            # wav_st: (N, 2) -> (2, N)
            mix = wav_st.T
            n_samples = mix.shape[1]

            n_fft = 6144
            dim_f = 3072
            dim_t = 256
            hop = 1024
            chunk_size = hop * (dim_t - 1)
            step_size = chunk_size // 2  # Overlap 50% khử vết nối

            pad_front = n_fft // 2
            pad_back = chunk_size + n_fft
            mix_pad = np.pad(mix, ((0, 0), (pad_front, pad_back)), mode="constant")
            total_pad_len = mix_pad.shape[1]

            hann_win = np.hanning(n_fft + 1)[:-1].astype(np.float32)
            norm_scale = math.sqrt(n_fft)
            fade_chunk = np.hanning(chunk_size).astype(np.float32)
            # Đảm bảo đầu/cuối bài không bị hụt biên độ
            fade_chunk[:2048] = np.linspace(0.0, fade_chunk[2048], 2048, dtype=np.float32)

            out_acc = np.zeros_like(mix_pad, dtype=np.float32)
            weight_acc = np.zeros(total_pad_len, dtype=np.float32)

            starts = list(range(0, max(1, total_pad_len - chunk_size - n_fft // 2), step_size))
            n_chunks = max(1, len(starts))

            for c_idx, pos in enumerate(starts):
                # Trích đoạn đủ cho đúng 256 khung STFT ((seg_len - n_fft) // hop + 1 == 256)
                seg_len = chunk_size + n_fft
                seg = mix_pad[:, pos : pos + seg_len]
                if seg.shape[1] < seg_len:
                    seg = np.pad(seg, ((0, 0), (0, seg_len - seg.shape[1])))

                # Vectorized STFT cho 2 kênh L/R: (2, dim_t, n_fft)
                frames = np.lib.stride_tricks.sliding_window_view(seg, n_fft, axis=1)[:, ::hop, :]
                frames = frames[:, :dim_t, :] * hann_win[None, None, :]
                spec = np.fft.rfft(frames, n=n_fft, axis=2) / norm_scale  # (2, dim_t, 3073)
                spec_cut = np.transpose(spec[:, :, :dim_f], (0, 2, 1))  # (2, 3072, 256)

                inp = np.stack(
                    [spec_cut[0].real, spec_cut[0].imag, spec_cut[1].real, spec_cut[1].imag],
                    axis=0,
                )[None, ...].astype(np.float32)

                pred = sess.run(None, {in_name: inp})[0][0]  # (4, 3072, 256)
                spec_out = np.zeros((2, 3073, dim_t), dtype=np.complex64)
                spec_out[0, :dim_f, :] = pred[0] + 1j * pred[1]
                spec_out[1, :dim_f, :] = pred[2] + 1j * pred[3]

                # Inverse STFT overlap-add trong cửa sổ chunk
                time_frames = np.fft.irfft(np.transpose(spec_out, (0, 2, 1)) * norm_scale, n=n_fft, axis=2)
                time_frames *= hann_win[None, None, :]

                rec_seg = np.zeros((2, seg_len), dtype=np.float32)
                win_sq_sum = np.zeros(seg_len, dtype=np.float32)
                win_sq = hann_win * hann_win
                for t_i in range(dim_t):
                    st_i = t_i * hop
                    rec_seg[:, st_i : st_i + n_fft] += time_frames[:, t_i, :]
                    win_sq_sum[st_i : st_i + n_fft] += win_sq
                rec_seg /= np.maximum(1e-6, win_sq_sum)[None, :]

                valid_chunk = rec_seg[:, n_fft // 2 : n_fft // 2 + chunk_size]
                if valid_chunk.shape[1] < chunk_size:
                    valid_chunk = np.pad(valid_chunk, ((0, 0), (0, chunk_size - valid_chunk.shape[1])))

                dst_s = pos + n_fft // 2
                out_acc[:, dst_s : dst_s + chunk_size] += valid_chunk * fade_chunk[None, :]
                weight_acc[dst_s : dst_s + chunk_size] += fade_chunk

                if c_idx % 4 == 0 or c_idx == n_chunks - 1:
                    emit_progress(
                        5.0 + 13.0 * ((c_idx + 1) / n_chunks),
                        f"🎸 Tách riêng giọng ca sĩ khỏi tiếng trống/nhạc đệm ({c_idx + 1}/{n_chunks} đoạn · {prov.replace('ExecutionProvider', '')})...",
                    )

            voc_full = out_acc / np.maximum(1e-5, weight_acc)[None, :]
            voc_trim = voc_full[:, pad_front : pad_front + n_samples]
            mono_44k = np.mean(voc_trim, axis=0)
            mono_16k = librosa.resample(mono_44k, orig_sr=44100, target_sr=16000)
            peak = float(np.max(np.abs(mono_16k)))
            if peak > 1e-4:
                mono_16k = (mono_16k / peak) * min(0.95, peak * 1.15)
            sf.write(out_vocal_16k_wav, mono_16k.astype(np.float32), 16000, subtype="PCM_16")
            del sess
            return True, f"MDX-Net Kim_Vocal_2 ({prov})"
    except Exception as exc:
        print(f"[LipSyncWorker] MDX vocal separation fallback ({exc})", flush=True)
    finally:
        try:
            if os.path.exists(tmp_stereo_44k):
                os.remove(tmp_stereo_44k)
        except Exception:
            pass

    # Fallback lọc dải tần giọng hát (200Hz - 3800Hz) nếu file vốn đã là giọng đọc sạch hoặc thiếu model MDX
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", audio_path,
            "-vn", "-af", "highpass=f=180,lowpass=f=3900",
            "-ac", "1", "-ar", "16000",
            out_vocal_16k_wav,
        ],
        check=True,
        creationflags=_CREATE_NO_WINDOW,
        timeout=90,
    )
    return False, "Bandpass Vocal 16kHz"


# ==============================================================================
# 2. MEL-SPECTROGRAM CHUẨN WAV2LIP & VOCAL ACTIVITY GATE (CHỐNG LỆCH MIỆNG NHẠC DẠO)
# ==============================================================================

def compute_wav2lip_mel_and_gate(
    vocal_16k_wav: str,
    fps: float,
    total_frames: int,
    enable_vocal_gate: bool = True,
) -> Tuple[List[np.ndarray], np.ndarray, np.ndarray]:
    """
    Trả về:
      - mel_chunks: List[np.ndarray] kích thước (1, 80, 16) cho từng khung hình video.
      - gate_weights: Mảng [0.0 .. 1.0] điều tiết mở khẩu hình (tự về 0.0 ở đoạn Intro/Giang tấu không lời!).
      - beat_env: Mảng [0.0 .. 1.0] biên độ nhịp cho hiệu ứng lắc máy nhẹ tự nhiên.
    """
    wav, _ = librosa.load(vocal_16k_wav, sr=16000, mono=True)
    if len(wav) < 1600:
        wav = np.pad(wav, (0, 1600 - len(wav)))

    # Pre-emphasis chuẩn Wav2Lip (k=0.97)
    pre_wav = scipy.signal.lfilter([1.0, -0.97], [1.0], wav).astype(np.float32)
    stft_mat = librosa.stft(y=pre_wav, n_fft=800, hop_length=200, win_length=800, center=True)
    mel_basis = librosa.filters.mel(sr=16000, n_fft=800, n_mels=80, fmin=55, fmax=7600)
    mel_lin = np.dot(mel_basis, np.abs(stft_mat))

    min_amp = math.exp(-5.0 * math.log(10.0))  # 1e-5
    mel_db = 20.0 * np.log10(np.maximum(min_amp, mel_lin)) - 20.0
    # Symmetric [-4.0, 4.0] normalization chuẩn hparams Wav2Lip
    mel_norm = np.clip(8.0 * ((mel_db + 100.0) / 100.0) - 4.0, -4.0, 4.0).astype(np.float32)

    mel_step_size = 16
    mel_idx_mult = 80.0 / float(fps)
    mel_chunks: List[np.ndarray] = []
    for i in range(total_frames):
        st_i = int(i * mel_idx_mult)
        if st_i + mel_step_size > mel_norm.shape[1]:
            chunk = mel_norm[:, max(0, mel_norm.shape[1] - mel_step_size) :]
            if chunk.shape[1] < mel_step_size:
                chunk = np.pad(chunk, ((0, 0), (0, mel_step_size - chunk.shape[1])), mode="edge")
        else:
            chunk = mel_norm[:, st_i : st_i + mel_step_size]
        mel_chunks.append(chunk[None, :, :])  # (1, 80, 16)

    # Tính RMS giọng hát theo từng frame video để đóng/mở cổng nhép môi mượt mà ở đoạn không lời
    samples_per_frame = max(1, int(round(16000.0 / fps)))
    frame_rms = np.zeros(total_frames, dtype=np.float32)
    for i in range(total_frames):
        s0 = max(0, int(i * samples_per_frame - samples_per_frame // 2))
        s1 = min(len(wav), s0 + samples_per_frame * 2)
        seg = wav[s0:s1]
        if len(seg) > 0:
            frame_rms[i] = float(np.sqrt(np.mean(seg * seg)))

    p90 = float(np.percentile(frame_rms, 90)) if len(frame_rms) else 0.0
    if not enable_vocal_gate or p90 < 1e-4:
        gate_weights = np.ones(total_frames, dtype=np.float32) if p90 >= 1e-4 else np.zeros(total_frames, dtype=np.float32)
    else:
        # Ngưỡng thông minh: giữ trọn vẹn nguyên âm & phụ âm nhẹ khi đang hát, nhưng đóng sạch khi nhạc dạo không lời (>0.3s)
        low_th = max(0.0035, p90 * 0.085)
        high_th = max(low_th * 2.1, p90 * 0.19)
        raw_gate = np.clip((frame_rms - low_th) / max(1e-5, high_th - low_th), 0.0, 1.0)
        # Giãn nhẹ 3 frames hai đầu câu hát để môi mở/khép tự nhiên trước/sau hơi thở, sau đó làm mượt Gaussian
        dilated = scipy.ndimage.grey_dilation(raw_gate, size=5)
        gate_weights = scipy.ndimage.gaussian_filter1d(dilated, sigma=1.8).astype(np.float32)
        gate_weights = np.clip(gate_weights, 0.0, 1.0)

    beat_env = scipy.ndimage.gaussian_filter1d(frame_rms / max(1e-4, p90), sigma=3.0).astype(np.float32)
    return mel_chunks, gate_weights, np.clip(beat_env, 0.0, 1.4)


# ==============================================================================
# 3. HIỆU ỨNG CHỚP MẮT & NHỊP THỞ TỰ NHIÊN KHI ĐẦU VÀO LÀ 1 TẤM ẢNH TĨNH
# ==============================================================================

def synthesize_natural_blink_and_sway(
    base_img_bgr: np.ndarray,
    base_landmarks: Optional[np.ndarray],
    frame_idx: int,
    fps: float,
    out_w: int,
    out_h: int,
    beat_val: float = 0.0,
) -> np.ndarray:
    """
    Biến 1 bức ảnh chân dung tĩnh thành khung hình ca sĩ có hồn:
      - Tự động chớp mắt mềm mại tự nhiên mỗi ~3.7 giây (dựa trên tọa độ 2 mắt YuNet).
      - Chuyển động thở & lia máy Handheld/Stage nhẹ nhàng êm ái không méo nền.
    """
    work = base_img_bgr
    t_sec = frame_idx / float(fps)

    # 1. Chớp mắt tự nhiên (chu kỳ xen kẽ 3.4s và 4.3s, mỗi cái chớp 0.16s)
    if base_landmarks is not None and len(base_landmarks) >= 2:
        cycle = t_sec % 7.7
        blink_strength = 0.0
        for b_center in (2.6, 6.3):
            dist = abs(cycle - b_center)
            if dist < 0.085:
                blink_strength = max(blink_strength, math.cos((dist / 0.085) * (math.pi / 2.0)) ** 2)

        if blink_strength > 0.06:
            work = base_img_bgr.copy()
            eye_dist = float(np.linalg.norm(base_landmarks[1] - base_landmarks[0]))
            rx = max(8, int(round(eye_dist * 0.24)))
            ry = max(5, int(round(eye_dist * 0.14)))
            ih, iw = work.shape[:2]
            for eye_pt in (base_landmarks[0], base_landmarks[1]):
                ex, ey = int(round(eye_pt[0])), int(round(eye_pt[1]))
                x0, x1 = max(0, ex - rx), min(iw, ex + rx)
                y0, y1 = max(0, ey - ry), min(ih, ey + ry)
                if x1 - x0 < 6 or y1 - y0 < 6:
                    continue
                patch = work[y0:y1, x0:x1]
                ph, pw = patch.shape[:2]
                yy, xx = np.mgrid[0:ph, 0:pw].astype(np.float32)
                nx = (xx - pw * 0.5) / max(1.0, pw * 0.5)
                ny = (yy - ph * 0.5) / max(1.0, ph * 0.5)
                weight = np.clip(1.0 - (nx * nx + ny * ny), 0.0, 1.0) ** 1.5
                # Kéo mí mắt trên xuống nhẹ về phía tâm mắt
                shift_y = np.where(yy < ph * 0.58, (ph * 0.55 - yy) * 0.78 * blink_strength * weight, 0.0)
                map_x = xx
                map_y = np.clip(yy - shift_y, 0, ph - 1).astype(np.float32)
                work[y0:y1, x0:x1] = cv2.remap(patch, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    # 2. Nhịp thở & Lia máy sân khấu tinh tế (Organic Handheld Breathing)
    ih, iw = work.shape[:2]
    target_ar = out_w / float(out_h)
    src_ar = iw / float(ih)
    base_scale = (out_w / float(iw)) if src_ar < target_ar else (out_h / float(ih))
    zoom = 1.055 + 0.018 * math.sin(2.0 * math.pi * t_sec / 9.5) + 0.005 * min(1.0, beat_val)
    eff_scale = base_scale * zoom

    dx = math.sin(2.0 * math.pi * t_sec / 7.2) * (out_w * 0.011)
    dy = math.cos(2.0 * math.pi * t_sec / 5.8) * (out_h * 0.008)
    angle_deg = math.sin(2.0 * math.pi * t_sec / 11.0) * 0.45

    cx, cy = iw * 0.5, ih * 0.5
    M = cv2.getRotationMatrix2D((cx, cy), angle_deg, eff_scale)
    M[0, 2] += (out_w * 0.5 - cx) + dx
    M[1, 2] += (out_h * 0.5 - cy) + dy
    rendered = cv2.warpAffine(work, M, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    return rendered


# ==============================================================================
# 4. NHẬN DIỆN MẶT YUNET + ĐỒNG BỘ WAV2LIP + LÀM NÉT MẶT FULL HD GFPGAN V1.4
# ==============================================================================

def detect_primary_face_yunet(
    detector: Any,
    frame_bgr: np.ndarray,
    det_scale_max: int = 720,
) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Trả về (bbox_xywh [4], landmarks_5pts [5, 2]) của khuôn mặt chính to/rõ nhất trong khung hình."""
    h, w = frame_bgr.shape[:2]
    scale = min(1.0, det_scale_max / float(max(h, w)))
    if scale < 1.0:
        dw, dh = max(64, int(round(w * scale))), max(64, int(round(h * scale)))
        small = cv2.resize(frame_bgr, (dw, dh), interpolation=cv2.INTER_AREA)
    else:
        dw, dh = w, h
        small = frame_bgr

    detector.setInputSize((dw, dh))
    _, faces = detector.detect(small)
    if faces is None or len(faces) == 0:
        return None

    # Chọn khuôn mặt có diện tích * độ tin cậy cao nhất và ưu tiên gần trung tâm khung hình
    best_row = None
    best_score = -1.0
    for row in faces:
        fx, fy, fw, fh = row[:4]
        conf = float(row[14])
        if conf < 0.52 or fw < 18 or fh < 18:
            continue
        cx_norm = abs((fx + fw * 0.5) / dw - 0.5)
        area_score = (fw * fh) * conf * (1.15 - 0.4 * cx_norm)
        if area_score > best_score:
            best_score = area_score
            best_row = row

    if best_row is None:
        return None

    inv_s = 1.0 / scale
    bbox = np.array(best_row[:4], dtype=np.float32) * inv_s
    kps = np.array(best_row[4:14], dtype=np.float32).reshape(5, 2) * inv_s
    return bbox, kps


def build_wav2lip_crop_box(bbox_xywh: np.ndarray, kps: np.ndarray, img_w: int, img_h: int) -> Tuple[int, int, int, int]:
    """
    Tính hộp cắt chuẩn cho Wav2Lip (ôm sát trán -> dưới cằm một chút để khi ca sĩ mở rộng hàm ngân cao không bị hụt cằm!).
    """
    x, y, w, h = bbox_xywh
    # Đệm thêm 10% dưới cằm (chuẩn pads=[0, 10, 0, 0] của Wav2Lip)
    cx = x + w * 0.5
    y1 = max(0, int(round(y + h * 0.04)))
    y2 = min(img_h, int(round(y + h * 1.10)))
    box_h = max(32, y2 - y1)
    half_w = box_h * 0.46
    x1 = max(0, int(round(cx - half_w)))
    x2 = min(img_w, int(round(cx + half_w)))
    return x1, y1, x2, y2


def build_soft_mouth_mask_96() -> np.ndarray:
    """Mặt nạ elip mờ biên (feather) chỉ hòa trộn vùng mũi dưới + môi + cằm từ Wav2Lip để giữ nguyên 100% mắt/tóc gốc."""
    mask = np.zeros((96, 96), dtype=np.float32)
    yy, xx = np.mgrid[0:96, 0:96].astype(np.float32)
    # Tâm vùng miệng-cằm nằm quanh (x=48, y=71), bán kính ngang 38, dọc 23
    nx = (xx - 48.0) / 39.0
    ny = (yy - 70.0) / 23.5
    dist = np.sqrt(nx * nx + ny * ny)
    mask = np.clip((1.05 - dist) / 0.35, 0.0, 1.0)
    mask[:44, :] = 0.0
    mask = cv2.GaussianBlur(mask, (11, 11), 3.5)
    return mask[:, :, None]


def build_gfpgan_face_mask_512() -> np.ndarray:
    """Mặt nạ hòa trộn mượt 512x512 cho GFPGAN v1.4 (tập trung làm nét sắc sảo vùng miệng, răng, mũi & má)."""
    yy, xx = np.mgrid[0:512, 0:512].astype(np.float32)
    nx = (xx - 256.0) / 185.0
    ny = (yy - 295.0) / 195.0
    dist = np.sqrt(nx * nx + ny * ny)
    mask = np.clip((1.0 - dist) / 0.28, 0.0, 1.0)
    mask = cv2.GaussianBlur(mask, (31, 31), 10.0)
    return mask[:, :, None]


def run_lipsync_job(cfg: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.time()
    ffmpeg_bin = str(cfg["ffmpeg_bin"])
    models_dir = Path(cfg["models_dir"])
    work_dir = Path(cfg["work_dir"])
    work_dir.mkdir(parents=True, exist_ok=True)

    source_media = str(cfg["source_media"])
    audio_path = str(cfg["audio_path"])
    output_mp4 = str(cfg["output_mp4"])
    is_static_image = bool(cfg.get("is_static_image", False))
    ratio = str(cfg.get("ratio") or "9:16")
    fps = float(cfg.get("fps") or 25.0)
    separate_vocals = bool(cfg.get("separate_vocals", True))
    enable_vocal_gate = bool(cfg.get("enable_vocal_gate", True))
    enable_hd_restore = bool(cfg.get("enable_hd_restore", True))
    prefer_gpu = bool(cfg.get("prefer_gpu", True))
    ass_subtitle_path = str(cfg.get("ass_subtitle_path") or "").strip()
    studio_grade_vf = str(cfg.get("studio_grade_vf") or "").strip()

    out_w, out_h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    if cfg.get("preserve_source_res") and not is_static_image:
        cap_probe = cv2.VideoCapture(source_media)
        if cap_probe.isOpened():
            pw = int(cap_probe.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            ph = int(cap_probe.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            if pw >= 256 and ph >= 256:
                out_w = pw - (pw % 2)
                out_h = ph - (ph % 2)
            cap_probe.release()

    yunet_path = str(models_dir / "face_detection_yunet_2023mar.onnx")
    w2l_path = str(models_dir / "wav2lip_gan.onnx")
    gfp_path = str(models_dir / "GFPGANv1.4.onnx")
    mdx_path = str(models_dir / "Kim_Vocal_2.onnx")

    for req_m, label_m in ((yunet_path, "YuNet Face Detector"), (w2l_path, "Wav2Lip-GAN")):
        if not os.path.isfile(req_m):
            raise RuntimeError(f"Thiếu file model {label_m}: {req_m}")

    emit_progress(3.0, "🚀 Đang khởi động Engine GPU CUDA & kiểm tra thời lượng bài nhạc...")

    # 1. Đo thời lượng chính xác của file Audio gốc
    info_aud = sf.info(audio_path) if audio_path.lower().endswith((".wav", ".flac", ".ogg")) else None
    if info_aud and info_aud.duration > 0.2:
        total_dur = float(info_aud.duration)
    else:
        tmp_probe_wav = str(work_dir / "_probe_len.wav")
        subprocess.run(
            [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", audio_path, "-vn", "-ac", "1", "-ar", "16000", tmp_probe_wav],
            check=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=90,
        )
        total_dur = float(sf.info(tmp_probe_wav).duration)
        try:
            os.remove(tmp_probe_wav)
        except Exception:
            pass

    if cfg.get("max_duration_sec") and float(cfg["max_duration_sec"]) > 0.5:
        total_dur = min(total_dur, float(cfg["max_duration_sec"]))

    total_frames = max(int(fps), int(round(total_dur * fps)))

    # 2. Tách lời hát (Vocal Stem) khỏi trống/nhạc nền để miệng ca sĩ không bị méo theo tiếng trống
    vocal_16k_wav = str(work_dir / "vocals_clean_16k.wav")
    if separate_vocals:
        emit_progress(5.0, "🎸 Đang tách riêng giọng hát Ca Sĩ khỏi nhạc đệm bằng AI MDX-Net GPU...")
        _, voc_engine = separate_vocals_mdx_onnx(ffmpeg_bin, audio_path, mdx_path, vocal_16k_wav, prefer_gpu=prefer_gpu)
    else:
        subprocess.run(
            [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-t", f"{total_dur:.3f}", "-i", audio_path, "-vn", "-ac", "1", "-ar", "16000", vocal_16k_wav],
            check=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=90,
        )
        voc_engine = "Direct Audio 16kHz"

    emit_progress(19.0, "🎼 Đang phân tích phổ âm Mel-Spectrogram 80 dải tần & Cổng ngắt lời Intro/Giang tấu...")
    mel_chunks, gate_weights, beat_env = compute_wav2lip_mel_and_gate(
        vocal_16k_wav, fps=fps, total_frames=total_frames, enable_vocal_gate=enable_vocal_gate
    )

    # 3. Nạp các phiên ONNX trên GPU RTX
    emit_progress(22.0, "⚡ Đang nạp Model Wav2Lip-GAN & GFPGAN v1.4 lên VRAM Card Rời...")
    detector = cv2.FaceDetectorYN.create(yunet_path, "", (320, 320), 0.5, 0.3, 5000)
    w2l_sess, active_prov = create_ort_session(w2l_path, prefer_gpu=prefer_gpu)
    gfp_sess: Optional[ort.InferenceSession] = None
    if enable_hd_restore and os.path.isfile(gfp_path) and os.path.getsize(gfp_path) > 1_000_000:
        gfp_sess, _ = create_ort_session(gfp_path, prefer_gpu=prefer_gpu)

    prov_short = "GPU CUDA RTX" if "CUDA" in active_prov else active_prov.replace("ExecutionProvider", "")

    # 4. Chuẩn bị nguồn hình ảnh / video khung hình
    static_bgr: Optional[np.ndarray] = None
    static_kps: Optional[np.ndarray] = None
    src_video_frames: List[np.ndarray] = []
    cap_stream: Optional[cv2.VideoCapture] = None

    if is_static_image:
        # Đọc hỗ trợ đường dẫn tiếng Việt Unicode trên Windows
        raw_bytes = np.fromfile(source_media, dtype=np.uint8)
        static_bgr = cv2.imdecode(raw_bytes, cv2.IMREAD_COLOR)
        if static_bgr is None:
            raise RuntimeError("Không đọc được file ảnh ca sĩ đầu vào.")
        det_init = detect_primary_face_yunet(detector, static_bgr, det_scale_max=960)
        if det_init is None:
            raise RuntimeError("Không tìm thấy khuôn mặt rõ ràng trong bức ảnh đã chọn! Vui lòng chọn ảnh ca sĩ nhìn thẳng hoặc nghiêng nhẹ rõ mặt.")
        _, static_kps = det_init
    else:
        cap = cv2.VideoCapture(source_media)
        if not cap.isOpened():
            raise RuntimeError("Không mở được file Video nền đầu vào.")
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        src_cnt = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        # Nếu clip nền ngắn (VD: clip 5-10s từ Muse I2V dùng lặp Ping-Pong cho bài nhạc dài), nạp vào RAM để lặp xuôi-ngược siêu mượt không giật!
        if 0 < src_cnt <= 450:
            while len(src_video_frames) < 450:
                ok_f, frm = cap.read()
                if not ok_f or frm is None:
                    break
                # Chuẩn hóa kích thước khớp out_w x out_h
                fh, fw = frm.shape[:2]
                if fw != out_w or fh != out_h:
                    scale_f = max(out_w / float(fw), out_h / float(fh))
                    rw, rh = int(round(fw * scale_f)), int(round(fh * scale_f))
                    resized = cv2.resize(frm, (rw, rh), interpolation=cv2.INTER_AREA if scale_f < 1.0 else cv2.INTER_LINEAR)
                    x0 = max(0, (rw - out_w) // 2)
                    y0 = max(0, (rh - out_h) // 2)
                    frm = resized[y0 : y0 + out_h, x0 : x0 + out_w].copy()
                src_video_frames.append(frm)
            cap.release()
            if not src_video_frames:
                raise RuntimeError("Video nền không có khung hình hợp lệ.")
        else:
            cap_stream = cap

    # 5. Mở luồng ghi FFmpeg H.264 NVENC / libx264 trực tiếp qua stdin (không tốn hàng chục GB ảnh tạm trên ổ cứng!)
    raw_vid_mp4 = str(work_dir / "_lipsync_visual.mp4")
    enc_candidates = [
        ["-c:v", "h264_nvenc", "-preset", "p3", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"],
        ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"],
    ]
    chosen_enc = enc_candidates[1]
    if "CUDA" in active_prov:
        p_test = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1:r=25", "-frames:v", "1", *enc_candidates[0], "-f", "null", "-"],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
        )
        if p_test.returncode == 0:
            chosen_enc = enc_candidates[0]

    vf_post_parts: List[str] = []
    if studio_grade_vf:
        vf_post_parts.append(studio_grade_vf.lstrip(","))
    if ass_subtitle_path and os.path.isfile(ass_subtitle_path):
        # Copy file .ass vào work_dir để tránh lỗi dấu hai chấm ổ đĩa Windows trong filter ass=...
        local_ass_name = "_burn_lyrics.ass"
        local_ass_full = work_dir / local_ass_name
        if Path(ass_subtitle_path).resolve() != local_ass_full.resolve():
            local_ass_full.write_bytes(Path(ass_subtitle_path).read_bytes())
        fonts_dir = cfg.get("fonts_dir")
        if fonts_dir and os.path.isdir(str(fonts_dir)):
            local_fonts = work_dir / "_fonts"
            local_fonts.mkdir(exist_ok=True)
            for fn in os.listdir(str(fonts_dir)):
                if fn.lower().endswith((".ttf", ".otf")):
                    dst_f = local_fonts / fn
                    if not dst_f.exists():
                        dst_f.write_bytes((Path(str(fonts_dir)) / fn).read_bytes())
            vf_post_parts.append(f"ass={local_ass_name}:fontsdir=_fonts")
        else:
            vf_post_parts.append(f"ass={local_ass_name}")

    vf_arg = ["-vf", ",".join(vf_post_parts)] if vf_post_parts else []

    ff_err_log = work_dir / "_ffmpeg_enc.log"
    ff_err_fh = open(ff_err_log, "wb")
    ff_writer = subprocess.Popen(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "bgr24",
            "-s", f"{out_w}x{out_h}",
            "-r", f"{fps:.3f}",
            "-i", "-",
            *vf_arg,
            *chosen_enc,
            "-an",
            raw_vid_mp4,
        ],
        cwd=str(work_dir.resolve()),
        stdin=subprocess.PIPE,
        stderr=ff_err_fh,
        creationflags=_CREATE_NO_WINDOW,
    )

    mouth_mask_96 = build_soft_mouth_mask_96()
    gfp_mask_512 = build_gfpgan_face_mask_512()
    ema_bbox: Optional[np.ndarray] = None
    ema_kps: Optional[np.ndarray] = None
    sung_frames_count = 0
    silent_frames_count = 0

    def _fetch_base_frame(f_idx: int) -> np.ndarray:
        if is_static_image and static_bgr is not None:
            return synthesize_natural_blink_and_sway(
                static_bgr, static_kps, f_idx, fps, out_w, out_h, beat_val=float(beat_env[f_idx])
            )
        if src_video_frames:
            n_src = len(src_video_frames)
            if n_src == 1:
                return src_video_frames[0].copy()
            # Ping-pong loop (0 -> N-1 -> 1) giúp clip Muse 10s lặp xuyên suốt bài hát 4 phút không bao giờ bị giật khung!
            period = 2 * (n_src - 1)
            pos = f_idx % period
            pick = pos if pos < n_src else (period - pos)
            return src_video_frames[pick].copy()
        assert cap_stream is not None
        ok_r, frm = cap_stream.read()
        if not ok_r or frm is None:
            cap_stream.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok_r, frm = cap_stream.read()
        if frm is None:
            return np.zeros((out_h, out_w, 3), dtype=np.uint8)
        fh, fw = frm.shape[:2]
        if fw != out_w or fh != out_h:
            scale_f = max(out_w / float(fw), out_h / float(fh))
            rw, rh = int(round(fw * scale_f)), int(round(fh * scale_f))
            resized = cv2.resize(frm, (rw, rh), interpolation=cv2.INTER_LINEAR)
            x0 = max(0, (rw - out_w) // 2)
            y0 = max(0, (rh - out_h) // 2)
            frm = resized[y0 : y0 + out_h, x0 : x0 + out_w]
        return frm

    batch_size = 8
    try:
        for b_start in range(0, total_frames, batch_size):
            b_end = min(total_frames, b_start + batch_size)
            batch_frames: List[np.ndarray] = []
            batch_gates: List[float] = []
            batch_boxes: List[Optional[Tuple[int, int, int, int]]] = []
            batch_kps_list: List[Optional[np.ndarray]] = []
            active_sub_indices: List[int] = []
            w2l_sources: List[np.ndarray] = []
            w2l_targets: List[np.ndarray] = []
            orig_crops_96: List[np.ndarray] = []

            for f_i in range(b_start, b_end):
                frm = _fetch_base_frame(f_i)
                g_val = float(gate_weights[f_i])
                batch_frames.append(frm)
                batch_gates.append(g_val)

                # Nếu đang trong đoạn Intro / Giang tấu không lời (gate <= 0.03) -> giữ nguyên 100% mặt ngậm miệng gốc siêu nét!
                if g_val <= 0.03:
                    silent_frames_count += 1
                    batch_boxes.append(None)
                    batch_kps_list.append(None)
                    continue

                # Nhận diện khuôn mặt (mỗi 2 frame trên video để vừa siêu nhanh vừa bám sát chuyển động đầu)
                det_res = None
                if ema_bbox is None or (f_i % 2 == 0):
                    det_res = detect_primary_face_yunet(detector, frm)

                if det_res is not None:
                    cur_bbox, cur_kps = det_res
                    if ema_bbox is None:
                        ema_bbox = cur_bbox
                        ema_kps = cur_kps
                    else:
                        ema_bbox = 0.65 * ema_bbox + 0.35 * cur_bbox
                        ema_kps = 0.65 * ema_kps + 0.35 * cur_kps

                if ema_bbox is None or ema_kps is None:
                    batch_boxes.append(None)
                    batch_kps_list.append(None)
                    continue

                x1, y1, x2, y2 = build_wav2lip_crop_box(ema_bbox, ema_kps, out_w, out_h)
                if (x2 - x1) < 24 or (y2 - y1) < 24:
                    batch_boxes.append(None)
                    batch_kps_list.append(None)
                    continue

                crop_bgr = frm[y1:y2, x1:x2]
                crop_96 = cv2.resize(crop_bgr, (96, 96), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
                masked_96 = crop_96.copy()
                masked_96[48:, :, :] = 0.0

                target_6ch = np.concatenate(
                    [np.transpose(masked_96, (2, 0, 1)), np.transpose(crop_96, (2, 0, 1))],
                    axis=0,
                )  # (6, 96, 96)

                local_idx = f_i - b_start
                active_sub_indices.append(local_idx)
                batch_boxes.append((x1, y1, x2, y2))
                batch_kps_list.append(ema_kps.copy())
                w2l_sources.append(mel_chunks[f_i])
                w2l_targets.append(target_6ch)
                orig_crops_96.append(crop_96)
                sung_frames_count += 1

            # Chạy Batch Wav2Lip-GAN trên GPU RTX 3060
            if active_sub_indices:
                src_arr = np.stack(w2l_sources, axis=0).astype(np.float32)  # (B, 1, 80, 16)
                tgt_arr = np.stack(w2l_targets, axis=0).astype(np.float32)  # (B, 6, 96, 96)
                gen_out = w2l_sess.run(None, {"source": src_arr, "target": tgt_arr})[0]  # (B, 3, 96, 96)

                for k_sub, loc_i in enumerate(active_sub_indices):
                    frm = batch_frames[loc_i]
                    box = batch_boxes[loc_i]
                    kps = batch_kps_list[loc_i]
                    g_alpha = batch_gates[loc_i]
                    if box is None:
                        continue
                    x1, y1, x2, y2 = box
                    cw, ch = x2 - x1, y2 - y1

                    pred_96 = np.transpose(np.clip(gen_out[k_sub], 0.0, 1.0), (1, 2, 0))  # (96, 96, 3) BGR
                    orig_96 = orig_crops_96[k_sub]
                    eff_mask_96 = mouth_mask_96 * g_alpha
                    blended_96 = (pred_96 * eff_mask_96 + orig_96 * (1.0 - eff_mask_96)) * 255.0
                    blended_crop = cv2.resize(blended_96.astype(np.uint8), (cw, ch), interpolation=cv2.INTER_CUBIC)

                    # Hòa trộn biên mượt vào khung hình chính
                    mask_full_crop = cv2.resize(eff_mask_96[:, :, 0], (cw, ch), interpolation=cv2.INTER_LINEAR)[:, :, None]
                    roi = frm[y1:y2, x1:x2].astype(np.float32)
                    frm[y1:y2, x1:x2] = np.clip(blended_crop.astype(np.float32) * mask_full_crop + roi * (1.0 - mask_full_crop), 0, 255).astype(np.uint8)

                    # Làm nét siêu phân giải răng, môi & da mặt bằng GFPGAN v1.4 (512x512) trên GPU
                    if gfp_sess is not None and kps is not None:
                        M_align, _ = cv2.estimateAffinePartial2D(kps.astype(np.float32), FFHQ_5PTS, method=cv2.LMEDS)
                        if M_align is not None:
                            aligned_bgr = cv2.warpAffine(frm, M_align, (512, 512), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
                            aligned_rgb = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
                            gfp_in = np.transpose((aligned_rgb - 0.5) / 0.5, (2, 0, 1))[None, ...].astype(np.float32)
                            gfp_out = gfp_sess.run(None, {"input": gfp_in})[0][0]
                            restored_rgb = np.clip((np.transpose(gfp_out, (1, 2, 0)) + 1.0) * 0.5, 0.0, 1.0) * 255.0
                            restored_bgr = cv2.cvtColor(restored_rgb.astype(np.uint8), cv2.COLOR_RGB2BGR)

                            # Chỉ tính phép chiếu ngược GFPGAN trực tiếp trên hộp bao quanh mặt (nhanh gấp 6 lần & sạch viền 100%)!
                            pad_m = int(max(cw, ch) * 0.38)
                            rx1, ry1 = max(0, x1 - pad_m), max(0, y1 - pad_m)
                            rx2, ry2 = min(out_w, x2 + pad_m), min(out_h, y2 + pad_m)
                            rw_roi, rh_roi = rx2 - rx1, ry2 - ry1
                            if rw_roi >= 16 and rh_roi >= 16:
                                M_roi = M_align.copy()
                                M_roi[0, 2] = M_align[0, 0] * rx1 + M_align[0, 1] * ry1 + M_align[0, 2]
                                M_roi[1, 2] = M_align[1, 0] * rx1 + M_align[1, 1] * ry1 + M_align[1, 2]
                                inv_face_roi = cv2.warpAffine(
                                    restored_bgr, M_roi, (rw_roi, rh_roi), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
                                )
                                inv_mask_roi = cv2.warpAffine(
                                    gfp_mask_512[:, :, 0], M_roi, (rw_roi, rh_roi), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0
                                )
                                m_sub = (inv_mask_roi * min(1.0, 0.35 + 0.65 * g_alpha))[:, :, None]
                                f_sub = frm[ry1:ry2, rx1:rx2].astype(np.float32)
                                r_sub = inv_face_roi.astype(np.float32)
                                frm[ry1:ry2, rx1:rx2] = np.clip(r_sub * m_sub + f_sub * (1.0 - m_sub), 0, 255).astype(np.uint8)

            # Đẩy các khung hình đã xử lý thẳng xuống FFmpeg Encoder
            assert ff_writer.stdin is not None
            for frm in batch_frames:
                ff_writer.stdin.write(frm.tobytes())

            if (b_start // batch_size) % 3 == 0 or b_end == total_frames:
                elapsed = max(0.1, time.time() - t0)
                cur_fps_speed = round(b_end / elapsed, 1)
                pct_now = 25.0 + 68.0 * (b_end / float(total_frames))
                emit_progress(
                    pct_now,
                    f"🎤 GPU {prov_short} đang nhép môi Ca Sĩ & làm nét HD: {b_end}/{total_frames} frame ({cur_fps_speed} fps)...",
                )
    finally:
        if cap_stream is not None:
            cap_stream.release()
        if ff_writer.stdin:
            try:
                ff_writer.stdin.close()
            except Exception:
                pass
        rc = ff_writer.wait(timeout=180)
        try:
            ff_err_fh.close()
        except Exception:
            pass
        ff_stderr = ff_err_log.read_text(encoding="utf-8", errors="ignore") if ff_err_log.is_file() else ""
        if rc != 0 or not os.path.isfile(raw_vid_mp4):
            raise RuntimeError(f"Lỗi FFmpeg mã hóa hình ảnh Lip-Sync: {ff_stderr[-350:]}")

    # 6. Ghép luồng âm thanh Stereo AAC 320kbps gốc vào file MP4 hoàn chỉnh
    emit_progress(95.0, "🎧 Đang lồng nhạc Stereo AAC 320kbps chuẩn phòng thu vào Video Ca Sĩ...")
    Path(output_mp4).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", raw_vid_mp4,
            "-i", audio_path,
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-ar", "48000", "-b:a", "320k",
            "-t", f"{total_dur:.3f}",
            "-movflags", "+faststart",
            output_mp4,
        ],
        check=True,
        creationflags=_CREATE_NO_WINDOW,
        timeout=180,
    )

    try:
        os.remove(raw_vid_mp4)
        os.remove(vocal_16k_wav)
    except Exception:
        pass

    total_elapsed = round(time.time() - t0, 1)
    emit_progress(100.0, f"🎉 Hoàn tất MV Ca Sĩ Hát Khớp Miệng ({round(total_dur, 1)}s) trong {total_elapsed}s!")
    return {
        "ok": True,
        "output_mp4": output_mp4,
        "duration": round(total_dur, 2),
        "frames": total_frames,
        "sung_frames": sung_frames_count,
        "silent_frames": silent_frames_count,
        "provider": active_prov,
        "vocal_engine": voc_engine,
        "elapsed_sec": total_elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-json", required=True, help="Path to JSON job specification")
    args = parser.parse_args()

    job_path = Path(args.job_json)
    cfg = json.loads(job_path.read_text(encoding="utf-8"))
    try:
        res = run_lipsync_job(cfg)
        print("RESULT:" + json.dumps(res, ensure_ascii=False), flush=True)
    except Exception as exc:
        err_obj = {"ok": False, "error": str(exc), "trace": traceback.format_exc()[-800:]}
        print("RESULT:" + json.dumps(err_obj, ensure_ascii=False), flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
