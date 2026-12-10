from __future__ import annotations

import base64
import io
import struct
import wave
from typing import Any, Dict, List, Optional, Tuple

from .models import (
    AudioStyleData,
    AudioWavEntry,
    CasmSegment,
    ChannelConfig,
    CtabEntry,
    MidiCCEvent,
    MidiNoteEvent,
    OtsPreset,
    PerKeyXGMix,
    SectionData,
    StyleProject,
    ticks_per_bar,
)


# ---------------------------------------------------------------------------
# Variable Length Quantity (VLQ) helpers
# ---------------------------------------------------------------------------

def encode_vlq(value: int) -> bytes:
    value = max(0, int(value))
    buf = [value & 0x7F]
    value >>= 7
    while value:
        buf.append((value & 0x7F) | 0x80)
        value >>= 7
    buf.reverse()
    return bytes(buf)


def decode_vlq(data: bytes, pos: int) -> Tuple[int, int]:
    val = 0
    while pos < len(data):
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos


def _chunk(tag: bytes, payload: bytes) -> bytes:
    assert len(tag) == 4
    return tag + struct.pack(">I", len(payload)) + payload


def _meta(meta_type: int, payload: bytes) -> bytes:
    return bytes([0xFF, meta_type]) + encode_vlq(len(payload)) + payload


def _sysex(payload_without_f0_f7: bytes) -> bytes:
    body = payload_without_f0_f7 + b"\xF7"
    return b"\xF0" + encode_vlq(len(body)) + body


def _bpm_to_us(bpm: float) -> int:
    bpm = max(20.0, min(400.0, float(bpm)))
    return int(round(60_000_000.0 / bpm))


def _parse_ts(time_sig: str) -> Tuple[int, int]:
    parts = time_sig.strip().split("/")
    if len(parts) != 2:
        return 4, 4
    return int(parts[0]), int(parts[1])


# ---------------------------------------------------------------------------
# Serializer: StyleProject -> .STY bytes
# ---------------------------------------------------------------------------

