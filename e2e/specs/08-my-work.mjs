// T11: the employee's home. What needs them first, the blocked flag, and status in one click.
// Asha also holds tasks from other specs, so checks look for this spec's own tasks by name.
import {
  ADMIN,
  BASE,
  EMPLOYEE,
  SHOTS,
  apiOf,
  focused,
  newProject,
  signIn,
  smallTargets,
  stamp,
  teamDays,
} from "../lib.mjs";

/** Hold a response for 300 ms, to make one reload answer after the others. */
const slowly = async (route) => {
  await new Promise((resolve) => setTimeout(resolve, 300));
  await route.continue();
};
/** Whether the page's live region says `text` within 5 seconds. */
const said = (page, text) =>
  page
    .waitForSelector(`[role=status]:has-text('${text}')`, { timeout: 5000 })
    .then(() => true)
    .catch(() => false);
const section = (page, title) => page.locator(`.work-section:has(h2:text-matches("^${title}"))`);

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);
  const day = await teamDays(api);
  const s = stamp();
  const project = await newProject(api, `Home screen ${s}`);
  const add = (title, extra) =>
    api.post(`/projects/${project.id}/tasks`, { title: `${title} ${s}`, assignee_id: asha.id, ...extra });
  await add("Late", { due_date: day(-4), status: "review" });
  const today = await add("Today", { due_date: day(0) });
  const todayToo = await add("Today too", { due_date: day(0) }); // the next row, where focus should go
  const soon = await add("Soon", { due_date: day(3) });
  await add("Someday", { due_date: null });
  await add("Finished", { status: "completed" });

  // admins have no My work: their home is Home, and /my-work sends them there
  await admin.goto(`${BASE}/my-work`);
  await admin.waitForURL("**/home");
  check.ok(
    (await admin.locator(".sidebar-nav a:has-text('My work')").count()) === 0,
    "admins have no My work page or link",
  );

  // employees land on My work, marked in the sidebar
  const employee = await signIn(browser, EMPLOYEE);
  await employee.waitForSelector(".attention-strip");
  check.ok(
    employee.url().endsWith("/my-work") &&
      (await employee.locator(".sidebar-nav a.active:has-text('My work')").count()) === 1,
    "an employee lands on My work after signing in",
  );

  // every task is in the group its due date puts it in
  const inGroup = async (title, name) => (await section(employee, title).locator(`text=${name} ${s}`).count()) === 1;
  await employee.click("summary:has-text('Later')").catch(() => {}); // open when collapsed
  check.ok(await inGroup("Overdue", "Late"), "an overdue task is under Overdue");
  check.ok(await inGroup("Today", "Today"), "a task due today is under Today");
  check.ok(await inGroup("Next 7 days", "Soon"), "a task due in 3 days is under Next 7 days");
  check.ok(await inGroup("Later", "Someday"), "a task with no due date is under Later");
  const lateText = await section(employee, "Overdue").locator(`.work-row:has-text('Late ${s}')`).innerText();
  check.ok(lateText.includes("4 days late") && lateText.includes(project.name), "a row shows its project and lateness");
  check.ok(lateText.includes("Review"), "a task in review is still open work: late, and marked Review");

  // the strip's numbers match the API and each one narrows the page
  const counts = (await apiOf(employee).get("/me/summary")).counts;
  const overdueTile = employee.locator(".strip-item:has-text('Overdue')");
  check.ok(
    (await overdueTile.locator(".strip-value").innerText()) === String(counts.overdue),
    "the Overdue count matches the server's",
  );
  await overdueTile.click();
  await employee.waitForURL("**show=overdue**");
  const narrowed = await employee
    .waitForFunction(() => document.querySelectorAll(".work-section").length === 1, null, { timeout: 5000 })
    .then(() => true)
    .catch(() => false);
  check.ok(
    narrowed && (await overdueTile.getAttribute("aria-pressed")) === "true",
    "pressing Overdue shows only overdue tasks, in the URL",
  );
  await overdueTile.click();
  await employee.waitForSelector(".work-section >> nth=1");

  // flag a task as blocked with a reason; the flag shows wherever the task appears
  const row = () => employee.locator(`.work-row:has-text('Today ${s}')`);
  await row().locator("button:has-text('Flag blocked')").click();
  await employee.waitForSelector("dialog[open]");
  await employee.click("dialog button:has-text('Flag as blocked')");
  check.ok((await employee.locator("dialog[open]").count()) === 1, "a reason is required before flagging");
  await employee.fill("dialog textarea", "   ");
  await employee.click("dialog button:has-text('Flag as blocked')");
  check.ok(
    (await employee.locator("dialog[open]").count()) === 1 &&
      (await employee.textContent("dialog[open]")).includes("This can't be blank."),
    "spaces alone aren't a reason, and the form says so in plain words",
  );
  await employee.fill("dialog textarea", "Waiting for design sign-off");
  check.ok(
    !(await employee.textContent("dialog[open]")).includes("This can't be blank."),
    "typing a reason clears the message at once",
  );
  await employee.click("dialog button:has-text('Flag as blocked')");
  await row().locator(".blocked-pill").waitFor();
  const flagged = await api.get(`/tasks/${today.id}`);
  const focus = await employee.evaluate(() => document.activeElement?.textContent);
  check.ok(
    flagged.blocked_reason === "Waiting for design sign-off" && focus === "Unblock",
    "flagging saves the reason, shows the Blocked pill, and focus returns to the row's button (now Unblock)",
  );
  check.ok(
    (await row().innerText()).includes("Waiting for design sign-off"),
    "the reason is shown under the task on My work",
  );
  await admin.goto(`${BASE}/projects/${project.id}`);
  await admin.waitForSelector(`tr:has-text('Today ${s}') .blocked-pill`);
  check.ok(true, "the admin sees the Blocked pill on the task in the project");
  await admin.click(`button.row-title:has-text('Today ${s}')`);
  await admin.waitForSelector("dialog[open] .blocked-note");
  check.ok(
    (await admin.locator("dialog[open] .blocked-note").innerText()).includes("Waiting for design sign-off"),
    "the admin's task form shows the reason",
  );
  await admin.click("dialog[open] .blocked-note button:has-text('Unblock')");
  await admin.locator("dialog[open] .blocked-note").waitFor({ state: "detached" });
  check.ok(
    (await api.get(`/tasks/${today.id}`)).blocked_reason === null &&
      (await admin.evaluate(() => document.activeElement?.closest("label")?.textContent?.startsWith("Title"))),
    "the admin can unblock from the form, and focus moves to the title field",
  );
  await admin.keyboard.press("Escape");

  // the employee unblocks: focus stays on the button, whose words change back
  await employee.screenshot({ path: `${SHOTS}my-work-blocked.png`, fullPage: true });
  await api.patch(`/tasks/${today.id}`, { blocked_reason: "Waiting for design sign-off" });
  await employee.reload();
  await row().locator("button:has-text('Unblock')").click();
  await row().locator("button:has-text('Flag blocked')").waitFor();
  check.ok(
    (await api.get(`/tasks/${today.id}`)).blocked_reason === null && (await focused(employee)).text === "Flag blocked",
    "Unblock clears the flag and focus stays on the button",
  );

  // under "Blocked", unblocking takes the row off the list: focus moves to the next blocked row
  await api.patch(`/tasks/${today.id}`, { blocked_reason: "Waiting for design sign-off" });
  await api.patch(`/tasks/${todayToo.id}`, { blocked_reason: "Waiting for copy" });
  await employee.goto(`${BASE}/my-work?show=blocked`);
  // My work's own data comes back first here (the signed-in user's reload is held), so the row
  // leaves the page before the change finishes: the announcement must not depend on the row
  await employee.route("**/api/auth/me", slowly);
  await row().locator("button:has-text('Unblock')").click();
  await row().waitFor({ state: "detached" });
  const unblockSaid = await said(employee, "no longer blocked");
  await employee.unroute("**/api/auth/me", slowly);
  check.ok(
    unblockSaid && (await focused(employee)).text === `Today too ${s}`,
    "unblocking under the Blocked filter moves focus to the next blocked task and says so",
  );
  await api.patch(`/tasks/${todayToo.id}`, { blocked_reason: null });
  await employee.goto(`${BASE}/my-work`);
  await row().waitFor();

  // status by keyboard: an arrow key alone changes nothing; completing moves the task to Recently
  // done, focus goes to the next task, and it's said
  await row().locator("button[aria-label^='Status of']").focus();
  await employee.keyboard.press("ArrowDown");
  await employee.waitForTimeout(300);
  check.ok(
    (await api.get(`/tasks/${today.id}`)).status === "todo",
    "an arrow key on the status control changes nothing",
  );
  await employee.route("**/api/auth/me", slowly); // the same bad order as above
  await employee.keyboard.press("Enter");
  await employee.keyboard.press("ArrowDown"); // In progress, Review, then Completed
  await employee.keyboard.press("ArrowDown");
  await employee.keyboard.press("Enter");
  await section(employee, "Recently done").locator(`text=Today ${s}`).waitFor({ state: "attached" });
  const doneSaid = await said(employee, "Recently done");
  await employee.unroute("**/api/auth/me", slowly);
  const after = await focused(employee);
  check.ok(
    (await api.get(`/tasks/${today.id}`)).status === "completed" && doneSaid && after.text === `Today too ${s}`,
    `completing from My work moves it to Recently done, announces it and moves focus to the next task (${after.text.slice(0, 30)})`,
  );

  // the details dialog: flag from there, with focus where you'd expect at each step
  await employee.click(`.work-row button.row-title:has-text('Soon ${s}')`);
  await employee.click("dialog[open] button:has-text('Flag blocked')");
  await employee.click("dialog[open] button:has-text('Cancel')");
  check.ok((await focused(employee)).text === "Flag blocked", "cancelling the reason returns focus to Flag blocked");
  await employee.click("dialog[open] button:has-text('Flag blocked')");
  await employee.waitForSelector("dialog[open] textarea");
  check.ok(
    (await focused(employee)).tag === "TEXTAREA",
    "Flag blocked in a task's details puts focus in the reason box",
  );
  await employee.fill("dialog[open] textarea", "Need the staging login");
  await employee.click("dialog[open] button:has-text('Flag as blocked')");
  await employee.waitForSelector("dialog[open] .blocked-note");
  check.ok(
    (await api.get(`/tasks/${soon.id}`)).blocked_reason === "Need the staging login" &&
      (await focused(employee)).text === "Unblock" &&
      (await employee.locator("dialog[open]").innerText()).includes(project.name),
    "flagging from the details saves it, shows it, and returns focus to the button (now Unblock)",
  );
  await employee.keyboard.press("Escape");

  // phones: the strip becomes two by two and nothing scrolls sideways
  await employee.setViewportSize({ width: 390, height: 800 });
  await employee.waitForTimeout(200);
  const fits = await employee.evaluate(
    () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  );
  const columns = await employee.evaluate(
    () => getComputedStyle(document.querySelector(".attention-strip")).gridTemplateColumns.split(" ").length,
  );
  check.ok(fits && columns === 2, "on a phone My work fits the width, with the strip two by two");
  const small = await smallTargets(employee);
  check.ok(small.length === 0, `on a phone every control on My work is at least 40 px tall ${small.join(", ")}`);
  await employee.screenshot({ path: `${SHOTS}my-work-phone.png`, fullPage: true });
  await api.delete(`/projects/${project.id}`); // keep Asha's My work from growing run after run
  await employee.context().close();
  await admin.context().close();
}
