// T31: archive a project from its page, find it under Projects › Archived with who and when, open
// it read-only, restore it, and see it back in the active list. Uses a project of its own: a
// seeded project is never left archived, since later specs and the screenshots use them.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, focused, newProject, signIn, smallTargets, stamp } from "../lib.mjs";

/** "Dec 30, 2026 at 14:46", as the app writes the moment a project was archived. */
const WHEN = /[A-Z][a-z]{2} \d{1,2}, \d{4} at \d{2}:\d{2}/;
const fitsWidth = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const headerButtons = async (page) =>
  (await page.locator(".head-actions :is(a.button, button.button)").allInnerTexts()).map((t) => t.trim());

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);
  const s = stamp();
  const name = `Archive me ${s}`;
  const project = await newProject(api, name);
  await api.post(`/projects/${project.id}/tasks`, { title: `Kept task ${s}`, assignee_id: asha.id });
  const page = `${BASE}/projects/${project.id}`;
  const banner = admin.locator(".banner-archived");

  // the employee sees the project, with no Archive control
  const employee = await signIn(browser, EMPLOYEE);
  await employee.goto(page);
  await employee.waitForSelector("text=These numbers cover your tasks in this project.");
  check.ok(
    (await employee.locator("button:has-text('Archive')").count()) === 0,
    "an employee's view of a project has no Archive button",
  );
  await employee.goto(`${BASE}/projects?archived=true`);
  await employee.waitForSelector(`text=${name}`);
  check.ok(
    (await employee.locator("[aria-label='Show projects']").count()) === 0,
    "an employee's Projects screen has no Active/Archived switch, and ?archived=true shows their active projects",
  );

  // Archive asks first and says what happens; Cancel and Escape leave it as it was
  await admin.goto(page);
  await admin.waitForSelector(`h1:has-text('${name}')`);
  check.ok(
    JSON.stringify(await headerButtons(admin)) ===
      JSON.stringify(["Plan with AI", "Pause", "Complete", "Edit", "Archive", "Delete"]),
    "an active project offers Archive between Edit and Delete",
  );
  await admin.click(".head-actions button:has-text('Archive')");
  const dialog = admin.locator("dialog[open]");
  await dialog.waitFor();
  const words = await dialog.innerText();
  check.ok(
    words.includes(`Archive "${name}"?`) &&
      words.includes("leaves the project lists, Home's counts and every email") &&
      words.includes("read-only") &&
      words.includes("Nothing is deleted") &&
      words.includes("restore it"),
    "Archive asks first: it leaves the lists, counts and emails, turns read-only, loses nothing, can be restored",
  );
  await admin.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  check.ok(
    (await focused(admin)).text === "Archive" && (await banner.count()) === 0,
    "Escape closes the dialog, archives nothing and puts focus back on Archive",
  );

  await admin.click(".head-actions button:has-text('Archive')");
  await dialog.waitFor();
  await dialog.locator("button:has-text('Archive project')").click();
  await banner.waitFor();
  const bannerText = await banner.innerText();
  await admin
    .waitForFunction(() => document.activeElement?.textContent?.trim() === "Restore", null, { timeout: 5000 })
    .catch(() => null);
  check.ok(
    bannerText.startsWith("Archived by Meera") && WHEN.test(bannerText) && (await focused(admin)).text === "Restore",
    "after Archive the page stays, with a banner saying who archived it and when, and focus on its Restore",
  );
  check.ok(
    JSON.stringify(await headerButtons(admin)) === JSON.stringify(["Change manager", "Delete"]) &&
      (await admin.locator("button:has-text('Add task')").count()) === 0 &&
      (await admin.locator(".plan-banner, .banner-hold:not(.banner-archived)").count()) === 0,
    "an archived project offers only Change manager and Delete: no Plan with AI, Pause, Complete, Edit or Add task",
  );

  // the one change an archived project takes: who manages it (so an admin who leaves can hand it over)
  const admins = [];
  for (const who of ["Kiran", "Dev"]) {
    const email = `${who.toLowerCase()}.${s}@example.com`;
    await api.post("/users", { name: `${who} ${s}`, email, role: "admin" });
    admins.push((await api.get(`/users?role=admin&q=${encodeURIComponent(email)}`)).items[0]);
  }
  const [kiran, dev] = admins;
  await admin.click(".head-actions button:has-text('Change manager')");
  await dialog.waitFor();
  await api.patch(`/users/${dev.id}`, { is_active: false }); // gone behind the dialog's back
  await dialog.locator("select").selectOption(String(dev.id));
  await dialog.locator("button:has-text('Save manager')").click();
  const fieldError = dialog.locator(".field-error");
  await fieldError.waitFor();
  check.ok(
    (await fieldError.innerText()).includes("The manager must be an active admin."),
    "Change manager shows the server's refusal next to the field",
  );
  check.ok(
    await dialog
      .locator(`option[value='${dev.id}']`)
      .waitFor({ state: "detached", timeout: 5000 })
      .then(() => true)
      .catch(() => false),
    "after the refusal the admin who is no longer active leaves the picker",
  );
  await admin.screenshot({ path: `${SHOTS}project-archived-manager-refused.png` });
  await dialog.locator("select").selectOption(String(kiran.id));
  await dialog.locator("button:has-text('Save manager')").click();
  await dialog.waitFor({ state: "detached" });
  await admin.waitForSelector(`.meta-list li:has-text('Managed by Kiran ${s}')`);
  check.ok(
    (await banner.count()) === 1 &&
      (await api.get(`/projects/${project.id}`)).archived_at !== null &&
      (await focused(admin)).text === "Change manager",
    "a new manager saves alone: the project stays archived, the banner stays, focus returns to Change manager",
  );
  const row = admin.locator(`tr:has-text('Kept task ${s}')`);
  await row.waitFor();
  check.ok(
    (await row.locator(".status-toggle").count()) === 0 && (await row.locator(".status-pill").count()) === 1,
    "its task list shows each status as a plain pill, with no status menu",
  );
  await row.locator(".row-title").click();
  await dialog.waitFor();
  check.ok(
    (await dialog.locator("input, select, textarea").count()) === 0 &&
      (await dialog.locator("button:has-text('Delete')").count()) === 0 &&
      (await dialog.innerText()).includes("This project is archived, so its tasks can't change until it's restored."),
    "opening one of its tasks shows the details read-only, and says why",
  );
  await dialog.locator("button:has-text('Close')").click();
  await admin.goto(`${page}?view=board`);
  await admin.waitForSelector(".task-card");
  check.ok((await admin.locator(".move-toggle").count()) === 0, "on the board its cards have no Move");
  await admin.goto(`${page}/plan`);
  await admin.waitForSelector("text=An archived project can't be planned.");
  check.ok(true, "its Plan with AI page says an archived project can't be planned");

  // gone from the active list; under Archived with who and when; the switch lives in the URL
  await admin.goto(`${BASE}/projects`);
  await admin.fill("input[type=search]", name);
  await admin.waitForSelector("text=No project matches that search.");
  check.ok(true, "the archived project is gone from the active list");
  await admin.fill("input[type=search]", "");
  await admin.waitForSelector("tbody tr");
  // the archived list answers slowly here: while it loads, the active rows must not stay on screen
  let release;
  const held = new Promise((resolve) => (release = resolve));
  await admin.route("**/api/projects?*archived=true*", async (route) => {
    await held;
    await route.continue();
  });
  await admin.click("[aria-label='Show projects'] button:has-text('Archived')");
  await admin.waitForSelector(".skeleton");
  check.ok(
    (await admin.locator("table").count()) === 0,
    "switching to Archived shows the loading skeleton, not the active list's rows",
  );
  release();
  const archivedRow = admin.locator(`tr:has-text('${name}')`);
  await archivedRow.waitFor();
  await admin.unroute("**/api/projects?*archived=true*"); // only now: the held request has gone through
  check.ok(
    new URL(admin.url()).searchParams.get("archived") === "true" &&
      (await admin.locator("[aria-label='Show projects'] button[aria-pressed=true]").innerText()).trim() ===
        "Archived" &&
      (await archivedRow.innerText()).includes("Meera") &&
      (await archivedRow.innerText()).includes(`Kiran ${s}`) && // managed by, after the handover
      WHEN.test(await archivedRow.innerText()),
    "Archived (?archived=true) lists it with who archived it and when",
  );
  await admin.screenshot({ path: `${SHOTS}projects-archived.png`, fullPage: true });
  await admin.setViewportSize({ width: 390, height: 800 });
  await admin.waitForFunction(() => window.innerWidth === 390);
  check.ok(
    (await fitsWidth(admin)) &&
      (await archivedRow.locator(".show-sm").innerText()).startsWith("Archived by Meera") &&
      (await smallTargets(admin)).length === 0,
    "at 390 px the archived list fits, says who archived each under its name, and every control is a full touch target",
  );
  await archivedRow.locator(".row-title").click();
  await banner.waitFor();
  check.ok(
    (await fitsWidth(admin)) && (await smallTargets(admin)).length === 0,
    "at 390 px an archived project's page and banner fit, with full touch targets",
  );
  await admin.screenshot({ path: `${SHOTS}project-archived-phone.png`, fullPage: true });
  await admin.setViewportSize({ width: 1280, height: 900 });
  await admin.waitForFunction(() => window.innerWidth === 1280);

  // the employee loses it altogether
  const hidden = await apiOf(employee).raw("GET", `/projects/${project.id}`);
  await employee.goto(page);
  await employee.waitForSelector("text=Project not found");
  check.ok(hidden.status() === 404, "an employee gets Project not found for an archived project");

  // Restore: the banner goes, focus goes back to Archive, and it's back in the active list
  await banner.locator("button:has-text('Restore')").click();
  const notice = admin.locator(".banner-done[role=status]");
  await notice.waitFor();
  await admin
    .waitForFunction(() => document.activeElement?.textContent?.trim() === "Archive", null, { timeout: 5000 })
    .catch(() => null);
  check.ok(
    (await notice.innerText()).startsWith("Restored.") &&
      (await banner.count()) === 0 &&
      (await focused(admin)).text === "Archive" &&
      (await admin.locator("button:has-text('Add task')").count()) === 1,
    "Restore says so, removes the banner, brings back the controls and puts focus on Archive",
  );
  await admin.goto(`${BASE}/projects`);
  await admin.fill("input[type=search]", name);
  await admin.locator(`tr:has-text('${name}')`).waitFor();
  check.ok(true, "the restored project is back in the active list");
  await admin.goto(`${BASE}/projects?archived=true`);
  await admin.fill("input[type=search]", name);
  await admin.waitForSelector("text=No archived project matches that search.");
  check.ok(true, "and no longer under Archived");

  // another admin got there first: the refusal shows, and the page shows the project as it is
  await admin.goto(page);
  await admin.waitForSelector(`h1:has-text('${name}')`);
  await api.post(`/projects/${project.id}/archive`); // behind this page's back
  await admin.click(".head-actions button:has-text('Archive')");
  await dialog.waitFor();
  await dialog.locator("button:has-text('Archive project')").click();
  const refusal = admin.locator(".banner-error[role=alert]");
  await refusal.waitFor();
  await banner.waitFor();
  check.ok(
    (await refusal.innerText()).includes("This project is already archived."),
    "an Archive another admin beat says why on the page, which then shows the project archived",
  );
  // that question is answered: a later restore elsewhere doesn't bring the dialog back
  await api.post(`/projects/${project.id}/restore`);
  // a refetch, as on coming back to the tab (TanStack Query listens for this on window)
  await admin.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  // the dialog would open in the same render that brings the Archive button back
  await admin.locator(".head-actions button:has-text('Archive')").waitFor();
  check.ok(
    (await admin.locator("dialog[open]").count()) === 0,
    "after a restore elsewhere the page refreshes without reopening the Archive dialog",
  );

  // Change manager left open while another admin restores: it closes, and doesn't come back on
  // the next archive (where it would take focus from Restore)
  await api.post(`/projects/${project.id}/archive`);
  await admin.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await admin.click(".head-actions button:has-text('Change manager')");
  await dialog.waitFor();
  await api.post(`/projects/${project.id}/restore`);
  await admin.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await admin.locator(".head-actions button:has-text('Archive')").waitFor();
  await admin.click(".head-actions button:has-text('Archive')");
  await dialog.waitFor();
  await dialog.locator("button:has-text('Archive project')").click();
  await banner.waitFor();
  await admin
    .waitForFunction(() => document.activeElement?.textContent?.trim() === "Restore", null, { timeout: 5000 })
    .catch(() => null);
  check.ok(
    (await admin.locator("dialog[open]:has-text('Change manager')").count()) === 0 &&
      (await focused(admin)).text === "Restore",
    "a Change manager dialog closed by a restore elsewhere doesn't reopen on the next archive; focus is on Restore",
  );

  await api.delete(`/projects/${project.id}`);
  for (const person of admins) await api.patch(`/users/${person.id}`, { is_active: false });
  await employee.close();
  await admin.close();
}
