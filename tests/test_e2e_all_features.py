from __future__ import annotations

import socket
import struct
import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
import uvicorn
from fastapi.testclient import TestClient

from backend.dsp_audio import encode_16bit_pcm_wav
from backend.models import StyleProject
from backend.server import app
from backend.sty_binary import parse_sty


def _write_wav(path: Path, freq: float = 120.0, sr: int = 44100, dur: float = 0.08) -> None:
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    sig = (np.sin(2 * np.pi * freq * t) * 0.6).astype(np.float32)
    path.write_bytes(encode_16bit_pcm_wav(sig, sr=sr, channels=1))


def _make_sample_tone_tree(root: Path) -> dict[str, Path]:
    snare_dir = root / "Snare"
    tabla_dir = root / "Tabla"
    snare_dir.mkdir(parents=True, exist_ok=True)
    tabla_dir.mkdir(parents=True, exist_ok=True)

    files: dict[str, Path] = {}
    for i in range(6):
        p = snare_dir / f"Snare_{i+1:02d}.wav"
        _write_wav(p, freq=180.0 + i * 25.0, sr=48000)
        files[p.name] = p

    for i in range(5):
        p = tabla_dir / f"Tabla_{i+1:02d}.aiff"
        t = np.linspace(0, 0.08, int(44100 * 0.08), endpoint=False)
        sf.write(str(p), (np.sin(2 * np.pi * (260.0 + i * 30.0) * t) * 0.6).astype(np.float32), 44100, format="AIFF")
        files[p.name] = p

    # Also include an MP3 entry to verify recursive MP3 indexing
    mp3_p = tabla_dir / "Ghungroo.mp3"
    mp3_p.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")
    files[mp3_p.name] = mp3_p
    return files


# ---------------------------------------------------------------------------
# 1. Backend & Binary File Verification
# ---------------------------------------------------------------------------

def test_legacy_ppf_cleanup():
    client = TestClient(app)
    for route in ("/api/ppf-library", "/api/ppf-samples/p/k/36.wav", "/api/ppf/import", "/api/ppf/remap_kit", "/api/ppf-library/rescan"):
        assert client.get(route).status_code == 404
    for route in ("/api/ppf/import", "/api/ppf/remap_kit", "/api/ppf-library/rescan"):
        assert client.post(route).status_code in (404, 405)

    proj_root = Path(__file__).resolve().parent.parent
    for py_file in list((proj_root / "backend").glob("*.py")) + list((proj_root / "tests").glob("*.py")):
        if py_file.name == "test_e2e_all_features.py":
            continue
        txt = py_file.read_text(encoding="utf-8")
        assert "ppf_parser" not in txt and "ppf_library" not in txt and "kit_combiner" not in txt


def test_tone_folder_and_pcm_normalization(tmp_path: Path):
    files = _make_sample_tone_tree(tmp_path)
    client = TestClient(app)

    r_post = client.post("/api/tone-folder", json={"path": str(tmp_path)})
    assert r_post.status_code == 200
    data = r_post.json()
    assert len(data["tones"]) == 12
    assert set(data["categories"]) == {"Snare", "Tabla"}

    r_get = client.get("/api/tone-folder")
    assert r_get.status_code == 200
    assert len(r_get.json()["tones"]) == 12

    # Verify .wav (48kHz) and .aiff normalize to 44.1 kHz / 16-bit RIFF WAVE
    for fname in ("Snare_01.wav", "Tabla_01.aiff"):
        r_aud = client.get("/api/tone-audio", params={"path": str(files[fname])})
        assert r_aud.status_code == 200
        assert r_aud.headers["content-type"].startswith("audio/wav")
        assert r_aud.content[:4] == b"RIFF" and r_aud.content[8:12] == b"WAVE"
        with wave.open(__import__("io").BytesIO(r_aud.content), "rb") as wf:
            assert wf.getframerate() == 44100
            assert wf.getsampwidth() == 2


