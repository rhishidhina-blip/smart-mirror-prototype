import type { AssistantPacket, MirrorAction, VoicePhase } from "./shared.js";

export function encodeWave(buffers: Float32Array[], rate: number): string {
  const length = buffers.reduce((sum, chunk) => sum + chunk.length, 0);
  const input = new Float32Array(length);
  let offset = 0;
  for (const chunk of buffers) {
    input.set(chunk, offset);
    offset += chunk.length;
  }
  const ratio = rate / 16000;
  const count = Math.floor(length / ratio);
  const output = new Uint8Array(44 + count * 2);
  const view = new DataView(output.buffer);
  for (const [position, word] of [[0, "RIFF"], [8, "WAVE"], [12, "fmt "], [36, "data"]] as const) {
    output.set(new TextEncoder().encode(word), position);
  }
  view.setUint32(4, output.length - 8, true);
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.max(start + 1, Math.floor((i + 1) * ratio));
    let value = 0;
    for (let j = start; j < end; j++) value += input[j];
    const sample = Math.max(-1, Math.min(1, value / (end - start)));
    view.setInt16(44 + i * 2, sample < 0 ? sample * 32768 : sample * 32767, true);
  }
  let binary = "";
  for (let i = 0; i < output.length; i += 8192) binary += String.fromCharCode(...output.subarray(i, i + 8192));
  return btoa(binary);
}

function waveBytes(wav: string): ArrayBuffer {
  const bytes = Uint8Array.from(atob(wav), code => code.charCodeAt(0));
  return bytes.buffer;
}

export async function* assistantPackets(response: Response): AsyncGenerator<AssistantPacket> {
  if (!response.ok || !response.body) throw new Error(`Assistant unavailable (${response.status}).`);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += value;
      const lines = pending.split("\n");
      pending = lines.pop() ?? "";
      for (const line of lines) {
        if (line.startsWith("data:")) yield JSON.parse(line.slice(5).trim()) as AssistantPacket;
      }
    }
    if (pending.startsWith("data:")) yield JSON.parse(pending.slice(5).trim()) as AssistantPacket;
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

type VoiceHandlers = {
  phase: (phase: VoicePhase) => void;
  transcript: (value: string) => void;
  response: (value: string, briefing: boolean) => void;
  action: (value: MirrorAction) => void;
  metrics: (value: string) => void;
  notice: (value: string) => void;
};

