# Banking AI Agent Platform — High-Level Architecture Plan
> Sathish Thandhari · April 2026 · End-to-End Agentic Data Pipeline Portfolio

---

## 1. Platform Vision

Build a **production-grade, end-to-end agentic data pipeline** on Databricks + Delta Lake using LangGraph and open-source Python. The platform ingests raw synthetic banking data and autonomously:

1. **Profiles** it (schema, stats, patterns, relationships)
2. **Models** it (infers a Data Vault 2.0 entity design)
3. **Builds** the pipeline (generates dbt-databricks vault code)
4. **Validates** it (DQ rules, immutable audit trail)
5. **Orchestrates** everything (stateful LangGraph graph, HITL checkpoints)
6. **Serves** governed answers (NL2SQL on Unity Catalog semantic metrics)
7. **Audits** everything (**Agent 7** — central quality gate for all agents)

**Raw banking data → governed semantic layer** — fully automated, audited, and agent-driven.

---

## 2. System Context

```
┌────────────────────────────────────────────────────────────────────────┐
│                        PLATFORM BOUNDARY                               │
│                                                                        │
│  ┌──────────────┐    ┌──────────────┐    ┌───────────────────────┐    │
│  │  Synthetic   │    │   Agent      │    │   Databricks Free     │    │
│  │  Banking     │───▶│   Runtime    │◀──▶│   Edition             │    │
│  │  Data (Faker)│    │   (Docker)   │    │   - Unity Catalog     │    │
│  └──────────────┘    └──────┬───────┘    │   - Delta Lake        │    │
│                             │            │   - Databricks Jobs   │    │
│                    ┌────────▼────────┐   │   - MLflow            │    │
│                    │  LLM Layer      │   └───────────────────────┘    │
│                    │  LiteLLM router │          ▲                     │
│                    │  - Gemini Flash │          │ audit traces        │
│                    │    (primary)    │   ┌──────┴───────────────┐     │
│                    │  - Gemini Pro   │   │  Agent 7 — Auditor   │     │
│                    │    (Agent 2)    │   │  (MLflow Eval)       │     │
│                    │  - Ollama       │   └──────────────────────┘     │
│                    │    (offline)    │                                │
│                    └─────────────────┘                                │
└────────────────────────────────────────────────────────────────────────┘
```

**Architecture Principle:** Docker owns the agent brain. Databricks owns the data layer.

---

## 3. Agent Topology

Seven agents connected through a central orchestrator, plus a central auditor. Each agent is independently deployable via FastAPI and wired together in month 6.

```
                          ┌─────────────────────────┐
                          │   Agent 5 — Orchestrator │
                          │   LangGraph state machine │
                          │   Human-in-the-loop HITL  │
                          └────────────┬────────────┘
                                       │ routes tasks
           ┌────────────────────────────┼──────────────────────────┐
           │                            │                           │
           ▼                            ▼                           ▼
   ┌───────────────┐           ┌────────────────┐         ┌─────────────────┐
   │ Agent 1       │           │ Agent 3        │         │ Agent 6         │
   │ Data Profiler │──────────▶│ DV2.0 Pipeline │         │ Semantic Layer  │
   └───────┬───────┘           │ Builder        │         │ (NL2SQL)        │
           │ ProfileReport     └───────┬────────┘         └─────────────────┘
           ▼                           │ dbt models
   ┌───────────────┐                   ▼
   │ Agent 2       │           ┌────────────────┐         ┌─────────────────┐
   │ Data Modeling │──────────▶│ Agent 4        │         │ Agent 7         │
   │ (DV2.0 spec)  │           │ DQ & Audit     │         │ Auditor Agent   │
   └───────────────┘           └────────────────┘         └────────┬────────┘
                                                                   │ observes all
                                                                   ▼
                                                         MLflow Evaluation Dashboard
```

**Data lineage:** Raw tables → ProfileReport (Delta) → DV2.0 Spec → dbt code → validated vault → semantic metrics → NL answers

### Agent Reasoning Patterns

| Agent | Pattern | Rationale |
|---|---|---|
| Agent 1 — Profiling | **Deterministic DAG** | Fixed-order tool execution (Schema → Stats → Pattern → PII → Relation), then LLM interpretation. No LLM-decided tool routing. |
| Agent 2 — Modeling ★ | **Plan-and-Execute + Reflection** | Multi-step reasoning with self-critique. Hardest task — needs planning loop. |
| Agent 3 — Builder | **Deterministic DAG** | No LLM loop. DV2Spec → template-based code gen. LLM only for edge cases. |
| Agent 4 — DQ & Audit | **Rule engine + LLM remediation** | Validation is deterministic. LLM only invoked on failure to suggest fixes. |
| Agent 5 — Orchestrator | **State Machine (LangGraph)** | Predefined node sequence, conditional edges, HITL interrupts, retry branches. |
| Agent 6 — Semantic | **ReAct (tool-use)** | Intent → metric lookup → SQL gen → observe result → format. |
| Agent 7 — Auditor | **Deterministic DAG** | Fetch golden dataset → run predictions → deterministic scoring → persist audit → publish summary. Semantic judge optional. |

---

## 4. Infrastructure Architecture

### 4.1 Environment Split (Unified Databricks Strategy)

**Architecture Principle:** The FastAPI application layer (Agent Brain) runs locally or in Docker for blazing-fast iteration. However, **all data operations and PySpark executions** route natively to Databricks using Unity Catalog. We separate Dev and Prod logically, not physically.