def test_custom_kit_crud_sf2_and_sty_export(tmp_path: Path):
    files = _make_sample_tone_tree(tmp_path)
    wav_paths = [p for n, p in sorted(files.items()) if n.endswith((".wav", ".aiff"))]
    assert len(wav_paths) >= 10

    client = TestClient(app)
    zones = []
    for idx, p in enumerate(wav_paths[:10]):
        zones.append({
            "midi_note": 36 + idx,
            "label": p.stem,
            "source_path": str(p),
            "volume": 120 - idx,
            "pan": -20 + idx * 4,
            "choke_group": 1 if idx in (4, 5) else 0,
        })

    # Create
    r_create = client.post("/api/custom-kits", json={"id": "e2e_kit_10", "name": "E2E_10Key_Kit", "zones": zones})
    assert r_create.status_code == 200
    assert len(r_create.json()["kit"]["zones"]) == 10

    # List
    r_list = client.get("/api/custom-kits")
    assert any(k["id"] == "e2e_kit_10" for k in r_list.json()["kits"])

    # Export .SF2 & inspect RIFF sfbk structure
    r_sf2 = client.post("/api/custom-kits/e2e_kit_10/export-sf2")
    assert r_sf2.status_code == 200
    sf2 = r_sf2.content
    assert sf2[:4] == b"RIFF" and sf2[8:12] == b"sfbk"
    assert b"ifil" in sf2 and b"INAM" in sf2 and b"E2E_10Key_Kit" in sf2

    # Check ifil == 2.01
    ifil_idx = sf2.find(b"ifil")
    maj, min_v = struct.unpack("<HH", sf2[ifil_idx + 8:ifil_idx + 12])
    assert (maj, min_v) == (2, 1)

    # Check Bank 128 in phdr
    phdr_idx = sf2.find(b"phdr") + 8
    preset_num, bank_num = struct.unpack("<HH", sf2[phdr_idx + 20:phdr_idx + 24])
    assert preset_num == 0 and bank_num == 128

    # Check smpl non-zero PCM & 46 zero-sample padding between sample 0 and sample 1
    smpl_idx = sf2.find(b"smpl") + 8
    shdr_idx = sf2.find(b"shdr") + 8
    _, s0_start, s0_end = struct.unpack("<20sII", sf2[shdr_idx:shdr_idx + 28])
    _, s1_start, s1_end = struct.unpack("<20sII", sf2[shdr_idx + 46:shdr_idx + 46 + 28])
    assert s0_start == 0 and s1_start == s0_end + 46
    s0_pcm = np.frombuffer(sf2[smpl_idx:smpl_idx + s0_end * 2], dtype="<i2")
    assert np.max(np.abs(s0_pcm)) > 0
    pad_bytes = sf2[smpl_idx + s0_end * 2:smpl_idx + s1_start * 2]
    assert pad_bytes == b"\x00" * (46 * 2)

    # Export .STY with Ch 9 & Ch 10 MSB=62, LSB, PC
    proj = StyleProject(title="E2E_Style", category_code="S837", format_mode="SFF1", master_bpm=112.0)
    proj.channels[9].msb, proj.channels[9].lsb, proj.channels[9].pc, proj.channels[9].is_yem_kit = 62, 3, 9, True
    proj.channels[10].msb, proj.channels[10].lsb, proj.channels[10].pc, proj.channels[10].is_yem_kit = 62, 4, 11, True
    r_sty = client.post("/api/project/export_sty", json={"project": proj.to_dict()})
    assert r_sty.status_code == 200
    sty = r_sty.content
    assert b"SFF1" in sty and b"CASM" in sty and b"OTSc" in sty
    parsed = parse_sty(sty, "E2E_Style.S837.STY")["project"]
    assert (parsed.channels[9].msb, parsed.channels[9].lsb, parsed.channels[9].pc) == (62, 3, 9)
    assert (parsed.channels[10].msb, parsed.channels[10].lsb, parsed.channels[10].pc) == (62, 4, 11)

    # Delete custom kit
    r_del = client.delete("/api/custom-kits/e2e_kit_10")
    assert r_del.status_code == 200 and r_del.json()["deleted"] is True


