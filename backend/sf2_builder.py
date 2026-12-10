from __future__ import annotations

import base64
import io
import json
import struct
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .tone_library import convert_to_wav_44k16


CUSTOM_KITS_DIR = Path.home() / ".psr_sx900_studio" / "custom_kits"


def _even_chunk(tag: bytes, payload: bytes) -> bytes:
    if len(payload) % 2 == 1:
        payload += b"\x00"
    return tag + struct.pack("<I", len(payload)) + payload


def _list_chunk(list_type: bytes, inner: bytes) -> bytes:
    payload = list_type + inner
    return b"LIST" + struct.pack("<I", len(payload)) + payload


def _read_wav_mono_16(wav_bytes: bytes) -> Tuple[np.ndarray, int]:
    """Decode WAV bytes into 16-bit signed mono little-endian numpy array and sample rate."""
    buf = io.BytesIO(wav_bytes)
    with wave.open(buf, "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())

    if sw == 2:
        arr = np.frombuffer(frames, dtype="<i2").astype(np.float32)
    elif sw == 1:
        arr = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) * 256.0
    else:
        arr = np.frombuffer(frames, dtype="<i2").astype(np.float32)

    if nch > 1:
        arr = arr.reshape(-1, nch).mean(axis=1)
    return np.clip(arr, -32768.0, 32767.0).astype("<i2"), sr