def serialize_sty(project: StyleProject) -> bytes:
    """Serialize a StyleProject into a hardware-compliant PSR-SX900 .STY binary."""
    ppqn = 480  # Enforce 480 PPQN
    mthd = _chunk(b"MThd", struct.pack(">HHH", 0, 1, ppqn))

    events: List[Tuple[int, int, bytes]] = []
    # Priority ordering at identical ticks:
    # 0=Format/Title/Meta, 1=SysEx, 2=SInt, 3=Bank/PC/CC, 4=SectionMarker, 5=SectionTempo, 6=NoteOff, 7=NoteOn/CC

    fmt_marker = b"SFF2" if project.format_mode in ("SFF2", "AUDIO") else b"SFF1"
    events.append((0, 0, _meta(0x06, fmt_marker)))
    events.append((0, 0, _meta(0x03, project.title.encode("latin1", errors="replace")[:64])))

    num, den = _parse_ts(project.master_time_sig)
    den_pow = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}.get(den, 2)
    events.append((0, 0, _meta(0x58, bytes([num, den_pow, 24, 8]))))
    events.append((0, 0, _meta(0x51, _bpm_to_us(project.master_bpm).to_bytes(3, "big"))))

    # GM System On + Yamaha XG System On
    events.append((0, 1, _sysex(b"\x7E\x7F\x09\x01")))
    events.append((0, 1, _sysex(b"\x43\x10\x4C\x00\x00\x7E\x00")))

    # SInt (Style Init)
    events.append((0, 2, _meta(0x06, b"SInt")))

    # Tick 0 Channel Setup (Ch 9..16 -> 0-indexed 8..15)
    for ch in sorted(project.channels.keys()):
        cfg = project.channels[ch]
        ch0 = (ch - 1) & 0x0F
        msb = 62 if (cfg.is_yem_kit and ch in (9, 10)) else (cfg.msb & 0x7F)
        lsb = cfg.lsb & 0x7F
        pc = cfg.pc & 0x7F
        events.append((0, 3, bytes([0xB0 | ch0, 0, msb])))
        events.append((0, 3, bytes([0xB0 | ch0, 32, lsb])))
        events.append((0, 3, bytes([0xC0 | ch0, pc])))
        events.append((0, 3, bytes([0xB0 | ch0, 7, cfg.volume & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 10, cfg.pan & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 11, cfg.expression & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 91, cfg.reverb & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 93, cfg.chorus & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 94, cfg.variation & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 74, cfg.cutoff & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 71, cfg.resonance & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 73, cfg.attack & 0x7F])))
        events.append((0, 3, bytes([0xB0 | ch0, 72, cfg.release & 0x7F])))

    master_bar_ticks = ticks_per_bar(project.master_time_sig, ppqn)
    cursor_tick = ppqn  # Start first section at bar/beat boundary (480 ticks after SInt)

    for sec in project.sections:
        sec_bar_ticks = ticks_per_bar(sec.time_sig, ppqn)
        # Mixed-meter & Time-Signature Emulator logic:
        # 6/8 and 3/4 share 1440 ticks/bar. For steady_pulse on 3/4, scale BPM 1.5x.
        effective_bpm = float(sec.bpm)
        time_scale = 1.0
        target_bar_ticks = sec_bar_ticks

        if sec.time_sig != project.master_time_sig:
            if sec_bar_ticks == master_bar_ticks:
                # e.g. 6/8 <-> 3/4 (both 1440 ticks/bar)
                if sec.feel == "steady_pulse" and sec.time_sig == "3/4":
                    effective_bpm *= 1.5
            else:
                # Time Signature Emulator: scale notes & BPM to fit master_bar_ticks
                time_scale = master_bar_ticks / float(sec_bar_ticks)
                effective_bpm *= time_scale
                target_bar_ticks = master_bar_ticks

        sec_len_ticks = max(1, sec.bar_length) * target_bar_ticks

        # Section marker + explicit FF 51 tempo stamp on EVERY section
        events.append((cursor_tick, 4, _meta(0x06, sec.name.encode("latin1", errors="replace"))))
        events.append((cursor_tick, 5, _meta(0x51, _bpm_to_us(effective_bpm).to_bytes(3, "big"))))

        # Optional smooth tempo ramp (ritardando / accelerando)
        if sec.end_bpm is not None and abs(sec.end_bpm - sec.bpm) > 0.5:
            end_eff = float(sec.end_bpm) * time_scale
            steps = max(2, sec.bar_length * 4)
            for i in range(1, steps + 1):
                frac = i / float(steps)
                ramp_bpm = effective_bpm + (end_eff - effective_bpm) * frac
                ramp_tick = cursor_tick + int(round((sec_len_ticks - 1) * frac))
                events.append((ramp_tick, 5, _meta(0x51, _bpm_to_us(ramp_bpm).to_bytes(3, "big"))))

        # Per-key XG Drum Setup SysEx
        for note_num, xg in sec.per_key_xg.items():
            drum_part = 0x30  # Drum Setup 1 (Ch 9)
            n = note_num & 0x7F
            events.append((cursor_tick, 5, _sysex(bytes([0x43, 0x10, 0x4C, drum_part, n, 0x02, xg.volume & 0x7F]))))
            events.append((cursor_tick, 5, _sysex(bytes([0x43, 0x10, 0x4C, drum_part, n, 0x04, xg.pan & 0x7F]))))
            events.append((cursor_tick, 5, _sysex(bytes([0x43, 0x10, 0x4C, drum_part, n, 0x00, xg.pitch_coarse & 0x7F]))))
            events.append((cursor_tick, 5, _sysex(bytes([0x43, 0x10, 0x4C, drum_part, n, 0x05, xg.reverb & 0x7F]))))

        # Section CC events (avoid mid-file PC/Bank Select duplicates)
        for cc in sec.cc_events:
            if cc.cc in (0, 32):
                continue
            ch0 = (cc.channel - 1) & 0x0F
            t = cursor_tick + min(sec_len_ticks - 1, max(0, int(round(cc.tick * time_scale))))
            events.append((t, 7, bytes([0xB0 | ch0, cc.cc & 0x7F, cc.value & 0x7F])))

        # Section Note events
        for note in sec.notes:
            ch0 = (note.channel - 1) & 0x0F
            start_t = cursor_tick + max(0, int(round(note.tick * time_scale)))
            dur = max(1, int(round(note.duration * time_scale)))
            end_t = min(cursor_tick + sec_len_ticks - 1, start_t + dur)
            if start_t >= cursor_tick + sec_len_ticks:
                continue
            if end_t <= start_t:
                end_t = start_t + 1
            vel = max(1, min(127, note.velocity))
            n_val = note.note & 0x7F
            events.append((start_t, 7, bytes([0x90 | ch0, n_val, vel])))
            events.append((end_t, 6, bytes([0x80 | ch0, n_val, 0])))

        cursor_tick += sec_len_ticks

    # End of Track
    events.append((cursor_tick, 9, _meta(0x2F, b"")))
    events.sort(key=lambda e: (e[0], e[1]))

    mtrk_buf = bytearray()
    last_tick = 0
    for abs_tick, _, msg in events:
        delta = max(0, abs_tick - last_tick)
        mtrk_buf.extend(encode_vlq(delta))
        mtrk_buf.extend(msg)
        last_tick = abs_tick

    mtrk = _chunk(b"MTrk", bytes(mtrk_buf))
    casm = _serialize_casm(project)
    otsc = _serialize_otsc(project)

    out = bytearray()
    out.extend(mthd)
    out.extend(mtrk)
    out.extend(casm)
    if otsc:
        out.extend(otsc)

    if project.format_mode == "AUDIO" or project.audio_style.wav_entries:
        out.extend(_serialize_aasm(project))
        out.extend(_serialize_afil(project))

    return bytes(out)


