// PSR-SX900 Style & Drum Studio Frontend Controller
let state = {
  project: null,
  activeSection: "Main A",
  activeChannel: 9,
  loop: true,
  chordLoop: false,
  noteRepeat: false,
  undoStack: [],
  redoStack: [],
  abSnapshot: null,
  lastWaveform: [],
  lastSlices: [],
  activeKitByChannel: {},
  toneFolder: { folder: "", categories: [], tones: [] },
  savedCustomKits: [],
  customZones: [],
  selectedKeyNote: 36,
  savedCustomKitId: null,
  bhRecorder: null,
  bhChunks: [],
};

const DRUM_ROWS = [
  { note: 36, label: "36 Kick" },
  { note: 38, label: "38 Snare / Tabla Na" },
  { note: 40, label: "40 E-Snare / Tabla Tin" },
  { note: 42, label: "42 Closed HH / Ghungroo" },
  { note: 46, label: "46 Open HH" },
  { note: 48, label: "48 Hi Tom / Dholak Ge" },
  { note: 50, label: "50 Hi Tom / Dholak Ta" },
  { note: 54, label: "54 Tamb / Duff Rim" },
  { note: 56, label: "56 Cowbell / Duff Bass" },
  { note: 49, label: "49 Crash Cymbal" },
];

const MELODIC_ROWS = [
  { note: 36, label: "C2 (36)" },
  { note: 40, label: "E2 (40)" },
  { note: 43, label: "G2 (43)" },
  { note: 48, label: "C3 (48)" },
  { note: 60, label: "C4 (60)" },
  { note: 64, label: "E4 (64)" },
  { note: 67, label: "G4 (67)" },
  { note: 72, label: "C5 (72)" },
  { note: 76, label: "E5 (76)" },
  { note: 79, label: "G5 (79)" },
];

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.style.display = "none"), 3200);
}

function pushUndo() {
  if (!state.project) return;
  state.undoStack.push(JSON.stringify(state.project));
  if (state.undoStack.length > 30) state.undoStack.shift();
  state.redoStack = [];
}

function getActiveSection() {
  if (!state.project) return null;
  return state.project.sections.find((s) => s.name === state.activeSection) || state.project.sections[0];
}

async function init() {
  const res = await fetch("/api/project/new?template=bollywood_romantic");
  const data = await res.json();
  state.project = data.project;
  state.activeSection = "Main A";
  refreshMidiPorts();
  await refreshToneFolder();
  await refreshCustomKits();
  renderAll();
}

function renderAll() {
  if (!state.project) return;
  document.getElementById("projectTitle").value = state.project.title;
  document.getElementById("categoryCode").value = state.project.category_code;
  document.getElementById("masterBpm").value = state.project.master_bpm;
  document.getElementById("masterTimeSig").value = state.project.master_time_sig;
  document.getElementById("formatMode").value = state.project.format_mode;

  renderSections();
  renderMixer();
  renderSequencer();
  renderCasm();
  render61Keys();
  renderToneList();
  renderSavedCustomKits();
  renderOts();
}

function renderSections() {
  const wrap = document.getElementById("sectionsList");
  wrap.innerHTML = "";
  for (const sec of state.project.sections) {
    const div = document.createElement("div");
    div.className = "section-item" + (sec.name === state.activeSection ? " active" : "");
    div.innerHTML = `
      <div>
        <strong>${sec.name}</strong>
        <div class="section-meta">${sec.bar_length} bars · ${sec.time_sig} · ${sec.bpm} BPM</div>
      </div>
      <span style="font-size:10px;color:var(--accent)">${sec.notes.length}n</span>
    `;
    div.onclick = () => {
      state.activeSection = sec.name;
      renderSections();
      renderSequencer();
      render61Keys();
    };
    wrap.appendChild(div);
  }
  const active = getActiveSection();
  if (active) {
    document.getElementById("secBars").value = active.bar_length;
    document.getElementById("secMeter").value = active.time_sig;
    document.getElementById("secBpm").value = active.bpm;
    document.getElementById("secFeel").value = active.feel || "straight";
  }
}

