// Sign-in, roles, invites with the token after '#', and a session that ends mid-use.
import { ADMIN, BASE, EMPLOYEE, SHOTS, apiOf, signIn, stamp } from "../lib.mjs";

export default async function (browser, check) {
  // a wrong password is refused with a message
  const anon = await (await browser.newContext()).newPage();
  await anon.goto(`${BASE}/login`);
  await anon.fill("input[type=email]", ADMIN);
  await anon.fill("input[type=password]", "wrong password");
  await anon.click("button:has-text('Sign in')");
  await anon.waitForSelector("[role=alert]");
  check.ok(anon.url().includes("/login"), "a wrong password stays on the login page with an error");

  // employees don't get the People screen
  const employee = await signIn(browser, EMPLOYEE);
  check.ok((await employee.locator('a[href="/people"]').count()) === 0, "employees have no People link");
  const res = await apiOf(employee).raw("GET", "/users");
  check.ok(res.status() === 403, "employees get 403 from the people API");

  // admin adds a person; the invite link carries the token after '#'
  const admin = await signIn(browser, ADMIN);
  await admin.click('a[href="/people"]');
  await admin.click("button:has-text('Add person')");
  const email = `kiran${stamp()}@example.com`;
  await admin.fill("label:has-text('Name') input", "Kiran Test");
  await admin.fill("label:has-text('Email') input", email);
  await admin.fill("label:has-text('Job role') input", "QA engineer");
  await admin.click("button:has-text('Add and create invite')");
  // email is on in the tester (no worker, so nothing is sent): the invite is on its way
  await admin.waitForSelector(`text=Invite on its way to ${email}`);
  check.ok(
    (await admin.textContent("dialog[open]")).includes("works once and expires 72 hours after it's sent"),
    "with email on, adding a person says the invite is on its way and how long its link works",
  );
  await admin.screenshot({ path: `${SHOTS}people-invite-sent.png` });
  await admin.click("button:has-text('Copy a link instead')");
  await admin.waitForSelector("input[aria-label='Invite link']");
  check.ok(
    await admin.isVisible("text=The emailed link no longer works."),
    "Copy a link instead shows a link and says the emailed one stops working",
  );
  const said = await admin.textContent("dialog[open] p");
  check.ok(
    /expires \d{1,2} [A-Z][a-z]{2}, \d{2}:\d{2}\./.test(said) && !/\/|AM|PM/.test(said),
    `the link's expiry reads like the rest of the app ("28 Dec, 23:21"): ${said}`,
  );
  const link = await admin.locator("input[aria-label='Invite link']").inputValue();
  check.ok(link.includes("/set-password#token=") && !link.includes("?token"), "invite link keeps the token after '#'");
  await admin.screenshot({ path: `${SHOTS}people-invite.png` });
  await admin.click("button[aria-label=Close]");

  // the People list says what became of each pending person's invite email (seed-sample adds two)
  const rowOf = (who) => admin.locator("tr", { hasText: who });
  await admin.waitForSelector("text=Invite email failed");
  check.ok(
    (await rowOf("neha@example.com").textContent()).includes("Invite emailed") &&
      (await rowOf("kiran@example.org").textContent()).includes(
        "Invite email failed: 550 5.1.1 Mailbox does not exist",
      ),
    "the People list shows an invite emailed and one that failed, with the server's reason",
  );
  check.ok(
    !(await rowOf(email).textContent()).includes("Invite queued"),
    "a link copied instead leaves no invite email on the list",
  );
  await rowOf("kiran@example.org").locator("button:has-text('New invite')").click();
  await admin.waitForSelector("text=Invite on its way to kiran@example.org");
  await admin.click("button:has-text('Done')");
  await admin.waitForFunction(() =>
    [...document.querySelectorAll("tr")].some(
      (r) => r.textContent.includes("kiran@example.org") && r.textContent.includes("Invite queued"),
    ),
  );
  check.ok(true, "New invite queues a fresh email and the list says so");

  // the invited person sets a password and is signed in
  const invited = await (await browser.newContext()).newPage();
  await invited.goto(link.replace(/^https?:\/\/[^/]+/, BASE));
  await invited.locator("input[type=password]").nth(0).fill("kiran password 1");
  await invited.locator("input[type=password]").nth(1).fill("kiran password 1");
  await invited.click("button:has-text('Set password and sign in')");
  await invited.waitForSelector("h1:has-text('My work')");
  check.ok(true, "setting a password from the link signs the person in, on My work");

  // the same link can't be used twice
  const again = await (await browser.newContext()).newPage();
  await again.goto(link.replace(/^https?:\/\/[^/]+/, BASE));
  await again.locator("input[type=password]").nth(0).fill("another password 1");
  await again.locator("input[type=password]").nth(1).fill("another password 1");
  await again.click("button:has-text('Set password and sign in')");
  await again.waitForSelector("[role=alert]");
  check.ok(again.url().includes("/set-password"), "an invite link works only once");

  // a session that ends mid-use returns to the login page
  await admin.goto(`${BASE}/projects`);
  await admin.waitForSelector("h1:has-text('Projects')");
  await admin.context().clearCookies();
  await admin.click('a[href="/people"]');
  await admin
    .waitForURL("**/login**", { timeout: 5000 })
    .then(() => check.ok(true, "a 401 mid-session goes back to login"))
    .catch(() => check.ok(false, "a 401 mid-session goes back to login"));
}
