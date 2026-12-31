// T42: files on a task and on a project. Asha adds an image to her task by keyboard, previews and
// deletes it, and downloads a PDF; refusals (a renamed PDF, too large, empty, no connection) say why;
// a refused delete says so too, nothing said is lost or said twice; an upload outlives its closed
// dialog, but not the person who signs out; Ravi reads her files but can't add; paused, completed and
// archived projects; the limit of 20; a phone. The files are made here: none is in the repository.
import { readFileSync } from "node:fs";

import {
  ADMIN,
  BASE,
  EMPLOYEE,
  PASSWORD,
  SHOTS,
  apiOf,
  focused,
  newProject,
  png,
  signIn,
  smallTargets,
  stamp,
} from "../lib.mjs";

const RAVI = "ravi@example.com";
const MB = 1024 * 1024;

const PNG = png(640, 400);
const PDF = Buffer.from("%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n");
const image = (name) => ({ name, mimeType: "image/png", buffer: PNG });
const pdf = (name) => ({ name, mimeType: "application/pdf", buffer: PDF });

const waits = (state) => (locator, timeout = 8000) =>
  locator
    .waitFor({ state, timeout })
    .then(() => true)
    .catch(() => false);
const appears = waits("visible");
const goes = waits("detached");
const fitsWidth = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

const box = (page) => page.locator("section[aria-label=Attachments]");
const input = (page) => box(page).locator("input[type=file]");
const row = (page, name) => box(page).locator(`.file-list li:has-text('${name}')`);
const refusal = (page) => box(page).locator(".banner-error");
const said = (page, words) => box(page).locator(`[role=status]:has-text('${words}')`);
const heard = (page, words) => said(page, words).waitFor({ state: "attached", timeout: 8000 }).then(() => true, () => false);
const isUpload = (request) => request.method() === "POST" && request.url().endsWith("/attachments");

/** Answers the next question the page asks and gives back its words. */
const answer = (page, accept) =>
  new Promise((resolve) =>
    page.once("dialog", async (dialog) => {
      await (accept ? dialog.accept() : dialog.dismiss());
      resolve(dialog.message());
    }),
  );

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const people = (await api.get("/users")).items;
  const asha = people.find((p) => p.email === EMPLOYEE);
  const ravi = people.find((p) => p.email === RAVI);
  const s = stamp();
  const project = await newProject(api, `Files ${s}`);
  try {
    await checks(browser, check, { admin, api, asha, ravi, s, project });
  } finally {
    await api.delete(`/projects/${project.id}`); // also when a check crashed halfway
    for (const context of browser.contexts()) await context.close();
  }
}

