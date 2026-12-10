from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Tuple

from .models import (
    CasmSegment,
    CtabEntry,
    MidiCCEvent,
    MidiNoteEvent,
    SectionData,
    StyleProject,
    ticks_per_bar,
)


def _bar_ticks(sec: SectionData) -> int:
    return ticks_per_bar(sec.time_sig, 480)


def generate_auto_bass(sec: SectionData, preset: str = "root_fifth", intensity: int = 2) -> List[MidiNoteEvent]:
    """
    Generate kick-locked Bassline (Ch 11) in C Major (safe E1=28 to G3=55 range).
    Presets: root_fifth, octave_pop, sustained_ballad, syncopated_funk, walking_jazz, megavoice_slide
    """
    bt = _bar_ticks(sec)
    # Find kick ticks on Ch 9/10 (notes 35, 36)
    kick_ticks = sorted({n.tick for n in sec.notes if n.channel in (9, 10) and n.note in (35, 36)})
    out: List[MidiNoteEvent] = []

    for bar in range(sec.bar_length):
        b0 = bar * bt
        if preset == "sustained_ballad":
            out.append(MidiNoteEvent(tick=b0, channel=11, note=36, velocity=96, duration=bt - 20))
        elif preset == "octave_pop":
            step = 240
            for idx, t in enumerate(range(b0, b0 + bt, step)):
                note = 36 if idx % 2 == 0 else 48
                vel = 104 if idx % 2 == 0 else 88
                out.append(MidiNoteEvent(tick=t, channel=11, note=note, velocity=vel, duration=180))
        elif preset == "syncopated_funk":
            pattern = [(0, 36, 110, 180), (360, 36, 95, 110), (720, 43, 98, 160), (960, 48, 102, 160), (1320, 43, 90, 110)]
            for off, n, v, d in pattern:
                if off < bt:
                    out.append(MidiNoteEvent(tick=b0 + off, channel=11, note=n, velocity=v, duration=min(d, bt - off - 10)))
        elif preset == "walking_jazz":
            walk = [36, 40, 43, 45]
            for q in range(4):
                off = q * 480
                if off < bt:
                    out.append(MidiNoteEvent(tick=b0 + off, channel=11, note=walk[q % 4], velocity=95, duration=440))
        elif preset == "megavoice_slide":
            out.append(MidiNoteEvent(tick=b0, channel=11, note=36, velocity=105, duration=420))
            if bt >= 960:
                out.append(MidiNoteEvent(tick=b0 + 720, channel=11, note=43, velocity=118, duration=120))  # slide articulation
                out.append(MidiNoteEvent(tick=b0 + 960, channel=11, note=36, velocity=100, duration=420))
        else:  # root_fifth (Bollywood/Folk)
            bar_kicks = [k for k in kick_ticks if b0 <= k < b0 + bt]
            if bar_kicks:
                for i, kt in enumerate(bar_kicks):
                    n = 36 if i % 2 == 0 else 43
                    out.append(MidiNoteEvent(tick=kt, channel=11, note=n, velocity=102, duration=220))
            else:
                out.append(MidiNoteEvent(tick=b0, channel=11, note=36, velocity=105, duration=420))
                if bt >= 960:
                    out.append(MidiNoteEvent(tick=b0 + bt // 2, channel=11, note=43, velocity=95, duration=420))

        if intensity >= 3 and bt >= 1440:
            out.append(MidiNoteEvent(tick=b0 + bt - 240, channel=11, note=43, velocity=86, duration=180))

    return out


def generate_auto_chords(sec: SectionData, strum_ms: int = 16) -> Tuple[List[MidiNoteEvent], List[MidiNoteEvent]]:
    """
    Generate Ch 12 (Chord 1 Comping) & Ch 13 (Chord 2 Guitar Strum with micro-strum spread) in C Major.
    """
    bt = _bar_ticks(sec)
    strum_ticks = max(4, int(round((strum_ms / 1000.0) * (sec.bpm / 60.0) * 480.0)))
    c_maj = [60, 64, 67, 72]
    ch12: List[MidiNoteEvent] = []
    ch13: List[MidiNoteEvent] = []

    for bar in range(sec.bar_length):
        b0 = bar * bt
        # Ch 12 piano/comping on beats 1 and 3
        for off in (0, bt // 2):
            for n in c_maj[:3]:
                ch12.append(MidiNoteEvent(tick=b0 + off, channel=12, note=n, velocity=84, duration=360))
        # Ch 13 guitar strum with 10-25ms spread
        for off in (0, 360, 720, 1080, 1440):
            if off >= bt:
                continue
            for idx, n in enumerate(c_maj):
                t = b0 + off + idx * strum_ticks
                if t < b0 + bt:
                    ch13.append(MidiNoteEvent(tick=t, channel=13, note=n, velocity=78 + idx * 3, duration=220))

    return ch12, ch13


def generate_auto_pad_and_phrases(sec: SectionData) -> Tuple[List[MidiNoteEvent], List[MidiCCEvent], List[MidiNoteEvent], List[MidiNoteEvent]]:
    """
    Generate Ch 14 Pad (with CC 11 expression swell) and Ch 15/16 Phrase 1 & 2 hooks in C Major.
    """
    bt = _bar_ticks(sec)
    ch14: List[MidiNoteEvent] = []
    ccs: List[MidiCCEvent] = []
    ch15: List[MidiNoteEvent] = []
    ch16: List[MidiNoteEvent] = []

    for bar in range(sec.bar_length):
        b0 = bar * bt
        for n in (60, 64, 67):
            ch14.append(MidiNoteEvent(tick=b0, channel=14, note=n, velocity=76, duration=bt - 20))
        # CC 11 swell across bar
        for step in range(4):
            val = 75 + step * 15
            ccs.append(MidiCCEvent(tick=b0 + step * (bt // 4), channel=14, cc=11, value=min(127, val)))

        # Ch 15 Phrase 1 arpeggio
        arp = [72, 76, 79, 76]
        for idx, n in enumerate(arp):
            off = idx * (bt // 4)
            ch15.append(MidiNoteEvent(tick=b0 + off, channel=15, note=n, velocity=82, duration=200))

        # Ch 16 Phrase 2 counter-melody
        ch16.append(MidiNoteEvent(tick=b0, channel=16, note=79, velocity=86, duration=420))
        if bt >= 960:
            ch16.append(MidiNoteEvent(tick=b0 + bt // 2, channel=16, note=76, velocity=80, duration=420))

    return ch14, ccs, ch15, ch16


def generate_full_8ch_groove(sec: SectionData, genre: str = "bollywood_romantic") -> SectionData:
    """
    Populate Ch 9-16 simultaneously with a cohesive 8-channel genre groove.
    Genres: bollywood_romantic, sufi_qawwali, pop_ballad, funk_disco, acoustic_unplugged
    """
    bt = _bar_ticks(sec)
    notes: List[MidiNoteEvent] = []
    ccs: List[MidiCCEvent] = []

    for bar in range(sec.bar_length):
        b0 = bar * bt
        if genre == "sufi_qawwali":
            # Clap + Tabla/Dholak driving groove
            for q in range(0, bt, 240):
                notes.append(MidiNoteEvent(tick=b0 + q, channel=9, note=39 if (q // 240) % 2 == 1 else 36, velocity=108, duration=120))
                notes.append(MidiNoteEvent(tick=b0 + q, channel=10, note=48 if q % 480 == 0 else 50, velocity=100, duration=120))
            bass_preset = "root_fifth"
        elif genre == "funk_disco":
            for q in range(0, bt, 240):
                if q % 480 == 0:
                    notes.append(MidiNoteEvent(tick=b0 + q, channel=9, note=36, velocity=114, duration=120))
                if q in (480, 1440):
                    notes.append(MidiNoteEvent(tick=b0 + q, channel=9, note=38, velocity=110, duration=120))
                notes.append(MidiNoteEvent(tick=b0 + q, channel=9, note=42 if q % 480 == 0 else 46, velocity=86, duration=100))
            bass_preset = "syncopated_funk"
        elif genre == "pop_ballad":
            notes.append(MidiNoteEvent(tick=b0, channel=9, note=36, velocity=104, duration=120))
            if bt >= 960:
                notes.append(MidiNoteEvent(tick=b0 + 480, channel=9, note=38, velocity=94, duration=120))
                notes.append(MidiNoteEvent(tick=b0 + 960, channel=9, note=36, velocity=98, duration=120))
                if bt >= 1440:
                    notes.append(MidiNoteEvent(tick=b0 + 1440, channel=9, note=38, velocity=96, duration=120))
            for q in range(0, bt, 240):
                notes.append(MidiNoteEvent(tick=b0 + q, channel=9, note=42, velocity=76, duration=100))
            bass_preset = "sustained_ballad"
        elif genre == "acoustic_unplugged":
            notes.append(MidiNoteEvent(tick=b0, channel=9, note=36, velocity=96, duration=120))
            for q in range(0, bt, 240):
                notes.append(MidiNoteEvent(tick=b0 + q, channel=10, note=54 if q % 480 == 0 else 56, velocity=84, duration=110))
            bass_preset = "root_fifth"
        else:  # bollywood_romantic
            notes.append(MidiNoteEvent(tick=b0, channel=9, note=36, velocity=108, duration=120))
            if bt >= 1440:
                notes.append(MidiNoteEvent(tick=b0 + 720, channel=9, note=36, velocity=96, duration=120))
                notes.append(MidiNoteEvent(tick=b0 + 480, channel=9, note=38, velocity=92, duration=120))
                notes.append(MidiNoteEvent(tick=b0 + 1440, channel=9, note=38, velocity=96, duration=120))
            for q in range(0, bt, 240):
                notes.append(MidiNoteEvent(tick=b0 + q, channel=9, note=42, velocity=80, duration=90))
                notes.append(MidiNoteEvent(tick=b0 + q, channel=10, note=38 if q % 480 == 0 else 40, velocity=92, duration=110))
            bass_preset = "root_fifth"

    sec.notes = notes
    sec.notes.extend(generate_auto_bass(sec, preset=bass_preset))
    ch12, ch13 = generate_auto_chords(sec)
    ch14, pad_ccs, ch15, ch16 = generate_auto_pad_and_phrases(sec)
    sec.notes.extend(ch12 + ch13 + ch14 + ch15 + ch16)
    sec.cc_events = ccs + pad_ccs
    return sec


def generate_ratchet_notes(
    tick: int,
    channel: int,
    note: int,
    subdivisions: int = 4,
    total_ticks: int = 240,
    curve: str = "crescendo",
    base_vel: int = 100,
) -> List[MidiNoteEvent]:
    """Generate Logic-style ratchet/roll subdivisions (1/32, 1/64, triplets)."""
    step = max(10, total_ticks // max(1, subdivisions))
    out: List[MidiNoteEvent] = []
    for i in range(subdivisions):
        frac = i / max(1, subdivisions - 1)
        if curve == "crescendo":
            vel = int(round(base_vel * (0.45 + 0.55 * frac)))
        elif curve == "decrescendo":
            vel = int(round(base_vel * (1.0 - 0.55 * frac)))
        else:  # alternating
            vel = base_vel if i % 2 == 0 else int(base_vel * 0.65)
        out.append(
            MidiNoteEvent(
                tick=tick + i * step,
                channel=channel,
                note=note,
                velocity=max(1, min(127, vel)),
                duration=max(10, step - 5),
            )
        )
    return out


def generate_tihai_fill(sec: SectionData, channel: int = 10, note: int = 38) -> List[MidiNoteEvent]:
    """
    Generate a 3-phrase Indian Tihai cadence landing cleanly on the downbeat of the next bar.
    """
    bt = _bar_ticks(sec)
    b0 = max(0, (sec.bar_length - 1) * bt)
    phrase_len = bt // 3
    out: List[MidiNoteEvent] = []
    for rep in range(3):
        start = b0 + rep * phrase_len
        hits = [0, phrase_len // 4, phrase_len // 2]
        for idx, h in enumerate(hits):
            vel = min(127, 88 + rep * 10 + idx * 6)
            out.append(MidiNoteEvent(tick=start + h, channel=channel, note=note if idx < 2 else 40, velocity=vel, duration=90))
    return out


def escalate_main_a_to_d(project: StyleProject) -> None:
    """
    Main A -> Main D Auto-Escalator: builds Main B, C, D from Main A with progressive density & velocity.
    """
    main_a = next((s for s in project.sections if s.name == "Main A"), None)
    if not main_a:
        return
    multipliers = {"Main B": (1.06, 1), "Main C": (1.12, 2), "Main D": (1.18, 3)}
    for target_name, (vel_mult, extra_level) in multipliers.items():
        target = next((s for s in project.sections if s.name == target_name), None)
        if not target:
            continue
        target.bar_length = main_a.bar_length
        target.time_sig = main_a.time_sig
        target.bpm = main_a.bpm
        new_notes = [
            MidiNoteEvent(
                tick=n.tick,
                channel=n.channel,
                note=n.note,
                velocity=min(127, int(round(n.velocity * vel_mult))),
                duration=n.duration,
            )
            for n in main_a.notes
        ]
        bt = _bar_ticks(target)
        for bar in range(target.bar_length):
            b0 = bar * bt
            if extra_level >= 1:
                new_notes.append(MidiNoteEvent(tick=b0 + bt // 2, channel=9, note=46, velocity=88, duration=120))
            if extra_level >= 2:
                for off in range(120, bt, 240):
                    new_notes.append(MidiNoteEvent(tick=b0 + off, channel=9, note=42, velocity=72, duration=80))
            if extra_level >= 3:
                new_notes.append(MidiNoteEvent(tick=b0, channel=9, note=49, velocity=105, duration=240))
        target.notes = new_notes


def convert_half_double_time(sec: SectionData, mode: str = "double") -> SectionData:
    """Scale note ticks and durations by 0.5x (double-time) or 2.0x (half-time)."""
    factor = 0.5 if mode == "double" else 2.0
    total = sec.bar_length * _bar_ticks(sec)
    sec.notes = [
        MidiNoteEvent(
            tick=int(round(n.tick * factor)) % total,
            channel=n.channel,
            note=n.note,
            velocity=n.velocity,
            duration=max(10, int(round(n.duration * factor))),
        )
        for n in sec.notes
    ]
    return sec


def apply_humanize_swing(sec: SectionData, swing_pct: float = 55.0, timing_jitter: int = 8, vel_jitter: int = 6) -> SectionData:
    """Apply subtle swing to offbeat 16th/8th notes and humanize velocity/timing."""
    rng = random.Random(42)
    swing_offset = int(round(((swing_pct - 50.0) / 50.0) * 60.0))
    total = sec.bar_length * _bar_ticks(sec)
    for n in sec.notes:
        if n.tick % 240 == 120 or n.tick % 480 == 240:
            n.tick = max(0, min(total - 1, n.tick + swing_offset))
        n.tick = max(0, min(total - 1, n.tick + rng.randint(-timing_jitter, timing_jitter)))
        n.velocity = max(1, min(127, n.velocity + rng.randint(-vel_jitter, vel_jitter)))
    return sec


def batch_loudness_normalize(project: StyleProject, target_peak: int = 112) -> StyleProject:
    """Normalize note velocities across all sections so peaks hit target_peak consistently."""
    for sec in project.sections:
        if not sec.notes:
            continue
        max_v = max(n.velocity for n in sec.notes)
        if max_v > 0 and max_v != target_peak:
            scale = target_peak / float(max_v)
            for n in sec.notes:
                n.velocity = max(1, min(127, int(round(n.velocity * scale))))
    return project


# ---------------------------------------------------------------------------
# Chord-Transition & Slash-Chord Stress Tester
# ---------------------------------------------------------------------------

CHORD_TEMPLATES: Dict[str, Tuple[int, List[int]]] = {
    "Cmaj": (0, [0, 4, 7]),
    "Cm7": (0, [0, 3, 7, 10]),
    "F#dim": (6, [0, 3, 6]),
    "Csus4": (0, [0, 5, 7]),
    "C/G": (7, [0, 4, 7]),   # bass=G, upper=C E G
    "F/A": (9, [5, 9, 0]),   # bass=A, upper=F A C
}


def stress_test_casm_chord(project: StyleProject, section_name: str, chord_name: str = "Cm7") -> Dict[str, Any]:
    """
    Simulate how PSR-SX900 CASM transposes a section's notes for complex/slash chords
    (Cm7, F#dim, Csus4, C/G, F/A) and flag range/NTT issues.
    """
    sec = next((s for s in project.sections if s.name == section_name), None)
    if not sec:
        return {"error": f"Section '{section_name}' not found"}

    bass_pc, intervals = CHORD_TEMPLATES.get(chord_name, (0, [0, 4, 7]))
    seg = next((c for c in project.casm if section_name in c.sections), project.casm[0] if project.casm else None)
    ctab_map = {ct.dest_channel + 1: ct for ct in seg.ctabs} if seg else {}

    preview_notes: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for n in sec.notes[:120]:
        ct = ctab_map.get(n.channel)
        out_note = n.note
        if ct and ct.ntr != 2:  # not bypassed
            if ct.ntt == 3:  # Bass
                octave = (n.note // 12) * 12
                out_note = octave + bass_pc
            else:
                pc = n.note % 12
                mapped_pc = intervals[pc % len(intervals)]
                out_note = (n.note // 12) * 12 + mapped_pc
            while out_note < ct.note_low:
                out_note += 12
            while out_note > ct.note_high:
                out_note -= 12
            if out_note < 24 or out_note > 108:
                warnings.append(f"Ch {n.channel} note {n.note}->{out_note} near extreme range under {chord_name}")
        preview_notes.append({"tick": n.tick, "channel": n.channel, "orig": n.note, "transposed": out_note, "vel": n.velocity})

    return {
        "section": section_name,
        "chord": chord_name,
        "tested_notes": len(preview_notes),
        "warnings": sorted(set(warnings)),
        "preview": preview_notes[:40],
    }
