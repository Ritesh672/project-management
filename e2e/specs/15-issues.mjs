// T40: issues. Ravi raises one from the Issues tab, Meera assigns it to Asha, whose bell opens it;
// she resolves it, Ravi closes and reopens it, and the timeline tells it all. Also: raising from a
// task, who sees which controls, comments and mentions, filters in the URL, paging, a change that
// came too late, and paused, completed and archived projects. Uses projects of its own.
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
} from "../lib.mjs";

const RAVI = "ravi@example.com";
const fitsWidth = (page) => // clientWidth leaves out a scrollbar, which innerWidth would count as room
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
const appears = (locator, timeout = 5000, state = "visible") =>
  locator
    .waitFor({ timeout, state })
    .then(() => true)
    .catch(() => false);
const goes = (locator, timeout = 5000) =>
  locator
    .waitFor({ state: "detached", timeout })
    .then(() => true)
    .catch(() => false);
const field = (scope, label) => scope.locator(`label:has-text('${label}') :is(input, select, textarea)`).first();
const optionsOf = (select) =>
  select.locator("option").evaluateAll((options) => options.map((option) => option.textContent.trim()));
// the form over a task is inside the task's dialog, so its own title is what tells that it closed
const raisingTitle = (page) => page.locator("dialog[open] h2:text-is('Raise an issue')");
const moves = (page) => page.locator("[aria-label='Change status'] button").allInnerTexts();
const pill = (page, words) => page.locator(`.issue-status .status-pill:has-text('${words}')`);
const lines = (page) =>
  page
    .locator(".timeline li p")
    .evaluateAll((rows) => rows.map((row) => row.textContent.replace(row.querySelector("time").textContent, "")));

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const me = await api.get("/auth/me");
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const ravi = people.find((p) => p.email === RAVI);
  const s = stamp();
  const project = await newProject(api, `Issues ${s}`);
  const ashaTask = await api.post(`/projects/${project.id}/tasks`, { title: `Login form ${s}`, assignee_id: asha.id });
  const raviTask = await api.post(`/projects/${project.id}/tasks`, { title: `Email copy ${s}`, assignee_id: ravi.id });
  const tab = `${BASE}/projects/${project.id}?view=issues`;

  const assignee = await signIn(browser, EMPLOYEE);
  const reporter = await signIn(browser, RAVI);
  const ashaApi = apiOf(assignee);
  const raviApi = apiOf(reporter);

  // ---------- raise, from the Issues tab, by keyboard ----------
  await reporter.goto(`${BASE}/projects/${project.id}?status=in_progress`);
  await reporter.click("[role=tab]:has-text('Issues')");
  await reporter.waitForSelector("text=No issues yet.");
  check.ok(reporter.url() === tab, "the Issues tab is in the URL, and starts without the tasks' filters");
  await reporter.focus("button:has-text('Raise issue')");
  await reporter.keyboard.press("Enter");
  const form = reporter.locator("dialog[open]");
  await form.locator("h2:has-text('Raise an issue')").waitFor();
  check.ok((await focused(reporter)).tag === "INPUT", "Raise issue opens a form with the cursor in the title");
  check.ok(
    (await form.locator("label:has-text('Assignee')").count()) === 0 &&
      (await field(form, "Severity").count()) === 1 &&
      (await field(form, "Severity").inputValue()) === "medium",
    "an employee picks the severity and sees no assignee field",
  );
  const own = form.locator(`option:has-text('${raviTask.title}')`);
  await own.waitFor({ state: "attached" });
  check.ok(
    !(await optionsOf(field(form, "Linked task"))).includes(ashaTask.title) &&
      (await form.innerText()).includes("For a colleague's, open it and raise the issue there."),
    "the linked task list holds the tasks an employee can list, and says how to link a colleague's",
  );
  await reporter.keyboard.type("   ");
  await reporter.keyboard.press("Enter");
  check.ok(await appears(form.locator(".field-error")), "a blank title is refused next to the field");
  const title = `Login fails on Safari ${s}`;
  await field(form, "Title").fill(title);
  await field(form, "Description").fill("Open the page on Safari 17.\n<b>Sign in</b> does nothing.");
  await field(form, "Severity").selectOption("high");
  await field(form, "Linked task").selectOption({ label: raviTask.title });
  await form.locator("button:has-text('Raise issue')").click();
  await reporter.waitForURL(/\/issues\/\d+$/);
  await reporter.waitForSelector(`h1:has-text('${title}')`);
  const link = reporter.url();
  const id = Number(link.split("/").pop());
  const text = await reporter.locator(".issue-panel").innerText();
  check.ok(
    text.includes("Open") &&
      text.includes("High") &&
      text.includes("Unassigned") &&
      text.includes(raviTask.title) &&
      text.includes("<b>Sign in</b>"),
    "raising it opens its page: open, High, unassigned, with its task and its description as plain text",
  );
  check.ok(
    (await moves(reporter)).join() === "Start work,Resolve,Close issue" &&
      (await reporter.locator(".head-actions button:has-text('Edit')").count()) === 1,
    "its reporter gets a button for each next status, and Edit",
  );
  await reporter.click(".head-actions button:has-text('Edit')");
  await form.waitFor();
  check.ok(
    (await form.locator("label:has-text('Severity'), label:has-text('Assignee')").count()) === 0 &&
      (await field(form, "Title").inputValue()) === title,
    "the reporter edits the title, description and task, not the severity or the assignee",
  );
  await field(form, "Description").fill("Open the page on Safari 17. Sign in does nothing.");
  await form.locator("button:has-text('Save')").click();
  await goes(form);
  check.ok((await focused(reporter)).text === "Edit", "saving closes the form and focus returns to Edit");

  // ---------- assign: the admin, from their bell ----------
  await admin.goto(`${BASE}/notifications`);
  await admin.locator(`.notice:has-text('raised a High issue'):has-text('${title}')`).click();
  await admin.waitForSelector(`h1:has-text('${title}')`);
  check.ok(admin.url() === link, "the manager's notification of a raised issue opens it");
  await admin.click(".head-actions button:has-text('Edit')");
  const editing = admin.locator("dialog[open]");
  await editing.locator(`option:has-text('${asha.name}')`).waitFor({ state: "attached" });
  check.ok(
    (await optionsOf(field(editing, "Assignee"))).join() === ["Unassigned", asha.name, ravi.name].join(),
    "an admin assigns it to a member of the project, and the manager isn't offered",
  );
  await field(editing, "Assignee").selectOption({ label: asha.name });
  await field(editing, "Severity").selectOption("critical");
  await editing.locator("button:has-text('Save')").click();
  await goes(editing);
  check.ok(
    (await appears(admin.locator(`.issue-facts:has-text('${asha.name}')`))) &&
      (await admin.locator(".severity-urgent:has-text('Critical')").count()) === 1,
    "the page shows the new assignee and the Critical badge at once",
  );

  // someone who can't take it any more, picked before the list knew
  const spare = await newProject(api, `Spare ${s}`);
  const only = await api.post(`/projects/${spare.id}/tasks`, { title: `Only one ${s}`, assignee_id: ravi.id });
  const doubt = await api.post(`/projects/${spare.id}/issues`, { title: `Who takes this ${s}` });
  await admin.goto(`${BASE}/issues/${doubt.id}`);
  await admin.click(".head-actions button:has-text('Edit')");
  await editing.locator(`option:has-text('${ravi.name}')`).waitFor({ state: "attached" });
  await field(editing, "Assignee").selectOption({ label: ravi.name });
  await api.delete(`/tasks/${only.id}`);
  await editing.locator("button:has-text('Save')").click();
  check.ok(
    await appears(editing.locator(`.field-error:has-text("${ravi.name} can't take this issue.")`)),
    "someone who no longer has a task there is refused by name, next to the field",
  );
  await admin.keyboard.press("Escape");
  await api.delete(`/projects/${spare.id}`);

  // ---------- the assignee's bell opens it; resolve ----------
  await assignee.reload();
  await assignee.waitForSelector(".bell-count");
  await assignee.click(".bell > button");
  await assignee.locator(`.bell-panel a:has-text('assigned you the issue "${title}"')`).click();
  await assignee.waitForSelector(`h1:has-text('${title}')`);
  check.ok(assignee.url() === link, "the assignee's bell opens the issue");
  check.ok(
    (await assignee.locator(".head-actions button").count()) === 0 && (await moves(assignee)).length === 3,
    "the assignee can move it but not edit it",
  );
  await assignee.focus("[aria-label='Change status'] button:has-text('Start work')");
  await assignee.keyboard.press("Enter");
  await pill(assignee, "In progress").waitFor();
  check.ok(
    (await moves(assignee)).join() === "Back to open,Resolve,Close issue" &&
      (await focused(assignee)).text.includes("In progress"),
    "Start work moves it to In progress; focus stays on the status and the buttons follow",
  );
  await assignee.click("[aria-label='Change status'] button:has-text('Resolve')");
  await pill(assignee, "Resolved").waitFor();
  check.ok(
    (await moves(assignee)).join() === "Close issue,Reopen" &&
      (await assignee.locator(".issue-facts dt:has-text('Resolved')").count()) === 1 &&
      (await assignee.locator(".severity-urgent").count()) === 0,
    "a resolved issue says when, offers Close and Reopen, and its severity is no longer red",
  );

  // ---------- a change that comes too late ----------
  await reporter.goto(link);
  await pill(reporter, "Resolved").waitFor();
  await ashaApi.post(`/issues/${id}/status`, { status: "closed" });
  await reporter.click("[aria-label='Change status'] button:has-text('Close issue')");
  check.ok(
    (await appears(reporter.locator(".banner-hold:has-text('a moment ago')"))) &&
      (await appears(pill(reporter, "Closed"))) &&
      (await reporter.locator("[role=alert]").count()) === 0,
    "closing one a colleague just closed says so calmly and shows it as it stands",
  );

  // ---------- reopen, close, and the whole story ----------
  await reporter.click("[aria-label='Change status'] button:has-text('Reopen')");
  await pill(reporter, "Open").waitFor();
  check.ok(
    (await reporter.locator(".banner-hold").count()) === 0 &&
      (await reporter.locator(".issue-facts dt:has-text('Closed')").count()) === 0,
    "Reopen brings it back to open and clears the notice and the dates",
  );
  await reporter.click("[aria-label='Change status'] button:has-text('Close issue')");
  await pill(reporter, "Closed").waitFor();
  await reporter.locator(".timeline li:has-text('from Open to Closed')").waitFor();
  const story = await lines(reporter);
  const expected = [
    `${ravi.name} moved it from Open to Closed`,
    `${ravi.name} reopened it`,
    `${asha.name} moved it from Resolved to Closed`,
    `${asha.name} moved it from In progress to Resolved`,
    `${asha.name} moved it from Open to In progress`,
    `${me.name} assigned it to ${asha.name}`,
    `${me.name} changed the severity from High to Critical`,
    `${ravi.name} edited the title or description`,
    `${ravi.name} raised it`,
  ];
  check.ok(
    JSON.stringify(story) === JSON.stringify(expected),
    `the timeline tells it all in words, newest first (${story.length} of ${expected.length} lines)`,
  );
  await reporter.screenshot({ path: `${SHOTS}issue-timeline.png` });

  // ---------- comments and mentions, on a closed issue too ----------
  const box = reporter.locator(".comments textarea");
  await box.focus();
  await reporter.keyboard.type("Is it fixed, @ash");
  await reporter.locator("[role=option]").first().waitFor();
  await reporter.keyboard.press("Enter");
  await reporter.keyboard.type("please?");
  await reporter.click("button:has-text('Add comment')");
  await reporter.locator(".comment-list li").waitFor();
  check.ok(
    (await reporter.locator(".comment-body").innerText()) === `Is it fixed, @${asha.name} please?` &&
      (await appears(reporter.locator(`.timeline li:has-text('${ravi.name} commented')`))),
    "a comment with a picked name is added, and the timeline notes it",
  );
  await box.fill("Never mind");
  await reporter.click("button:has-text('Add comment')");
  await reporter.locator(".comment-list li:has-text('Never mind')").waitFor();
  reporter.once("dialog", (d) => d.accept());
  await reporter.locator(".comment-list li:has-text('Never mind') .comment-delete").click();
  check.ok(
    (await goes(reporter.locator(".comment-list li:has-text('Never mind')"))) &&
      (await appears(reporter.locator(".comments [role=status]:text-is('Comment deleted.')"), 5000, "attached")) &&
      (await reporter.locator(".comment-list li").count()) === 1 &&
      (await focused(reporter)).text.startsWith("Comments"),
    "deleting your own comment asks, says so, leaves the other one and moves focus to the heading",
  );
  await assignee.goto(`${BASE}/notifications`);
  await assignee.locator(`.notice:has-text('mentioned you on the issue "${title}"')`).click();
  await assignee.waitForSelector(".comment-list li");
  check.ok(
    assignee.url() === link && (await assignee.locator(".comment-delete").count()) === 0,
    "a mention in an issue's comment opens the issue, where only your own comments have Delete",
  );

  // a kind of notification this page doesn't know yet
  await assignee.route("**/api/notifications?*", async (route) => {
    const response = await route.fetch();
    const page = await response.json();
    page.items.forEach((item) => (item.kind = "something_new"));
    await route.fulfill({ response, json: page });
  });
  await assignee.goto(`${BASE}/notifications`);
  check.ok(
    (await appears(assignee.locator(`.notice:has-text('${title}')`).first())) &&
      (await assignee.locator(".notice > svg").count()) === (await assignee.locator(".notice").count()),
    "a notification of an unknown kind still shows, with a neutral icon",
  );
  await assignee.unroute("**/api/notifications?*");

  // ---------- an employee who may not change it ----------
  const hers = await api.post(`/projects/${project.id}/issues`, {
    title: `Certificate expires ${s}`,
    severity: "low",
    assignee_id: asha.id,
  });
  await reporter.goto(`${BASE}/issues/${hers.id}`);
  await pill(reporter, "Open").waitFor();
  check.ok(
    (await reporter.locator("[aria-label='Change status'], .head-actions button").count()) === 0 &&
      (await reporter.locator(".issue-panel").innerText()).includes(
        `Only ${me.name}, ${asha.name} or an admin can change this issue.`,
      ) &&
      (await reporter.locator(".comments textarea").count()) === 1,
    "a member who neither raised nor has it sees no controls, who can change it, and may comment",
  );

  // ---------- raise from a task ----------
  await assignee.goto(`${BASE}/projects/${project.id}?task=${raviTask.id}`);
  const panel = assignee.locator("dialog[open]");
  await panel.locator(`h2:has-text('${raviTask.title}')`).waitFor();
  await panel.locator(".comments textarea").fill("Half a thought");
  await panel.locator("button:has-text('Raise issue')").click();
  const raising = assignee.locator("dialog[open]:has(h2:text-is('Raise an issue'))").last();
  await raising.locator("h2:text-is('Raise an issue')").waitFor();
  check.ok(
    (await raising.locator(".issue-about").innerText()).includes(raviTask.title) &&
      (await raising.locator("label:has-text('Linked task')").count()) === 0,
    "Raise issue on a colleague's task names that task, already linked",
  );
  const reached = new Set();
  for (let i = 0; i < 24; i += 1) {
    await assignee.keyboard.press(i < 16 ? "Tab" : "Shift+Tab");
    reached.add(
      await assignee.evaluate(() => {
        const el = document.activeElement;
        if (el === document.body) return "the browser's own controls";
        const upper = [...document.querySelectorAll("dialog[open]")].pop();
        return upper.contains(el) ? el.textContent.trim() || el.tagName : "OUTSIDE";
      }),
    );
  }
  check.ok(
    !reached.has("OUTSIDE") && reached.has("Cancel") && reached.has("Raise issue") && reached.has("TEXTAREA"),
    "Tab and Shift+Tab go round that form and never reach the task under it",
  );
  let asked = false;
  const onQuestion = (question) => {
    asked = true;
    void question.dismiss();
  };
  assignee.on("dialog", onQuestion);
  await assignee.keyboard.press("Escape");
  const closed = await goes(raisingTitle(assignee));
  check.ok(
    closed &&
      !asked &&
      (await assignee.locator("dialog[open]").count()) === 1 &&
      (await focused(assignee)).text === "Raise issue" &&
      (await panel.locator(".comments textarea").inputValue()) === "Half a thought",
    "Escape closes only that form; the task, a comment half typed and focus stay",
  );
  await panel.locator("button:has-text('Raise issue')").click();
  await field(raising, "Title").fill(`Wrong sender name ${s}`);
  await raising.locator("form button:has-text('Raise issue')").click();
  await panel.locator(".banner-done:has-text('Issue raised.')").waitFor();
  const [newTab] = await Promise.all([
    assignee.context().waitForEvent("page"),
    panel.locator("a:has-text('Open the issue')").click({ modifiers: ["ControlOrMeta"] }),
  ]).catch(() => []);
  assignee.off("dialog", onQuestion);
  check.ok(
    !asked && !!newTab && (await panel.locator(".comments textarea").inputValue()) === "Half a thought",
    "Ctrl+click opens the issue in a new tab without asking about the comment, which stays",
  );
  await newTab?.close();
  assignee.once("dialog", (d) => d.accept()); // leave the half-typed comment
  await panel.locator("a:has-text('Open the issue')").click();
  await assignee.waitForSelector(`h1:has-text('Wrong sender name ${s}')`);
  check.ok(
    (await assignee.locator(`.issue-facts a:has-text('${raviTask.title}')`).count()) === 1,
    "raised, the task says so and links to the issue, which is linked to the task",
  );
  await assignee.click(`.issue-facts a:has-text('${raviTask.title}')`);
  check.ok(await appears(panel.locator(`h2:has-text('${raviTask.title}')`)), "the linked task opens from the issue");
  await assignee.keyboard.press("Escape");

  await admin.goto(`${BASE}/projects/${project.id}?task=${ashaTask.id}`);
  await field(editing, "Title").fill(`Login form, renamed ${s}`);
  await editing.locator("button:has-text('Raise issue')").click();
  const adminRaising = admin.locator("dialog[open]:has(h2:text-is('Raise an issue'))").last();
  await adminRaising.locator("label:has-text('Assignee')").waitFor();
  await admin.keyboard.press("Escape");
  check.ok(
    (await goes(raisingTitle(admin))) &&
      (await admin.locator("dialog[open]").count()) === 1 &&
      (await field(editing, "Title").inputValue()) === `Login form, renamed ${s}`,
    "an admin gets an assignee field there, and unsaved edits to the task survive",
  );
  await admin.keyboard.press("Escape");

  // ---------- filters in the URL ----------
  await admin.goto(tab);
  await admin.waitForSelector(`a:has-text('${title}')`);
  const rows = () => admin.locator("tbody .row-title").allInnerTexts();
  check.ok(
    (await rows()).join() === [`Wrong sender name ${s}`, hers.title, title].join(),
    "the tab lists every issue of the project, newest first",
  );
  await admin.click("[aria-label='Status'] button:has-text('Open')");
  await admin.click("[aria-label='Severity'] button:has-text('Low')");
  await admin.locator("#content select[aria-label='Assignee']").selectOption({ label: asha.name });
  await goes(admin.locator(`a:has-text('${title}')`));
  await goes(admin.locator(`a:has-text('Wrong sender name ${s}')`));
  const query = new URL(admin.url()).searchParams;
  check.ok(
    query.get("view") === "issues" &&
      query.get("status") === "open" &&
      query.get("severity") === "low" &&
      query.get("assignee_id") === String(asha.id) &&
      (await rows()).join() === hers.title,
    "status, severity and assignee filter the list together, and are in the URL",
  );
  await admin.reload();
  await admin.waitForSelector(`a:has-text('${hers.title}')`);
  check.ok(
    (await rows()).join() === hers.title &&
      (await admin.locator("[aria-label='Severity'] button[aria-pressed=true]").innerText()) === "Low",
    "a reload keeps the filters",
  );
  await admin.click("a:has-text('Certificate expires')");
  await admin.waitForSelector(".issue-panel");
  await admin.goBack();
  await admin.waitForSelector(`a:has-text('${hers.title}')`);
  check.ok(admin.url().includes("severity=low"), "Back from an issue returns to the filtered list");
  await admin.locator("#content select[aria-label='Assignee']").selectOption("none");
  await admin.waitForSelector("text=No issues match these filters.");
  await admin.click("button:has-text('Clear filters')");
  await admin.waitForSelector(`a:has-text('${title}')`);
  check.ok(admin.url() === tab, "nothing matching says so, and Clear filters shows every issue again");
  await admin.goto(`${tab}&unassigned=true&assignee_id=${asha.id}&status=nonsense&page=9`);
  await admin.waitForSelector(`a:has-text('Wrong sender name ${s}')`);
  check.ok((await rows()).length === 1, "a hand-edited link never fails: what makes no sense is dropped");
  await admin.goto(`${BASE}/projects/${project.id}?view=issues&status=open`);
  await admin.click("[role=tab]:has-text('Tasks')");
  await admin.waitForSelector(`text=${raviTask.title}`);
  check.ok(!admin.url().includes("status"), "going back to Tasks leaves the issues' filters behind");
  await admin.goto(`${tab}&status=in_progress&unassigned=true`);
  await admin.click(".stat-button:has-text('Overdue')");
  await admin.waitForSelector("[role=tab][aria-selected=true]:has-text('Tasks')");
  check.ok(admin.url().endsWith("?overdue=true"), "the Overdue count goes from Issues to the overdue tasks, all of them");

  // ---------- long text, paging, phones ----------
  const long = `The export ${"keeps failing for the largest customers ".repeat(4)}${"x".repeat(18)}`;
  const wide = await api.post(`/projects/${project.id}/issues`, {
    title: long.slice(0, 200),
    description: "y".repeat(400),
    task_id: raviTask.id,
    assignee_id: ravi.id,
  });
  for (let i = 1; i <= 24; i += 1) await api.post(`/projects/${project.id}/issues`, { title: `Issue ${i} ${s}` });
  await admin.goto(tab);
  await admin.waitForSelector("text=Showing 1–25 of 28");
  await admin.click(".pager button:has-text('Next')");
  await admin.waitForSelector("text=Showing 26–28 of 28");
  check.ok(new URL(admin.url()).searchParams.get("page") === "2", "issues are paged, 25 at a time, in the URL");
  await assignee.setViewportSize({ width: 390, height: 800 });
  await assignee.goto(`${tab}&page=2`);
  await assignee.waitForSelector(`a:has-text('${title}')`);
  const small = await smallTargets(assignee);
  check.ok((await fitsWidth(assignee)) && small.length === 0, `at 390 px the tab fits (${small.join("; ") || "ok"})`);
  await assignee.goto(`${BASE}/issues/${wide.id}`);
  await assignee.waitForSelector(".timeline li");
  const tiny = await smallTargets(assignee);
  check.ok(
    (await fitsWidth(assignee)) && tiny.length === 0,
    `at 390 px an issue with very long text fits (${tiny.join("; ") || "ok"})`,
  );
  await assignee.goto(`${BASE}/projects/${project.id}?task=${ashaTask.id}`);
  await panel.waitFor();
  const sideways = await panel.evaluate((el) => {
    const body = el.querySelector(".modal-body");
    return body.scrollWidth - body.clientWidth;
  });
  check.ok(sideways <= 0, "at 390 px a task's panel with Raise issue doesn't scroll sideways");
  await assignee.setViewportSize({ width: 1280, height: 900 });

  // the tasks' last page is emptied, then the issues are paged: `?page=` is theirs on their tab
  const paged = await newProject(api, `Paged ${s}`);
  for (let i = 1; i <= 51; i += 1) await api.post(`/projects/${paged.id}/tasks`, { title: `Task ${i} ${s}` });
  for (let i = 1; i <= 27; i += 1) await api.post(`/projects/${paged.id}/issues`, { title: `Paged ${i} ${s}` });
  await admin.goto(`${BASE}/projects/${paged.id}?page=2`);
  await admin.waitForSelector("text=Showing 51–51 of 51");
  await admin.click("tbody .row-title");
  admin.once("dialog", (d) => d.accept());
  await editing.locator("button:has-text('Delete')").click();
  await admin.waitForSelector("text=Showing 1–50 of 50");
  await admin.click("[role=tab]:has-text('Issues')");
  await admin.waitForSelector("text=Showing 1–25 of 27");
  await admin.click(".pager button:has-text('Next')");
  check.ok(
    (await appears(admin.locator("text=Showing 26–27 of 27"))) &&
      admin.url() === `${BASE}/projects/${paged.id}?view=issues&page=2`,
    "the issues' next page opens even after the tasks' last page was emptied",
  );

  const late = (await api.get(`/projects/${paged.id}/issues`)).items[0];
  await admin.goto(`${BASE}/issues/${late.id}`);
  await pill(admin, "Open").waitFor();
  await api.post(`/issues/${late.id}/status`, { status: "closed" });
  await admin.click("[aria-label='Change status'] button:has-text('Close issue')");
  await admin.locator(".banner-hold").waitFor();
  const announced = [];
  for (const severity of ["high", "low"]) {
    await admin.click(".head-actions button:has-text('Edit')");
    await editing.waitFor();
    announced.push(await admin.locator("#content > section > [role=status].sr-only").textContent());
    await field(editing, "Severity").selectOption(severity);
    await editing.locator("button:has-text('Save')").click();
    await goes(editing);
    announced.push(await admin.locator("#content > section > [role=status].sr-only").textContent());
  }
  check.ok(
    (await admin.locator(".banner-hold").count()) === 0,
    "once an edit is saved, the note that an earlier change wasn't made is gone",
  );
  check.ok(
    announced.join("|") === "|Issue saved.||Issue saved.",
    `each save is announced, the second as well (${announced.join("|")})`,
  );
  await admin.route(`**/api/issues/${late.id}/activity?*`, (route) =>
    route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Issue not found", details: null } } }),
  );
  await admin.reload();
  check.ok(
    (await appears(admin.locator(".activity:has-text(\"This issue isn't available any more.\")"))) &&
      (await admin.locator(".activity button:has-text('Try again')").count()) === 0,
    "an activity list that's gone says so and offers no Try again",
  );
  await admin.unroute(`**/api/issues/${late.id}/activity?*`);
  await api.delete(`/projects/${paged.id}`);

  // many changes: the history comes a page at a time
  for (let i = 0; i < 22; i += 1)
    await raviApi.post(`/issues/${wide.id}/status`, { status: i % 2 ? "open" : "in_progress" });
  await reporter.goto(`${BASE}/issues/${wide.id}`);
  await reporter.locator("button:has-text('Show older activity')").click();
  await reporter.locator(".timeline li:has-text('raised it')").waitFor();
  check.ok(
    (await reporter.locator(".timeline li").count()) === 23 &&
      (await reporter.evaluate(() => document.activeElement?.tagName)) === "LI",
    "Show older activity brings the rest, and focus goes to the first of them",
  );

  // ---------- where nobody, or only an admin, may change anything ----------
  const readOnly = async (who, words) => {
    await who.goto(tab);
    await who.waitForSelector("tbody .row-title");
    const list =
      (await who.locator(".section-head button:has-text('Raise issue')").count()) === 0 &&
      (await who.locator(".issue-note").innerText()).includes(words);
    await who.goto(link);
    await who.waitForSelector(".issue-panel");
    await who.waitForSelector(".comment-list li");
    return (
      list &&
      (await who.locator("[aria-label='Change status'], .head-actions button, .comments textarea").count()) === 0 &&
      (await who.locator(".issue-panel").innerText()).includes(words)
    );
  };
  await reporter.goto(tab);
  await reporter.click(".section-head button:has-text('Raise issue')");
  await field(form, "Title").fill(`Too late ${s}`);
  await api.post(`/projects/${project.id}/pause`);
  await form.locator("form button:has-text('Raise issue')").click();
  check.ok(
    (await appears(form.locator(".banner-hold:has-text('What you typed is still here.')"))) &&
      (await field(form, "Title").inputValue()) === `Too late ${s}`,
    "raising one just as the project is paused says why and keeps what was typed",
  );
  check.ok(
    await readOnly(reporter, "This project is paused, so only admins can raise or change issues until it resumes."),
    "in a paused project the reporter reads everything and changes nothing, with the reason",
  );
  await reporter.goto(`${BASE}/projects/${project.id}?task=${raviTask.id}`);
  await reporter.locator("dialog[open]").waitFor();
  check.ok(
    (await reporter.locator("dialog[open] button:has-text('Raise issue')").count()) === 0,
    "nor does a task there offer Raise issue",
  );
  await admin.goto(link);
  await admin.waitForSelector(".issue-panel");
  check.ok((await moves(admin)).join() === "Reopen", "an admin can still change it");
  await api.post(`/projects/${project.id}/resume`);
  await api.post(`/projects/${project.id}/complete`);
  check.ok(
    await readOnly(reporter, "This project is completed, so only admins can raise or change issues."),
    "the same in a completed project",
  );
  await api.post(`/projects/${project.id}/reopen`);

  // archived while the reporter has it open: a refusal leads to the calm "not available" page
  await reporter.goto(link);
  await reporter.waitForSelector("[aria-label='Change status'] button");
  await api.post(`/projects/${project.id}/archive`);
  await reporter.click("[aria-label='Change status'] button:has-text('Reopen')");
  check.ok(
    (await appears(reporter.locator("text=That issue isn't available"))) &&
      (await reporter.locator("[role=alert]").count()) === 0 &&
      (await reporter.locator("#content a:has-text('Back to projects')").count()) === 1,
    "an issue whose project was archived is gone for an employee: said calmly, with a way on",
  );
  check.ok(
    await readOnly(admin, "This project is archived, so its issues are read-only until it's restored."),
    "in an archived project an admin reads everything and changes nothing, with the reason",
  );
  await admin.goto(`${BASE}/issues/2147483647`);
  const unknown = await appears(admin.locator("text=That issue isn't available"));
  await admin.goto(`${BASE}/issues/abc`);
  check.ok(
    unknown && (await appears(admin.locator("text=That issue isn't available"))),
    "a wrong link says the same instead of failing",
  );
  await api.delete(`/projects/${project.id}`);

  for (const page of [assignee, reporter, admin]) await page.context().close();
}
