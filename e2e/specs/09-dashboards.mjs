// M4: the admin's Home, the all-tasks list its numbers open, and a project's Overview tab.
// The dashboard counts everything in the database, so checks compare the page with the API
// rather than with fixed numbers.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, signIn, smallTargets, stamp, teamDays } from "../lib.mjs";

/**
 * The list's total ("Showing 1–7 of 7" → 7; 0 when empty), once it equals `expected` or after
 * 5 seconds. The list keeps its old rows on screen while it reloads, and the reload starts a
 * moment after the URL changes, so reading it once can catch the previous list.
 */
async function listTotal(page, expected) {
  const read = async () => {
    const text = await page
      .locator("text=/Showing \\d+–\\d+ of \\d+/")
      .first()
      .innerText({ timeout: 500 })
      .catch(() => "of 0");
    return Number(text.match(/of (\d+)/)[1]);
  };
  const until = Date.now() + 5000;
  let total = await read();
  while (total !== expected && Date.now() < until) {
    await page.waitForTimeout(100);
    total = await read();
  }
  return total;
}

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const day = await teamDays(api);
  const s = stamp();
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);

  let late = null;
  let busy = null;
  try {
    // a project past its deadline with open work (off track), with some history for its overview
    late = await api.post("/projects", { name: `Late ${s}`, start_date: day(-10), deadline: day(-1) });
    const add = (title, extra) => api.post(`/projects/${late.id}/tasks`, { title: `${title} ${s}`, ...extra });
    await add("Done part", { assignee_id: asha.id, status: "completed", estimate_hours: 4 });
    await add("Open part", { assignee_id: asha.id, estimate_hours: 6, due_date: day(-2) });
    await add("Nobody's part", { status: "review", estimate_hours: 2, due_date: day(3) }); // in review is still open
    // someone with almost no time this week, so the workload shows over capacity
    busy = (
      await api.post("/users", {
        name: `Busy ${s}`,
        email: `busy-${s}@example.com`,
        role: "employee",
        job_role: "Tester",
        weekly_capacity_hours: 1,
      })
    ).user;
    await add("Too much", { assignee_id: busy.id, status: "review", estimate_hours: 4, due_date: day(1) });

    // someone deactivated who keeps a completed task: they still get a row, marked, and a door
    const gone = (
      await api.post("/users", {
        name: `Gone ${s}`,
        email: `gone-${s}@example.com`,
        role: "employee",
        job_role: "Tester",
        weekly_capacity_hours: 40,
      })
    ).user;
    await add("Finished before leaving", { assignee_id: gone.id, status: "completed", estimate_hours: 1 });
    await api.patch(`/users/${gone.id}`, { is_active: false });
    await add("Later work", { assignee_id: busy.id, estimate_hours: 2, due_date: day(20) }); // not this week
    // admins land on Home
    await admin.goto(`${BASE}/`);
    await admin.waitForSelector(".attention-strip");
    check.ok(
      admin.url().endsWith("/home") && (await admin.locator(".sidebar-nav a.active:has-text('Home')").count()) === 1,
      "admins land on Home, marked in the sidebar",
    );

    // the strip and the totals match the API, and each opens its list with the same count
    const dash = await api.get("/dashboard");
    const value = (label) => admin.locator(`.strip-item:has-text('${label}') .strip-value`).innerText();
    check.ok(
      Number(await value("Overdue tasks")) === dash.attention.overdue &&
        Number(await value("Blocked")) === dash.attention.blocked &&
        Number(await value("Open and unassigned")) === dash.attention.unassigned &&
        Number(await value("over capacity")) === dash.attention.over_capacity,
      "the attention counts match the server's",
    );
    const tile = (label) => admin.locator(`.home-totals a.stat:has(.stat-label:text-is('${label}')) .stat-value`);
    check.ok(
      Number(await tile("Projects").innerText()) === dash.totals.projects &&
        Number(await tile("Tasks").innerText()) === dash.totals.tasks &&
        Number(await tile("Todo").innerText()) === dash.totals.todo &&
        Number(await tile("In progress").innerText()) === dash.totals.in_progress &&
        Number(await tile("Review").innerText()) === dash.totals.review &&
        Number(await tile("Completed").innerText()) === dash.totals.completed,
      "the brief's totals match the server's",
    );
    await admin.click(".strip-item:has-text('Overdue tasks')");
    await admin.waitForURL("**/tasks?overdue=true");
    check.ok(
      (await listTotal(admin, dash.attention.overdue)) === dash.attention.overdue,
      "Overdue opens the overdue tasks, as many as it said",
    );
    await admin.goto(`${BASE}/home`);
    await admin.click(".strip-item:has-text('Blocked')");
    await admin.waitForURL("**/tasks?blocked=true&ongoing=true");
    check.ok(
      (await listTotal(admin, dash.attention.blocked)) === dash.attention.blocked &&
        (await admin.locator(".filter-chip:has-text('Ongoing projects only')").count()) === 1,
      "Blocked opens the blocked tasks of ongoing projects, as many as it said, with the filter shown",
    );
    await admin.goto(`${BASE}/home`);
    await admin.click(".strip-item:has-text('Open and unassigned')");
    await admin.waitForURL("**unassigned=true**");
    check.ok(
      (await listTotal(admin, dash.attention.unassigned)) === dash.attention.unassigned,
      "Open and unassigned opens those tasks, as many as it said",
    );
    await admin.goto(`${BASE}/home`);
    await admin.click(".home-totals a.stat:has(.stat-label:text-is('Todo'))");
    await admin.waitForURL("**/tasks?status=todo");
    check.ok(
      (await listTotal(admin, dash.totals.todo)) === dash.totals.todo,
      "the Todo total opens the todo tasks, as many as it said",
    );

    // the all-tasks list: a Blocked filter, and each row names its project
    await admin.click("label:has-text('Blocked only') input"); // the URL, not the box, holds the state
    await admin.waitForURL("**blocked=true**");
    const blockedTodo = (await api.get("/tasks?blocked=true&status=todo")).total;
    check.ok((await listTotal(admin, blockedTodo)) === blockedTodo, "Blocked only narrows the list (kept in the URL)");
    await admin.goto(`${BASE}/tasks?q=${s}`);
    await admin.waitForSelector(`td.hide-sm a:has-text('Late ${s}')`); // the Project column (phones show it under the title)
    check.ok(true, "the all-tasks list shows each task's project");

    // projects, worst first; the late one is off track; the table fits its panel
    await admin.goto(`${BASE}/home`);
    const ours = admin.locator(`section:has(#home-projects) tr:has-text('Late ${s}')`);
    await ours.first().waitFor();
    const fitsPanel = await admin.evaluate(() => {
      const wrap = document.querySelector("section:has(#home-projects) .table-wrap");
      return wrap.scrollWidth <= wrap.clientWidth;
    });
    await admin.setViewportSize({ width: 768, height: 1024 }); // a tablet held upright
    await admin.waitForTimeout(200);
    const fitsTablet = await admin.evaluate(() => {
      const wrap = document.querySelector("section:has(#home-projects) .table-wrap");
      return wrap.scrollWidth <= wrap.clientWidth;
    });
    await admin.setViewportSize({ width: 1280, height: 800 });
    check.ok(fitsPanel && fitsTablet, "the projects table fits its panel at 1280 and 768 px, every column visible");
    const rank = { "Off track": 0, "At risk": 1, "On track": 2, Paused: 3 }; // on hold after every ongoing one
    const order = (await admin.locator("section:has(#home-projects) .health-badge").allInnerTexts()).map(
      (t) => rank[t.trim()],
    );
    check.ok(
      (await ours.first().innerText()).includes("Off track") && order.every((r, i) => i === 0 || order[i - 1] <= r),
      "a project past its deadline with open work is off track, and projects are listed worst first",
    );

    // workload: over capacity is red, with words; the row opens exactly the work behind the hours
    const busyRow = admin.locator(`.load-list li:has-text('Busy ${s}')`);
    check.ok(
      (await busyRow.locator(".capacity-over").count()) === 1 && (await busyRow.innerText()).includes("4 / 1 h"),
      "someone with more due this week than their hours shows over capacity",
    );
    await busyRow.locator("a").first().click();
    await admin.waitForURL(`**assignee_id=${busy.id}**`);
    await admin.waitForSelector(`text=Too much ${s}`);
    check.ok(
      admin.url().includes(`due_by=${day(7)}`) &&
        (await listTotal(admin, 1)) === 1 &&
        (await api.get(`/tasks?assignee_id=${busy.id}`)).total === 2 && // the filter left one out
        (await admin.locator(".filter-chip:has-text('Due by')").count()) === 1,
      "a workload row opens that person's open work due this week, and the filter shows as a chip",
    );
    await admin.goto(`${BASE}/home`);

    // tasks by person: a segment opens that person's tasks of that status; and a table view
    const ashaCounts = dash.people.find((p) => p.id === asha.id);
    await admin.click(`.bar-list li:has(.bar-label:text-is('Asha Rao')) a.seg-todo`);
    await admin.waitForURL(`**/tasks?status=todo&assignee_id=${asha.id}`);
    check.ok(
      (await listTotal(admin, ashaCounts.todo)) === ashaCounts.todo,
      "a person's Todo segment opens their todo tasks, as many as it said",
    );
    await admin.goto(`${BASE}/home`);
    const byPerson = admin.locator("section.chart-panel:has(h2:text-is('Tasks by person'))");
    await byPerson.locator("button:has-text('Show as table')").click();
    const rows = await byPerson.locator("tbody tr").count();
    const unassignedRow = Object.values(dash.unassigned).some((count) => count > 0) ? 1 : 0;
    check.ok(
      rows === dash.people.length + unassignedRow &&
        (await byPerson.locator("button:has-text('Show as chart')").count()) === 1,
      "Show as table gives the same split as a table: a row per person, and Unassigned",
    );
    await admin.screenshot({ path: `${SHOTS}home.png`, fullPage: true });

    // a former member's row is marked, and the list it opens names them in the filter
    await byPerson.locator("button:has-text('Show as chart')").click();
    const goneRow = admin.locator(`.bar-list li:has(.bar-name:has-text('Gone ${s}'))`);
    check.ok(
      (await goneRow.locator(".bar-flag").innerText()).includes("deactivated"),
      "someone deactivated who holds tasks gets a row, marked as deactivated",
    );
    await goneRow.locator("a.seg-completed").click();
    await admin.waitForURL("**status=completed**");
    await admin.waitForSelector(`text=Finished before leaving ${s}`);
    // the people list loads on its own; wait until the filter has the former member's option
    await admin
      .waitForSelector(`select[aria-label=Assignee] option:has-text('Gone ${s}')`, { state: "attached" })
      .catch(() => {});
    const chosen = await admin.locator("select[aria-label=Assignee] option:checked").innerText();
    check.ok(
      chosen.includes(`Gone ${s}`) && chosen.includes("deactivated"),
      "the list a former member's row opens shows them in the Assignee filter, not 'Anyone'",
    );

    // a project's Overview: first tab, health in the summary, burnup with a table, people links
    await admin.goto(`${BASE}/projects/${late.id}`);
    await admin.waitForSelector("[role=tab]");
    const tabs = await admin.locator("[role=tab]").allInnerTexts();
    await admin.focus("[role=tab][aria-selected=true]");
    await admin.keyboard.press("ArrowLeft");
    await admin.waitForURL("**view=overview**");
    check.ok(tabs[0].trim() === "Overview", "Overview is the first tab, and the arrow keys reach it");
    await admin.waitForSelector(".burnup svg[role=img]");
    check.ok(
      (await admin.locator(".project-summary .health-badge").innerText()).includes("Off track") &&
        (await admin.locator(".burnup svg").getAttribute("aria-label")).includes("Completed 5 h of 19 h"), // 4 + 1 done; 6 + 2 + 4 + 2 open
      "the summary shows the project's health, and the burnup sums its hours",
    );
    const marks = await admin.locator(".burnup svg text").allTextContents(); // SVG text has no innerText
    check.ok(
      marks.some((t) => t.startsWith("Deadline")) && marks.some((t) => t.startsWith("Today")),
      "a deadline that has passed is labelled on the burnup, and so is today",
    );
    const burnupPanel = admin.locator("section.chart-panel:has(h2:text-is('Completed over time'))");
    await burnupPanel.locator("button:has-text('Show as table')").click();
    check.ok(
      (await burnupPanel.locator("tbody tr").count()) === 11,
      "the burnup's table has a row for each day since the start",
    );
    await admin.click(`.bar-list li:has(.bar-label:text-is('Asha Rao')) a.seg-todo`);
    await admin.waitForURL(`**/projects/${late.id}?status=todo&assignee_id=${asha.id}`);
    await admin.waitForSelector(`text=Open part ${s}`);
    check.ok((await listTotal(admin, 1)) === 1, "a segment on the overview opens that person's tasks in the project");
    await admin.goto(`${BASE}/projects/${late.id}?view=overview`);
    await admin.waitForSelector(`.due-list >> text=Nobody's part ${s}`);
    check.ok(true, "Due in the next 7 days lists the open task due in 3 days");

    // Clear filters clears every filter, Blocked only included
    await admin.goto(`${BASE}/projects/${late.id}?blocked=true&q=nothing-matches-this`);
    await admin.click("button:has-text('Clear filters')");
    await admin.waitForURL((url) => !url.search.includes("q="));
    check.ok(!admin.url().includes("blocked"), "Clear filters on a project clears Blocked only too");

    // employees: no Home or all-tasks list; their overview covers their own tasks
    const employee = await signIn(browser, EMPLOYEE);
    await employee.goto(`${BASE}/home`);
    await employee.waitForURL("**/my-work");
    await employee.goto(`${BASE}/tasks`);
    await employee.waitForURL("**/my-work");
    check.ok(
      (await employee.locator(".sidebar-nav a:has-text('Home'), .sidebar-nav a:has-text('Tasks')").count()) === 0,
      "employees have no Home or Tasks page, and those links send them to My work",
    );
    await employee.goto(`${BASE}/projects/${late.id}?view=overview`);
    await employee.waitForSelector(".bar-list");
    check.ok(
      (await employee.locator(".bar-list .bar-name").allInnerTexts()).join() === "Asha Rao",
      "an employee's overview shows only their own tasks",
    );
    await employee.context().close();

    // phones: Home and the overview fit, with 40 px controls
    await admin.setViewportSize({ width: 390, height: 800 });
    for (const path of ["/home", `/projects/${late.id}?view=overview`, `/tasks?q=${s}`]) {
      await admin.goto(`${BASE}${path}`);
      await admin.waitForSelector(".chart-panel, tbody tr");
      await admin.waitForTimeout(200);
      const fits = await admin.evaluate(
        () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
      );
      if (path === "/home") {
        // lengths still compare people: a bar's width follows its total, not its number of segments
        const bars = await admin.evaluate(() =>
          [...document.querySelectorAll(".bar-list li")]
            .filter((li) => li.querySelector(".status-bar-track")) // people with no tasks have no bar
            .map((li) => {
              const track = li.querySelector(".status-bar-track");
              return {
                total: Number(li.querySelector(".bar-total").textContent),
                width: track.getBoundingClientRect().width,
                inside: track.scrollWidth <= track.clientWidth + 1,
              };
            }),
        );
        const top = bars.reduce((a, b) => (b.total > a.total ? b : a));
        const proportional = bars.every(
          (b) => b.inside && Math.abs(b.width / top.width - Math.max(b.total / top.total, 0.08)) < 0.06,
        );
        check.ok(proportional, "on a phone each person's bar stays in proportion to their total");
        const gone = await admin.evaluate((name) => {
          const row = [...document.querySelectorAll(".bar-list li")].find((li) => li.textContent.includes(name));
          const bar = row?.querySelector(".status-bar");
          return {
            label: row?.querySelector(".bar-label").getBoundingClientRect().width ?? 0,
            stacked:
              row?.querySelector(".bar-flag").getBoundingClientRect().top >=
              row?.querySelector(".bar-label").getBoundingClientRect().bottom - 1,
            role: bar?.getAttribute("role"),
            described: bar?.getAttribute("aria-label")?.includes("completed"),
          };
        }, `Gone ${s}`);
        check.ok(
          gone.label >= 48 && gone.stacked,
          "on a phone a deactivated person's name stays readable, its marker under it",
        );
        check.ok(
          gone.role === "img" && gone.described,
          "on a phone a bar with no links is an image whose label gives the split",
        );
      }
      if (path.includes("overview")) {
        const labelsInside = await admin.evaluate(() => {
          const svg = document.querySelector(".burnup svg").getBoundingClientRect();
          return [...document.querySelectorAll(".burnup svg text")].every((t) => {
            const box = t.getBoundingClientRect();
            return box.left >= svg.left - 1 && box.right <= svg.right + 1;
          });
        });
        check.ok(labelsInside, "on a phone every burnup label sits inside the chart");
      }
      const small = await smallTargets(admin);
      check.ok(
        fits && small.length === 0,
        `on a phone ${path.split("?")[0]} fits and every control is 40 px ${small.join(", ")}`,
      );
    }
    await admin.screenshot({ path: `${SHOTS}overview-phone.png`, fullPage: true });
  } finally {
    // even after a failure, so crashed runs don't pile up on the dev database's Home
    if (late) await api.delete(`/projects/${late.id}`);
    if (busy) await api.patch(`/users/${busy.id}`, { is_active: false });
    await admin.context().close();
  }
}