function renderMixer() {
  const row = document.getElementById("mixerRow");
  row.innerHTML = "";
  for (let ch = 9; ch <= 16; ch++) {
    const cfg = state.project.channels[String(ch)];
    if (!cfg) continue;
    const strip = document.createElement("div");
    strip.className = "ch-strip";
    let bankHtml = "";
    if (ch === 9 || ch === 10) {
      bankHtml = `
        <div class="row-flex" style="font-size:9px;gap:2px">
          <label>M</label><input type="number" min="0" max="127" value="${cfg.msb}" data-ch="${ch}" data-prop="msb" style="width:32px;padding:1px 2px;font-size:10px" title="Bank MSB (62 for YEM)"/>
          <label>L</label><input type="number" min="0" max="127" value="${cfg.lsb}" data-ch="${ch}" data-prop="lsb" style="width:32px;padding:1px 2px;font-size:10px" title="Bank LSB"/>
          <label>P</label><input type="number" min="1" max="128" value="${(cfg.pc || 0) + 1}" data-ch="${ch}" data-prop="pc1" style="width:32px;padding:1px 2px;font-size:10px" title="Program Change (1-128)"/>
        </div>`;
    }
    strip.innerHTML = `
      <div class="ch-header"><span>Ch ${ch}</span><span class="ch-role">${cfg.role}</span></div>
      <div style="font-size:10px;color:var(--text-1);white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${cfg.voice_name}">${cfg.voice_name}</div>
      ${bankHtml}
      <div class="fader-row"><span>Vol</span><input type="range" min="0" max="127" value="${cfg.volume}" data-ch="${ch}" data-prop="volume"/></div>
      <div class="fader-row"><span>Pan</span><input type="range" min="0" max="127" value="${cfg.pan}" data-ch="${ch}" data-prop="pan"/></div>
      <div class="fader-row"><span>Rev</span><input type="range" min="0" max="127" value="${cfg.reverb}" data-ch="${ch}" data-prop="reverb"/></div>
      <div class="fader-row"><span>Cut</span><input type="range" min="0" max="127" value="${cfg.cutoff}" data-ch="${ch}" data-prop="cutoff"/></div>
      <select data-ch="${ch}" data-prop="dsp_preset" style="font-size:10px;padding:2px">
        <option value="thru" ${cfg.dsp_preset === "thru" ? "selected" : ""}>DSP: Thru</option>
        <option value="hall_1" ${cfg.dsp_preset === "hall_1" ? "selected" : ""}>Hall 1</option>
        <option value="comp" ${cfg.dsp_preset === "comp" ? "selected" : ""}>VCM Comp</option>
        <option value="eq_3band" ${cfg.dsp_preset === "eq_3band" ? "selected" : ""}>3-Band EQ</option>
        <option value="delay_lcr" ${cfg.dsp_preset === "delay_lcr" ? "selected" : ""}>Delay LCR</option>
      </select>
      <div class="ms-btns">
        <button class="${cfg.muted ? "mute-on" : ""}" data-ch="${ch}" data-act="mute">M</button>
        <button class="${cfg.solo ? "solo-on" : ""}" data-ch="${ch}" data-act="solo">S</button>
      </div>
    `;
    row.appendChild(strip);
  }
  // 9th Strip: AMix Audio Loop Track
  const amix = state.project.audio_style || { amix_volume: 100, amix_pan: 64, amix_reverb: 25, amix_muted: false };
  const aStrip = document.createElement("div");
  aStrip.className = "ch-strip amix";
  aStrip.innerHTML = `
    <div class="ch-header"><span>AMix</span><span class="ch-role" style="color:var(--purple)">Audio Loop</span></div>
    <div style="font-size:10px;color:var(--text-1)">${(amix.wav_entries || []).length} WAV(s)</div>
    <div class="fader-row"><span>Vol</span><input id="amixVol" type="range" min="0" max="127" value="${amix.amix_volume}"/></div>
    <div class="fader-row"><span>Pan</span><input id="amixPan" type="range" min="0" max="127" value="${amix.amix_pan}"/></div>
    <div class="fader-row"><span>Rev</span><input id="amixRev" type="range" min="0" max="127" value="${amix.amix_reverb}"/></div>
    <div class="ms-btns" style="margin-top:auto">
      <button id="btnAmixMute" class="${amix.amix_muted ? "mute-on" : ""}">Mute Audio</button>
    </div>
  `;
  row.appendChild(aStrip);

  row.querySelectorAll("input[data-ch]").forEach((inp) => {
    inp.oninput = (e) => {
      const ch = e.target.dataset.ch;
      const prop = e.target.dataset.prop;
      const val = Number(e.target.value);
      if (prop === "pc1") {
        state.project.channels[ch].pc = Math.max(0, Math.min(127, val - 1));
      } else {
        state.project.channels[ch][prop] = val;
        if (prop === "msb") state.project.channels[ch].is_yem_kit = (val === 62);
      }
    };
  });
  row.querySelectorAll("select[data-ch]").forEach((sel) => {
    sel.onchange = (e) => {
      const ch = e.target.dataset.ch;
      state.project.channels[ch].dsp_preset = e.target.value;
    };
  });
  row.querySelectorAll("button[data-act]").forEach((btn) => {
    btn.onclick = (e) => {
      const ch = e.target.dataset.ch;
      const act = e.target.dataset.act;
      if (act === "mute") state.project.channels[ch].muted = !state.project.channels[ch].muted;
      if (act === "solo") state.project.channels[ch].solo = !state.project.channels[ch].solo;
      renderMixer();
    };
  });
  document.getElementById("amixVol").oninput = (e) => (state.project.audio_style.amix_volume = Number(e.target.value));
  document.getElementById("amixPan").oninput = (e) => (state.project.audio_style.amix_pan = Number(e.target.value));
  document.getElementById("amixRev").oninput = (e) => (state.project.audio_style.amix_reverb = Number(e.target.value));
  document.getElementById("btnAmixMute").onclick = () => {
    state.project.audio_style.amix_muted = !state.project.audio_style.amix_muted;
    renderMixer();
  };
}

function renderSequencer(playheadStep = -1) {
  const sec = getActiveSection();
  const grid = document.getElementById("seqGrid");
  if (!sec) return;
  const ch = state.activeChannel;
  const activeKit = state.activeKitByChannel[ch] || state.project.yem_kits.find((k) => k.channel === ch);
  const kitMap = activeKit?.key_map || {};
  const isYemActive = state.project.channels[String(ch)]?.is_yem_kit;

  let baseRows = ch === 9 || ch === 10 ? DRUM_ROWS : MELODIC_ROWS;
  if ((ch === 9 || ch === 10) && isYemActive && Object.keys(kitMap).length > 0) {
    baseRows = Object.entries(kitMap)
      .map(([n, lbl]) => ({ note: Number(n), label: `${n} ${lbl}`, mapped: true }))
      .sort((a, b) => a.note - b.note);
  }
  const baseNoteSet = new Set(baseRows.map((r) => r.note));
  const extraNotes = [...new Set(sec.notes.filter((n) => n.channel === ch && !baseNoteSet.has(n.note)).map((n) => n.note))].sort((a, b) => a - b);
  const rows = [
    ...baseRows,
    ...extraNotes.map((n) => ({
      note: n,
      label: kitMap[String(n)] ? `${n} ${kitMap[String(n)]}` : `Note ${n} (Unmapped)`,
      unmapped: Boolean(isYemActive && Object.keys(kitMap).length > 0 && !kitMap[String(n)]),
    })),
  ];

  const [num, den] = (sec.time_sig || "4/4").split("/").map(Number);
  const barTicks = Math.round((num || 4) * (4 / (den || 4)) * 480);
  const resEl = document.getElementById("seqResolution");
  const stepTicks = resEl ? Number(resEl.value) : 120;
  const stepsPerBar = Math.max(4, Math.round(barTicks / stepTicks));
  const beatGroup = sec.time_sig === "6/8" ? Math.max(2, Math.round(720 / stepTicks)) : Math.max(2, Math.round(480 / stepTicks));
  const totalSteps = Math.min(64, stepsPerBar * Math.min(2, sec.bar_length));

  grid.innerHTML = "";
  for (const r of rows) {
    const rowEl = document.createElement("div");
    rowEl.className = "seq-row";
    const lbl = document.createElement("div");
    lbl.className = "seq-row-label";
    lbl.innerHTML = `<span style="${r.unmapped ? "color:var(--red);font-weight:700" : ""}">${r.label}</span><span style="color:var(--accent)">▶</span>`;
    lbl.style.cursor = "pointer";
    lbl.onclick = () => window.webAudioPreview.playNote(ch, r.note, 110, 0.2, 0.9);
    rowEl.appendChild(lbl);

    const cells = document.createElement("div");
    cells.className = "seq-cells";
    cells.style.gridTemplateColumns = `repeat(${totalSteps}, minmax(18px, 1fr))`;
    for (let s = 0; s < totalSteps; s++) {
      const tStart = s * stepTicks;
      const tEnd = tStart + stepTicks;
      const existing = sec.notes.find((n) => n.channel === ch && n.note === r.note && n.tick >= tStart && n.tick < tEnd);
      const cell = document.createElement("div");
      cell.className = "seq-cell" + (s % beatGroup === 0 ? " beat-start" : "") + (existing ? " on" : "") + (s === playheadStep ? " playhead" : "");
      if (existing) cell.style.opacity = Math.max(0.35, existing.velocity / 127);

      cell.onclick = async () => {
        pushUndo();
        const brush = document.getElementById("seqBrushMode").value;
        const vel = Number(document.getElementById("seqVelocity").value);
        if (existing) {
          sec.notes = sec.notes.filter((n) => !(n.channel === ch && n.note === r.note && n.tick >= tStart && n.tick < tEnd));
        } else if (brush === "normal") {
          sec.notes.push({ tick: tStart, channel: ch, note: r.note, velocity: vel, duration: 110 });
          window.webAudioPreview.playNote(ch, r.note, vel, 0.15, 0.8);
        } else {
          const subs = brush === "ratchet4" ? 4 : 3;
          const res = await fetch("/api/project/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              project: state.project,
              section_name: sec.name,
              action: "ratchet",
              params: { tick: tStart, channel: ch, note: r.note, subdivisions: subs, total_ticks: stepTicks, base_vel: vel },
            }),
          });
          const data = await res.json();
          state.project = data.project;
        }
        renderSequencer();
        render61Keys();
      };
      cells.appendChild(cell);
    }
    rowEl.appendChild(cells);
    grid.appendChild(rowEl);
  }
}