def _serialize_casm(project: StyleProject) -> bytes:
    is_sff2 = project.format_mode in ("SFF2", "AUDIO")
    cseg_list = bytearray()

    segments = project.casm or []
    for seg in segments:
        seg_body = bytearray()
        sdec_str = ",".join(seg.sections).encode("latin1", errors="replace")
        seg_body.extend(_chunk(b"Sdec", sdec_str))

        for ct in seg.ctabs:
            # Enforce NTR = Bypass (2) on Rhythm 1 / Rhythm 2
            ntr = 2 if (ct.dest_channel in (8, 9) or ct.name.lower().startswith("rhythm")) else ct.ntr
            ntt = 0 if ntr == 2 else ct.ntt

            name_bytes = ct.name.encode("ascii", errors="replace")[:8].ljust(8, b" ")
            # Pack chord mute matrix (34 bits into 5 bytes)
            mute_val = 0
            for idx, bit in enumerate(ct.chord_mute_matrix[:34]):
                if bit:
                    mute_val |= (1 << idx)
            mute_bytes = mute_val.to_bytes(5, "big")

            ctab_payload = struct.pack(
                ">B8sBBI5sBBBBBBBBBB",
                ct.source_channel & 0x0F,
                name_bytes,
                ct.dest_channel & 0x0F,
                1 if ct.editable else 0,
                ct.note_mute_bits & 0xFFFFFFFF,
                mute_bytes,
                ct.source_root & 0x0F,
                ct.source_chord_type & 0x7F,
                ntr & 0x07,
                ntt & 0x0F,
                ct.high_key & 0x0F,
                ct.note_low & 0x7F,
                ct.note_high & 0x7F,
                ct.rtr & 0x07,
                0,
                0,
            )
            tag = b"Ctb2" if is_sff2 else b"Ctab"
            seg_body.extend(_chunk(tag, ctab_payload))

            if not is_sff2:
                cntt_payload = struct.pack(
                    ">BBBB",
                    ct.source_channel & 0x0F,
                    ct.dest_channel & 0x0F,
                    ntr & 0x07,
                    ntt & 0x0F,
                )
                seg_body.extend(_chunk(b"Cntt", cntt_payload))

        cseg_list.extend(_chunk(b"CSEG", bytes(seg_body)))

    return _chunk(b"CASM", bytes(cseg_list))


