// T18–T19: Plan with AI. seed-sample leaves a plan waiting for review on "Mobile app beta" (drafted
// by the real checks and allocator, no model call), so this spec reviews, re-plans and creates
// it. The tester runs without an AI key, so asking for a new plan, from a scope or a meeting,
// shows the "off" message; the other states are answered by hand.
import { ADMIN, BASE, EMPLOYEE, apiOf, focused, signIn, smallTargets } from "../lib.mjs";

// the shape Teams exports: a GUID cue id before each timing line, and </v>
const KICKOFF_VTT = `WEBVTT

91b3f3c3-44c6-4a8b-8c0a-add105d816bd/32-0
00:00:12.000 --> 00:00:16.000
<v Ravi Kumar>I'll take the onboarding screens, I can have them ready by Thursday.</v>
`;

/** A review row found by its title once, then by position: the title box may be edited. */
const row = async (page, title) => {
  const index = await page.$$eval(
    "input.plan-title",
    (inputs, wanted) => inputs.findIndex((i) => i.value === wanted),
    title,
  );
  return page.locator(".plan-row").nth(index);
};

export default async function (browser, check) {
  const admin = await signIn(browser, ADMIN);
  const api = apiOf(admin);
  const mobile = (await api.get("/projects?q=Mobile%20app%20beta")).items[0];
  const waiting = mobile && (await api.get(`/projects/${mobile.id}/plans`)).find((p) => p.status === "ready");
  check.ok(Boolean(waiting), "seed-sample left a plan waiting for review");
  if (!waiting) return;
  const asha = (await api.get("/users")).items.find((p) => p.email === EMPLOYEE);

  // the project page says a plan is waiting and links to it
  await admin.goto(`${BASE}/projects/${mobile.id}`);
  await admin.waitForSelector(".plan-banner");
  check.ok(
    (await admin.textContent(".plan-banner")).includes("A plan is ready to review."),
    "the project page says a plan is ready to review",
  );
  check.ok((await admin.locator("a:has-text('Plan with AI')").count()) === 1, "admins see Plan with AI");
  await admin.click(".plan-banner a");
  await admin.waitForSelector(".plan-review");

  // the review: steps, people, reasons, flags
  const total = waiting.draft.tasks.length;
  check.ok((await admin.locator(".plan-row").count()) === total, `every drafted task is listed (${total})`);
  check.ok((await admin.textContent(".plan-look")).includes("need a look"), "the review counts tasks that need a look");
  const listing = await row(admin, "Plan the store listing page");
  check.ok(
    !(await listing.locator(".plan-check input").isChecked()) &&
      (await listing.textContent()).includes('Looks like "Plan the store listing"'),
    "a task like one already on the project is unticked and says which",
  );
  const screenshots = await row(admin, "Design the store screenshots");
  check.ok(
    (await screenshots.textContent()).includes("No one in the team is a Designer") &&
      (await screenshots.locator(".plan-row-meta span").count()) === 1,
    "a role no one has is flagged once",
  );
  const onboarding = await row(admin, "Build the onboarding screens");
  check.ok((await onboarding.textContent()).includes("free soonest"), "each assigned task says why that person");

  // a blank title is marked on its row and blocks sending
  const title = onboarding.locator("input.plan-title");
  await title.fill("");
  check.ok(
    (await onboarding.locator(".plan-row-problem").textContent()).includes("Give it a title.") &&
      (await admin.isDisabled("button:has-text('Create')")),
    "a blank title is marked on its row and blocks Create",
  );
  await title.fill("Build the onboarding screens");

  // choose someone: the dates go stale until Re-plan dates, which keeps the choice
  await onboarding.locator("select.plan-person").selectOption(String(asha.id));
  check.ok(await admin.isVisible("text=Dates may be out of date"), "changing a person marks the dates out of date");
  await admin.focus("button:has-text('Re-plan dates')");
  await admin.keyboard.press("Enter");
  await admin.waitForSelector("text=Dates may be out of date", { state: "detached" });
  await admin.waitForSelector("[role=status]:has-text('Dates updated.')", { state: "attached" });
  const afterReplan = await focused(admin);
  check.ok(
    afterReplan.tag === "BUTTON" && afterReplan.text.includes("Re-plan dates"),
    "after Re-plan dates focus stays on the button",
  );
  const replanned = await row(admin, "Build the onboarding screens");
  check.ok(
    (await replanned.locator("select.plan-person").inputValue()) === String(asha.id) &&
      (await replanned.textContent()).includes("Chosen by you"),
    "Re-plan dates keeps the person the admin chose",
  );

  // a date past the project's deadline marks its row and the summary at once, without Re-plan dates
  // (checked after one, so the dates aren't already marked out of date)
  const due = replanned.locator("input.plan-due");
  const plannedDue = await due.inputValue();
  const summaryBefore = await admin.textContent(".plan-summary-line");
  const afterDeadline = new Date(`${mobile.deadline}T00:00:00Z`);
  afterDeadline.setUTCDate(afterDeadline.getUTCDate() + 7);
  await due.fill(afterDeadline.toISOString().slice(0, 10));
  check.ok(
    /Due after the deadline \(\w{3} \d{1,2} \w{3}\)/.test(await replanned.textContent()) &&
      (await admin.textContent(".plan-summary-line")).includes("past the deadline"),
    "a date past the deadline marks its row and the summary at once",
  );
  await due.fill(plannedDue);
  check.ok(
    !(await replanned.textContent()).includes("Due after the deadline") &&
      (await admin.textContent(".plan-summary-line")).includes("past the deadline") ===
        summaryBefore.includes("past the deadline"),
    "moving the date back clears the mark and the summary",
  );

  // untick one; the button counts what will be created
  const before = Number((await admin.textContent("button:has-text('Create')")).match(/\d+/)[0]);
  await (await row(admin, "Design the store screenshots")).locator(".plan-check input").uncheck();
  const after = Number((await admin.textContent("button:has-text('Create')")).match(/\d+/)[0]);
  check.ok(after === before - 1, `the Create button counts ticked tasks (${before} → ${after})`);

  // create: back on the project with the tasks and a notice
  await admin.click("button:has-text('Create')");
  await admin.waitForURL(
    (url) => url.pathname === `/projects/${mobile.id}` && url.searchParams.get("view") === "table",
  );
  await admin.waitForSelector(".banner-done");
  check.ok(
    (await admin.textContent(".banner-done")).includes(`Created ${after} tasks from the plan.`),
    "creating says how many tasks were made",
  );
  await admin.waitForSelector("text=Build the onboarding screens");
  check.ok((await admin.locator(".plan-banner").count()) === 0, "the plan banner goes once the plan is applied");
  const created = (await api.get(`/projects/${mobile.id}/tasks?q=onboarding`)).items[0];
  check.ok(
    created?.assignee?.id === asha.id && created?.source === "ai",
    "the task keeps the chosen person and is marked AI",
  );

  // asking for a new plan without an AI key says so plainly
  await admin.goto(`${BASE}/projects/${mobile.id}/plan`);
  await admin.waitForSelector("text=From a scope");
  await admin.fill("textarea", "A loyalty programme with points and rewards.");
  await admin.click("button:has-text('Draft the plan')");
  await admin.waitForSelector(".banner-info:has-text('AI planning is off')");
  check.ok(
    (await admin.locator(".banner-info a:has-text('Add tasks by hand')").count()) === 1 &&
      !(await admin.textContent(".banner-info")).includes("LLM_API_KEY"),
    "without an AI key the form says planning is off and links to adding tasks by hand",
  );

  // giving steps shows step boxes; picking nobody can't be sent
  await admin.check("text=I'll give the steps");
  check.ok((await admin.locator("input[aria-label='Step 1']").count()) === 1, "I'll give the steps shows step boxes");
  await admin.check("text=Only the people I pick");
  check.ok(
    (await admin.isDisabled("button:has-text('Draft the plan')")) &&
      (await admin.isVisible("text=Pick at least one person")),
    "an empty team can't be sent",
  );

  // From a meeting: its own tab and form, a file read in the browser, the date, the off message
  await admin.focus("[role=tab]:has-text('From a scope')");
  await admin.keyboard.press("ArrowRight");
  const meeting = admin.locator("form:has(button:has-text('Find the tasks'))");
  check.ok(
    (await admin.getAttribute("[role=tab]:has-text('From a meeting')", "aria-selected")) === "true" &&
      (await meeting.isVisible()) &&
      !(await admin.isVisible("button:has-text('Draft the plan')")),
    "the arrow key moves to From a meeting and shows its form alone",
  );
  const meetingDate = meeting.locator("input[type=date]");
  check.ok(
    (await meetingDate.inputValue()) === (await meetingDate.getAttribute("max")),
    "the meeting date starts at today and can't be later",
  );
  const fileInput = meeting.locator("input[type=file]");
  await fileInput.setInputFiles({ name: "kickoff.vtt", mimeType: "text/vtt", buffer: Buffer.from(KICKOFF_VTT) });
  await admin.waitForSelector("text=kickoff.vtt is in the box below.");
  check.ok(
    (await meeting.locator("textarea").inputValue()).includes("I'll take the onboarding screens"),
    "an uploaded transcript is read in the browser into the box, where it can be edited",
  );
  check.ok(
    (await meeting.textContent()).includes("names and emails of people in TaskFlow are swapped for stand-ins"),
    "the transcript box says what happens to it before it's sent",
  );
  await fileInput.setInputFiles({ name: "notes.docx", mimeType: "application/octet-stream", buffer: Buffer.from("x") });
  check.ok(
    await admin.isVisible("text=Choose a .txt, .vtt or .srt file."),
    "another kind of file is refused, saying what to do instead",
  );
  await admin.click("[role=tab]:has-text('From a scope')");
  const scopeKept = await admin.inputValue("form:has(button:has-text('Draft the plan')) textarea");
  await admin.click("[role=tab]:has-text('From a meeting')");
  check.ok(
    scopeKept === "A loyalty programme with points and rewards." &&
      (await meeting.locator("textarea").inputValue()).includes("onboarding screens"),
    "switching tabs keeps what was typed in each",
  );
  await meeting.locator("button:has-text('Find the tasks')").click();
  await meeting.locator(".banner-info:has-text('AI planning is off')").waitFor();
  check.ok(
    (await meeting.locator(".banner-info a:has-text('Add tasks by hand')").count()) === 1,
    "without an AI key the meeting form says planning is off too",
  );

  // the other states, with the plan list answered by hand (the tester has no worker or key)
  const site = (await api.get("/projects?q=Website%20relaunch")).items[0];
  const planOf = (extra) => ({
    id: 999,
    project_id: site.id,
    status: "queued",
    source: "scope",
    steps: null,
    team_ids: null,
    meeting_date: null,
    parts_done: 0,
    parts_total: 0,
    model: null,
    error: null,
    error_message: null,
    has_text: true,
    draft: null,
    calls: [],
    created_at: new Date().toISOString(),
    started_at: null,
    finished_at: null,
    ...extra,
  });
  const answerWith = (plans) => (route) => route.fulfill({ json: plans });
  const listUrl = `**/api/projects/${site.id}/plans`;
  await admin.route(listUrl, answerWith([planOf({ created_at: new Date(Date.now() - 25_000).toISOString() })]));
  await admin.goto(`${BASE}/projects/${site.id}/plan`);
  await admin.waitForSelector(".plan-progress");
  const hintAtFirst = await admin.isVisible("text=check that the worker is running");
  await admin.waitForSelector("text=check that the worker is running", { timeout: 15_000 });
  check.ok(!hintAtFirst, "a queued plan suggests checking the worker once it has waited 30 seconds, while you watch");
  await admin.unroute(listUrl);
  await admin.route(
    listUrl,
    answerWith([planOf({ status: "running", parts_done: 1, parts_total: 4, source: "transcript" })]),
  );
  await admin.goto(`${BASE}/projects/${site.id}/plan`);
  await admin.waitForSelector(".plan-progress");
  check.ok(
    (await admin.textContent(".plan-progress")).includes("Reading part 2 of 4"),
    "a long meeting shows which part is being read",
  );
  await admin.unroute(listUrl);
  const quota = "The free AI limit for today is used up. Try again tomorrow, or add tasks by hand.";
  await admin.route(listUrl, answerWith([planOf({ status: "failed", error: "ai_quota", error_message: quota })]));
  await admin.goto(`${BASE}/projects/${site.id}/plan`);
  await admin.waitForSelector(".plan-failed");
  check.ok(
    (await admin.textContent(".plan-failed")).includes("free AI limit") &&
      (await admin.locator(".plan-failed button:has-text('Try again')").count()) === 1 &&
      (await admin.isVisible("text=From a scope")),
    "a failed plan says why, offers Try again, and the form stays below",
  );
  await admin.unroute(listUrl);
  const empty = {
    steps: [{ name: "From the meeting on 8 Jan 2027", flags: [] }],
    tasks: [],
    notes: ["No agreed tasks were found in this meeting."],
    first_day: null,
    ends_on: null,
    overrun_working_days: 0,
  };
  await admin.route(listUrl, answerWith([planOf({ status: "ready", source: "transcript", draft: empty })]));
  await admin.goto(`${BASE}/projects/${site.id}/plan`);
  await admin.waitForSelector(".empty");
  check.ok(
    (await admin.textContent(".empty")).includes("No agreed tasks found in this meeting") &&
      (await admin.locator(".empty button:has-text('Discard')").count()) === 1,
    "a meeting with no agreed tasks says so and offers Discard",
  );
  await admin.unroute(listUrl);
  const said = {
    ...waiting.draft.tasks[0],
    step: 0,
    include: true,
    quote: "I'll take the onboarding screens",
    quote_time: "00:00:12",
    reason: "Said in the meeting (00:00:12)",
    assignee_source: "meeting",
    flags: [],
  };
  const fromMeeting = { ...waiting.draft, steps: empty.steps, tasks: [said], notes: [] };
  await admin.route(
    listUrl,
    answerWith([planOf({ status: "ready", source: "transcript", meeting_date: "2027-01-08", draft: fromMeeting })]),
  );
  await admin.goto(`${BASE}/projects/${site.id}/plan`);
  await admin.waitForSelector(".plan-review");
  const quote = await admin.textContent(".plan-quote");
  check.ok(
    quote.includes("I'll take the onboarding screens") && quote.includes("00:00:12"),
    "a task from a meeting shows the words that agreed it, with their time",
  );
  await admin.unroute(listUrl);

  // phones: the review's tick boxes are 40 px targets (seed a fresh plan view from the mock)
  await admin.setViewportSize({ width: 390, height: 800 });
  await admin.route(listUrl, answerWith([planOf({ status: "ready", draft: waiting.draft })]));
  await admin.goto(`${BASE}/projects/${site.id}/plan`);
  await admin.waitForSelector(".plan-review");
  const ticks = await admin.evaluate(
    () =>
      [...document.querySelectorAll("label.plan-check")]
        .map((el) => el.getBoundingClientRect())
        .filter((b) => b.width < 40 || b.height < 40).length,
  );
  const reviewSmall = await smallTargets(admin);
  check.ok(
    ticks === 0 && reviewSmall.length === 0,
    `on a phone the review's controls are 40 px ${reviewSmall.join(", ")}`,
  );
  await admin.unroute(listUrl);

  // phones: the form fits, with 40 px controls
  await admin.setViewportSize({ width: 390, height: 800 });
  await admin.goto(`${BASE}/projects/${mobile.id}/plan`);
  await admin.waitForSelector("text=From a scope");
  const fits = await admin.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
  const small = await smallTargets(admin);
  check.ok(fits && small.length === 0, `on a phone the plan form fits and every control is 40 px ${small.join(", ")}`);
  await admin.click("[role=tab]:has-text('From a meeting')");
  await admin.waitForSelector("button:has-text('Find the tasks')");
  const meetingFits = await admin.evaluate(
    () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  );
  const meetingSmall = await smallTargets(admin);
  check.ok(
    meetingFits && meetingSmall.length === 0,
    `on a phone the meeting form fits and every control is 40 px ${meetingSmall.join(", ")}`,
  );
  await admin.context().close();

  // employees can't plan
  const employee = await signIn(browser, EMPLOYEE);
  await employee.goto(`${BASE}/projects/${mobile.id}/plan`);
  await employee.waitForURL((url) => !url.pathname.endsWith("/plan"));
  check.ok(!employee.url().endsWith("/plan"), "an employee is sent away from Plan with AI");
  await employee.goto(`${BASE}/projects/${mobile.id}`);
  await employee.waitForSelector("#content h1");
  check.ok((await employee.locator("a:has-text('Plan with AI')").count()) === 0, "employees don't see Plan with AI");
  await employee.context().close();
}
