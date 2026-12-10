from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import soundfile as sf

from .dsp_audio import encode_16bit_pcm_wav, resample_linear


TONE_CACHE_DIR = Path.home() / ".psr_sx900_studio" / "tone_cache"
TONE_CONFIG_PATH = Path.home() / ".psr_sx900_studio" / "tone_config.json"
SUPPORTED_EXTS = {".wav", ".aiff", ".aif", ".mp3"}


def get_configured_tone_folder() -> Optional[str]:
    if TONE_CONFIG_PATH.exists():
        try:
            cfg = json.loads(TONE_CONFIG_PATH.read_text(encoding="utf-8"))
            p = cfg.get("folder")
            if p and Path(p).is_dir():
                return str(p)
        except Exception:
            pass
    return None


def set_configured_tone_folder(folder_path: str) -> None:
    TONE_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    TONE_CONFIG_PATH.write_text(json.dumps({"folder": str(folder_path)}, indent=2), encoding="utf-8")


def scan_tone_folder(folder_path: str | Path) -> Dict[str, Any]:
    """
    Recursively scan folder_path for .wav, .aiff, .aif, and .mp3 files,
    preserving subfolder names as categories.
    """
    root = Path(folder_path).expanduser().resolve()
    if not root.is_dir():
        return {"folder": str(root), "categories": [], "tones": [], "error": "Folder does not exist"}

    set_configured_tone_folder(str(root))
    tones: List[Dict[str, Any]] = []
    categories_set = set()

    for dirpath, _, filenames in os.walk(root):
        dp = Path(dirpath)
        rel = dp.relative_to(root)
        category = str(rel) if str(rel) != "." else "Root"
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            fp = dp / fn
            ext = fp.suffix.lower()
            if ext not in SUPPORTED_EXTS:
                continue
            categories_set.add(category)
            tid = hashlib.sha1(str(fp).encode("utf-8")).hexdigest()[:12]
            tones.append({
                "id": tid,
                "name": fn,
                "label": fp.stem.replace("_", " ").strip(),
                "category": category,
                "ext": ext,
                "path": str(fp),
            })

    tones.sort(key=lambda t: (t["category"].lower(), t["name"].lower()))
    return {
        "folder": str(root),
        "categories": sorted(categories_set, key=lambda c: (c != "Root", c.lower())),
        "tones": tones,
    }


def convert_to_wav_44k16(file_path: str | Path, cache_dir: Path = TONE_CACHE_DIR) -> bytes:
    """
    Convert any .wav, .aiff, .aif, or .mp3 into a cached 44.1 kHz / 16-bit PCM .wav.
    Uses soundfile/numpy for WAV/AIFF and macOS /usr/bin/afconvert for MP3 (or fallback).
    """
    src = Path(file_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Tone file not found: {src}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    st = src.stat()
    key = hashlib.sha256(f"{src}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()[:24]
    cached_wav = cache_dir / f"{key}.wav"
    if cached_wav.exists() and cached_wav.stat().st_size > 44:
        return cached_wav.read_bytes()

    ext = src.suffix.lower()
    if ext in (".wav", ".aiff", ".aif"):
        try:
            samples, sr = sf.read(str(src), dtype="float32", always_2d=False)
            if sr != 44100:
                samples = resample_linear(samples, sr, 44100)
            nch = 2 if (samples.ndim == 2 and samples.shape[1] >= 2) else 1
            wav_bytes = encode_16bit_pcm_wav(samples, sr=44100, channels=nch)
            cached_wav.write_bytes(wav_bytes)
            return wav_bytes
        except Exception:
            pass

    # Use macOS built-in afconvert for MP3 or fallback
    af_bin = "/usr/bin/afconvert"
    if Path(af_bin).exists():
        subprocess.run(
            [af_bin, "-f", "WAVE", "-d", "LEI16@44100", str(src), str(cached_wav)],
            check=True,
            capture_output=True,
        )
        if cached_wav.exists() and cached_wav.stat().st_size > 44:
            return cached_wav.read_bytes()

    raise RuntimeError(f"Unable to convert audio file to 44.1kHz 16-bit WAV: {src}")
