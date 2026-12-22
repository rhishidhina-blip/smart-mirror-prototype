import { byId, element, request } from "./shared.js";
import type { CalendarEvent, MirrorState, MirrorTask, Settings, Widget, WidgetSize } from "./shared.js";
import { autoSettings, contextMode, countdown, modeNames, proximity, weatherLabel, widgetNames, widgets, widgetSize } from "./context.js";
import { VoiceInteraction } from "./voice.js";

let state: MirrorState = { settings: autoSettings, tasks: [], events: [], weather: null, ai: { llm: false, stt: false, tts: false } };
let hydrated = false;
let composing = false;
let settingsPage = location.pathname.replace(/\/$/, "") === "/settings";
let localDistance: number | undefined;
let distanceTimer: number | undefined;
let noticeTimer: number | undefined;
let responseTimer: number | undefined;
let lastContext = "";
let lastSettings = "";
let briefingText = "";
let briefingBusy = false;
let commands: Promise<unknown> = Promise.resolve();
let pendingChanges = 0;
let readId = 0;
const temporaryWidgets = new Map<Widget, { size: WidgetSize; expires: number }>();
const dateLabel = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "long", day: "numeric" });
const shortDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const clockLabel = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", hour12: true });
const shortDay = new Intl.DateTimeFormat(undefined, { weekday: "short" });
const modeButtons = byId("mode-buttons");
const slider = byId<HTMLInputElement>("distance-slider");
const mirror = byId("mirror");
const assistant = byId("assistant");
const assistantOutput = byId("assistant-output");
const transcript = byId("transcript");
const answer = byId("assistant-response");
const composeForm = byId<HTMLFormElement>("assistant-form");
const input = byId<HTMLInputElement>("assistant-input");

function notice(value: string) {
  const target = byId("notice");
  target.textContent = value;
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => { target.textContent = ""; }, 4600);
}

function syncOutputVisibility() {
  assistantOutput.hidden = !transcript.textContent && !answer.textContent;
}

const voice = new VoiceInteraction({
  phase(phase) {
    assistant.dataset.phase = phase;
    const mic = byId<HTMLButtonElement>("mic-button");
    mic.setAttribute("aria-label", phase === "idle" ? "Start listening" : phase === "listening" ? "Finish listening" : "Cancel assistant");
    mic.title = mic.getAttribute("aria-label") ?? "";
    const label = phase.toUpperCase();
    byId("assistant-caption").textContent = phase === "idle" ? "LOCAL ASSISTANT  /  READY" : `LOCAL ASSISTANT  /  ${label}`;
    clearTimeout(responseTimer);
    if (phase === "idle") {
      briefingBusy = false;
      responseTimer = window.setTimeout(() => {
        transcript.textContent = "";
        answer.textContent = "";
        syncOutputVisibility();
      }, 15000);
    }
    renderDashboard(true);
  },
  transcript(value) { transcript.textContent = value; syncOutputVisibility(); },
  response(value, briefing) {
    if (briefing) {
      briefingText = value;
      const copy = document.querySelector<HTMLParagraphElement>(".briefing-copy");
      if (copy) copy.textContent = value || "Generating with Qwen…";
    } else {
      answer.textContent = value;
      syncOutputVisibility();
      assistantOutput.scrollTop = assistantOutput.scrollHeight;
    }
  },
  action(action) {
    if (action.kind === "widget" && action.temporary && widgets.includes(action.widget)) {
      temporaryWidgets.set(action.widget, { size: action.state, expires: Date.now() + 18000 });
      renderDashboard(true);
    } else {
      if (action.kind === "undo") temporaryWidgets.clear();
      else if (action.kind === "widget") temporaryWidgets.delete(action.widget);
      void refresh();
    }
  },
  metrics(value) {
    const metrics = byId("assistant-metrics");
    metrics.textContent = value;
    metrics.hidden = !value;
  },
  notice,
}, byId<HTMLCanvasElement>("waveform"));

function updateState(incoming: MirrorState) {
  const changed = !hydrated || JSON.stringify(incoming) !== JSON.stringify(state);
  hydrated = true;
  state = incoming;
  if (changed) {
    renderDashboard(true);
    if (settingsPage) renderSettings();
  }
}

