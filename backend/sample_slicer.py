from __future__ import annotations

import base64
import io
import wave
from typing import Any, Dict, List

import numpy as np
import soundfile as sf

from .dsp_audio import encode_16bit_pcm_wav, resample_linear


def slice_recording_by_silence(
    audio_bytes: bytes,
    threshold_db: float = -42.0,
    min_gap_ms: float = 180.0,
    start_note: int = 36,
    fade_out_ms: float = 5.0,
    target_peak_db: float = -1.0,
    prefix: str = "Hit",
) -> Dict[str, Any]:
    """
    Analyze a multi-hit recording (WAV/AIFF) using RMS energy threshold + minimum silence gap,
    slice into individual drum hits, apply 5ms fade-out, peak-normalize to -1.0 dBFS,
    and map sequentially starting at start_note (default C1 = 36).
    """
    samples, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=False)
    mono = np.mean(samples, axis=1) if samples.ndim == 2 else samples
    if len(mono) == 0:
        return {"slices": [], "sample_rate": sr}

    if sr != 44100:
        mono = resample_linear(mono, sr, 44100)
        sr = 44100

    win = max(64, int(sr * 0.005))  # 5ms RMS window
    thresh_amp = 10.0 ** (threshold_db / 20.0)
    min_gap_samples = int((min_gap_ms / 1000.0) * sr)

    # Compute boolean active mask over 5ms frames
    n_frames = len(mono) // win
    active = np.zeros(n_frames, dtype=bool)
    for i in range(n_frames):
        seg = mono[i * win:(i + 1) * win]
        rms = float(np.sqrt(np.mean(seg ** 2)))
        active[i] = rms >= thresh_amp

    # Group active regions bridging gaps shorter than min_gap_ms
    gap_frames = max(1, min_gap_samples // win)
    regions: List[tuple[int, int]] = []
    in_seg = False
    seg_start = 0
    silent_run = 0
    last_active = 0

    for i, act in enumerate(active):
        if act:
            if not in_seg:
                in_seg = True
                seg_start = max(0, i * win - int(0.002 * sr))
            last_active = (i + 1) * win
            silent_run = 0
        elif in_seg:
            silent_run += 1
            if silent_run >= gap_frames:
                regions.append((seg_start, min(len(mono), last_active + int(0.005 * sr))))
                in_seg = False
                silent_run = 0
    if in_seg:
        regions.append((seg_start, min(len(mono), last_active + int(0.005 * sr))))

    target_amp = 10.0 ** (target_peak_db / 20.0)
    fade_samples = max(1, int((fade_out_ms / 1000.0) * sr))
    slices: List[Dict[str, Any]] = []

    for idx, (s0, s1) in enumerate(regions):
        if s1 - s0 < int(0.01 * sr):
            continue
        note = start_note + len(slices)
        if note > 96:
            break
        chunk = mono[s0:s1].copy()
        # 5ms linear fade-out at tail to prevent clicks
        f_len = min(fade_samples, len(chunk))
        chunk[-f_len:] *= np.linspace(1.0, 0.0, f_len, dtype=np.float32)

        peak = float(np.max(np.abs(chunk)))
        if peak > 1e-6:
            chunk *= target_amp / peak

        wav_bytes = encode_16bit_pcm_wav(chunk, sr=44100, channels=1)
        slices.append({
            "index": len(slices) + 1,
            "note": note,
            "name": f"{prefix}_{len(slices) + 1:02d}",
            "duration_ms": round((len(chunk) / 44100.0) * 1000.0, 1),
            "wav_base64": base64.b64encode(wav_bytes).decode("ascii"),
        })

    return {"slices": slices, "sample_rate": 44100}
