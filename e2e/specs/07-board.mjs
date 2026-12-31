// T10: a project's tasks as a table or a board, sharing the URL's filters; status from a card.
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

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);
  const day = await teamDays(api);
  const project = await newProject(api, `Board ${stamp()}`);
  const add = (title, extra) => api.post(`/projects/${project.id}/tasks`, { title, ...extra });
  const late = await add("Ship the late fix", { assignee_id: asha.id, due_date: day(-3) });
  const plan = await add("Plan the launch email", { due_date: day(12) }); // created after, due later
  await add("Write the release notes", { status: "in_progress", due_date: day(2) });
  await add("Check pricing", { status: "review", due_date: day(4) });
  await add("Archive the old site", { status: "completed", due_date: day(-9) });
  const stuck = await add("Wire up payments", { assignee_id: asha.id, due_date: day(20) });
  await api.patch(`/tasks/${stuck.id}`, { blocked_reason: "Waiting for the merchant account" });

  // the table leads with what needs doing next, and that default stays out of the URL
  await admin.goto(`${BASE}/projects/${project.id}`);
  await admin.waitForSelector("text=Showing 1–6 of 6");
  const firstRow = await admin.locator("table tbody tr").first().innerText();
  check.ok(firstRow.includes("Ship the late fix"), "by default the overdue task comes first");
  check.ok(
    (await admin.locator("select[aria-label=Sort]").inputValue()) === "attention" && !admin.url().includes("sort="),
    "the default sort is 'Needs attention first', without a sort in the URL",
  );
  check.ok(
    (await admin.locator("tr:has-text('Wire up payments') .blocked-pill").count()) === 1,
    "a blocked task shows a Blocked pill in the table",
  );

  // a filter is kept when switching to the board, and the view is in the URL
  await admin.fill("input[aria-label='Search tasks']", "the");
  await admin.waitForURL("**q=the**");
  await admin.click("[role=tab]:has-text('Board')");
  await admin.waitForURL("**view=board**");
  await admin.waitForSelector(".board .task-card");
  const cards = await admin.locator(".task-card .card-title").allInnerTexts();
  check.ok(
    admin.url().includes("q=the") && cards.length === 4 && !cards.includes("Wire up payments"),
    "the search carries over to the board (4 matching cards)",
  );
  const todoHead = await admin.locator("#column-todo").innerText();
  check.ok(/Todo\s*2/.test(todoHead), "each column heading shows its count");
  const columns = (await admin.locator(".column-head").allInnerTexts()).map((t) => t.replace(/\s*\d+[^]*$/, "").trim());
  check.ok(columns.join() === "Todo,In progress,Review,Completed", `the columns follow the work (${columns.join()})`);
  await admin.screenshot({ path: `${SHOTS}board.png`, fullPage: true });

  // tabs work from the keyboard: arrow keys switch views, and Back returns to the table
  await admin.focus("[role=tab][aria-selected=true]");
  await admin.keyboard.press("ArrowLeft");
  await admin.waitForSelector("table");
  check.ok(
    !admin.url().includes("view=board") &&
      (await admin.evaluate(() => document.activeElement?.textContent)) === "Tasks" &&
      admin.url().includes("q=the"),
    "ArrowLeft moves to the Tasks tab and shows the table, filters kept",
  );
  await admin.goBack();
  await admin.waitForSelector(".board .task-card");
  check.ok(admin.url().includes("view=board"), "Back returns to the board");

  // moving a card from the keyboard alone: arrows only move between choices, Enter moves the card
  await admin.goto(`${BASE}/projects/${project.id}?view=board`);
  await admin.waitForSelector("section[aria-labelledby=column-todo] .task-card");
  await admin.focus(`button[aria-label='Move "Ship the late fix"']`);
  await admin.keyboard.press("Enter");
  const firstChoice = (await focused(admin)).text;
  await admin.keyboard.press("ArrowDown");
  const secondChoice = (await focused(admin)).text;
  await admin.keyboard.press("ArrowUp");
  check.ok(
    firstChoice === "In progress" &&
      secondChoice === "Review" &&
      (await api.get(`/tasks/${late.id}`)).status === "todo",
    "Move opens its choices with Enter; arrow keys go between them without moving the card",
  );
  await admin.keyboard.press("Escape");
  check.ok(
    (await focused(admin)).text === "Move" && (await admin.locator(".status-choices").count()) === 0,
    "Escape closes the choices and returns focus to Move",
  );
  await admin.keyboard.press("Enter");
  await admin.keyboard.press("Enter"); // the first choice: In progress
  await admin.waitForSelector("section[aria-labelledby=column-in_progress] .task-card:has-text('Ship the late fix')");
  await admin.waitForSelector("[role=status]:has-text('Moved')");
  const announced = await admin.locator("[role=status]:has-text('Moved')").innerText();
  check.ok(
    (await api.get(`/tasks/${late.id}`)).status === "in_progress" &&
      (await focused(admin)).id === "column-in_progress" &&
      announced.includes("In progress") &&
      (await admin.locator("section[aria-labelledby=column-todo] .task-card:has-text('Ship the late fix')").count()) ===
        0,
    "choosing In progress saves, moves the card, focuses its new column and announces it",
  );
  check.ok(
    (await admin.locator(".task-card:has-text('Wire up payments') .blocked-pill").count()) === 1,
    "the blocked card shows the Blocked pill",
  );

  // a status filter narrows the board to that column
  await admin.goto(`${BASE}/projects/${project.id}?view=board&status=completed`);
  await admin.waitForSelector("section[aria-labelledby=column-completed] .task-card");
  check.ok((await admin.locator(".board-column").count()) === 1, "a status filter shows just that column");

  // moving a card into a column the filter hides: focus stays on the column it left
  await admin.goto(`${BASE}/projects/${project.id}?view=board&status=todo`);
  await admin.waitForSelector("section[aria-labelledby=column-todo] .task-card:has-text('Plan the launch email')");
  await admin.click(`button[aria-label='Move "Plan the launch email"']`);
  await admin.click(".status-choices button:has-text('Completed')");
  await admin.waitForSelector("[role=status]:has-text('hidden by the status filter')");
  check.ok(
    (await focused(admin)).id === "column-todo" && (await api.get(`/tasks/${plan.id}`)).status === "completed",
    "a card moved into a hidden column leaves focus on its old column and says the new one is filtered out",
  );

  // employees: their own cards only, and they can move them
  const employee = await signIn(browser, EMPLOYEE);
  await employee.goto(`${BASE}/projects/${project.id}?view=board`);
  await employee.waitForSelector(".task-card");
  const theirs = await employee.locator(".task-card .card-title").allInnerTexts();
  check.ok(
    theirs.length === 2 && theirs.every((t) => ["Ship the late fix", "Wire up payments"].includes(t)),
    "an employee's board holds only their own tasks",
  );
  await employee.click(`button[aria-label='Move "Wire up payments"']`);
  await employee.click(".status-choices button:has-text('Completed')");
  await employee.waitForSelector("section[aria-labelledby=column-completed] .task-card:has-text('Wire up payments')");
  await employee.waitForSelector("[role=status]:has-text('Moved')"); // shown at once, said once saved
  const done = await api.get(`/tasks/${stuck.id}`);
  check.ok(
    done.status === "completed" && done.blocked_reason === null,
    "an employee completes their card from the board, which clears its blocked flag",
  );

  // phones: the board swipes inside its own box; the page never scrolls sideways
  await employee.setViewportSize({ width: 390, height: 800 });
  await employee.waitForTimeout(200);
  const widths = await employee.evaluate(() => ({
    page: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    board: document.querySelector(".board").scrollWidth > document.querySelector(".board").clientWidth,
    snap: getComputedStyle(document.querySelector(".board")).scrollSnapType.includes("x"),
  }));
  check.ok(widths.page && widths.board && widths.snap, "on a phone the board swipes sideways and the page doesn't");
  await employee.click(`button[aria-label='Move "Ship the late fix"']`); // its choices count too
  const small = await smallTargets(employee);
  check.ok(small.length === 0, `on a phone every control on the board is at least 40 px tall ${small.join(", ")}`);
  await employee.screenshot({ path: `${SHOTS}board-phone.png`, fullPage: true });
  await api.delete(`/projects/${project.id}`);
  await employee.context().close();
  await admin.context().close();
}
