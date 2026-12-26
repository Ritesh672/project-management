// The app shell from docs/DESIGN.md: sidebar by role, the phone drawer, the font, the sidebar's projects.
import { ADMIN, BASE, EMPLOYEE, apiOf, newProject, signIn, stamp } from "../lib.mjs";

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);
  const project = await newProject(api, `Shell ${stamp()}`);
  await api.post(`/projects/${project.id}/tasks`, { title: "Shell task", assignee_id: asha.id });

  // admins: Projects and People, and the latest projects
  await admin.goto(`${BASE}/projects`);
  const sidebar = admin.locator("aside.sidebar");
  await sidebar.locator("a:has-text('People')").waitFor(); // the shell draws once the user has loaded
  await sidebar.locator(`a:has-text('${project.name}')`).waitFor(); // and its list once projects have
  check.ok(
    (await sidebar.locator("a:has-text('Projects')").count()) >= 1 &&
      (await sidebar.locator("a:has-text('People')").count()) === 1,
    "the admin's sidebar has Projects and People",
  );
  await sidebar.locator(`a:has-text('${project.name}')`).click();
  await admin.waitForSelector(`h1:has-text('${project.name}')`);
  const active = await sidebar.locator(`a.active:has-text('${project.name}')`).count();
  check.ok(active === 1, "a project in the sidebar opens it and is marked as the current page");
  const font = await admin.evaluate(async () => {
    await document.fonts.ready;
    // document.fonts.check() says true even for a font the page never declared; look at the faces
    return [...document.fonts].some((f) => f.family.replace(/"/g, "") === "IBM Plex Sans" && f.status === "loaded");
  });
  check.ok(font, "IBM Plex Sans is loaded from the app itself");

  // employees: no People, their own projects
  const employee = await signIn(browser, EMPLOYEE);
  const theirs = employee.locator("aside.sidebar");
  await theirs.locator(`a:has-text('${project.name}')`).waitFor();
  check.ok((await theirs.locator("a:has-text('People')").count()) === 0, "employees have no People link");
  check.ok(
    (await theirs.locator(`a:has-text('${project.name}')`).count()) === 1,
    "employees see their projects in the sidebar",
  );

  // phones: a menu button opens the drawer; a tap outside or a navigation closes it
  await admin.setViewportSize({ width: 390, height: 800 });
  await admin.goto(`${BASE}/projects`);
  await admin.waitForSelector("button[aria-label='Open navigation']"); // the shell has drawn
  check.ok(!(await sidebar.isVisible()), "on a phone the sidebar starts closed");
  await admin.click("button[aria-label='Open navigation']");
  await sidebar.locator("a:has-text('People')").waitFor({ state: "visible" });
  await admin.mouse.click(370, 400); // the dimmed page beside the drawer
  await sidebar.waitFor({ state: "hidden" });
  await admin.click("button[aria-label='Open navigation']");
  await sidebar.locator("a:has-text('People')").click();
  await admin.waitForSelector("h1:has-text('People')");
  check.ok(!(await sidebar.isVisible()), "the drawer opens from the menu and closes on a tap outside or on navigation");
  await admin.click("button[aria-label='Open navigation']");
  await sidebar.locator("a:has-text('Projects')").waitFor({ state: "visible" });
  // focus moves on the next frame: wait for it rather than sampling once
  const focusWithin = (fn) =>
    admin
      .waitForFunction(fn, null, { timeout: 2000 })
      .then(() => true)
      .catch(() => false);
  const focusedInDrawer = await focusWithin(() => !!document.activeElement?.closest("aside.sidebar"));
  await admin.keyboard.press("Escape");
  await sidebar.waitFor({ state: "hidden" });
  const backOnToggle = await focusWithin(() => document.activeElement?.getAttribute("aria-controls") === "sidebar");
  check.ok(focusedInDrawer && backOnToggle, "the drawer takes focus when it opens; Escape closes it and returns focus");
  // tapping the link to the page already showing still closes the drawer
  await admin.click("button[aria-label='Open navigation']");
  await sidebar.locator("a:has-text('People')").click();
  await sidebar.waitFor({ state: "hidden" });
  const pageUsable = await admin.evaluate(() => !document.querySelector("main")?.inert);
  check.ok(pageUsable, "the current page's link closes the drawer and the page is usable again");
  // turning the phone sideways with the drawer open doesn't leave the page frozen
  await admin.click("button[aria-label='Open navigation']");
  await sidebar.locator("a:has-text('People')").waitFor({ state: "visible" });
  await admin.setViewportSize({ width: 844, height: 390 });
  await admin.waitForFunction(() => !document.querySelector("main")?.inert);
  check.ok(true, "rotating to landscape closes the drawer and frees the page");
  await admin.setViewportSize({ width: 1280, height: 900 });

  // deleting a project takes it out of the sidebar without a reload
  await admin.goto(`${BASE}/projects/${project.id}`);
  await admin.waitForSelector(`h1:has-text('${project.name}')`);
  admin.once("dialog", (d) => d.accept());
  await admin.click(".head-actions button:has-text('Delete')");
  await admin.waitForSelector("h1:has-text('Projects')");
  await sidebar.locator(`a:has-text('${project.name}')`).waitFor({ state: "detached", timeout: 5000 });
  check.ok(true, "a deleted project leaves the sidebar at once");
}
