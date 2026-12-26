"""Limits that keep AI planning inside the Groq free plan, and how long plan input is kept.

Constants, not settings: they follow from the provider's published limits (per model: 8,000 tokens
and 10 requests a minute, 200,000 tokens and 100 requests a day) and from the privacy promise in
docs/ARCHITECTURE.md, and T16 tunes them from measured answers. Change them here, with a test.
"""

# One call a minute per model. A call is sized to at most MAX_REQUEST_TOKENS (prompt plus answer
# budget), so two calls inside one minute could pass the 8,000 tokens a minute.
CALL_SPACING_SECONDS = 60.0
MAX_REQUEST_TOKENS = 7_000

# Sizing a request: a prompt is estimated at one token per 3 characters (speaker labels, times and
# mixed-language text are denser than prose), and a retry lists at most this much about what was
# wrong with the last answer (about 500 tokens).
CHARS_PER_TOKEN = 3
RETRY_PROBLEMS_CHARS = 1_500
RETRY_NOTE_CHARS = 200  # the words around the listed problems

# A plan from a scope has at most this many tasks (the prompt asks for it; checks enforce it). Its
# answer budget is the LLM_MAX_OUTPUT_TOKENS setting (3,000 by default).
MAX_SCOPE_TASKS = 30

# A transcript is read in parts of at most PART_CHARS characters (about 3,300 tokens at 3 a
# character), cut on line breaks and overlapping by PART_OVERLAP_CHARS so an action item isn't cut
# in two; each part gets PART_ANSWER_TOKENS to answer. With 12 long role names and a retry, a part
# request is still under MAX_REQUEST_TOKENS (tests/ai/test_prompts.py); a team with more roles gets
# smaller parts (app/ai/meeting.py `part_size`). A meeting yields at most MAX_MEETING_TASKS.
PART_CHARS = 10_000
PART_OVERLAP_CHARS = 1_000
PART_ANSWER_TOKENS = 2_000
MAX_MEETING_TASKS = 40

# A per-minute 429 is waited out on the same model up to this many times per call; a suggested
# wait longer than MAX_WAIT_SECONDS means the limit won't clear soon, so it counts as daily.
MAX_RATE_LIMIT_WAITS = 3
MAX_WAIT_SECONDS = 90.0

# Scope and transcript text is deleted this many days after the plan was made, whatever happened
# to the plan; applying or discarding a plan deletes it at once.
INPUT_RETENTION_DAYS = 7

# The worker looks for queued plans this often, clears old input once a day at this hour (team
# time), and writes a heartbeat that the container health check reads.
POLL_SECONDS = 5
CLEANUP_HOUR = 3
HEARTBEAT_SECONDS = 15
HEARTBEAT_MAX_AGE_SECONDS = 60