export class VoiceInteraction {
  phase: VoicePhase = "idle";
  private session = crypto.randomUUID?.() ?? `mirror-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  private audio?: AudioContext;
  private output?: AnalyserNode;
  private input?: AnalyserNode;
  private captureStop?: () => void;
  private endListening?: () => void;
  private sources = new Set<AudioBufferSourceNode>();
  private activeTurn?: { turn: string; controller: AbortController };
  private serial = 0;
  private endpointAt?: number;
  private firstOutputMs?: number;
  private firstOutputTimer?: number;
  private nextPlay = 0;
  private metricPacket?: Extract<AssistantPacket, { type: "metrics" }>;

  constructor(private readonly handlers: VoiceHandlers, waveform: HTMLCanvasElement) {
    const ctx = waveform.getContext("2d");
    if (!ctx) return;
    const samples = new Float32Array(512);
    const draw = () => {
      const analyser = this.phase === "listening" ? this.input : this.phase === "speaking" ? this.output : undefined;
      const { width, height } = waveform;
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = getComputedStyle(waveform).getPropertyValue("--accent").trim() || "#82e4cb";
      if (analyser) analyser.getFloatTimeDomainData(samples);
      const bars = 32;
      for (let i = 0; i < bars; i++) {
        const x = (i + .25) * width / bars;
        let peak = 0;
        if (analyser) {
          for (let j = i * 16; j < (i + 1) * 16; j++) peak = Math.max(peak, Math.abs(samples[j]));
        }
        const staticShape = 2 + (i % 7 === 3 ? 5 : i % 3 === 0 ? 2 : 0);
        const barHeight = analyser ? Math.max(2, Math.min(height - 2, height * Math.sqrt(peak) * 1.3)) : staticShape;
        ctx.globalAlpha = analyser ? .87 : .38;
        ctx.fillRect(x, (height - barHeight) / 2, 2.35, barHeight);
      }
      ctx.globalAlpha = 1;
      requestAnimationFrame(draw);
    };
    requestAnimationFrame(draw);
  }

  private change(phase: VoicePhase) {
    this.phase = phase;
    this.handlers.phase(phase);
  }

  private async initAudio() {
    if (!this.audio) {
      this.audio = new AudioContext();
      this.output = this.audio.createAnalyser();
      this.output.fftSize = 512;
      this.output.connect(this.audio.destination);
    }
    if (this.audio.state === "suspended") {
      const audio = this.audio;
      await Promise.race([audio.resume(), new Promise<void>((resolve) => setTimeout(resolve, 500))]);
      if (audio.state !== "running") throw new Error("Audio playback was not permitted.");
    }
    return this.audio;
  }

  async listen(enabled: boolean) {
    if (this.phase === "listening") {
      if (this.endListening) this.endListening();
      else this.cancel();
      return;
    }
    if (this.phase !== "idle") { this.cancel(); return; }
    if (!enabled) { this.handlers.notice("Local Whisper is not configured. You can type instead."); return; }
    if (!navigator.mediaDevices?.getUserMedia) {
      this.handlers.notice("Microphone requires a local or secure browser page. You can type instead.");
      return;
    }
    const attempt = ++this.serial;
    this.handlers.transcript("");
    this.handlers.response("", false);
    this.handlers.metrics("");
    this.change("listening");
    try {
      const audio = await this.initAudio();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: {
        channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      } });
      if (attempt !== this.serial) { stream.getTracks().forEach(track => track.stop()); return; }
      const nodes: AudioNode[] = [];
      let processor: ScriptProcessorNode | undefined;
      let limit: number | undefined;
      this.captureStop = () => {
        this.input = undefined;
        this.captureStop = undefined;
        this.endListening = undefined;
        clearTimeout(limit);
        if (processor) processor.onaudioprocess = null;
        stream.getTracks().forEach(track => track.stop());
        for (const node of nodes) node.disconnect();
      };
      const source = audio.createMediaStreamSource(stream);
      nodes.push(source);
      this.input = audio.createAnalyser();
      nodes.push(this.input);
      this.input.fftSize = 512;
      processor = audio.createScriptProcessor(1024, 1, 1);
      nodes.push(processor);
      const mute = audio.createGain();
      nodes.push(mute);
      mute.gain.value = 0;
      source.connect(this.input);
      this.input.connect(processor);
      processor.connect(mute);
      mute.connect(audio.destination);

      const began = performance.now();
      let voiceAt = 0;
      let lastVoice = 0;
      let voicedFrames = 0;
      let chunks: Float32Array[] = [];
      const finish = () => {
        if (attempt !== this.serial) return;
        this.captureStop?.();
        if (voicedFrames < 3) {
          this.change("idle");
          this.handlers.notice("No speech detected. Try again or type your request.");
          return;
        }
        const endpoint = lastVoice || performance.now();
        void this.send({ audio: encodeWave(chunks, audio.sampleRate) }, true, endpoint);
      };
      this.endListening = finish;
      limit = window.setTimeout(finish, 14500);
      processor.onaudioprocess = (event) => {
        const samples = event.inputBuffer.getChannelData(0);
        const now = performance.now();
        chunks.push(new Float32Array(samples));
        let energy = 0;
        for (const sample of samples) energy += sample * sample;
        if (Math.sqrt(energy / samples.length) > .014) {
          voicedFrames++;
          voiceAt ||= now;
          lastVoice = now;
        } else if (!voiceAt) {
          const prefixFrames = Math.ceil(audio.sampleRate * .24 / samples.length);
          if (chunks.length > prefixFrames) chunks = chunks.slice(-prefixFrames);
        } else if (voicedFrames >= 3 && now - lastVoice > 450) {
          finish();
        }
        if (!voiceAt && now - began > 6500) finish();
      };
    } catch (error) {
      if (attempt !== this.serial) return;
      this.captureStop?.();
      this.change("idle");
      this.handlers.notice(error instanceof DOMException ? "Could not access the microphone. Type instead." : (error as Error).message);
    }
  }

  async send(input: { text?: string; audio?: string; briefing?: boolean }, speak: boolean, endpointAt?: number) {
    this.cancel();
    const attempt = this.serial;
    const turn = String(attempt);
    const controller = new AbortController();
    this.activeTurn = { turn, controller };
    this.endpointAt = endpointAt;
    this.firstOutputMs = undefined;
    this.metricPacket = undefined;
    this.nextPlay = 0;
    this.handlers.transcript(input.briefing ? "" : input.text ?? "");
    this.handlers.response("", Boolean(input.briefing));
    this.handlers.metrics("");
    this.change("processing");

    // AudioContext resume must originate in the user action. Text still works if audio is denied.
    let audioReady: Promise<AudioContext | undefined> | undefined;
    if (speak) audioReady = this.initAudio().catch(() => undefined);
    let output = "";
    let normalDone = false;
    try {
      const response = await fetch("/api/assistant", {
        method: "POST", signal: controller.signal, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...input, session: this.session, turn, speak }),
      });
      for await (const record of assistantPackets(response)) {
        if (attempt !== this.serial) break;
        switch (record.type) {
          case "transcript": this.handlers.transcript(record.text); break;
          case "delta": output += record.text; this.handlers.response(output, Boolean(input.briefing)); break;
          case "action": this.handlers.action(record.action); break;
          case "audio": {
            const audio = await audioReady;
            if (audio) await this.play(audio, record.wav, attempt);
            else this.handlers.notice("Playback is unavailable; the written response is shown.");
            break;
          }
          case "metrics": this.metricPacket = record; this.reportMetrics(); break;
          case "error": this.handlers.notice(record.message); break;
          case "done": normalDone = true; break;
        }
      }
      if (!normalDone && attempt === this.serial) throw new Error("The assistant stream was interrupted.");
      while (attempt === this.serial && this.sources.size) await new Promise(resolve => setTimeout(resolve, 35));
    } catch (error) {
      if (attempt === this.serial && !controller.signal.aborted) {
        this.handlers.notice((error as Error).message);
        this.cancel();
      }
    } finally {
      if (attempt === this.serial) {
        this.activeTurn = undefined;
        this.reportMetrics();
        this.change("idle");
      }
    }
  }

  private async play(audio: AudioContext, wav: string, attempt: number) {
    const buffer = await audio.decodeAudioData(waveBytes(wav));
    if (attempt !== this.serial || !this.output) return;
    const source = audio.createBufferSource();
    source.buffer = buffer;
    source.connect(this.output);
    source.onended = () => {
      this.sources.delete(source);
      source.disconnect();
    };
    this.sources.add(source);
    const start = Math.max(audio.currentTime + .025, this.nextPlay);
    source.start(start);
    if (!this.nextPlay) {
      const outputTimestamp = audio.getOutputTimestamp?.();
      const estimated = outputTimestamp?.performanceTime && outputTimestamp.contextTime
        ? outputTimestamp.performanceTime + (start - outputTimestamp.contextTime) * 1000
        : performance.now() + (start - audio.currentTime + audio.baseLatency + (audio.outputLatency || 0)) * 1000;
      this.firstOutputTimer = window.setTimeout(() => {
        if (attempt !== this.serial) return;
        this.change("speaking");
        if (this.endpointAt !== undefined) this.firstOutputMs = Math.max(0, Math.round(estimated - this.endpointAt));
        this.reportMetrics();
      }, Math.max(0, start - audio.currentTime) * 1000);
    }
    this.nextPlay = start + buffer.duration;
  }

  private reportMetrics() {
    const spans: string[] = [];
    if (typeof this.metricPacket?.ttftMs === "number") spans.push(`First token ${Math.round(this.metricPacket.ttftMs)} ms`);
    if (typeof this.firstOutputMs === "number") spans.push(`End-to-output ≈ ${this.firstOutputMs} ms`);
    else if (typeof this.metricPacket?.firstAudioMs === "number") spans.push(`Server audio ${Math.round(this.metricPacket.firstAudioMs)} ms`);
    this.handlers.metrics(spans.join(" · "));
  }

  cancel() {
    const cancelled = this.activeTurn;
    this.activeTurn = undefined;
    const active = this.phase !== "idle" || Boolean(cancelled);
    this.serial++;
    this.captureStop?.();
    if (cancelled) {
      cancelled.controller.abort();
      void fetch("/api/assistant/cancel", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session: this.session, turn: cancelled.turn }), signal: AbortSignal.timeout(3000),
      }).catch(() => undefined);
    }
    clearTimeout(this.firstOutputTimer);
    for (const source of this.sources) { source.onended = null; source.stop(); source.disconnect(); }
    this.sources.clear();
    this.nextPlay = 0;
    if (active) this.change("idle");
  }
}
