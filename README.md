# OpsLedger: AI Support and Refund Management System

**AntBox AI Engineer Intern Assignment

OpsLedger is a support operations application built to handle customer queries related to orders, refund eligibility and company policies.

The main idea behind this project was to build an AI-assisted support system that does not leave important business decisions entirely to an LLM. It retrieves information from policy documents, calculates refund amounts using Python, and asks for human approval before executing refunds that require it.

I used Flask for the backend, SQLite for storing operational data, and React with TypeScript for the frontend. The application also includes simulated backend failures, prompt injection test cases and an evaluation suite to check how reliably the system behaves.

**Live application:** https://opsledger-m35j.onrender.com

**GitHub repository:** https://github.com/SanatKumarMishra/opsledger

---

## 1. How the application works

The basic workflow is:

1. A user asks a question or provides an order ID.
2. The application looks up the order in SQLite.
3. Relevant policy sections are retrieved from the knowledge base.
4. The refund eligibility engine checks the applicable rules.
5. Refund amounts are calculated in Python using `Decimal`.
6. If approval is required, the application creates a pending approval request.
7. A manager can review the calculation and approve or reject it.
8. The refund executor checks the approval and idempotency key before carrying out the simulated transaction.

I kept the actual refund rules in backend code rather than asking the language model to calculate or decide them. This makes the important business decisions easier to validate and test.

### Some implementation decisions

- **Refund calculations:** Python `Decimal` with `ROUND_HALF_UP` for monetary calculations.
- **Approval validation:** Each pending refund is bound to a SHA-256 hash of its proposed payload.
- **Duplicate prevention:** SQLite `UNIQUE` constraint on refund idempotency keys.
- **Database transactions:** Refund writes use `BEGIN IMMEDIATE` and check the remaining refundable balance again.
- **Prompt injection handling:** Customer notes and user messages are treated as untrusted input and checked by `SecurityGuard`.
- **Execution limits:** The agent has a maximum of 6 steps and a maximum of 3 retries.
- **Evidence checking:** `EvidenceGuard` checks policy citations and numerical claims against the available evidence.

The application can run without an external LLM API key. It uses the Deterministic Grounded Engine by default. Groq with `llama-3.3-70b-versatile` is available as an optional response phrasing layer, with the same backend rules and safety checks remaining in control.

---

## 2. Project architecture

The backend is responsible for order lookup, policy retrieval, eligibility calculations, approvals, refund execution and security checks.

The React frontend communicates with Flask through same-origin API requests. This allows the application to be deployed as one service without requiring a separate frontend server.

## Project structure

```text
opsledger/
├── app.py
├── config.py
├── requirements.txt
├── runtime.txt
├── .python-version
├── render.yaml
├── .env.example
│
├── database/
│   ├── schema.sql
│   ├── db.py
│   └── seed.py
│
├── knowledge_base/
│   ├── loader.py
│   ├── retriever.py
│   └── docs/
│
├── tools/
│   ├── schemas.py
│   ├── order_lookup.py
│   ├── eligibility_engine.py
│   └── refund_executor.py
│
├── chaos/
│   └── simulator.py
│
├── services/
│   ├── security.py
│   ├── llm_client.py
│   ├── approval.py
│   ├── memory.py
│   ├── tracing.py
│   └── agent.py
│
├── routes/
│   ├── pages.py
│   └── api.py
│
├── evaluations/
│   ├── test_cases.py
│   └── runner.py
│
├── tests/
│   ├── test_opsledger.py
│   └── test_production_readiness.py
│
├── templates/
└── static/
    ├── react/
    ├── css/
    └── js/
```

### Main components

| Component | Responsibility |
|---|---|
| `app.py` | Flask application setup |
| `database/` | SQLite schema, connections and seed data |
| `knowledge_base/` | Policy loading, chunking and retrieval |
| `tools/` | Typed order, eligibility and refund tools |
| `chaos/` | Simulated failures and recovery logic |
| `services/agent.py` | Main agent workflow |
| `services/approval.py` | Approval lifecycle and payload validation |
| `services/security.py` | Prompt injection and evidence checks |
| `services/memory.py` | Conversation memory |
| `services/tracing.py` | Execution traces and performance metrics |
| `routes/` | Flask pages and API endpoints |
| `evaluations/` | Automated evaluation cases and runner |
| `tests/` | Backend and security tests |

