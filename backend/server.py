from __future__ import annotations

import base64
import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .dsp_audio import (
    audio_to_midi_drums,
    build_audio_wav_entry,
    detect_transients_spnt,
    prep_yem_wav,
)
from .generators import (
    apply_humanize_swing,
    batch_loudness_normalize,
    convert_half_double_time,
    escalate_main_a_to_d,
    generate_auto_bass,
    generate_auto_chords,
    generate_auto_pad_and_phrases,
    generate_full_8ch_groove,
    generate_ratchet_notes,
    generate_tihai_fill,
    stress_test_casm_chord,
)
from .importers import (
    assemble_mix_match,
    export_yem_build_sheet,
    generate_companion_multipad,
    generate_registration_sheet,
    import_midi_to_style,
    swap_yem_kit_in_sty,
)
from .midi_io import midi_engine
from .models import (
    CATEGORY_ICONS,
    XG_INSERT_DSP_PRESETS,
    MidiNoteEvent,
    SectionData,
    StyleProject,
)
from .sample_slicer import slice_recording_by_silence
from .sf2_builder import build_sf2_drum_kit, delete_custom_kit, get_custom_kit, list_custom_kits, save_custom_kit
from .sty_binary import extract_wav_bytes_from_entry, parse_sty, serialize_sty
from .tone_library import convert_to_wav_44k16, get_configured_tone_folder, scan_tone_folder
from .validator import validate_project


BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="PSR-SX900 Style & Drum Studio API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ProjectPayload(BaseModel):
    project: Dict[str, Any]


class GeneratorRequest(BaseModel):
    project: Dict[str, Any]
    section_name: str
    action: str
    params: Dict[str, Any] = {}


class StressTestRequest(BaseModel):
    project: Dict[str, Any]
    section_name: str
    chord_name: str = "Cm7"


class MidiPortRequest(BaseModel):
    output_port: Optional[str] = None
    input_port: Optional[str] = None


class TransportRequest(BaseModel):
    project: Dict[str, Any]
    section_name: str
    loop: bool = True


class NoteRepeatRequest(BaseModel):
    enabled: bool
    rate: str = "1/16"
    gate: float = 0.75
    swell: str = "none"
    spot_erase: bool = False


class RegSheetRequest(BaseModel):
    songs: List[Dict[str, Any]]


class ToneFolderRequest(BaseModel):
    path: str


class CustomKitPayload(BaseModel):
    id: Optional[str] = None
    name: str
    preset_num: int = 0
    zones: List[Dict[str, Any]]


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "app": "PSR-SX900 Style & Drum Studio",
        "categories": CATEGORY_ICONS,
        "dsp_presets": XG_INSERT_DSP_PRESETS,
    }


@app.get("/api/project/new")
def new_project(template: str = "bollywood_romantic") -> Dict[str, Any]:
    proj = StyleProject(title="New PSR-SX900 Style", category_code="S837", format_mode="SFF1", master_bpm=108.0)
    main_a = next((s for s in proj.sections if s.name == "Main A"), None)
    if main_a:
        generate_full_8ch_groove(main_a, genre=template)
    escalate_main_a_to_d(proj)
    return {"project": proj.to_dict()}


@app.post("/api/project/validate")
def api_validate(payload: ProjectPayload) -> Dict[str, Any]:
    proj = StyleProject.from_dict(payload.project)
    sty_bytes = serialize_sty(proj)
    return validate_project(proj, sty_bytes)


