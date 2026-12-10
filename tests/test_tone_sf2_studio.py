from __future__ import annotations

import base64
import struct
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from backend.dsp_audio import encode_16bit_pcm_wav
from backend.models import StyleProject
from backend.sample_slicer import slice_recording_by_silence
from backend.server import app
from backend.sf2_builder import build_sf2_drum_kit
from backend.sty_binary import parse_sty, serialize_sty
from backend.tone_library import convert_to_wav_44k16, scan_tone_folder


def _write_tone_wav(path: Path, freq: float = 120.0, sr: int = 44100) -> None:
    t = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
    sig = (np.sin(2 * np.pi * freq * t) * 0.6).astype(np.float32)
    path.write_bytes(encode_16bit_pcm_wav(sig, sr=sr, channels=1))


def test_recursive_tone_folder_scan_and_conversion(tmp_path: Path):
    tabla_dir = tmp_path / "Tabla"
    kicks_dir = tmp_path / "Kicks"
    tabla_dir.mkdir()
    kicks_dir.mkdir()

    _write_tone_wav(tabla_dir / "Tabla_Na.wav", freq=320.0, sr=48000)
    # Write AIFF via soundfile
    t = np.linspace(0, 0.06, int(44100 * 0.06), endpoint=False)
    sf.write(str(kicks_dir / "Dholak_Kick.aiff"), (np.sin(2 * np.pi * 85.0 * t) * 0.6).astype(np.float32), 44100, format="AIFF")
    # Placeholder MP3 entry for scanner check
    (kicks_dir / "Clap.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")

    res = scan_tone_folder(tmp_path)
    assert len(res["tones"]) == 3
    assert set(res["categories"]) == {"Kicks", "Tabla"}

    # Verify 48k WAV and AIFF convert cleanly to 44.1 kHz 16-bit PCM WAV
    wav_out = convert_to_wav_44k16(tabla_dir / "Tabla_Na.wav", cache_dir=tmp_path / "cache")
    assert wav_out[:4] == b"RIFF" and wav_out[8:12] == b"WAVE" and len(wav_out) > 44
    aiff_out = convert_to_wav_44k16(kicks_dir / "Dholak_Kick.aiff", cache_dir=tmp_path / "cache")
    assert aiff_out[:4] == b"RIFF" and aiff_out[8:12] == b"WAVE" and len(aiff_out) > 44


def test_sf2_bank_128_padding_and_choke_groups(tmp_path: Path):
    kick_path = tmp_path / "Kick.wav"
    hh_closed = tmp_path / "HH_Closed.wav"
    hh_open = tmp_path / "HH_Open.wav"
    _write_tone_wav(kick_path, 70.0)
    _write_tone_wav(hh_closed, 900.0)
    _write_tone_wav(hh_open, 1200.0)

    zones = [
        {"midi_note": 36, "label": "Kick", "source_path": str(kick_path), "volume": 127, "pan": 0, "choke_group": 0},
        {"midi_note": 42, "label": "HH Closed", "source_path": str(hh_closed), "volume": 110, "pan": -20, "choke_group": 1},
        {"midi_note": 46, "label": "HH Open", "source_path": str(hh_open), "volume": 115, "pan": -20, "choke_group": 1},
    ]
    sf2 = build_sf2_drum_kit("DesiStudioKit", zones, preset_num=0, bank_num=128)
    assert sf2[:4] == b"RIFF" and sf2[8:12] == b"sfbk"
    assert b"phdr" in sf2 and b"shdr" in sf2 and b"smpl" in sf2

    # Check Bank 128 in phdr
    phdr_idx = sf2.find(b"phdr")
    preset_num, bank_num = struct.unpack("<HH", sf2[phdr_idx + 8 + 20:phdr_idx + 8 + 24])
    assert preset_num == 0 and bank_num == 128

    # Check shdr sample offsets include 46-sample zero padding between samples
    shdr_idx = sf2.find(b"shdr") + 8
    _, s0_start, s0_end = struct.unpack("<20sII", sf2[shdr_idx:shdr_idx + 28])
    _, s1_start, s1_end = struct.unpack("<20sII", sf2[shdr_idx + 46:shdr_idx + 46 + 28])
    assert s0_start == 0
    assert s1_start == s0_end + 46


def test_sty_preserves_manual_yem_msb62_lsb_pc():
    proj = StyleProject(title="ManualYEM", master_bpm=112.0)
    proj.channels[9].msb = 62
    proj.channels[9].lsb = 7
    proj.channels[9].pc = 14  # PC 15 (1-based)
    proj.channels[9].is_yem_kit = True

    sty = serialize_sty(proj)
    parsed = parse_sty(sty, "ManualYEM.S837.STY")["project"]
    assert parsed.channels[9].msb == 62
    assert parsed.channels[9].lsb == 7
    assert parsed.channels[9].pc == 14


def test_tone_and_sf2_fastapi_endpoints(tmp_path: Path):
    _write_tone_wav(tmp_path / "Duff.wav", 150.0)
    client = TestClient(app)

    r_folder = client.post("/api/tone-folder", json={"path": str(tmp_path)})
    assert r_folder.status_code == 200
    assert len(r_folder.json()["tones"]) == 1

    r_audio = client.get("/api/tone-audio", params={"path": str(tmp_path / "Duff.wav")})
    assert r_audio.status_code == 200
    assert r_audio.headers["content-type"].startswith("audio/wav")
    assert r_audio.content[:4] == b"RIFF"

    r_save = client.post("/api/custom-kits", json={
        "id": "tone_kit_1",
        "name": "ToneStudioKit",
        "zones": [{"midi_note": 36, "label": "Duff", "source_path": str(tmp_path / "Duff.wav"), "choke_group": 1}],
    })
    assert r_save.status_code == 200

    r_sf2 = client.post("/api/custom-kits/tone_kit_1/export-sf2")
    assert r_sf2.status_code == 200
    assert r_sf2.content[:4] == b"RIFF" and r_sf2.content[8:12] == b"sfbk"
