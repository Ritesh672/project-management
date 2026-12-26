# Browser checks

Real-browser checks of the main flows. The tester runs them before every push through
`python scripts/tester.py`, which starts the API and the frontend against a throwaway database.

```bash
cd e2e && npm install && npx playwright install chromium   # once
python scripts/tester.py                                   # from the repo root: everything
```

One spec against dev servers you already run (demo people seeded in that database):
```powershell
$env:BASE_URL = "http://localhost:5173"; node e2e/run.mjs paging      # PowerShell
BASE_URL=http://localhost:5173 node e2e/run.mjs paging                # bash
```

Specs sign in as the demo people from `python -m app.cli seed-demo` and create their own data.
Screenshots land in `e2e/artifacts/` (not committed).