def _serialize_otsc(project: StyleProject) -> bytes:
    if not project.ots:
        return b""
    ots_body = bytearray()
    for preset in project.ots[:4]:
        trk = bytearray()
        trk.extend(encode_vlq(0) + _meta(0x03, preset.name.encode("latin1", errors="replace")[:32]))
        if preset.pad_link:
            pad_text = f"PAD:{preset.pad_link}".encode("latin1", errors="replace")
            trk.extend(encode_vlq(0) + _meta(0x01, pad_text))

        parts = [
            (0, preset.right1_msb, preset.right1_lsb, preset.right1_pc, preset.right1_vol),
            (1, preset.right2_msb, preset.right2_lsb, preset.right2_pc, preset.right2_vol),
            (2, preset.right3_msb, preset.right3_lsb, preset.right3_pc, preset.right3_vol),
            (3, preset.left_msb, preset.left_lsb, preset.left_pc, preset.left_vol),
        ]
        for ch0, msb, lsb, pc, vol in parts:
            trk.extend(encode_vlq(0) + bytes([0xB0 | ch0, 0, msb & 0x7F]))
            trk.extend(encode_vlq(0) + bytes([0xB0 | ch0, 32, lsb & 0x7F]))
            trk.extend(encode_vlq(0) + bytes([0xC0 | ch0, pc & 0x7F]))
            trk.extend(encode_vlq(0) + bytes([0xB0 | ch0, 7, vol & 0x7F]))

        trk.extend(encode_vlq(0) + _meta(0x2F, b""))
        ots_body.extend(_chunk(b"MTrk", bytes(trk)))

    return _chunk(b"OTSc", bytes(ots_body))


def _serialize_aasm(project: StyleProject) -> bytes:
    audio = project.audio_style
    aseg_body = bytearray()
    sec_names = [w.section for w in audio.wav_entries] or [s.name for s in project.sections]
    aseg_body.extend(_chunk(b"Sdec", ",".join(sec_names).encode("latin1", errors="replace")))

    atab_payload = struct.pack(">BB", len(audio.wav_entries) & 0xFF, 1)
    aseg_body.extend(_chunk(b"Atab", atab_payload))

    amix_payload = struct.pack(
        ">BBBB",
        audio.amix_volume & 0x7F,
        audio.amix_pan & 0x7F,
        audio.amix_reverb & 0x7F,
        1 if audio.amix_muted else 0,
    )
    aseg_body.extend(_chunk(b"AMix", amix_payload))
    return _chunk(b"AASM", _chunk(b"ASEG", bytes(aseg_body)))


def _serialize_afil(project: StyleProject) -> bytes:
    afil_body = bytearray()
    afil_body.extend(_chunk(b"DSg ", struct.pack(">I", len(project.audio_style.wav_entries))))
    afil_body.extend(_chunk(b"ANdc", struct.pack(">H", len(project.audio_style.wav_entries))))

    for wav_entry in project.audio_style.wav_entries:
        awav_body = bytearray()
        awav_body.extend(_chunk(b"Sdec", wav_entry.section.encode("latin1", errors="replace")))
        awav_body.extend(_chunk(b"WAVE", wav_entry.name.encode("latin1", errors="replace")[:64]))
        awav_body.extend(_chunk(b"Afmt", struct.pack(">IHH", wav_entry.sample_rate, wav_entry.channels, wav_entry.bits_per_sample)))
        awav_body.extend(_chunk(b"Sfmt", struct.pack(">fI", float(wav_entry.bpm), len(wav_entry.slice_points))))
        spnt_bytes = b"".join(struct.pack(">I", int(p)) for p in wav_entry.slice_points)
        awav_body.extend(_chunk(b"SPnt", spnt_bytes))
        raw_pcm = base64.b64decode(wav_entry.pcm_base64) if wav_entry.pcm_base64 else b""
        awav_body.extend(_chunk(b"Adat", raw_pcm))
        afil_body.extend(_chunk(b"AWav", bytes(awav_body)))

    return _chunk(b"AFil", bytes(afil_body))


# ---------------------------------------------------------------------------
# Parser: .STY bytes -> StyleProject
# ---------------------------------------------------------------------------

