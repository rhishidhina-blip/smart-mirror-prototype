export type Mode = "ambient" | "morning" | "productivity" | "assistant";
export type Widget = "clock" | "weather" | "calendar" | "tasks" | "deadlines" | "briefing";
export type WidgetSize = "hidden" | "compact" | "standard" | "expanded";
export type Place = { name: string; latitude: number; longitude: number };
export type Settings = {
  mode: Mode | "auto";
  distance: number;
  accent: string;
  widgets: Partial<Record<Widget, WidgetSize | null>>;
  location: Place;
};
export type MirrorTask = { id: string; title: string; done: boolean; priority: boolean; due: string | null; demo: boolean };
export type CalendarEvent = { id: string; title: string; start: string; demo: boolean };
export type Weather = {
  source: string; temperature: number; apparent: number; code: number; updated: string; stale: boolean;
  forecast: Array<{ date: string; high: number; low: number; code: number }>;
};
export type MirrorState = {
  settings: Settings;
  tasks: MirrorTask[];
  events: CalendarEvent[];
  weather: Weather | null;
  ai: { llm: boolean; stt: boolean; tts: boolean };
};
export type MirrorAction =
  | { kind: "widget"; widget: Widget; state: WidgetSize; temporary?: boolean }
  | { kind: "mode"; mode: Mode | "auto" }
  | { kind: "undo" };
export type AssistantPacket =
  | { type: "transcript" | "delta"; text: string }
  | { type: "audio"; wav: string }
  | { type: "action"; action: MirrorAction }
  | { type: "metrics"; ttftMs?: number; firstAudioMs?: number; sttMs?: number }
  | { type: "error"; message: string }
  | { type: "done" };
export type VoicePhase = "idle" | "listening" | "processing" | "speaking";

export function byId<K extends HTMLElement = HTMLElement>(id: string): K {
  const found = document.getElementById(id);
  if (!found) throw new Error(`Missing element: ${id}`);
  return found as K;
}

export function element<K extends keyof HTMLElementTagNameMap>(tag: K, className = "", content = ""): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = content;
  return node;
}

export async function request<T>(url: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method,
    ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data.error === "string") message = data.error;
      else if (typeof data.detail === "string") message = data.detail;
    } catch { /* the status code remains useful */ }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}