async function refresh(showError = false) {
  if (pendingChanges) return;
  const serial = ++readId;
  try {
    const incoming = await request<MirrorState>("/api/state");
    if (serial === readId && pendingChanges === 0) updateState(incoming);
  } catch {
    if (showError && !hydrated) notice("Mirror service unavailable. Start the local launcher and reload.");
  }
}

function write(path: string, method: string, payload: unknown): Promise<boolean> {
  pendingChanges++;
  readId++;
  const operation = commands.then(async () => {
    try {
      updateState(await request<MirrorState>(path, method, payload));
      return true;
    } catch (error) {
      notice((error as Error).message);
      return false;
    } finally {
      pendingChanges--;
    }
  });
  commands = operation;
  return operation;
}

function updateSettings(patch: Partial<Settings>): Promise<boolean> {
  return write("/api/settings", "PATCH", patch);
}

function setDistance(value: number, immediate = false) {
  localDistance = value;
  renderDashboard(true);
  clearTimeout(distanceTimer);
  const apply = async () => {
    await updateSettings({ distance: value });
    if (localDistance === value) {
      localDistance = undefined;
      renderDashboard(true);
    }
  };
  if (immediate) void apply();
  else distanceTimer = window.setTimeout(() => void apply(), 160);
}

function dateAndTime(value: string, now: Date): string {
  const date = new Date(value);
  return date.toDateString() === now.toDateString() ? clockLabel.format(date) : shortDate.format(date);
}

function setClock(now: Date) {
  const parts = clockLabel.formatToParts(now);
  const text = parts.filter(part => part.type !== "dayPeriod").map(part => part.value).join("").trim();
  const date = byId<HTMLTimeElement>("clock-date");
  const time = byId<HTMLTimeElement>("clock-time");
  time.dateTime = now.toISOString();
  time.textContent = text;
  date.dateTime = now.toISOString();
  date.textContent = dateLabel.format(now);
  const period = byId("clock-period");
  period.textContent = parts.find(part => part.type === "dayPeriod")?.value ?? "";
}

function widgetHeader(widget: Widget, title: string, size: WidgetSize): HTMLElement {
  const row = element("div", "widget-head");
  const label = element("div", "eyebrow widget-label");
  label.append(element("span", "widget-index", String(widgets.indexOf(widget) + 1).padStart(2, "0")), element("h2", "widget-title", title));
  const button = element("button", "widget-command", size === "expanded" ? "−" : "+");
  const command = size === "expanded" ? "Contract" : "Expand";
  button.type = "button";
  button.dataset.focusKey = `widget-${widget}`;
  button.title = `${command} ${widgetNames[widget]}`;
  button.setAttribute("aria-label", button.title);
  button.onclick = () => {
    temporaryWidgets.delete(widget);
    void updateSettings({ widgets: { [widget]: size === "expanded" ? "standard" : "expanded" } });
  };
  row.append(label, button);
  return row;
}

function weatherIcon(code: number): SVGSVGElement {
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("viewBox", "0 0 40 40");
  icon.setAttribute("fill", "none");
  icon.setAttribute("stroke", "currentColor");
  icon.setAttribute("stroke-linecap", "round");
  icon.setAttribute("aria-hidden", "true");
  icon.classList.add("weather-mark");
  const draw = (d: string) => {
    const path = document.createElementNS(icon.namespaceURI, "path");
    path.setAttribute("d", d);
    icon.append(path);
  };
  if (code === 0 || code === 1) {
    draw("M20 3v4m0 26v4M3 20h4m26 0h4M8 8l3 3m18 18 3 3m0-24-3 3M11 29l-3 3");
    draw("M20 11a9 9 0 1 1 0 18 9 9 0 0 1 0-18Z");
  } else {
    if (code === 2) draw("M8 8a6 6 0 0 1 9 4M4 13H2m8-7V3m-6 5L2 6");
    draw("M11 28a5.5 5.5 0 1 1 1.5-10.8 8 8 0 0 1 15 2.5 4.3 4.3 0 1 1 1.4 8.3Z");
    if (code >= 51) draw("M14 32l-2 4m8-4-2 4m8-4-2 4");
    if (code === 45 || code === 48) draw("M11 31h17m-15 4h13");
  }
  return icon;
}