def parse_sty(data: bytes, filename: str = "Imported.S837.STY") -> Dict[str, Any]:
    """Parse any Yamaha SFF1 / SFF2 / Audio Style .STY binary into StyleProject + raw chunk metadata."""
    pos = 0
    chunks: List[Tuple[str, bytes]] = []
    while pos + 8 <= len(data):
        tag = data[pos:pos + 4].decode("latin1", errors="replace")
        length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + length]
        chunks.append((tag, body))
        pos += 8 + length

    chunk_summary = [{"tag": t, "size": len(b)} for t, b in chunks]
    mthd_info = {"format": 0, "tracks": 1, "ppqn": 480}
    mtrk_body = b""
    casm_body = b""
    otsc_body = b""
    aasm_body = b""
    afil_body = b""

    for tag, body in chunks:
        if tag == "MThd" and len(body) >= 6:
            fmt, ntrks, div = struct.unpack(">HHH", body[:6])
            mthd_info = {"format": fmt, "tracks": ntrks, "ppqn": div}
        elif tag == "MTrk" and not mtrk_body:
            mtrk_body = body
        elif tag == "CASM":
            casm_body = body
        elif tag == "OTSc":
            otsc_body = body
        elif tag == "AASM":
            aasm_body = body
        elif tag == "AFil":
            afil_body = body

    ppqn = mthd_info["ppqn"] or 480
    parsed_mtrk = _parse_mtrk(mtrk_body, ppqn, filename)
    casm_segs = _parse_casm(casm_body) if casm_body else []
    ots_list = _parse_otsc(otsc_body) if otsc_body else []
    audio_data = _parse_audio_chunks(aasm_body, afil_body)

    format_mode = parsed_mtrk["format_mode"]
    if aasm_body or afil_body:
        format_mode = "AUDIO"

    cat_code = "S837"
    parts = filename.split(".")
    if len(parts) >= 3 and len(parts[-2]) == 4:
        cat_code = parts[-2]

    project = StyleProject(
        title=parsed_mtrk["title"],
        category_code=cat_code,
        format_mode=format_mode,
        master_bpm=parsed_mtrk["master_bpm"],
        master_time_sig=parsed_mtrk["master_time_sig"],
        ppqn=ppqn,
        channels=parsed_mtrk["channels"],
        sections=parsed_mtrk["sections"],
        casm=casm_segs if casm_segs else [],
        ots=ots_list if ots_list else [],
        audio_style=audio_data,
    )

    return {
        "project": project,
        "mthd": mthd_info,
        "chunks": chunk_summary,
        "diagnostics": parsed_mtrk["diagnostics"],
    }