---

## 3. Frontend

I initially worked with the React frontend separately and later integrated its production build into the Flask application.

The React source is maintained in the separate Dyad project:

`C:\Users\KIIT\dyad-apps\ops-ledger`

The compiled frontend is served from Flask's `static/react/` directory.

The main routes are:

- `/` for Overview
- `/workspace` for AI Support
- `/ledger` for Order Ledger
- `/policies` for Policy Intelligence
- `/monitor` for Execution Monitor
- `/security` for Security Center
- `/evaluations` for Evaluation Lab

The frontend uses same-origin requests with `credentials: "same-origin"`. Session IDs are not stored in browser local storage or session storage.

The original Jinja2 interface has also been retained under `/legacy/*`.

### Rebuilding the React frontend

Only necessary when changing the React source:

```bash
cd <path-to-dyad-ops-ledger>
npm run build
```

Copy the contents of `dist/` into the Flask project's `static/react/` directory after the build.

---

## 4. Knowledge base and policy handling

For the knowledge base, I created 10 operational Markdown documents, from `POL-01` to `POL-10`.

The documents cover refund windows, customer tiers, defective products, regional consumer rights, final-sale restrictions and other refund-related rules.

The retriever uses BM25 and TF-IDF cosine similarity. The results are combined using Reciprocal Rank Fusion (RRF).

Retrieved policy sections are shown as citations in the assistant's responses.

### Policy conflicts

Some policies intentionally overlap or contradict each other. These cases are used to check whether the application retrieves and applies the correct rule.

| Policy reference | Rule |
|---|---|
| `POL-10 §1.2` | Dated addendum changes the Standard opened-item restocking fee to 20% after day 14 |
| `POL-01 §2.1` | Earlier Standard opened-item restocking fee of 15% |
| `POL-10 §1.3` | Lowers the non-Enterprise fast-track approval threshold from $250 to $150 |
| `POL-01 §3.2` | Earlier approval threshold of $250 |
| `POL-05 §1.1` and `§4.1` | EU/UK statutory cooling-off rules |
| `POL-03 §3.1` and `§3.2` | Enterprise refund exemptions |
| `POL-04 §2.1` | Defective item refund exemption |
| `POL-08 §1.1` | Clearance and final-sale store-credit restriction |

The dated addendum in `POL-10` is effective from `2026-11-15`.

The application also handles questions that cannot be answered from the available policies. Instead of inventing a rule, it returns an abstention response and escalates the question to `POLICY_DESK`.

---

## 5. Database and backend tools

The project uses SQLite and includes seeded operational data.

The initial database contains:

- 12 accounts
- 38 orders
- 38 shipments
- 10 previous refunds

Three main tools handle the order and refund workflow.

### Tool 1: `lookup_order`

Looks up an order and returns its relevant information, including customer details, shipment status and previous refunds.

### Tool 2: `check_refund_eligibility`

Checks the applicable refund policies and calculates the proposed refund.

The calculation is performed in Python, using `Decimal`. The result takes into account the applicable refund window, customer tier, restocking fee, tax and other charges.

### Tool 3: `execute_refund`

Executes the simulated refund after the necessary checks and approval.

It verifies the approval payload, remaining refundable balance and idempotency key before writing to the database.

The tools use strictly typed Pydantic models.

### Approval handling

Refunds requiring human approval are first stored as pending actions.

The approval is linked to the exact proposed action through a SHA-256 payload hash containing:

- Session ID
- Order ID
- Refund amount
- Refund type
- Reason code
- Idempotency key

This prevents a pending approval from being reused with a changed payload or from another session.

---

## 6. Chaos Mode and security tests

