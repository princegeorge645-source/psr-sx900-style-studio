// Offline WebAudio API Drum & Synth Preview Engine for PSR-SX900 Style Studio
class WebAudioPreview {
  constructor() {
    this.ctx = null;
    this.isPlaying = false;
    this.timerId = null;
    this.stepIndex = 0;
    this.onStepCallback = null;
    this.kitBuffers = { 9: {}, 10: {} };
    this.isTesting = false;
    this._testTimers = [];
    this._onTestDone = null;
  }

  async loadKitSamples(channel, kit) {
    if (!kit) return;
    await this.ensureContext();
    this.kitBuffers[channel] = {};
    const zones = kit.zones || [];
    for (const z of zones) {
      const note = Number(z.midi_note ?? z.note);
      if (Number.isNaN(note)) continue;
      try {
        let arrayBuf = null;
        if (z.wav_base64) {
          const bin = atob(z.wav_base64);
          const bytes = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          arrayBuf = bytes.buffer;
        } else if (z.source_path) {
          const resp = await fetch(`/api/tone-audio?path=${encodeURIComponent(z.source_path)}`);
          if (resp.ok) arrayBuf = await resp.arrayBuffer();
        }
        if (arrayBuf && arrayBuf.byteLength > 44) {
          this.kitBuffers[channel][note] = await this.ctx.decodeAudioData(arrayBuf.slice(0));
        }
      } catch (e) {
        // Fallback to synth if decode fails
      }
    }
  }

  async playToneUrl(url) {
    await this.ensureContext();
    try {
      const resp = await fetch(url);
      if (!resp.ok) return;
      const arr = await resp.arrayBuffer();
      const buf = await this.ctx.decodeAudioData(arr);
      const src = this.ctx.createBufferSource();
      src.buffer = buf;
      src.playbackRate.value = 1.0;
      src.connect(this.ctx.destination);
      src.start(this.ctx.currentTime);
    } catch (e) {}
  }

  stopTestSound() {
    this._testTimers.forEach((id) => clearTimeout(id));
    this._testTimers = [];
    this.isTesting = false;
    if (this._onTestDone) {
      const cb = this._onTestDone;
      this._onTestDone = null;
      cb();
    }
  }

  async testKitSound(channel, kit, { onHit = null, onDone = null } = {}) {
    this.stopTestSound();
    await this.ensureContext();
    const zones = kit?.zones || [];
    const mappedNotes = [...new Set(
      zones
        .map((z) => Number(z.midi_note ?? z.note))
        .filter((n) => !Number.isNaN(n) && n >= 36 && n <= 96)
    )].sort((a, b) => a - b);

    if (mappedNotes.length === 0) {
      if (onDone) onDone();
      return { empty: true, count: 0 };
    }

    await this.loadKitSamples(channel, kit);
    this.isTesting = true;
    this._onTestDone = onDone;

    mappedNotes.forEach((n, idx) => {
      const tid = setTimeout(() => {
        if (!this.isTesting) return;
        this.playNote(channel, n, 115, 0.25, 0.95);
        if (onHit) onHit(n);
      }, idx * 220);
      this._testTimers.push(tid);
    });

    const endTid = setTimeout(() => {
      this.stopTestSound();
    }, mappedNotes.length * 220 + 60);
    this._testTimers.push(endTid);
    return { empty: false, count: mappedNotes.length };
  }

