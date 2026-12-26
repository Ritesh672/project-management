// Lists longer than a page, the URL keeping the page, and pages that point past the end.
import { ADMIN, apiOf, newProject, signIn, stamp, BASE } from "../lib.mjs";

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const project = await newProject(api, `Paging ${stamp()}`);
  for (let i = 1; i <= 60; i++) {
    await api.post(`/projects/${project.id}/tasks`, {
      title: i === 7 ? "Needle task" : `Task ${i}`,
      estimate_hours: 1.5,
    });
  }
  const url = `${BASE}/projects/${project.id}`;

  await admin.goto(url);
  await admin.waitForSelector("text=Showing 1–50 of 60");
  await admin.click(".pager button:has-text('Next')");
  await admin.waitForSelector("text=Showing 51–60 of 60");
  check.ok(admin.url().includes("page=2"), "page 2 is kept in the URL");
  check.ok(await admin.locator(".pager button:has-text('Next')").isDisabled(), "Next is disabled on the last page");

  await admin.fill("input[aria-label='Search tasks']", "needle");
  await admin.waitForSelector("text=Showing 1–1 of 1");
  check.ok(!admin.url().includes("page="), "a new search starts at page 1");

  await admin.fill("input[aria-label='Search tasks']", "zzz-nothing");
  await admin.waitForSelector("text=No tasks match these filters.");
  await admin.click("button:has-text('Clear filters')");
  await admin.waitForSelector("text=Showing 1–50 of 60");
  check.ok(
    (await admin.inputValue("input[aria-label='Search tasks']")) === "",
    "Clear filters also empties the search box",
  );

  await admin.goto(`${url}?page=9`);
  await admin.waitForSelector("text=Showing 51–60 of 60");
  check.ok(admin.url().includes("page=2"), "an old ?page=9 link lands on the last page");

  await admin.goto(`${url}?page=2e17`);
  await admin.waitForSelector("text=Showing 1–50 of 60");
  check.ok(true, "a nonsense page number falls back to page 1");

  await api.delete(`/projects/${project.id}`);
}
