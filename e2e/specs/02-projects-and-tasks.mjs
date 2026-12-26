// The brief: create a project and tasks, filter, sort, and what each role may do.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, signIn, stamp } from "../lib.mjs";

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const name = `Website ${stamp()}`;

  // create a project in the UI (admins land on Home, so go to Projects first)
  await admin.goto(`${BASE}/projects`);
  await admin.click("button:has-text('New project')");
  await admin.fill("label:has-text('Name') input", name);
  await admin.fill("label:has-text('Start') input", "2026-12-14");
  await admin.fill("label:has-text('Deadline') input", "2027-02-26");
  await admin.click("button:has-text('Create project')");
  await admin.waitForSelector(`h1:has-text('${name}')`);
  await admin.waitForSelector("text=No tasks yet.");
  check.ok(true, "a new project opens with an empty task list");
  const projectId = admin.url().split("/").pop();

  // add a task through the form
  await admin.click("button:has-text('Add task')");
  await admin.fill(".modal label:has-text('Title') input", "Build the login API");
  await admin.selectOption(".modal label:has-text('Assignee') select", String(asha.id));
  await admin.selectOption(".modal label:has-text('Priority') select", "high");
  await admin.fill(".modal label:has-text('Due date') input", "2020-01-08");
  await admin.click(".modal button:has-text('Add task')");
  await admin.waitForSelector("text=Build the login API");
  check.ok(true, "a task added through the form appears in the list");

  // more tasks through the API
  const add = (title, extra) => api.post(`/projects/${projectId}/tasks`, { title, ...extra });
  await add("Design the landing page", { priority: "low" });
  await add("Fix password reset email", { assignee_id: asha.id, priority: "medium" });
  await add("Write sign-up copy", { priority: "high", status: "completed" });
  await admin.reload();

  // overdue stat card filters the list, and the filter lives in the URL
  await admin.click("button.stat-button");
  await admin.waitForURL("**overdue=true**");
  await admin.waitForSelector("text=Showing 1–1 of 1");
  check.ok(true, "the Overdue card filters to the one late task, in the URL");
  await admin.screenshot({ path: `${SHOTS}project-overdue.png`, fullPage: true });

  // priority sort puts high first
  await admin.goto(`${BASE}/projects/${projectId}?sort=priority`);
  await admin.waitForSelector("text=Showing 1–4 of 4");
  const first = await admin.locator("table tbody tr").first().innerText();
  check.ok(/Build the login API|Write sign-up copy/.test(first), "priority sort puts a high-priority task first");

  // the employee sees only their own tasks, can't add, and can move their task
  const employee = await signIn(browser, EMPLOYEE);
  await employee.goto(`${BASE}/projects/${projectId}`);
  await employee.waitForSelector("text=These numbers cover your tasks in this project.");
  await employee.waitForSelector("text=Showing 1–2 of 2");
  check.ok(true, "the employee sees only their 2 tasks");
  check.ok((await employee.locator("button:has-text('Add task')").count()) === 0, "employees have no Add task button");
  await employee.click("button[aria-label^='Status of Fix password reset email']");
  await employee.click(".status-choices button:has-text('In progress')");
  await employee.waitForTimeout(500);
  await employee.reload();
  check.ok(
    (await employee.locator("button[aria-label^='Status of Fix password reset email']").innerText()).trim() ===
      "In progress",
    "an employee's status change is saved",
  );
  await employee.screenshot({ path: `${SHOTS}project-employee.png`, fullPage: true });

  await api.delete(`/projects/${projectId}`);
}
