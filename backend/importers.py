from __future__ import annotations

import io
import json
from typing import Any, Dict, List, Optional

import mido

from .models import (
    ChannelConfig,
    MidiNoteEvent,
    SectionData,
    StyleProject,
    ticks_per_bar,
)
from .sty_binary import parse_sty, serialize_sty


def import_midi_to_style(
    midi_bytes: bytes,
    title: str = "Imported MIDI Style",
    remap_1_to_8: bool = True,
    chop_sections: bool = True,
) -> StyleProject:
    """
    Convert a Type 0 or Type 1 Standard MIDI File into a PSR-SX900 StyleProject.
    - Remaps Ch 1-8 -> Ch 9-16 if requested
    - Chops full-song MIDI into Main A/B/C/D or reads MIDI markers
    """
    mid = mido.MidiFile(file=io.BytesIO(midi_bytes))
    orig_ppqn = mid.ticks_per_beat or 480
    scale = 480.0 / float(orig_ppqn)

    bpm = 120.0
    time_sig = "4/4"
    raw_notes: List[MidiNoteEvent] = []
    markers: List[tuple[int, str]] = []

    for track in mid.tracks:
        abs_t = 0
        open_n: Dict[tuple[int, int], tuple[int, int]] = {}
        for msg in track:
            abs_t += msg.time
            t480 = int(round(abs_t * scale))
            if msg.type == "set_tempo":
                bpm = round(mido.tempo2bpm(msg.tempo), 1)
            elif msg.type == "time_signature":
                time_sig = f"{msg.numerator}/{msg.denominator}"
            elif msg.type == "marker":
                markers.append((t480, msg.text.strip()))
            elif msg.type == "note_on" and msg.velocity > 0:
                ch = msg.channel + 1
                if remap_1_to_8 and 1 <= ch <= 8:
                    ch += 8
                if 9 <= ch <= 16:
                    open_n[(ch, msg.note)] = (t480, msg.velocity)
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                ch = msg.channel + 1
                if remap_1_to_8 and 1 <= ch <= 8:
                    ch += 8
                key = (ch, msg.note)
                if key in open_n:
                    st, vel = open_n.pop(key)
                    raw_notes.append(MidiNoteEvent(tick=st, channel=ch, note=msg.note, velocity=vel, duration=max(20, t480 - st)))

    bt = ticks_per_bar(time_sig, 480)
    sections: List[SectionData] = []
    if markers and chop_sections:
        markers.sort(key=lambda x: x[0])
        max_t = max((n.tick + n.duration for n in raw_notes), default=bt * 4)
        for idx, (st, name) in enumerate(markers):
            en = markers[idx + 1][0] if idx + 1 < len(markers) else max_t
            bars = max(1, min(32, int(round((en - st) / float(bt)))))
            sec_notes = [
                MidiNoteEvent(tick=n.tick - st, channel=n.channel, note=n.note, velocity=n.velocity, duration=n.duration)
                for n in raw_notes if st <= n.tick < en
            ]
            sections.append(SectionData(name=name, bar_length=bars, time_sig=time_sig, bpm=bpm, notes=sec_notes))
    else:
        # Auto-chop 4-bar blocks into Main A..D
        names = ["Main A", "Main B", "Main C", "Main D"]
        block = 4 * bt
        for idx, name in enumerate(names):
            st = idx * block
            en = st + block
            sec_notes = [
                MidiNoteEvent(tick=n.tick - st, channel=n.channel, note=n.note, velocity=n.velocity, duration=n.duration)
                for n in raw_notes if st <= n.tick < en
            ]
            if sec_notes or idx == 0:
                sections.append(SectionData(name=name, bar_length=4, time_sig=time_sig, bpm=bpm, notes=sec_notes))

    return StyleProject(title=title, master_bpm=bpm, master_time_sig=time_sig, sections=sections)


def assemble_mix_match(
    base_project: StyleProject,
    donor_project: StyleProject,
    channels_to_take: List[int],
    clone_casm: bool = False,
) -> StyleProject:
    """
    Style Assembly & Reference Style Mix/CASM Cloner:
    Copies selected channels (9..16) and optionally mixer/CASM settings from donor into base.
    """
    for ch in channels_to_take:
        if ch in donor_project.channels:
            base_project.channels[ch] = ChannelConfig.from_dict(donor_project.channels[ch].to_dict())
        for sec in base_project.sections:
            donor_sec = next((s for s in donor_project.sections if s.name == sec.name), donor_project.sections[0] if donor_project.sections else None)
            if donor_sec:
                sec.notes = [n for n in sec.notes if n.channel != ch]
                sec.notes.extend([
                    MidiNoteEvent.from_dict(n.to_dict())
                    for n in donor_sec.notes if n.channel == ch
                ])
    if clone_casm and donor_project.casm:
        base_project.casm = donor_project.casm
    return base_project