function renderCasm() {
  const wrap = document.getElementById("casmTableWrap");
  const seg = state.project.casm[0];
  if (!seg) return;
  let html = `<table class="mini-table"><thead><tr><th>Ch</th><th>Part</th><th>NTR</th><th>NTT</th><th>RTR</th><th>Low</th><th>High</th></tr></thead><tbody>`;
  seg.ctabs.forEach((ct, idx) => {
    const isDrum = ct.dest_channel === 8 || ct.dest_channel === 9;
    html += `<tr>
      <td>Ch ${ct.dest_channel + 1}</td>
      <td>${ct.name}</td>
      <td>${isDrum ? "Bypass (Locked)" : `<select data-casm="${idx}" data-f="ntr"><option value="0" ${ct.ntr===0?"selected":""}>Root Trans</option><option value="1" ${ct.ntr===1?"selected":""}>Root Fixed</option><option value="2" ${ct.ntr===2?"selected":""}>Bypass</option></select>`}</td>
      <td><select data-casm="${idx}" data-f="ntt"><option value="0" ${ct.ntt===0?"selected":""}>Bypass</option><option value="1" ${ct.ntt===1?"selected":""}>Melody</option><option value="2" ${ct.ntt===2?"selected":""}>Chord</option><option value="3" ${ct.ntt===3?"selected":""}>Bass</option><option value="6" ${ct.ntt===6?"selected":""}>Parallel</option></select></td>
      <td><select data-casm="${idx}" data-f="rtr"><option value="0" ${ct.rtr===0?"selected":""}>Stop</option><option value="1" ${ct.rtr===1?"selected":""}>PitchShift</option><option value="2" ${ct.rtr===2?"selected":""}>To Root</option><option value="3" ${ct.rtr===3?"selected":""}>Retrigger</option></select></td>
      <td><input type="number" min="0" max="127" value="${ct.note_low}" data-casm="${idx}" data-f="note_low" style="width:46px"/></td>
      <td><input type="number" min="0" max="127" value="${ct.note_high}" data-casm="${idx}" data-f="note_high" style="width:46px"/></td>
    </tr>`;
  });
  html += `</tbody></table>`;
  wrap.innerHTML = html;
  wrap.querySelectorAll("[data-casm]").forEach((el) => {
    el.onchange = (e) => {
      const idx = Number(e.target.dataset.casm);
      seg.ctabs[idx][e.target.dataset.f] = Number(e.target.value);
    };
  });
}

function render61Keys() {
  const wrap = document.getElementById("keyboard61");
  const sec = getActiveSection();
  if (!wrap || !sec) return;
  const hitCounts = {};
  for (const n of sec.notes) {
    if (n.channel === 9 || n.channel === 10) hitCounts[n.note] = (hitCounts[n.note] || 0) + 1;
  }
  const zoneByNote = {};
  for (const z of state.customZones) zoneByNote[Number(z.midi_note ?? z.note)] = z;
  const badge = document.getElementById("mappedKeyCountBadge");
  if (badge) badge.textContent = `${state.customZones.length} mapped`;
  const activeYem = state.activeKitByChannel[9] || state.activeKitByChannel[10] || state.project.yem_kits[0];
  const isYemActive = state.project.channels["9"]?.is_yem_kit || state.project.channels["10"]?.is_yem_kit;
  const BLACK_PCS = new Set([1, 3, 6, 8, 10]);
  const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

  wrap.innerHTML = "";
  for (let midi = 36; midi <= 96; midi++) {
    const pc = midi % 12;
    const oct = Math.floor(midi / 12) - 1;
    const isBlack = BLACK_PCS.has(pc);
    const hits = hitCounts[midi] || 0;
    const z = zoneByNote[midi];
    const sampleLbl = z?.label || z?.name || activeYem?.key_map?.[String(midi)] || "";
    const unmapped = isYemActive && hits > 0 && !sampleLbl;
    const key = document.createElement("div");
    key.dataset.midi = String(midi);
    key.className = "piano-key" + (isBlack ? " black" : "") + (z || hits > 0 ? " hit-active" : "") + (unmapped ? " unmapped-yem" : "") + (midi === 54 ? " split-fsharp2" : "");
    if (midi === state.selectedKeyNote) key.style.outline = "2px solid var(--green)";
    key.title = `MIDI ${midi} (${NAMES[pc]}${oct})${sampleLbl ? " — " + sampleLbl : ""} | Hits: ${hits}`;
    key.innerHTML = `${hits > 0 ? `<span class="key-badge">${hits}</span>` : ""}<span class="key-sample-lbl">${sampleLbl || ""}</span><span class="key-note-lbl">${NAMES[pc]}${oct}/${midi}</span>`;

    key.onclick = () => {
      selectKeyForInspector(midi);
      if (z?.source_path) {
        window.webAudioPreview.playToneUrl(`/api/tone-audio?path=${encodeURIComponent(z.source_path)}`);
      } else {
        window.webAudioPreview.playNote(9, midi, 110, 0.2, 0.9);
      }
    };
    key.ondragover = (e) => {
      e.preventDefault();
      key.style.outline = "2px solid var(--accent-2)";
    };
    key.ondragleave = () => {
      key.style.outline = midi === state.selectedKeyNote ? "2px solid var(--green)" : "";
    };
    key.ondrop = async (e) => {
      e.preventDefault();
      key.style.outline = "";
      try {
        const tone = JSON.parse(e.dataTransfer.getData("application/json"));
        if (tone && tone.path) {
          assignToneToKey(midi, tone);
          window.webAudioPreview.playToneUrl(`/api/tone-audio?path=${encodeURIComponent(tone.path)}`);
        }
      } catch (err) {}
    };
    wrap.appendChild(key);
  }
}

