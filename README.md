# OS Agent

An agentic, graph-based OS control loop that uses LangGraph and LLMs to safely plan, classify risk, verify, and audit local operating system actions.

##  Architecture Overview

The agent is structured as a deterministic state machine (directed graph) to ensure safety and predictability:

```mermaid
graph TD
    UserQuery[User Query] --> PlannerNode[Planner Node]
    PlannerNode --> RiskClassifier[Risk Classifier]
    RiskClassifier --> RouterNode{Router Node}
    
    RouterNode -- "Low Risk (Auto-Execute)" --> ExecutorNode[Tool Executor]
    RouterNode -- "Medium/High Risk" --> HumanConfirm[Human Confirmation]
    RouterNode -- "Unsafe/Refusal" --> RefuseNode[Refusal Node]
    
    HumanConfirm -- Approved --> ExecutorNode
    HumanConfirm -- Denied --> RefuseNode
    
    ExecutorNode --> VerifierNode[Verifier Node]
    VerifierNode -- "Success / Exhausted Retries" --> AuditLog[Audit Log & Response]
    RefuseNode --> AuditLog
```

### Key Nodes
1. **Planner (LLM)**: Parses user intent and compiles a structured list of execution steps matching a strict JSON schema.
2. **Risk Classifier (Code-level)**: Resolves paths, prevents directory traversals, blocks blacklisted commands, and classifies risk levels.
3. **Router**: Dispatches steps based on the risk level (Auto-execute, Human Confirm, or Refusal).
4. **Tool Executor**: Dispatches actions to local Python wrappers (file ops, processes, command execution).
5. **Verifier (Code-level)**: Confirms the physical outcome (e.g. file existence) and retries on failure up to 2 times.
6. **Audit Logger**: Appends immutable records to the run log (`logs/audit.jsonl`).

---

##  Setup & Configuration

1. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Environment Variables**:
   Copy `.env.example` to `.env` and fill in your Cloudflare credentials:
   ```bash
   cp .env.example .env
   ```

3. **Run the Agent**:
   ```bash
   python scripts/run_agent.py
   ```

---

##  Future Enhancements

* **Tool RAG (Retrieval-Augmented Generation for Tools)**: 
  When the agent expands to support hundreds of granular OS/system tools, injecting all tool schemas into the LLM's system prompt will cause context window bloat and degrade performance. We will implement a Tool RAG system to dynamically embed, index, and retrieve only the top-$N$ most relevant tool definitions based on the user's query before sending it to the Planner.
* **Fine-grained Path Sandboxing**:
  Stricter containerized execution permissions for filesystem utilities.