| Concern | Dev Environment (`APP_ENV=dev`) | Prod Environment (`APP_ENV=prod`) |
|---|---|---|
| Agent Execution | Local Python / Docker (`uvicorn` hot-reload) | Docker container on secure server / Databricks Jobs |
| PySpark compute | Serverless / interactive cluster via `databricks-connect` | Serverless / interactive cluster via `databricks-connect` |
| Storage Target | Unity Catalog: `dev_banking_agents` | Unity Catalog: `prod_banking_agents` |
| Data Read Volume | Automatic `.sample()` or limit applied | Full dataset processed |
| MLflow Tracking | `dev_experiments` path | `prod_experiments` path |

**Dev workflow:** Build and iterate locally. By targeting a `dev` Unity Catalog and using data sampling, developers get instant feedback and no infrastructure drift. Deploy to the `prod` catalog for full end-to-end demonstrations.

### 4.2 Docker Services

Docker only hosts the stateless components. Each agent is its own Docker service in its own polyrepo, each on a dedicated port:

| Agent | Service | Port |
|---|---|---|
| Agent 1 — Profiling | `agent1-api` | `:8001` |
| Agent 2 — Modeling | `agent2-api` | `:8002` |
| Agent 3 — Builder | `agent3-api` | `:8003` |
| Agent 4 — DQ & Audit | `agent4-api` | `:8004` |
| Agent 5 — Orchestrator | `agent5-api` | `:8005` |
| Agent 6 — Semantic | `agent6-api` | `:8006` |
| Agent 7 — Auditor | `agent7-api` | `:8007` |
| UI (Streamlit) | `ui` | `:8501` |

Each agent's `docker-compose.yml` runs its own FastAPI service. No Bitnami PySpark clusters required — all Spark operations route to Databricks.

### 4.3 Dev ↔ Prod Portability (The 1-Line Config Swap)

Because the infrastructure is unified on Databricks, shifting from Dev to Prod requires zero code swaps. You modify one `.env` variable, which propagates across all data tools and SQL generation:

```
# .env
APP_ENV=dev  # or 'prod'
TARGET_CATALOG=dev_banking_agents
LLM_PROVIDER=gemini/gemini-3.0-flash
DATABRICKS_HOST=...
DATABRICKS_TOKEN=...
```

**Data Sampling Automation:**
To achieve near-instant execution in local development while using cloud storage, all agent data ingestion tools enforce this pattern:
```python
df = spark.read.table(f"{target_catalog}.raw.customer")
if os.getenv("APP_ENV") == "dev":
    df = df.sample(fraction=0.01) # Sub-second data processing loop
```

All agent logic, Pydantic models, LangGraph graphs, and tool code are **identical** across both environments.

---

## 5. Agent Specifications

### Agent 1 — Data Profiling Agent
**Input:** Source config (table path, format, system name)  
**Output:** Versioned `ProfileReport` written to Delta Lake  
**FastAPI endpoint:** `POST /profile`

```
Raw table (CSV/Parquet/Delta)
        │
        ▼  PySpark reads into DataFrame
┌───────────────────────────────────┐
│        LangGraph Agent Loop        │
│  ┌──────────┐  ┌───────────────┐  │
│  │Schema    │  │Stats Tool     │  │
│  │Tool      │  │null%, card,   │  │
│  │types,PKs │  │distributions  │  │
│  └──────────┘  └───────────────┘  │
│  ┌──────────┐  ┌───────────────┐  │
│  │Pattern   │  │Relation Tool  │  │
│  │Tool      │  │FK hints,      │  │
│  │IBAN/PAN  │  │join scoring   │  │
│  └──────────┘  └───────────────┘  │
│              │                     │
│       LLM Interpretation           │
│  entity names, BK suggestions,     │
│  DQ flags, confidence scores       │
└─────────────────┬─────────────────┘
                  │
                  ▼
           ProfileReport (Pydantic v2)
                  │
                  ▼
         Delta Lake: /profiling_reports
```

**Key models:** `ProfileReport`, `ColumnSchema`, `StatsProfile`, `FKHint`, `LLMInterpretation`

---

### Agent 2 — Data Modeling Agent ★ (Hardest)
**Input:** `ProfileReport` from Agent 1  
**Output:** `DV2Spec` (Pydantic) — entity design, NOT code  
**FastAPI endpoint:** `POST /model`

```
ProfileReport
      │
      ▼
┌──────────────────────────────────┐
│      LangGraph Reasoning Loop     │
│                                   │
│  Step 1: Business entity recog.   │
│  → Which tables are core entities?│
│                                   │
│  Step 2: Business key inference   │
│  → customer_id vs account_id?     │
│                                   │
│  Step 3: Descriptor vs Satellite  │
│  → What changes over time?        │
│                                   │
│  Step 4: Relationship mapping     │
│  → Hub–Link–Satellite topology    │
│  → Non-historized Links?          │
│                                   │
│  Step 5: LLM design review        │
│  → Sanity-check the graph         │
└────────────────┬─────────────────┘
                 │
                 ▼
         DV2Spec (Pydantic v2)
       { hubs, links, satellites,
         pit_tables, business_vault,
         info_mart }
```

**Why separate from Agent 3:** Agent 2 reasons *semantically* (what are the entities?). Agent 3 reasons *structurally* (which dbtvault macro, how to handle effectivity sats?). Two distinct reasoning tasks.

---

### Agent 3 — DV2.0 Pipeline Builder ★
**Input:** `DV2Spec` from Agent 2  
**Output:** dbt-databricks model files + Jinja macros (dbtvault)  
**FastAPI endpoint:** `POST /build`