def _parse_mtrk(data: bytes, ppqn: int, filename: str) -> Dict[str, Any]:
    pos = 0
    abs_tick = 0
    running_status = 0

    title = filename.rsplit(".", 1)[0]
    format_mode = "SFF1"
    master_bpm = 120.0
    master_time_sig = "4/4"
    channels = {ch: ChannelConfig(channel=ch) for ch in range(9, 17)}

    cur_msb: Dict[int, int] = {}
    cur_lsb: Dict[int, int] = {}
    seen_sint = False
    mid_file_pcs = 0

    raw_markers: List[Tuple[int, str]] = []
    raw_tempos: List[Tuple[int, float]] = []
    raw_notes: List[Tuple[int, int, int, int, int]] = []  # start, ch, note, vel, dur
    raw_ccs: List[Tuple[int, int, int, int]] = []
    open_notes: Dict[Tuple[int, int], Tuple[int, int]] = {}
    end_tick = 0

    while pos < len(data):
        delta, pos = decode_vlq(data, pos)
        abs_tick += delta
        end_tick = max(end_tick, abs_tick)
        if pos >= len(data):
            break

        status = data[pos]
        if status < 0x80:
            status = running_status
        else:
            pos += 1
            if status < 0xF0:
                running_status = status

        if status == 0xFF:
            if pos >= len(data):
                break
            meta_type = data[pos]
            pos += 1
            length, pos = decode_vlq(data, pos)
            payload = data[pos:pos + length]
            pos += length
            if meta_type == 0x03:
                txt = payload.decode("latin1", errors="replace").strip("\x00").strip()
                if txt:
                    title = txt
            elif meta_type == 0x06:
                m_txt = payload.decode("latin1", errors="replace").strip("\x00").strip()
                if m_txt in ("SFF1", "SFF2"):
                    format_mode = m_txt
                elif m_txt == "SInt":
                    seen_sint = True
                elif m_txt not in ("Triplet",):
                    raw_markers.append((abs_tick, m_txt))
            elif meta_type == 0x51 and len(payload) == 3:
                us = (payload[0] << 16) | (payload[1] << 8) | payload[2]
                if us > 0:
                    bpm = round(60_000_000.0 / us, 2)
                    raw_tempos.append((abs_tick, bpm))
                    if len(raw_tempos) == 1:
                        master_bpm = bpm
            elif meta_type == 0x58 and len(payload) >= 2:
                num = payload[0]
                den = 2 ** payload[1]
                master_time_sig = f"{num}/{den}"
        elif status in (0xF0, 0xF7):
            length, pos = decode_vlq(data, pos)
            pos += length
        elif 0x80 <= status < 0xF0:
            msg_type = status & 0xF0
            ch = (status & 0x0F) + 1
            if msg_type in (0xC0, 0xD0):
                d1 = data[pos] if pos < len(data) else 0
                pos += 1
                if msg_type == 0xC0 and 9 <= ch <= 16:
                    if seen_sint and raw_markers:
                        mid_file_pcs += 1
                    channels[ch].pc = d1
                    if ch in cur_msb:
                        channels[ch].msb = cur_msb[ch]
                        if cur_msb[ch] == 62 and ch in (9, 10):
                            channels[ch].is_yem_kit = True
                    if ch in cur_lsb:
                        channels[ch].lsb = cur_lsb[ch]
            else:
                d1 = data[pos] if pos < len(data) else 0
                d2 = data[pos + 1] if pos + 1 < len(data) else 0
                pos += 2
                if msg_type == 0x90 and d2 > 0:
                    if 9 <= ch <= 16:
                        open_notes[(ch, d1)] = (abs_tick, d2)
                elif msg_type == 0x80 or (msg_type == 0x90 and d2 == 0):
                    key = (ch, d1)
                    if key in open_notes:
                        st, vel = open_notes.pop(key)
                        raw_notes.append((st, ch, d1, vel, max(1, abs_tick - st)))
                elif msg_type == 0xB0 and 9 <= ch <= 16:
                    if d1 == 0:
                        cur_msb[ch] = d2
                    elif d1 == 32:
                        cur_lsb[ch] = d2
                    elif not raw_markers:
                        if d1 == 7:
                            channels[ch].volume = d2
                        elif d1 == 10:
                            channels[ch].pan = d2
                        elif d1 == 11:
                            channels[ch].expression = d2
                        elif d1 == 91:
                            channels[ch].reverb = d2
                        elif d1 == 93:
                            channels[ch].chorus = d2
                        elif d1 == 94:
                            channels[ch].variation = d2
                        elif d1 == 74:
                            channels[ch].cutoff = d2
                        elif d1 == 71:
                            channels[ch].resonance = d2
                        elif d1 == 73:
                            channels[ch].attack = d2
                        elif d1 == 72:
                            channels[ch].release = d2
                    else:
                        raw_ccs.append((abs_tick, ch, d1, d2))
        else:
            break

    # Build SectionData list from markers
    bar_ticks = ticks_per_bar(master_time_sig, ppqn)
    sections: List[SectionData] = []
    if not raw_markers:
        raw_markers = [(0, "Main A")]

    for idx, (sec_start, sec_name) in enumerate(raw_markers):
        sec_end = raw_markers[idx + 1][0] if idx + 1 < len(raw_markers) else max(sec_start + bar_ticks, end_tick)
        dur_ticks = max(bar_ticks, sec_end - sec_start)
        bars = max(1, int(round(dur_ticks / float(bar_ticks))))

        sec_tempos = [b for t, b in raw_tempos if sec_start <= t < sec_end]
        sec_bpm = sec_tempos[0] if sec_tempos else master_bpm
        sec_end_bpm = sec_tempos[-1] if len(sec_tempos) > 1 and abs(sec_tempos[-1] - sec_bpm) > 0.5 else None

        sec_notes = [
            MidiNoteEvent(tick=st - sec_start, channel=ch, note=n, velocity=v, duration=d)
            for (st, ch, n, v, d) in raw_notes
            if sec_start <= st < sec_end
        ]
        sec_ccs = [
            MidiCCEvent(tick=t - sec_start, channel=ch, cc=cc, value=val)
            for (t, ch, cc, val) in raw_ccs
            if sec_start <= t < sec_end
        ]
        sections.append(
            SectionData(
                name=sec_name,
                bar_length=bars,
                time_sig=master_time_sig,
                bpm=sec_bpm,
                end_bpm=sec_end_bpm,
                notes=sec_notes,
                cc_events=sec_ccs,
            )
        )

    return {
        "title": title,
        "format_mode": format_mode,
        "master_bpm": master_bpm,
        "master_time_sig": master_time_sig,
        "channels": channels,
        "sections": sections,
        "diagnostics": {
            "mid_file_pcs": mid_file_pcs,
            "total_notes": len(raw_notes),
            "tempo_events": len(raw_tempos),
        },
    }


