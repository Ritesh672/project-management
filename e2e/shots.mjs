// Screenshots of the main screens, as an admin and as an employee, at laptop and phone widths:
// Home, projects, a project's overview, table and board, Plan with AI (form and review), all
// tasks, the task form, people, archiving a project, the bell, the Notifications page, a task with its
// comments and files, an image's preview, a project's issues, an issue and its form, and the employee's My work. The tester runs `seed-sample` first, so the charts have history.
// The frontend agent, the reviewer and the tester look at these against the UI checklist
// (.claude/skills/taskflow-ui/review-checklist.md). scripts/tester.py runs this after the checks.
//
//   BASE_URL=http://localhost:5174 node shots.mjs      # writes .factory/screenshots/<sha>/
//   DOCS=1 BASE_URL=... node shots.mjs                 # also copies the README's set to docs/screenshots/
//
// For the README's set, start from fresh demo data (seed-demo and seed-sample on an empty
// database): the sample dates are relative to today, so regenerate the set in the same commit as
// any README text that describes it.
import { execSync } from "node:child_process";
import { copyFileSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

import { ADMIN, BASE, EMPLOYEE, PASSWORD, apiOf, png } from "./lib.mjs";

const ROOT = fileURLToPath(new URL("../", import.meta.url));
const sha = process.env.SHOTS_SHA ?? execSync("git rev-parse --short HEAD", { cwd: ROOT }).toString().trim();
const OUT = process.env.SHOTS_DIR ?? `${ROOT}.factory/screenshots/${sha}/`;
const SIZES = {
  desktop: { width: 1280, height: 800 },
  laptop: { width: 1024, height: 768 },
  phone: { width: 390, height: 800 },
};

/** The screenshots the README shows: [taken as, saved as in docs/screenshots/]. */
const DOCS_SET = [
  ["admin-home-desktop", "home"],
  ["admin-projects-desktop", "projects"],
  ["admin-overview-desktop", "project-overview"],
  ["admin-project-desktop", "project-tasks"],
  ["admin-board-desktop", "project-board"],
  ["admin-tasks-desktop", "all-tasks-overdue"],
  ["admin-plan-meeting-desktop", "plan-from-a-meeting"],
  ["admin-plan-review-desktop", "plan-review"],
  ["admin-people-desktop", "people"],
  ["employee-my-work-desktop", "my-work"],
  ["employee-my-work-phone", "my-work-phone"],
  ["admin-home-phone", "home-phone"],
];

/** A date `days` from today as YYYY-MM-DD. */
const day = (days) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);

/** A believable project to look at: tasks in every state, some late, two people. */
async function showcase(api) {
  const existing = (await api.get("/projects?q=Website%20relaunch")).items[0];
  if (existing?.stats.total_tasks > 0) return withMyWork(api, existing);
  if (existing) await api.delete(`/projects/${existing.id}`); // a half-made one from a crashed run
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const ravi = people.find((p) => p.email === "ravi@example.com");
  const project = await api.post("/projects", {
    name: "Website relaunch",
    description: "New marketing site and sign-up flow, live before the February campaign.",
    start_date: day(-40),
    deadline: day(24),
  });
  const tasks = [
    ["Build the login API", asha, "high", "in_progress", -2, 8],
    ["Fix password reset email", asha, "medium", "todo", -1, 3],
    ["Design the landing page", ravi, "high", "review", 3, 12],
    ["Write sign-up copy", ravi, "low", "completed", -10, 4],
    ["Set up analytics events", null, "medium", "todo", 9, 5],
    ["Accessibility pass on the new pages", asha, "medium", "todo", 14, 6],
    ["Load test the sign-up flow", null, "low", "todo", 20, 4],
    ["Migrate the blog", ravi, "medium", "completed", -6, 10],
  ];
  for (const [title, person, priority, status, due, hours] of tasks) {
    await api.post(`/projects/${project.id}/tasks`, {
      title,
      assignee_id: person?.id ?? null,
      priority,
      status,
      due_date: day(due),
      estimate_hours: hours,
    });
  }
  return withMyWork(api, project);
}