function assignToneToKey(midi, tone) {
  state.customZones = state.customZones.filter((z) => Number(z.midi_note ?? z.note) !== midi);
  state.customZones.push({
    midi_note: midi,
    note: midi,
    label: tone.label || tone.name,
    name: tone.label || tone.name,
    source_path: tone.path,
    volume: 127,
    pan: 0,
    choke_group: 0,
    root_note: midi,
  });
  state.customZones.sort((a, b) => Number(a.midi_note ?? a.note) - Number(b.midi_note ?? b.note));
  selectKeyForInspector(midi);
  render61Keys();
  renderCustomZones();
}

function selectKeyForInspector(midi) {
  state.selectedKeyNote = midi;
  const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const lblEl = document.getElementById("inspNoteLabel");
  if (lblEl) lblEl.textContent = `Key ${midi} (${NAMES[midi % 12]}${Math.floor(midi / 12) - 1})`;
  const z = state.customZones.find((x) => Number(x.midi_note ?? x.note) === midi);
  document.getElementById("inspLabel").value = z ? (z.label || z.name || "") : "";
  document.getElementById("inspVol").value = z ? (z.volume ?? 127) : 127;
  document.getElementById("inspPan").value = z ? (z.pan ?? 0) : 0;
  document.getElementById("inspChoke").value = z ? (z.choke_group ?? 0) : 0;
}

async function refreshToneFolder() {
  try {
    const res = await fetch("/api/tone-folder");
    state.toneFolder = await res.json();
    renderToneList();
  } catch (e) {}
}

function getFilteredTones() {
  const q = (document.getElementById("toneSearchInput")?.value || "").toLowerCase();
  const cat = document.getElementById("toneCategorySelect")?.value || "";
  return (state.toneFolder.tones || []).filter((t) => {
    if (cat && t.category !== cat) return false;
    if (q && !t.label.toLowerCase().includes(q) && !t.name.toLowerCase().includes(q)) return false;
    return true;
  });
}

function renderToneList() {
  const pathEl = document.getElementById("toneFolderPath");
  const catSel = document.getElementById("toneCategorySelect");
  const listEl = document.getElementById("toneList");
  if (!pathEl || !catSel || !listEl) return;

  pathEl.textContent = state.toneFolder.folder || "No tone folder selected";
  const curCat = catSel.value;
  catSel.innerHTML = `<option value="">All Folders</option>` + (state.toneFolder.categories || []).map((c) => `<option value="${c}" ${c === curCat ? "selected" : ""}>${c}</option>`).join("");

  const tones = getFilteredTones();
  listEl.innerHTML = "";
  if (!tones.length) {
    listEl.innerHTML = `<div style="font-size:10px;color:var(--text-1)">Click Select Folder to load .wav/.aiff/.mp3 tones.</div>`;
    return;
  }
  for (const t of tones.slice(0, 200)) {
    const row = document.createElement("div");
    row.className = "section-item";
    row.draggable = true;
    row.innerHTML = `<div><strong>${t.label}</strong><div class="section-meta">${t.category} · ${t.ext}</div></div><button>▶</button>`;
    row.ondragstart = (e) => e.dataTransfer.setData("application/json", JSON.stringify(t));
    row.onclick = () => window.webAudioPreview.playToneUrl(`/api/tone-audio?path=${encodeURIComponent(t.path)}`);
    listEl.appendChild(row);
  }
}

async function refreshCustomKits() {
  try {
    const res = await fetch("/api/custom-kits");
    const data = await res.json();
    state.savedCustomKits = data.kits || [];
    renderSavedCustomKits();
  } catch (e) {}
}

function renderSavedCustomKits() {
  const wrap = document.getElementById("savedCustomKitsList");
  if (!wrap) return;
  wrap.innerHTML = "";
  if (!state.savedCustomKits.length) {
    wrap.innerHTML = `<div style="font-size:10px;color:var(--text-1)">No saved custom kits yet. Map keys in Tab 3 &amp; click Save Kit.</div>`;
    return;
  }
  for (const kit of state.savedCustomKits) {
    const row = document.createElement("div");
    row.className = "section-item";
    row.innerHTML = `
      <div><strong>${kit.name}</strong><div class="section-meta">${(kit.zones || []).length} mapped keys</div></div>
      <div class="row-flex">
        <button data-l9="1">Ch9</button>
        <button data-l10="1">Ch10</button>
        <button data-del="1">✕</button>
      </div>
    `;
    row.querySelector("[data-l9]").onclick = () => applyCustomKitToChannel(kit, 9);
    row.querySelector("[data-l10]").onclick = () => applyCustomKitToChannel(kit, 10);
    row.querySelector("[data-del]").onclick = async () => {
      await fetch(`/api/custom-kits/${encodeURIComponent(kit.id)}`, { method: "DELETE" });
      await refreshCustomKits();
    };
    wrap.appendChild(row);
  }
}