def _iter_subchunks(data: bytes) -> List[Tuple[str, bytes]]:
    out = []
    pos = 0
    while pos + 8 <= len(data):
        tag = data[pos:pos + 4].decode("latin1", errors="replace")
        length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + length]
        out.append((tag, body))
        pos += 8 + length
    return out


def _parse_casm(data: bytes) -> List[CasmSegment]:
    segments: List[CasmSegment] = []
    for tag, body in _iter_subchunks(data):
        if tag != "CSEG":
            continue
        sec_names: List[str] = []
        ctabs: List[CtabEntry] = []
        for sub_tag, sub_body in _iter_subchunks(body):
            if sub_tag == "Sdec":
                raw = sub_body.decode("latin1", errors="replace").strip("\x00")
                sec_names = [s.strip() for s in raw.split(",") if s.strip()]
            elif sub_tag in ("Ctab", "Ctb2") and len(sub_body) >= 26:
                src_ch = sub_body[0]
                name = sub_body[1:9].decode("ascii", errors="replace").strip("\x00 ")
                dest_ch = sub_body[9]
                editable = bool(sub_body[10])
                note_mute = struct.unpack(">I", sub_body[11:15])[0]
                mute_val = int.from_bytes(sub_body[15:20], "big")
                matrix = [(mute_val >> i) & 1 for i in range(34)]
                src_root = sub_body[20]
                src_type = sub_body[21]
                ntr = sub_body[22]
                ntt = sub_body[23]
                high_key = sub_body[24]
                note_low = sub_body[25]
                note_high = sub_body[26] if len(sub_body) > 26 else 127
                rtr = sub_body[27] if len(sub_body) > 27 else 2
                ctabs.append(
                    CtabEntry(
                        source_channel=src_ch,
                        name=name or f"Ch{dest_ch + 1}",
                        dest_channel=dest_ch,
                        editable=editable,
                        note_mute_bits=note_mute,
                        chord_mute_matrix=matrix,
                        source_root=src_root,
                        source_chord_type=src_type,
                        ntr=ntr,
                        ntt=ntt,
                        high_key=high_key,
                        note_low=note_low,
                        note_high=note_high,
                        rtr=rtr,
                    )
                )
        if sec_names or ctabs:
            segments.append(CasmSegment(sections=sec_names, ctabs=ctabs))
    return segments