@app.post("/api/project/export_sty")
def api_export_sty(payload: ProjectPayload) -> Response:
    proj = StyleProject.from_dict(payload.project)
    sty_bytes = serialize_sty(proj)
    val = validate_project(proj, sty_bytes)
    if not val["valid"]:
        raise HTTPException(status_code=400, detail={"errors": val["errors"]})
    safe_title = "".join(c for c in proj.title if c.isalnum() or c in " _-").strip() or "Style"
    fname = f"{safe_title}.{proj.category_code}.STY"
    return Response(
        content=sty_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/project/import_sty")
async def api_import_sty(file: UploadFile = File(...)) -> Dict[str, Any]:
    data = await file.read()
    parsed = parse_sty(data, filename=file.filename or "Imported.S837.STY")
    proj: StyleProject = parsed["project"]
    return {
        "project": proj.to_dict(),
        "mthd": parsed["mthd"],
        "chunks": parsed["chunks"],
        "diagnostics": parsed["diagnostics"],
    }


@app.post("/api/project/import_midi")
async def api_import_midi(
    file: UploadFile = File(...),
    remap_1_to_8: bool = Form(True),
    chop_sections: bool = Form(True),
) -> Dict[str, Any]:
    data = await file.read()
    title = (file.filename or "Imported_MIDI").rsplit(".", 1)[0]
    proj = import_midi_to_style(data, title=title, remap_1_to_8=remap_1_to_8, chop_sections=chop_sections)
    return {"project": proj.to_dict()}


@app.post("/api/project/generate")
def api_generate(req: GeneratorRequest) -> Dict[str, Any]:
    proj = StyleProject.from_dict(req.project)
    sec = next((s for s in proj.sections if s.name == req.section_name), None)
    if not sec and req.action not in ("escalate_a_to_d", "normalize_loudness"):
        raise HTTPException(status_code=404, detail=f"Section '{req.section_name}' not found")

    act = req.action
    p = req.params
    if act == "full_8ch_groove" and sec:
        generate_full_8ch_groove(sec, genre=str(p.get("genre", "bollywood_romantic")))
    elif act == "auto_bass" and sec:
        sec.notes = [n for n in sec.notes if n.channel != 11]
        sec.notes.extend(generate_auto_bass(sec, preset=str(p.get("preset", "root_fifth")), intensity=int(p.get("intensity", 2))))
    elif act == "auto_chords" and sec:
        sec.notes = [n for n in sec.notes if n.channel not in (12, 13)]
        c12, c13 = generate_auto_chords(sec, strum_ms=int(p.get("strum_ms", 16)))
        sec.notes.extend(c12 + c13)
    elif act == "auto_pad_phrases" and sec:
        sec.notes = [n for n in sec.notes if n.channel not in (14, 15, 16)]
        c14, ccs, c15, c16 = generate_auto_pad_and_phrases(sec)
        sec.notes.extend(c14 + c15 + c16)
        sec.cc_events.extend(ccs)
    elif act == "tihai_fill" and sec:
        sec.notes.extend(generate_tihai_fill(sec, channel=int(p.get("channel", 10)), note=int(p.get("note", 38))))
    elif act == "ratchet" and sec:
        sec.notes.extend(
            generate_ratchet_notes(
                tick=int(p.get("tick", 0)),
                channel=int(p.get("channel", 9)),
                note=int(p.get("note", 38)),
                subdivisions=int(p.get("subdivisions", 4)),
                total_ticks=int(p.get("total_ticks", 240)),
                curve=str(p.get("curve", "crescendo")),
                base_vel=int(p.get("base_vel", 100)),
            )
        )
    elif act == "half_double_time" and sec:
        convert_half_double_time(sec, mode=str(p.get("mode", "double")))
    elif act == "humanize" and sec:
        apply_humanize_swing(sec, swing_pct=float(p.get("swing_pct", 55.0)))
    elif act == "escalate_a_to_d":
        escalate_main_a_to_d(proj)
    elif act == "normalize_loudness":
        batch_loudness_normalize(proj, target_peak=int(p.get("target_peak", 112)))
    else:
        raise HTTPException(status_code=400, detail=f"Unknown generator action: {act}")

    return {"project": proj.to_dict()}


@app.post("/api/casm/stress_test")
def api_casm_stress_test(req: StressTestRequest) -> Dict[str, Any]:
    proj = StyleProject.from_dict(req.project)
    return stress_test_casm_chord(proj, req.section_name, req.chord_name)


@app.post("/api/style/assemble")
async def api_style_assemble(
    base_file: UploadFile = File(...),
    donor_file: UploadFile = File(...),
    channels: str = Form("9,10"),
    clone_casm: bool = Form(False),
) -> Dict[str, Any]:
    base_proj = parse_sty(await base_file.read(), base_file.filename or "Base.STY")["project"]
    donor_proj = parse_sty(await donor_file.read(), donor_file.filename or "Donor.STY")["project"]
    ch_list = [int(x.strip()) for x in channels.split(",") if x.strip().isdigit()]
    merged = assemble_mix_match(base_proj, donor_proj, ch_list, clone_casm=clone_casm)
    return {"project": merged.to_dict()}


@app.post("/api/yem/swap_kit")
async def api_yem_swap_kit(
    file: UploadFile = File(...),
    channel: int = Form(9),
    msb: int = Form(62),
    lsb: int = Form(0),
    pc: int = Form(1),
    kit_name: str = Form("YEM Custom Kit"),
) -> Response:
    swapped = swap_yem_kit_in_sty(await file.read(), channel, msb, lsb, pc, kit_name)
    fname = file.filename or "Swapped.S837.STY"
    return Response(
        content=swapped,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/yem/prep_wav")
async def api_yem_prep_wav(file: UploadFile = File(...)) -> Response:
    prepped = prep_yem_wav(await file.read())
    fname = (file.filename or "sample").rsplit(".", 1)[0] + "_YEM_44k16.wav"
    return Response(
        content=prepped,
        media_type="audio/wav",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/yem/build_sheet")
def api_yem_build_sheet(payload: ProjectPayload) -> Dict[str, str]:
    proj = StyleProject.from_dict(payload.project)
    return {"markdown": export_yem_build_sheet(proj)}


@app.get("/api/tone-folder")
def api_get_tone_folder() -> Dict[str, Any]:
    folder = get_configured_tone_folder()
    if not folder:
        return {"folder": "", "categories": [], "tones": []}
    return scan_tone_folder(folder)


@app.post("/api/tone-folder")
def api_set_tone_folder(req: ToneFolderRequest) -> Dict[str, Any]:
    return scan_tone_folder(req.path)


@app.post("/api/tone-folder/browse")
def api_browse_tone_folder() -> Dict[str, Any]:
    res = subprocess.run(
        ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select Tones Folder")'],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return {"cancelled": True}
    return scan_tone_folder(res.stdout.strip())


@app.get("/api/tone-audio")
def api_get_tone_audio(path: str) -> Response:
    try:
        wav_bytes = convert_to_wav_44k16(path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Tone file not found")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/api/custom-kits")
def api_list_custom_kits() -> Dict[str, Any]:
    return {"kits": list_custom_kits()}


@app.post("/api/custom-kits")
def api_save_custom_kit(payload: CustomKitPayload) -> Dict[str, Any]:
    saved = save_custom_kit(payload.model_dump())
    return {"kit": saved}


@app.delete("/api/custom-kits/{kit_id}")
def api_delete_custom_kit(kit_id: str) -> Dict[str, Any]:
    ok = delete_custom_kit(kit_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Custom kit not found")
    return {"deleted": True, "id": kit_id}


@app.post("/api/custom-kits/{kit_id}/export-sf2")
def api_export_custom_kit_sf2(kit_id: str) -> Response:
    kit = get_custom_kit(kit_id)
    if not kit:
        raise HTTPException(status_code=404, detail="Custom kit not found")
    sf2_bytes = build_sf2_drum_kit(
        kit_name=kit["name"],
        zones=kit.get("zones", []),
        preset_num=int(kit.get("preset_num", 0)),
        bank_num=128,
    )
    safe_name = "".join(c for c in kit["name"] if c.isalnum() or c in " _-").strip() or "CustomKit"
    return Response(
        content=sf2_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.sf2"'},
    )


@app.post("/api/slicer/auto-slice")
async def api_slicer_auto_slice(
    file: UploadFile = File(...),
    threshold_db: float = Form(-42.0),
    min_gap_ms: float = Form(180.0),
    start_note: int = Form(36),
    prefix: str = Form("YEM_Hit"),
) -> Dict[str, Any]:
    raw = await file.read()
    return slice_recording_by_silence(
        raw,
        threshold_db=threshold_db,
        min_gap_ms=min_gap_ms,
        start_note=start_note,
        prefix=prefix,
    )


@app.post("/api/audio/slice_wav")
async def api_audio_slice_wav(
    file: UploadFile = File(...),
    section: str = Form("Main A"),
    bpm: float = Form(120.0),
    sensitivity: float = Form(0.25),
) -> Dict[str, Any]:
    raw = await file.read()
    entry = build_audio_wav_entry(raw, section=section, name=file.filename or "Loop.wav", bpm=bpm)
    trans = detect_transients_spnt(raw, sensitivity=sensitivity)
    entry.slice_points = trans["slice_points"]
    return {
        "wav_entry": entry.to_dict(),
        "waveform": trans["waveform"],
        "duration_sec": trans["duration_sec"],
    }


@app.post("/api/audio/extract_midi")
async def api_audio_extract_midi(
    file: UploadFile = File(...),
    bpm: float = Form(120.0),
    channel: int = Form(9),
    sensitivity: float = Form(0.25),
) -> Dict[str, Any]:
    raw = await file.read()
    notes = audio_to_midi_drums(raw, bpm=bpm, channel=channel, sensitivity=sensitivity)
    return {"notes": [n.to_dict() for n in notes]}


@app.post("/api/audio/extract_wav_from_project")
def api_extract_wav_from_project(payload: ProjectPayload, index: int = 0) -> Response:
    proj = StyleProject.from_dict(payload.project)
    if not proj.audio_style.wav_entries or index >= len(proj.audio_style.wav_entries):
        raise HTTPException(status_code=404, detail="No embedded Audio Style WAV entry found")
    entry = proj.audio_style.wav_entries[index]
    wav_bytes = extract_wav_bytes_from_entry(entry)
    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={"Content-Disposition": f'attachment; filename="{entry.name}"'},
    )


@app.post("/api/export/multipad")
def api_export_multipad(payload: ProjectPayload, section_name: str = "Main A") -> Response:
    proj = StyleProject.from_dict(payload.project)
    pad_bytes = generate_companion_multipad(proj, section_name=section_name)
    fname = f"{proj.title.replace(' ', '_')}.pad"
    return Response(
        content=pad_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/export/gig_bundle")
def api_export_gig_bundle(payload: ProjectPayload) -> Response:
    proj = StyleProject.from_dict(payload.project)
    sty_bytes = serialize_sty(proj)
    pad_bytes = generate_companion_multipad(proj)
    build_sheet = export_yem_build_sheet(proj)
    reg_sheet = generate_registration_sheet([
        {"song": proj.title, "style": f"{proj.title}.{proj.category_code}.STY", "bpm": proj.master_bpm, "ots": 1, "pad": f"{proj.title}.pad"}
    ])

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"STYLES/{proj.title}.{proj.category_code}.STY", sty_bytes)
        zf.writestr(f"MULTI PAD/{proj.title}.pad", pad_bytes)
        zf.writestr("DOCS/YEM_Build_Sheet.md", build_sheet)
        zf.writestr("DOCS/Registration_Memory_Sheet.md", reg_sheet)
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="PSR_SX900_Gig_Bundle.zip"'},
    )


@app.post("/api/export/reg_sheet")
def api_export_reg_sheet(req: RegSheetRequest) -> Dict[str, str]:
    return {"markdown": generate_registration_sheet(req.songs)}


# ---------------------------------------------------------------------------
# USB-MIDI & Live Transport Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/midi/ports")
def api_midi_ports() -> Dict[str, List[str]]:
    return midi_engine.list_ports()


@app.post("/api/midi/connect")
def api_midi_connect(req: MidiPortRequest) -> Dict[str, Any]:
    return midi_engine.open_ports(req.output_port, req.input_port)


@app.post("/api/midi/play")
def api_midi_play(req: TransportRequest) -> Dict[str, Any]:
    proj = StyleProject.from_dict(req.project)
    midi_engine.start_section_loop(proj, req.section_name, loop=req.loop)
    return {"playing": True, "section": req.section_name}


@app.post("/api/midi/stop")
def api_midi_stop() -> Dict[str, Any]:
    midi_engine.stop()
    rec = [n.to_dict() for n in midi_engine.recorded_notes]
    midi_engine.recorded_notes.clear()
    return {"playing": False, "recorded_notes": rec}


@app.post("/api/midi/note_repeat")
def api_midi_note_repeat(req: NoteRepeatRequest) -> Dict[str, Any]:
    midi_engine.note_repeat_enabled = req.enabled
    midi_engine.note_repeat_rate = req.rate
    midi_engine.note_repeat_gate = req.gate
    midi_engine.note_repeat_swell = req.swell
    midi_engine.spot_erase_enabled = req.spot_erase
    return {"ok": True}


@app.websocket("/ws/studio")
async def ws_studio(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        while True:
            msg = await websocket.receive_text()
            data = json.loads(msg)
            if data.get("type") == "ping":
                await websocket.send_text(json.dumps({"type": "pong", "playing": midi_engine.is_playing}))
    except WebSocketDisconnect:
        pass


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
