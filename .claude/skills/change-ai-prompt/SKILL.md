---
name: change-ai-prompt
description: How to change the AI planning prompt, schema or model safely in TaskFlow. Use for any change under app/ai/.
---

# Change the AI planning prompt or model

The model has exactly one job: turn a scope into tasks (title, description, job role, estimate, priority, order).
It never chooses people or dates — `app/ai/allocator.py` does that deterministically.

1. **Schema first.** Edit the Pydantic models in `app/ai/schema.py`. Every limit lives there (max tasks,
   hours range, allowed roles) so the model's output and our validation agree.
2. **Prompt second.** `app/ai/prompt.py` builds the messages. Send job roles, never names or emails.
   Keep the JSON schema in the request (`response_format`) and a short description of it in the prompt.
3. **Fixtures.** Add a recorded response to `tests/ai/fixtures/` for the new behaviour, plus one invalid response.
4. **Tests run against `FakeModelClient`** — never the network. Cover: valid, invalid then retry, unknown role,
   too many tasks, empty scope.
5. **Real-model check.** Run `python -m app.ai.smoke --scope docs/samples/<file>.md` against the configured model
   and paste the summary (task count, roles, total hours, time taken) into the PR.
6. Changing the model is configuration only: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_REASONING_EFFORT`
   (empty for models without reasoning, or every request is refused) and the fallback trio. Run `python -m app.cli check-llm` after any change.
7. **Token budget.** The free plan allows 8,000 tokens a minute per model, counting the prompt and
   `LLM_MAX_OUTPUT_TOKENS`. A prompt change that grows the system message must keep scope + prompt +
   answer budget under that, or every plan request gets HTTP 413.
