## Summary
<!-- What this changes and why, in 2–3 sentences. Milestone and backlog tasks (e.g. M10: T30, T31). -->

## How it works
<!-- The request → the service rule → the table, in a few lines you could say out loud.
     Link docs/walkthroughs/<milestone>.md. -->

## Test evidence
- **Verify gate:** <!-- paste the `[verify] ...` lines from `python scripts/verify.py` -->
- **Tester report:** <!-- `.factory/test-reports/<sha>.md` verdict for the pushed commit, with the browser checks -->
- **New tests:** <!-- the files, and the edge cases they cover (404, 403, 409, 422, empty, duplicate, boundary) -->
- **Screenshots:** <!-- new or changed screens at 1280 and 390 px, or "no screen changes" -->

## Checklist
- [ ] Branched from `develop`; one commit per task with a conventional message
- [ ] `python scripts/verify.py` passes and CI is green
- [ ] A migration exists for every schema change; no applied migration was edited
- [ ] `docs/ARCHITECTURE.md` / `docs/API.md` / README updated where the API, schema or setup changed
- [ ] No new dependency, or it is justified here:
- [ ] No secrets or uploaded files added
- [ ] I read the diff and can explain every part of it
