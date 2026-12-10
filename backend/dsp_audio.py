from __future__ import annotations

import base64
import io
import wave
from typing import Any, Dict, List, Tuple

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks

from .models import AudioWavEntry, MidiNoteEvent


def read_wav_bytes(wav_bytes: bytes) -> Tuple[np.ndarray, int]:
    """Read WAV bytes into float32 mono/stereo array normalized to [-1, 1] and sample rate."""
    buf = io.BytesIO(wav_bytes)
    with wave.open(buf, "rb") as wf:
        sr = wf.getframerate()
        n_ch = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())

    if sampwidth == 2:
        arr = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 1:
        arr = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 4:
        arr = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        arr = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

    if n_ch > 1:
        arr = arr.reshape(-1, n_ch)
    return arr, sr


def encode_16bit_pcm_wav(samples: np.ndarray, sr: int = 44100, channels: int = 2) -> bytes:
    """Convert float32 array [-1, 1] to 44.1 kHz / 16-bit PCM WAV bytes."""
    clipped = np.clip(samples, -1.0, 1.0)
    if clipped.ndim == 1 and channels == 2:
        clipped = np.column_stack([clipped, clipped])
    elif clipped.ndim == 2 and channels == 1:
        clipped = np.mean(clipped, axis=1)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def resample_linear(samples: np.ndarray, orig_sr: int, target_sr: int = 44100) -> np.ndarray:
    if orig_sr == target_sr or len(samples) == 0:
        return samples
    ratio = target_sr / float(orig_sr)
    new_len = max(1, int(round(len(samples) * ratio)))
    old_idx = np.linspace(0, len(samples) - 1, num=len(samples))
    new_idx = np.linspace(0, len(samples) - 1, num=new_len)
    if samples.ndim == 1:
        return np.interp(new_idx, old_idx, samples).astype(np.float32)
    cols = [np.interp(new_idx, old_idx, samples[:, c]) for c in range(samples.shape[1])]
    return np.column_stack(cols).astype(np.float32)


def prep_yem_wav(wav_bytes: bytes, target_peak_db: float = -0.5, silence_thresh_db: float = -50.0) -> bytes:
    """
    Prepare a WAV sample for Yamaha Expansion Manager (YEM):
    - Trim leading/trailing silence
    - Peak normalize to target_peak_db
    - Resample to 44.1 kHz / 16-bit PCM
    """
    samples, sr = read_wav_bytes(wav_bytes)
    mono = np.mean(samples, axis=1) if samples.ndim == 2 else samples
    thresh = 10.0 ** (silence_thresh_db / 20.0)
    above = np.where(np.abs(mono) > thresh)[0]
    if len(above) > 0:
        start = max(0, int(above[0]) - int(0.002 * sr))
        end = min(len(samples), int(above[-1]) + int(0.01 * sr))
        samples = samples[start:end]

    peak = float(np.max(np.abs(samples))) if len(samples) > 0 else 0.0
    if peak > 1e-6:
        target_amp = 10.0 ** (target_peak_db / 20.0)
        samples = samples * (target_amp / peak)

    if sr != 44100:
        samples = resample_linear(samples, sr, 44100)
    out_ch = 2 if samples.ndim == 2 and samples.shape[1] >= 2 else 1
    return encode_16bit_pcm_wav(samples, 44100, out_ch)


