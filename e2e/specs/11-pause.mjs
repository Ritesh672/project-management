// T25: pause, resume, complete and reopen from the project page, and what a project on hold looks
// like to everyone. Uses a project of its own: a seeded project is never left paused or completed,
// since later specs and the screenshots use them. The browser runs on the real clock, so a resume
// here moves nothing; the day counting itself is proven by backend/tests/api/test_pause.py, and the
// notices for a move are checked by passing the server's real answer on with other numbers.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, newProject, signIn, smallTargets, stamp, teamDays } from "../lib.mjs";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "Thu 24 Dec", as the app writes a day. */
const dayLabel = (iso) => {
  const d = new Date(`${iso}T00:00:00Z`);
  return `${WEEKDAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
};
/** Wait (up to 5 s) for keyboard focus to land on the control whose text is `text`. */
const focusLandsOn = (page, text) =>
  page
    .waitForFunction((t) => document.activeElement?.textContent?.trim() === t, text, { timeout: 5000 })
    .then(() => true)
    .catch(() => false);
const fitsWidth = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const headerButtons = async (page) =>
  (await page.locator(".head-actions :is(a.button, button.button)").allInnerTexts()).map((t) => t.trim());

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);
  const day = await teamDays(api);
  const s = stamp();
  const name = `Hold ${s}`;
  const project = await newProject(api, name);
  const add = (title, extra) =>
    api.post(`/projects/${project.id}/tasks`, { title: `${title} ${s}`, assignee_id: asha.id, ...extra });
  const late = await add("Late", { due_date: day(-2) });
  await add("Soon", { due_date: day(1) });
  await add("Someday", { due_date: null });
  await add("Done", { status: "completed" });
  const page = `${BASE}/projects/${project.id}`;
  const banner = admin.locator(".banner-hold");
  const notice = admin.locator(".banner-done[role=status]");

  // an ongoing project: Plan with AI, Pause, Complete, Edit, Delete
  await admin.goto(page);
  await admin.waitForSelector("h1");
  check.ok(
    JSON.stringify(await headerButtons(admin)) ===
      JSON.stringify(["Plan with AI", "Pause", "Complete", "Edit", "Archive", "Delete"]),
    "an ongoing project offers Plan with AI, Pause, Complete, Edit, Archive and Delete",
  );

  // Pause asks first, and says an open AI plan will be discarded (the plan list is stood in for
  // here: making a real plan needs the model)
  await admin.route(`**/api/projects/${project.id}/plans`, (route) =>
    route.fulfill({
      json: [
        {
          id: 999999,
          project_id: project.id,
          status: "ready",
          source: "scope",
          steps: null,
          team_ids: null,
          meeting_date: null,
          parts_done: 1,
          parts_total: 1,
          model: null,
          error: null,
          error_message: null,
          has_text: false,
          draft: null,
          created_at: new Date().toISOString(),
          started_at: null,
          finished_at: null,
        },
      ],
    }),
  );
  await admin.reload();
  await admin.waitForSelector(".plan-banner");
  await admin.click(".head-actions button:has-text('Pause')");
  const dialog = admin.locator("dialog[open]");
  await dialog.waitFor();
  const pauseText = await dialog.innerText();
  check.ok(
    pauseText.includes(`Pause "${name}"?`) &&
      pauseText.includes("Employees can't change its tasks") &&
      pauseText.includes("The AI plan waiting for review is discarded."),
    "Pause opens a dialog that says what pausing does, and that the open AI plan is discarded",
  );
  await admin.unroute(`**/api/projects/${project.id}/plans`);
  await dialog.locator("button:has-text('Pause project')").click();
  await banner.waitFor();
  await dialog.waitFor({ state: "detached" }); // its own buttons sit among the header's until it closes
  check.ok(
    (await banner.innerText()).startsWith(`Paused since ${dayLabel(day(0))}. Employees can't change its tasks`) &&
      (await admin.locator(".project-summary .health-badge").innerText()).trim() === "Paused" &&
      (await admin.locator(".meta-list li").allInnerTexts()).some((t) => t.trim() === "Paused") &&
      !(await admin.locator(".meta-list").innerText()).includes("late"),
    "once paused, a banner says since when and what it means, health reads Paused, and nothing says late",
  );
  check.ok(
    JSON.stringify(await headerButtons(admin)) ===
      JSON.stringify(["Resume", "Complete", "Edit", "Archive", "Delete"]) &&
      (await focusLandsOn(admin, "Resume")),
    "a paused project offers Resume, Complete, Edit, Archive and Delete (no Plan with AI); focus is on Resume",
  );
  const lateRow = admin.locator(`tr:has-text('Late ${s}')`);
  await lateRow.waitFor();
  check.ok(
    (await lateRow.locator(".due-late").count()) === 0 &&
      (await admin.locator(`tr:has-text('Soon ${s}') .due-soon`).count()) === 0,
    "on a paused project's task list, a past due date isn't late and a near one isn't due soon",
  );
  await admin.goto(`${page}?view=overview`);
  await admin.waitForSelector("text=On hold: dates move when it resumes.");
  check.ok(true, "the overview of a paused project says its dates move when it resumes, in place of Due soon");
  await admin.screenshot({ path: `${SHOTS}project-paused.png`, fullPage: true });

  // phones: the banner and the four buttons fit
  await admin.setViewportSize({ width: 390, height: 800 });
  await admin.waitForTimeout(200);
  check.ok(
    (await fitsWidth(admin)) && (await smallTargets(admin)).length === 0,
    "at 390 px a paused project's page fits the screen and every control is a full touch target",
  );
  await admin.screenshot({ path: `${SHOTS}project-paused-phone.png`, fullPage: true });
  await admin.setViewportSize({ width: 1280, height: 900 });

  // a paused project's progress bar is neutral, even one that was off track when it paused
  const behind = await newProject(api, `Behind ${s}`, { deadline: day(-1) }); // past its deadline, work open
  await api.post(`/projects/${behind.id}/tasks`, { title: `Overrun ${s}`, assignee_id: asha.id });
  await api.post(`/projects/${behind.id}/pause`);
  await admin.goto(`${BASE}/projects/${behind.id}`);
  const fill = admin.locator(".project-summary .pace-fill");
  await fill.waitFor({ state: "attached" }); // nothing done yet: an empty fill, 0 px wide
  check.ok(
    (await api.get(`/projects/${behind.id}`)).health === "off_track" &&
      (await fill.getAttribute("class")).includes("pace-on-hold") &&
      (await admin.locator(".project-summary .health-badge").innerText()).trim() === "Paused",
    "a paused project's progress bar is neutral grey, even when it was off track",
  );

  // Projects and Home show Paused, never late; Home lists paused projects after the rest
  await admin.goto(`${BASE}/projects`);
  const listRow = admin.locator(`tr:has-text('${name}')`).first();
  await listRow.waitFor();
  check.ok(
    (await listRow.locator(".health-badge").first().innerText()).trim() === "Paused" &&
      (await listRow.locator(".deadline .hint").innerText()).trim() === "Paused",
    "the Projects list shows a paused project as Paused, in health and by its deadline",
  );
  await admin.goto(`${BASE}/home`);
  await admin.waitForSelector("section:has(#home-projects) .health-badge");
  const rows = (await admin.locator("section:has(#home-projects) tbody tr").allInnerTexts()).map((row) => ({
    ours: row.includes(name),
    paused: /\bPaused\b/.test(row),
  }));
  const firstPaused = rows.findIndex((r) => r.paused);
  check.ok(
    rows.some((r) => r.ours && r.paused) &&
      rows.slice(firstPaused).every((r) => r.paused) &&
      (
        await admin.locator(`section:has(#home-projects) tr:has-text('Behind ${s}') .pace-fill`).getAttribute("class")
      ).includes("pace-on-hold"),
    "Home shows the project as Paused, after every ongoing project",
  );

  // the employee: tasks frozen, under On hold, nothing late
  const employee = await signIn(browser, EMPLOYEE);
  await employee.waitForSelector(".attention-strip");
  const onHold = employee.locator(".work-section:has(h2:text-matches('^On hold'))");
  await onHold.waitFor();
  const closedAtFirst = (await onHold.getAttribute("open")) === null;
  await onHold.locator("summary").click();
  const frozenRow = onHold.locator(`.work-row:has-text('Late ${s}')`);
  await frozenRow.waitFor();
  check.ok(
    closedAtFirst &&
      (await frozenRow.locator(".frozen-note").innerText()).trim() === "Paused" &&
      (await frozenRow.locator(".status-toggle").count()) === 0 &&
      (await frozenRow.locator("button:has-text('Flag blocked')").count()) === 0 &&
      (await frozenRow.locator(".due-late").count()) === 0 &&
      (await employee.locator(`.work-section:has(h2:text-matches('^Overdue')) :text('Late ${s}')`).count()) === 0,
    "My work puts a paused project's tasks under On hold (closed at first), labelled Paused, with no status menu, flag or lateness",
  );
  await employee.setViewportSize({ width: 390, height: 800 });
  await employee.waitForTimeout(200);
  check.ok(await fitsWidth(employee), "at 390 px My work's On hold group fits the screen");
  await employee.screenshot({ path: `${SHOTS}my-work-on-hold-phone.png`, fullPage: true });
  await employee.setViewportSize({ width: 1280, height: 900 });

  await employee.goto(`${page}?view=board`);
  const card = employee.locator(`.task-card:has-text('Late ${s}')`);
  await card.waitFor();
  check.ok(
    (await card.locator(".frozen-note").innerText()).trim() === "Paused" &&
      (await card.locator(".move-toggle").count()) === 0 &&
      (await employee.locator(".banner-hold").count()) === 1,
    "on the board an employee's card of a paused project has no Move, and says Paused; the banner shows",
  );
  await card.locator(".card-title").click();
  const details = employee.locator("dialog[open]");
  await details.waitFor();
  check.ok(
    (await details.locator("button:has-text('Flag blocked')").count()) === 0 &&
      (await details.innerText()).includes(
        "This project is paused, so its tasks can't change until an admin resumes it.",
      ),
    "task details of a paused project offer no Flag blocked, and say why",
  );
  await details.locator("button:has-text('Close')").click();
  const refused = await apiOf(employee).raw("PATCH", `/tasks/${late.id}`, { status: "in_progress" });
  check.ok(refused.status() === 409, "the server refuses the employee's change too (409)");

  // Resume acts at once and says what moved. On the real clock nothing did.
  await admin.goto(page);
  await admin.click(".head-actions button:has-text('Resume')");
  await notice.waitFor();
  check.ok(
    (await notice.innerText()).trim() === "Resumed. No working days were lost while it was paused." &&
      (await banner.count()) === 0 &&
      (await headerButtons(admin)).includes("Pause") &&
      (await focusLandsOn(admin, "Pause")),
    "Resume acts at once; paused and resumed the same day, the notice says no working days were lost",
  );
  // the notices for a move, from the server's real answer with other numbers
  const resumeSaying = (days, tasks) => async (route) => {
    const response = await route.fetch();
    const json = { ...(await response.json()), moved_working_days: days, moved_tasks: tasks };
    await route.fulfill({ response, json });
  };
  for (const [days, tasks, words] of [
    [3, 4, "Resumed. 4 due dates and the deadline moved 3 working days later."],
    [1, 0, "Resumed. The deadline moved 1 working day later."],
  ]) {
    await api.post(`/projects/${project.id}/pause`);
    await admin.reload();
    await banner.waitFor();
    await admin.route(`**/api/projects/${project.id}/resume`, resumeSaying(days, tasks));
    await admin.click(".head-actions button:has-text('Resume')");
    await notice.waitFor();
    check.ok((await notice.innerText()).trim() === words, `a resume that moved dates says so: "${words}"`);
    await admin.unroute(`**/api/projects/${project.id}/resume`);
  }

  // another admin got there first: the refusal shows on the page, which then shows the project as it is
  await api.post(`/projects/${project.id}/pause`);
  await admin.reload();
  await banner.waitFor();
  await api.post(`/projects/${project.id}/resume`); // behind this page's back
  await admin.click(".head-actions button:has-text('Resume')");
  const refusal = admin.locator(".banner-error[role=alert]");
  await refusal.waitFor();
  await admin.locator(".head-actions button:has-text('Pause')").waitFor();
  check.ok(
    (await refusal.innerText()).includes("This project isn't paused.") &&
      (await banner.count()) === 0 &&
      (await notice.count()) === 0,
    "a Resume another admin beat says why on the page, and the page then shows the project as it is",
  );

  // Complete asks first and names the open tasks; then frozen until reopened
  await admin.click(".head-actions button:has-text('Complete')");
  await dialog.waitFor();
  check.ok(
    (await dialog.innerText()).includes("3 tasks are still open.") &&
      !(await dialog.innerText()).includes("isn't paused") && // the earlier refusal isn't shown in it
      (await admin
        .locator(".banner-error")
        .waitFor({ state: "detached", timeout: 2000 })
        .then(() => true)
        .catch(() => false)), // the earlier refusal goes from the page too
    "Complete opens a dialog that names how many tasks are still open",
  );
  await dialog.locator("button:has-text('Complete project')").click();
  await banner.waitFor();
  await dialog.waitFor({ state: "detached" });
  check.ok(
    (await banner.innerText()).startsWith("Completed. Its tasks are frozen for employees") &&
      (await admin.locator(".project-summary .health-badge").innerText()).trim() === "Completed" &&
      (await notice.count()) === 0 &&
      JSON.stringify(await headerButtons(admin)) === JSON.stringify(["Reopen", "Edit", "Archive", "Delete"]) &&
      (await focusLandsOn(admin, "Reopen")),
    "a completed project says so, reads Completed, and offers Reopen, Edit, Archive and Delete; focus is on Reopen",
  );
  await employee.goto(`${BASE}/my-work`);
  await onHold.waitFor();
  await onHold.locator("summary").click();
  check.ok(
    (await onHold.locator(`.work-row:has-text('Late ${s}') .frozen-note`).innerText()).trim() === "Project completed",
    "an employee's task of a completed project is under On hold, labelled Project completed",
  );
  await admin.click(".head-actions button:has-text('Reopen')");
  await notice.waitFor();
  check.ok(
    (await notice.innerText()).trim() === "Reopened." && (await banner.count()) === 0,
    "Reopen acts at once and says Reopened.",
  );
  await api.delete(`/projects/${behind.id}`); // nothing paused is left for the screenshots
  await employee.close();
  await admin.close();
}
