// Only active admins manage projects: hand a project over before demoting its manager.
import { ADMIN, BASE, apiOf, newProject, signIn, stamp } from "../lib.mjs";

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const me = await api.get("/auth/me");
  const lead = (
    await api.post("/users", {
      name: "Dev Lead",
      email: `lead${stamp()}@example.com`,
      role: "admin",
      weekly_capacity_hours: 40,
    })
  ).user;
  const project = await newProject(api, `Handover ${stamp()}`, { manager_id: lead.id });

  const demote = { role: "employee", job_role: "QA engineer" };
  const blocked = await api.raw("PATCH", `/users/${lead.id}`, demote);
  check.ok(blocked.status() === 409, "demoting someone who manages a project is refused with 409");

  await admin.goto(`${BASE}/projects/${project.id}`);
  await admin.click("button:has-text('Edit')");
  await admin.waitForSelector("label:has-text('Manager') option:has-text('(you)')", { state: "attached" });
  check.ok(
    (await admin.inputValue("label:has-text('Manager') select")) === String(lead.id),
    "the manager picker starts on the current manager",
  );
  await admin.selectOption("label:has-text('Manager') select", String(me.id));
  await admin.click("button:has-text('Save')");
  await admin.waitForSelector(`text=managed by ${me.name}`);
  check.ok(true, "the project is handed over in the form");

  const now = await api.raw("PATCH", `/users/${lead.id}`, demote);
  check.ok(now.status() === 200, "after the handover the old manager can be demoted");

  await admin.goto(`${BASE}/projects`);
  await admin.click("button:has-text('New project')");
  await admin.waitForSelector("label:has-text('Manager') option:has-text('(you)')", { state: "attached" });
  check.ok(
    (await admin.inputValue("label:has-text('Manager') select")) === String(me.id),
    "a new project defaults to you as manager",
  );

  await api.delete(`/projects/${project.id}`);
}