async function checks(browser, check, { admin, api, asha, ravi, s, project }) {
  const add = (title, person) => api.post(`/projects/${project.id}/tasks`, { title: `${title} ${s}`, assignee_id: person.id });
  const task = await add("Draw the login page", asha);
  await add("Write the copy", ravi); // makes Ravi a member
  const home = `${BASE}/projects/${project.id}`;
  const open = async (page, id = task.id) => {
    await page.goto(`${home}?task=${id}`);
    await box(page).locator("h3").waitFor();
    await goes(box(page).locator(".comment-skeleton"));
  };
  const overview = async (page) => {
    await page.goto(`${home}?view=overview`);
    await box(page).locator("h2").waitFor();
    await goes(box(page).locator(".comment-skeleton"));
  };
  /** From the list on screen: no reload, so the app keeps what it has in memory. */
  const reopen = async (page) => {
    await page.locator(`#content button:has-text('${task.title}')`).first().click();
    await box(page).locator("h3").waitFor();
    await goes(box(page).locator(".comment-skeleton"));
  };
  const close = (page) => page.locator("dialog[open] .form-actions button:has-text('Close')").click();
  /** Straight to the API, for files a check only needs to be there. */
  const attach = async (page, where, file) => {
    const response = await page.request.post(`${BASE}/api${where}/attachments`, { multipart: { file } });
    if (response.status() !== 201) throw new Error(`upload to ${where} -> ${response.status()}`);
    return response.json();
  };

  const owner = await signIn(browser, EMPLOYEE);
  const colleague = await signIn(browser, RAVI);
  let sent = 0;
  let pickers = 0;
  owner.on("filechooser", () => (pickers += 1)); // from the start: Playwright only catches a picker once someone listens
  owner.on("request", (request) => (sent += isUpload(request) ? 1 : 0));

  // ---------- add an image, by keyboard ----------
  await open(owner);
  check.ok(
    (await focused(owner)).tag === "DIALOG" && (await box(owner).innerText()).includes("No files yet."),
    "a task without files says so, and opening it doesn't jump to Choose file",
  );
  await owner.locator("dialog[open] .form-actions button:has-text('Close')").focus();
  await owner.keyboard.press("Tab");
  check.ok(
    await input(owner).evaluate(
      (el) => el === document.activeElement && getComputedStyle(el.closest("label")).boxShadow !== "none",
    ),
    "Tab reaches Choose file, and its button shows the focus ring",
  );
  let release;
  const held = () =>
    new Promise((resolve) => {
      release = resolve;
    });
  let gate = held();
  await owner.route("**/attachments", async (route) => {
    if (isUpload(route.request())) await gate;
    await route.continue();
  });
  const picking = owner.waitForEvent("filechooser");
  await owner.keyboard.press("Enter");
  const picker = await picking;
  check.ok(
    (await input(owner).getAttribute("accept")) === "image/png,image/jpeg,image/gif,image/webp,application/pdf",
    "Enter opens the file picker, which offers images and PDFs",
  );
  const mockup = `Login mockup ${s}.png`;
  await picker.setFiles(image(mockup));
  check.ok(
    (await appears(said(owner, `Uploading "${mockup}"`))) &&
      (await box(owner).locator("label:has-text('Uploading…')").count()) === 1,
    "while it uploads, the button and a line under it say so",
  );
  await input(owner).setInputFiles(image(mockup));
  await owner.locator(".file-button").click();
  await owner.waitForTimeout(500); // a second picker would have opened by now
  release();
  await row(owner, mockup).first().waitFor();
  check.ok(
    sent === 1 && pickers === 1 && (await row(owner, mockup).count()) === 1,
    "the same file can't be sent twice, and the picker stays shut until the upload is done",
  );
  const line = await row(owner, mockup).innerText();
  check.ok(
    line.includes(`PNG, ${Math.round(PNG.length / 1024)} KB`) && line.includes(asha.name) && /20\d\d at \d\d:\d\d/.test(line),
    "the list shows its name, type, size, who added it and when",
  );
  check.ok(
    (await heard(owner, `"${mockup}" added.`)) && (await input(owner).evaluate((el) => el === document.activeElement)),
    "the upload is announced, and focus stays on Choose file",
  );

  // ---------- preview and delete ----------
  await box(owner).locator(`[aria-label='Preview ${mockup}']`).focus();
  await owner.keyboard.press("Enter");
  const preview = owner.locator("dialog[open] .preview img");
  await owner.waitForFunction(() => document.querySelector(".preview img")?.naturalWidth > 0).catch(() => {});
  check.ok(
    (await preview.evaluate((el) => el.naturalWidth)) === 640 &&
      /\/api\/attachments\/\d+\/file$/.test(await preview.getAttribute("src")) &&
      (await goes(owner.locator(".preview [role=status]"))),
    "its name opens the image itself, from the server and not a blob address",
  );
  await owner.screenshot({ path: `${SHOTS}attachments-preview-1280.png` });
  await owner.keyboard.press("Escape");
  check.ok(
    (await goes(preview)) &&
      (await box(owner).count()) === 1 &&
      (await focused(owner)).text === mockup,
    "Escape closes only the preview, and focus returns to the file's name",
  );
  const remove = box(owner).locator(`[aria-label='Delete ${mockup}']`);
  let asked = answer(owner, false);
  await remove.click();
  check.ok(
    (await asked).includes(mockup) && (await row(owner, mockup).count()) === 1,
    "Delete asks first, by the file's name, and No keeps it",
  );
  asked = answer(owner, true);
  await remove.click();
  await asked;
  check.ok(
    (await goes(row(owner, mockup))) &&
      (await heard(owner, `"${mockup}" deleted.`)) &&
      (await focused(owner)).text.startsWith("Attachments"),
    "Yes removes it, says so, and leaves focus on the heading",
  );

  // ---------- a PDF downloads ----------
  const brief = `Résumé & notes ${s}.pdf`;
  await input(owner).setInputFiles(pdf(brief));
  await row(owner, `${s}.pdf`).waitFor();
  const [download] = await Promise.all([
    owner.waitForEvent("download"),
    row(owner, `${s}.pdf`).locator("a").click(),
  ]);
  check.ok(
    readFileSync(await download.path()).equals(PDF) &&
      download.suggestedFilename() === brief &&
      owner.url().startsWith(home),
    "a PDF downloads whole, under its own name, and the app stays put",
  );

  // ---------- refused, and said plainly ----------
  sent = 0;
  const serverSays = owner.waitForResponse((r) => isUpload(r.request()));
  await input(owner).setInputFiles({ name: "renamed.png", mimeType: "image/png", buffer: PDF });
  const answered = await serverSays;
  const { error } = await answered.json();
  await refusal(owner).waitFor();
  check.ok(
    answered.status() === 415 &&
      (await refusal(owner).innerText()) === `"renamed.png" wasn't added. ${error.message}` &&
      (await row(owner, "renamed.png").count()) === 0,
    "a PDF renamed to .png is refused by name, in the server's own words",
  );
  const again = owner.waitForResponse((r) => isUpload(r.request()));
  await input(owner).setInputFiles({ name: "renamed.png", mimeType: "image/png", buffer: PDF });
  await again;
  // a browser stays silent when the chosen file is the one the input still holds
  check.ok(
    sent === 2 && (await input(owner).inputValue()) === "" && (await appears(refusal(owner))),
    "the same file can be chosen again after a refusal",
  );
  await input(owner).setInputFiles({ name: "huge.png", mimeType: "image/png", buffer: Buffer.alloc(10 * MB + 1, 1) });
  const tooLarge = await appears(refusal(owner).filter({ hasText: `"huge.png" is over 10 MB` }));
  await input(owner).setInputFiles({ name: "nothing.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(0) });
  const empty = await appears(refusal(owner).filter({ hasText: `"nothing.pdf" is empty` }));
  check.ok(
    tooLarge && empty && sent === 2 && (await refusal(owner).count()) === 1,
    "one byte over 10 MB and an empty file are refused in the browser, before anything is sent",
  );
  await owner.route("**/attachments", (route) =>
    isUpload(route.request())
      ? route.fulfill({
          status: 413,
          json: { error: { code: "file_too_large", message: "Too large for nginx.", details: null, request_id: "x" } },
        })
      : route.fallback(),
  );
  await input(owner).setInputFiles(image("measured-elsewhere.png"));
  check.ok(await appears(refusal(owner).filter({ hasText: "Too large for nginx." })), "a 413 from the server is shown too");
  await owner.unrouteAll({ behavior: "wait" });
  await owner.context().setOffline(true);
  await input(owner).setInputFiles(image("offline.png"));
  const noAnswer = await appears(refusal(owner).filter({ hasText: "The server can't be reached." }));
  await owner.context().setOffline(false);
  await input(owner).setInputFiles(image("offline.png"));
  check.ok(
    noAnswer && (await appears(row(owner, "offline.png"))) && (await goes(refusal(owner))),
    "offline the upload fails at once and says so, and choosing it again works",
  );

  // ---------- closing while a file is on its way ----------
  gate = held();
  await owner.route("**/attachments", async (route) => {
    if (isUpload(route.request())) await gate;
    await route.continue();
  });
  await input(owner).setInputFiles({ name: "late.png", mimeType: "image/png", buffer: PDF });
  await appears(said(owner, "Uploading"));
  asked = answer(owner, false);
  await owner.locator("dialog[open] .form-actions button:has-text('Close')").click();
  check.ok(
    (await asked).includes(`"late.png" is still uploading.`) && (await box(owner).count()) === 1,
    "closing the task while a file is on its way asks first",
  );
  asked = answer(owner, true);
  await owner.locator("dialog[open] .form-actions button:has-text('Close')").click();
  await asked;
  await goes(box(owner));
  const finished = owner.waitForResponse((r) => isUpload(r.request()));
  release();
  await finished;
  await reopen(owner);
  check.ok(
    await appears(refusal(owner).filter({ hasText: `"late.png" wasn't added.` })),
    "a refusal that came after closing is there when the task is opened again",
  );
  await owner.unrouteAll({ behavior: "wait" });
  await close(owner);
  await goes(box(owner));
  await reopen(owner);
  await owner.waitForTimeout(300);
  check.ok((await refusal(owner).count()) === 0, "once read, it doesn't come back the next time");

  // ---------- a delete that is refused, and one at a time ----------
  let deletes = 0;
  gate = held();
  await owner.route(/\/api\/attachments\/\d+$/, async (route) => {
    deletes += 1;
    await gate;
    await route.fulfill({
      status: 409,
      json: { error: { code: "conflict", message: "Paused just now.", details: null, request_id: "x" } },
    });
  });
  const askToDelete = async (name) => {
    asked = answer(owner, true);
    await box(owner).locator(`[aria-label='Delete ${name}']`).click();
    await asked;
  };
  const spoken = async () => (await box(owner).locator("[role=status]").allTextContents()).join(" ");
  await input(owner).setInputFiles(image("kept.png"));
  await heard(owner, `"kept.png" added.`);
  await askToDelete("offline.png");
  await owner.waitForTimeout(200);
  check.ok(!(await spoken()).includes("added"), "a delete that starts doesn't have the last upload announced again");
  let questions = 0;
  const count = (dialog) => {
    questions += 1;
    return dialog.accept();
  };
  owner.on("dialog", count);
  await box(owner).locator("[aria-label='Delete kept.png']").click();
  await owner.waitForTimeout(300);
  owner.off("dialog", count);
  check.ok(questions === 0 && deletes === 1, "a second delete waits until the first is done");
  await input(owner).setInputFiles({ name: "nothing.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(0) });
  await appears(refusal(owner).filter({ hasText: `"nothing.pdf" is empty` }));
  release();
  const notDeleted = refusal(owner).filter({ hasText: `"offline.png" wasn't deleted. Paused just now.` });
  check.ok(
    (await appears(notDeleted)) && (await row(owner, "offline.png").count()) === 1,
    "a refused delete says so by the file's name, also when a file was chosen meanwhile",
  );
  gate = held();
  await askToDelete("offline.png");
  await close(owner);
  await goes(box(owner));
  release();
  await owner.waitForTimeout(500);
  await reopen(owner);
  check.ok(await appears(notDeleted), "and when the task was closed meanwhile, on opening it again");
  await owner.unrouteAll({ behavior: "wait" });
  gate = held();
  await owner.route("**/attachments", async (route) => {
    if (isUpload(route.request())) await gate;
    await route.continue();
  });
  await input(owner).setInputFiles(image("meanwhile.png"));
  await appears(said(owner, "Uploading"));
  await askToDelete("kept.png");
  const saidDeleted = await heard(owner, `"kept.png" deleted.`);
  release();
  check.ok(
    saidDeleted && (await heard(owner, `"meanwhile.png" added.`)),
    "a file deleted during an upload is announced, and then the upload",
  );
  await owner.unrouteAll({ behavior: "wait" });

  // ---------- the next person in the same tab ----------
  const shared = await signIn(browser, EMPLOYEE);
  await open(shared);
  gate = held();
  await shared.route("**/attachments", async (route) => {
    if (isUpload(route.request())) await gate;
    await route.continue();
  });
  await input(shared).setInputFiles({ name: "private.png", mimeType: "image/png", buffer: PDF });
  await appears(said(shared, "Uploading"));
  asked = answer(shared, true);
  await close(shared);
  await asked;
  const refusedLate = shared.waitForResponse((r) => isUpload(r.request()));
  release();
  await refusedLate;
  await shared.click("button[aria-label='Sign out']");
  await shared.waitForURL("**/login");
  await shared.fill("input[type=email]", ADMIN);
  await shared.fill("input[type=password]", PASSWORD);
  await shared.click("button:has-text('Sign in')");
  await shared.locator(`.sidebar a:has-text('${project.name}')`).click(); // no reload: the tab's memory is what counts
  await reopen(shared);
  await row(shared, "offline.png").waitFor();
  check.ok(
    (await refusal(shared).count()) === 0 && !(await box(shared).innerText()).includes("private.png"),
    "after signing out, the next person who opens the task sees nothing of the last one's upload",
  );

  // ---------- who may add and delete ----------
  await open(colleague);
  const theirs = await box(colleague).innerText();
  check.ok(
    (await row(colleague, "offline.png").count()) === 1 &&
      (await input(colleague).count()) === 0 &&
      (await box(colleague).locator(".file-delete").count()) === 0 &&
      theirs.includes(`Only ${asha.name} or an admin can add files.`),
    "a colleague sees the files of a task that isn't theirs, with no Choose file and no Delete",
  );
  await box(colleague).locator("[aria-label='Preview offline.png']").click();
  check.ok(
    await colleague
      .waitForFunction(() => document.querySelector(".preview img")?.naturalWidth > 0)
      .then(() => true, () => false),
    "and can preview them",
  );
  await open(admin);
  check.ok(
    (await input(admin).count()) === 1 && (await box(admin).locator(".file-delete").count()) === 3,
    "an admin can add files to anyone's task and delete anyone's",
  );

  // ---------- the project's own files ----------
  await overview(colleague);
  check.ok(
    (await box(colleague).innerText()).includes("No files yet.") && (await row(colleague, "offline.png").count()) === 0,
    "a project's Overview has its own files, without its tasks'",
  );
  await input(colleague).setInputFiles(pdf("Kick-off notes.pdf"));
  await row(colleague, "Kick-off notes.pdf").waitFor();
  await overview(owner);
  check.ok(
    (await box(colleague).locator(".file-delete").count()) === 1 &&
      (await row(owner, "Kick-off notes.pdf").count()) === 1 &&
      (await input(owner).count()) === 1 &&
      (await box(owner).locator(".file-delete").count()) === 0,
    "any member adds one, everyone in the project sees it, and only who added it (or an admin) can delete it",
  );

  // ---------- loading fails, and an image that has gone ----------
  await owner.route("**/attachments", (route) =>
    route.fulfill({ status: 500, json: { error: { code: "internal_error", message: "Something went wrong.", details: null, request_id: "x" } } }),
  );
  await owner.goto(`${home}?view=overview`);
  const failed = await appears(refusal(owner).filter({ hasText: "Something went wrong." }), 15000);
  await owner.unrouteAll({ behavior: "wait" });
  await refusal(owner).locator("button:has-text('Try again')").click();
  check.ok(failed && (await appears(row(owner, "Kick-off notes.pdf"))), "a list that fails to load says so, and Try again loads it");
  const gone = await attach(admin, `/projects/${project.id}`, image("gone.png"));
  await overview(owner);
  await api.delete(`/attachments/${gone.id}`);
  await box(owner).locator("[aria-label='Preview gone.png']").click();
  check.ok(
    await appears(owner.locator(".preview .banner-error:has-text(\"This image can't be shown.\")")),
    "previewing an image someone has just deleted says so",
  );

  // ---------- twenty files ----------
  const crowded = await add("Collect the photos", asha);
  for (let i = 1; i <= 19; i += 1) await attach(owner, `/tasks/${crowded.id}`, image(`Photo ${i}.png`));
  await open(owner, crowded.id);
  await input(owner).focus();
  await input(owner).setInputFiles(image("Photo 20.png"));
  await row(owner, "Photo 20.png").waitFor();
  check.ok(
    (await goes(input(owner))) &&
      (await box(owner).innerText()).includes("This task has 20 files, the most it can hold.") &&
      (await focused(owner)).text.startsWith("Attachments"),
    "with the 20th file, a sentence replaces Choose file and focus moves to the heading",
  );
  asked = answer(owner, true);
  await box(owner).locator("[aria-label='Delete Photo 20.png']").click();
  await asked;
  check.ok(await input(owner).waitFor({ state: "attached", timeout: 8000 }).then(() => true, () => false), "and it comes back after a delete");

  // ---------- a phone, with a name as long as they get ----------
  const long = `Final_version_${"of_the_wireframes_".repeat(12)}v2.png`;
  await attach(owner, `/tasks/${task.id}`, image(long));
  await owner.setViewportSize({ width: 390, height: 800 });
  await open(owner);
  const narrow = await owner.evaluate(() => {
    const body = document.querySelector("dialog[open] .modal-body");
    const short = [...document.querySelectorAll(".attachments :is(.file-button, .file-name, .file-delete)")].filter(
      (el) => el.getBoundingClientRect().height < 40,
    );
    return { fits: body.scrollWidth <= body.clientWidth, short: short.length };
  });
  check.ok(narrow.fits && narrow.short === 0, "at 390 px a long name wraps, nothing scrolls sideways, and every control is 40 px");
  await box(owner).scrollIntoViewIfNeeded();
  await owner.screenshot({ path: `${SHOTS}attachments-task-390.png` });
  await box(owner).locator(`[aria-label='Preview ${long}']`).click();
  await owner.waitForFunction(() => document.querySelector(".preview img")?.naturalWidth > 0).catch(() => {});
  check.ok(
    await owner.evaluate(() => {
      const body = document.querySelector("dialog[open] .preview").closest(".modal-body");
      return body.scrollWidth <= body.clientWidth && document.querySelector(".preview img").clientWidth <= 390;
    }),
    "and the preview fits the phone",
  );
  await owner.screenshot({ path: `${SHOTS}attachments-preview-390.png` });
  const above = await owner.evaluate(() => {
    const head = document.querySelector("dialog[open] .preview").closest(".modal-body").querySelector(".modal-head");
    return head.querySelector("button").getBoundingClientRect().top - head.getBoundingClientRect().top;
  });
  check.ok(above === 0, "its close button stays at the top, beside the first line of a long name");
  await overview(owner);
  const small = await smallTargets(owner);
  check.ok((await fitsWidth(owner)) && small.length === 0, `the project's files fit a phone${small.length ? `: ${small}` : ""}`);
  await owner.setViewportSize({ width: 1280, height: 900 });

  // ---------- paused, completed, archived ----------
  const calm = async (page) => (await input(page).count()) === 0 && (await box(page).locator(".file-delete").count()) === 0;
  await api.post(`/projects/${project.id}/pause`);
  await open(owner);
  check.ok(
    (await calm(owner)) &&
      (await row(owner, "offline.png").count()) === 1 &&
      (await box(owner).innerText()).includes("This project is paused, so only admins can add or remove files until it resumes."),
    "in a paused project an employee still sees their files, but can't add or delete",
  );
  await overview(owner);
  const ownPaused = (await calm(owner)) && (await row(owner, "Kick-off notes.pdf").count()) === 1;
  await overview(admin);
  check.ok(ownPaused && (await input(admin).count()) === 1, "the same for the project's own files, and admins still can");
  await api.post(`/projects/${project.id}/resume`);
  await api.post(`/projects/${project.id}/complete`);
  await open(owner);
  check.ok(
    (await calm(owner)) && (await box(owner).innerText()).includes("This project is completed, so only admins"),
    "a completed project says the same",
  );
  await api.post(`/projects/${project.id}/archive`);
  await overview(admin);
  const adminSees = (await row(admin, "Kick-off notes.pdf").count()) === 1 && (await calm(admin));
  await open(admin);
  check.ok(
    adminSees && (await calm(admin)) && (await box(admin).innerText()).includes("until it's restored"),
    "in an archived project nobody adds or deletes, and the files still show",
  );
  await api.post(`/projects/${project.id}/restore`);

  // ---------- deleting the task ----------
  const missed = [];
  admin.on("response", (r) => r.url().includes("/attachments") && r.status() === 404 && missed.push(r.url()));
  await open(admin);
  asked = answer(admin, true);
  await admin.locator("dialog[open] .form-actions button:has-text('Delete')").click();
  await asked;
  check.ok(
    (await goes(admin.locator("dialog[open]"))) && missed.length === 0,
    "deleting the task closes it without asking for its files again",
  );
}
