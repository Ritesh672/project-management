// Shared helpers for the browser checks. Each spec gets a fresh browser context per sign-in and
// creates its own data with a unique stamp, so specs don't depend on each other.
import { fileURLToPath } from "node:url";
import { crc32, deflateSync } from "node:zlib";

import { chromium } from "playwright";

export const BASE = (process.env.BASE_URL ?? "http://localhost:5173").replace(/\/$/, "");
export const PASSWORD = process.env.TASKFLOW_DEMO_PASSWORD ?? "demo password 1"; // same name as seed-demo
export const ADMIN = "meera@example.com";
export const EMPLOYEE = "asha@example.com";
export const SHOTS = fileURLToPath(new URL("./artifacts/", import.meta.url)); // .pathname breaks on Windows

export async function launch() {
  // CHROME_PATH uses an installed Chrome; otherwise Playwright's own Chromium
  // (install once with: npx playwright install chromium).
  return chromium.launch({
    executablePath: process.env.CHROME_PATH || undefined,
    args: ["--no-sandbox"],
    // Playwright hides scrollbars in headless mode; show them, as on a Windows laptop, so
    // checks see real layout widths and can use a scrollbar.
    ignoreDefaultArgs: ["--hide-scrollbars"],
  });
}

/** Results of one spec: each check is one line in the tester's report. */
export class Checks {
  constructor(spec) {
    this.spec = spec;
    this.results = [];
  }
  ok(passed, what) {
    this.results.push({ passed: Boolean(passed), what });
    console.log(`${passed ? "PASS" : "FAIL"} [${this.spec}] ${what}`);
  }
}

export async function signIn(browser, email, password = PASSWORD) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  await page.goto(`${BASE}/login`);
  await page.fill("input[type=email]", email);
  await page.fill("input[type=password]", password);
  await page.click("button:has-text('Sign in')");
  await page.waitForSelector("#content h1"); // admins land on Projects, employees on My work
  return page;
}

/** JSON API calls with the page's session cookie. Throws on an unexpected status. */
export function apiOf(page) {
  const call = async (method, path, data, expected = [200, 201, 204]) => {
    const response = await page.request.fetch(`${BASE}/api${path}`, { method, data });
    if (!expected.includes(response.status())) {
      throw new Error(`${method} ${path} -> ${response.status()}: ${await response.text()}`);
    }
    return response.status() === 204 ? null : response.json();
  };
  return {
    get: (path) => call("GET", path),
    post: (path, data) => call("POST", path, data),
    patch: (path, data, expected) => call("PATCH", path, data, expected),
    delete: (path) => call("DELETE", path),
    raw: (method, path, data) => page.request.fetch(`${BASE}/api${path}`, { method, data }),
  };
}

/**
 * Dates relative to the team's today, as YYYY-MM-DD. "Today" is the server's (the team's time
 * zone), not this machine's: near midnight the two differ and "due today" would read as late.
 */
export async function teamDays(api) {
  const { today } = await api.get("/me/summary");
  const base = new Date(`${today}T00:00:00Z`);
  return (days) => new Date(base.getTime() + days * 86_400_000).toISOString().slice(0, 10);
}

/**
 * Controls in the page's main area shorter than the 40 px phone touch target (docs/DESIGN.md).
 * A checkbox or radio is measured by its label, which is what a finger hits.
 */
export async function smallTargets(page) {
  return page.evaluate(() =>
    [
      ...document.querySelectorAll(
        "#content :is(a, button, select, summary, textarea, input:not([type=checkbox], [type=radio]), label:has(> input:is([type=checkbox], [type=radio])))",
      ),
    ]
      .map((el) => ({ el, box: el.getBoundingClientRect() }))
      .filter(({ box }) => box.width > 1 && box.height > 1 && box.height < 40) // screen-reader-only text is 1 px
      .map(
        ({ el, box }) =>
          `${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") || el.textContent).trim().slice(0, 40)}" ${Math.round(box.height)}px`,
      ),
  );
}

/** What has keyboard focus, for checks that focus never falls back to the page body. */
export const focused = (page) =>
  page.evaluate(() => {
    const el = document.activeElement;
    return { tag: el?.tagName ?? "", id: el?.id ?? "", text: (el?.textContent ?? "").trim() };
  });

/** A real PNG: diagonal bands in greys, so a preview has something to show. */
export function png(width, height) {
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const [size, sum] = [Buffer.alloc(4), Buffer.alloc(4)];
    size.writeUInt32BE(data.length);
    sum.writeUInt32BE(crc32(body));
    return Buffer.concat([size, body, sum]);
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(width, 0);
  head.writeUInt32BE(height, 4);
  head.writeUInt8(8, 8); // 8-bit greyscale
  const rows = Buffer.alloc((width + 1) * height); // each row starts with its filter, 0
  for (let y = 0; y < height; y += 1)
    for (let x = 0; x < width; x += 1) rows[y * (width + 1) + x + 1] = (x + y) % 120 < 60 ? 210 : 160;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", head),
    chunk("IDAT", deflateSync(rows)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

export const stamp = () => `${Date.now()}${Math.floor(Math.random() * 1000)}`;

export async function newProject(api, name, extra = {}) {
  return api.post("/projects", { name, start_date: "2026-12-14", deadline: "2027-02-26", ...extra });
}
