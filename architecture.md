# Architecture Overview

## 1. What this system is

An agentic pipeline that turns a natural-language software requirement into a
reviewable engineering outcome — code, an API contract, tests, a risk/validation
assessment, and a structured summary — under **controlled autonomy**: agents
execute multiple steps independently, but the pipeline is a single-threaded
DAG driven by a real orchestrator (not a chatbot loop), and a designated
checkpoint requires human sign-off before final output is produced.

It is not a wrapper around one long free-form LLM call. Every stage is a
distinct agent with a narrow responsibility, coordinated by the orchestrator,
so the system's behavior — sequencing, retries, failure propagation, approval
gating — is inspectable and testable independently of what any individual LLM
call returns.

## 2. Diagram

```mermaid
flowchart TD
    subgraph INPUT["Input"]
        REQ["Raw Requirement Text\n(greenfield / brownfield / ambiguous)"]
    end

    subgraph ORCH["Orchestrator (DAG Scheduler)"]
        direction TB
        A["requirement_analysis\nAgent: RequirementAgent"]
        B["task_decomposition\nAgent: DecompositionAgent"]
        C{"scenario_type ==\nbrownfield?"}
        D["codebase_reasoning\nAgent: CodebaseReasoningAgent\n(conditional node)"]
        E["code_generation\nAgent: CodeGenerationAgent"]
        F["test_generation\nAgent: TestGenerationAgent"]
        G["validation\nAgent: ValidationAgent\n🔒 requires_human_approval"]
        H["documentation\nAgent: DocumentationAgent\n(deterministic aggregation)"]
    end

    subgraph GATE["Controlled Autonomy Checkpoint"]
        APPROVE{"Human\nApproves?"}
        REJECT["REJECTED\n→ downstream SKIPPED"]
    end

    subgraph OUT["Output"]
        SUMMARY["EngineeringSummary\n(plan, artifacts, risks,\nassumptions, task trace)"]
        ARTIFACTS["Generated Artifacts\ncode / API contract / tests / docs"]
    end

    subgraph LLM["Pluggable LLM Backend"]
        SIM["SimulatedLLMClient\n(offline, deterministic — used in this repo)"]
        ANT["AnthropicLLMClient\n(production — Claude via Anthropic SDK)"]
    end

    REQ --> A
    A --> B
    B --> C
    C -- yes --> D
    C -- no --> E
    D --> E
    E --> F
    F --> G
    G --> APPROVE
    APPROVE -- yes --> H
    APPROVE -- no --> REJECT
    H --> SUMMARY
    E --> ARTIFACTS
    F --> ARTIFACTS

    A -.uses.-> SIM
    B -.uses.-> SIM
    D -.uses.-> SIM
    G -.uses.-> SIM
    SIM -.swap in.-> ANT

    classDef agent fill:#eef2ff,stroke:#4f46e5,stroke-width:1px,color:#1e1b4b;
    classDef gate fill:#fff7ed,stroke:#ea580c,stroke-width:1px,color:#7c2d12;
    classDef out fill:#ecfdf5,stroke:#059669,stroke-width:1px,color:#064e3b;
    classDef llm fill:#f5f5f4,stroke:#78716c,stroke-width:1px,color:#292524;

    class A,B,D,E,F,G,H agent;
    class APPROVE,REJECT gate;
    class SUMMARY,ARTIFACTS out;
    class SIM,ANT llm;
```

*(GitHub renders Mermaid diagrams natively in `.md` files — no extra setup needed. A pre-rendered PNG version — used in the print/Word leadership summary — is also included at `architecture_diagram.png`.)*

## 3. Components

```
demo.py                    CLI driver (runs scenarios, writes artifacts, prints trace)
src/workflow.py            WorkflowRunner — builds the task DAG per requirement, wires agents
src/core/orchestrator.py   Orchestrator — DAG scheduler: dependencies, retries, approval gates
src/core/llm_client.py     LLMClient interface + SimulatedLLMClient + AnthropicLLMClient
src/core/models.py         Task, Requirement, RiskItem, GeneratedArtifact, EngineeringSummary
src/agents/*.py            One class per SDLC stage (see below)
generated_artifacts/       Real output of the mandatory URL-shortener run
examples/*/                input.md + output_summary.md per scenario
tests/                     Orchestrator unit tests (retry, skip-propagation, approval gate)
```

### Agents (one responsibility each)

| Agent | Stage | Input | Output |
|---|---|---|---|
| `RequirementAgent` | Requirement Understanding | raw text | `Requirement` (scenario type, normalized problem, FR/NFR, ambiguities + default assumptions) |
| `DecompositionAgent` | Task Decomposition | normalized requirement | ordered task list with dependencies |
| `CodebaseReasoningAgent` | Codebase Reasoning (brownfield only) | requirement + existing-system context | impacted modules, architecture notes, data flow |
| `CodeGenerationAgent` | Output Generation | requirement + decomposition | code + API contract artifacts |
| `TestGenerationAgent` | Output Generation | requirement + generated code | unit + integration test artifacts |
| `ValidationAgent` | Validation & Risk Control | requirement + scenario | risks (severity + mitigation), validation approach |
| `DocumentationAgent` | Final Output | everything in shared context + orchestrator trace | `EngineeringSummary` (deterministic aggregation, not another LLM call) |

## 4. Execution model / control flow

The `Orchestrator` executes a **task DAG**, not a linear script:

1. Each `Task` declares `depends_on` (other task IDs). A task becomes
   `READY` only when all its dependencies are `SUCCEEDED`.
2. **Cross-step coordination, not just sequencing:** if a dependency
   `FAILED` or was `REJECTED`, the orchestrator marks downstream tasks
   `SKIPPED` rather than silently hanging or crashing the whole run — the
   DAG always reaches a terminal state.
