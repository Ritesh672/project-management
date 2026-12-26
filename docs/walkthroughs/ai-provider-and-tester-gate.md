# Walkthrough: hosted AI model and the tester gate

Two changes: AI planning calls a hosted open-weight model (the VM can't run one), and every
`git push` now needs the tester's PASS for the exact commit.

## Part 1: the hosted model

**Decision.** `openai/gpt-oss-120b` (open weights, Apache 2.0) on Groq's free plan, with
`qwen/qwen3.8-27b` as the fallback on the same key. Groq was the only no-card free tier in
December 2026 serving a strong open model with strict JSON-schema output, and its services agreement
bars training on API data. Rejected: Cerebras (now needs a card), OpenRouter free (50 requests a
day), Google AI Studio and Mistral free tiers (may train on prompts), Ollama on the VM (no GPU).

**Request flow** (`backend/app/ai/client.py`):
1. `endpoints_from(settings)` builds the list to try: primary, then fallback. No key means an empty
   list: AI is off and manual task entry still works.
2. `complete_json` posts to `{base_url}/chat/completions` with `response_format` set to a strict JSON
   schema, `temperature` 0.2, a `max_tokens` budget and, for gpt-oss, `reasoning_effort: low`.
3. A 429, 5xx, timeout, refused key, cut-off answer or non-JSON answer moves on to the next model.
   A model without schema mode gets one retry in plain JSON mode, with the schema in the prompt.
4. When nothing answers: `AIUnavailableError`, a 503 that says to try again or add tasks by hand.

**Safety rules, each with a test** (`backend/tests/ai/test_client.py`):
- The key lives in a `SecretStr`, never in a repr, log line or error. A 401/403 says "the API key was
  refused" instead of the provider's text, because some providers echo a masked key.
- A fallback at another host needs its own key: settings refuse to send the Groq key elsewhere.
- `http://` only for a model on your own machine or network; hosted models need `https://`.
- Blank values from `.env`/compose (`LLM_API_KEY=`) count as "not set".

**Budget.** Groq's free plan allows 8,000 tokens a minute per model, prompt plus answer budget. So
the planner (M4, T11) caps a scope near 6,000 characters and asks for at most 30 tasks; T11
measures real plans and lowers the cap if answers come back cut off.

**Try it:** `python -m app.cli check-llm` prints one line per model (OK/FAIL, time, reason). On the
VM it also proves the lab firewall lets the VM reach `api.groq.com`.

## Part 2: the tester gate

**The rule.** `git push` is refused unless `.factory/test-reports/<sha>.md` for the pushed commit
ends in `VERDICT: PASS`. Pushes to `main`/`master` are always refused: they go through a PR.

**What the tester does** (`python scripts/tester.py`):
1. `scripts/verify.py`: lint, format, every backend test, frontend typecheck and build.
2. A throwaway app: resets `taskflow_e2e` (it refuses any database name without "e2e"), migrates,
   seeds the demo people, starts the API on 8001 and Vite on 5174. It refuses if those ports are
   busy and checks both servers really started, so it never tests someone else's server.
3. The browser checks in `e2e/specs/` (Playwright, 25 checks), then it stops both servers.
4. Writes the report. A PASS needs a clean tree, and the commit and files unchanged during the run.

The tester agent then tries the changed screens by hand (ports 8002/5175) and records each check
with `--note`, or `--fail` with steps, which adds a final FAIL verdict.

**Who enforces it:**
| Who pushes | Enforced by | Notes |
|---|---|---|
| A person | `.githooks/pre-push` → `scripts/prepush_check.py` | enabled by the first tester run (`core.hooksPath`) |
| Claude | `.claude/hooks/guard.py` | parses git like git does: `git -C dir push`, `-c` options, `git.exe`, after `&&` |

The guard also refuses `--no-verify`, `core.hooksPath` changes, force pushes (`--force` or a `+`
refspec), `--all`, deletes, anything landing on main (`HEAD:main`, a bare push from main) and any
write to the reports other than through `tester.py`. It stops accidents, not a determined person.

## Likely interview questions
1. **Why not run the model on the VM?** No GPU, and a useful model needs far more memory than the
   VM has; a hosted free tier gives a 120B open model in seconds instead of minutes.
2. **What if Groq is down or rate-limited?** The fallback model has its own quota; if both fail the
   admin gets a clear 503 and can add tasks by hand. Nothing else in the app depends on the model.
3. **What leaves the lab?** The project scope and job roles, never names or emails. Turning on zero data
   retention in Groq's console is a deploy step (DEPLOY_NUTANIX.md, 5a).
4. **Why a report per commit instead of "tests passed recently"?** A report for an older commit says
   nothing about the code being pushed; keying it by SHA makes stale results impossible.
5. **Can the gate be bypassed?** `git push --no-verify` skips hooks for a person; the guard refuses it
   for Claude. The gate is there to stop accidents, and CI runs the same checks on the PR.

## Try it
Switch the fallback to OpenRouter: set `LLM_FALLBACK_BASE_URL=https://openrouter.ai/api/v1`,
`LLM_FALLBACK_MODEL=google/gemma-4-31b-it:free` and its own `LLM_FALLBACK_API_KEY`, then run
`check-llm`. Leave the key out and watch settings refuse to start.
