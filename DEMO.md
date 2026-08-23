# Demo Script

A step-by-step walkthrough for presenting this repository live. Run
everything from a fresh clone to prove it's genuinely public and runnable —
not just code that looks plausible.

```bash
git clone https://github.com/mrannada-tech/Newagentic.git
cd Newagentic
```

No `pip install` required at any step below — everything runs on the Python
3.9+ standard library.

---

## 1. Run the full pipeline (all 3 scenarios)

```bash
python3 demo.py
```

What to point out while it runs: the printed trace per scenario (task
status, attempts, duration). This is the evidence for "controlled
autonomy" — a real dependency-aware DAG executing and adapting per
requirement, not a canned script. Specifically call out:
- **Greenfield** (mandatory URL shortener) — 10-task decomposition, full code + test generation
- **Brownfield** — the `codebase_reasoning` task appears in the trace here and *only* here, because the graph shape adapted based on what requirement analysis discovered
- **Ambiguous** — no code generation without surfaced ambiguities first; a provisional design is produced instead of guessed-at code

---

## 2. Boot the generated URL shortener as a live service

This is the strongest moment in the demo — it proves the "working
prototype" claim rather than just asserting it.

**Terminal 1:**
```bash
cd generated_artifacts/url_shortener
python3 -m app.server
# -> URL shortener running on http://localhost:8000
```

**Terminal 2:**
```bash
# Create a short link
curl -X POST http://localhost:8000/api/links \
  -H "Content-Type: application/json" \
  -d '{"long_url": "https://anthropic.com"}'
# -> {"code": "abc1234", "long_url": "https://anthropic.com", ...}

# Follow the redirect (use the code returned above)
curl -i http://localhost:8000/abc1234
# -> HTTP/1.0 302 Found
# -> Location: https://anthropic.com

# Check analytics
curl http://localhost:8000/api/links/abc1234/analytics
# -> {"code": "abc1234", "total_clicks": 1, "by_referrer": [...], ...}
```

Stop the server with `Ctrl+C` in Terminal 1 when done, then clean up the
dev database: `rm -f generated_artifacts/url_shortener/url_shortener.db`

---

## 3. Run the test suites

```bash
# Orchestrator correctness (DAG scheduling, retries, approval gates) — 11 tests, no LLM involved
python3 -m unittest discover -s tests -v

# Generated application correctness — 17 tests, run against the actual generated code
cd generated_artifacts/url_shortener
python3 -m unittest discover -s tests -v
cd ../..
```

Both suites should report `OK`. Worth mentioning: the orchestrator tests
use synthetic dummy agents with no LLM calls at all — they prove the
scheduling logic itself (dependency resolution, retry-then-succeed,
permanent failure after max retries, downstream-skip propagation, cycle
detection, both approval-gate paths) independently of whatever any agent
returns.

---

## 4. Trigger the human-approval gate live (optional, interactive)

```bash
python3 demo.py --manual-approval
```

This pauses execution at the `validation` task and prompts you to approve
or reject before `documentation` (the final step) runs. Good for showing
"agents execute independently, humans approve" as something you can
actually watch happen, not just something described in a document.

---

## 5. If asked to walk through the code, not just run it

Suggested reading order:

1. **`architecture.md`** — diagram + full design rationale, including the
   trade-offs made under the sandbox's no-network / no-pip constraints
2. **`src/core/orchestrator.py`** — the DAG scheduler: dependency
   resolution, retry policy, failure propagation, approval-gate pause/resume
3. **`src/workflow.py`** — how the task graph adapts per requirement
   (two-phase orchestration; `codebase_reasoning` only inserted for
   brownfield)
4. **`generated_artifacts/url_shortener/app/shortener.py`** — the actual
   generated business logic (short-code generation, collision handling)

---

## Quick reference — all commands in one block

```bash
git clone https://github.com/mrannada-tech/Newagentic.git
cd Newagentic
python3 demo.py

cd generated_artifacts/url_shortener
python3 -m app.server &
curl -X POST http://localhost:8000/api/links -H "Content-Type: application/json" -d '{"long_url": "https://anthropic.com"}'
curl -i http://localhost:8000/<code>
curl http://localhost:8000/api/links/<code>/analytics
kill %1
rm -f url_shortener.db
cd ../..

python3 -m unittest discover -s tests -v
cd generated_artifacts/url_shortener && python3 -m unittest discover -s tests -v && cd ../..
```
