import type { Mode, Settings, Widget, WidgetSize } from "./shared.js";

export const widgets: readonly Widget[] = ["clock", "weather", "calendar", "tasks", "deadlines", "briefing"];
export const widgetNames: Record<Widget, string> = {
  clock: "Clock", weather: "Weather", calendar: "Calendar", tasks: "Tasks & priorities", deadlines: "Deadlines", briefing: "Daily briefing",
};
export const modeNames: Record<Settings["mode"], string> = {
  auto: "Auto", ambient: "Ambient", morning: "Morning", productivity: "Productivity", assistant: "Assistant",
};
export const autoSettings: Settings = {
  mode: "auto", distance: 50, accent: "#82e4cb", widgets: {},
  location: { name: "New York", latitude: 40.71, longitude: -74.01 },
};
export type Proximity = "near" | "medium" | "far";

export function proximity(distance: number): Proximity {
  return distance < 34 ? "near" : distance > 66 ? "far" : "medium";
}

export function contextMode(settings: Settings, interacting: boolean, hour: number): Mode {
  if (interacting) return "assistant";
  if (settings.mode !== "auto") return settings.mode;
  return hour >= 5 && hour < 11 ? "morning" : "ambient";
}

export function widgetSize(widget: Widget, view: Proximity, mode: Mode, settings: Settings, flags: { soon: boolean; urgent: boolean }, temporary?: WidgetSize): WidgetSize {
  if (temporary) return temporary;
  const explicit = settings.widgets[widget];
  if (explicit) return explicit;
  switch (widget) {
    case "clock":
    case "weather":
      return view === "near" && mode === "morning" ? "expanded" : "standard";
    case "calendar":
      if (view === "far" && mode === "ambient" && !flags.soon) return "hidden";
      if (view === "far") return "compact";
      if (flags.soon || mode === "productivity" || mode === "morning") return "expanded";
      return view === "near" ? "standard" : "compact";
    case "tasks":
      if (view === "far" && mode === "ambient" && !flags.urgent) return "hidden";
      if (view === "far") return "compact";
      if (mode === "productivity") return "expanded";
      return view === "near" || mode === "morning" ? "standard" : "compact";
    case "deadlines":
      if (view === "far" && !flags.urgent && mode !== "productivity") return "hidden";
      if (view === "near" && mode === "productivity") return "expanded";
      return view === "far" || mode === "ambient" ? "compact" : "standard";
    case "briefing":
      if (view === "far" && mode !== "morning") return "hidden";
      return view === "far" ? "compact" : mode === "morning" ? "expanded" : view === "near" ? "standard" : "hidden";
  }
}

export function weatherLabel(code: number): string {
  if (code === 0) return "Clear";
  if (code === 1) return "Mostly clear";
  if (code === 2) return "Partly cloudy";
  if (code === 3) return "Overcast";
  if (code === 45 || code === 48) return "Fog";
  if (code >= 51 && code <= 57) return "Drizzle";
  if (code >= 61 && code <= 67) return "Rain";
  if ((code >= 71 && code <= 77) || (code >= 85 && code <= 86)) return "Snow";
  if (code >= 80 && code <= 82) return "Showers";
  if (code >= 95) return "Thunderstorms";
  return "Conditions unavailable";
}

export function countdown(due: string, now: number): string {
  const difference = Date.parse(due) - now;
  if (difference <= 0) return "Overdue";
  const minutes = Math.ceil(difference / 60_000);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.ceil(minutes / 60);
  if (hours < 36) return `${hours}h`;
  return `${Math.ceil(hours / 24)}d`;
}
