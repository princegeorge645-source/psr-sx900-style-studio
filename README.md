# Yamaha PSR-SX900 Style & Drum Studio (macOS)

A complete, offline-ready macOS desktop studio for creating, importing, editing, auditioning, validating, and packaging **Yamaha PSR-SX900 `.STY` (Style) files**, **Audio Styles (`AASM`/`AFil`)**, and **custom `.SF2` Drum Kits** for **Yamaha Expansion Manager (YEM)**.

Works on both **Apple Silicon (M1 / M2 / M3 / M4)** and **Intel** Macs, with built-in **WebAudio** playback on MacBook speakers and **CoreMIDI** bidirectional USB-MIDI support for live PSR-SX900 auditioning.

---

## Key Features

### 1. Yamaha `.STY` Binary Engine (`SFF1`, `SFF2` & Audio Styles)
- **Hardware-Safe SMF Type 0 (`480 PPQN`) Serializer & Parser:** Builds `MThd`, `MTrk` (`SFF1`/`SFF2` + `SInt` markers, XG/GM SysEx resets, Tick 0 Bank Select & Program Changes, duplicate mid-file PC stripping), `CASM` (`CSEG`/`Sdec`/`Ctab`/`Ctb2`/`Cntt` with `NTR=Bypass` locked on `Ch 9–10`), and `OTSc` (4 One Touch Settings + `.pad` Multi Pad link).
- **Per-Section Tempo & Mixed-Meter Engine:** Writes explicit `FF 51` tempo stamps on every section (`Intro A–C`, `Main A–D`, `Fill In AA–DD`, `Break`, `Ending A–C`), supports `6/8 ↔ 3/4` mixed meters (`1,440` ticks/bar), smooth tempo ramps, and a Time Signature Emulator.
- **Audio Style (`AASM` / `AFil` / `AWav`) Slicer:** Waveform viewer, transient beat slicing (`SPnt`), 1-click `.sty` → `.wav` loop extraction, Audio-to-MIDI drum extraction, and PSR-SX900 50%–200% time-stretch validation.

### 2. Tone Folder → 61-Key Visual Mapper → `.SF2` Drum Kit Studio
- **Recursive Tone Folder Browser:** Scans any folder and nested subfolders (e.g., `Tabla/`, `Dholak/`, `Kicks/`, `Snares/`) for **`.wav`, `.aiff`, `.aif`, and `.mp3`** files, automatically normalizing non-standard audio into cached **44.1 kHz / 16-bit PCM `.wav`** via `soundfile` and macOS `afconvert`.
- **Interactive 61-Key Visual Mapper (`C1–C6`, MIDI `36–96`):**
  - Ergonomic **Large Keys** (`48px × 195px` white keys, `30px × 120px` black keys) with horizontal scroll, **`Large Keys` / `Fit All 61`** toggle, **`C1–C6`** octave quick-jump buttons, and **`Hide Mixer` / `Show Mixer`** workspace toggle.
  - Drag-and-drop tones onto any key, **1-Click Auto-Fill Keys**, **Clear All Keys**, per-key `Label`, `Volume`, `Pan`, and `Choke Group` (`1–15`), plus **Test Sound / Stop Test** full-kit sweep across all mapped keys.
- **Pure-Python `.SF2` (SoundFont 2.01) Exporter:** Compiles mapped keys into a spec-compliant `RIFF....sfbk` file configured under **Percussion Bank `128`** (with 46 zero-sample padding per SF2 spec) ready for **Yamaha Expansion Manager → Import Content**.
- **Manual YEM Bank Assignment (`MSB=62`):** Numeric `MSB` (default `62`), `LSB` (`0–127`), and `PC` (`1–128`) inputs directly on `Ch 9` (`Rhythm 1`) and `Ch 10` (`Rhythm 2`) for `.STY` export.

### 3. YEM Sample Capture (BlackHole 2ch) & Silence Auto-Slicer
- Capture live audio from **BlackHole 2ch** or upload a multi-hit `.wav`/`.aiff` recording.
- Automatically slices hits by RMS energy threshold (`-42 dB`) and silence gap (`180 ms`), applies a `5 ms` tail fade-out, peak-normalizes to `-1.0 dBFS`, and maps slices sequentially from `C1` (`MIDI 36`).

### 4. Pro Studio Sequencer, Mixer, Auto-Generators & QA
- **9-Channel Mixer:** `Ch 9–16` + `AMix` Audio Loop strip with Volume, Pan, Reverb, Cutoff, Mute/Solo, and XG Insert DSP presets.
- **Step Sequencer:** Dynamic grid resolutions (`1/4`, `1/8`, `1/16`, `1/32`, `1/8T`, `1/16T`), Ratchet/Roll Brush, and real `.wav` kit playback.
- **Auto-Generators & Importers:** 1-Click 8-Channel Groove Fill (*Bollywood Romantic*, *Sufi/Qawwali*, *Pop Ballad*, *Funk/Disco*, *Acoustic Unplugged*), Auto-Bassline, Auto-Chords, *Tihai* Fill, `Main A → D` Auto-Escalator, Type 1 → Type 0 MIDI importer, `.pad` Multi Pad companion generator, and USB Gig `.zip` bundler.

---

## Quick Start (macOS Apple Silicon M4 & Intel)

### Option A: Download the App Release
1. Download **`PSR-SX900_Style_Studio_Mac.zip`** from the [Releases](https://github.com/princegeorge645-source/psr-sx900-style-studio/releases) page and unzip it.
2. **First time only:** Right-click (or Control-click) **`PSR-SX900 Style Studio.app`** → **Open** → **Open** (to allow an unsigned app in macOS Gatekeeper).
3. Wait ~30 seconds on the first launch while it automatically creates a native virtual environment (`arm64` on M1–M4, `x86_64` on Intel) and installs dependencies.
4. Your browser opens **`http://127.0.0.1:8765`**. Every launch after that opens in ~1 second!

### Option B: Run from Source
```bash
git clone https://github.com/princegeorge645-source/psr-sx900-style-studio.git
cd psr-sx900-style-studio
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.server:app --host 127.0.0.1 --port 8765
```

---

## Automated Verification & Tests
```bash
.venv/bin/python -m pytest -v tests/
.venv/bin/python verify_release.py
```
- `tests/test_yamaha_binary.py`: `SFF1`/`SFF2`/`CASM`/`OTSc`/`AASM` binary round-trips & `6/8 ↔ 3/4` mixed-meter alignment.
- `tests/test_tone_sf2_studio.py`: Tone folder scanning, 44.1k/16-bit PCM normalization, `.SF2` Bank 128 padding & choke groups.
- `tests/test_e2e_all_features.py`: Full backend + headless Chromium **Playwright** UI end-to-end verification.

See [docs/PSR-SX900_QuickStart_Guide.md](docs/PSR-SX900_QuickStart_Guide.md) for USB-MIDI and PSR-SX900 USB flash drive instructions.