def detect_transients_spnt(wav_bytes: bytes, sensitivity: float = 0.25, min_gap_ms: float = 65.0) -> Dict[str, Any]:
    """
    Detect audio transients for Yamaha Audio Style SPnt slice points.
    Returns slice_points (sample indices), waveform preview peaks, and duration.
    """
    samples, sr = read_wav_bytes(wav_bytes)
    mono = np.mean(samples, axis=1) if samples.ndim == 2 else samples
    if len(mono) == 0:
        return {"sample_rate": sr, "slice_points": [0], "waveform": [], "duration_sec": 0.0}

    # Short-time energy envelope
    hop = max(64, int(sr * 0.005))  # 5ms hop
    win = hop * 2
    env = []
    for i in range(0, max(1, len(mono) - win), hop):
        env.append(float(np.sqrt(np.mean(mono[i:i + win] ** 2))))
    env_arr = np.array(env, dtype=np.float32)
    diff = np.maximum(0.0, np.diff(env_arr, prepend=0.0))
    max_d = float(np.max(diff)) if len(diff) > 0 else 1.0
    if max_d > 0:
        diff /= max_d

    min_dist = max(1, int((min_gap_ms / 1000.0) * sr / hop))
    peaks, _ = find_peaks(diff, height=max(0.05, min(0.9, sensitivity)), distance=min_dist)
    slice_points = [0] + [int(p * hop) for p in peaks if int(p * hop) > 0]

    # Downsampled waveform for UI canvas (200 points)
    step = max(1, len(mono) // 200)
    wf_preview = [round(float(np.max(np.abs(mono[i:i + step]))), 4) for i in range(0, len(mono), step)][:200]

    return {
        "sample_rate": sr,
        "slice_points": slice_points,
        "waveform": wf_preview,
        "duration_sec": round(len(mono) / float(sr), 3),
    }


def audio_to_midi_drums(
    wav_bytes: bytes,
    bpm: float = 120.0,
    channel: int = 9,
    sensitivity: float = 0.25,
) -> List[MidiNoteEvent]:
    """
    Extract quantized MIDI drum hits (Kick=36, Snare=38, Hat=42) from an audio drum loop.
    """
    samples, sr = read_wav_bytes(wav_bytes)
    mono = np.mean(samples, axis=1) if samples.ndim == 2 else samples
    if len(mono) < 512:
        return []

    trans = detect_transients_spnt(wav_bytes, sensitivity=sensitivity)
    slices = trans["slice_points"]

    # Bandpass/lowpass/highpass filters for spectral classification
    nyq = 0.5 * sr
    b_low, a_low = butter(2, min(0.95, 160.0 / nyq), btype="low")
    b_mid, a_mid = butter(2, [min(0.9, 200.0 / nyq), min(0.95, 2500.0 / nyq)], btype="band")
    b_hi, a_hi = butter(2, min(0.95, 4500.0 / nyq), btype="high")

    low_sig = filtfilt(b_low, a_low, mono)
    mid_sig = filtfilt(b_mid, a_mid, mono)
    hi_sig = filtfilt(b_hi, a_hi, mono)

    ticks_per_sec = (bpm / 60.0) * 480.0
    grid = 120  # 1/16 note quantization at 480 PPQN

    notes: List[MidiNoteEvent] = []
    for idx, sp in enumerate(slices):
        end = slices[idx + 1] if idx + 1 < len(slices) else min(len(mono), sp + int(0.15 * sr))
        end = min(end, sp + int(0.08 * sr))
        if end <= sp:
            continue
        e_low = float(np.sqrt(np.mean(low_sig[sp:end] ** 2)))
        e_mid = float(np.sqrt(np.mean(mid_sig[sp:end] ** 2)))
        e_hi = float(np.sqrt(np.mean(hi_sig[sp:end] ** 2)))
        total = e_low + e_mid + e_hi + 1e-9

        if e_low / total > 0.45:
            midi_note = 36  # Kick
        elif e_hi / total > 0.42:
            midi_note = 42  # Closed Hi-Hat
        else:
            midi_note = 38  # Snare / Tabla

        raw_tick = int(round((sp / float(sr)) * ticks_per_sec))
        q_tick = int(round(raw_tick / float(grid))) * grid
        peak = float(np.max(np.abs(mono[sp:end])))
        vel = max(45, min(127, int(round(peak * 127.0))))
        notes.append(MidiNoteEvent(tick=q_tick, channel=channel, note=midi_note, velocity=vel, duration=120))

    return notes


def build_audio_wav_entry(wav_bytes: bytes, section: str, name: str, bpm: float) -> AudioWavEntry:
    prepped = prep_yem_wav(wav_bytes)
    trans = detect_transients_spnt(prepped)
    buf = io.BytesIO(prepped)
    with wave.open(buf, "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        bits = wf.getsampwidth() * 8
        raw_pcm = wf.readframes(wf.getnframes())
    return AudioWavEntry(
        section=section,
        name=name,
        sample_rate=sr,
        channels=ch,
        bits_per_sample=bits,
        bpm=bpm,
        slice_points=trans["slice_points"],
        pcm_base64=base64.b64encode(raw_pcm).decode("ascii"),
    )
