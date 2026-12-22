// Operator-run browser acceptance checks. Start ./run on loopback first.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const base = new URL(process.env.MIRROR_URL || "http://127.0.0.1:8765");
assert.ok(["localhost", "127.0.0.1"].includes(base.hostname), "Run browser smoke only against a local prototype.");
const { chromium } = await import(process.env.PLAYWRIGHT_PACKAGE || "playwright");
const root = resolve(process.env.MIRROR_SCREENSHOTS || "screenshots");
const filename = process.env.MIRROR_VOICE_WAV && resolve(process.env.MIRROR_VOICE_WAV);
const widgetKeys = ["clock", "weather", "calendar", "tasks", "deadlines", "briefing"];
const defaults = Object.fromEntries(widgetKeys.map(widget => [widget, null]));
const errors = [];

async function api(path, method = "GET", data) {
  const response = await fetch(new URL(path, base), {
    method, headers: { "Content-Type": "application/json" }, body: data === undefined ? undefined : JSON.stringify(data),
  });
  assert.ok(response.ok, `${method} ${path}: ${response.status}`);
  return response.json();
}

async function expectLayout(page, distance, mode) {
  await page.waitForFunction(([distance, mode]) => {
    const mirror = document.querySelector("#mirror");
    return mirror.dataset.distance === distance && mirror.dataset.mode === mode;
  }, [distance, mode]);
}

async function nonOverlapping(page) {
  const problems = await page.locator(".stage > :not([hidden])").evaluateAll(nodes => {
    const areas = nodes.map(node => [node.id, node.getBoundingClientRect()]);
    const problems = [];
    for (const [index, [id, a]] of areas.entries()) {
      if (a.left < -1 || a.right > innerWidth + 1) problems.push(`${id}: outside horizontal viewport`);
      for (const [other, b] of areas.slice(index + 1)) {
        if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
            Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) problems.push(`${id} overlaps ${other}`);
      }
    }
    return problems;
  });
  assert.deepEqual(problems, []);
}

await mkdir(root, { recursive: true });
const browser = await chromium.launch({
  chromiumSandbox: true,
  executablePath: process.env.CHROMIUM_PATH,
  args: filename ? ["--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${filename}%noloop`] : [],
});
const original = await api("/api/state").catch(async error => { await browser.close(); throw error; });
try {
  await api("/api/settings", "PATCH", { mode: "ambient", distance: 0, widgets: defaults });
  const context = await browser.newContext({ viewport: { width: 1440, height: 810 }, permissions: filename ? ["microphone"] : [] });
  const page = await context.newPage();
  page.on("pageerror", error => errors.push(String(error)));
  await page.goto(base.href);
  await expectLayout(page, "near", "ambient");
  for (const [mode, label] of [["ambient", "Ambient"], ["morning", "Morning"], ["productivity", "Productivity"], ["assistant", "Assistant"]]) {
    const modeButton = page.getByRole("button", { name: label, exact: true });
    await modeButton.focus();
    await page.keyboard.press("Space");
    for (const [key, scale] of [["3", "far"], ["2", "medium"], ["1", "near"]]) {
      await page.keyboard.press(key);
      await expectLayout(page, scale, mode);
      await nonOverlapping(page);
      if ((mode === "ambient" && scale === "far") || (mode === "morning" && scale === "near") ||
          (mode === "productivity" && scale === "medium")) {
        await page.screenshot({ path: resolve(root, `${mode}-${scale}.png`), animations: "disabled" });
      }
    }
  }
  await page.getByRole("button", { name: "Ambient", exact: true }).click();
  await expectLayout(page, "near", "ambient");
  await page.getByRole("button", { name: "Expand Calendar", exact: true }).click();
  await page.locator("#calendar[data-size=expanded]").waitFor();
  await page.getByRole("button", { name: "Contract Calendar", exact: true }).click();
  await page.locator("#calendar[data-size=standard]").waitFor();
  await page.getByRole("button", { name: "Type to assistant", exact: true }).click();
  await page.getByRole("textbox", { name: "Ask the assistant" }).fill("Expand the calendar");
  await page.getByRole("button", { name: "Send message" }).click();
  await page.locator("#calendar[data-size=expanded]").waitFor();
  await page.locator("#assistant[data-phase=idle]").waitFor({ timeout: 25000 });
  await expectLayout(page, "near", "ambient");
  if (filename) {
    assert.equal(original.ai.stt, true, "Voice smoke needs installed Whisper.");
    assert.equal(original.ai.tts, true, "Voice smoke needs installed Piper.");
    await page.getByRole("button", { name: "Ambient", exact: true }).focus();
    await page.keyboard.press("v");
    await page.locator("#assistant[data-phase=listening]").waitFor();
    await page.locator("#assistant[data-phase=speaking]").waitFor({ timeout: 25000 });
    assert.ok((await page.locator("#transcript").textContent()).trim(), "Whisper emitted a transcript");
    await page.screenshot({ path: resolve(root, "assistant-speaking.png"), animations: "disabled" });
    await page.locator("#assistant[data-phase=idle]").waitFor({ timeout: 25000 });
    console.log(await page.locator("#assistant-metrics").textContent());
  }
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("heading", { name: "Widget visibility" }).waitFor();
  await page.screenshot({ path: resolve(root, "settings.png"), animations: "disabled", fullPage: true });
  const draftTask = page.getByLabel("Task title", { exact: true });
  const draftEvent = page.getByLabel("Event title", { exact: true });
  await draftTask.fill("Unsubmitted task");
  await draftEvent.fill("Unsubmitted event");
  await page.getByLabel("Weather", { exact: true }).selectOption("hidden");
  await page.waitForFunction(() => document.querySelector("#weather").hidden);
  assert.equal(await draftTask.inputValue(), "Unsubmitted task");
  assert.equal(await draftEvent.inputValue(), "Unsubmitted event");
  await draftTask.focus();
  const accent = await page.getByLabel("Accent color").inputValue() === "#778899" ? "#997788" : "#778899";
  await api("/api/settings", "PATCH", { accent });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.waitForFunction(value => document.querySelector('input[name=accent]').value === value, accent);
  assert.equal(await draftTask.evaluate(input => document.activeElement === input), true, "A settings refresh does not detach the focused draft input.");
  assert.equal((await api("/api/state")).settings.widgets.weather, "hidden");
  await page.getByRole("link", { name: "Back to mirror" }).click();
  await expectLayout(page, "near", "ambient");
  await nonOverlapping(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await nonOverlapping(page);
  assert.deepEqual(errors, []);
  console.log(`Browser smoke passed; screenshots in ${root}${filename ? "" : " (voice not run; set MIRROR_VOICE_WAV to opt in)"}.`);
} finally {
  await browser.close();
  await api("/api/settings", "PATCH", { ...original.settings, widgets: { ...defaults, ...original.settings.widgets } });
}
