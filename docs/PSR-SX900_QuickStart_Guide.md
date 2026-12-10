# PSR-SX900 Style & Drum Studio — Quick-Start Guide

## 1. Launching the Studio (No Terminal Needed)
1. Double-click **`PSR-SX900 Style Studio.app`** (or **`Launch_Studio.command`** as a fallback).
2. Your browser will automatically open `http://127.0.0.1:8765` with the dark-mode 4-zone studio interface.
3. Works **100% offline** on MacBook speakers via the built-in WebAudio preview engine, or connected live to your PSR-SX900.

## 2. Connecting Your Yamaha PSR-SX900 via USB-MIDI
1. Connect a USB-B (printer-style) cable from the PSR-SX900 **USB TO HOST** port to your Mac.
2. In the Studio's **Top Bar**, click the **↻ Refresh** button next to the MIDI port dropdowns.
3. Select **Digital Keyboard-1** (or your PSR-SX900 CoreMIDI port) in **USB-MIDI Output** and **USB-MIDI Input**.
4. Press **▶ Play** to audition your style directly through the PSR-SX900's sound engine.

## 3. Setting Up Custom YEM Drum Kits (`MSB = 62`)
1. In the **Left Sidebar → YEM Kit Registry (MSB=62)**, add or select your custom YEM Expansion kit (`MSB=62`, `LSB 0–127`, `PC 1–128`, `Ch 9` or `Ch 10`).
2. Click **Use** to assign the kit to `Rhythm 1` (`Ch 9`) or `Rhythm 2` (`Ch 10`).
3. Use **Tab 3 (61-Key Visual Mapper)** to verify all drum hits are mapped (unmapped keys appear in **red**), and click **Export YEM Build Sheet** to get `036_Kick.wav`-style sample names.
4. Use **Prep 44.1k/16-bit YEM WAV** to batch-trim silence and normalize samples before importing into Yamaha Expansion Manager (YEM).

## 4. Validating & Loading `.STY` Files on Your PSR-SX900
1. Click **Validate** in the Top Bar to run the hardware-safe check (`MThd` 480 PPQN, `SInt`, `CASM` `NTR=Bypass` on drums, per-section `FF 51` tempos, zero mid-file Program Changes).
2. Click **Export .STY** (or **Gig USB .ZIP** for a complete `STYLES/`, `MULTI PAD/`, and `DOCS/` bundle).
3. Copy the `.STY` file onto a FAT32 USB flash drive, insert it into the PSR-SX900 **USB TO DEVICE** port, press **STYLE → USER / USB**, and select your style.