```
DV2Spec
    │
    ▼
┌────────────────────────────────────┐
│       Code Generation Loop          │
│                                     │
│  Hub generator   → hub_*.sql        │
│  Link generator  → lnk_*.sql        │
│  Sat generator   → sat_*.sql        │
│  PIT generator   → pit_*.sql        │
│  Bridge gen.     → brg_*.sql        │
│  BV generator    → bv_*.sql         │
│  Info mart gen.  → mart_*.sql       │
│                                     │
│  SQLGlot transpilation              │
│  (PySpark fallback if dbt blocked)  │
└────────────────────┬────────────────┘
                     │
                     ▼
            dbt-databricks project/
            ├── models/raw_vault/
            ├── models/business_vault/
            ├── models/info_mart/
            └── dbt_project.yml
```

**DV2.0 Layer Sequence:**
```
Hubs + Links + Satellites → PIT tables → Business Vault → Info Mart
```

---

### Agent 4 — DQ & Audit Agent
**Input:** dbt project from Agent 3 + source data + raw-to-vault mappings  
**Output:** Validation report + reconciliation results + immutable audit log in Delta Lake  
**FastAPI endpoint:** `POST /validate`

```
dbt project + raw tables + vault tables
         │
         ▼
┌─────────────────────────────────┐
│         Validation Pipeline      │
│                                  │
│  Layer 1: dbt tests              │
│  (unique, not_null, FK checks)   │
│                                  │
│  Layer 2: Great Expectations     │
│  (freshness, distribution,       │
│   statistical drift detection)   │
│                                  │
│  Layer 3: pandera                │
│  (column-level schema contracts) │
│                                  │
│  Layer 4: Data Reconciliation    │
│  (raw → vault row count match,   │
│   key completeness checks,       │
│   aggregate value reconciliation,│
│   orphan/duplicate detection)    │
│                                  │
│  Layer 5: LLM remediation        │
│  (generates fix suggestions for  │
│   each failed rule/recon break)  │
└────────────────┬─────────────────┘
                 │
                 ▼
    Audit log → Delta Lake (immutable)
    (BASEL / RBI / SOX requirement)
```

---

### Agent 5 — Orchestrator
**Input:** User trigger (API or Streamlit) + global config  
**Output:** End-to-end pipeline execution, state managed across all agents  
**FastAPI endpoint:** `POST /run`

```
User trigger
     │
     ▼
┌──────────────────────────────────────┐
│        LangGraph State Machine        │
│                                       │
│  State: { source_config,              │
│            profile_report,            │
│            dv2_spec,                  │
│            dbt_project,               │
│            validation_report,         │
│            hitl_approvals,            │
│            retry_counts }             │
│                                       │
│  Node: run_profiler  → Agent 1 API    │
│  Node: run_modeler   → Agent 2 API    │
│  HITL checkpoint: approve DV2 spec    │
│  Node: run_builder   → Agent 3 API    │
│  Node: run_validator → Agent 4 API    │
│  HITL checkpoint: approve audit       │
│  Node: run_semantic  → Agent 6 API    │
│                                       │
│  Retry logic on each node             │
│  Fallback to human review on failure  │
└────────────────┬─────────────────────┘
                 │
                 ▼
         Streamlit UI (port 8501)
         Full run status, HITL prompts,
         live log tail, demo surface
```

**Why only 2 HITL checkpoints:**
- Agent 1 output is observational (describes data, no decisions) → low risk → no HITL
- Agent 3 output is derived from an already-approved DV2Spec → deterministic → no HITL
- Agent 6 runs read-only SQL on governed schema → no side effects → no HITL
- **Agents 2 and 4 are the decision gates** where incorrect output cascades downstream → HITL required

---

### Agent 6 — Semantic Layer Agent
**Input:** Natural language question  
**Output:** SQL, result set, governed metric metadata  
**FastAPI endpoint:** `POST /query`

```
"What is the 90-day NPL ratio by branch?"
         │
         ▼
┌──────────────────────────────────────┐
│       NL → Metric → SQL pipeline      │
│                                       │
│  Step 1: Intent parsing               │
│  LLM identifies metric + dimensions   │
│                                       │
│  Step 2: Metric catalog lookup        │
│  dbt Semantic Layer SDK               │
│  → finds npl_ratio metric             │
│                                       │
│  Step 3: SQL generation               │
│  SQLGlot + Unity Catalog schema       │
│  → governs column access              │
│                                       │
│  Step 4: Execution + formatting       │
│  SQL warehouse → result → LLM formats │
└────────────────┬─────────────────────┘
                 │
                 ▼
         { metric, sql, result_table,
           data_lineage, run_metadata }
```

---

### Agent 7 — Auditor (Central Quality Gate)
**Input:** Agent name → fetches golden dataset from target agent's `GET /eval/dataset`  
**Output:** `EvaluationRunSummary` + per-sample `AuditLogRecord` rows in Delta Lake  
**FastAPI endpoints:** `POST /evaluate/{agent_name}`, `GET /runs/{run_id}`, `GET /health`