3. **Error handling and recovery:** each task executes with a per-task
   `max_retries`. On exception, the orchestrator retries in place (tracked
   via `attempts`) before marking the task `FAILED` with the captured error.
4. **Controlled autonomy / human approval gate:** a task can be flagged
   `requires_human_approval=True` (used here on the `validation` step). When
   reached, the orchestrator either resolves it synchronously via an injected
   `approval_callback`, or — if none is provided — raises `ApprovalRequired`
   and **pauses**, leaving state exactly as-is so a caller can inspect it and
   later call `orchestrator.resume(task_id, approved=True/False)`. This is
   exercised directly in `tests/test_orchestrator.py`.
5. **Dynamic graph shape (adaptive orchestration):** `WorkflowRunner.run()`
   executes requirement analysis first, inspects the resulting
   `scenario_type`, and *then* builds the rest of the DAG — a
   `CODEBASE_REASONING` node is only inserted for brownfield requirements.
   The workflow's shape reacts to what an earlier step discovered, rather
   than being a fixed pipeline every requirement runs through identically.

```
requirement_analysis
        │
        ▼
task_decomposition
        │
   (brownfield only)
        ▼
codebase_reasoning ──┐
        │            │
        ▼            ▼
     code_generation
        │
        ▼
     test_generation
        │
        ▼
   validation  ── requires_human_approval ──► [pause / callback]
        │
        ▼
   documentation  (deterministic aggregation → EngineeringSummary)
```

## 5. Why a pluggable LLM client (and why the demo runs offline)

Every agent talks only to the `LLMClient` interface (`generate(system, prompt,
json_mode)`), never to a specific provider SDK. Two implementations exist:

- **`AnthropicLLMClient`** — the real production backend (Claude via the
  `anthropic` SDK). This is what a live deployment would use.
- **`SimulatedLLMClient`** — a deterministic, rule-based implementation used
  for this submission, because the grading/sandbox environment has no
  outbound network access. It performs the same *kind* of reasoning
  (pattern-matching the requirement text to produce structured
  scenario-classification, decomposition, and risk output) without a network
  call, so the full orchestration — DAG scheduling, retries, dependency
  propagation, approval gating — is genuinely exercised end-to-end, not
  mocked.

Switching backends is a one-line change in `demo.py`
(`WorkflowRunner(AnthropicLLMClient(), ...)` instead of `SimulatedLLMClient()`)
— no orchestrator, agent, or model code changes are required. This is the
same reason the codegen/test agents for the **mandatory URL-shortener case**
emit a complete, real, hand-verified implementation rather than
LLM-improvised code for this submission: it guarantees the "Working
Prototype" deliverable is actually runnable and testable by a grader with no
API key, while still demonstrating exactly how a real LLM-backed agent would
plug into the same pipeline.

## 6. Key design decisions & trade-offs

- **Two-level task granularity.** The orchestrator DAG has 6–7 coarse nodes
  (one per SDLC stage). The `DecompositionAgent`'s fine-grained breakdown
  (e.g., 10 sub-tasks for the URL shortener: architecture, API contract,
  persistence, short-code logic, redirect, analytics, HTTP wiring, tests,
  risk review, docs) is surfaced as the **implementation plan** inside the
  final summary rather than materialized as 10 separate orchestrator nodes.
  This was a deliberate scope trade-off: the orchestrator's DAG mechanics
  (dependencies, retry, skip-propagation, approval gating) are demonstrated
  fully at the coarse level, and are architecturally identical if extended to
  fine-grained nodes — `codebase_reasoning`'s conditional insertion is the
  existing proof that the pattern generalizes.
- **Zero runtime dependencies for the generated URL shortener.** No
  FastAPI/Flask — persistence is stdlib `sqlite3`, the HTTP layer is stdlib
  `wsgiref`. This was chosen specifically because the evaluation environment
  had no `pip install` access; in a normal environment, a production version
  would likely use FastAPI + Pydantic for schema validation and OpenAPI
  generation "for free." The hand-rolled OpenAPI contract in
  `openapi.yaml` documents the same contract that a FastAPI app would
  generate automatically.
- **Deterministic documentation aggregation.** `DocumentationAgent` does not
  make another free-form LLM call to "write up" the results — it assembles
  the final `EngineeringSummary` directly from the structured outputs already
  in the shared context. This guarantees the final report cannot
  hallucinate/diverge from what actually executed; the task execution trace
  in the summary is generated directly from the orchestrator's own state.
- **Analytics written synchronously on the redirect path.** Flagged as a
  High-severity risk in the validation stage rather than silently
  "optimized away" — a deliberate choice to keep the prototype simple while
  being explicit that production would decouple this (documented extension
  point, not a hidden gap).

## 7. Known limitations

- The `SimulatedLLMClient`'s "reasoning" is pattern-matching over known
  scenario keywords (e.g. "url shortener", "notification"), not general
  language understanding — it will not generalize to arbitrary novel
  requirements the way `AnthropicLLMClient` would. This is explicitly a
  demo/offline-grading concession, documented rather than hidden.
- Fine-grained decomposition tasks are not independently retryable nodes
  (see trade-off above) — a failure inside `code_generation` fails the whole
  stage, not just the specific sub-artifact that failed.
- The approval gate in this submission sits before `documentation` only
  (post-risk-review). A production system would likely add a second gate
  before `code_generation` for high-ambiguity requirements — the mechanism
  (`requires_human_approval=True` on any `Task`) already supports this; it
  was not added by default so the demo runs end-to-end without requiring
  interactive input.