async function applyCustomKitToChannel(kit, ch) {
  state.customZones = (kit.zones || []).map((z) => ({ ...z }));
  state.savedCustomKitId = kit.id;
  document.getElementById("customKitName").value = kit.name;

  const chCfg = state.project.channels[String(ch)];
  if (chCfg) {
    chCfg.msb = 62;
    chCfg.voice_name = kit.name;
    chCfg.is_yem_kit = true;
  }
  const keyMap = {};
  (kit.zones || []).forEach((z) => {
    keyMap[String(z.midi_note ?? z.note)] = z.label || z.name;
  });
  state.activeKitByChannel[ch] = { ...kit, channel: ch, key_map: keyMap };
  await window.webAudioPreview.loadKitSamples(ch, kit);
  renderMixer();
  renderSequencer();
  render61Keys();
  renderCustomZones();
  toast(`Loaded '${kit.name}' onto Ch ${ch}`);
}

function renderOts() {
  const wrap = document.getElementById("otsList");
  wrap.innerHTML = "";
  for (const o of state.project.ots) {
    const div = document.createElement("div");
    div.className = "row-flex";
    div.innerHTML = `
      <span style="width:40px;font-weight:700;color:var(--accent)">OTS ${o.slot}</span>
      <input type="text" value="${o.name}" style="flex:1" data-ots="${o.slot}" data-f="name"/>
      <input type="text" value="${o.pad_link || ""}" placeholder=".pad link" style="width:92px" data-ots="${o.slot}" data-f="pad_link"/>
    `;
    wrap.appendChild(div);
  }
  wrap.querySelectorAll("input").forEach((inp) => {
    inp.oninput = (e) => {
      const slot = Number(e.target.dataset.ots);
      const ots = state.project.ots.find((x) => x.slot === slot);
      if (ots) ots[e.target.dataset.f] = e.target.value;
    };
  });
}

async function refreshMidiPorts() {
  try {
    const res = await fetch("/api/midi/ports");
    const data = await res.json();
    const outSel = document.getElementById("midiOutSelect");
    const inSel = document.getElementById("midiInSelect");
    outSel.innerHTML = `<option value="">WebAudio (Local)</option>` + data.outputs.map((p) => `<option value="${p}">${p}</option>`).join("");
    inSel.innerHTML = `<option value="">No MIDI In</option>` + data.inputs.map((p) => `<option value="${p}">${p}</option>`).join("");
  } catch (e) {}
}

function drawWaveform(peaks, slices) {
  const canvas = document.getElementById("waveformCanvas");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!peaks.length) return;
  const mid = canvas.height / 2;
  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 2;
  peaks.forEach((v, i) => {
    const x = (i / peaks.length) * canvas.width;
    const h = v * (canvas.height * 0.85);
    ctx.beginPath();
    ctx.moveTo(x, mid - h / 2);
    ctx.lineTo(x, mid + h / 2);
    ctx.stroke();
  });
  ctx.strokeStyle = "#f59e0b";
  ctx.lineWidth = 1;
  const maxSp = Math.max(...slices, 1);
  slices.forEach((sp) => {
    const x = (sp / maxSp) * canvas.width;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, canvas.height);
    ctx.stroke();
  });
}

// Event Listeners
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach((c) => c.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(btn.dataset.tab).classList.add("active");
  };
});

document.getElementById("projectTitle").oninput = (e) => (state.project.title = e.target.value);
document.getElementById("categoryCode").onchange = (e) => (state.project.category_code = e.target.value);
document.getElementById("masterBpm").onchange = (e) => (state.project.master_bpm = Number(e.target.value));
document.getElementById("masterTimeSig").onchange = (e) => (state.project.master_time_sig = e.target.value);
document.getElementById("formatMode").onchange = (e) => (state.project.format_mode = e.target.value);

document.getElementById("seqChannelSelect").onchange = (e) => {
  state.activeChannel = Number(e.target.value);
  renderSequencer();
};
document.getElementById("seqResolution").onchange = () => {
  renderSequencer();
};
document.getElementById("btnClearChan").onclick = () => {
  pushUndo();
  const sec = getActiveSection();
  sec.notes = sec.notes.filter((n) => n.channel !== state.activeChannel);
  renderSequencer();
};

document.getElementById("secBars").onchange = (e) => {
  getActiveSection().bar_length = Number(e.target.value);
  renderSections();
  renderSequencer();
};
document.getElementById("secMeter").onchange = (e) => {
  getActiveSection().time_sig = e.target.value;
  renderSections();
  renderSequencer();
};
document.getElementById("secBpm").onchange = (e) => {
  getActiveSection().bpm = Number(e.target.value);
  renderSections();
};
document.getElementById("secFeel").onchange = (e) => {
  getActiveSection().feel = e.target.value;
};

document.getElementById("btnPlay").onclick = async () => {
  const outPort = document.getElementById("midiOutSelect").value;
  const sec = getActiveSection();
  if (outPort) {
    await fetch("/api/midi/connect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ output_port: outPort, input_port: document.getElementById("midiInSelect").value || null }),
    });
    await fetch("/api/midi/play", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: state.project, section_name: sec.name, loop: state.loop }),
    });
    toast(`Playing ${sec.name} via CoreMIDI (${outPort})`);
  } else {
    window.webAudioPreview.startSection(state.project, sec, state.loop, (step) => renderSequencer(step));
    toast(`Auditioning ${sec.name} via WebAudio`);
  }
};

document.getElementById("btnStop").onclick = async () => {
  window.webAudioPreview.stop();
  await fetch("/api/midi/stop", { method: "POST" });
  renderSequencer(-1);
};

document.getElementById("btnLoop").onclick = (e) => {
  state.loop = !state.loop;
  e.target.classList.toggle("active", state.loop);
};

document.getElementById("btnChordLooper").onclick = (e) => {
  state.chordLoop = !state.chordLoop;
  e.target.textContent = state.chordLoop ? "Chord Loop: ON" : "Chord Loop: OFF";
  e.target.classList.toggle("active", state.chordLoop);
};

document.getElementById("btnAbCompare").onclick = () => {
  if (!state.abSnapshot) {
    state.abSnapshot = JSON.stringify(state.project);
    toast("Saved Snapshot A. Edit and click again to A/B toggle.");
  } else {
    const cur = JSON.stringify(state.project);
    state.project = JSON.parse(state.abSnapshot);
    state.abSnapshot = cur;
    renderAll();
    toast("Swapped A/B Snapshot");
  }
};

document.getElementById("btnUndo").onclick = () => {
  if (!state.undoStack.length) return;
  state.redoStack.push(JSON.stringify(state.project));
  state.project = JSON.parse(state.undoStack.pop());
  renderAll();
};
document.getElementById("btnRedo").onclick = () => {
  if (!state.redoStack.length) return;
  state.undoStack.push(JSON.stringify(state.project));
  state.project = JSON.parse(state.redoStack.pop());
  renderAll();
};

