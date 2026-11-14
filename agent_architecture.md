```text
                                 ┌─────────────────────┐
                                 │     User Query      │
                                 └──────────┬──────────┘
                                            │
                                            ▼
   ┌───────────────────────┐     ┌─────────────────────────────────┐
   │ Qdrant Vector Store   │────►│ Planner Node (LLM)              │◄─────────────────────────┐
   │ - Dynamic Few-Shot    │     │ Model: GLM-4.7-Flash            │                          │
   │ - BGE-M3 (1024-dim)   │     │ - Parses intent                 │                          │
   │ - Step Budget (≤ 10)  │     │ - Direct Answer / Clarification │                          │
   └───────────────────────┘     │ - Generates structured plan     │                          │
                                 └────┬───────────────────────┬────┘                          │
                                      │                       │                               │
                Multi-Step Plan JSON  │                       │ Direct Answer /               │
                                      ▼                       │ Clarification                 │
                         ┌─────────────────────────────┐      │                               │
                         │ Risk Classifier (Code-Level)│      │                               │
                         │ NOT an LLM — Plain Python   │      │                               │
                         │ - PathGuard sandbox check   │      │                               │
                         │ - Denylist pattern matching │      │                               │
                         │ - Assigns risk tier         │      │                               │
                         └──────────────┬──────────────┘      │                               │
                                        │                     │                               │
              ┌─────────────────────────┼─────────────────────┼─────────┐                     │
              │                         │                     │         │                     │
              ▼                         ▼                     │         ▼                     │
   ┌────────────────────┐    ┌──────────────────────┐         │   ┌────────────────────┐      │
   │ Auto-Execute       │    │ Human-in-the-Loop    │         │   │ Refuse Node        │      │
   │ - Low risk         │    │ - Medium / High risk │         │   │ - Denylist target  │      │
   │ - Read-only queries│    │ - Terminal prompt    │         │   │ - Path traversal   │      │
   │ - Reversible       │    │ - Awaiting user      │         │   │ - Fail-closed      │      │
   └──────────┬─────────┘    └──────────┬───────────┘         │   └──────────┬─────────┘      │
              │                         │                     │              │                │
              │         Approved by User│ (Declined -> Refuse)│              │                │
              └───────────────┬─────────┘                     │              │                │
                              │                               │              │                │
                              ▼                               │              │                │
              ┌─────────────────────────────────┐             │              │                │
              │ Tool Executor                   │◄────────┐   │              │                │
              │ Deterministic Python Primitives │         │   │              │                │
              │ - File Manager (pathlib/shutil) │         │   │              │                │
              │ - Process Manager (psutil)      │         │   │              │                │
              │ - System Monitor (psutil)       │         │   │              │                │
              │ - Utility (calculate)           │         │   │              │                │
              └───────────────┬─────────────────┘         │   │              │                │
                              │                           │   │              │                │
                              ▼                           │   │              │                │
              ┌─────────────────────────────────┐         │   │              │                │
              │ Physical Verifier (Code-Level)  │         │   │              │                │
              │ NOT an LLM — Plain Python       │         │   │              │                │
              │ - Confirms physical OS outcome  │         │   │              │                │
              │ - Checks disk bytes & PID state │         │   │              │                │
              └───────────────┬─────────────────┘         │   │              │                │
                              │                           │   │              │                │
        ┌─────────────────────┼───────────────────────────┘   │              │                │
        │                     │ [Transient Error: Attempts < 2]              │                │
        │                     ▼                               │              │                │
        │       ┌─────────────────────────────────┐           │              │                │
        │       │ Verified Success / Max Retries  │           │              │                │
        │       └─────────────┬───────────────────┘           │              │                │
        │                     │                               │              │                │
        │ [Hard Failure:      └────────────────────────┐      │              │                │
        │  Replans < 1]                                │      │              │                │
        │                                              ▼      ▼              ▼                │
        │                                 ┌─────────────────────────────────────────────────┐ │
        │                                 │ Audit Log & Summarizer Node                     │ │
        │                                 │ - Immutable JSON audit trail of all steps       │ │
        │                                 │ - Summarizer LLM: User-facing final report      │ │
        └─────────────────────────────────┤ - Bounded execution guarantee (≤ 14 cycles)     ├─┘
                                          └────────────────────┬────────────────────────────┘
                                                               │
                                                               ▼
                                                  ┌─────────────────────────┐
                                                  │ Terminal Response (END) │
                                                  └─────────────────────────┘
```

| Node                   | LLM? | Implementation Details                                                                 |
| :--------------------- | :--: | :------------------------------------------------------------------------------------- |
| **Planner**            |  ✅  | Cloudflare Workers AI (`glm-4.7-flash`) + Qdrant dynamic few-shot RAG (`GOLD_PLANS`)   |
| **Risk Classifier**    |  ❌  | Deterministic Python; checks `PathGuard` workspace boundary & regex denylists          |
| **Router**             |  ❌  | Conditional state machine dispatching to Auto-Execute, HITL, or Refusal                |
| **Human Confirm**      |  ❌  | Interactive terminal approval gate for destructive operations (`medium` / `high` risk) |
| **Refuse**             |  ❌  | Fail-closed security guard; blocks unauthorized paths or forbidden targets            |
| **Tool Executor**      |  ❌  | Strictly typed Python primitives (`psutil`, `pathlib`, `shutil`, `zipfile`)            |
| **Verifier**           |  ❌  | Physical OS state inspector; drives mechanical retries ($\le 2$) & replanning ($\le 1$)|
| **Audit & Summarizer** |  ✅  | Writes JSON audit log + calls `Summarizer` LLM for human-friendly execution report     |
