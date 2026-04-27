# Planning Agent Guidelines — Global Directive

This document serves as the master template and engineering quality gate for the **Banking AI Agent Platform**. Every agent in this ecosystem must be planned and built according to the standards defined here.

---

## 1. Global Architectural Principles

1.  **Polyrepo Implementation:** Each agent is a standalone entity with its own repository, Docker environment, and API.
2.  **Stateless Execution:** Individual agents are stateless. Global state is managed by the central Orchestrator (Agent 5) and persisted in Delta Lake.
3.  **Standardized Handshakes:** All inter-agent communication happens via versioned Pydantic models.
4.  **Auditability by Design:** Every agent must follow the **Audit Contract** to allow **Agent 7 (The Auditor)** to perform programmatic quality checks.

---

## 2. Core Technology Stack (Non-Negotiable)

| Layer | Technology | Standard |
|---|---|---|
| **Compute** | **PySpark** | Use DataFrame API. No RDDs. No native Python loops on large sets. |
| **Orchestration** | **LangGraph** | Compiled StateGraphs. No sequential LangChain "Chains". |
| **Data Contract** | **Pydantic v2** | Strict typing for all agent I/O. |
| **Logging** | **Structlog** | Structured JSON logs for observability. No `print()` calls. |
| **Observability** | **MLflow** | Capture parameters, artifacts, and metrics. |
| **API** | **FastAPI** | Non-blocking execution using `run_in_threadpool`. |
| **Platform** | **Databricks** | Remote execution via `databricks-connect` and Unity Catalog is mandatory for BOTH Dev and Prod environments. Dev targets `dev_banking_agents` catalog, Prod targets `prod_banking_agents`. No local file-based Delta. |

---

## 3. The 8-Dimension Engineering Framework (Planning Template)

Every agent implementation plan must include a "Framework Coverage" section addressing these 8 dimensions:

### 1. System Design
- **Agent Pattern:** (e.g., ReAct, Deterministic DAG, Plan-and-Execute).
- **Control Flow:** Define the LangGraph nodes and edge logic.
- **Failures:** Define explicit failure modes and fallback paths.

### 2. Tools & Contract
- **Schemas:** Define Pydantic models for every tool input/output.
- **Validation:** Define how inputs are sanitized and validated.
- **Resource Guard:** Document memory/CPU constraints. **Mandatory:** Define the data sampling pushdown rule (`.sample()` or `.limit()`) used when `APP_ENV=dev` to preserve Databricks compute costs and ensure sub-second dev execution loops.

### 3. Retrieval Engineering
- **Retrieval Posture:** Define what data is accessed (Note: This platform is primarily structured data retrieval via Spark, not RAG).
- **Context Management:** Define how LLM context window is managed (summarization, truncation).

### 4. Reliability Engineering
- **Retries:** Define retry policies for LLM calls (e.g., exponential backoff).
- **Stability:** Define idempotency keys and state recovery mechanisms.
- **SLA:** Define target latency per agent run.

### 5. Security & Safety
- **Data Safety:** Define PII detection and masking strategy.
- **Prompt Injection:** Define posture against malicious inputs (especially for user-facing agents).
- **Sanitization:** All LLM outputs must be parsed as JSON and validated via Pydantic — never executed directly.

### 6. Evaluation & Observability
- **Testing:** Define Unit, Integration (no-LLM), and E2E (live-LLM) suites.
- **Golden Sets:** Define curated input/output pairs. These MUST be exposed via the `/eval/dataset` endpoint per the Audit Contract.
- **Tracing:** Define what the structured logs must capture (durations, tokens, errors). Integrate with MLflow for central observability.
- **External Evaluation:** Every agent will be programmatically audited by **Agent 7 (The Auditor)** using its golden dataset.

### 7. Product Thinking
- **Use Case:** Define the specific business value or user journey.
- **Success Metrics:** Define what "success" looks like (e.g., BK detection precision > 80%).
- **Cost Model:** Define estimated token costs and model usage.

### 8. Human-in-the-Loop (HITL)
- **Gatekeeper:** Define if/where a human reviewer is required.
- **Intervention:** Define how the agent pauses state for review.

---

## 4. Planning Agent Instructions

When tasked with planning a new agent:

1.  **Research First:** Check for existing agent code in the corresponding agent repo (if this is an update, not a clean-slate build).
2.  **Gap Analysis:** Compare current state against the 8-Dimension Framework.
3.  **Draft Plan:** Create a phase-based implementation plan (Scaffolding → Tools → Agent → API → UI → Testing).
4.  **Enforce Stack:** Ensure the requirements and Dockerfiles mirror the Global Tech Stack.
5.  **Output Guidelines:** Create a local `GEMINI.md` for the specific agent repo to guide future coding sessions.
6.  **Audit Readiness:** Ensure the agent implements the `/eval/dataset` endpoint before Phase 6 completion.

---

## 5. The Audit Contract (Standard for Agent 7)

To allow **Agent 7 (The Auditor)** to programmatically evaluate any agent in the polyrepo, every agent must implement the following:

### A. Endpoint: `GET /eval/dataset`
- **Output:** A JSON list of `EvaluationSample` objects.
- **Structure:**
  ```json
  [
    {
      "sample_id": "cust_table_001",
      "input": { ... agent-specific SourceConfig ... },
      "expected_output": { ... agent-specific Pydantic model ... },
      "evaluation_type": "precision_recall"
    }
  ]
  ```

- **Valid `evaluation_type` values:**

  | Value | Scorer | When to Use |
  |---|---|---|
  | `schema_only` | Schema Scorer | Validate output structure matches expected Pydantic model (no value comparison) |
  | `precision_recall` | Logic Scorer | Compare predicted vs expected fields for precision/recall/F1 |
  | `sql_ast_match` | SQL Scorer | Parse and compare SQL ASTs using SQLGlot (Agent 6) |
  | `fuzzy_match` | Fuzzy Scorer | Token-level similarity for free-text fields (thresholds configurable) |
  | `semantic_match` | Semantic Judge | LLM-as-judge evaluation (optional, disabled by default) |

### B. Observability Requirement
- All agents must use **MLflow Tracing**.
- All agent runs triggered by the Auditor should carry a `request_source: "auditor"` header to distinguish eval runs from production runs in the logs.

### C. Golden Data Storage
- Golden data (CSV tables, expected JSON) must live inside the agent repo under `tests/fixtures/golden/`.
- The `/eval/dataset` endpoint should dynamically serve this data.

