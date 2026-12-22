import assert from "node:assert/strict";
import test from "node:test";
import { autoSettings, contextMode, countdown, proximity, weatherLabel, widgetSize } from "./dist/context.js";
import { assistantPackets, encodeWave, VoiceInteraction } from "./dist/voice.js";

test("distance states preserve manual and automatic contextual modes", () => {
  assert.deepEqual([0, 33, 34, 50, 66, 67, 100].map(proximity), ["near", "near", "medium", "medium", "medium", "far", "far"]);
  assert.equal(contextMode(autoSettings, false, 4), "ambient");
  assert.equal(contextMode(autoSettings, false, 5), "morning");
  assert.equal(contextMode(autoSettings, false, 10), "morning");
  assert.equal(contextMode(autoSettings, false, 11), "ambient");
  const captured = { ...autoSettings, mode: "productivity" };
  assert.equal(contextMode(captured, true, 6), "assistant");
  assert.equal(contextMode(captured, false, 6), "productivity");
});

test("distance progressively discloses widgets, with deterministic urgency and explicit overrides", () => {
  const idle = { soon: false, urgent: false };
  for (const widget of ["clock", "weather"]) {
    assert.notEqual(widgetSize(widget, "far", "ambient", autoSettings, idle), "hidden");
  }
  assert.equal(widgetSize("calendar", "far", "ambient", autoSettings, idle), "hidden");
  assert.equal(widgetSize("calendar", "far", "ambient", autoSettings, { ...idle, soon: true }), "compact");
  assert.equal(widgetSize("calendar", "near", "ambient", autoSettings, idle), "standard");
  assert.equal(widgetSize("calendar", "near", "morning", autoSettings, idle), "expanded");
  assert.equal(widgetSize("deadlines", "far", "ambient", autoSettings, idle), "hidden");
  assert.equal(widgetSize("deadlines", "far", "ambient", autoSettings, { ...idle, urgent: true }), "compact");
  const manual = { ...autoSettings, widgets: { calendar: "hidden" } };
  assert.equal(widgetSize("calendar", "near", "productivity", manual, { ...idle, soon: true }), "hidden");
  assert.equal(widgetSize("calendar", "near", "assistant", manual, idle, "expanded"), "expanded");
});

test("deadlines do not show zero time, and weather maps Open-Meteo rain/snow ranges", () => {
  assert.equal(countdown("2026-12-24T12:01:00Z", Date.parse("2026-12-24T12:00:45Z")), "1m");
  assert.equal(countdown("2026-12-24T12:01:00Z", Date.parse("2026-12-24T12:02:00Z")), "Overdue");
  assert.equal(weatherLabel(61), "Rain");
  assert.equal(weatherLabel(86), "Snow");
});

test("captured audio encodes real mono 16 kHz PCM WAV samples", () => {
  const wav = Buffer.from(encodeWave([new Float32Array(480).fill(.5), new Float32Array(480).fill(-.5)], 48000), "base64");
  assert.equal(wav.toString("ascii", 0, 4), "RIFF");
  assert.equal(wav.toString("ascii", 8, 12), "WAVE");
  assert.equal(wav.readUInt16LE(20), 1);
  assert.equal(wav.readUInt16LE(22), 1);
  assert.equal(wav.readUInt32LE(24), 16000);
  assert.equal(wav.readUInt16LE(34), 16);
  assert.equal(wav.readUInt32LE(40), 640);
  assert.equal(wav.readInt16LE(44), 16383);
  assert.equal(wav.readInt16LE(44 + 160 * 2), -16384);
});

test("SSE parser reads real stream framing across UTF-8 and line splits", async () => {
  const encoded = new TextEncoder().encode(': stream\r\n\r\ndata: {"type":"delta","text":"Café"}\r\n\r\ndata: {"type":"done"}');
  const stream = new ReadableStream({ start(controller) {
    for (let i = 0; i < encoded.length; i++) controller.enqueue(encoded.subarray(i, i + 1));
    controller.close();
  } });
  const packets = [];
  for await (const value of assistantPackets(new Response(stream))) packets.push(value);
  assert.deepEqual(packets, [{ type: "delta", text: "Café" }, { type: "done" }]);
});

test("replacement streams start without waiting for cancellation of the distinct prior turn", async (context) => {
  const requests = [];
  let acknowledge;
  let firstStarted;
  const started = new Promise(resolve => { firstStarted = resolve; });
  context.mock.method(globalThis, "fetch", (url, options) => {
    requests.push([url, JSON.parse(options.body)]);
    if (url.endsWith("cancel")) return new Promise(resolve => { acknowledge = resolve; });
    if (requests.length === 1) return new Promise((_, reject) => {
      options.signal.addEventListener("abort", () => reject(new Error("abort")), { once: true });
      firstStarted();
    });
    return Promise.resolve(new Response('data: {"type":"done"}\n\n'));
  });
  const noop = () => {};
  const voice = new VoiceInteraction({ phase: noop, transcript: noop, response: noop, action: noop, metrics: noop, notice: noop }, { getContext: () => null });
  const first = voice.send({ text: "first" }, false);
  await started;
  const next = voice.send({ text: "next" }, false);
  await Promise.all([first, next]);
  assert.deepEqual(requests.map(([url]) => url), ["/api/assistant", "/api/assistant/cancel", "/api/assistant"]);
  const [, sentFirst] = requests[0];
  const [, cancelled] = requests[1];
  const [, sentNext] = requests[2];
  assert.deepEqual(cancelled, { session: sentFirst.session, turn: sentFirst.turn });
  assert.equal(sentNext.session, sentFirst.session);
  assert.notEqual(sentNext.turn, sentFirst.turn);
  acknowledge(new Response());
  assert.equal(voice.phase, "idle");
});

test("microphone capture releases its tracks and partial graph if processor creation fails", async () => {
  const cleanup = [];
  const expectedNotices = [];
  const audioDescriptor = Object.getOwnPropertyDescriptor(globalThis, "AudioContext");
  const mediaDescriptor = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");
  const node = name => ({
    connect() {},
    disconnect() { cleanup.push(name); },
  });
  Object.defineProperty(globalThis, "AudioContext", { configurable: true, value: class {
    state = "running";
    destination = {};
    analysers = 0;
    createAnalyser() { return node(this.analysers++ === 0 ? "playback" : "microphone analyser"); }
    createMediaStreamSource() { return node("microphone source"); }
    createScriptProcessor() { throw new Error("processor creation rejected"); }
  } });
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: {
    getUserMedia: async () => ({ getTracks: () => [
      { stop() { cleanup.push("first track"); } },
      { stop() { cleanup.push("second track"); } },
    ] }),
  } });
  try {
    const noop = () => {};
    const voice = new VoiceInteraction({ phase: noop, transcript: noop, response: noop, action: noop, metrics: noop,
      notice: message => expectedNotices.push(message),
    }, { getContext: () => null });
    await voice.listen(true);
    assert.equal(voice.phase, "idle");
    assert.deepEqual(cleanup.sort(), ["first track", "microphone analyser", "microphone source", "second track"]);
    assert.deepEqual(expectedNotices, ["processor creation rejected"]);
    voice.cancel();
    assert.equal(cleanup.length, 4, "failed capture is only cleaned up once");
  } finally {
    if (audioDescriptor) Object.defineProperty(globalThis, "AudioContext", audioDescriptor);
    else delete globalThis.AudioContext;
    if (mediaDescriptor) Object.defineProperty(navigator, "mediaDevices", mediaDescriptor);
    else delete navigator.mediaDevices;
  }
});
