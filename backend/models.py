from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple


# Standard Yamaha PSR-SX900 Category Icon Suffixes
CATEGORY_ICONS: Dict[str, str] = {
    "S837": "World / Indian / Bollywood",
    "S084": "Indian / Folk",
    "T108": "Tyros / Acoustic World",
    "S930": "Pop & Rock",
    "S910": "Ballad",
    "S950": "Dance / Electronic",
    "S970": "R&B / Funk",
    "S750": "Jazz / Swing",
    "S650": "Latin / Percussion",
    "S500": "Country / Acoustic",
    "S400": "Unplugged / Guitar",
}

ALL_SECTION_NAMES: List[str] = [
    "Intro A", "Intro B", "Intro C",
    "Main A", "Main B", "Main C", "Main D",
    "Fill In AA", "Fill In BB", "Fill In CC", "Fill In DD", "Fill In BA",
    "Break",
    "Ending A", "Ending B", "Ending C",
]

CHANNEL_ROLES: Dict[int, str] = {
    9: "Rhythm 1",
    10: "Rhythm 2",
    11: "Bass",
    12: "Chord 1",
    13: "Chord 2",
    14: "Pad",
    15: "Phrase 1",
    16: "Phrase 2",
}

XG_INSERT_DSP_PRESETS: List[Dict[str, Any]] = [
    {"id": "thru", "name": "Thru (Bypass)", "msb": 0, "lsb": 0},
    {"id": "hall_1", "name": "Hall 1 Reverb", "msb": 1, "lsb": 0},
    {"id": "room_1", "name": "Room 1 Ambience", "msb": 2, "lsb": 0},
    {"id": "delay_lcr", "name": "Delay LCR", "msb": 5, "lsb": 0},
    {"id": "chorus_1", "name": "XG Chorus 1", "msb": 65, "lsb": 0},
    {"id": "flanger", "name": "Symphone Flanger", "msb": 67, "lsb": 0},
    {"id": "overdrive", "name": "Overdrive Amp", "msb": 96, "lsb": 0},
    {"id": "comp", "name": "VCM Compressor", "msb": 103, "lsb": 0},
    {"id": "eq_3band", "name": "3-Band Stereo EQ", "msb": 76, "lsb": 0},
    {"id": "rotary", "name": "Rotary Speaker", "msb": 71, "lsb": 0},
]


def ticks_per_bar(time_sig: str, ppqn: int = 480) -> int:
    """Calculate MIDI ticks per bar for a given time signature string."""
    parts = time_sig.strip().split("/")
    if len(parts) != 2:
        return 4 * ppqn
    num, den = int(parts[0]), int(parts[1])
    return int(num * (4.0 / den) * ppqn)


@dataclass
class MidiNoteEvent:
    tick: int  # relative to section start
    channel: int  # 9..16 (1-indexed)
    note: int  # 0..127
    velocity: int  # 1..127
    duration: int  # ticks >= 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MidiNoteEvent":
        return cls(
            tick=int(d["tick"]),
            channel=int(d["channel"]),
            note=int(d["note"]),
            velocity=int(d["velocity"]),
            duration=max(1, int(d.get("duration", 120))),
        )


@dataclass
class MidiCCEvent:
    tick: int  # relative to section start
    channel: int  # 9..16
    cc: int  # 0..127
    value: int  # 0..127

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MidiCCEvent":
        return cls(
            tick=int(d["tick"]),
            channel=int(d["channel"]),
            cc=int(d["cc"]),
            value=int(d["value"]),
        )


@dataclass
class PerKeyXGMix:
    note: int
    volume: int = 100
    pan: int = 64
    pitch_coarse: int = 64  # 64 = 0
    reverb: int = 40

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PerKeyXGMix":
        return cls(
            note=int(d["note"]),
            volume=int(d.get("volume", 100)),
            pan=int(d.get("pan", 64)),
            pitch_coarse=int(d.get("pitch_coarse", 64)),
            reverb=int(d.get("reverb", 40)),
        )