async function runGen(action, params = {}) {
  pushUndo();
  const res = await fetch("/api/project/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project: state.project, section_name: state.activeSection, action, params }),
  });
  const data = await res.json();
  state.project = data.project;
  renderAll();
  toast(`Applied: ${action}`);
}

document.getElementById("btnGen8Ch").onclick = () => runGen("full_8ch_groove", { genre: document.getElementById("genreSelect").value });
document.getElementById("btnGenBass").onclick = () => runGen("auto_bass", { preset: document.getElementById("bassPreset").value });
document.getElementById("btnGenChords").onclick = () => runGen("auto_chords");
document.getElementById("btnGenPadPhrase").onclick = () => runGen("auto_pad_phrases");
document.getElementById("btnTihaiFill").onclick = () => runGen("tihai_fill");
document.getElementById("btnHumanize").onclick = () => runGen("humanize");
document.getElementById("btnNormLoudness").onclick = () => runGen("normalize_loudness");
document.getElementById("btnEscalateAD").onclick = () => runGen("escalate_a_to_d");
document.getElementById("btnHalfTime").onclick = () => runGen("half_double_time", { mode: "half" });
document.getElementById("btnDoubleTime").onclick = () => runGen("half_double_time", { mode: "double" });

document.getElementById("btnDupSec").onclick = () => {
  pushUndo();
  const sec = getActiveSection();
  const copy = JSON.parse(JSON.stringify(sec));
  copy.name = sec.name + " Copy";
  state.project.sections.push(copy);
  state.activeSection = copy.name;
  renderSections();
};

document.getElementById("btnValidate").onclick = async () => {
  const res = await fetch("/api/project/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project: state.project }),
  });
  const val = await res.json();
  const out = document.getElementById("qaOutput");
  out.innerHTML = `
    <div style="color:${val.valid ? "var(--green)" : "var(--red)"};font-weight:700">
      ${val.valid ? "PASS — Hardware Safe" : "FAIL — Errors Found"}
    </div>
    <div>Size: ${val.stats.byte_size} B | Notes: ${val.stats.total_notes} | Peak Poly: ${val.stats.peak_simultaneous_notes}</div>
    ${val.errors.map((e) => `<div style="color:var(--red)">• ${e}</div>`).join("")}
    ${val.warnings.map((w) => `<div style="color:var(--accent-2)">• ${w}</div>`).join("")}
  `;
  toast(val.valid ? "Validation Passed!" : "Validation Errors Found");
};

async function downloadPost(url, bodyObj, fallbackName) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(bodyObj),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    toast("Export blocked: " + JSON.stringify(err.detail || res.statusText));
    return;
  }
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = fallbackName;
  a.click();
}

document.getElementById("btnExportSty").onclick = () =>
  downloadPost("/api/project/export_sty", { project: state.project }, `${state.project.title}.${state.project.category_code}.STY`);
document.getElementById("btnExportPad").onclick = () =>
  downloadPost(`/api/export/multipad?section_name=${encodeURIComponent(state.activeSection)}`, { project: state.project }, `${state.project.title}.pad`);
document.getElementById("btnExportGigZip").onclick = () =>
  downloadPost("/api/export/gig_bundle", { project: state.project }, "PSR_SX900_Gig_Bundle.zip");

document.getElementById("importStyFile").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/project/import_sty", { method: "POST", body: fd });
  const data = await res.json();
  pushUndo();
  state.project = data.project;
  state.activeSection = state.project.sections[0]?.name || "Main A";
  renderAll();
  toast(`Imported ${file.name} (${data.project.format_mode})`);
};

document.getElementById("importMidiFile").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/project/import_midi", { method: "POST", body: fd });
  const data = await res.json();
  pushUndo();
  state.project = data.project;
  state.activeSection = state.project.sections[0]?.name || "Main A";
  renderAll();
  toast(`Converted MIDI ${file.name} to Style`);
};

document.getElementById("btnRunStress").onclick = async () => {
  const chord = document.getElementById("stressChord").value;
  const res = await fetch("/api/casm/stress_test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project: state.project, section_name: state.activeSection, chord_name: chord }),
  });
  const data = await res.json();
  const box = document.getElementById("stressResults");
  box.style.display = "block";
  box.innerHTML = `<strong>${data.section} under ${data.chord}</strong> (${data.tested_notes} notes tested)
    <div>Warnings: ${data.warnings.length ? data.warnings.join("; ") : "None (Clean)"}</div>`;
};

document.getElementById("btnExportBuildSheet").onclick = async () => {
  const res = await fetch("/api/yem/build_sheet", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project: state.project }),
  });
  const data = await res.json();
  const pre = document.getElementById("buildSheetPreview");
  pre.style.display = "block";
  pre.textContent = data.markdown;
};

document.getElementById("btnSliceAudio").onclick = async () => {
  const f = document.getElementById("audioWavFile").files[0];
  if (!f) return toast("Select a .WAV file first");
  const fd = new FormData();
  fd.append("file", f);
  fd.append("section", state.activeSection);
  fd.append("bpm", getActiveSection().bpm);
  fd.append("sensitivity", document.getElementById("audioSens").value);
  const res = await fetch("/api/audio/slice_wav", { method: "POST", body: fd });
  const data = await res.json();
  state.project.format_mode = "AUDIO";
  state.project.audio_style.wav_entries.push(data.wav_entry);
  document.getElementById("formatMode").value = "AUDIO";
  drawWaveform(data.waveform, data.wav_entry.slice_points);
  document.getElementById("audioSliceInfo").textContent =
    `Embedded ${data.wav_entry.name} (${data.duration_sec}s, ${data.wav_entry.slice_points.length} SPnt slices)`;
  renderMixer();
};

document.getElementById("btnAudioToMidi").onclick = async () => {
  const f = document.getElementById("audioWavFile").files[0];
  if (!f) return toast("Select a .WAV file first");
  const fd = new FormData();
  fd.append("file", f);
  fd.append("bpm", getActiveSection().bpm);
  fd.append("channel", "9");
  const res = await fetch("/api/audio/extract_midi", { method: "POST", body: fd });
  const data = await res.json();
  pushUndo();
  getActiveSection().notes.push(...data.notes);
  renderSequencer();
  toast(`Extracted ${data.notes.length} drum hits to Ch 9`);
};