function weatherContent(size: WidgetSize) {
  const area = byId("weather");
  const weather = state.weather;
  area.replaceChildren(widgetHeader("weather", state.settings.location.name, size));
  if (!weather) {
    area.append(element("p", "weather-unavailable", "Weather unavailable"), element("p", "weather-description", hydrated ? "Waiting for live forecast" : "Connecting to mirror service"));
    return;
  }
  const reading = element("div", "weather-reading");
  const temperature = element("span", "temperature", String(Math.round(weather.temperature)));
  temperature.append(element("span", "temperature-unit", "°C"));
  reading.append(weatherIcon(weather.code), temperature);
  const details = `${weatherLabel(weather.code)}${size !== "compact" ? ` · Feels ${Math.round(weather.apparent)}°` : ""}${weather.stale ? " · Cached" : ""}`;
  area.append(reading, element("p", "weather-description", details));
  if (size === "expanded" || (size === "standard" && mirror.dataset.distance !== "far")) {
    const list = element("ul", "forecast");
    list.setAttribute("aria-label", "Forecast");
    for (const day of weather.forecast.slice(0, size === "expanded" ? 4 : 2)) {
      const item = element("li");
      const time = new Date(`${day.date}T12:00:00`);
      item.append(element("span", "day-label", shortDay.format(time)), element("span", "", `${Math.round(day.high)}° / ${Math.round(day.low)}°`));
      item.title = weatherLabel(day.code);
      list.append(item);
    }
    area.append(list);
  }
  const credit = element("a", "weather-credit", "Weather data by Open-Meteo · CC BY 4.0");
  credit.href = "https://open-meteo.com/en/licence";
  credit.target = "_blank";
  credit.rel = "noopener noreferrer";
  area.append(credit);
}

function panel(widget: Widget, size: WidgetSize, title = widgetNames[widget]): HTMLElement {
  const area = byId(widget);
  const inner = element("div", "widget-detail");
  area.replaceChildren(widgetHeader(widget, title, size), inner);
  return inner;
}

function displayCalendar(size: WidgetSize, events: CalendarEvent[], now: Date) {
  const inner = panel("calendar", size, "Calendar");
  if (!events.length) {
    inner.append(element("p", "widget-empty", "No upcoming events"));
    return;
  }
  const list = element("ul", "list");
  for (const event of events.slice(0, size === "compact" ? 1 : size === "standard" ? 2 : 4)) {
    const row = element("li", "list-row");
    const label = element("time", "event-time", dateAndTime(event.start, now));
    label.dateTime = event.start;
    const title = element("span", "list-title", event.title);
    title.title = event.title;
    row.append(label, title);
    if (size === "expanded" && event.demo) row.append(element("span", "list-meta", "Demo"));
    list.append(row);
  }
  inner.append(list);
}

function displayTasks(size: WidgetSize, tasks: MirrorTask[], now: Date) {
  const inner = panel("tasks", size, "Priorities");
  if (!tasks.length) {
    inner.append(element("p", "widget-empty", "No local tasks"));
    return;
  }
  const list = element("ul", "list");
  for (const task of tasks.slice(0, size === "compact" ? 1 : size === "standard" ? 2 : 4)) {
    const row = element("li", "list-row");
    const complete = element("input", "task-toggle");
    complete.type = "checkbox";
    complete.checked = task.done;
    complete.setAttribute("aria-label", `Complete ${task.title}`);
    complete.dataset.focusKey = `complete-${task.id}`;
    complete.onchange = () => {
      const checked = complete.checked;
      void write(`/api/tasks/${encodeURIComponent(task.id)}`, "PATCH", { done: checked }).then(ok => {
        if (!ok) complete.checked = !checked;
      });
    };
    const title = element("span", "list-title", task.title);
    title.title = task.title;
    row.append(complete, title);
    if (size === "compact") {
      if (task.priority && !task.done) row.append(element("span", "priority-star", "✦"));
    } else {
      const priority = element("button", "priority-star priority-button", task.priority ? "✦" : "✧");
      priority.type = "button";
      priority.dataset.focusKey = `priority-${task.id}`;
      priority.title = `Daily priority: ${task.title}`;
      priority.setAttribute("aria-label", priority.title);
      priority.setAttribute("aria-pressed", String(task.priority));
      priority.onclick = () => void write(`/api/tasks/${encodeURIComponent(task.id)}`, "PATCH", { priority: !task.priority });
      row.append(priority);
    }
    if (task.due && size !== "compact") row.append(element("span", "list-meta", dateAndTime(task.due, now)));
    list.append(row);
  }
  inner.append(list);
}