```
Agent name (e.g., "profiling")
         │
         ▼
┌──────────────────────────────────────┐
│       Deterministic DAG (LangGraph)   │
│                                       │
│  Node 1: load_agent_config            │
│  → reads config/agents.yaml           │
│                                       │
│  Node 2: fetch_golden_dataset         │
│  → GET /eval/dataset from agent       │
│                                       │
│  Node 3: normalize_samples            │
│  → validate each EvaluationSample     │
│                                       │
│  Node 4: run_predictions_batch        │
│  → async HTTP calls to agent endpoint │
│  → bounded concurrency + retry        │
│                                       │
│  Node 5: score_predictions            │
│  → deterministic scorers first        │
│  → semantic judge optional only       │
│                                       │
│  Node 6: persist_audit_artifacts      │
│  → append-only Delta audit rows       │
│                                       │
│  Node 7: publish_mlflow_summary       │
│  → metrics + artifacts to MLflow      │
└────────────────┬─────────────────────┘
                 │
                 ▼
   EvaluationRunSummary (Pydantic v2)
   + Delta: {TARGET_CATALOG}.{TARGET_SCHEMA}.audit_log
   + MLflow: run params, metrics, artifacts
```

**Key models:** `EvaluationSample`, `EvaluationRunRequest`, `EvaluationRunSummary`, `PredictionRecord`, `AuditLogRecord`, `ScoreBreakdown`

**Scoring router:** `schema_only` → schema_scorer, `precision_recall` → logic_scorer, `sql_ast_match` → sql_scorer, `fuzzy_match` → fuzzy_scorer, `semantic_match` → semantic_judge (optional, disabled by default).

**Full specification:** See `eval agent/Eval-agent-product-spec.md` for the complete implementation plan.

---

## 6. Data Architecture

### 6.1 Banking Domain — Source Tables (Faker-generated)

| Table | Rows (target) | Snapshots | Domain |
|---|---|---|---|
| `branch` | 200 | 10 monthly | Reference |
| `product` | 500 | 10 monthly | Reference |
| `customer` | 60–100K | 10 monthly | Master |
| `account` | 60–100K | 10 monthly | Master |
| `loan` | 20–30K | 10 monthly | Transactional |
| `deposit` | 40–60K | 10 monthly | Transactional |
| `collateral` | 10–15K | 10 monthly | Supporting |
| `cashflow` | 100–200K | 10 monthly | Fact |

**Realism features:** Nulls (5–15% on non-PK cols), outliers (IQR method), referential integrity violations (1–3% for DQ agent to catch), format variations (IBAN vs local account number formats).

### 6.2 Unity Catalog Structure

Instead of local flat files, all agents output to their designated environment catalog (`dev_banking_agents` or `prod_banking_agents`).

```
target_catalog (e.g., dev_banking_agents)
└── data_vault (schema)
    ├── raw_customer                  # Landing zone (Agent 1 input)
    ├── raw_account
    ├── raw_loan
    ├── ...
    ├── profiling_reports             # Agent 1 output
    ├── dv2_specs                     # Agent 2 output
    ├── hub_customer                  # Agent 3 output (dbt vault)
    ├── hub_account
    ├── lnk_customer_account
    ├── sat_customer_details
    ├── pit_customer                  # Business Vault
    ├── mart_loan_portfolio           # Info Mart
    └── audit_log                     # Agent 4 output (immutable)
```

### 6.3 Data Vault 2.0 Entity Map (Banking)

```
Hubs (business keys):
  hub_customer    (customer_id)
  hub_account     (account_id)
  hub_product     (product_code)
  hub_branch      (branch_code)
  hub_loan        (loan_id)
  hub_collateral  (collateral_id)
  hub_employee    (employee_id)

Links (relationships):
  lnk_customer_account      (customer ↔ account)
  lnk_account_product       (account ↔ product)
  lnk_account_branch        (account ↔ branch)
  lnk_loan_customer         (loan ↔ customer)
  lnk_loan_collateral       (loan ↔ collateral)

Satellites (descriptors, historized):
  sat_customer_details      (name, DOB, address, KYC status)
  sat_customer_creditrisk   (credit score, risk rating)
  sat_account_balance       (current balance, status, limits)
  sat_loan_status           (stage, disbursed amt, repayment)
  sat_collateral_valuation  (value, valuation date, type)

PIT Tables:
  pit_customer  (snapshot by customer across all sats)
  pit_account   (snapshot by account across all sats)

Business Vault:
  bv_npl_classification     (non-performing loan flag)
  bv_customer_360           (unified customer view)

Info Mart:
  mart_loan_portfolio        (portfolio analytics)
  mart_branch_performance    (branch KPIs)
  mart_regulatory_report     (BASEL/RBI reporting layer)
```

---

## 7. Shared Technology Stack

| Layer | Library | Version | Purpose |
|---|---|---|---|
| Agent framework | LangGraph | latest | Stateful agent graphs |
| Tools | LangChain | latest | Tool definitions + chains |
| LLM routing | LiteLLM | latest | Gemini / Groq / Ollama / OpenAI switch |
| Compute | PySpark | 3.5.x | DataFrame operations |
| Storage | delta-spark | 3.x | Delta Lake read/write |
| SQL + modeling | SQLGlot | latest | SQL parsing and transpilation |
| DV2.0 codegen | dbtvault | latest | Hub/Link/Sat macros |
| dbt adapter | dbt-databricks | latest | dbt on SQL Warehouse |
| dbt API | dbt-core | latest | Programmatic dbt runs |
| Profiling | ydata-profiling | latest | Statistical baseline |
| DQ rules | Great Expectations | latest | Rule-based validation |
| Schema contracts | pandera | latest | Column-level checks |
| Schemas | Pydantic v2 | 2.x | All agent I/O models |
| Data gen | Faker | 25.x | Synthetic banking data |
| API layer | FastAPI | latest | Agent HTTP interface |
| UI | Streamlit | latest | Demo surface |
| LLM (primary) | Gemini 3.0 Flash | — | Free tier via Google AI Studio. Agents 1, 3, 4, 5, 6, 7. |
| LLM (reasoning) | Gemini 3.0 Pro | — | Deep reasoning for Agent 2 and Agent 7 (as Judge). User has Gemini Pro subscription with API access. |
| LLM (offline) | Ollama + llama3.1:8b | — | Zero-cost offline fallback when internet unavailable |
| LLM (optional demo) | OpenAI gpt-4o-mini | ~$0.01/run | Optional — only if Gemini output needs polish for Loom recordings |
| Testing | pytest | latest | Unit + integration |
| Evaluation | MLflow Evaluate | latest | Agent 7 core engine |
| Docs | mkdocs | latest | Architecture site |