  async ensureContext() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AudioCtx();
    }
    if (this.ctx.state === "suspended") {
      await this.ctx.resume();
    }
  }

  async playNote(channel, note, velocity = 100, durationSec = 0.15, volNorm = 0.8) {
    await this.ensureContext();
    const now = this.ctx.currentTime;
    const gainVal = Math.max(0.01, (velocity / 127) * volNorm * 0.45);

    if (channel === 9 || channel === 10) {
      const sampleBuf = this.kitBuffers[channel]?.[note];
      if (sampleBuf) {
        const src = this.ctx.createBufferSource();
        src.buffer = sampleBuf;
        const g = this.ctx.createGain();
        g.gain.setValueAtTime(Math.max(0.02, (velocity / 127) * volNorm), now);
        src.connect(g);
        g.connect(this.ctx.destination);
        src.start(now);
      } else {
        this._triggerDrum(note, now, gainVal);
      }
    } else {
      const freq = 440 * Math.pow(2, (note - 69) / 12);
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = channel === 11 ? "triangle" : channel === 14 ? "sine" : "sawtooth";
      osc.frequency.setValueAtTime(freq, now);

      const filter = this.ctx.createBiquadFilter();
      filter.type = "lowpass";
      filter.frequency.setValueAtTime(channel === 11 ? 600 : 2400, now);

      gain.gain.setValueAtTime(0.001, now);
      gain.gain.exponentialRampToValueAtTime(gainVal, now + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.001, now + Math.max(0.06, durationSec));

      osc.connect(filter);
      filter.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + Math.max(0.08, durationSec) + 0.02);
    }
  }

  _triggerDrum(note, now, gainVal) {
    if (note === 35 || note === 36 || note === 56) {
      // Kick / Duff bass
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(140, now);
      osc.frequency.exponentialRampToValueAtTime(42, now + 0.12);
      gain.gain.setValueAtTime(gainVal * 1.3, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.18);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + 0.2);
    } else if (note === 42 || note === 44 || note === 46) {
      // Hi-hat / Ghungroo
      const bufSize = Math.floor(this.ctx.sampleRate * (note === 46 ? 0.18 : 0.05));
      const buf = this.ctx.createBuffer(1, bufSize, this.ctx.sampleRate);
      const data = buf.getChannelData(0);
      for (let i = 0; i < bufSize; i++) data[i] = Math.random() * 2 - 1;
      const src = this.ctx.createBufferSource();
      src.buffer = buf;
      const hp = this.ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = 7000;
      const gain = this.ctx.createGain();
      gain.gain.setValueAtTime(gainVal * 0.6, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + (note === 46 ? 0.18 : 0.05));
      src.connect(hp);
      hp.connect(gain);
      gain.connect(this.ctx.destination);
      src.start(now);
    } else {
      // Snare / Tabla / Dholak / Clap
      const osc = this.ctx.createOscillator();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(note >= 48 ? 260 : 190, now);
      osc.frequency.exponentialRampToValueAtTime(95, now + 0.09);
      const gain = this.ctx.createGain();
      gain.gain.setValueAtTime(gainVal, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.12);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(now);
      osc.stop(now + 0.13);
    }
  }

  async startSection(project, section, loop = true, onStep = null) {
    this.stop();
    if (!section) return;
    await this.ensureContext();
    this.isPlaying = true;
    this.stepIndex = 0;
    this.onStepCallback = onStep;

    const bpm = Math.max(30, section.bpm || project.master_bpm || 120);
    const stepTicks = 120; // 1/16th note at 480 PPQN
    const stepMs = (60000 / bpm) * (stepTicks / 480);
    const barTicks = this._ticksPerBar(section.time_sig || "4/4");
    const totalSteps = Math.max(16, Math.round((section.bar_length * barTicks) / stepTicks));
    const anySolo = Object.values(project.channels || {}).some((c) => c.solo);

    this.timerId = setInterval(() => {
      if (!this.isPlaying) return;
      const curTick = this.stepIndex * stepTicks;
      const nextTick = curTick + stepTicks;

      for (const n of section.notes || []) {
        if (n.tick >= curTick && n.tick < nextTick) {
          const chCfg = project.channels[String(n.channel)] || project.channels[n.channel];
          if (chCfg) {
            if (chCfg.muted) continue;
            if (anySolo && !chCfg.solo) continue;
          }
          const volNorm = chCfg ? chCfg.volume / 127 : 0.8;
          const durSec = Math.max(0.08, (n.duration / 480) * (60 / bpm));
          this.playNote(n.channel, n.note, n.velocity, durSec, volNorm);
        }
      }

      if (this.onStepCallback) this.onStepCallback(this.stepIndex, totalSteps);
      this.stepIndex++;
      if (this.stepIndex >= totalSteps) {
        if (loop) {
          this.stepIndex = 0;
        } else {
          this.stop();
        }
      }
    }, stepMs);
  }

  stop() {
    this.isPlaying = false;
    if (this.timerId) {
      clearInterval(this.timerId);
      this.timerId = null;
    }
    if (this.onStepCallback) this.onStepCallback(-1, 0);
  }

  _ticksPerBar(ts) {
    const [num, den] = (ts || "4/4").split("/").map(Number);
    return Math.round((num || 4) * (4 / (den || 4)) * 480);
  }
}

window.webAudioPreview = new WebAudioPreview();