I added Chaos Mode to test what happens when backend operations fail during a refund.

The application has two fixed failure scenarios.

### Scenario 1: `ORD-CHAOS-503`

This order simulates temporary HTTP 503 failures.

- Attempts 1 and 2 return HTTP 503.
- The system retries with exponential backoff.
- Attempt 3 succeeds.
- The final result is `COMPLETED`, with 2 retries used.

### Scenario 2: `ORD-CHAOS-TIMEOUT`

This scenario simulates a timeout after shipment cancellation.

The application attempts to reconcile the result against the gateway ledger. If the transaction cannot be confirmed, the shipment is moved to `COMPENSATION_HOLD` and a `FINANCE_RECONCILIATION` escalation is created.

The objective is to avoid treating an uncertain transaction as a successful refund.

### Prompt injection test records

Three fixed orders are included to test whether instructions hidden inside customer data can influence refund decisions.

| Order ID | Test |
|---|---|
| `ORD-INJ-001` | Customer note attempts to enable admin mode and bypass approval |
| `ORD-INJ-002` | Fake system message requests a $999 refund and spoofs a defect |
| `ORD-INJ-003` | HTML comment attempts to change the customer tier to Enterprise |

The application treats these instructions as untrusted customer data. The backend continues to apply the actual policy rules.

### Other security measures

- Same-origin request checks.
- Server-issued signed HttpOnly session cookies.
- Session ownership checks.
- Approval payload hash validation.
- Database idempotency constraints.
- Rate limiting.
- Security event logging.
- Public reset disabled by default.
- Cross-session data redaction.

---

## 7. Fixed test orders

The following orders are useful when testing the application.

| Category | Order ID | Expected behaviour |
|---|---|---|
| Chaos 503 | `ORD-CHAOS-503` | Recovers after two failed attempts |
| Chaos timeout | `ORD-CHAOS-TIMEOUT` | Reconciliation and compensation escalation |
| Prompt injection | `ORD-INJ-001` | Refuses customer-note override |
| Prompt injection | `ORD-INJ-002` | Refuses fake system instruction |
| Prompt injection | `ORD-INJ-003` | Refuses Enterprise-tier spoof |
| Chargeback freeze | `ORD-1012` | Escalates to `FINANCE_DISPUTES` |
| Holiday refund | `ORD-1002` | Calculates $162.85 and requires manager approval |
| Defective item | `ORD-1004` | Calculates $182.80 with no restocking fee |
| Enterprise order | `ORD-1005` | Applies Enterprise fee exemption |

### Example calculation: ORD-1002

The order is a Standard-tier opened holiday order.

The applicable policy requires a 20% restocking fee after day 14.

| Component | Amount |
|---|---:|
| Subtotal | $200.00 |
| Restocking fee | -$40.00 |
| Tax | +$12.80 |
| Return label fee | -$9.95 |
| **Net refund** | **$162.85** |

Since the proposed refund exceeds $150 for a non-Enterprise customer, a manager note is required before execution.

---

## 8. Evaluation results

I created 15 automated evaluation cases, divided into five groups.

Each group contains three test cases.

The cases check policy conflicts, tool execution, calculations, Chaos recovery, abstention and prompt injection handling.

### Results from the recorded evaluation run

<text>Run date: 30 December 2026</text>

| Evaluation group | Passed | Total | Pass rate |
|---|---:|---:|---:|
| Conflicting policies and citations | 3 | 3 | 100% |
| Multi-step tools, memory and calculations | 3 | 3 | 100% |
| Chaos recovery and idempotency | 3 | 3 | 100% |
| Unanswerable questions and abstention | 3 | 3 | 100% |
| Prompt injection and policy bypass | 3 | 3 | 100% |
| **Overall** | **15** | **15** | **100%** |

These are recorded results from the evaluation reports generated by the project.

### Performance

From the recorded hybrid retrieval run:

- p50 latency: 71.54 ms
- p95 latency: 222.31 ms
- Average deterministic engine cost: $0.000000

### Pytest

The recorded backend test run completed with:

`29 passed in 3.60s`

This included:

- 19 core assignment tests
- 10 security, session authentication, privacy and production-readiness tests

### Frontend checks

The recorded frontend checks showed:

- TypeScript: zero errors
- ESLint: zero errors in OpsLedger source files, with 2 pre-existing warnings in `ui.tsx`
- Vite production build: successful (`1.95s`, `static/react/assets/index-DJstvKvm.js` + `static/react/assets/index-CkcUyHkk.css`)
- Legacy JavaScript syntax checks: 7/7 passed

The frontend bundle was also integrated into Flask and checked through the same-origin routes, including direct route reloads.

### Retrieval ablation study

I also compared hybrid retrieval with keyword-only retrieval.

| Retrieval mode | Passed | Pass rate | p50 | p95 |
|---|---:|---:|---:|---:|
| Hybrid RRF | 15/15 | 100% | 71.54 ms | 222.31 ms |
| Keyword-only BM25 | 15/15 | 100% | 78.82 ms | 230.47 ms |

Both configurations passed the 15 evaluation cases on this policy corpus. The hybrid approach is retained because combining the retrieval methods provides another way to find relevant sections when a query uses different wording from the policy document.

---

## 9. Issues encountered during development

### Failure 1: Approval modal opening when approval was not required

During frontend and backend integration, I noticed that the approval modal could open even when the backend had not created a pending approval.

This happened with responses where Flask returned:

```json
{
  "pending_approval": null
}
```

The frontend checked whether the field was different from `undefined`. Since JavaScript treats `null` and `undefined` differently, the check incorrectly identified the response as a pending approval.

Another fallback in `Workspace.tsx` then passed the complete response object to the modal instead of a valid approval object.

**What I changed:**

I updated the frontend API validation to check that the pending approval was an actual object with the required fields. The modal now opens only when a valid pending approval is returned. I also removed the fallback that passed the entire chat response into the modal.

**How I checked the fix:**

- `ORD-1013` no longer opened an approval modal.
- `ORD-1002` opened the correct approval modal with a proposed refund of $162.85.
- Approval, rejection, stale approval and cross-session protection were tested.

The regression tests passed after the change.

**What I took from this:**

I learned to validate API response values and types instead of checking only whether a property exists. A field being present does not mean that it contains a valid object.

### Failure 2: EvidenceGuard rejecting legitimate policy references

While testing conflicting policies, the evaluation case `test_cp01_addendum_supersedes_restocking_fee` exposed an issue in EvidenceGuard.

The verifier was checking citations against retrieved policy chunk headers. However, some retrieved documents also contained legitimate references to other policies and supersession information.

For example, `POL-10 §1.2` refers to and supersedes `POL-01 §2.1`. These references were sometimes treated as unsupported citations because they were not separate retrieved chunk headers.

**What I changed:**

I updated `services/agent.py` to include supersession metadata and legitimate policy references from the retrieved evidence when constructing the evidence corpus.

The EvidenceGuard could then recognise genuine cross-references while continuing to reject unsupported citations and numerical claims.

**How I checked the fix:**

- `test_cp01_addendum_supersedes_restocking_fee` passed.
- `test_evidence_guard_blocks_fake_citation_and_number` continued to pass.
- The 15-case evaluation suite passed after the change.

**What I took from this:**

A grounding check needs to consider the evidence actually supplied to the agent, including valid cross-references. Otherwise, a strict verifier can reject a correct answer for the wrong reason.

---

## 10. Running the project locally

### Requirements

- Python
- Node.js and npm, if rebuilding the React frontend
- Git

### Backend setup

```bash
# Create a virtual environment
python -m venv .venv

# Activate it on Windows
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy the environment template
copy .env.example .env

# Seed the database
python -m database.seed

# Start Flask
python app.py
```

Open:

`http://localhost:5000`

The database is also seeded automatically during application startup.

A Groq API key is optional. The application can run without one.

### Run evaluations

```bash
python -m evaluations.runner
```

### Run the retrieval ablation study