---

## 8. Inter-Agent Contract (Pydantic I/O)

All agents communicate via versioned Pydantic models. No agent reads another agent's Delta tables directly — all reads go through the FastAPI contract.

```
Agent 1 OUT  →  ProfileReport     →  Agent 2 IN
Agent 2 OUT  →  DV2Spec           →  Agent 3 IN
Agent 3 OUT  →  BuildManifest     →  Agent 4 IN
Agent 4 OUT  →  ValidationReport  →  Agent 5 / Orchestrator
Agent 5      →  RunState          →  All agents (shared LangGraph state)
Agent 6 IN   →  NLQuery           →  NL question string
Agent 6 OUT  →  QueryResult       →  SQL + result + lineage
```

**Contract Registry:**

Each contract model is owned by the agent that produces it. Field-level schemas are defined in the owning agent's product spec and code — not duplicated here. When building a downstream agent, read the upstream agent's `shared/models/` to understand the contract.

| Contract Model | Owner | Consumers | Defined In | Version | Status |
|---|---|---|---|---|---|
| `ProfileReport` | Agent 1 | Agent 2, Agent 5, Agent 7 | `profiling agent/src/models/profile_report.py` | 2.0.0 | ✅ Built |
| `SourceConfig` | Agent 1 | Agent 1 (input), Agent 7 | `profiling agent/src/models/source_config.py` | 1.0.0 | ✅ Built |
| `DV2Spec` | Agent 2 | Agent 3, Agent 5, Agent 7 | TBD — Agent 2 not yet built | — | ⏳ Planned |
| `BuildManifest` | Agent 3 | Agent 4, Agent 5 | TBD — Agent 3 not yet built | — | ⏳ Planned |
| `ValidationReport` | Agent 4 | Agent 5, Agent 7 | TBD — Agent 4 not yet built | — | ⏳ Planned |
| `RunState` | Agent 5 | All agents (orchestrator state) | TBD — Agent 5 not yet built | — | ⏳ Planned |
| `NLQuery` | Agent 6 (input) | Agent 6 | TBD — Agent 6 not yet built | — | ⏳ Planned |
| `QueryResult` | Agent 6 | Agent 5, Agent 7 | TBD — Agent 6 not yet built | — | ⏳ Planned |
| `EvaluationSample` | Per-agent | Agent 7 (via `/eval/dataset`) | Each agent's `tests/fixtures/golden/` | 1.0.0 | ✅ Defined |
| `EvaluationRunSummary` | Agent 7 | Agent 5, dashboards | `eval agent/Eval-agent-product-spec.md` | 1.0.0 | ✅ Defined |

**Schema versioning:** Every Pydantic model carries `schema_version: str = "1.0.0"`. Breaking changes require a major version bump and migration script.

**What constitutes a breaking change:**

| Change Type | Classification | Action Required |
|---|---|---|
| Adding a field with a default value | **Non-breaking** (minor bump) | No downstream changes needed |
| Adding a required field without default | **Breaking** (major bump) | Update all downstream consumers |
| Renaming a field | **Breaking** (major bump) | Migration script required |
| Removing a field | **Breaking** (major bump) | Migration script required |
| Changing a field's type | **Breaking** (major bump) | Migration script required |
| Adding a new enum value | **Non-breaking** (minor bump) | Downstream should handle unknown values gracefully |

**Versioning protocol:**
1. Migration scripts live in `shared/migrations/` inside the source agent repo (the agent that owns the model).
2. Downstream agents validate `schema_version` on ingestion: minor version mismatch → warning log, major version mismatch → hard fail with descriptive error.
3. Polyrepo propagation workflow: (1) Update model in source agent → (2) Run source agent tests → (3) Copy updated `shared/models/` to downstream repos → (4) Run downstream tests → (5) If any fail, write migration script.

**Retrieval posture:** This is a structured data processing pipeline, not a RAG system. No vector DB, no embeddings. Agent 2 uses few-shot DV2.0 examples embedded in the system prompt (~20 static patterns). Agent 6 uses structured API lookup against dbt Semantic Layer / Unity Catalog metadata. All other agents operate on fully specified input.

**Idempotency:** Every run produces a `run_id` (UUID). Agent outputs are partitioned by `run_id` in Delta Lake. Re-running with the same `run_id` overwrites the same partition — safe to retry without accumulating duplicates.

---

## 9. LLM Strategy

### Per-Agent Model Selection