def swap_yem_kit_in_sty(
    sty_bytes: bytes,
    channel: int,
    new_msb: int,
    new_lsb: int,
    new_pc: int,
    kit_name: str = "YEM Custom Kit",
) -> bytes:
    """Batch .sty Drum Kit Swapper: updates Bank/PC on Ch 9 or 10 and re-serializes."""
    parsed = parse_sty(sty_bytes)
    proj: StyleProject = parsed["project"]
    cfg = proj.channels.get(channel)
    if cfg:
        cfg.msb = new_msb
        cfg.lsb = new_lsb
        cfg.pc = max(0, min(127, new_pc - 1))  # 1-based user PC -> 0-based MIDI PC
        cfg.voice_name = kit_name
        cfg.is_yem_kit = (new_msb == 62)
    return serialize_sty(proj)


def generate_companion_multipad(project: StyleProject, section_name: str = "Main A") -> bytes:
    """
    Generate a Yamaha Multi Pad (.pad) SMF Type 0 file containing 4 companion phrase/percussion pads
    derived from the style's active section.
    """
    sec = next((s for s in project.sections if s.name == section_name), project.sections[0])
    mid = mido.MidiFile(type=0, ticks_per_beat=480)
    trk = mido.MidiTrack()
    mid.tracks.append(trk)
    trk.append(mido.MetaMessage("track_name", name=f"{project.title}_PAD", time=0))
    trk.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(sec.bpm), time=0))

    # Map Ch 10 & Ch 15 notes into Pad 1..4 (MIDI channels 0..3 in .pad)
    events: List[tuple[int, mido.Message]] = []
    pad_notes = [n for n in sec.notes if n.channel in (9, 10, 15, 16)][:32]
    for idx, n in enumerate(pad_notes):
        pad_ch = idx % 4
        events.append((n.tick, mido.Message("note_on", channel=pad_ch, note=n.note, velocity=n.velocity, time=0)))
        events.append((n.tick + n.duration, mido.Message("note_off", channel=pad_ch, note=n.note, velocity=0, time=0)))

    events.sort(key=lambda x: x[0])
    last_t = 0
    for abs_t, msg in events:
        msg.time = max(0, abs_t - last_t)
        trk.append(msg)
        last_t = abs_t
    trk.append(mido.MetaMessage("end_of_track", time=0))

    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()


def export_yem_build_sheet(project: StyleProject) -> str:
    """Generate a Markdown/text YEM Build Sheet showing all active drum keys & unmapped warnings."""
    lines = [
        f"# YEM Drum Kit Build Sheet — {project.title}",
        f"Format: {project.format_mode} | Master BPM: {project.master_bpm} | Meter: {project.master_time_sig}",
        "",
    ]
    for kit in project.yem_kits:
        lines.append(f"## Kit: {kit.name} (Ch {kit.channel} | MSB={kit.msb} LSB={kit.lsb} PC={kit.pc})")
        lines.append("| MIDI Note | Sample Filename | Hit Count |")
        lines.append("|-----------|-----------------|-----------|")
        counts: Dict[int, int] = {}
        for sec in project.sections:
            for n in sec.notes:
                if n.channel == kit.channel:
                    counts[n.note] = counts.get(n.note, 0) + 1
        all_notes = sorted(set(kit.key_map.keys()) | set(counts.keys()))
        for note in all_notes:
            label = kit.key_map.get(note, "**UNMAPPED**")
            fname = f"{note:03d}_{label.replace(' ', '_')}.wav"
            lines.append(f"| {note} | `{fname}` | {counts.get(note, 0)} |")
        lines.append("")
    return "\n".join(lines)


def generate_registration_sheet(songs: List[Dict[str, Any]]) -> str:
    """Generate an 8-Button PSR-SX900 Registration Memory Sheet & Gig Setlist."""
    lines = [
        "# PSR-SX900 Live Gig Setlist & 8-Button Registration Memory Sheet",
        "",
        "| Bank # | Song Title | Style File | BPM | OTS Link | Pad Link |",
        "|--------|------------|------------|-----|----------|----------|",
    ]
    for idx, s in enumerate(songs[:8], start=1):
        lines.append(
            f"| Reg {idx} | {s.get('song', 'Untitled')} | `{s.get('style', 'Style.S837.STY')}` | {s.get('bpm', 120)} | OTS {s.get('ots', 1)} | {s.get('pad', 'None')} |"
        )
    return "\n".join(lines)
