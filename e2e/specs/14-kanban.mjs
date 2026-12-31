// T37: the drag-and-drop board. Cards move by mouse, keyboard and touch, stay put after a reload,
// and go back with a message when the server refuses; the filters narrow every column.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, newProject, signIn, smallTargets, stamp } from "../lib.mjs";

const COLUMNS = ["todo", "in_progress", "review", "completed"];
const column = (page, status) => page.locator(`section[aria-labelledby=column-${status}]`);
const card = (page, title) => page.locator(`.task-card:not(.card-lifted):has(.card-title:text-is("${title}"))`);
const handle = (page, title) => page.locator(`button[aria-label='Drag "${title}"']`);
const message = (page) => page.locator(".banner-error[role=alert]");
const said = (page, text) => page.locator(`p[role=status]:has-text('${text}')`).waitFor({ timeout: 5000 });

/** The titles in a column, top to bottom. */
const titles = (page, status) => column(page, status).locator(".card-title").allInnerTexts();

/** Whether `check` comes true within 5 seconds. */
async function comesTrue(check) {
  const until = Date.now() + 5000;
  while (Date.now() < until) {
    if (await check()) return true;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return false;
}
const shows = (page, status, expected) =>
  comesTrue(async () => (await titles(page, status)).join() === expected.join());

/** Pick a card up with the mouse and hold it over a column: just above `before`, or at the end. */
async function carry(page, title, status, before = null) {
  await card(page, title).scrollIntoViewIfNeeded();
  const from = await card(page, title).boundingBox();
  await page.mouse.move(from.x + from.width / 2, from.y + from.height - 6);
  await page.mouse.down();
  await page.mouse.move(from.x + from.width / 2 + 12, from.y + from.height - 6, { steps: 3 });
  await page.locator(`.card-lifted:has-text("${title}")`).waitFor(); // the last one may still be landing
  const to = await (before ? card(page, before) : column(page, status)).boundingBox();
  const y = before ? to.y + 6 : to.y + to.height - 4;
  await page.mouse.move(to.x + to.width / 2, y, { steps: 10 });
  await column(page, status).locator(`.card-held-pointer:has-text("${title}")`).waitFor();
}
const drag = async (page, ...where) => {
  await carry(page, ...where);
  await page.mouse.up();
};

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const ravi = people.find((p) => p.email === "ravi@example.com");
  const s = stamp();
  const project = await newProject(api, `Kanban ${s}`);
  const add = (title, extra) => api.post(`/projects/${project.id}/tasks`, { title, ...extra });
  const saved = async (status) =>
    (await api.get(`/projects/${project.id}/tasks?sort=position&status=${status}`)).items.map((t) => t.title);
  const openBoard = async (page, query = "") => {
    await page.goto(`${BASE}/projects/${project.id}?view=board${query}`);
    await page.locator(".task-card").first().waitFor();
  };
  const spare = [];
  try {
    const alpha = await add("Alpha", { assignee_id: asha.id, priority: "high" });
    const bravo = await add("Bravo", { assignee_id: asha.id, priority: "low" });
    await add("Charlie", { assignee_id: ravi.id, priority: "medium" });
    const delta = await add("Delta", { status: "review", assignee_id: ravi.id, priority: "high" });
    const echo = await add("Echo", { status: "review", priority: "low" });
    await add("Foxtrot", { status: "in_progress", assignee_id: asha.id, priority: "high" });
    await add("Juliet", { status: "in_progress", assignee_id: ravi.id, priority: "medium" });
    await add("Golf", { status: "completed", assignee_id: ravi.id, priority: "low" });

    // a drag, to a chosen place in another column, that is still there after a reload
    await openBoard(admin);
    await carry(admin, "Alpha", "review", "Echo");
    await admin.screenshot({ path: `${SHOTS}kanban-dragging.png` });
    await admin.mouse.up();
    check.ok(
      (await titles(admin, "review")).join() === "Delta,Alpha,Echo" &&
        (await titles(admin, "todo")).join() === "Bravo,Charlie",
      "a dropped card is in its new place at once",
    );
    await said(admin, 'Moved "Alpha" to Review, 2 of 3.');
    await admin.reload();
    check.ok(
      (await shows(admin, "review", ["Delta", "Alpha", "Echo"])) &&
        (await api.get(`/tasks/${alpha.id}`)).status === "review",
      "after a reload the card is still where it was dropped, with its new status",
    );
    const top = (await card(admin, "Delta").boundingBox()).y + 6; // where the pointer goes
    await carry(admin, "Echo", "review", "Delta");
    const lifted = await admin.locator(".card-lifted").boundingBox();
    check.ok(
      top > lifted.y && top < lifted.y + lifted.height,
      `the lifted card stays under the pointer as the others make room (${Math.round(top)} in ${Math.round(lifted.y)}–${Math.round(lifted.y + lifted.height)})`,
    );
    await admin.mouse.up();
    await said(admin, 'Moved "Echo" to Review, 1 of 3.');
    check.ok((await saved("review")).join() === "Echo,Delta,Alpha", "a card dragged within its column changes place");
    await card(admin, "Bravo").locator(".card-title").click();
    const task = admin.locator("dialog[open]");
    await task.locator(".comments textarea").waitFor();
    check.ok(await task.isVisible(), "a click on a card's title still opens the task, with its comments");
    await admin.keyboard.press("Escape");
    await task.waitFor({ state: "detached" });
    await admin.goto(`${BASE}/projects/${project.id}?view=board&task=${delta.id}`);
    await task.locator(".comments textarea").waitFor();
    await admin.keyboard.press("Escape");
    await task.waitFor({ state: "detached" });
    check.ok(
      new URL(admin.url()).search === "?view=board" && (await shows(admin, "todo", ["Bravo", "Charlie"])),
      "a link to a task opens it over the board, and closing it leaves the board",
    );

    // the keyboard: pick up, carry, drop; focus stays on the card and every step is said
    await handle(admin, "Charlie").focus();
    const press = async (key, text) => {
      await admin.keyboard.press(key);
      await said(admin, text);
    };
    await press("Space", 'Picked up "Charlie". Todo, 2 of 2.');
    await press("ArrowUp", "Todo, 1 of 2.");
    await press("ArrowRight", "In progress, 1 of 3.");
    await press("ArrowDown", "In progress, 2 of 3.");
    check.ok((await saved("in_progress")).join() === "Foxtrot,Juliet", "carrying a card with the arrow keys saves nothing yet");
    await press("Space", 'Moved "Charlie" to In progress, 2 of 3.');
    const onHandle = () => handle(admin, "Charlie").evaluate((el) => el === document.activeElement);
    check.ok(
      (await saved("in_progress")).join() === "Foxtrot,Charlie,Juliet" && (await onHandle()),
      "Space drops it there: saved, announced at each step, and focus is still on the card",
    );
    await press("Enter", 'Picked up "Charlie"');
    await press("ArrowLeft", "Todo, 2 of 2.");
    await press("Escape", '"Charlie" is back in In progress, 2 of 3.');
    check.ok(
      (await titles(admin, "in_progress")).join() === "Foxtrot,Charlie,Juliet" && (await onHandle()),
      "Escape puts a carried card back where it was",
    );

    // two quick moves on a slow line, the second right under the first: both kept, in order
    await admin.route("**/api/tasks/*/move", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 400));
      await route.continue();
    });
    await drag(admin, "Bravo", "completed");
    await drag(admin, "Foxtrot", "completed");
    check.ok((await titles(admin, "completed")).join() === "Golf,Bravo,Foxtrot", "a second card can follow at once");
    await said(admin, 'Moved "Foxtrot" to Completed, 3 of 3.');
    check.ok(
      (await saved("completed")).join() === "Golf,Bravo,Foxtrot" && (await message(admin).count()) === 0,
      "two quick moves are both saved, in the order they were made",
    );
    await admin.unroute("**/api/tasks/*/move");

    // the lists reload while a card is held (the move before it, on a slow line): nothing shifts
    // under the pointer
    await add("Hotel", { status: "review" });
    await admin.route("**/api/projects/*/tasks**", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      await route.continue();
    });
    const reloaded = admin.waitForResponse((r) => r.url().includes("status=review") && r.url().includes("position"));
    await drag(admin, "Foxtrot", "completed", "Golf");
    await carry(admin, "Charlie", "review", "Delta");
    await reloaded;
    await said(admin, 'Moved "Foxtrot" to Completed, 1 of 3.'); // which waits for the lists
    await admin.unroute("**/api/projects/*/tasks**");
    const whileHeld = (await titles(admin, "review")).join();
    await admin.mouse.up();
    check.ok(
      whileHeld === "Echo,Charlie,Delta,Alpha" && (await shows(admin, "review", ["Echo", "Charlie", "Delta", "Alpha", "Hotel"])),
      `a reload while dragging waits: the new card shows once the held one is dropped (${whileHeld})`,
    );
    await said(admin, 'Moved "Charlie" to Review');

    // refused: someone moved the card it was to follow. The card goes back, and the board reloads
    await admin.route("**/api/projects/*/tasks**", (route) => route.abort()); // this page misses the change
    await carry(admin, "Bravo", "review");
    await api.patch(`/tasks/${(await api.get(`/projects/${project.id}/tasks?q=Hotel`)).items[0].id}/move`, {
      status: "todo",
      after_id: null,
    });
    await admin.unroute("**/api/projects/*/tasks**");
    await admin.mouse.up();
    await message(admin).waitFor();
    const conflict = await message(admin).innerText();
    check.ok(
      conflict ===
        `Couldn't move "Bravo". Someone else changed that column first. The board is up to date now, so try again.` &&
        (await shows(admin, "completed", ["Foxtrot", "Golf", "Bravo"])) &&
        (await shows(admin, "todo", ["Hotel"])) &&
        (await api.get(`/tasks/${bravo.id}`)).status === "completed",
      `a refused move goes back, says why, and the board catches up (${conflict})`,
    );
    await admin.route("**/api/tasks/*/move", (route) => route.abort());
    await drag(admin, "Bravo", "todo");
    await comesTrue(async () => (await message(admin).innerText().catch(() => "")).includes("can't be reached"));
    check.ok(
      (await message(admin).innerText()).includes("The server can't be reached.") &&
        (await shows(admin, "completed", ["Foxtrot", "Golf", "Bravo"])),
      "with the server out of reach the card goes back and the message says so",
    );
    await admin.unroute("**/api/tasks/*/move");

    // an employee: only their own cards are on their board, and a colleague's can't be moved
    const employee = await signIn(browser, EMPLOYEE);
    await openBoard(employee);
    const theirs = (await Promise.all(COLUMNS.map((c) => titles(employee, c)))).flat();
    check.ok(
      theirs.sort().join() === "Alpha,Bravo,Foxtrot" && (await employee.locator(".card-handle").count()) === 3,
      "an employee's board has their own cards, each with a handle, and none of a colleague's",
    );
    const refused = await apiOf(employee).raw("PATCH", `/tasks/${delta.id}/move`, { status: "todo", after_id: null });
    check.ok(
      refused.status() === 403 && (await api.get(`/tasks/${delta.id}`)).status === "review",
      "the server refuses an employee moving a colleague's card (403)",
    );
    await api.patch(`/tasks/${alpha.id}`, { assignee_id: ravi.id }); // it's a colleague's now; their page doesn't know
    await drag(employee, "Alpha", "in_progress");
    await message(employee).waitFor();
    const notTheirs = await message(employee).innerText();
    check.ok(
      notTheirs === `Couldn't move "Alpha". Only this task's assignee or an admin can change it.` &&
        (await comesTrue(async () => (await card(employee, "Alpha").count()) === 0)) &&
        (await api.get(`/tasks/${alpha.id}`)).status === "review",
      `a card that became a colleague's meanwhile can't be dragged: refused, with the reason (${notTheirs})`,
    );

    // a card moved to another column rings the manager's bell, and not the mover's
    await api.post("/notifications/read-all");
    await apiOf(employee).post("/notifications/read-all");
    await drag(employee, "Foxtrot", "in_progress");
    await said(employee, 'Moved "Foxtrot" to In progress');
    await admin.evaluate(() => window.dispatchEvent(new Event("visibilitychange"))); // as on coming back to the tab
    await admin.locator(".bell-count:has-text('1')").waitFor();
    await admin.click(".bell > button");
    const news = admin.locator(".bell-panel li").first();
    await news.waitFor();
    check.ok(
      (await news.innerText()).includes(`moved "Foxtrot" in Kanban ${s} to In progress`) &&
        (await apiOf(employee).get("/notifications/unread-count")).unread === 0,
      "moving a card rings the manager's bell, which says where it went, and not the mover's own",
    );
    await admin.keyboard.press("Escape");

    // filters narrow all four columns, counts included, and carry over to the table
    await add("India", { status: "in_progress", assignee_id: asha.id, priority: "low" });
    await openBoard(admin);
    const counts = () => admin.locator(".column-count").allInnerTexts();
    const expected = async (query) =>
      Promise.all(
        COLUMNS.map(async (c) =>
          String((await api.get(`/projects/${project.id}/tasks?status=${c}${query}`)).total),
        ),
      );
    const all = await counts();
    const countsAre = async (query) => {
      const want = await expected(query);
      return (await comesTrue(async () => (await counts()).join() === want.join())) && want;
    };
    await admin.click("[role=group][aria-label=Priority] button:has-text('High')");
    await admin.waitForURL("**priority=high**");
    const high = await countsAre("&priority=high");
    await admin.click("[role=group][aria-label=Priority] button:has-text('Medium')");
    await admin.waitForURL("**priority=high&priority=medium**");
    const highOrMedium = await countsAre("&priority=high&priority=medium");
    check.ok(
      high && highOrMedium && high.every((n, i) => n !== all[i]) && highOrMedium.join() !== high.join(),
      `Priority narrows every column and its count, and takes several (${all} → ${high} → ${highOrMedium})`,
    );
    await admin.click("[role=tab]:has-text('Tasks')");
    await admin.waitForSelector("table");
    const inTable = highOrMedium.reduce((sum, n) => sum + Number(n), 0);
    check.ok(
      await comesTrue(async () => (await admin.locator("tbody tr").count()) === inTable),
      "the table shares the priority filter",
    );
    await openBoard(admin, `&assignee_id=${asha.id}`);
    const hers = await countsAre(`&assignee_id=${asha.id}`);
    await admin.selectOption("select[aria-label=Assignee]", "none");
    await admin.waitForURL("**unassigned=true**");
    const nobodys = await countsAre("&unassigned=true");
    check.ok(
      hers && nobodys && hers.every((n, i) => n !== all[i]) && nobodys.every((n, i) => n !== hers[i] || n === "0"),
      `Assignee narrows every column and its count, Unassigned included (${hers} / ${nobodys})`,
    );
    await admin.goto(`${BASE}/projects/${project.id}?view=board&q=nothing-matches-this`);
    await admin.click(".board-note button:has-text('Clear filters')");
    check.ok(await countsAre(""), "a board with no matches offers Clear filters, which brings the cards back");

    // one column that can't load says so and offers to try again; the others work
    await admin.route("**/api/projects/*/tasks?**status=review**", (route) => route.abort());
    await admin.goto(`${BASE}/projects/${project.id}?view=board`);
    const again = column(admin, "review").locator("button:has-text('Try again')");
    await again.waitFor();
    const others = await admin.locator(".task-card").count();
    await admin.screenshot({ path: `${SHOTS}kanban-column-error.png` });
    await admin.unroute("**/api/projects/*/tasks?**status=review**");
    await again.click();
    await column(admin, "review").locator(".task-card").first().waitFor();
    check.ok(others > 0 && (await again.count()) === 0, "a column that fails to load offers Try again, which loads it");

    // nothing drags on hold (for the employee) or archived (for anyone)
    await api.post(`/projects/${project.id}/pause`);
    await openBoard(employee);
    const box = await card(employee, "Foxtrot").boundingBox();
    await employee.mouse.move(box.x + 60, box.y + box.height - 6);
    await employee.mouse.down();
    await employee.mouse.move(box.x - 200, box.y + 20, { steps: 8 });
    const dragging = await employee.locator(".card-lifted").count();
    await employee.mouse.up();
    await openBoard(admin);
    check.ok(
      dragging === 0 &&
        (await employee.locator(".card-handle").count()) === 0 &&
        (await admin.locator(".card-handle").count()) > 0,
      "in a paused project an employee's cards don't drag; the admin's still do",
    );
    await api.post(`/projects/${project.id}/resume`);
    await api.post(`/projects/${project.id}/archive`);
    await openBoard(admin);
    check.ok(
      (await admin.locator(".card-handle, .move-toggle").count()) === 0,
      "in an archived project no card has a handle or Move, for an admin either",
    );
    await api.post(`/projects/${project.id}/restore`);

    // a phone: a swipe scrolls the board, a held finger drags; with reduced motion the drop is instant
    const context = await browser.newContext({
      viewport: { width: 390, height: 800 },
      hasTouch: true,
      isMobile: true,
      reducedMotion: "reduce",
      storageState: await admin.context().storageState(),
    });
    const phone = await context.newPage();
    await openBoard(phone);
    const finger = await context.newCDPSession(phone);
    const touch = (type, x, y) =>
      finger.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
    const small = await smallTargets(phone);
    check.ok(small.length === 0, `on a phone every control on the board is at least 40 px tall ${small.join(", ")}`);
    await card(phone, "Hotel").scrollIntoViewIfNeeded();
    const start = await card(phone, "Hotel").boundingBox();
    const [x, y] = [start.x + start.width / 2, start.y + start.height - 8];
    await touch("touchStart", x, y);
    for (let i = 1; i <= 8; i += 1) await touch("touchMove", x - i * 30, y);
    const swiping = await phone.locator(".card-lifted").count();
    await touch("touchEnd");
    const scrolled = () => phone.locator(".board").evaluate((el) => el.scrollLeft);
    check.ok(
      swiping === 0 && (await comesTrue(async () => (await scrolled()) > 100)) && (await saved("todo")).includes("Hotel"),
      "a swipe that starts on a card scrolls the board and moves nothing",
    );
    await openBoard(phone); // afresh, with no swipe still settling
    await card(phone, "Hotel").scrollIntoViewIfNeeded();
    await touch("touchStart", x, y);
    await phone.locator(".card-lifted").waitFor(); // held long enough
    await phone.screenshot({ path: `${SHOTS}kanban-phone.png` });
    await touch("touchMove", 380, y); // to the edge: the board scrolls along
    await comesTrue(async () => (await scrolled()) > 200);
    await touch("touchMove", 195, y); // back in the middle: it stops, over some later column
    await comesTrue(async () => (await column(phone, "todo").locator(".card-held-pointer").count()) === 0);
    const over = await phone.locator(".board-column:has(.card-held-pointer)").getAttribute("aria-labelledby");
    await touch("touchEnd");
    const instant = (await phone.locator(".card-lifted").count()) === 0;
    await said(phone, 'Moved "Hotel" to');
    check.ok(
      over !== "column-todo" && (await saved(over.replace("column-", ""))).includes("Hotel") && instant,
      `a card held with a finger drags to another column, scrolling the board at its edge (${over})`,
    );
    await context.close();
    await employee.context().close();

    // more cards than a page: the count is the whole column's, and the rest are one click away
    const long = await newProject(api, `Long column ${s}`);
    spare.push(long);
    for (let i = 1; i <= 101; i += 1) await api.post(`/projects/${long.id}/tasks`, { title: `Card ${i}` });
    await admin.goto(`${BASE}/projects/${long.id}?view=board`);
    await column(admin, "todo").locator(".column-more").waitFor();
    check.ok(
      (await column(admin, "todo").locator(".task-card").count()) === 100 &&
        (await column(admin, "todo").locator(".column-more").innerText()).includes("Showing 100 of 101."),
      "a column longer than 100 cards shows the first 100 and says how many there are",
    );
  } finally {
    for (const p of [project, ...spare]) await api.delete(`/projects/${p.id}`);
  }
  await admin.context().close();
}