| Agent | Model | Why this model |
|---|---|---|
| Agent 1 — Profiling | **Gemini 3.0 Flash** | Structured I/O (JSON in → JSON out). Speed matters for batch profiling. Reasoning depth not needed — tools do the analysis. |
| Agent 2 — Modeling ★ | **Gemini 3.0 Pro** | Deep multi-step reasoning: entity recognition, BK inference, Hub/Link/Sat classification. Hardest task — needs Pro's reasoning depth. |
| Agent 3 — Builder | **Gemini 3.0 Flash** | Template-based code gen. LLM only for edge cases. Flash is sufficient. |
| Agent 4 — DQ & Audit | **Gemini 3.0 Flash** | Rule evaluation, structured checks. LLM only for remediation suggestions. |
| Agent 5 — Orchestrator | **None (v1)** | Pure LangGraph routing. No LLM calls. LLM may be added in v2 for dynamic error interpretation. |
| Agent 6 — Semantic | **Gemini 3.0 Flash** | Intent parsing + SQL gen. Structured task. Flash handles it well. |
| Agent 7 — Auditor | **Gemini 3.0 Pro** (optional) | Semantic judge only — disabled by default. Deterministic scorers are primary. |

### Fallback Chain

| Priority | Model | Cost | When |
|---|---|---|---|
| **1. Primary** | **Gemini 3.0 Flash** (Google AI Studio free tier) | Free | Default for Agents 1, 3, 4, 6 |
| **2. Reasoning** | **Gemini 3.0 Pro** (Gemini Pro subscription API) | Included in subscription | Agent 2 only — deep reasoning tasks |
| **3. Offline** | Ollama + llama3.1:8b | Free | When internet is unavailable |
| **4. Optional demo** | OpenAI gpt-4o-mini | ~$0.01/run | Only if Gemini output needs extra polish for Loom recordings |

**Switching:** LiteLLM reads `LLM_PROVIDER` from `.env`. No code change required — `litellm.completion(model="gemini/gemini-3.0-flash", ...)` or `litellm.completion(model="gemini/gemini-3.0-pro", ...)` works out of the box.