/** Asha's other project and a blocked task, so My work has something in every group. */
async function withMyWork(api, project) {
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);
  const mobile =
    (await api.get("/projects?q=Mobile%20app%20beta")).items[0] ??
    (await api.post("/projects", { name: "Mobile app beta", start_date: day(-5), deadline: day(60) }));
  if (mobile.stats?.total_tasks) return project;
  const mobileTasks = [
    ["Review the beta build", "high", "todo", 0, 3],
    ["Fix the crash on sign-in", "medium", "in_progress", 4, 5],
    ["Set up crash reports", "low", "completed", -1, 2],
  ];
  for (const [title, priority, status, due, hours] of mobileTasks) {
    await api.post(`/projects/${mobile.id}/tasks`, {
      title,
      assignee_id: asha.id,
      priority,
      status,
      due_date: day(due),
      estimate_hours: hours,
    });
  }
  const reset = (await api.get(`/projects/${project.id}/tasks?q=password%20reset`)).items[0];
  await api.patch(`/tasks/${reset.id}`, { blocked_reason: "Waiting for the email provider's API keys" });
  return project;
}

/**
 * A project to archive for the archive screens, made fresh and deleted after, so it never shows
 * in the other screenshots. Its long name shows how the banner and the list wrap.
 */
async function toArchive(api) {
  const name = "Office move to the new Pune building, with the network cut-over and the desk plan";
  for (const archived of [false, true]) {
    const left = (await api.get(`/projects?archived=${archived}&q=${encodeURIComponent(name)}`)).items[0];
    if (left) await api.delete(`/projects/${left.id}`); // from a crashed run
  }
  const project = await api.post("/projects", { name, start_date: day(-20), deadline: day(30) });
  // Ravi's, so Asha's bell doesn't fill with tasks of a project that is deleted right after
  const ravi = (await api.get("/users")).items.find((p) => p.email === "ravi@example.com");
  for (const [title, status] of [
    ["Book the movers", "completed"],
    ["Order the network switches", "in_progress"],
    ["Draw the desk plan", "todo"],
  ]) {
    await api.post(`/projects/${project.id}/tasks`, { title, status, assignee_id: ravi.id, due_date: day(7) });
  }
  return project;
}

/**
 * A discussion on Ravi's landing page task, by all three people, so the bell, the Notifications page
 * and the task panel have something to show, long text included. Returns the task.
 */
async function discuss(browser, api, project) {
  const task = (await api.get(`/projects/${project.id}/tasks?q=Design%20the%20landing%20page`)).items[0];
  if ((await api.get(`/tasks/${task.id}/comments`)).total > 0) return task;
  const say = {};
  const pages = [];
  for (const [name, email] of [
    ["asha", EMPLOYEE],
    ["ravi", "ravi@example.com"],
  ]) {
    const page = await session(browser, email, "desktop");
    pages.push(page);
    say[name] = (body) => apiOf(page).post(`/tasks/${task.id}/comments`, { body });
  }
  say.meera = (body) => api.post(`/tasks/${task.id}/comments`, { body });
  for (let i = 1; i <= 8; i += 1) await say.ravi(`Draft ${i} is in the shared folder.`);
  await say.asha("The sign-up form needs two more fields: company and team size. @Ravi Kumar can the hero make room?");
  await say.ravi(
    "Yes, if we drop the second paragraph. The reference is " +
      "https://example.com/design/landing-page/hero-with-form-and-a-very-long-address-that-has-no-break-in-it-anywhere\n\n" +
      "@Meera Rao is that all right with you? @Asha Rao I'll send the new sizes tonight.",
  );
  await say.meera("Fine by me. @Asha Rao please check the copy with @Ravi Kumar before Friday.");
  const [asha, spare] = [
    (await api.get("/users")).items.find((p) => p.email === EMPLOYEE),
    await api.post("/projects", { name: "Quarterly report", start_date: day(-3), deadline: day(20) }),
  ];
  const title = "Collect the figures from finance, support and sales, and check them against last quarter's report";
  await api.post(`/projects/${spare.id}/tasks`, { title, assignee_id: asha.id });
  await api.delete(`/projects/${spare.id}`); // its notification stays, with nothing left to open
  for (const page of pages) await page.context().close();
  return task;
}