# ---------------------------------------------------------------------------
# 2. Automated Headless Browser UI Robot (Playwright)
# ---------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_playwright_headless_ui_e2e(tmp_path: Path):
    from playwright.sync_api import sync_playwright

    files = _make_sample_tone_tree(tmp_path)
    # Remove placeholder MP3 so all 11 remaining tones are valid audio for browser decode
    files["Ghungroo.mp3"].unlink()

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    th = threading.Thread(target=server.run, daemon=True)
    th.start()

    # Wait for server to bind
    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)

    base_url = f"http://127.0.0.1:{port}"
    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        # Pre-seed tone folder via API so UI loads it immediately
        import httpx
        httpx.post(f"{base_url}/api/tone-folder", json={"path": str(tmp_path)}, timeout=5.0)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(base_url, wait_until="networkidle")
            page.wait_for_selector("#toneList .section-item", timeout=5000)

            # 1. Verify tones rendered & click one for WebAudio preview
            tone_items = page.locator("#toneList .section-item")
            assert tone_items.count() == 11
            tone_items.first.click()

            # 2. Open Tab 3 (61-Key Mapper & .SF2) & test layout controls
            page.click('button[data-tab="tabKeys"]')
            page.wait_for_selector("#keyboard61 .piano-key")

            # Large Keys vs Fit All 61 toggle
            w_large = page.locator('#keyboard61 .piano-key[data-midi="36"]').bounding_box()["width"]
            assert w_large >= 40
            page.click("#btnToggleKeySize")
            w_fit = page.locator('#keyboard61 .piano-key[data-midi="36"]').bounding_box()["width"]
            assert w_fit < w_large
            page.click("#btnToggleKeySize")

            # Octave Quick-Jump buttons (C4 -> scrollLeft > 0, then C1 -> back near 0)
            page.click('button[data-jump-midi="72"]')
            page.wait_for_timeout(350)
            scroll_c4 = page.eval_on_selector("#keyboard61", "el => el.scrollLeft")
            assert scroll_c4 > 0
            page.click('button[data-jump-midi="36"]')
            page.wait_for_timeout(350)

            # Hide / Show Mixer toggle
            page.click("#btnToggleMixer")
            assert page.eval_on_selector("#mixerRow", "el => el.classList.contains('hidden')")
            page.click("#btnToggleMixer")
            assert not page.eval_on_selector("#mixerRow", "el => el.classList.contains('hidden')")

            # 3. 1-Click Auto-Fill Keys -> 11 keys mapped
            page.click("#btnAutoFillKeys")
            assert "11 mapped" in page.text_content("#mappedKeyCountBadge")
            assert page.locator('#keyboard61 .piano-key[data-midi="36"] .key-sample-lbl').text_content().strip() != ""

            # Test Sound full sweep (> 4 keys) & Stop Test toggle
            page.click("#btnKeysTestSound")
            page.wait_for_function("() => document.getElementById('btnKeysTestSound').textContent.includes('Stop Test')", timeout=5000)
            # Wait 1.2s (>5 keys at 220ms) and verify playing key > 40 is highlighted
            page.wait_for_timeout(1200)
            playing_midi = page.eval_on_selector("#keyboard61 .piano-key.test-playing", "el => Number(el.dataset.midi)")
            assert playing_midi >= 40
            page.click("#btnKeysTestSound")
            page.wait_for_function("() => document.getElementById('btnKeysTestSound').textContent.includes('Test Sound')", timeout=3000)

            # Clear All Keys with confirm() dialog
            page.once("dialog", lambda d: d.accept())
            page.click("#btnClearAllKeys")
            assert "0 mapped" in page.text_content("#mappedKeyCountBadge")

            # 4. Re-fill, Save Kit, Load Ch 9, and Export .SF2
            page.click("#btnAutoFillKeys")
            assert "11 mapped" in page.text_content("#mappedKeyCountBadge")
            page.click("#btnCustomKitSave")
            page.wait_for_timeout(300)
            page.click("#btnCustomKitLoadCh9")
            page.wait_for_timeout(300)

            with page.expect_download(timeout=10000) as dl_info:
                page.click("#btnCustomKitExportSf2")
            dl = dl_info.value
            assert dl.suggested_filename.endswith(".sf2")
            dl_path = tmp_path / dl.suggested_filename
            dl.save_as(str(dl_path))
            sf2_bytes = dl_path.read_bytes()
            assert sf2_bytes[:4] == b"RIFF" and sf2_bytes[8:12] == b"sfbk" and len(sf2_bytes) > 500

            browser.close()
    finally:
        server.should_exit = True
        th.join(timeout=2.0)

    assert console_errors == [], f"Console errors: {console_errors}"
    assert page_errors == [], f"Page errors: {page_errors}"
