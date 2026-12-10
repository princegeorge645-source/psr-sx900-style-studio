from __future__ import annotations

import io
import struct
import wave

import numpy as np
from fastapi.testclient import TestClient

from backend.dsp_audio import build_audio_wav_entry
from backend.generators import generate_full_8ch_groove
from backend.models import SectionData, StyleProject, ticks_per_bar
from backend.server import app
from backend.sty_binary import extract_wav_bytes_from_entry, parse_sty, serialize_sty
from backend.validator import validate_project


def _make_test_wav_bytes(bpm: float = 120.0, duration_sec: float = 1.0) -> bytes:
    sr = 44100
    t = np.linspace(0, duration_sec, int(sr * duration_sec), endpoint=False)
    sig = 0.5 * np.sin(2 * np.pi * 110.0 * t)
    # Add 2 transient bursts
    sig[0:400] += 0.4
    sig[22050:22450] += 0.4
    pcm = (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def test_sff1_binary_headers_casm_otsc_and_roundtrip():
    proj = StyleProject(title="Rafi Classic", category_code="S837", format_mode="SFF1", master_bpm=104.0)
    proj.ots[0].pad_link = "D:/MULTI PAD/Indian_Loops.pad"
    for sec in proj.sections:
        generate_full_8ch_groove(sec, genre="bollywood_romantic")

    sty = serialize_sty(proj)
    assert sty[:4] == b"MThd"
    fmt, ntrks, ppqn = struct.unpack(">HHH", sty[8:14])
    assert (fmt, ntrks, ppqn) == (0, 1, 480)
    assert b"SFF1" in sty
    assert b"SInt" in sty
    assert b"CASM" in sty and b"CSEG" in sty and b"Sdec" in sty and b"Ctab" in sty and b"Cntt" in sty
    assert b"OTSc" in sty and b"PAD:D:/MULTI PAD/Indian_Loops.pad" in sty

    val = validate_project(proj, sty)
    assert val["valid"], val["errors"]

    parsed = parse_sty(sty, "Rafi Classic.S837.STY")
    rp: StyleProject = parsed["project"]
    assert rp.format_mode == "SFF1"
    assert len(rp.sections) == len(proj.sections)
    assert len(rp.ots) == 4
    assert rp.ots[0].pad_link == "D:/MULTI PAD/Indian_Loops.pad"
    assert parsed["diagnostics"]["mid_file_pcs"] == 0


def test_sff2_ctb2_and_yem_msb62():
    proj = StyleProject(title="SFF2 YEM Test", category_code="S837", format_mode="SFF2", master_bpm=120.0)
    proj.channels[9].is_yem_kit = True
    proj.channels[9].msb = 62
    proj.channels[9].lsb = 0
    proj.channels[9].pc = 0
    generate_full_8ch_groove(proj.sections[1], genre="sufi_qawwali")

    sty = serialize_sty(proj)
    assert b"SFF2" in sty
    assert b"Ctb2" in sty
    # Verify MSB=62 (0xB8 0x00 0x3E) on Ch 9 (0-indexed 8)
    assert bytes([0xB8, 0x00, 0x3E]) in sty

    val = validate_project(proj, sty)
    assert val["valid"], val["errors"]

    parsed = parse_sty(sty, "SFF2 YEM Test.S837.STY")
    rp: StyleProject = parsed["project"]
    assert rp.format_mode == "SFF2"
    assert rp.channels[9].msb == 62
    assert rp.channels[9].is_yem_kit is True
    for seg in rp.casm:
        for ct in seg.ctabs:
            if ct.dest_channel in (8, 9):
                assert ct.ntr == 2  # NTR = Bypass


def test_mixed_6_8_to_3_4_and_per_section_tempo():
    assert ticks_per_bar("6/8", 480) == 1440
    assert ticks_per_bar("3/4", 480) == 1440

    proj = StyleProject(
        title="Mixed Meter",
        category_code="S837",
        format_mode="SFF1",
        master_bpm=90.0,
        master_time_sig="6/8",
        sections=[
            SectionData(name="Main A", bar_length=2, time_sig="6/8", bpm=90.0, feel="steady_eighth"),
            SectionData(name="Main C", bar_length=2, time_sig="3/4", bpm=90.0, feel="steady_pulse"),
        ],
    )
    generate_full_8ch_groove(proj.sections[0])
    generate_full_8ch_groove(proj.sections[1])

    sty = serialize_sty(proj)
    val = validate_project(proj, sty)
    assert val["valid"], val["errors"]

    parsed = parse_sty(sty)
    rp: StyleProject = parsed["project"]
    # Main C steady_pulse 3/4 should scale 90 * 1.5 = 135 BPM
    assert abs(rp.sections[0].bpm - 90.0) < 0.5
    assert abs(rp.sections[1].bpm - 135.0) < 0.5


def test_audio_style_aasm_afil_awav_roundtrip():
    wav_bytes = _make_test_wav_bytes(bpm=120.0, duration_sec=0.5)
    entry = build_audio_wav_entry(wav_bytes, section="Main A", name="DuffLoop.wav", bpm=120.0)

    proj = StyleProject(title="Audio Duff", category_code="S837", format_mode="AUDIO", master_bpm=120.0)
    proj.audio_style.wav_entries.append(entry)
    generate_full_8ch_groove(proj.sections[1])

    sty = serialize_sty(proj)
    assert b"AASM" in sty and b"ASEG" in sty and b"AMix" in sty
    assert b"AFil" in sty and b"AWav" in sty and b"SPnt" in sty and b"Adat" in sty

    val = validate_project(proj, sty)
    assert val["valid"], val["errors"]

    parsed = parse_sty(sty, "Audio Duff.S837.STY")
    rp: StyleProject = parsed["project"]
    assert rp.format_mode == "AUDIO"
    assert len(rp.audio_style.wav_entries) == 1
    extracted = extract_wav_bytes_from_entry(rp.audio_style.wav_entries[0])
    assert extracted[:4] == b"RIFF"


def test_fastapi_endpoints():
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    r2 = client.get("/api/project/new")
    assert r2.status_code == 200
    proj = r2.json()["project"]
    r3 = client.post("/api/project/validate", json={"project": proj})
    assert r3.status_code == 200
    assert r3.json()["valid"] is True