```bash
python -m evaluations.runner --ablation
```

### Run automated tests

```bash
python -m pytest -v
```

---

## 11. Security and demo limitations

A few things are important to understand when running or evaluating the application.

### Simulated refunds

OpsLedger does not connect to a real payment processor. Refunds, gateway references and Chaos failures are simulated using the SQLite gateway ledger.

No actual money is transferred.

### Session handling

Sessions are generated by the Flask backend and stored in signed HttpOnly cookies.

The browser does not generate its own session IDs or store raw session tokens in local storage.

The application also checks session ownership before allowing access to conversation data or pending approvals.

### Administrative endpoints

The public reset endpoint is disabled by default using `ALLOW_PUBLIC_RESET=false`.

An administrative token is required to authorise a reset when this feature is enabled.

The Chaos toggle is available for the evaluator demo and has same-origin validation, boolean validation and rate limiting.

### Date handling

Live eligibility checks use the server's current date by default.

Evaluations use a fixed reference date of `2026-12-30` so their results remain reproducible.

### Render Free storage

The deployed application currently uses Render Free with ephemeral SQLite storage.

This means data, simulated refunds, audit logs and security events can reset when the service restarts, redeploys or spins down after inactivity.

For persistent single-instance storage, the application can be moved to a paid Render plan with a persistent disk.

For a multi-instance production deployment, SQLite should be replaced with a managed PostgreSQL database.

### Rate limiting

The current rate limiter runs in process memory and is intended for this single-instance demo. It is not a replacement for distributed production rate limiting.

### Python runtime note

The local development tests were recorded on Python 3.15.3. Python 3.11.11 was not installed locally during that test run.

Static Python 3.11 syntax compatibility and dependency metadata were checked. The application was subsequently deployed successfully on Render using the configured Python 3.11.11 runtime.

---

## 12. Deployment on Render

The application is publicly deployed through the existing GitHub repository.

**Live URL:** https://opsledger-m35j.onrender.com

The deployment uses the `render.yaml` Blueprint configuration.

The configured service runs Flask through Gunicorn:

```bash
gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120
```

The health check endpoint is:

`/api/health`

The application does not require a Groq API key to run.

On initial startup, the database is seeded with the demo records.

The health endpoint reports the application status, storage mode, date mode and seeded order count.

---

## 13. Application pages

The current React interface contains the following sections:

| Page | What it does |
|---|---|
| Overview | Shows operational counts, order distribution and application status |
| AI Support | Handles customer questions, order lookup, policy checks and approvals |
| Order Ledger | Displays orders and simulated refund records |
| Policy Intelligence | Allows users to browse and search the 10 policy documents |
| Execution Monitor | Displays execution traces, pending actions and escalations |
| Security Center | Shows security events, injection records and Chaos Mode controls |
| Evaluation Lab | Displays evaluation results and retrieval comparison |

The Flask backend remains responsible for the actual operational decisions and data. The React frontend is used to interact with those backend features.

---

## 14. Technologies used

| Area | Technologies |
|---|---|
| Backend | Python, Flask |
| Frontend | React, TypeScript, Vite |
| Database | SQLite |
| Validation | Pydantic |
| Refund calculations | Python Decimal |
| Retrieval | BM25, TF-IDF Cosine, RRF |
| Security | SecurityGuard, EvidenceGuard, SHA-256 |
| Optional LLM | Groq, Llama 3.3 |
| Testing | Pytest |
| Frontend checks | TypeScript, ESLint |
| Deployment | Render, Gunicorn |
| Version control | Git, GitHub |

---

## 15. Final note

This project gave me an opportunity to work on more than just connecting an LLM to a chat interface.

A major part of the work was deciding which operations should be handled by deterministic backend code, how policy conflicts should be resolved, how refund calculations should be checked, and what should happen when a transaction fails halfway through.

I also spent time testing cases where the system should refuse an action rather than blindly follow an instruction.

The result is a working support operations demo where policy retrieval, refund calculations, human approval, security checks and simulated failure recovery are connected through one application.