function displayDeadlines(size: WidgetSize, tasks: MirrorTask[], now: Date) {
  const inner = panel("deadlines", size);
  if (!tasks.length) {
    inner.append(element("p", "widget-empty", "No approaching deadlines"));
    return;
  }
  const list = element("ul", "list");
  for (const task of tasks.slice(0, size === "compact" ? 1 : size === "standard" ? 2 : 3)) {
    const row = element("li", "list-row");
    const title = element("span", "list-title", task.title);
    title.title = task.title;
    const due = task.due!;
    const urgent = Date.parse(due) - now.getTime() <= 24 * 3600000;
    row.append(title, element("time", `list-meta${urgent ? " urgent" : ""}`, countdown(due, now.getTime())));
    list.append(row);
  }
  inner.append(list);
}

function displayBriefing(size: WidgetSize) {
  const inner = panel("briefing", size);
  inner.append(element("p", "briefing-copy", briefingText || (briefingBusy ? "Generating with Qwen…" : "A short look at what’s ahead, generated locally.")));
  const button = element("button", "secondary", briefingBusy ? "Generating…" : briefingText ? "Refresh briefing" : "Generate briefing");
  button.type = "button";
  button.dataset.focusKey = "generate-briefing";
  button.disabled = voice.phase !== "idle" || !state.ai.llm;
  if (!state.ai.llm) button.title = "Local Qwen is unavailable";
  button.onclick = () => {
    briefingBusy = true;
    void voice.send({ text: "Give me a short daily briefing.", briefing: true }, false);
  };
  inner.append(button);
}