def build_sf2_drum_kit(
    kit_name: str,
    zones: List[Dict[str, Any]],
    preset_num: int = 0,
    bank_num: int = 128,
) -> bytes:
    """
    Pure-Python RIFF sfbk (.SF2 v2.01) Drum Kit Builder for Yamaha Expansion Manager (YEM).
    Configures Bank 128 (Percussion) and writes 46 zero-sample padding after each sample.
    Each zone dict expects: note, name, wav_base64, root_note (opt), pan (opt 0..127), choke_group (opt).
    """
    if not zones:
        raise ValueError("At least one drum zone with a WAV sample is required to build an .SF2")

    smpl_buf = bytearray()
    shdr_records: List[bytes] = []
    igen_records: List[Tuple[int, int]] = []
    ibag_records: List[Tuple[int, int]] = []

    sample_cursor = 0  # in 16-bit samples
    valid_zones = [z for z in zones if z.get("wav_base64") or z.get("source_path")]
    if not valid_zones:
        raise ValueError("No valid WAV payloads or source paths found in zones")

    for idx, z in enumerate(valid_zones):
        note = max(0, min(127, int(z.get("midi_note", z.get("note", 36)))))
        root_note = max(0, min(127, int(z.get("root_note", note))))
        raw_pan = int(z.get("pan", 0))
        # Support both -64..+63 (0 center) and 0..127 (64 center if > 63)
        pan_signed = raw_pan if -64 <= raw_pan <= 63 else (raw_pan - 64)
        vol = max(0, min(127, int(z.get("volume", 127))))
        choke = max(0, min(15, int(z.get("choke_group", 0))))
        lbl = str(z.get("label") or z.get("name") or f"Key_{note}")
        sname = lbl[:20].encode("ascii", errors="replace").ljust(20, b"\x00")

        if z.get("wav_base64"):
            wav_bytes = base64.b64decode(z["wav_base64"])
        else:
            wav_bytes = convert_to_wav_44k16(z["source_path"])
        pcm, sr = _read_wav_mono_16(wav_bytes)
        n_samples = len(pcm)
        if n_samples == 0:
            pcm = np.zeros(128, dtype="<i2")
            n_samples = 128

        start = sample_cursor
        end = start + n_samples
        smpl_buf.extend(pcm.tobytes())
        # SF2 v2.01 spec: 46 zero-sample padding after each sample
        smpl_buf.extend(b"\x00" * (46 * 2))
        sample_cursor = end + 46

        shdr_records.append(
            struct.pack(
                "<20sIIIIIBbHH",
                sname,
                start,
                end,
                start,
                end - 1,
                sr,
                root_note,
                0,
                0,
                1,  # monoSample
            )
        )

        ibag_records.append((len(igen_records), 0))
        # keyRange (oper 43)
        igen_records.append((43, note | (note << 8)))
        # velRange (oper 44)
        igen_records.append((44, 1 | (127 << 8)))
        # overridingRootKey (oper 58)
        igen_records.append((58, root_note))
        # initialAttenuation (oper 48, centibels: 0 = max vol, 960 = silence)
        if vol < 127:
            atten_cb = int(round((1.0 - vol / 127.0) * 600.0))
            igen_records.append((48, atten_cb & 0xFFFF))
        # pan (oper 17, tenths of percent -500..+500)
        pan_val = int(round((pan_signed / 64.0) * 500.0))
        igen_records.append((17, pan_val & 0xFFFF))
        # exclusiveClass (oper 57) if choke group > 0
        if choke > 0:
            igen_records.append((57, choke))
        # sampleID (oper 53) MUST be last generator in zone
        igen_records.append((53, idx))

    # Terminal EOS sample header + terminal ibag + terminal igen
    shdr_records.append(struct.pack("<20sIIIIIBbHH", b"EOS".ljust(20, b"\x00"), 0, 0, 0, 0, 0, 0, 0, 0, 0))
    ibag_records.append((len(igen_records), 0))
    igen_records.append((0, 0))

    # INFO chunk
    iname = (kit_name[:64] + "\x00").encode("ascii", errors="replace")
    info_inner = (
        _even_chunk(b"ifil", struct.pack("<HH", 2, 1))
        + _even_chunk(b"isng", b"EMU8000\x00")
        + _even_chunk(b"INAM", iname)
    )
    info_list = _list_chunk(b"INFO", info_inner)

    # sdta chunk
    sdta_list = _list_chunk(b"sdta", _even_chunk(b"smpl", bytes(smpl_buf)))

    # pdta chunk
    pname = kit_name[:20].encode("ascii", errors="replace").ljust(20, b"\x00")
    phdr_data = (
        struct.pack("<20sHHHIII", pname, preset_num, bank_num, 0, 0, 0, 0)
        + struct.pack("<20sHHHIII", b"EOP".ljust(20, b"\x00"), 0, 0, 1, 0, 0, 0)
    )
    pbag_data = struct.pack("<HH", 0, 0) + struct.pack("<HH", 1, 0)
    pmod_data = b"\x00" * 10
    pgen_data = struct.pack("<HH", 41, 0) + struct.pack("<HH", 0, 0)  # instrument=0
    inst_data = (
        struct.pack("<20sH", pname, 0)
        + struct.pack("<20sH", b"EOI".ljust(20, b"\x00"), len(valid_zones))
    )
    ibag_data = b"".join(struct.pack("<HH", g, m) for g, m in ibag_records)
    imod_data = b"\x00" * 10
    igen_data = b"".join(struct.pack("<HH", op, amt & 0xFFFF) for op, amt in igen_records)
    shdr_data = b"".join(shdr_records)

    pdta_inner = (
        _even_chunk(b"phdr", phdr_data)
        + _even_chunk(b"pbag", pbag_data)
        + _even_chunk(b"pmod", pmod_data)
        + _even_chunk(b"pgen", pgen_data)
        + _even_chunk(b"inst", inst_data)
        + _even_chunk(b"ibag", ibag_data)
        + _even_chunk(b"imod", imod_data)
        + _even_chunk(b"igen", igen_data)
        + _even_chunk(b"shdr", shdr_data)
    )
    pdta_list = _list_chunk(b"pdta", pdta_inner)

    body = b"sfbk" + info_list + sdta_list + pdta_list
    return b"RIFF" + struct.pack("<I", len(body)) + body


def save_custom_kit(kit_payload: Dict[str, Any], store_dir: Path = CUSTOM_KITS_DIR) -> Dict[str, Any]:
    store_dir.mkdir(parents=True, exist_ok=True)
    kit_id = str(kit_payload.get("id") or f"custom_{abs(hash(kit_payload.get('name', 'kit'))) % 1000000}")
    kit_payload["id"] = kit_id
    (store_dir / f"{kit_id}.json").write_text(json.dumps(kit_payload), encoding="utf-8")
    return kit_payload


def list_custom_kits(store_dir: Path = CUSTOM_KITS_DIR) -> List[Dict[str, Any]]:
    store_dir.mkdir(parents=True, exist_ok=True)
    out: List[Dict[str, Any]] = []
    for p in sorted(store_dir.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    return out


def get_custom_kit(kit_id: str, store_dir: Path = CUSTOM_KITS_DIR) -> Optional[Dict[str, Any]]:
    p = store_dir / f"{kit_id}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def delete_custom_kit(kit_id: str, store_dir: Path = CUSTOM_KITS_DIR) -> bool:
    p = store_dir / f"{kit_id}.json"
    if p.exists():
        p.unlink()
        return True
    return False
