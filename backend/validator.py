from __future__ import annotations

from typing import Any, Dict, List

from .models import StyleProject, ticks_per_bar
from .sty_binary import parse_sty, serialize_sty


def validate_project(project: StyleProject, sty_bytes: bytes | None = None) -> Dict[str, Any]:
    """
    Run hardware-safe PSR-SX900 validation on a StyleProject and its serialized .STY binary.
    Returns {"valid": bool, "errors": [...], "warnings": [...], "stats": {...}}.
    """
    errors: List[str] = []
    warnings: List[str] = []

    if sty_bytes is None:
        sty_bytes = serialize_sty(project)

    parsed = parse_sty(sty_bytes, f"{project.title}.{project.category_code}.STY")
    mthd = parsed["mthd"]
    chunks = {c["tag"]: c["size"] for c in parsed["chunks"]}
    diag = parsed["diagnostics"]

    # 1. MThd checks
    if mthd["format"] != 0:
        errors.append(f"MThd format must be 0 (Type 0), got {mthd['format']}")
    if mthd["tracks"] != 1:
        errors.append(f"MThd tracks must be 1, got {mthd['tracks']}")
    if mthd["ppqn"] != 480:
        errors.append(f"MThd division must be 480 PPQN, got {mthd['ppqn']}")

    # 2. Required chunks
    for req in ("MThd", "MTrk", "CASM"):
        if req not in chunks:
            errors.append(f"Missing required chunk: {req}")

    if project.format_mode == "AUDIO":
        if "AASM" not in chunks or "AFil" not in chunks:
            errors.append("Audio Style mode requires both AASM and AFil chunks.")

    # 3. Mid-file duplicate Program Change check
    if diag.get("mid_file_pcs", 0) > 0:
        errors.append(f"Detected {diag['mid_file_pcs']} duplicate mid-file Program Change(s) after SInt.")

    # 4. YEM MSB=62 check
    for ch in (9, 10):
        cfg = project.channels.get(ch)
        if cfg and cfg.is_yem_kit and cfg.msb != 62:
            errors.append(f"Channel {ch} is marked as YEM Kit but MSB is {cfg.msb} (must be 62).")

    # 5. CASM Rhythm NTR=Bypass check
    for seg in project.casm:
        for ct in seg.ctabs:
            if ct.dest_channel in (8, 9) and ct.ntr != 2:
                errors.append(f"CASM channel {ct.dest_channel + 1} ({ct.name}) must have NTR=Bypass (2), got {ct.ntr}.")

    # 6. Per-section FF 51 tempo stamp check
    parsed_proj: StyleProject = parsed["project"]
    if len(parsed_proj.sections) != len(project.sections):
        warnings.append(
            f"Section count mismatch after round-trip: expected {len(project.sections)}, parsed {len(parsed_proj.sections)}."
        )
    if diag.get("tempo_events", 0) < len(project.sections) + 1:
        errors.append(
            f"Expected at least {len(project.sections) + 1} FF 51 tempo stamps (header + 1 per section), got {diag.get('tempo_events', 0)}."
        )

    # 7. Mixed meter 6/8 <-> 3/4 tick alignment
    t_68 = ticks_per_bar("6/8", 480)
    t_34 = ticks_per_bar("3/4", 480)
    if t_68 != 1440 or t_34 != 1440:
        errors.append(f"6/8 ({t_68}) and 3/4 ({t_34}) must both equal 1440 ticks/bar at 480 PPQN.")

    # 8. Audio Style 50%-200% time-stretch boundary check
    if project.format_mode == "AUDIO" and project.audio_style.wav_entries:
        for wav in project.audio_style.wav_entries:
            base_bpm = max(20.0, float(wav.bpm))
            for sec in project.sections:
                if sec.name == wav.section or wav.section == "ALL":
                    ratio = float(sec.bpm) / base_bpm
                    if ratio < 0.5 or ratio > 2.0:
                        errors.append(
                            f"Audio Style section '{sec.name}' BPM {sec.bpm} exceeds 50%-200% PSR-SX900 time-stretch limit for {wav.name} ({base_bpm} BPM)."
                        )

    # 9. Polyphony & MIDI density guard
    max_poly = 0
    total_notes = 0
    for sec in project.sections:
        total_notes += len(sec.notes)
        # Check peak simultaneous notes in 10-tick buckets
        buckets: Dict[int, int] = {}
        for n in sec.notes:
            b = n.tick // 10
            buckets[b] = buckets.get(b, 0) + 1
            if buckets[b] > max_poly:
                max_poly = buckets[b]
        if max_poly > 48:
            warnings.append(f"Section '{sec.name}' has high simultaneous note density ({max_poly} notes in 10-tick window); consider thinning.")

    # 10. Unmapped YEM key check
    yem_by_ch = {k.channel: k for k in project.yem_kits}
    unmapped_keys: Dict[int, List[int]] = {}
    for ch in (9, 10):
        cfg = project.channels.get(ch)
        if cfg and cfg.is_yem_kit and ch in yem_by_ch:
            kmap = yem_by_ch[ch].key_map
            if kmap:
                missing = sorted({
                    n.note for sec in project.sections for n in sec.notes
                    if n.channel == ch and n.note not in kmap
                })
                if missing:
                    unmapped_keys[ch] = missing
                    warnings.append(f"Ch {ch} uses unmapped YEM notes: {missing}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "byte_size": len(sty_bytes),
            "chunks": parsed["chunks"],
            "sections": len(project.sections),
            "total_notes": total_notes,
            "peak_simultaneous_notes": max_poly,
            "unmapped_yem_keys": unmapped_keys,
        },
    }
