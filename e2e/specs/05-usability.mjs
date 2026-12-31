// Keyboard, small screens, bad links and failures: the problems the M0–M2 audit reproduced.
import { ADMIN, BASE, EMPLOYEE, apiOf, newProject, signIn, stamp } from "../lib.mjs";

/** True when the focused element is inside the open dialog. */
const focusInDialog = (page) => page.evaluate(() => !!document.activeElement?.closest("dialog[open]"));

/** True unless focus is on something behind the dialog (between the last field and the first,
 *  the browser may briefly focus its own toolbar, which leaves the page's <body> focused). */
const focusNotBehind = (page) =>
  page.evaluate(() => {
    const el = document.activeElement;
    return !el || el === document.body || !!el.closest("dialog[open]");
  });

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const me = people.find((p) => p.email === ADMIN);
  const project = await newProject(api, `Usability ${stamp()}`);
  const url = `${BASE}/projects/${project.id}`;
  const add = (title, extra) => api.post(`/projects/${project.id}/tasks`, { title, ...extra });
  await add("Write the onboarding guide", { assignee_id: asha.id, description: "Cover sign-in, projects and tasks." });
  await add("Review the onboarding guide", { assignee_id: asha.id });
  await add("Supercalifragilisticexpialidocious".repeat(4));

  // the task form keeps keyboard focus inside and gives it back on close
  await admin.goto(url);
  await admin.waitForSelector("text=Showing 1–3 of 3");
  await admin.click("button:has-text('Add task')");
  await admin.waitForSelector("dialog[open]");
  check.ok(await focusInDialog(admin), "opening a form moves focus into it");
  let stayed = true;
  for (let i = 0; i < 15; i++) {
    await admin.keyboard.press("Tab");
    stayed = stayed && (await focusNotBehind(admin));
  }
  check.ok(stayed, "Tab never reaches the page behind the open form");
  await admin.keyboard.press("Escape");
  await admin.waitForSelector("dialog[open]", { state: "detached" });
  const back = await admin.evaluate(() => document.activeElement?.textContent?.trim());
  check.ok(back === "Add task", "closing the form gives focus back to the button that opened it");

  // number fields can be cleared and take decimals
  await admin.click("button:has-text('Add task')");
  const estimate = admin.locator("dialog label:has-text('Estimate') input");
  await estimate.fill("");
  const cleared = await estimate.inputValue();
  await estimate.fill("1.5");
  check.ok(cleared === "" && (await estimate.inputValue()) === "1.5", "the estimate can be cleared and takes 1.5");
  await admin.keyboard.press("Escape");

  // a long unbroken title wraps instead of pushing the Status column off the page
  const wide = await admin.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  check.ok(!wide, "a long task title does not widen the page");

  // across projects, a project's name is never split mid-word, and the long title still fits
  const unbroken = await newProject(api, `Allocent${stamp()}`);
  await api.post(`/projects/${unbroken.id}/tasks`, { title: "Supercalifragilisticexpialidocious".repeat(4) });
  await admin.goto(`${BASE}/tasks?q=Supercalifragilistic`);
  const projectLink = admin.locator(`.table a:visible:has-text('${unbroken.name}')`);
  await projectLink.waitFor();
  const lines = await projectLink.evaluate((a) => a.getClientRects().length);
  const fits = await admin.evaluate(() => {
    const wrap = document.querySelector(".table-wrap");
    return wrap.scrollWidth <= wrap.clientWidth;
  });
  check.ok(lines === 1 && fits, `a project's name stays on one line and the table still fits (${lines} lines)`);
  await admin.goto(url);
  await admin.waitForSelector("text=Write the onboarding guide");

  // saving one status leaves the other rows usable
  await admin.route("**/api/tasks/*", async (route) => {
    if (route.request().method() === "PATCH") await new Promise((r) => setTimeout(r, 1500));
    await route.continue();
  });
  const saved = admin.waitForResponse((r) => r.request().method() === "PATCH" && r.url().includes("/api/tasks/"));
  // with the keyboard alone: an arrow key on the closed control changes nothing (a native select
  // saved on the first ArrowDown in Chrome); Enter opens the choices, Enter picks the first
  const control = "button[aria-label^='Status of Write the onboarding guide']";
  await admin.focus(control);
  await admin.keyboard.press("ArrowDown");
  await admin.waitForTimeout(300);
  const unchanged = (await admin.locator(control).innerText()).trim() === "Todo";
  await admin.keyboard.press("Enter");
  await admin.keyboard.press("Enter");
  // the save takes 1.5 s here: the pill reads the new status (optimistic) and keeps focus before then
  const kept = await admin
    .waitForFunction(() => document.activeElement?.getAttribute("aria-label")?.endsWith("In progress"), null, {
      timeout: 1000,
    })
    .then(() => admin.evaluate(() => document.activeElement?.getAttribute("aria-label")))
    .catch(() => admin.evaluate(() => document.activeElement?.getAttribute("aria-label")));
  check.ok(unchanged, "an arrow key on a closed status control doesn't change the status");
  check.ok(
    kept?.startsWith("Status of Write the onboarding guide") && kept.endsWith("In progress"),
    "the status control keeps keyboard focus while saving, and reads the new status",
  );
  // the save is still held: another row's status can be opened and changed meanwhile
  await admin.click("button[aria-label^='Status of Review the onboarding guide']");
  const otherOpen = await admin
    .locator("[aria-label='Change \"Review the onboarding guide\" to'] button")
    .first()
    .isVisible();
  check.ok(otherOpen, "while one status saves, another row's status can still be opened");
  await admin.keyboard.press("Escape");
  await saved;
  await admin.unroute("**/api/tasks/*");

  // an employee can open a task to read its description
  const employee = await signIn(browser, EMPLOYEE);
  await employee.goto(url);
  await employee.click("button:has-text('Write the onboarding guide')");
  await employee.waitForSelector("dialog[open]");
  const details = await employee.locator("dialog[open]").innerText();
  check.ok(
    details.includes("Cover sign-in, projects and tasks.") &&
      !(await employee.locator("dialog[open] input:not([type=file])").count()),
    "an employee can open a task and read its description, without edit fields",
  );
  await employee.keyboard.press("Escape");

  // bad project links end in a clear page with a way back
  await admin.goto(`${BASE}/projects/abc`);
  await admin.waitForSelector("text=Project not found");
  await admin.goto(`${BASE}/projects/99999999`);
  await admin.waitForSelector("text=Project not found");
  check.ok(
    (await admin.locator("a:has-text('Back to projects')").count()) === 1,
    "a missing project shows Not found with a link back",
  );

  // a hand-edited status in the URL is ignored instead of failing the list
  await admin.goto(`${url}?status=bogus`);
  await admin.waitForSelector("text=Showing 1–3 of 3");
  check.ok((await admin.locator("[role=alert]").count()) === 0, "an unknown ?status= value is ignored");

  // a rule across fields shows its own message, without Pydantic's prefix
  await admin.goto(`${BASE}/people`);
  await admin.click("button:has-text('Add person')");
  await admin.fill("dialog label:has-text('Name') input", "Spaces Only");
  await admin.fill("dialog label:has-text('Email') input", `spaces${stamp()}@example.com`);
  await admin.fill("dialog label:has-text('Job role') input", "   ");
  await admin.click("dialog button:has-text('Add and create invite')");
  await admin.waitForSelector("dialog [role=alert]");
  const alert = await admin.locator("dialog [role=alert]").innerText();
  check.ok(
    /Employees need a job role/.test(alert) && !alert.includes("Value error"),
    "a validation rule shows its own message",
  );
  check.ok(!alert.includes("ref "), "a user's own mistake doesn't show a support reference");
  await admin.keyboard.press("Escape");

  // renaming yourself updates the header at once
  const row = admin.locator("tr", { hasText: ADMIN });
  await row.locator("button:has-text('Edit')").click();
  await admin.fill("dialog label:has-text('Name') input", "Meera R. Rao");
  check.ok(
    await admin.locator("dialog label:has-text('Access') select").isDisabled(),
    "you can't change your own access",
  );
  await admin.click("dialog button:has-text('Save')");
  await admin.waitForSelector(".who:has-text('Meera R. Rao')");
  check.ok(true, "renaming yourself updates the header");
  await api.patch(`/users/${me.id}`, { name: me.name });

  // a short laptop screen: the form scrolls, and using its scrollbar doesn't close it
  await admin.setViewportSize({ width: 1280, height: 420 });
  await admin.goto(url);
  await admin.click("button:has-text('Add task')");
  await admin.fill("dialog label:has-text('Title') input", "Half-typed task");
  const rect = await admin.locator("dialog[open]").boundingBox();
  await admin.mouse.move(rect.x + rect.width - 4, rect.y + 60); // where the scrollbar is
  await admin.mouse.down();
  await admin.mouse.move(rect.x + rect.width - 4, rect.y + 160);
  await admin.mouse.up();
  const stillOpen = (await admin.locator("dialog[open]").count()) === 1;
  check.ok(
    stillOpen && (await admin.inputValue("dialog label:has-text('Title') input")) === "Half-typed task",
    "dragging the form's scrollbar keeps the form and what was typed",
  );
  await admin.mouse.click(5, 5); // the backdrop
  await admin.waitForSelector("dialog[open]", { state: "detached" });
  check.ok(stillOpen, "a click on the backdrop still closes the form");

  // small phones: the form's Save button can be reached and pages don't scroll sideways
  await admin.setViewportSize({ width: 390, height: 640 });
  await admin.goto(url);
  await admin.click("button:has-text('Add task')");
  const submit = admin.locator("dialog button:has-text('Add task')");
  await submit.scrollIntoViewIfNeeded();
  const box = await submit.boundingBox();
  check.ok(
    box && box.y >= 0 && box.y + box.height <= 640,
    "on a 390×640 phone the form's submit button can be reached",
  );
  await admin.keyboard.press("Escape");
  for (const path of ["/people", `/projects/${project.id}`, "/projects"]) {
    await admin.goto(`${BASE}${path}`);
    await admin.waitForSelector("table");
    const overflow = await admin.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    check.ok(overflow <= 0, `at 390px ${path} does not scroll sideways`);
  }
  await admin.setViewportSize({ width: 1280, height: 900 });

  // deleting a project doesn't ask for it again afterwards
  const missing = [];
  admin.on(
    "response",
    (r) =>
      new RegExp(`/api/projects/${project.id}(?:[/?]|$)`).test(r.url()) &&
      r.request().method() === "GET" &&
      r.status() === 404 &&
      missing.push(r.url()),
  );
  await admin.goto(url);
  await admin.waitForSelector("text=Showing 1–3 of 3");
  admin.once("dialog", (d) => d.accept());
  await admin.click(".head-actions button:has-text('Delete')");
  await admin.waitForSelector("h1:has-text('Projects')");
  await admin.waitForTimeout(500);
  check.ok(missing.length === 0, "deleting a project doesn't request it again (no 404)");

  // when the API is down, a signed-in user gets a retry, not the login page
  await admin.route("**/api/auth/me", (route) => route.fulfill({ status: 502, body: "Bad gateway" }));
  await admin.goto(`${BASE}/projects`);
  await admin.waitForSelector("button:has-text('Try again')");
  check.ok(!admin.url().includes("/login"), "an API outage offers Try again instead of the login page");
  await admin.unroute("**/api/auth/me");
  await admin.click("button:has-text('Try again')");
  await admin.waitForSelector("h1:has-text('Projects')");
  check.ok(true, "Try again recovers once the API is back");
}
