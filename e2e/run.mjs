// Runs every spec in specs/ in order and exits non-zero if any check fails or a spec crashes.
// scripts/tester.py sets BASE_URL and starts the app; `node run.mjs paging` runs one spec.
import { mkdirSync, readdirSync } from "node:fs";

import { Checks, SHOTS, launch } from "./lib.mjs";

mkdirSync(SHOTS, { recursive: true });
const only = process.argv[2];
const files = readdirSync(new URL("./specs/", import.meta.url))
  .filter((f) => f.endsWith(".mjs") && (!only || f.includes(only)))
  .sort();

const browser = await launch();
let failed = 0;
let passed = 0;
for (const file of files) {
  const name = file.replace(/\.mjs$/, "");
  const checks = new Checks(name);
  try {
    const { default: spec } = await import(`./specs/${file}`);
    await spec(browser, checks);
  } catch (error) {
    checks.ok(false, `crashed: ${String(error.message ?? error).split("\n")[0]}`);
  }
  failed += checks.results.filter((r) => !r.passed).length;
  passed += checks.results.filter((r) => r.passed).length;
}
await browser.close();
console.log(`\n${passed} passed, ${failed} failed (${files.length} specs)`);
process.exit(failed === 0 && passed > 0 ? 0 : 1);
