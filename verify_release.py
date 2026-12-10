#!/usr/bin/env python3
"""Pre-Share Diagnostics & Release Verification Runner for PSR-SX900 Style & Drum Studio."""
from __future__ import annotations

import base64
import io
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

from backend.dsp_audio import build_audio_wav_entry, encode_16bit_pcm_wav
from backend.generators import escalate_main_a_to_d, generate_full_8ch_groove
from backend.models import SectionData, StyleProject
from backend.sample_slicer import slice_recording_by_silence
from backend.sf2_builder import build_sf2_drum_kit
from backend.sty_binary import serialize_sty
from backend.tone_library import convert_to_wav_44k16, scan_tone_folder
from backend.validator import validate_project


OUT_DIR = Path(__file__).resolve().parent / "dist_qa"


def _synth_wav(freq: float = 100.0) -> bytes:
    sr = 44100
    t = np.linspace(0, 0.2, int(sr * 0.2), endpoint=False)
    sig = 0.4 * np.sin(2 * np.pi * freq * t)
    sig[:300] += 0.5
    pcm = (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cases = []

    # 1. Standard SFF1
    p1 = StyleProject(title="Standard_SFF1", category_code="S837", format_mode="SFF1", master_bpm=108.0)
    generate_full_8ch_groove(p1.sections[1], genre="bollywood_romantic")
    escalate_main_a_to_d(p1)
    cases.append(("Standard_SFF1.S837.STY", p1))

    # 2. YEM MSB=62 Kit
    p2 = StyleProject(title="YEM_MSB62_Kit", category_code="S837", format_mode="SFF2", master_bpm=116.0)
    p2.channels[9].is_yem_kit = True
    p2.channels[9].msb = 62
    p2.channels[9].lsb = 0
    p2.channels[9].pc = 0
    generate_full_8ch_groove(p2.sections[1], genre="sufi_qawwali")
    cases.append(("YEM_MSB62_Kit.S837.STY", p2))

    # 3. Mixed 6/8 to 3/4 Tempo
    p3 = StyleProject(
        title="Mixed_6_8_to_3_4_Tempo",
        category_code="S837",
        format_mode="SFF1",
        master_bpm=92.0,
        master_time_sig="6/8",
        sections=[
            SectionData(name="Main A", bar_length=2, time_sig="6/8", bpm=92.0, feel="steady_eighth"),
            SectionData(name="Main C", bar_length=2, time_sig="3/4", bpm=92.0, feel="steady_pulse"),
        ],
    )
    generate_full_8ch_groove(p3.sections[0])
    generate_full_8ch_groove(p3.sections[1])
    cases.append(("Mixed_6_8_to_3_4_Tempo.S837.STY", p3))

    # 4. Audio Style AASM
    p4 = StyleProject(title="Audio_Style_AASM", category_code="S837", format_mode="AUDIO", master_bpm=120.0)
    generate_full_8ch_groove(p4.sections[1], genre="funk_disco")
    p4.audio_style.wav_entries.append(build_audio_wav_entry(_synth_wav(100.0), section="Main A", name="PercLoop.wav", bpm=120.0))
    cases.append(("Audio_Style_AASM.S837.STY", p4))

    all_pass = True
    print("=== PSR-SX900 Style & Drum Studio — Pre-Share QA Report ===")
    for fname, proj in cases:
        sty_bytes = serialize_sty(proj)
        (OUT_DIR / fname).write_bytes(sty_bytes)
        val = validate_project(proj, sty_bytes)
        status = "PASS" if val["valid"] else "FAIL"
        if not val["valid"]:
            all_pass = False
        print(f"[{status}] {fname} | {len(sty_bytes)} bytes | chunks={[c['tag'] for c in val['stats']['chunks']]}")
        if val["errors"]:
            print("   Errors:", val["errors"])
        if val["warnings"]:
            print("   Warnings:", val["warnings"])

    # 5. Tone Folder -> 61-Key Mapper -> .SF2 & Silence Auto-Slicer
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        wav_path = td_path / "Tabla_Na.wav"
        wav_path.write_bytes(_synth_wav(320.0))
        scan_res = scan_tone_folder(td_path)
        conv_wav = convert_to_wav_44k16(wav_path, cache_dir=td_path / "cache")
        sf2_bytes = build_sf2_drum_kit(
            "QA_Tone_Kit",
            [{"midi_note": 36, "label": "Tabla Na", "source_path": str(wav_path), "choke_group": 1}],
            bank_num=128,
        )
        tone_sf2_ok = (
            len(scan_res["tones"]) == 1
            and conv_wav[:4] == b"RIFF"
            and sf2_bytes[:4] == b"RIFF"
            and sf2_bytes[8:12] == b"sfbk"
        )

    sr = 44100
    hit = (np.sin(2 * np.pi * 180.0 * np.linspace(0, 0.06, int(sr * 0.06))) * 0.6).astype(np.float32)
    gap = np.zeros(int(sr * 0.25), dtype=np.float32)
    rec = encode_16bit_pcm_wav(np.concatenate([gap, hit, gap, hit, gap]), sr=sr, channels=1)
    slicer_res = slice_recording_by_silence(rec, start_note=36)
    slicer_ok = len(slicer_res["slices"]) == 2 and [s["note"] for s in slicer_res["slices"]] == [36, 37]
    if not (tone_sf2_ok and slicer_ok):
        all_pass = False
    print(f"[{'PASS' if (tone_sf2_ok and slicer_ok) else 'FAIL'}] Tone Folder -> SF2 & Auto-Slicer | tone_sf2={tone_sf2_ok} | slicer={slicer_ok}")

    print("Overall QA Result:", "ALL PASSED" if all_pass else "FAILED")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