**Gemini Pro subscription:** User has a Gemini Pro subscription (Google One AI Premium). This provides both chat access at gemini.google.com AND API access via [aistudio.google.com](https://aistudio.google.com). Flash is free for all users; Pro-series models are available through the subscription. API key generated at AI Studio works for both Flash and Pro.

**Prompt design principles:**
- Structured JSON output enforced on all LLM calls (Pydantic validation on response)
- System prompts are versioned files in `src/agent/prompts/`, never inline strings. Each prompt file carries a version number and date in its header (e.g., `# v1.2 — 2026-04-15`).
- Few-shot examples embedded for Agents 2 and 6 (reasoning-heavy tasks)
- Temperature = 0 for code generation tasks, 0.2 for interpretation tasks
- If output fails Pydantic validation, LLM is re-prompted with the validation error (retry node in LangGraph, max 3)

**LLM output safety:**
- No LLM output is executed as code without intermediate validation (Pydantic parse → structural check)
- Agent 3 writes SQL files to disk — execution requires explicit `dbt run`, no auto-execution
- Agent 6 (NL2SQL): generated SQL validated by SQLGlot — only `SELECT` allowed; schema-scoped to Unity Catalog whitelist; results capped at 10K rows

**Key metrics (targets):**

| Metric | Target | Measured by |
|---|---|---|
| E2E pipeline time | <10 min for 100K-row source | RunState timestamps |
| LLM cost per run | $0 (Gemini free tier / Pro subscription) | LiteLLM token tracking |
| Agent success rate | >95% without HITL | Orchestrator error_log |
| DQ pass rate | >90% on first run | Agent 4 ValidationReport |
| NL2SQL accuracy | >80% on 20 test questions | Manual eval vs expected SQL |

**LLM evaluation (Agents 2 & 6):** Golden test set of 10–20 curated input→expected-output pairs per agent. Automated comparison (SQLGlot AST match for SQL, fuzzy match for entity names) + manual review. No LLM-as-judge in v1.

---

## 10. Cross-Cutting Concerns

### 10.1 Observability

| Layer | Tool | Captures |
|---|---|---|
| LLM calls | `litellm` callbacks → structlog | Token count, latency, cost estimate, model name, success/failure |
| Agent runs | `structlog` (structured JSON logging) | State transitions, tool invocations, errors, durations |
| Experiment tracking | MLflow | Parameters, metrics, artifacts per run. Central dashboard on Databricks. |
| Pipeline runs | RunState persisted to Delta Lake | Full trace — agents, timestamps, errors, HITL decisions |
| Spark jobs | Spark UI (port 4040 in Docker) | Job/stage/task metrics, memory, shuffle |

**Observability policy:** MLflow is mandatory for all agents — experiment tracking, metrics, and artifacts. structlog is mandatory for operational JSON logging. LLM call tracing is handled via `litellm` callbacks logged through structlog and tracked in MLflow. LangSmith is not used.

### 10.2 Reliability

**Retry policy:** LLM calls retry 3× with exponential backoff on timeout/rate-limit/malformed-output. Tool execution retries 2× on transient Spark errors. Agent-to-agent (orchestrator) retries 2× on HTTP 5xx. After exhaustion → pipeline pauses → HITL escalation.

**Graceful degradation:** LiteLLM failover chain (Gemini Pro → Gemini Flash → Ollama). Agent failure → orchestrator persists RunState checkpoint, surfaces error in Streamlit.

### 10.3 Security Scope

This is a **portfolio project on synthetic data** — no real PII, no multi-tenant access, no production deployment. Auth is API-key-in-`.env`. No encryption at rest. All services on Docker bridge network. Production-grade concerns (RBAC, mTLS, key rotation) are documented in README as architecture discussion, not implemented.

### 10.4 Error Handling

Tools raise typed exceptions (`ToolTimeoutError`, `ToolValidationError`, `ToolExecutionError`). LangGraph nodes catch and decide: retry → fail → escalate. All errors accumulate in `RunState.error_log` with agent_id, timestamp, and stack trace.

| Failure class | Example | Handling |
|---|---|---|
| LLM hallucination | Invents a hub with no source table | Pydantic validation catches → retry with error feedback |
| Tool timeout | PySpark exceeds memory | Fail fast → log → surface to orchestrator |
| Infra failure | Docker OOM, warehouse offline | Retry with backoff → after 3 failures, HITL escalation |
| Contract mismatch | ProfileReport v1.0 vs v1.1 | `strict=False` for minor versions; major = hard fail |

*Detailed retry configs, timeout values, and per-agent failure handling → per-agent specs.*

**Standard Error JSON Format:**

All agents must return errors in this structure for consistency across the platform:

```json
{
  "error": {
    "code": "TOOL_TIMEOUT",
    "message": "PySpark schema analysis exceeded 120s timeout",
    "agent_id": "profiling",
    "run_id": "uuid",
    "timestamp": "ISO-8601",
    "retryable": true
  }
}
```

**Error Code Registry:**

| Code | Category | HTTP Status | Retryable | Description |
|---|---|---|---|---|
| `TOOL_TIMEOUT` | Tool | 504 | Yes | Tool execution exceeded configured timeout |
| `TOOL_VALIDATION_ERROR` | Tool | 422 | No | Tool input failed Pydantic validation |
| `TOOL_EXECUTION_ERROR` | Tool | 500 | Yes | Tool runtime failure (Spark, file I/O) |
| `LLM_TIMEOUT` | LLM | 504 | Yes | LLM API call timed out |
| `LLM_RATE_LIMIT` | LLM | 429 | Yes | LLM rate limit hit |
| `LLM_MALFORMED_OUTPUT` | LLM | 502 | Yes | LLM response failed Pydantic parsing |
| `LLM_PROVIDER_ERROR` | LLM | 502 | Yes | LLM provider returned an error |
| `CONTRACT_MISMATCH` | Contract | 409 | No | Input model `schema_version` incompatible |
| `CONTRACT_VALIDATION` | Contract | 422 | No | Input payload failed Pydantic validation |
| `DATABRICKS_AUTH_ERROR` | Infra | 401 | No | Databricks authentication failed |
| `DATABRICKS_COMPUTE_ERROR` | Infra | 503 | Yes | Databricks compute unavailable |
| `DELTA_WRITE_ERROR` | Infra | 500 | Yes | Failed to write to Delta Lake |
| `AGENT_UNREACHABLE` | Inter-agent | 503 | Yes | Downstream agent HTTP call failed |
| `HITL_REJECTION` | Workflow | 200 | No | Human reviewer rejected the output |

---

## 11. Repository Structure

### Polyrepo layout — one repo per agent

Each agent is a standalone GitHub repository. This maximises portfolio impact (7 pinned repos vs 1) and makes each agent independently browsable with its own README, Loom demo, and Docker setup.

| Repo | Purpose | Key output |
|---|---|---|
| `Architecture_Agentic_workflow` | High-level plan + per-agent specs (this repo) | plan.md, agent specs |
| `banking-profiling-agent` | Agent 1 — Data Profiling | ProfileReport → Delta |
| `banking-modeling-agent` | Agent 2 — DV2.0 Modeling | DV2Spec (Pydantic) |
| `banking-pipeline-builder` | Agent 3 — dbt Code Generation | dbt-databricks project |
| `banking-dq-audit-agent` | Agent 4 — DQ & Audit | ValidationReport + audit log |
| `banking-orchestrator` | Agent 5 — Pipeline Orchestrator | E2E run + Streamlit UI |
| `banking-semantic-agent` | Agent 6 — NL2SQL Semantic Layer | QueryResult |
| `banking-eval-framework` | Agent 7 — Auditor | EvaluationRunSummary + audit log |

**Shared code strategy:** Pydantic contract models (ProfileReport, DV2Spec, etc.) and Spark utilities are copied into each agent repo under `shared/`. At portfolio scale, controlled duplication is simpler than publishing a shared package.

**Shared model propagation workflow:** When a contract model changes:
1. Update the model in the source agent repo (the agent that owns the output model).
2. Run source agent tests — ensure all pass.
3. Copy the updated `shared/models/` files to all downstream consumer repos.
4. Run downstream agent tests — ensure all pass.
5. If any downstream tests fail, write a migration script in `shared/migrations/`.
6. Bump `schema_version` per the versioning protocol in Section 8.

### Per-agent repo layout (standard across all agents)

```
banking-profiling-agent/           # Example: Agent 1
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── .env.example
├── README.md                       # Includes Loom demo link + Databricks deploy section
├── GEMINI.md                       # AI coding agent directives for this repo
├── data/
│   ├── raw/                        # Source data (CSVs or Delta reads)
│   └── delta/                      # Agent output (Delta Lake)
├── shared/                         # Copied Pydantic contracts + Spark utils
│   ├── models/
│   │   └── profile_report.py
│   ├── migrations/                 # Schema migration scripts (if needed)
│   └── spark/
│       └── session.py
├── src/
│   ├── tools/                      # Agent-specific tools
│   │   ├── schema_tool.py
│   │   ├── stats_tool.py
│   │   ├── pattern_tool.py
│   │   ├── pii_tool.py
│   │   └── relation_tool.py
│   ├── agent/                      # LangGraph graph + state
│   │   ├── profiling_agent.py
│   │   ├── state.py
│   │   └── prompts/                # Versioned prompt files (v1.0 — 2026-04-15)
│   │       ├── system_prompt.py
│   │       └── interpretation_prompt.py
│   ├── api/
│   │   └── main.py                 # FastAPI
│   └── ui/
│       └── app.py                  # Streamlit
├── tests/
│   ├── conftest.py
│   ├── test_schema_tool.py
│   ├── test_stats_tool.py
│   └── fixtures/
│       ├── sample_accounts.csv
│       └── golden/                 # Golden data for Agent 7 evaluation
├── notebooks/
│   └── profiling_demo.ipynb
└── docs/
    ├── architecture.md
    ├── output_schema.md
    └── databricks_deployment.md
```

---

## 12. Build Sequence & Timeline

| Month | Agent | Milestone | Key deliverable |
|---|---|---|---|
| **Apr 2026** | Agent 1 + Agent 7 | Set up repos, Docker stack, Faker gen, profiling agent, and **Auditor V1 (Framework)** | `ProfileReport` written to Delta, `/eval` contract active, Loom #1 |
| **May–Jun 2026** | Agent 2 — Modeling | DV2 entity reasoning, business key inference, satellite classification | `DV2Spec` Pydantic model, Loom #2 |
| **Jul 2026** | Agent 3 — Builder | dbt-databricks vault code generation from spec | Full dbt project generated end-to-end, Loom #3 |
| **Aug 2026** | Agent 4 — DQ & Audit | GE validations, dbt tests, audit trail | Immutable audit log in Delta, Loom #4 |
| **Sep 2026** | Agent 5 — Orchestrator | LangGraph wiring, HITL checkpoints, Streamlit UI | First full E2E run with all 4 agents, Loom #5 |
| **Oct–Nov 2026** | Agent 6 — Semantic | NL2SQL on Unity Catalog metrics | Live NL query demo, Loom #6 |
| **Dec 2026** | Polish | No new features. README, mkdocs, full E2E video | Public GitHub portfolio + mkdocs site live |
| **Jan 2027** | Networking | LinkedIn content, outreach to Snowflake/DBX SEs | 10 conversations booked |
| **Feb 2027** | Applications | Resume update, system design prep, negotiation research | Active interview pipeline |

**Build rule:** Each agent must have a working demo before the next begins. Orchestrator wired in month 6 only.

---

## 13. Quality Gates

Each agent must pass these gates before the next agent starts:

| Gate | Criterion |
|---|---|
| ✅ Unit tests | `pytest` passes with >80% coverage on core logic |
| ✅ Integration test | Full agent run on 1,000-row sample completes without error |
| ✅ Pydantic validation | Output model validates without exceptions |
| ✅ Delta write | Output persisted to Delta Lake and readable |
| ✅ FastAPI health check | `GET /health` returns 200 with agent metadata |
| ✅ Audit contract | `GET /eval/dataset` returns valid `EvaluationSample` list for Agent 7 |
| ✅ Loom video | 3-minute demo recorded and linked in README |
| ✅ Databricks swap | README documents 3-line change for Databricks deployment |

---

## 14. Key Risks & Mitigations

| Risk | Likelihood | Mitigation |
|---|---|---|
| Databricks Free blocks LLM API calls | High | All LLM calls run in Docker; Databricks only used for data layer |
| Agent 2 (modeling) takes longer than 2 months | Medium | Hard deadline: ship a v1 spec even if imperfect; iterate in polish phase |
| LangGraph state complexity blows up orchestrator | Medium | Build agents 1–4 with clean FastAPI contracts first; orchestrator is a thin wrapper |
| dbt-databricks SQL warehouse cold starts | Low | Use `docker exec` for dev runs; Databricks only for demo recording |
| LLM output quality insufficient for code gen | Medium | Enforce JSON output schema, validate with Pydantic, add retry node in LangGraph |
| Scope creep to 7th/8th agent | High | Hard rule: no new agents after November 30 |

---

## 15. Interview Narrative

> "I built a multi-agent data platform on Databricks and Delta Lake using LangGraph and open-source Python. The platform takes raw banking source tables and runs them through: a profiling agent that discovers schema, stats, and business key candidates; a modeling agent that infers the Data Vault 2.0 entity design; a pipeline builder that generates dbt-databricks vault code; a DQ and audit agent that validates with immutable audit trails; an orchestrator that wires everything together with human-in-the-loop checkpoints; and a semantic layer agent that answers natural language questions against Unity Catalog metrics. I also have Cortex skills on Snowflake from production work. I'm platform-agnostic."

**Why this works:**
- End-to-end (raw data in → governed semantic layer out)
- Two platforms (Snowflake + Databricks) → doubles addressable market
- Separates modeling from code generation (DV2.0 depth signal)
- Ends with a demo anyone can watch (NL2SQL)
- Immutable audit trail maps to real banking regulatory requirements

---

## 16. Open Questions (to resolve in Week 1)

- [x] ~~**Databricks Free internet test:**~~ Resolved — external APIs reachable (httpbin 200, Gemini 404, OpenAI 401). Both Docker and Databricks are viable runtimes.
- [x] ~~**Monorepo vs polyrepo:**~~ Resolved — polyrepo. One repo per agent for portfolio impact.
- [x] ~~**Gemini Flash vs Groq for Agent 2:**~~ Resolved — **Gemini Pro** for Agent 2 (user has Pro subscription). Flash for all other agents. Groq dropped as primary; Ollama remains offline fallback.
- [ ] **Databricks-connect version:** Which version is compatible with Databricks Free Edition serverless compute? Test in week 1.
- [ ] **Google AI Studio API key setup:** Generate API key at aistudio.google.com, verify it works for both Flash and Pro models via `litellm.completion()` end-to-end.
