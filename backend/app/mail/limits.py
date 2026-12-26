"""How the sender paces itself and when it gives up (docs/ARCHITECTURE.md, *Email*).

Constants, not settings: they are part of the design, and tests pin them.
"""

from datetime import timedelta

FOLLOW_UP_HOUR = 9  # the daily follow-up (and Monday's report) runs at 9:00 team time
SEND_EVERY_SECONDS = 10  # how often the sender looks for queued email
LEASE_ROWS = 50  # rows per pass (a recipient's rows are never split)
# A temporary failure is tried again after each of these; the last try's failure is final.
RETRY_DELAYS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)]
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
# Can't connect, log in or be accepted as the sender: wait this long, without using up attempts.
SETTINGS_WAIT = timedelta(minutes=5)
# An invite, blocked alert or report not sent within this long has failed (follow-ups go stale
# at the end of their day instead).
EXPIRES_AFTER = timedelta(hours=24)
ERROR_CHARS = 300
