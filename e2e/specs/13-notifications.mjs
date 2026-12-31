// T34: the bell, the Notifications page and a task's comments. Asha is assigned a task and her
// badge shows it; Mark all read clears it; a mention brings Ravi to Asha's task, read-only; comments
// are deleted by their author or an admin; archived, paused and completed projects say why there is
// no box. Uses projects of its own; Asha's inbox also holds what other specs did.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, focused, newProject, signIn, smallTargets, stamp } from "../lib.mjs";

const RAVI = "ravi@example.com";
const fitsWidth = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const bellName = (page) => page.locator(".bell > button").getAttribute("aria-label");
/** As on coming back to the tab (TanStack Query listens for this on window). */
const comeBack = (page) => page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
const appears = (locator, timeout = 5000) =>
  locator
    .waitFor({ timeout })
    .then(() => true)
    .catch(() => false);

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const me = await api.get("/auth/me");
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const ravi = people.find((p) => p.email === RAVI);
  const s = stamp();
  const project = await newProject(api, `Notify ${s}`);
  const page = `${BASE}/projects/${project.id}`;

  // ---------- the bell ----------
  const employee = await signIn(browser, EMPLOYEE);
  const ashaApi = apiOf(employee);
  await ashaApi.post("/notifications/read-all");
  await employee.reload();
  await employee.waitForSelector(".bell > button[aria-label='Notifications']");
  check.ok((await employee.locator(".bell-count").count()) === 0, "with nothing unread the bell has no badge");

  const title = `Write the release notes ${s}`;
  const task = await api.post(`/projects/${project.id}/tasks`, { title, assignee_id: asha.id });
  await comeBack(employee);
  check.ok(
    (await appears(employee.locator(".bell-count:has-text('1')"))) &&
      (await bellName(employee)) === "Notifications, 1 unread",
    "assigning a task lights the assignee's bell with 1, in its name for screen readers too",
  );
  // the poll itself, without waiting for a focus: a second assignment arrives within 30 seconds
  await api.post(`/projects/${project.id}/tasks`, { title: `Second ${s}`, assignee_id: asha.id });
  check.ok(
    await appears(employee.locator(".bell-count:has-text('2')"), 35_000),
    "a new one shows on its own within 30 seconds",
  );

  // by keyboard: open, Tab into the list, Escape closes and gives focus back
  const panel = employee.locator(".bell-panel");
  await employee.focus(".bell > button");
  await employee.keyboard.press("Enter");
  await panel.locator(`a:has-text('${title}')`).waitFor();
  check.ok((await panel.locator("li").count()) <= 10, "the bell opens the latest ten at most");
  await employee.keyboard.press("Tab");
  const inPanel = await employee.evaluate(() => !!document.activeElement?.closest(".bell-panel"));
  await employee.keyboard.press("Escape");
  await panel.waitFor({ state: "detached" });
  check.ok(
    inPanel && (await employee.evaluate(() => document.activeElement?.getAttribute("aria-label"))).startsWith("Notif"),
    "Tab goes into the panel; Escape closes it and puts focus back on the bell",
  );
  await employee.click(".bell > button");
  await panel.waitFor();
  await employee.mouse.click(900, 700);
  check.ok(
    await panel
      .waitFor({ state: "detached", timeout: 2000 })
      .then(() => true)
      .catch(() => false),
    "a click elsewhere closes it",
  );

  // opening one marks it read and opens its task
  await employee.click(".bell > button");
  await panel.locator(`a:has-text('${title}')`).click();
  const dialog = employee.locator("dialog[open]");
  await dialog.locator(`h2:has-text('${title}')`).waitFor();
  await employee.waitForSelector(".bell-count:has-text('1')", { state: "attached" });
  check.ok(
    employee.url() === page && (await panel.count()) === 0,
    "a notification opens its task over the project and marks itself read",
  );
  await employee.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  check.ok((await focused(employee)).id === "content", "closing that task leaves focus on the page, not nowhere");

  // the page: unread filter in the URL, Mark all read
  await employee.click(".bell > button");
  await panel.locator("a:has-text('See all notifications')").click();
  await employee.waitForSelector("h1:has-text('Notifications')");
  await employee.click("[aria-label='Show notifications'] button:has-text('Unread')");
  await employee.waitForSelector("[aria-label='Unread notifications'] .notice"); // not the All list's rows
  check.ok(
    new URL(employee.url()).searchParams.get("unread") === "true" &&
      (await employee.locator("#content .notice-list li").count()) === 1 &&
      (await employee.locator("#content .notice-list").innerText()).includes(`Second ${s}`),
    "Unread (?unread=true) lists only what wasn't opened",
  );
  await employee.click("#content button:has-text('Mark all read')");
  await employee.waitForSelector("text=Nothing unread.");
  await employee.locator(".bell-count").waitFor({ state: "detached" });
  check.ok(
    (await employee.locator("#content button:has-text('Mark all read')").count()) === 0 &&
      (await employee.evaluate(() => document.activeElement !== document.body)),
    "Mark all read clears the badge and the list, and focus isn't lost",
  );
  await employee.click("button:has-text('Show all notifications')");
  await employee.waitForSelector(`.notice:has-text('${title}')`);
  check.ok(!employee.url().includes("unread"), "Show all notifications brings the history back");

  // the history is paged
  for (let i = 0; i < 27; i += 1) await api.patch(`/tasks/${task.id}`, { status: i % 2 ? "todo" : "in_progress" });
  await employee.reload();
  await employee.waitForSelector("text=/Showing 1–25 of/");
  await employee.click(".pager button:has-text('Next')");
  check.ok(await appears(employee.locator("text=/Showing 26–/")), "the history is paged, 25 at a time");
  await employee.setViewportSize({ width: 390, height: 800 });
  await employee.goto(`${BASE}/notifications`);
  await employee.waitForSelector(".notice");
  check.ok(
    (await fitsWidth(employee)) && (await smallTargets(employee)).length === 0,
    "at 390 px the page fits, with full touch targets",
  );
  await employee.click(".mobile-bar .bell > button");
  await panel.locator(".notice").first().waitFor();
  const box = await panel.boundingBox();
  check.ok(
    box.x >= 0 && box.x + box.width <= 390 && box.y + box.height <= 800 && (await fitsWidth(employee)),
    "at 390 px the bell is in the top bar and its panel fits the screen",
  );
  await employee.screenshot({ path: `${SHOTS}bell-phone.png` });
  await employee.keyboard.press("Escape");
  await employee.setViewportSize({ width: 1280, height: 900 });

  // ---------- comments ----------
  // Ravi joins the project with a task of his own; Asha calls him in on hers
  await api.post(`/projects/${project.id}/tasks`, { title: `Ravi's part ${s}`, assignee_id: ravi.id });
  const colleague = await signIn(browser, RAVI);
  await apiOf(colleague).post("/notifications/read-all");
  await employee.goto(`${page}?task=${task.id}`);
  await dialog.locator("text=No comments yet.").waitFor();
  check.ok(
    (await focused(employee)).tag === "DIALOG",
    "opening a task doesn't jump to the comment box (no phone keyboard over the details)",
  );
  const comment = dialog.locator("textarea");
  await comment.focus();
  await employee.keyboard.type("Can you check this, @");
  const options = dialog.locator("[role=option]");
  await options.first().waitFor();
  const names = await dialog.locator("[role=option] .mention-name").allInnerTexts();
  check.ok(
    names.length === 2 && names.includes(ravi.name) && names.includes(me.name),
    `@ offers the project's other members and nobody else (${names.join(", ")})`,
  );
  const activeOption = () =>
    comment.evaluate(
      (el) => document.getElementById(el.getAttribute("aria-activedescendant") ?? "")?.textContent ?? "",
    );
  const first = await activeOption();
  await employee.keyboard.press("ArrowDown");
  const second = await activeOption();
  check.ok(
    first !== "" && second !== "" && first !== second && (await focused(employee)).tag === "TEXTAREA",
    "arrow keys move through the names while focus stays in the box, and the box names the current one",
  );
  let questions = 0; // Escape reaching the task would ask about the comment, not close it
  const question = (d) => {
    questions += 1;
    void d.dismiss();
  };
  employee.on("dialog", question);
  await employee.keyboard.press("Escape");
  await options.first().waitFor({ state: "detached" });
  check.ok(
    questions === 0 && (await dialog.count()) === 1 && (await comment.inputValue()) === "Can you check this, @",
    `Escape closes the list, not the task, and asks nothing (${questions} questions)`,
  );
  employee.off("dialog", question);
  await employee.keyboard.press("Backspace");
  await employee.keyboard.type("@rav");
  await options.first().waitFor();
  await employee.keyboard.press("Enter");
  await employee.keyboard.type("please? <b>today</b>");
  check.ok(
    (await comment.inputValue()) === `Can you check this, @${ravi.name} please? <b>today</b>`,
    "Enter writes the full name and leaves the caret after it",
  );
  await dialog.locator("button:has-text('Add comment')").click();
  const listed = dialog.locator(".comment-list li");
  await listed.first().waitFor();
  check.ok(
    (await listed.first().locator(".comment-body").innerText()).endsWith("please? <b>today</b>") &&
      (await listed.locator("b").count()) === 0 &&
      (await comment.inputValue()) === "",
    "the comment shows as plain text, markup and all, and the box is empty again",
  );
  const spoken = dialog.locator(".comments > .sr-only[role=status]");
  const afterAdding = await spoken.innerText();
  await comment.fill("Next");
  check.ok(
    afterAdding === "Comment added." && (await spoken.innerText()) === "",
    "adding is read out, and typing the next comment clears it so that one is read out too",
  );
  await comment.fill("");
  await dialog.locator("button:has-text('Add comment')").click();
  await dialog.locator(".field-error:has-text('Write a comment first.')").waitFor();
  await comment.fill("x".repeat(2003));
  await dialog.locator("button:has-text('Add comment')").click();
  check.ok(
    await appears(dialog.locator(".field-error:has-text('Shorten it by 3.')")),
    "an empty comment and one over 2,000 characters are stopped, saying what to do",
  );

  // a typed comment isn't lost by closing: it asks, and staying keeps it, however often
  await comment.fill("Half a thought");
  let asked = 0;
  const count = () => (asked += 1);
  employee.on("dialog", count);
  for (let i = 0; i < 3; i += 1) {
    const question = employee.waitForEvent("dialog", { timeout: 5000 }).then((d) => d.dismiss());
    await employee.keyboard.press("Escape");
    await question.catch(() => null);
    await employee.waitForTimeout(200); // a second question for the same key would come now, and count as a failure
    await dialog.waitFor();
  }
  check.ok(
    asked === 3 && (await dialog.count()) === 1 && (await comment.inputValue()) === "Half a thought",
    `closing with a comment not added asks first, each time (${asked} of 3)`,
  );
  employee.off("dialog", count);
  employee.once("dialog", (d) => d.accept());
  await employee.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });

  // the mention reaches Ravi, who opens a task that isn't his: read-only, but he can answer
  await comeBack(colleague);
  await colleague.waitForSelector(".bell-count");
  await colleague.click(".bell > button");
  await colleague.locator(`.bell-panel a:has-text('mentioned you on "${title}"')`).click();
  const theirs = colleague.locator("dialog[open]");
  await theirs.locator(".comment-list li").waitFor();
  check.ok(
    (await theirs.locator("input, select").count()) === 0 &&
      (await theirs.locator("button:has-text('Flag blocked')").count()) === 0 &&
      (await theirs.locator("button:has-text('Delete')").count()) === 0 &&
      (await theirs.innerText()).includes(`Only ${asha.name} or an admin can change this task.`),
    "a mentioned colleague opens the task read-only: no Flag blocked, no Delete, and it says who can change it",
  );
  await theirs.locator("textarea").fill("Looks good to me");
  await theirs.locator("button:has-text('Add comment')").click();
  const own = theirs.locator(".comment-list li:has-text('Looks good to me')");
  await own.waitFor();
  check.ok(
    (await own.locator("button:has-text('Delete')").count()) === 1 &&
      (await theirs.locator(".comment-list button:has-text('Delete')").count()) === 1,
    "he can comment there, and gets Delete on his own comment only",
  );
  await colleague.screenshot({ path: `${SHOTS}task-colleague.png` });
  colleague.once("dialog", (d) => d.dismiss());
  await own.locator("button").click();
  const kept = (await own.count()) === 1;
  colleague.once("dialog", (d) => d.accept());
  await own.locator("button").click();
  await own.waitFor({ state: "detached" });
  check.ok(
    kept && (await focused(colleague)).text.startsWith("Comments"),
    "Delete asks first; then the comment goes and focus moves to the Comments heading",
  );
  await colleague.keyboard.press("Escape");

  // an admin edits beside the discussion, pages back through it, and may delete anyone's
  for (let i = 1; i <= 12; i += 1) await ashaApi.post(`/tasks/${task.id}/comments`, { body: `Note ${i} ${s}` });
  await admin.goto(`${page}?task=${task.id}`);
  const editing = admin.locator("dialog[open]");
  await editing.locator(".comment-list li").first().waitFor();
  const before = await editing.locator(".comment-list li").count();
  await editing.locator("button:has-text('Show older comments')").click();
  await editing.locator(`.comment-list li:has-text('Note 1 ${s}')`).waitFor();
  check.ok(
    before === 10 &&
      (await editing.locator(".comment-list li").count()) === 13 &&
      (await editing.locator("button:has-text('Show older comments')").count()) === 0 &&
      (await admin.evaluate(() => document.activeElement?.tagName)) === "LI",
    "ten comments show first; Show older comments brings the rest and focus goes to the first of them",
  );
  const doomed = editing.locator(`.comment-list li:has-text('Note 12 ${s}')`);
  admin.once("dialog", (d) => d.accept());
  await doomed.locator("button:has-text('Delete')").click();
  await doomed.waitFor({ state: "detached" });
  check.ok(true, "an admin deletes someone else's comment");
  await admin.setViewportSize({ width: 390, height: 800 });
  const sideways = await editing.evaluate((el) => {
    const body = el.querySelector(".modal-body");
    return body.scrollWidth - body.clientWidth;
  });
  check.ok(sideways <= 0 && (await fitsWidth(admin)), "at 390 px the task panel doesn't scroll sideways");
  await admin.setViewportSize({ width: 1280, height: 900 });
  await admin.keyboard.press("Escape");

  // ---------- no box where the server would refuse ----------
  const opensReadOnly = async (who, words) => {
    await who.goto(`${page}?task=${task.id}`);
    const panelOf = who.locator("dialog[open]");
    await panelOf.locator(".comment-list li").first().waitFor();
    return (
      (await panelOf.locator(".comments").innerText()).includes(words) &&
      (await panelOf.locator("textarea").count()) === 0 &&
      (await panelOf.locator(".comment-list button").count()) === 0
    );
  };
  await api.post(`/projects/${project.id}/pause`);
  check.ok(
    await opensReadOnly(employee, "This project is paused, so only admins can comment until it resumes."),
    "in a paused project an employee reads the comments, with the reason instead of a box, and no Delete",
  );
  await admin.goto(`${page}?task=${task.id}`);
  check.ok(await appears(editing.locator("button:has-text('Add comment')")), "an admin can still comment there");
  await api.post(`/projects/${project.id}/resume`);
  await api.post(`/projects/${project.id}/complete`);
  check.ok(
    await opensReadOnly(employee, "This project is completed, so only admins can comment."),
    "the same in a completed project",
  );
  await api.post(`/projects/${project.id}/reopen`);
  await api.post(`/projects/${project.id}/archive`);
  check.ok(
    await opensReadOnly(admin, "This project is archived, so comments are read-only until it's restored."),
    "in an archived project nobody writes or deletes, admins included",
  );

  // ---------- a task that no longer opens ----------
  await employee.goto(`${BASE}/notifications`);
  await employee.locator(`.notice:has-text('${title}')`).first().click();
  await employee.waitForSelector("text=That task isn't available any more");
  check.ok(
    (await employee.locator("[role=alert]").count()) === 0 &&
      (await employee.locator("#content a:has-text('Back to notifications')").count()) === 1,
    "a notification whose project was archived explains itself calmly, with a way back",
  );
  await api.post(`/projects/${project.id}/restore`);
  await employee.goto(`${page}?task=${task.id}`);
  await dialog.waitFor();
  await employee.goto(`${page}?task=2147483647`);
  check.ok(
    (await appears(employee.locator('.banner-hold:has-text("That task isn\'t available any more.")'))) &&
      (await employee.locator(`h1:has-text('${project.name}')`).count()) === 1,
    "a deleted task's link still shows its project, with a quiet note",
  );

  // both gone: the sentence stays, with no link; unread, it can be marked read on its own
  await api.delete(`/projects/${project.id}`);
  await ashaApi.post("/notifications/read-all");
  const last = await newProject(api, `Short lived ${s}`);
  await api.post(`/projects/${last.id}/tasks`, { title: `Gone soon ${s}`, assignee_id: asha.id });
  await api.delete(`/projects/${last.id}`);
  await employee.goto(`${BASE}/notifications?unread=true`);
  const orphan = employee.locator(`.notice:has-text('Gone soon ${s}')`);
  await orphan.waitFor();
  const linkless = (await employee.locator("#content .notice-list a").count()) === 0;
  await orphan.locator("button:has-text('Mark read')").click();
  await employee.waitForSelector("text=Nothing unread.");
  check.ok(linkless, "once its project is deleted a notification has no link, and Mark read clears it");

  await colleague.close();
  await employee.close();
  await admin.close();
}