@dataclass
class ChannelConfig:
    channel: int  # 9..16
    role: str = ""
    voice_name: str = "Standard Kit 1"
    msb: int = 127
    lsb: int = 0
    pc: int = 0
    volume: int = 100
    pan: int = 64
    expression: int = 127
    reverb: int = 40
    chorus: int = 0
    variation: int = 0
    cutoff: int = 64
    resonance: int = 64
    attack: int = 64
    release: int = 64
    dsp_preset: str = "thru"
    muted: bool = False
    solo: bool = False
    is_yem_kit: bool = False

    def __post_init__(self) -> None:
        if not self.role:
            self.role = CHANNEL_ROLES.get(self.channel, f"Ch {self.channel}")
        if self.is_yem_kit and self.channel in (9, 10):
            self.msb = 62

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ChannelConfig":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class SectionData:
    name: str
    bar_length: int = 4
    time_sig: str = "4/4"
    bpm: float = 120.0
    end_bpm: Optional[float] = None  # For ritardando/accelerando ramps
    feel: str = "straight"  # straight, triplet, steady_eighth, steady_pulse
    notes: List[MidiNoteEvent] = field(default_factory=list)
    cc_events: List[MidiCCEvent] = field(default_factory=list)
    per_key_xg: Dict[int, PerKeyXGMix] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "bar_length": self.bar_length,
            "time_sig": self.time_sig,
            "bpm": self.bpm,
            "end_bpm": self.end_bpm,
            "feel": self.feel,
            "notes": [n.to_dict() for n in self.notes],
            "cc_events": [c.to_dict() for c in self.cc_events],
            "per_key_xg": {str(k): v.to_dict() for k, v in self.per_key_xg.items()},
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SectionData":
        per_key = {}
        for k, v in (d.get("per_key_xg") or {}).items():
            per_key[int(k)] = PerKeyXGMix.from_dict(v)
        return cls(
            name=d["name"],
            bar_length=int(d.get("bar_length", 4)),
            time_sig=str(d.get("time_sig", "4/4")),
            bpm=float(d.get("bpm", 120.0)),
            end_bpm=float(d["end_bpm"]) if d.get("end_bpm") is not None else None,
            feel=str(d.get("feel", "straight")),
            notes=[MidiNoteEvent.from_dict(n) for n in d.get("notes", [])],
            cc_events=[MidiCCEvent.from_dict(c) for c in d.get("cc_events", [])],
            per_key_xg=per_key,
        )


