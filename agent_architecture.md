                                ┌─────────────────────┐
                                │   User Query        │
                                └─────────┬───────────┘
                                          │
                                          ▼
                          ┌─────────────────────────────────┐
                          │ Planner Node                    │
                          │ Model: 1 LLM (e.g. GPT-4o-mini  │
                          │        or Claude Haiku)         │        ## Plan-and-Execute and ReAct Hybrid agent ##
                          │ Role:                           │
                          │ - Understand intent             │     ## @cf/meta/llama-3.2-3b-instruct -> summarization ##
                          │ - Break query into steps        │
                          │ - Pick tools + draft a plan     │
                          └──────────────┬──────────────────┘
                                         │
                                         ▼
                          ┌───────────────────────────────────┐
                          │ Risk Classifier (code-level)      │
                          │ NOT an LLM — plain Python         │
                          │ Responsibilities:                 │
                          │ - Check plan against deny-list    │
                          │ - Resolve paths, block traversal  │
                          │ - Classify risk tier              │
                          └───────────────┬───────────────────┘
                                          │
                ┌─────────────────────────┼─────────────────────────┐
                │                         │                         │
                ▼                         ▼                         ▼
     ┌────────────────────┐     ┌──────────────────────┐    ┌────────────────────┐
     │ Auto-Execute       │     │ Human Confirm        │    │ Refuse             │
     │ - Low risk         │     │ - Destructive        │    │ - Protected path   │
     │ - Reversible       │     │ - Batch operations   │    │ - Ambiguous intent │
     │ - Read-only queries│     │ - Above amount/scope │    │ - Never executes   │
     └──────────┬─────────┘     └──────────┬───────────┘    └──────────┬─────────┘
                │                          │                           │
                └─────────────┬────────────┘                           │
                              │                                        │
                              ▼                                        │
                ┌─────────────────────────────────┐                    │
                │ Tool Executor                   │                    │
                │ Local Python Tools              │                    │
                │ - os / shutil / pathlib         │                    │
                │ - psutil (system monitor)       │                    │
                │ - subprocess (process control)  │                    │
                │ - send2trash (soft delete)      │                    │
                └──────────────┬──────────────────┘                    │
                               │                                       │
                               ▼                                       │
                ┌─────────────────────────────────┐                    │
                │ Verifier (code-level)           │                    │
                │ NOT an LLM — plain Python       │                    │
                │ Responsibilities:               │                    │
                │ - Confirm real outcome occurred │                    │
                │ - Catch failed/partial actions  │                    │
                │ - On failure: retry ≤2, else    │                    │
                │   escalate to human             │                    │
                └──────────────┬──────────────────┘                    │
                               │                                       │
                               ▼                                       ▼
                          ┌─────────────────────────────────────────────────┐
                          │ Audit Log & Response                            │
                          │ - Every plan, decision, diff                    │
                          │ - Every tool call + result                      │
                          │ - Timestamped, immutable log                    │
                          │ - Summary sent back to user                     │
                          └─────────────────────────────────────────────────┘


    | Node              | LLM? | Notes                                  |
    | ----------------- | ---- | --------------------------------------- |
    | Planner            | ✅   | Single model, understands + plans       |
    | Risk Classifier    | ❌   | Deterministic, code-level, deny-list    |
    | Auto-Execute       | ❌   | Routing only, no reasoning              |
    | Human Confirm      | ❌   | Waits for explicit approval             |
    | Refuse             | ❌   | Fail-closed, never touches executor     |
    | Tool Executor       | ❌   | Direct Python function calls            |
    | Verifier            | ❌   | Deterministic outcome check             |
    | Audit Log & Response| ❌   | Logging + final summary to user         |