/** Files on the discussed task and on the project itself, one with a name that has to wrap. */
async function papers(browser, api, project, task) {
  const existing = await api.get(`/projects/${project.id}/attachments`);
  if (existing.some((file) => file.filename === "Site map.png")) return; // added last, so all are there
  const page = await session(browser, "ravi@example.com", "desktop");
  const image = (name) => ({ name, mimeType: "image/png", buffer: png(1200, 750) });
  const pdf = (name) => ({ name, mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n".padEnd(90_000)) });
  for (const [where, file] of [
    [`/tasks/${task.id}`, pdf("Landing page brief.pdf")],
    [`/tasks/${task.id}`, image("Landing_page_with_the_form_beside_the_hero_and_the_new_sizes_for_phones_and_tablets_v4.png")],
    [`/tasks/${task.id}`, image("Landing page.png")],
    [`/projects/${project.id}`, pdf("Campaign plan.pdf")],
    [`/projects/${project.id}`, image("Site map.png")],
  ]) {
    const response = await page.request.post(`${BASE}/api${where}/attachments`, { multipart: { file } });
    if (!response.ok()) throw new Error(`${file.name}: ${response.status()}`);
  }
  await page.context().close();
}

/**
 * Issues in every status and severity on the project, one of them (returned) with a history and a
 * discussion, and one with a title as long as they get.
 */
async function troubles(browser, api, project) {
  const title = "Sign-up form loses what was typed when the session expires";
  const existing = (await api.get(`/projects/${project.id}/issues`)).items.find((issue) => issue.title === title);
  if (existing) return existing;
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const ravi = people.find((p) => p.email === "ravi@example.com");
  const tasks = (await api.get(`/projects/${project.id}/tasks`)).items;
  const raise = (who, body) => who.post(`/projects/${project.id}/issues`, body);
  const move = (who, issue, status) => who.post(`/issues/${issue.id}/status`, { status });

  const old = await raise(api, { title: "Logo is blurred on high-density screens", severity: "low" });
  await move(api, old, "closed");
  const fixed = await raise(api, { title: "Contact page returns an error", severity: "critical", assignee_id: ravi.id });
  await move(api, fixed, "resolved");
  await raise(api, {
    title:
      "The analytics script slows the first page down so much on older phones that visitors leave before the " +
      "hero image has loaded, which support has now heard from four different customers",
    severity: "high",
  });
  const page = await session(browser, "ravi@example.com", "desktop");
  const raviApi = apiOf(page);
  const issue = await raise(raviApi, {
    title,
    description:
      "Leave the form open for half an hour, then press Create account. The page goes back to sign-in and " +
      "everything typed is gone.\n\nSeen on Chrome and Safari. Two customers reported it this week.",
    severity: "high",
    task_id: tasks.find((task) => task.title === "Build the login API").id,
  });
  await api.patch(`/issues/${issue.id}`, { severity: "critical", assignee_id: asha.id });
  await move(raviApi, issue, "in_progress");
  await raviApi.post(`/issues/${issue.id}/comments`, { body: "@Asha Rao the logs from Tuesday show it too." });
  await api.post(`/issues/${issue.id}/comments`, { body: "Let's fix this before the campaign goes out." });
  await page.context().close();
  return issue;
}

/** Reduced motion turns transitions off, so a drawer is never caught halfway open. */
const contextFor = (browser, size) => browser.newContext({ viewport: SIZES[size], reducedMotion: "reduce" });

async function session(browser, email, size) {
  const context = await contextFor(browser, size);
  const page = await context.newPage();
  await page.goto(`${BASE}/login`);
  await page.fill("input[type=email]", email);
  await page.fill("input[type=password]", PASSWORD);
  await page.click("button:has-text('Sign in')");
  await page.waitForSelector("#content h1"); // Projects for admins, My work for employees
  return page;
}

/**
 * The whole page, taken with the window as tall as the page rather than as a full-page capture:
 * then the sidebar (100vh) reaches the bottom and sticky bars sit where they would, instead of
 * being frozen at the first screen's height.
 */
async function shoot(page, name) {
  await page.waitForLoadState("networkidle");
  const size = page.viewportSize();
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  if (height > size.height) {
    await page.setViewportSize({ width: size.width, height });
    await page.waitForTimeout(100); // let the layout settle at the new height
  }
  await page.screenshot({ path: `${OUT}${name}.png` });
  if (height > size.height) await page.setViewportSize(size);
  console.log(`${OUT}${name}.png`);
}

/** A dialog longer than the window, all of it: the window grows until the dialog stops scrolling. */
async function shootDialog(page, name) {
  const size = page.viewportSize();
  const extra = await page.evaluate(() => {
    const body = document.querySelector("dialog[open] .modal-body");
    return body.scrollHeight - body.clientHeight;
  });
  if (extra > 0) await page.setViewportSize({ width: size.width, height: size.height + extra });
  await shoot(page, name);
  await page.setViewportSize(size);
}

mkdirSync(OUT, { recursive: true });
// Default (hidden) scrollbars here: a full-page capture with a scrollbar crops the right edge.
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, args: ["--no-sandbox"] });
try {
  const setup = await session(browser, ADMIN, "desktop");
  const project = await showcase(apiOf(setup));
  const discussed = await discuss(browser, apiOf(setup), project);
  await papers(browser, apiOf(setup), project, discussed);
  const issue = await troubles(browser, apiOf(setup), project);
  await setup.context().close();

  // the narrow laptop: one shot of the collapsed sidebar
  const laptop = await session(browser, ADMIN, "laptop");
  await laptop.goto(`${BASE}/projects/${project.id}`);
  await laptop.waitForSelector("text=Build the login API");
  await shoot(laptop, "admin-project-laptop");
  await laptop.context().close();

  for (const size of ["desktop", "phone"]) {
    const anonymous = await (await contextFor(browser, size)).newPage();
    await anonymous.goto(`${BASE}/login`);
    await shoot(anonymous, `login-${size}`);
    await anonymous.context().close();

    const admin = await session(browser, ADMIN, size);
    await admin.waitForSelector(".attention-strip");
    await shoot(admin, `admin-home-${size}`);
    await admin.goto(`${BASE}/projects`);
    await admin.waitForSelector("table");
    await shoot(admin, `admin-projects-${size}`);
    await admin.goto(`${BASE}/projects/${project.id}?view=overview`);
    await admin.waitForSelector(".bar-list");
    await admin.waitForSelector(".file-list");
    await shoot(admin, `admin-overview-${size}`);
    await admin.goto(`${BASE}/tasks?overdue=true`);
    await admin.waitForSelector("table");
    await shoot(admin, `admin-tasks-${size}`);
    await admin.goto(`${BASE}/projects/${project.id}`);
    await admin.waitForSelector("text=Build the login API");
    await shoot(admin, `admin-project-${size}`);
    await admin.goto(`${BASE}/projects/${project.id}?view=board`);
    await admin.waitForSelector(".task-card");
    await shoot(admin, `admin-board-${size}`);
    await admin.press("[aria-label='Drag \"Fix password reset email\"']", "Space");
    await admin.keyboard.press("ArrowRight"); // carried with the keyboard, over the next column
    await admin.waitForSelector("section[aria-labelledby=column-in_progress] .card-held-keyboard");
    await shoot(admin, `admin-board-carrying-${size}`);
    await admin.keyboard.press("Escape");
    await admin.goto(`${BASE}/projects/${project.id}?view=board&priority=low&q=no-such-task`);
    await admin.waitForSelector(".board-note");
    await shoot(admin, `admin-board-no-matches-${size}`);
    await admin.goto(`${BASE}/projects/${project.id}/plan`);
    await admin.waitForSelector("text=From a scope");
    await shoot(admin, `admin-plan-form-${size}`);
    await admin.click("[role=tab]:has-text('From a meeting')");
    await admin.waitForSelector("button:has-text('Find the tasks')");
    await shoot(admin, `admin-plan-meeting-${size}`);
    // seed-sample leaves a plan waiting for review on Mobile app beta
    const mobile = (await apiOf(admin).get("/projects?q=Mobile%20app%20beta")).items[0];
    const waiting =
      mobile && (await apiOf(admin).get(`/projects/${mobile.id}/plans`)).some((p) => p.status === "ready");
    if (waiting) {
      await admin.goto(`${BASE}/projects/${mobile.id}/plan`);
      await admin.waitForSelector(".plan-review");
      await shoot(admin, `admin-plan-review-${size}`);
    }
    await admin.goto(`${BASE}/projects/${project.id}`);
    await admin.waitForSelector("text=Build the login API");
    await admin.click("button:has-text('Add task')");
    await admin.waitForSelector("dialog[open]");
    await shoot(admin, `admin-task-form-${size}`);
    await admin.keyboard.press("Escape");
    await admin.goto(`${BASE}/people`);
    await admin.waitForSelector("table");
    await shoot(admin, `admin-people-${size}`);
    // archive: the empty Archived list, the confirmation, an archived project and its Change
    // manager, the list with it
    const archivedList = "**/api/projects?*archived=true*"; // seed-sample archives one, so answer with none
    await admin.route(archivedList, (route) => route.fulfill({ json: { items: [], total: 0, limit: 50, offset: 0 } }));
    await admin.goto(`${BASE}/projects?archived=true`);
    await admin.waitForSelector("text=No archived projects.");
    await shoot(admin, `admin-projects-archived-empty-${size}`);
    await admin.unroute(archivedList);
    const moving = await toArchive(apiOf(admin));
    await admin.goto(`${BASE}/projects/${moving.id}`);
    await admin.waitForSelector("text=Draw the desk plan");
    await admin.click(".head-actions button:has-text('Archive')");
    await admin.waitForSelector("dialog[open]");
    await shoot(admin, `admin-archive-dialog-${size}`);
    await admin.click("dialog[open] button:has-text('Archive project')");
    await admin.waitForSelector(".banner-archived");
    await shoot(admin, `admin-project-archived-${size}`);
    await admin.click(".head-actions button:has-text('Change manager')");
    await admin.waitForSelector("dialog[open] option:has-text('(you)')", { state: "attached" }); // admins loaded
    await shoot(admin, `admin-archived-manager-${size}`);
    await admin.keyboard.press("Escape");
    // one of its tasks, whose comments say why there is no box
    await admin.click(".row-title:has-text('Draw the desk plan')");
    await admin.waitForSelector("dialog[open] .comments");
    await shoot(admin, `admin-task-archived-${size}`);
    await admin.keyboard.press("Escape");
    await admin.goto(`${BASE}/projects?archived=true`);
    await admin.waitForSelector("table");
    await shoot(admin, `admin-projects-archived-${size}`);
    await apiOf(admin).delete(`/projects/${moving.id}`);
    // the task form with its comments beside it
    await admin.goto(`${BASE}/projects/${project.id}?task=${discussed.id}`);
    await admin.waitForSelector("dialog[open] .comment-list");
    await admin.waitForSelector("dialog[open] .file-list");
    await shootDialog(admin, `admin-task-comments-${size}`);
    await admin.click("[aria-label='Preview Landing page.png']");
    await admin.waitForSelector(".preview:not(:has([role=status]))");
    await shoot(admin, `admin-file-preview-${size}`);
    await admin.keyboard.press("Escape");
    await admin.keyboard.press("Escape");
    // the Issues tab, one issue, and the form to edit it
    await admin.goto(`${BASE}/projects/${project.id}?view=issues`);
    await admin.waitForSelector("tbody .row-title");
    await shoot(admin, `admin-issues-${size}`);
    await admin.goto(`${BASE}/issues/${issue.id}`);
    await admin.waitForSelector(".timeline li");
    await shoot(admin, `admin-issue-${size}`);
    await admin.click(".head-actions button:has-text('Edit')");
    await admin.waitForSelector("dialog[open] option:has-text('Ravi Kumar')", { state: "attached" });
    await shootDialog(admin, `admin-issue-form-${size}`);
    await admin.keyboard.press("Escape");
    if (size === "phone") {
      await admin.click("button[aria-label='Open navigation']");
      await shoot(admin, "admin-navigation-phone");
    }
    await admin.context().close();

    const employee = await session(browser, EMPLOYEE, size);
    await employee.waitForSelector(".attention-strip");
    await shoot(employee, `employee-my-work-${size}`);
    // the bell over My work, then the page behind it
    await employee.click(".bell > button");
    await employee.waitForSelector(".bell-panel .notice");
    await shoot(employee, `employee-bell-${size}`);
    await employee.keyboard.press("Escape");
    await employee.goto(`${BASE}/notifications`);
    await employee.waitForSelector(".notice");
    await shoot(employee, `employee-notifications-${size}`);
    // an issue they have (moves, no Edit), and raising one from a task
    await employee.goto(`${BASE}/issues/${issue.id}`);
    await employee.waitForSelector(".timeline li");
    await shoot(employee, `employee-issue-${size}`);
    await employee.goto(`${BASE}/projects/${project.id}?task=${discussed.id}`);
    await employee.click("dialog[open] button:has-text('Raise issue')");
    await employee.waitForSelector(".issue-about");
    await shoot(employee, `employee-raise-issue-${size}`);
    await employee.keyboard.press("Escape");
    // a colleague's task, read-only, with the mention list open
    await employee.goto(`${BASE}/projects/${project.id}?task=${discussed.id}`);
    await employee.waitForSelector("dialog[open] .comment-list");
    await employee.waitForSelector("dialog[open] .file-list");
    await shootDialog(employee, `employee-colleague-task-${size}`);
    await employee.focus("dialog[open] textarea");
    await employee.keyboard.type("Thanks, @");
    await employee.waitForSelector(".mention-list");
    await shootDialog(employee, `employee-mention-${size}`);
    employee.once("dialog", (d) => d.accept()); // leave the comment unsaid
    await employee.keyboard.press("Escape");
    await employee.goto(`${BASE}/my-work`);
    await employee.waitForSelector(".attention-strip");
    if (size === "desktop") {
      await employee.click(".work-row:has-text('Review the beta build') button:has-text('Flag blocked')");
      await employee.waitForSelector("dialog[open]");
      await shoot(employee, "employee-flag-blocked-desktop");
      await employee.keyboard.press("Escape");
    }
    await employee.goto(`${BASE}/projects/${project.id}`);
    await employee.waitForSelector("text=These numbers cover your tasks in this project.");
    await shoot(employee, `employee-project-${size}`);
    await employee.goto(`${BASE}/projects/${project.id}?view=board`);
    await employee.waitForSelector(".task-card");
    await shoot(employee, `employee-board-${size}`);
    await employee.context().close();
  }
} finally {
  await browser.close();
}

if (process.env.DOCS) {
  const docs = `${ROOT}docs/screenshots/`;
  mkdirSync(docs, { recursive: true });
  for (const [taken, saved] of DOCS_SET) {
    copyFileSync(`${OUT}${taken}.png`, `${docs}${saved}.png`);
    console.log(`${docs}${saved}.png`);
  }
}