function renderDashboard(force = false) {
  const now = new Date();
  const settings = state.settings;
  const mode = contextMode(settings, voice.phase !== "idle" || composing, now.getHours());
  const distance = localDistance ?? settings.distance;
  const view = proximity(distance);
  const events = state.events.filter(event => Date.parse(event.start) > now.getTime() - 5 * 60000)
    .sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  const active = state.tasks.slice().sort((a, b) => Number(a.done) - Number(b.done) || Number(b.priority) - Number(a.priority));
  const deadlines = active.filter(task => !task.done && task.due).sort((a, b) => Date.parse(a.due!) - Date.parse(b.due!));
  const flags = {
    soon: events.length > 0 && Date.parse(events[0].start) - now.getTime() < 3600000,
    urgent: deadlines.length > 0 && Date.parse(deadlines[0].due!) - now.getTime() < 24 * 3600000,
  };
  for (const [key, item] of temporaryWidgets) if (item.expires <= now.getTime()) temporaryWidgets.delete(key);
  const context = JSON.stringify([mode, view, flags, [...temporaryWidgets], now.getHours(), now.getMinutes()]);
  if (!force && context === lastContext) return;
  lastContext = context;
  mirror.dataset.mode = mode;
  mirror.dataset.distance = view;
  document.documentElement.style.setProperty("--accent-base", settings.accent);
  document.documentElement.style.setProperty("--accent", mode === "morning" ? "color-mix(in srgb, var(--accent-base) 45%, #ffd19a)" :
    mode === "productivity" ? "color-mix(in srgb, var(--accent-base) 54%, #a4adff)" :
    mode === "assistant" ? "color-mix(in srgb, var(--accent-base) 60%, #a7e5ff)" : "var(--accent-base)");
  byId("active-mode").textContent = modeNames[mode].toUpperCase();
  byId("demo-flag").hidden = !state.tasks.some(task => task.demo) && !state.events.some(event => event.demo);
  slider.value = String(distance);
  slider.setAttribute("aria-valuetext", view);
  byId("distance-label").textContent = view[0].toUpperCase() + view.slice(1);
  for (const button of modeButtons.querySelectorAll<HTMLButtonElement>("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.modeTarget === settings.mode || (mode === "assistant" && voice.phase !== "idle" && button.dataset.modeTarget === "assistant")));
  }
  const focusKey = (document.activeElement as HTMLElement)?.dataset.focusKey;
  for (const widget of widgets) {
    const size = widgetSize(widget, view, mode, settings, flags, temporaryWidgets.get(widget)?.size);
    const node = byId(widget);
    node.dataset.size = size;
    node.hidden = size === "hidden";
    if (node.hidden) continue;
    switch (widget) {
      case "clock": break;
      case "weather": weatherContent(size); break;
      case "calendar": displayCalendar(size, events, now); break;
      case "tasks": displayTasks(size, active, now); break;
      case "deadlines": displayDeadlines(size, deadlines, now); break;
      case "briefing": displayBriefing(size); break;
    }
  }
  if (focusKey) [...mirror.querySelectorAll<HTMLElement>("[data-focus-key]")].find(node => node.dataset.focusKey === focusKey)?.focus({ preventScroll: true });
}

function settingsCard(title: string): HTMLElement {
  const card = element("section", "settings-card");
  card.append(element("h2", "", title));
  return card;
}

function selectOptions(options: ReadonlyArray<readonly [string, string]>, current: string) {
  const field = element("select");
  for (const [value, label] of options) {
    const option = element("option", "", label);
    option.value = value;
    field.append(option);
  }
  field.value = current;
  return field;
}

function labeled(text: string, control: HTMLElement, className = "settings-row") {
  const row = element("label", className);
  row.append(element("span", "", text), control);
  return row;
}

function field(name: string, type: string, value = "", required = false) {
  const input = element("input");
  input.name = name;
  input.type = type;
  input.value = value;
  input.required = required;
  return input;
}

function saveButton(label: string) {
  const button = element("button", "secondary", label);
  button.type = "submit";
  return button;
}

function renderSettings(force = false) {
  const settings = state.settings;
  const signature = JSON.stringify([settings, hydrated]);
  if (!force && lastSettings === signature) return;
  lastSettings = signature;
  const panel = byId("settings-content");
  const display = settingsCard("Display");
  const mode = selectOptions(Object.entries(modeNames), settings.mode);
  mode.onchange = () => void updateSettings({ mode: mode.value as Settings["mode"] });
  const distance = selectOptions([["0", "Near"], ["50", "Medium"], ["100", "Far"]],
    proximity(settings.distance) === "near" ? "0" : proximity(settings.distance) === "medium" ? "50" : "100");
  distance.onchange = () => void updateSettings({ distance: Number(distance.value) });
  const accent = field("accent", "color", settings.accent);
  accent.onchange = () => void updateSettings({ accent: accent.value });
  display.append(labeled("Display mode", mode), labeled("Viewing distance", distance), labeled("Accent color", accent),
    element("p", "settings-note", "Automatic mode shows a morning briefing from 5 to 11 a.m."));

  const widgetCard = settingsCard("Widget visibility");
  for (const widget of widgets) {
    const size = selectOptions([["auto", "Automatic"], ["hidden", "Hidden"], ["compact", "Compact"],
      ["standard", "Standard"], ["expanded", "Expanded"]], settings.widgets[widget] ?? "auto");
    size.onchange = () => void updateSettings({ widgets: { [widget]: size.value === "auto" ? null : size.value as WidgetSize } });
    widgetCard.append(labeled(widgetNames[widget], size));
  }

  const locationCard = settingsCard("Weather location");
  const locationForm = element("form");
  const place = field("place", "text", settings.location.name, true);
  place.maxLength = 70;
  const lat = field("latitude", "number", String(settings.location.latitude), true);
  lat.min = "-90";
  lat.max = "90";
  lat.step = "any";
  const lon = field("longitude", "number", String(settings.location.longitude), true);
  lon.min = "-180";
  lon.max = "180";
  lon.step = "any";
  locationForm.append(labeled("City label", place), labeled("Latitude", lat), labeled("Longitude", lon), saveButton("Save location"));
  locationForm.onsubmit = async (event) => {
    event.preventDefault();
    const ok = await updateSettings({ location: { name: place.value.trim(), latitude: lat.valueAsNumber, longitude: lon.valueAsNumber } });
    if (ok) byId("settings-status").textContent = "Weather location saved.";
  };
  locationCard.append(locationForm, element("p", "settings-note", "Only the configured coordinates are sent to Open-Meteo."));

  const cards = [display, widgetCard, locationCard];
  const entries = panel.querySelector("#settings-entries") ?? buildEntries();
  for (const card of [...cards, entries]) {
    for (const control of card.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLButtonElement>("input, select, button")) {
      control.disabled = !hydrated;
    }
  }
  if (entries.parentNode === panel) {
    // Don't detach focused inputs or erase an unfinished task or event.
    for (const [index, card] of cards.entries()) panel.children[index].replaceWith(card);
  } else {
    panel.replaceChildren(...cards, entries);
  }
}

function buildEntries(): HTMLElement {
  const entries = settingsCard("Local calendar & tasks");
  entries.id = "settings-entries";
  const task = element("form");
  const taskTitle = field("task", "text", "", true);
  taskTitle.maxLength = 120;
  const due = field("due", "datetime-local");
  const priority = field("priority", "checkbox");
  task.append(labeled("Task title", taskTitle), labeled("Deadline (optional)", due), labeled("Daily priority", priority), saveButton("Add task"));
  task.onsubmit = async (event) => {
    event.preventDefault();
    const ok = await write("/api/tasks", "POST", { title: taskTitle.value.trim(), priority: priority.checked, due: due.value ? new Date(due.value).toISOString() : null });
    if (ok) { task.reset(); byId("settings-status").textContent = "Task added."; }
  };
  const entry = element("form");
  const entryTitle = field("event", "text", "", true);
  entryTitle.maxLength = 120;
  const start = field("start", "datetime-local", "", true);
  entry.append(labeled("Event title", entryTitle), labeled("Starts", start), saveButton("Add event"));
  entry.onsubmit = async (event) => {
    event.preventDefault();
    if (!start.value) return;
    const ok = await write("/api/events", "POST", { title: entryTitle.value.trim(), start: new Date(start.value).toISOString() });
    if (ok) { entry.reset(); byId("settings-status").textContent = "Event added."; }
  };
  entries.append(task, entry);
  return entries;
}

function route() {
  settingsPage = location.pathname.replace(/\/$/, "") === "/settings";
  mirror.hidden = settingsPage;
  byId("settings").hidden = !settingsPage;
  document.title = settingsPage ? "Settings — still." : "still. — Smart mirror";
  if (settingsPage) {
    setCompose(false);
    voice.cancel();
    renderSettings(true);
  } else renderDashboard(true);
}

function navigate(path: string, event: MouseEvent) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
  event.preventDefault();
  if (location.pathname !== path) history.pushState(null, "", path);
  route();
}