def _parse_otsc(data: bytes) -> List[OtsPreset]:
    presets: List[OtsPreset] = []
    slot = 1
    for tag, body in _iter_subchunks(data):
        if tag != "MTrk":
            continue
        p = OtsPreset(slot=slot, name=f"OTS {slot}")
        pos = 0
        running = 0
        msb_map: Dict[int, int] = {}
        lsb_map: Dict[int, int] = {}
        while pos < len(body):
            _, pos = decode_vlq(body, pos)
            if pos >= len(body):
                break
            st = body[pos]
            if st < 0x80:
                st = running
            else:
                pos += 1
                if st < 0xF0:
                    running = st
            if st == 0xFF:
                mt = body[pos]
                pos += 1
                ln, pos = decode_vlq(body, pos)
                pl = body[pos:pos + ln]
                pos += ln
                if mt == 0x03:
                    p.name = pl.decode("latin1", errors="replace").strip("\x00")
                elif mt == 0x01:
                    txt = pl.decode("latin1", errors="replace")
                    if txt.startswith("PAD:"):
                        p.pad_link = txt[4:]
            elif st in (0xF0, 0xF7):
                ln, pos = decode_vlq(body, pos)
                pos += ln
            elif 0x80 <= st < 0xF0:
                mt = st & 0xF0
                ch0 = st & 0x0F
                if mt in (0xC0, 0xD0):
                    d1 = body[pos]
                    pos += 1
                    if mt == 0xC0:
                        if ch0 == 0:
                            p.right1_pc = d1
                            p.right1_msb = msb_map.get(0, 0)
                            p.right1_lsb = lsb_map.get(0, 0)
                        elif ch0 == 1:
                            p.right2_pc = d1
                            p.right2_msb = msb_map.get(1, 0)
                            p.right2_lsb = lsb_map.get(1, 0)
                        elif ch0 == 2:
                            p.right3_pc = d1
                            p.right3_msb = msb_map.get(2, 0)
                            p.right3_lsb = lsb_map.get(2, 0)
                        elif ch0 == 3:
                            p.left_pc = d1
                            p.left_msb = msb_map.get(3, 0)
                            p.left_lsb = lsb_map.get(3, 0)
                else:
                    d1 = body[pos]
                    d2 = body[pos + 1]
                    pos += 2
                    if mt == 0xB0:
                        if d1 == 0:
                            msb_map[ch0] = d2
                        elif d1 == 32:
                            lsb_map[ch0] = d2
                        elif d1 == 7:
                            if ch0 == 0:
                                p.right1_vol = d2
                            elif ch0 == 1:
                                p.right2_vol = d2
                            elif ch0 == 2:
                                p.right3_vol = d2
                            elif ch0 == 3:
                                p.left_vol = d2
        presets.append(p)
        slot += 1
    return presets


def _parse_audio_chunks(aasm_body: bytes, afil_body: bytes) -> AudioStyleData:
    audio = AudioStyleData()
    if aasm_body:
        for tag, body in _iter_subchunks(aasm_body):
            if tag == "ASEG":
                for stag, sbody in _iter_subchunks(body):
                    if stag == "AMix" and len(sbody) >= 4:
                        audio.amix_volume = sbody[0]
                        audio.amix_pan = sbody[1]
                        audio.amix_reverb = sbody[2]
                        audio.amix_muted = bool(sbody[3])
    if afil_body:
        for tag, body in _iter_subchunks(afil_body):
            if tag == "AWav":
                entry = AudioWavEntry(section="Main A")
                for wtag, wbody in _iter_subchunks(body):
                    if wtag == "Sdec":
                        entry.section = wbody.decode("latin1", errors="replace").strip("\x00")
                    elif wtag == "WAVE":
                        entry.name = wbody.decode("latin1", errors="replace").strip("\x00")
                    elif wtag == "Afmt" and len(wbody) >= 8:
                        entry.sample_rate, entry.channels, entry.bits_per_sample = struct.unpack(">IHH", wbody[:8])
                    elif wtag == "Sfmt" and len(wbody) >= 8:
                        entry.bpm, _ = struct.unpack(">fI", wbody[:8])
                    elif wtag == "SPnt":
                        cnt = len(wbody) // 4
                        entry.slice_points = list(struct.unpack(f">{cnt}I", wbody[:cnt * 4]))
                    elif wtag == "Adat":
                        entry.pcm_base64 = base64.b64encode(wbody).decode("ascii")
                audio.wav_entries.append(entry)
    return audio


def extract_wav_bytes_from_entry(entry: AudioWavEntry) -> bytes:
    """Wrap raw PCM bytes from AudioWavEntry into a standard RIFF WAV file."""
    raw_pcm = base64.b64decode(entry.pcm_base64) if entry.pcm_base64 else b""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(entry.channels)
        wf.setsampwidth(entry.bits_per_sample // 8)
        wf.setframerate(entry.sample_rate)
        wf.writeframes(raw_pcm)
    return buf.getvalue()
