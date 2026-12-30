# Login lockout — walkthrough

The plan is in `docs/BACKLOG.md` (*T29a*). Before this change anyone could try passwords against an
account as fast as the server answered. Now guessing is slow in two ways: the account locks after
five wrong passwords, and nginx limits how often one address may try at all. One migration, no new
screen.

## The two new columns

`users.failed_login_attempts` (wrong passwords in a row, default 0) and `users.locked_until` (empty
unless the account is locked). Migration `8ad43e5f7c21` adds both; its default for the count is `0`,
the same as the model's, and a test compares the two.

## The rules (`AuthService.login`, `app/services/auth.py`)

1. **The password is checked first, every time.** Even for an unknown email it is checked against a
   dummy hash, so every attempt takes about as long.
2. **Unknown, deactivated, no password yet, locked, wrong password: all get the same answer**,
   "Wrong email or password." Someone probing can't tell which accounts exist or which are locked.
   Failures on an account that can't sign in anyway (deactivated, no password) aren't counted.
3. **A wrong password adds one to the count.** The fifth in a row sets `locked_until` to now plus
   15 minutes (`MAX_FAILED_LOGINS`, `LOGIN_LOCKOUT`).
4. **While locked, even the right password is refused**, and wrong ones don't extend the lock. At
   15 minutes exactly, the lock is over.
5. **After a lock ends**, a wrong password starts a fresh count at 1; the right one clears
   everything. A correct sign-in also clears any earlier failures below five.
6. **Setting a new password from a one-time link ends a lockout** at once: the old password was
   what was being guessed, and the person shouldn't wait 15 minutes to use the new one.

"Now" comes from the injected clock, so the tests freeze time and step it forward (14:59 still locked,
15:00 open).

## Why the row is locked, and only around the write

Two wrong passwords sent at the same moment could both read "count = 3" and both write "4", losing
one. So when the count has to change, the service re-reads the user with `SELECT … FOR UPDATE`
(`UserRepository.lock`): the second request waits until the first commits, then sees 4 and writes 5.
It checks the lock again after re-reading, because the other request may have just locked the
account.

The slow password check happens *before* that, with no lock held. If the lock were taken first,
sign-ins to a real account would queue behind each other while sign-ins to unknown emails would not,
and timing a burst would show which emails exist. It would also block admins editing that person for
the length of every hash check. A correct sign-in with no failures to clear writes nothing.

## nginx (`frontend/nginx/`)

`http.conf` and `https.conf` each define a `login` zone: 10 requests a minute per client IP. Only
`location = /api/auth/login` uses it, with a burst of 5 answered at once; beyond that nginx answers
429. nginx's own 429 page is HTML, which the app can't read, so the login location sends 429s to
`@login_limited`, which returns the API's usual JSON error (`code: rate_limited`, "Too many sign-in
attempts. Wait a minute and try again.") with the security headers. `tests/test_nginx_conf.py` reads
the files (CI has no nginx) and checks the zone in both servers, the login location, and that the
JSON body parses in the right shape.

## The trade-off (`docs/DECISIONS.md`)

Anyone who knows an email address can lock that person out for 15 minutes by typing wrong passwords.
The per-IP limit makes that slower but doesn't stop it. For a small team's internal tool a short,
self-ending lock is the usual answer; two-factor sign-in stays under "Later".

## Tests

`tests/api/test_auth.py`: five failures lock and four don't; locked gets the same message; 14:59
still locked, 15:00 open; wrong passwords while locked don't extend it; a fresh count after a lock
ends; success clears earlier failures; deactivated and no-password accounts aren't counted; the
migration default matches the model. `tests/test_nginx_conf.py`: the zone, the login location, and
the JSON 429.
