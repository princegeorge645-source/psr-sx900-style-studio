from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional

import mido

from .models import MidiNoteEvent, SectionData, StyleProject, ticks_per_bar


RATE_DIVISORS: Dict[str, float] = {
    "1/4": 1.0,
    "1/8": 0.5,
    "1/16": 0.25,
    "1/32": 0.125,
    "1/8T": 1.0 / 3.0,
    "1/16T": 1.0 / 6.0,
    "1/32T": 1.0 / 12.0,
    "1/8D": 0.75,
    "1/16D": 0.375,
}


class MidiEngine:
    """Bidirectional macOS CoreMIDI engine for PSR-SX900 auditioning & Note Repeat."""

    def __init__(self) -> None:
        self.out_port_name: Optional[str] = None
        self.in_port_name: Optional[str] = None
        self._out_port: Any = None
        self._in_port: Any = None
        self._play_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.is_playing = False
        self.note_repeat_enabled = False
        self.note_repeat_rate = "1/16"
        self.note_repeat_gate = 0.75
        self.note_repeat_swell = "none"  # none, ramp_up, ramp_down, modwheel
        self.spot_erase_enabled = False
        self._held_notes: Dict[int, int] = {}
        self._mod_wheel: int = 100
        self.recorded_notes: List[MidiNoteEvent] = []
        self._record_start_time: float = 0.0
        self._record_bpm: float = 120.0

    def list_ports(self) -> Dict[str, List[str]]:
        try:
            inputs = mido.get_input_names()
        except Exception:
            inputs = []
        try:
            outputs = mido.get_output_names()
        except Exception:
            outputs = []
        return {"inputs": inputs, "outputs": outputs}

    def open_ports(self, out_name: Optional[str] = None, in_name: Optional[str] = None) -> Dict[str, Any]:
        if self._out_port:
            try:
                self._out_port.close()
            except Exception:
                pass
            self._out_port = None
        if self._in_port:
            try:
                self._in_port.close()
            except Exception:
                pass
            self._in_port = None

        self.out_port_name = out_name
        self.in_port_name = in_name
        if out_name:
            self._out_port = mido.open_output(out_name)
        if in_name:
            self._in_port = mido.open_input(in_name, callback=self._on_midi_in)
        return {"output": out_name, "input": in_name, "connected": bool(self._out_port or self._in_port)}

    def _on_midi_in(self, msg: mido.Message) -> None:
        if msg.type == "control_change" and msg.control == 1:
            self._mod_wheel = msg.value
        elif msg.type == "note_on" and msg.velocity > 0:
            self._held_notes[msg.note] = msg.velocity
            if self._record_start_time > 0:
                elapsed = time.time() - self._record_start_time
                tick = int(round(elapsed * (self._record_bpm / 60.0) * 480.0))
                self.recorded_notes.append(
                    MidiNoteEvent(tick=tick, channel=msg.channel + 1, note=msg.note, velocity=msg.velocity, duration=120)
                )
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            self._held_notes.pop(msg.note, None)

    def send_program_setup(self, project: StyleProject) -> None:
        if not self._out_port:
            return
        # 1. Send GM System On + Yamaha XG System On so PSR-SX900 enters XG multi-timbral mode
        self._out_port.send(mido.Message("sysex", data=[0x7E, 0x7F, 0x09, 0x01]))
        self._out_port.send(mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00]))
        time.sleep(0.03)

        # 2. Set XG Part Mode = Drum1 (0x02) on Ch 9 (0x08) and Drum2 (0x03) on Ch 10 (0x09)
        self._out_port.send(mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x08, 0x08, 0x07, 0x02]))
        self._out_port.send(mido.Message("sysex", data=[0x43, 0x10, 0x4C, 0x08, 0x09, 0x07, 0x03]))

        # 3. Send Bank Select (MSB/LSB), Program Change, and Mixer CCs for Ch 9..16
        for ch, cfg in project.channels.items():
            c0 = (ch - 1) & 0x0F
            msb = 62 if (cfg.is_yem_kit and ch in (9, 10)) else cfg.msb
            self._out_port.send(mido.Message("control_change", channel=c0, control=0, value=msb & 0x7F))
            self._out_port.send(mido.Message("control_change", channel=c0, control=32, value=cfg.lsb & 0x7F))
            self._out_port.send(mido.Message("program_change", channel=c0, program=cfg.pc & 0x7F))
            self._out_port.send(mido.Message("control_change", channel=c0, control=7, value=cfg.volume & 0x7F))
            self._out_port.send(mido.Message("control_change", channel=c0, control=10, value=cfg.pan & 0x7F))
            self._out_port.send(mido.Message("control_change", channel=c0, control=91, value=cfg.reverb & 0x7F))

    def start_section_loop(
        self,
        project: StyleProject,
        section_name: str,
        loop: bool = True,
        on_tick: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.stop()
        sec = next((s for s in project.sections if s.name == section_name), None)
        if not sec:
            return
        self._stop_event.clear()
        self.is_playing = True
        self._record_start_time = time.time()
        self._record_bpm = sec.bpm
        self.send_program_setup(project)

        def _runner() -> None:
            bt = ticks_per_bar(sec.time_sig, 480)
            total_ticks = max(480, sec.bar_length * bt)
            sec_per_tick = 60.0 / (max(20.0, sec.bpm) * 480.0)
            sorted_notes = sorted(sec.notes, key=lambda n: n.tick)

            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                note_idx = 0
                active_offs: List[tuple[int, int, int]] = []  # (off_tick, ch0, note)
                repeat_step_ticks = int(round(480.0 * RATE_DIVISORS.get(self.note_repeat_rate, 0.25)))
                next_repeat_tick = 0
                swell_step = 0

                cur_tick = 0
                while cur_tick < total_ticks and not self._stop_event.is_set():
                    # Emit due Note Offs
                    still_open = []
                    for off_t, ch0, n_val in active_offs:
                        if cur_tick >= off_t:
                            if self._out_port:
                                self._out_port.send(mido.Message("note_off", channel=ch0, note=n_val, velocity=0))
                        else:
                            still_open.append((off_t, ch0, n_val))
                    active_offs = still_open

                    # Emit due Note Ons
                    while note_idx < len(sorted_notes) and sorted_notes[note_idx].tick <= cur_tick:
                        ev = sorted_notes[note_idx]
                        note_idx += 1
                        cfg = project.channels.get(ev.channel)
                        if cfg and cfg.muted:
                            continue
                        if self._out_port:
                            ch0 = (ev.channel - 1) & 0x0F
                            self._out_port.send(mido.Message("note_on", channel=ch0, note=ev.note & 0x7F, velocity=ev.velocity & 0x7F))
                            active_offs.append((cur_tick + ev.duration, ch0, ev.note & 0x7F))

                    # Live Note Repeat for held keys
                    if self.note_repeat_enabled and cur_tick >= next_repeat_tick and self._held_notes:
                        next_repeat_tick = cur_tick + max(20, repeat_step_ticks)
                        swell_step = (swell_step + 1) % 8
                        for h_note, h_vel in list(self._held_notes.items()):
                            vel = h_vel
                            if self.note_repeat_swell == "ramp_up":
                                vel = max(30, int(h_vel * (0.4 + 0.6 * (swell_step / 7.0))))
                            elif self.note_repeat_swell == "ramp_down":
                                vel = max(30, int(h_vel * (1.0 - 0.6 * (swell_step / 7.0))))
                            elif self.note_repeat_swell == "modwheel":
                                vel = max(20, min(127, self._mod_wheel))
                            if self._out_port:
                                self._out_port.send(mido.Message("note_on", channel=8, note=h_note & 0x7F, velocity=vel & 0x7F))
                                active_offs.append((cur_tick + int(repeat_step_ticks * self.note_repeat_gate), 8, h_note & 0x7F))

                    if on_tick and cur_tick % 120 == 0:
                        on_tick(cur_tick)

                    cur_tick += 20
                    target = t0 + cur_tick * sec_per_tick
                    sleep_s = target - time.perf_counter()
                    if sleep_s > 0:
                        time.sleep(sleep_s)

                if not loop:
                    break

            # All notes off
            if self._out_port:
                for ch0 in range(8, 16):
                    self._out_port.send(mido.Message("control_change", channel=ch0, control=123, value=0))
            self.is_playing = False

        self._play_thread = threading.Thread(target=_runner, daemon=True)
        self._play_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._play_thread and self._play_thread.is_alive():
            self._play_thread.join(timeout=0.5)
        self.is_playing = False


midi_engine = MidiEngine()