document.getElementById("btnExtractWav").onclick = () =>
  downloadPost("/api/audio/extract_wav_from_project", { project: state.project }, "Extracted_Loop.wav");

document.getElementById("btnNoteRepeat").onclick = async (e) => {
  state.noteRepeat = !state.noteRepeat;
  e.target.textContent = state.noteRepeat ? "Repeat: ON" : "Repeat: OFF";
  e.target.classList.toggle("active", state.noteRepeat);
  await fetch("/api/midi/note_repeat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      enabled: state.noteRepeat,
      rate: document.getElementById("repeatRate").value,
      swell: document.getElementById("repeatSwell").value,
    }),
  });
};

document.getElementById("btnSwapStyKit").onclick = async () => {
  const f = document.getElementById("swapStyInput").files[0];
  if (!f) return toast("Choose a .STY file to swap");
  const kit = state.project.yem_kits[0];
  const fd = new FormData();
  fd.append("file", f);
  fd.append("channel", String(kit.channel));
  fd.append("msb", "62");
  fd.append("lsb", String(kit.lsb));
  fd.append("pc", String(kit.pc));
  fd.append("kit_name", kit.name);
  const res = await fetch("/api/yem/swap_kit", { method: "POST", body: fd });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "YEM_Swapped_" + f.name;
  a.click();
};

document.getElementById("btnPrepYemWav").onclick = async () => {
  const f = document.getElementById("yemWavInput").files[0];
  if (!f) return toast("Choose a .WAV sample");
  const fd = new FormData();
  fd.append("file", f);
  const res = await fetch("/api/yem/prep_wav", { method: "POST", body: fd });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = f.name.replace(/\.wav$/i, "") + "_YEM_44k16.wav";
  a.click();
};

document.getElementById("btnRefreshMidi").onclick = refreshMidiPorts;

// Tone Folder Browser, 61-Key Mapper, .SF2 Export & Auto-Slicer
document.getElementById("btnSelectToneFolder").onclick = async () => {
  const res = await fetch("/api/tone-folder/browse", { method: "POST" });
  const data = await res.json();
  if (data.cancelled) {
    const manual = prompt("Or paste Tone Folder path:", state.toneFolder.folder || "");
    if (!manual) return;
    const r2 = await fetch("/api/tone-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: manual }),
    });
    state.toneFolder = await r2.json();
  } else {
    state.toneFolder = data;
  }
  renderToneList();
  toast(`Loaded ${state.toneFolder.tones.length} tone(s)`);
};
document.getElementById("toneSearchInput").oninput = renderToneList;
document.getElementById("toneCategorySelect").onchange = renderToneList;

document.getElementById("btnAutoFillKeys").onclick = () => {
  const tones = getFilteredTones();
  if (!tones.length) return toast("Select a Tone Folder first");
  let note = Number(document.getElementById("autoFillStartNote").value) || 36;
  for (const t of tones) {
    if (note > 96) break;
    state.customZones = state.customZones.filter((z) => Number(z.midi_note ?? z.note) !== note);
    state.customZones.push({
      midi_note: note,
      note,
      label: t.label,
      name: t.label,
      source_path: t.path,
      volume: 127,
      pan: 0,
      choke_group: 0,
      root_note: note,
    });
    note++;
  }
  state.customZones.sort((a, b) => Number(a.midi_note ?? a.note) - Number(b.midi_note ?? b.note));
  render61Keys();
  renderCustomZones();
  toast(`Auto-filled ${Math.min(tones.length, 96 - 35)} keys!`);
};

document.getElementById("btnInspSaveKey").onclick = () => {
  const z = state.customZones.find((x) => Number(x.midi_note ?? x.note) === state.selectedKeyNote);
  if (!z) return toast("Drop a tone onto this key first");
  z.label = document.getElementById("inspLabel").value;
  z.name = z.label;
  z.volume = Number(document.getElementById("inspVol").value);
  z.pan = Number(document.getElementById("inspPan").value);
  z.choke_group = Number(document.getElementById("inspChoke").value);
  render61Keys();
  renderCustomZones();
  toast(`Updated Key ${state.selectedKeyNote}`);
};

document.getElementById("btnInspClearKey").onclick = () => {
  state.customZones = state.customZones.filter((x) => Number(x.midi_note ?? x.note) !== state.selectedKeyNote);
  render61Keys();
  renderCustomZones();
};

document.getElementById("btnClearAllKeys").onclick = () => {
  if (!state.customZones.length) return toast("No mapped keys to clear");
  if (!confirm("Clear all mapped keys in this kit?")) return;
  state.customZones = [];
  state.selectedKeyNote = 36;
  selectKeyForInspector(36);
  render61Keys();
  renderCustomZones();
  toast("Cleared all mapped keys");
};

document.getElementById("btnToggleKeySize").onclick = (e) => {
  const wrap = document.getElementById("keyboard61");
  const isFit = wrap.classList.toggle("fit-all");
  e.target.textContent = isFit ? "Fit All 61" : "Large Keys";
};

document.querySelectorAll("[data-jump-midi]").forEach((btn) => {
  btn.onclick = () => {
    const midi = btn.dataset.jumpMidi;
    const keyEl = document.querySelector(`#keyboard61 .piano-key[data-midi="${midi}"]`);
    if (keyEl) keyEl.scrollIntoView({ behavior: "smooth", inline: "start", block: "nearest" });
  };
});

document.getElementById("btnToggleMixer").onclick = (e) => {
  const ws = document.querySelector(".center-workspace");
  const mx = document.getElementById("mixerRow");
  const hidden = ws.classList.toggle("mixer-hidden");
  mx.classList.toggle("hidden", hidden);
  e.target.textContent = hidden ? "Show Mixer" : "Hide Mixer";
};

function renderCustomZones() {
  const wrap = document.getElementById("customZonesTable");
  if (!wrap) return;
  if (!state.customZones.length) {
    wrap.innerHTML = `<div style="color:var(--text-1);padding:6px">No mapped keys yet. Drag tones onto the 61-key grid or use Auto-Slice.</div>`;
    return;
  }
  let html = `<table class="mini-table"><thead><tr><th>MIDI</th><th>Label</th><th>Choke</th><th>Preview</th></tr></thead><tbody>`;
  state.customZones.forEach((z, idx) => {
    const n = z.midi_note ?? z.note;
    html += `<tr><td>${n}</td><td>${z.label || z.name}</td><td>${z.choke_group || 0}</td><td><button data-zplay="${idx}">▶</button></td></tr>`;
  });
  html += `</tbody></table>`;
  wrap.innerHTML = html;
  wrap.querySelectorAll("button[data-zplay]").forEach((btn) => {
    btn.onclick = async (e) => {
      const z = state.customZones[Number(e.target.dataset.zplay)];
      if (z.source_path) {
        await window.webAudioPreview.playToneUrl(`/api/tone-audio?path=${encodeURIComponent(z.source_path)}`);
      } else {
        await window.webAudioPreview.loadKitSamples(9, { zones: [z] });
        window.webAudioPreview.playNote(9, z.midi_note ?? z.note, 115, 0.25, 0.95);
      }
    };
  });
}