@dataclass
class CtabEntry:
    source_channel: int  # 0-indexed MIDI channel (8..15 for Ch 9..16)
    name: str  # e.g., Rhythm1, Rhythm2, Bass, Chord1, Gt Root, etc.
    dest_channel: int  # 8..15
    editable: bool = True
    note_mute_bits: int = 0xFFFFFFFF  # chord mute matrix bitmask
    chord_mute_matrix: List[int] = field(default_factory=lambda: [1] * 34)
    source_root: int = 0  # 0 = C
    source_chord_type: int = 0  # 0 = Maj
    ntr: int = 0  # 0=Root Trans, 1=Root Fixed, 2=Bypass/Guitar(SFF2)
    ntt: int = 0  # 0=Bypass, 1=Melody, 2=Chord, 3=Bass, 4=Melodic Minor, 5=Harmonic Minor, 6=Parallel
    high_key: int = 11  # B
    note_low: int = 0
    note_high: int = 127
    rtr: int = 2  # 0=Stop, 1=PitchShift, 2=PitchShiftToRoot, 3=Retrigger, 4=RetriggerToRoot

    def __post_init__(self) -> None:
        # Enforce NTR=Bypass on Rhythm 1 (ch 8) and Rhythm 2 (ch 9)
        if self.dest_channel in (8, 9) or self.name.lower().startswith("rhythm"):
            self.ntr = 2  # Bypass (Drum)
            self.ntt = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CtabEntry":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class CasmSegment:
    sections: List[str]  # Sdec comma-separated section names
    ctabs: List[CtabEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sections": list(self.sections),
            "ctabs": [c.to_dict() for c in self.ctabs],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CasmSegment":
        return cls(
            sections=list(d.get("sections", [])),
            ctabs=[CtabEntry.from_dict(c) for c in d.get("ctabs", [])],
        )


@dataclass
class OtsPreset:
    slot: int  # 1..4
    name: str = "OTS Preset"
    right1_msb: int = 0
    right1_lsb: int = 0
    right1_pc: int = 0
    right1_vol: int = 100
    right2_msb: int = 0
    right2_lsb: int = 0
    right2_pc: int = 48
    right2_vol: int = 80
    right3_msb: int = 0
    right3_lsb: int = 0
    right3_pc: int = 73
    right3_vol: int = 70
    left_msb: int = 0
    left_lsb: int = 0
    left_pc: int = 33
    left_vol: int = 75
    pad_link: str = ""  # e.g., D:/MULTI PAD/Indian_Loops.pad

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "OtsPreset":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class YEMKitEntry:
    id: str
    name: str
    msb: int = 62
    lsb: int = 0
    pc: int = 1  # 1..128 user-facing
    channel: int = 9  # 9 or 10
    map_type: str = "Custom Map"  # "GM/XG" or "Custom Map"
    key_map: Dict[int, str] = field(default_factory=dict)  # MIDI note -> sample label

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "msb": self.msb,
            "lsb": self.lsb,
            "pc": self.pc,
            "channel": self.channel,
            "map_type": self.map_type,
            "key_map": {str(k): v for k, v in self.key_map.items()},
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "YEMKitEntry":
        km = {int(k): str(v) for k, v in (d.get("key_map") or {}).items()}
        return cls(
            id=str(d["id"]),
            name=str(d["name"]),
            msb=int(d.get("msb", 62)),
            lsb=int(d.get("lsb", 0)),
            pc=int(d.get("pc", 1)),
            channel=int(d.get("channel", 9)),
            map_type=str(d.get("map_type", "Custom Map")),
            key_map=km,
        )


@dataclass
class AudioWavEntry:
    section: str  # e.g., "Main A"
    name: str = "AudioLoop.wav"
    sample_rate: int = 44100
    channels: int = 2
    bits_per_sample: int = 16
    bpm: float = 120.0
    slice_points: List[int] = field(default_factory=list)  # sample offsets (SPnt)
    pcm_base64: str = ""  # base64-encoded raw 16-bit PCM WAV bytes

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AudioWavEntry":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class AudioStyleData:
    amix_volume: int = 100
    amix_pan: int = 64
    amix_reverb: int = 25
    amix_muted: bool = False
    wav_entries: List[AudioWavEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "amix_volume": self.amix_volume,
            "amix_pan": self.amix_pan,
            "amix_reverb": self.amix_reverb,
            "amix_muted": self.amix_muted,
            "wav_entries": [w.to_dict() for w in self.wav_entries],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AudioStyleData":
        return cls(
            amix_volume=int(d.get("amix_volume", 100)),
            amix_pan=int(d.get("amix_pan", 64)),
            amix_reverb=int(d.get("amix_reverb", 25)),
            amix_muted=bool(d.get("amix_muted", False)),
            wav_entries=[AudioWavEntry.from_dict(w) for w in d.get("wav_entries", [])],
        )


@dataclass
class StyleProject:
    title: str = "New PSR-SX900 Style"
    category_code: str = "S837"
    format_mode: str = "SFF1"  # "SFF1", "SFF2", "AUDIO"
    master_bpm: float = 120.0
    master_time_sig: str = "4/4"
    ppqn: int = 480
    channels: Dict[int, ChannelConfig] = field(default_factory=dict)
    sections: List[SectionData] = field(default_factory=list)
    casm: List[CasmSegment] = field(default_factory=list)
    ots: List[OtsPreset] = field(default_factory=list)
    yem_kits: List[YEMKitEntry] = field(default_factory=list)
    audio_style: AudioStyleData = field(default_factory=AudioStyleData)

    def __post_init__(self) -> None:
        if not self.channels:
            self.channels = default_channel_configs()
        if not self.sections:
            self.sections = [
                SectionData(name="Intro A", bar_length=4, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Main A", bar_length=4, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Main B", bar_length=4, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Main C", bar_length=4, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Main D", bar_length=4, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Fill In AA", bar_length=1, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Fill In BB", bar_length=1, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Fill In CC", bar_length=1, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Fill In DD", bar_length=1, time_sig=self.master_time_sig, bpm=self.master_bpm),
                SectionData(name="Ending A", bar_length=4, time_sig=self.master_time_sig, bpm=self.master_bpm),
            ]
        if not self.casm:
            self.casm = [default_casm_segment([s.name for s in self.sections])]
        if not self.ots:
            self.ots = [
                OtsPreset(slot=1, name="Grand Piano & Strings", right1_pc=0, right2_pc=48),
                OtsPreset(slot=2, name="Nylon Guitar & Flute", right1_pc=24, right2_pc=73),
                OtsPreset(slot=3, name="Tenor Sax & Brass", right1_pc=66, right2_pc=61),
                OtsPreset(slot=4, name="Saw Lead & Synth Pad", right1_pc=81, right2_pc=89),
            ]
        if not self.yem_kits:
            self.yem_kits = [
                YEMKitEntry(
                    id="yem_indian_1",
                    name="YEM Indian Dholak-Tabla",
                    msb=62,
                    lsb=0,
                    pc=1,
                    channel=9,
                    map_type="Custom Map",
                    key_map={
                        36: "Kick Punch",
                        38: "Tabla Na",
                        40: "Tabla Tin",
                        42: "Ghungroo Closed",
                        46: "Ghungroo Open",
                        48: "Dholak Ge",
                        50: "Dholak Ta",
                        54: "Duff Rim",
                        56: "Duff Bass",
                        60: "Dhol Open",
                    },
                )
            ]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "category_code": self.category_code,
            "format_mode": self.format_mode,
            "master_bpm": self.master_bpm,
            "master_time_sig": self.master_time_sig,
            "ppqn": self.ppqn,
            "channels": {str(k): v.to_dict() for k, v in self.channels.items()},
            "sections": [s.to_dict() for s in self.sections],
            "casm": [c.to_dict() for c in self.casm],
            "ots": [o.to_dict() for o in self.ots],
            "yem_kits": [y.to_dict() for y in self.yem_kits],
            "audio_style": self.audio_style.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StyleProject":
        chans = {int(k): ChannelConfig.from_dict(v) for k, v in (d.get("channels") or {}).items()}
        return cls(
            title=str(d.get("title", "New PSR-SX900 Style")),
            category_code=str(d.get("category_code", "S837")),
            format_mode=str(d.get("format_mode", "SFF1")),
            master_bpm=float(d.get("master_bpm", 120.0)),
            master_time_sig=str(d.get("master_time_sig", "4/4")),
            ppqn=int(d.get("ppqn", 480)),
            channels=chans,
            sections=[SectionData.from_dict(s) for s in d.get("sections", [])],
            casm=[CasmSegment.from_dict(c) for c in d.get("casm", [])],
            ots=[OtsPreset.from_dict(o) for o in d.get("ots", [])],
            yem_kits=[YEMKitEntry.from_dict(y) for y in d.get("yem_kits", [])],
            audio_style=AudioStyleData.from_dict(d["audio_style"]) if d.get("audio_style") else AudioStyleData(),
        )


def default_channel_configs() -> Dict[int, ChannelConfig]:
    return {
        9: ChannelConfig(channel=9, role="Rhythm 1", voice_name="Standard Kit 1", msb=127, lsb=0, pc=0, volume=110),
        10: ChannelConfig(channel=10, role="Rhythm 2", voice_name="Indian Kit", msb=126, lsb=0, pc=114, volume=105),
        11: ChannelConfig(channel=11, role="Bass", voice_name="Finger Bass", msb=0, lsb=0, pc=33, volume=100),
        12: ChannelConfig(channel=12, role="Chord 1", voice_name="Acoustic Piano", msb=0, lsb=0, pc=0, volume=88),
        13: ChannelConfig(channel=13, role="Chord 2", voice_name="Nylon Guitar", msb=0, lsb=0, pc=24, volume=85),
        14: ChannelConfig(channel=14, role="Pad", voice_name="Warm Pad", msb=0, lsb=0, pc=89, volume=78),
        15: ChannelConfig(channel=15, role="Phrase 1", voice_name="String Ensemble", msb=0, lsb=0, pc=48, volume=82),
        16: ChannelConfig(channel=16, role="Phrase 2", voice_name="Flute", msb=0, lsb=0, pc=73, volume=80),
    }


def default_casm_segment(section_names: List[str]) -> CasmSegment:
    return CasmSegment(
        sections=section_names,
        ctabs=[
            CtabEntry(source_channel=8, name="Rhythm1", dest_channel=8, ntr=2, ntt=0),
            CtabEntry(source_channel=9, name="Rhythm2", dest_channel=9, ntr=2, ntt=0),
            CtabEntry(source_channel=10, name="Bass", dest_channel=10, ntr=0, ntt=3, note_low=24, note_high=60),
            CtabEntry(source_channel=11, name="Chord1", dest_channel=11, ntr=0, ntt=2, note_low=48, note_high=84),
            CtabEntry(source_channel=12, name="Chord2", dest_channel=12, ntr=0, ntt=2, note_low=48, note_high=84),
            CtabEntry(source_channel=13, name="Pad", dest_channel=13, ntr=0, ntt=2, note_low=48, note_high=84),
            CtabEntry(source_channel=14, name="Phrase1", dest_channel=14, ntr=0, ntt=1, note_low=48, note_high=96),
            CtabEntry(source_channel=15, name="Phrase2", dest_channel=15, ntr=0, ntt=1, note_low=48, note_high=96),
        ],
    )