function setCompose(value: boolean, focus = false) {
  composing = value;
  composeForm.hidden = !value;
  byId("keyboard-button").setAttribute("aria-expanded", String(value));
  if (value && focus) input.focus();
  renderDashboard(true);
}

for (const button of modeButtons.querySelectorAll<HTMLButtonElement>("button")) {
  button.addEventListener("click", () => {
    const mode = button.dataset.modeTarget as Settings["mode"];
    void updateSettings({ mode });
  });
}
slider.addEventListener("input", () => setDistance(Number(slider.value)));
slider.addEventListener("change", () => setDistance(Number(slider.value), true));
byId<HTMLAnchorElement>("settings-link").addEventListener("click", event => navigate("/settings", event));
byId<HTMLAnchorElement>("mirror-link").addEventListener("click", event => navigate("/", event));
byId("mic-button").addEventListener("click", () => void voice.listen(state.ai.stt));
byId("keyboard-button").addEventListener("click", () => setCompose(!composing, !composing));
composeForm.addEventListener("submit", event => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  void voice.send({ text }, state.ai.tts);
  setCompose(false);
});
window.addEventListener("popstate", route);
window.addEventListener("keydown", event => {
  if (settingsPage || event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === "Escape") {
    setCompose(false);
    voice.cancel();
    return;
  }
  const target = event.target instanceof HTMLElement ? event.target : undefined;
  if (target && (target.isContentEditable || target.matches("select, textarea, input:not([type=button],[type=checkbox],[type=color],[type=radio],[type=range],[type=reset],[type=submit])"))) return;
  if (/^[123]$/.test(event.key)) {
    event.preventDefault();
    setDistance((Number(event.key) - 1) * 50, true);
  } else if (event.key.toLowerCase() === "v" || (event.code === "Space" && !target?.closest("button, a, input, summary, [role=button]"))) {
    event.preventDefault();
    void voice.listen(state.ai.stt);
  }
});
window.addEventListener("focus", () => void refresh());
route();
setClock(new Date());
void refresh(true);
window.setInterval(() => {
  setClock(new Date());
  if (!settingsPage) renderDashboard();
}, 1000);
window.setInterval(() => void refresh(), 8000);