document.getElementById("btnCustomKitSave").onclick = async () => {
  if (!state.customZones.length) return toast("Map at least one key first");
  const res = await fetch("/api/custom-kits", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id: state.savedCustomKitId,
      name: document.getElementById("customKitName").value || "Custom Kit",
      preset_num: 0,
      zones: state.customZones,
    }),
  });
  const data = await res.json();
  state.savedCustomKitId = data.kit.id;
  await refreshCustomKits();
  toast(`Saved Custom Kit '${data.kit.name}'`);
};

document.getElementById("btnCustomKitLoadCh9").onclick = () =>
  applyCustomKitToChannel({ id: state.savedCustomKitId || "live", name: document.getElementById("customKitName").value, zones: state.customZones }, 9);
document.getElementById("btnCustomKitLoadCh10").onclick = () =>
  applyCustomKitToChannel({ id: state.savedCustomKitId || "live", name: document.getElementById("customKitName").value, zones: state.customZones }, 10);

document.getElementById("btnKeysTestSound").onclick = async (e) => {
  const btn = e.target;
  if (window.webAudioPreview.isTesting) {
    window.webAudioPreview.stopTestSound();
    return;
  }
  const ch = state.activeChannel === 10 ? 10 : 9;
  const activeZones = state.customZones.length > 0
    ? state.customZones
    : (state.activeKitByChannel[ch]?.zones || []);

  if (!activeZones.length) {
    return toast("No keys mapped yet — drag a tone onto a key or click 1-Click Auto-Fill Keys.");
  }

  btn.textContent = "Stop Test";
  btn.classList.add("warn");

  const clearPlayingHighlight = () => {
    document.querySelectorAll("#keyboard61 .piano-key.test-playing").forEach((el) => el.classList.remove("test-playing"));
  };

  await window.webAudioPreview.testKitSound(ch, { zones: activeZones }, {
    onHit: (midi) => {
      clearPlayingHighlight();
      const keyEl = document.querySelector(`#keyboard61 .piano-key[data-midi="${midi}"]`);
      if (keyEl) {
        keyEl.classList.add("test-playing");
        keyEl.scrollIntoView({ behavior: "smooth", inline: "nearest", block: "nearest" });
      }
    },
    onDone: () => {
      clearPlayingHighlight();
      btn.textContent = "Test Sound";
      btn.classList.remove("warn");
    },
  });
};

document.getElementById("btnCustomKitExportSf2").onclick = async () => {
  if (!state.customZones.length) return toast("Map at least one key first");
  await document.getElementById("btnCustomKitSave").onclick();
  await downloadPost(`/api/custom-kits/${encodeURIComponent(state.savedCustomKitId)}/export-sf2`, {}, `${document.getElementById("customKitName").value || "CustomKit"}.sf2`);
};

document.getElementById("btnAutoSlice").onclick = async () => {
  const f = document.getElementById("slicerWavFile").files[0];
  if (!f) return toast("Choose a .WAV or .AIFF recording first");
  const fd = new FormData();
  fd.append("file", f);
  fd.append("threshold_db", document.getElementById("slicerThresh").value);
  fd.append("min_gap_ms", document.getElementById("slicerGap").value);
  fd.append("start_note", document.getElementById("slicerStartNote").value);
  const res = await fetch("/api/slicer/auto-slice", { method: "POST", body: fd });
  const data = await res.json();
  state.customZones = (data.slices || []).map((s) => ({
    midi_note: s.note,
    note: s.note,
    label: s.name,
    name: s.name,
    wav_base64: s.wav_base64,
    root_note: s.note,
    volume: 127,
    pan: 0,
    choke_group: 0,
  }));
  render61Keys();
  renderCustomZones();
  toast(`Auto-sliced ${state.customZones.length} drum hits onto 61-key grid!`);
};

document.getElementById("btnBhRefresh").onclick = async () => {
  try {
    await navigator.mediaDevices.getUserMedia({ audio: true });
    const devs = await navigator.mediaDevices.enumerateDevices();
    const sel = document.getElementById("bhInputSelect");
    const inputs = devs.filter((d) => d.kind === "audioinput");
    sel.innerHTML = inputs.map((d) => `<option value="${d.deviceId}" ${/blackhole/i.test(d.label) ? "selected" : ""}>${d.label || "Audio Input"}</option>`).join("");
  } catch (e) {
    toast("Microphone/BlackHole permission denied");
  }
};

document.getElementById("btnBhRecord").onclick = async (e) => {
  if (state.bhRecorder && state.bhRecorder.state === "recording") {
    state.bhRecorder.stop();
    e.target.textContent = "Record";
    return;
  }
  const devId = document.getElementById("bhInputSelect").value;
  const stream = await navigator.mediaDevices.getUserMedia({ audio: devId ? { deviceId: { exact: devId } } : true });
  state.bhChunks = [];
  state.bhRecorder = new MediaRecorder(stream);
  state.bhRecorder.ondataavailable = (ev) => state.bhChunks.push(ev.data);
  state.bhRecorder.onstop = async () => {
    const blob = new Blob(state.bhChunks, { type: "audio/webm" });
    toast(`Captured ${(blob.size / 1024).toFixed(1)} KB from audio input`);
  };
  state.bhRecorder.start();
  e.target.textContent = "Stop Rec";
};

// Keyboard shortcuts 1-6 for Note Repeat rates
window.addEventListener("keydown", (e) => {
  if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  const rateMap = { "1": "1/4", "2": "1/8", "3": "1/16", "4": "1/32", "5": "1/8T", "6": "1/16T" };
  if (rateMap[e.key]) {
    document.getElementById("repeatRate").value = rateMap[e.key];
    toast(`Note Repeat Rate: ${rateMap[e.key]}`);
  }
});

init();
