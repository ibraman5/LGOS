# LGOS — Local Government Operating System

**Language / اللغة:** [English](#english) · [العربية](#arabic)

<a id="english"></a>

**Version 1.1.0-demo · complete demo edition (all planned modules)**

LGOS is a platform for running a local government: a municipality, a governorate or a regional government. It is not tied to any country or model of government. Unit types, roles, modules and workflows are configuration, not code.

> **Demo data is entirely fictional.** "Green Valley Governorate", its people, figures and coordinates are invented, and the UI shows a permanent banner saying so.

## What it does

### Four flagship capabilities
| | Capability | Where |
|---|---|---|
| 1 | **Restructuring engine**. Merge, split by shares, move each reporting line separately (administrative, financial, oversight), detach to the head of government, convert to an authority or a company, archive.<br>• **Preview** runs the real executor inside a savepoint and rolls back.<br>• **Approval** must come from someone other than the author.<br>• **Execution** is atomic: budgets (with lineage), staff (with history), permissions, cases, contracts, purchase commitments, assets, workflow routes and directives all move with the unit.<br>• Execution is refused unless budget totals and employee records are preserved. | `backend/app/restructuring/` |
| 2 | **Policy simulator**. Merge, corporatize or outsource, cut a budget, create a new body. Results come at three levels (conservative, base, optimistic) and are built from live data, with editable assumptions and the source of every number. A scenario becomes a draft plan or a draft decision in one click. | `backend/app/simulator/` |
| 3 | **Institutional memory**. Decisions with expected and actual outcomes, directives, lessons, and timelines that include merged predecessors. A handover brief is generated automatically when a unit head changes. Search is full-text plus semantic. | `backend/app/memory/`, `backend/app/search/` |
| 4 | **Local operations center**. One map with requests, complaints, projects, violations, incidents and facilities. It is backed by PostGIS, has a live feed (SSE), shows district indicators and supports incident management. | `backend/app/ops/` |

### Every other module
| Module | What's in it |
|---|---|
| **Cases & workflow engine** | A no-code designer for stages, owning units, deadlines (SLA), conditions on form data, fees (fixed, per field, conditional), required attachments and "different officer" separation of duties.<br>Workflows are versioned: running cases keep the rules they started with.<br>Cases get automatic escalation up the hierarchy, and final approval is blocked until fees are paid. |
| **Citizen portal** (`/portal`) | Separate citizen accounts and sessions; they never mix with staff.<br>Citizens can apply for permits and licences, upload documents, pay (simulated gateway), file reports with a map pin, rate closed requests, pay or appeal fines, book appointments, read enacted by-laws, and submit anonymous integrity reports with a tracking code. |
| **HR** | Leave with balances and separation of duties, attendance, weighted evaluations, recruitment to hire (creates the employee and fills the position), and payroll (prepare, approve by someone else, post to the budget). |
| **Procurement, contracts & assets** | Purchase requests reserve budget (commitments). Tenders are scored on price and technical merit, and awarding below the top bid needs a written justification. Contracts track payments; assets track depreciation and book value. |
| **Companies** | Privatization, renationalization, capital changes and mergers. Ownership changes require Governor approval, are executed atomically, and are written to institutional memory. Conflict-of-interest declarations still block an interested approver. |
| **Oversight & integrity** | Audit findings that only the oversight body can close; the audited unit responds. Anonymous integrity reports (no IP stored; the tracking code is stored only as a hash). Conflict-of-interest declarations that **technically block** awarding or paying a declared vendor. |
| **Courts & legislation** | An independent judiciary: the executive sees **aggregate statistics only**, even with a government-wide grant. Judgments are **immutable** (enforced by a database trigger) and corrections are separate records. Violation appeals suspend fine collection until the court decides. By-laws are drafted by the executive and enacted by the council after its vote is recorded; enacted by-laws are public. |
| **Public safety** | Place-based aggregates only. There is no person entity and no prediction about individuals. Locations are snapped to a 250 m grid, map cells with fewer than 3 reports are hidden, and text containing personal data (IDs, phones, plates, emails) is refused. |
| **Reports** | Nine reports exported as PDF (shaped Arabic), Excel (right-to-left sheets) or CSV. Reports can be scheduled and run as their owner with permissions re-checked at every run. |
| **AI** (pre-trained models via API; **no training or fine-tuning**) | • The **advisor** has 22 permission-scoped tools and can only produce drafts.<br>• **Request classification** works through the model or transparent keyword rules.<br>• **Violation photo analysis** strips EXIF data before sending and instructs the model not to describe people; a human always confirms.<br>• Suggestion **acceptance rates** are tracked per model. |
| **Core** | RBAC + ABAC (unit scope, district scope, validity windows, delegation, MFA per role), technically enforced independence of the judiciary and oversight, a hash-chained tamper-evident audit log, a module registry with dependencies, a unified search box, draggable dashboard sections, and Arabic/English, RTL/LTR, light/dark interfaces. |

## Architecture diagrams

All diagrams are [Mermaid](https://mermaid.js.org/) and render directly on GitHub. They describe the code as it is in this repository.

### 1. System context

```mermaid
flowchart LR
  staff(["Government staff<br/>Governor, ministers, officers"])
  council(["Local council"])
  court(["Judges and court clerks"])
  audit(["Oversight body"])
  citizen(["Citizens and businesses"])
  anon(["Anonymous reporter"])

  subgraph LGOS["LGOS platform"]
    web["Staff web app<br/>React + TypeScript"]
    portal["Citizen portal<br/>/portal"]
    api["API<br/>FastAPI modular monolith"]
  end

  llm[["AI model provider<br/>OpenAI-compatible or Anthropic"]]
  tiles[["Map tile server"]]
  pay[["Payment gateway<br/>simulated in the demo"]]

  staff --> web
  council --> web
  court --> web
  audit --> web
  citizen --> portal
  anon --> portal
  web --> api
  portal --> api
  api -->|"pre-trained models only, no training"| llm
  web -.-> tiles
  portal -.-> tiles
  api -.-> pay
```

### 2. Deployment (Docker Compose)

```mermaid
flowchart TB
  browser["Browser"] -->|"HTTPS 443 or HTTP 8080"| web

  subgraph compose["Docker Compose"]
    web["web<br/>Nginx: SPA files, security headers, CSP, rate limits"]
    api["api<br/>Gunicorn + Uvicorn workers<br/>runs database migrations on start"]
    scheduler["scheduler<br/>scheduled reports, SLA escalation, search index"]
    db[("db<br/>PostgreSQL 16 + PostGIS<br/>pgvector optional")]
    redis[("redis<br/>shared rate limits")]
    uploads[("uploads volume<br/>attachments, generated reports")]
    dbdata[("db-data volume")]
  end

  web -->|"/api/*"| api
  api --> db
  api --> redis
  api --> uploads
  scheduler --> db
  scheduler --> uploads
  db --- dbdata
  api -->|"HTTPS"| llm[["AI provider"]]
```

### 3. Request pipeline (backend)

```mermaid
flowchart LR
  req["HTTP request"] --> mw["Middleware<br/>request id, security headers"]
  mw --> sess["Session check<br/>httpOnly cookie + CSRF header"]
  sess --> mod["require_module<br/>module enabled?"]
  mod --> perm["require permission<br/>RBAC + ABAC scope"]
  perm --> route["Module router"]
  route --> svc["Service or engine<br/>business rules, separation of duties"]
  svc --> db[("PostgreSQL")]
  svc --> aud["Audit log<br/>append-only, SHA-256 hash chain"]
  aud --> db
```

### 4. Module dependencies

Each module can be switched on or off in the module registry. A module cannot be enabled unless the modules it depends on are enabled, and it cannot be disabled while it still has open work.

```mermaid
flowchart BT
  org[org] --> core[core]
  hr[hr] --> org
  finance[finance] --> org
  services[services] --> org
  memory[memory] --> org
  dashboard[dashboard] --> org
  advisor[advisor] --> org
  oversight[oversight] --> org
  judiciary[judiciary] --> org
  reports[reports] --> org
  projects[projects] --> org
  projects --> finance
  companies[companies] --> org
  companies --> finance
  procurement[procurement] --> org
  procurement --> finance
  ops[ops] --> org
  ops --> services
  workflow[workflow] --> org
  workflow --> services
  portal[portal] --> workflow
  portal --> services
  police[police] --> org
  police --> ops
  analytics[analytics] --> services
  restructuring[restructuring] --> org
  restructuring --> hr
  restructuring --> finance
  simulator[simulator] --> org
  simulator --> hr
  simulator --> finance
  simulator --> services
  simulator --> projects
```

### 5. Use cases: government and accountability

```mermaid
flowchart LR
  gov(["Governor"])
  orgdev(["Org development officer"])
  minister(["Minister"])
  fin(["Finance minister"])
  council(["Council account"])
  judge(["Judge"])
  auditor(["Auditor"])

  subgraph sys["LGOS"]
    uc1(["Monitor the command center"])
    uc2(["Simulate a policy decision"])
    uc3(["Approve restructuring plans,<br/>executive decisions and ownership changes"])
    uc4(["Draft and preview a restructuring plan"])
    uc5(["Execute an approved plan"])
    uc6(["Ask the AI advisor"])
    uc7(["Respond to audit findings"])
    uc8(["Approve purchases and payroll,<br/>award tenders"])
    uc9(["Enact or reject regulations<br/>after a recorded council vote"])
    uc10(["Hear cases and issue judgments"])
    uc11(["Open, close and escalate audit findings"])
    uc12(["Handle anonymous integrity reports"])
  end

  gov --> uc1
  gov --> uc2
  gov --> uc3
  gov --> uc6
  orgdev --> uc4
  orgdev --> uc5
  minister --> uc1
  minister --> uc6
  minister --> uc7
  fin --> uc8
  council --> uc9
  judge --> uc10
  auditor --> uc11
  auditor --> uc12
```

### 6. Use cases: services and the public

```mermaid
flowchart LR
  citizen(["Citizen"])
  anon(["Anonymous reporter"])
  agent(["Service staff"])
  hr(["HR officer"])
  buyer(["Procurement officer"])
  admin(["System administrator"])

  subgraph sys["LGOS"]
    u1(["Apply for a permit or licence"])
    u2(["Upload documents and pay fees"])
    u3(["Report a problem on the map"])
    u4(["Pay or appeal a fine"])
    u5(["Book an appointment"])
    u6(["Submit an anonymous integrity report"])
    u7(["Process cases stage by stage"])
    u8(["Manage leave, recruitment,<br/>prepare payroll"])
    u9(["Raise purchase requests,<br/>record contract payments"])
    u10(["Design workflows without code"])
    u11(["Manage users, roles, delegations, modules"])
  end

  citizen --> u1
  citizen --> u2
  citizen --> u3
  citizen --> u4
  citizen --> u5
  anon --> u6
  agent --> u7
  hr --> u8
  buyer --> u9
  admin --> u10
  admin --> u11
```

### 7. Sequence: restructuring a unit

```mermaid
sequenceDiagram
  autonumber
  actor A as Org development officer
  actor G as Governor
  participant API as Restructuring API
  participant EX as Executor
  participant DB as PostgreSQL
  participant AU as Audit log

  A->>API: Create a draft plan (merge, split, move...)
  A->>API: Preview
  API->>DB: SAVEPOINT
  API->>EX: Run the operations
  EX->>DB: Apply changes
  EX-->>API: Impact report (budget, staff, records, problems)
  API->>DB: ROLLBACK TO SAVEPOINT
  API-->>A: Preview, nothing changed
  A->>API: Submit
  G->>API: Approve (direct Governor role)
  API->>AU: Record the approval
  A->>API: Execute
  API->>DB: Take an advisory lock
  API->>EX: Run the operations for real
  EX->>DB: Move budgets, staff, permissions, cases, contracts, assets
  EX->>EX: Check invariants (budget totals, employee records)
  alt Invariants hold
    API->>DB: COMMIT
    API->>AU: Record the execution (hash-chained)
  else Violation or stale data
    API->>DB: ROLLBACK
    API->>AU: Record the failure (separate transaction)
  end
```

### 8. Sequence: a citizen applies for a permit

```mermaid
sequenceDiagram
  autonumber
  actor C as Citizen
  participant API as Portal API
  participant WF as Workflow engine
  actor S as Service staff
  participant PG as Payment gateway
  participant SC as Scheduler

  C->>API: Sign in (citizen session, separate from staff)
  C->>API: Submit application (form data, location)
  API->>WF: Validate form, compute fees, freeze definition, choose route
  WF-->>API: Case at first stage with an SLA deadline
  C->>API: Upload documents (type checked by content)
  S->>API: Approve, return or reject (own scope, different-officer rule)
  opt Returned
    API-->>C: Correction requested
    C->>API: Resubmit
  end
  SC->>WF: Escalate overdue stages to unit heads
  C->>API: Pay fees
  API->>PG: Charge
  PG-->>API: Receipt
  S->>API: Final approval (blocked until fees are paid)
  API-->>C: Approved, full history visible in the portal
```

### 9. Sequence: the AI advisor

```mermaid
sequenceDiagram
  autonumber
  actor U as Staff user
  participant API as Advisor API
  participant LLM as AI provider
  participant T as Tool layer
  participant DB as PostgreSQL

  U->>API: Question
  API->>API: Keep only tools allowed by the user's permissions and enabled modules
  API->>LLM: System rules, question, allowed tools
  loop Up to the configured number of tool rounds
    LLM-->>API: Tool call
    API->>T: Run the tool as this user
    T->>DB: Read data within the user's scope
    T-->>API: Result with sensitive fields redacted
    API->>LLM: Tool result
  end
  LLM-->>API: Answer
  API->>DB: Log conversation, tool calls and sources
  API-->>U: Answer, tools used, sources
  Note over API,T: Write tools only create drafts. A person approves.
```

### 10. State: restructuring plan

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> draft: preview (no changes)
  draft --> submitted: submit (author)
  submitted --> approved: approve (Governor)
  submitted --> rejected: reject (Governor)
  submitted --> draft: return
  rejected --> draft: return
  approved --> executed: execute, invariants hold
  approved --> failed: execute refused
  executed --> [*]
  failed --> [*]
```

### 11. State: case (permit or licence)

```mermaid
stateDiagram-v2
  [*] --> submitted: apply (portal or counter)
  submitted --> in_review: stage approved
  in_review --> in_review: next stage approved
  submitted --> returned: returned with a reason
  in_review --> returned: returned with a reason
  returned --> in_review: resubmitted
  submitted --> rejected: rejected with a reason
  in_review --> rejected: rejected with a reason
  submitted --> approved: last stage approved, fees paid
  in_review --> approved: last stage approved, fees paid
  submitted --> cancelled: withdrawn
  in_review --> cancelled: withdrawn
  returned --> cancelled: withdrawn
  approved --> [*]
  rejected --> [*]
  cancelled --> [*]
```

### 12. Core data model (simplified)

```mermaid
erDiagram
  ORG_UNITS ||--o{ ORG_UNITS : "parent of"
  ORG_UNITS ||--o{ POSITIONS : has
  POSITIONS ||--o| EMPLOYEES : "filled by"
  ORG_UNITS ||--o{ BUDGET_LINES : funds
  BUDGET_LINES ||--o{ BUDGET_LINES : "source of (lineage)"
  BUDGET_LINES ||--o{ COMMITMENTS : reserves
  PURCHASE_REQUESTS ||--o{ TENDERS : "tendered as"
  TENDERS ||--o{ BIDS : receives
  VENDORS ||--o{ CONTRACTS : holds
  CONTRACTS }o--|| BUDGET_LINES : "charged to"
  USERS ||--o{ ROLE_ASSIGNMENTS : holds
  ROLES ||--o{ ROLE_ASSIGNMENTS : grants
  ORG_UNITS ||--o{ ROLE_ASSIGNMENTS : scopes
  RESTRUCTURING_PLANS ||--o{ RESTRUCTURING_OPERATIONS : contains
  WORKFLOW_DEFINITIONS ||--o{ CASES : "versioned rules for"
  CASES ||--o{ CASE_EVENTS : history
  ORG_UNITS ||--o{ CASES : "assigned to"
  DISTRICTS ||--o{ SERVICE_REQUESTS : "located in"
  DECISIONS ||--o{ DECISION_OUTCOMES : "measured by"
  AUDIT_EVENTS {
    int id
    datetime at
    string action
    string prev_hash
    string hash
  }
```

## Quick start (Docker)

```bash
./scripts/demo-up.sh          # creates .env with random secrets, builds, starts, loads the fictional demo
```
or step by step:
```bash
cp .env.example .env          # set POSTGRES_PASSWORD and LGOS_SECRET_KEY (openssl rand -hex 32)
docker compose up -d --build
docker compose exec api python -m app.cli seed-demo          # demo   -- OR --
docker compose exec api python -m app.cli create-admin --username admin --full-name "System Administrator"
```

Open **http://localhost:8080**. The citizen portal is at **http://localhost:8080/portal**.

Demo accounts use the password **`Demo#Valley2026`**:

| User | Role | Try |
|---|---|---|
| `governor` | Governor | Command center, approvals, court statistics (not court files) |
| `works` · `municipal` · `transport` | Ministers | Their own ministry; no generic institutional decision approval |
| `finance` | Finance minister | Payroll and procurement approvals and awards. Has a declared conflict with one vendor, so that award is blocked. |
| `orgdev` | Organisational development | Restructuring plans |
| `agent` · `engineer` · `inspector` | Service staff | Process cases (separation of duties between stages) |
| `hr` | HR officer | Leave, recruitment, payroll preparation |
| `buyer` | Procurement officer | Purchase requests, contract payments |
| `auditor` | Oversight | Findings, integrity reports |
| `council` | Council account | Records council decisions on legislation and regulatory proposals after the vote |
| `judge` · `clerk` | Court | Cases, hearings, judgments |
| `police` | Public-safety officer | Aggregate safety data |
| `planner` · `deputy` · `ops` · `admin` | Other roles | Planning, operations, administration |

### Approval authority

- The Governor approves non-regulatory institutional decisions, restructuring plans, and ownership changes. The Governor may approve their own executive proposals; execution remains a separate action where the workflow requires it.
- Finance specialists retain payroll and procurement approvals; those do not require a second, Governor approval.
- The council account records legislative and regulatory decisions after the council votes. Enactment, rejection, and repeal require a minutes reference and vote outcome in the audit record.
- Court decisions remain with the independent judiciary.

**Citizen portal accounts:**
- `citizen1@demo.example`, `citizen2@demo.example` and `citizen3@demo.example`, all with password `Demo#Valley2026`.
- Anonymous integrity-report tracking code: `DEMO-TRACK-2026`.

## Run it on GitHub

- **Codespaces:** Code → Codespaces → Create codespace. `scripts/demo-up.sh` runs automatically and port 8080 opens.
- **CI** (`.github/workflows/ci.yml`): backend tests on real PostGIS, lint, frontend build, and Docker image builds.
- **Release** (`.github/workflows/release.yml`):
  - every push to `main` publishes `ghcr.io/<owner>/lgos-api`, `lgos-web` and `lgos-db`;
  - a `v*` tag also creates a GitHub Release with `docker save` image files for air-gapped servers, plus a deploy bundle and SHA256 sums.
- **Run from published images:** set `LGOS_IMAGE_OWNER` in `.env`, then:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
  docker compose -f docker-compose.yml -f docker-compose.ghcr.yml up -d
  ```
- **Deploy to a VPS:** install Docker Compose and Git on the server, clone this repository to a directory such as `/opt/lgos`, and create a protected `.env` there from `.env.example` with strong `POSTGRES_PASSWORD` and `LGOS_SECRET_KEY` values. Configure HTTPS for the public hostname and keep `LGOS_COOKIE_SECURE=true`. In repository **Settings → Secrets and variables → Actions**, add secrets `VPS_HOST`, `VPS_USER`, `VPS_SSH_PRIVATE_KEY`, and `VPS_KNOWN_HOSTS`, and variable `VPS_DEPLOY_PATH` (the absolute clone path). Pin the VPS SSH host key in `VPS_KNOWN_HOSTS`; do not use an unverified key scan in the workflow. Then run **Actions → Deploy to VPS → Run workflow** on `main`. The workflow pulls the latest `main`, rebuilds the Compose services, and waits for `/readyz`; it does not initialize demo data or create an administrator. The web image contains only the built frontend, and the repository `README.md` is excluded from Docker build context.

## Local development

Requirements: Python 3.12+, and PostgreSQL 16 with PostGIS 3.4 (pgvector is optional).

```bash
cd backend && pip install -r requirements-dev.txt
export LGOS_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/lgos LGOS_COOKIE_SECURE=false LGOS_UPLOAD_DIR=/tmp/lgos-uploads
alembic upgrade head && python -m app.cli seed-demo
uvicorn app.main:app --reload            # API docs: http://localhost:8000/api/docs
python -m app.cli run-scheduler          # background jobs (another terminal)
pytest                                   # 79 tests, real PostgreSQL/PostGIS (see tests/conftest.py)

cd frontend && npm ci && npm run dev     # http://localhost:5173 (proxies /api to :8000)
```

## Connecting an AI model

Use any OpenAI-compatible endpoint (OpenAI, Gemini, Groq, OpenRouter, a local Ollama or vLLM) or Anthropic. Set it in `.env`:
```
LGOS_LLM_PROVIDER=openai_compatible
LGOS_LLM_BASE_URL=https://...        LGOS_LLM_MODEL=...        LGOS_LLM_API_KEY=...
LGOS_EMBED_MODEL=...                 # optional: semantic search
LGOS_VISION_MODEL=...                # optional: photo analysis
```
Keys stay on the server and are never sent to the browser. With no model configured, everything still works except the advisor chat and photo analysis. Classification falls back to keyword rules, and search falls back to word matching.

## Documentation

These documents are in Arabic:
- [Architecture & database design](docs/ARCHITECTURE.ar.md)
- [Installation, operations & administration](docs/OPERATIONS.ar.md)
- [User guide](docs/USER_GUIDE.ar.md)
- [Status, tests, limits & what's needed for production](docs/STATUS.ar.md)

The API reference is at `/api/docs` (OpenAPI).

## License

Choose a license before publishing (for example MIT or Apache-2.0). The bundled IBM Plex Sans Arabic font is under the SIL Open Font License (`backend/app/reports/fonts/OFL-LICENSE.txt`).

---

<a id="arabic"></a>

<div dir="rtl">

# LGOS — نظام تشغيل الحكومة المحلية

**الإصدار 1.1.0-demo · النسخة التجريبية المتكاملة (جميع الوحدات المخطط لها)**

LGOS منصة لإدارة الحكومة المحلية: بلدية، أو محافظة، أو حكومة إقليمية. لا ترتبط بدولة أو نموذج حكم بعينه. أنواع الوحدات والأدوار والوحدات البرمجية ومسارات العمل كلها إعدادات، وليست كوداً.

> **البيانات التجريبية وهمية بالكامل.** "محافظة الوادي الأخضر" وأشخاصها وأرقامها وإحداثياتها مختلَقة، وتعرض الواجهة شريطاً دائماً يقول ذلك.

## ماذا يقدّم

### أربع قدرات رئيسية
| | القدرة | المكان |
|---|---|---|
| 1 | **محرك إعادة الهيكلة**. دمج، تقسيم بنسب، نقل كل خط تبعية على حدة (إداري، مالي، رقابي)، إلحاق برأس الحكومة، تحويل إلى هيئة أو شركة، أرشفة.<br>• **المعاينة** تشغّل المنفّذ الحقيقي داخل نقطة حفظ (savepoint) ثم تتراجع.<br>• **الاعتماد** يجب أن يصدر من شخص غير مُعِدّ الخطة.<br>• **التنفيذ** ذرّي: الميزانيات (مع تتبع أصلها)، والموظفون (مع سجلهم)، والصلاحيات، والمعاملات، والعقود، والتزامات الشراء، والأصول، ومسارات العمل، والتوجيهات كلها تنتقل مع الوحدة.<br>• يُرفض التنفيذ ما لم يبقَ مجموع الميزانية وسجلات الموظفين كما هي. | `backend/app/restructuring/` |
| 2 | **محاكي القرارات**. دمج، تحويل إلى شركة أو إسناد، تخفيض ميزانية، إنشاء جهة جديدة. النتائج بثلاثة مستويات (متحفظ، أساسي، متفائل) ومبنية على البيانات الفعلية، مع افتراضات قابلة للتعديل ومصدر كل رقم. يتحول السيناريو بنقرة واحدة إلى مسودة خطة أو مسودة قرار. | `backend/app/simulator/` |
| 3 | **الذاكرة المؤسسية**. قرارات بنتائجها المتوقعة والفعلية، وتوجيهات، ودروس، وخطوط زمنية تشمل الجهات المدموجة. يُولَّد ملف التسليم تلقائياً عند تغيير رئيس الوحدة. البحث نصي ودلالي. | `backend/app/memory/`، `backend/app/search/` |
| 4 | **مركز العمليات المحلي**. خريطة واحدة تجمع الطلبات، والشكاوى، والمشاريع، والمخالفات، والحوادث، والمرافق. يعمل على PostGIS، وفيه بث مباشر (SSE)، ومؤشرات للأحياء، وإدارة للحوادث. | `backend/app/ops/` |

### بقية الوحدات
| الوحدة | محتواها |
|---|---|
| **المعاملات ومحرك سير العمل** | مصمم بلا كود للمراحل، والجهات المالكة، والمدد (SLA)، والشروط على بيانات النموذج، والرسوم (ثابتة، أو لكل حقل، أو مشروطة)، والمرفقات الإلزامية، وفصل المهام بشرط "موظف مختلف".<br>لمسارات العمل إصدارات: المعاملات الجارية تحتفظ بالقواعد التي بدأت بها.<br>المعاملات تُصعَّد تلقائياً في الهرم الإداري، والاعتماد النهائي ممنوع حتى تُسدَّد الرسوم. |
| **بوابة المواطنين** (`/portal`) | حسابات وجلسات منفصلة للمواطنين، لا تختلط أبداً بحسابات الموظفين.<br>يستطيع المواطنون التقديم على التصاريح والرخص، ورفع المستندات، والدفع (بوابة دفع محاكاة)، وتقديم البلاغات بتحديد موقعها على الخريطة، وتقييم الطلبات المغلقة، ودفع المخالفات أو الاعتراض عليها، وحجز المواعيد، وقراءة اللوائح النافذة، وتقديم بلاغات نزاهة مجهولة الهوية برمز متابعة. |
| **الموارد البشرية** | إجازات بأرصدة وفصل مهام، وحضور، وتقييم موزون، وتوظيف حتى التعيين (يُنشئ ملف الموظف ويملأ المنصب)، ورواتب (إعداد، ثم اعتماد من شخص آخر، ثم ترحيل للميزانية). |
| **المشتريات والعقود والأصول** | طلبات الشراء تحجز من الميزانية (التزامات). المنافسات تُقيَّم بالسعر والجدارة الفنية، والترسية على غير العرض الأعلى تتطلب تبريراً مكتوباً. العقود تتابع دفعاتها، والأصول تتابع استهلاكها وقيمتها الدفترية. |
| **الشركات** | الخصخصة، وإعادة التأميم، وتغييرات رأس المال، والاندماجات. تغييرات الملكية تتطلب اعتماد المحافظ، وتُنفَّذ تنفيذاً ذرّياً، وتُكتب في الذاكرة المؤسسية. إفصاحات تضارب المصالح ما زالت تمنع المعتمِد صاحب المصلحة. |
| **الرقابة والنزاهة** | ملاحظات رقابية لا يغلقها إلا الجهاز الرقابي، والجهة محل الملاحظة ترد عليها. بلاغات نزاهة مجهولة الهوية (لا يُحفظ عنوان IP، ورمز المتابعة يُحفظ مجزّأً فقط). إفصاحات تضارب المصالح **تمنع تقنياً** الترسية على المورد المُفصَح عنه أو الصرف له. |
| **القضاء والتشريع** | قضاء مستقل: السلطة التنفيذية ترى **إحصاءات مجمعة فقط**، حتى مع صلاحية على مستوى الحكومة كلها. الأحكام **غير قابلة للتعديل** (يفرض ذلك مشغّل في قاعدة البيانات)، والتصحيحات سجلات منفصلة. الاعتراض على مخالفة يوقف تحصيل الغرامة حتى تقضي المحكمة. اللوائح تصوغها السلطة التنفيذية ويقرّها المجلس بعد تسجيل تصويته، واللوائح النافذة منشورة للعموم. |
| **السلامة العامة** | مؤشرات مكانية مجمعة فقط. لا يوجد كيان للأشخاص ولا تنبؤ بالأفراد. المواقع تُقرَّب إلى شبكة 250 متراً، وخلايا الخريطة التي تقل بلاغاتها عن 3 تُخفى، والنص الذي يحتوي بيانات شخصية (هويات، جوالات، لوحات، بريد) يُرفض. |
| **التقارير** | تسعة تقارير تُصدَّر بصيغة PDF (بالعربية المشكّلة)، أو Excel (بأوراق من اليمين لليسار)، أو CSV. يمكن جدولة التقارير، وتعمل بصلاحيات مالكها مع إعادة التحقق منها في كل تشغيل. |
| **الذكاء الاصطناعي** (نماذج جاهزة عبر API؛ **بلا تدريب ولا ضبط دقيق**) | • **المستشار** لديه 22 أداة مقيدة بالصلاحيات، ولا يستطيع إلا إعداد المسودات.<br>• **تصنيف الطلبات** يعمل بالنموذج أو بقواعد كلمات مفتاحية شفافة.<br>• **تحليل صور المخالفات** يزيل بيانات EXIF قبل الإرسال، ويوجّه النموذج بعدم وصف الأشخاص؛ والقرار دائماً للإنسان.<br>• **نسب قبول** الاقتراحات تُتابَع لكل نموذج. |
| **النواة** | RBAC + ABAC (نطاق الوحدة، نطاق الحي، فترات الصلاحية، التفويض، التحقق الثنائي لكل دور)، واستقلال القضاء والرقابة مفروض تقنياً، وسجل تدقيق متسلسل بالبصمات يكشف التلاعب، وسجل وحدات بتبعياتها، ومربع بحث موحد، وأقسام لوحة قيادة قابلة للسحب، وواجهات عربية وإنجليزية، من اليمين لليسار ومن اليسار لليمين، فاتحة وداكنة. |

## الرسومات الهيكلية

جميع الرسومات مكتوبة بلغة [Mermaid](https://mermaid.js.org/) وتظهر مباشرة على GitHub. وهي تصف الكود كما هو في هذا المستودع. أسماء الجداول في نموذج البيانات بقيت بالإنجليزية لأنها أسماء فعلية في قاعدة البيانات.

### 1. سياق النظام

```mermaid
flowchart LR
  staff(["موظفو الحكومة<br/>المحافظ، الوزراء، المسؤولون"])
  council(["المجلس المحلي"])
  court(["القضاة وكتّاب المحكمة"])
  audit(["الجهاز الرقابي"])
  citizen(["المواطنون والمنشآت"])
  anon(["مُبلِّغ مجهول الهوية"])

  subgraph LGOS["منصة LGOS"]
    web["تطبيق الموظفين<br/>React + TypeScript"]
    portal["بوابة المواطنين<br/>/portal"]
    api["الواجهة البرمجية API<br/>FastAPI كتلة واحدة بوحدات"]
  end

  llm[["مزوّد نموذج الذكاء الاصطناعي<br/>متوافق مع OpenAI أو Anthropic"]]
  tiles[["خادم بلاطات الخرائط"]]
  pay[["بوابة الدفع<br/>محاكاة في النسخة التجريبية"]]

  staff --> web
  council --> web
  court --> web
  audit --> web
  citizen --> portal
  anon --> portal
  web --> api
  portal --> api
  api -->|"نماذج جاهزة فقط، بلا تدريب"| llm
  web -.-> tiles
  portal -.-> tiles
  api -.-> pay
```

### 2. النشر (Docker Compose)

```mermaid
flowchart TB
  browser["المتصفح"] -->|"HTTPS 443 أو HTTP 8080"| web

  subgraph compose["Docker Compose"]
    web["web<br/>Nginx: ملفات الواجهة، رؤوس الأمان، CSP، حد الطلبات"]
    api["api<br/>Gunicorn + عمليات Uvicorn<br/>يطبّق ترحيلات قاعدة البيانات عند البدء"]
    scheduler["scheduler<br/>التقارير المجدولة، تصعيد المدد، فهرس البحث"]
    db[("db<br/>PostgreSQL 16 + PostGIS<br/>pgvector اختياري")]
    redis[("redis<br/>حد الطلبات المشترك")]
    uploads[("وحدة تخزين uploads<br/>المرفقات والتقارير المولّدة")]
    dbdata[("وحدة تخزين db-data")]
  end

  web -->|"/api/*"| api
  api --> db
  api --> redis
  api --> uploads
  scheduler --> db
  scheduler --> uploads
  db --- dbdata
  api -->|"HTTPS"| llm[["مزوّد الذكاء الاصطناعي"]]
```

### 3. مسار الطلب في الخلفية

```mermaid
flowchart LR
  req["طلب HTTP"] --> mw["الوسيط Middleware<br/>معرّف الطلب، رؤوس الأمان"]
  mw --> sess["التحقق من الجلسة<br/>كوكي httpOnly + ترويسة CSRF"]
  sess --> mod["require_module<br/>هل الوحدة مفعّلة؟"]
  mod --> perm["التحقق من الصلاحية<br/>RBAC + نطاق ABAC"]
  perm --> route["موجّه الوحدة"]
  route --> svc["الخدمة أو المحرك<br/>قواعد العمل، فصل المهام"]
  svc --> db[("PostgreSQL")]
  svc --> aud["سجل التدقيق<br/>إضافة فقط، سلسلة بصمات SHA-256"]
  aud --> db
```

### 4. تبعيات الوحدات

يمكن تفعيل كل وحدة أو تعطيلها من سجل الوحدات. لا تُفعَّل وحدة ما لم تكن الوحدات التي تعتمد عليها مفعّلة، ولا تُعطَّل وفيها أعمال مفتوحة.

```mermaid
flowchart BT
  org["org<br/>الهيكل"] --> core["core<br/>النواة"]
  hr["hr<br/>الموارد البشرية"] --> org
  finance["finance<br/>المالية"] --> org
  services["services<br/>الخدمات البلدية"] --> org
  memory["memory<br/>الذاكرة المؤسسية"] --> org
  dashboard["dashboard<br/>مركز القيادة"] --> org
  advisor["advisor<br/>المستشار الذكي"] --> org
  oversight["oversight<br/>الرقابة والنزاهة"] --> org
  judiciary["judiciary<br/>القضاء والتشريع"] --> org
  reports["reports<br/>التقارير"] --> org
  projects["projects<br/>المشاريع"] --> org
  projects --> finance
  companies["companies<br/>الشركات"] --> org
  companies --> finance
  procurement["procurement<br/>المشتريات"] --> org
  procurement --> finance
  ops["ops<br/>مركز العمليات"] --> org
  ops --> services
  workflow["workflow<br/>المعاملات"] --> org
  workflow --> services
  portal["portal<br/>بوابة المواطنين"] --> workflow
  portal --> services
  police["police<br/>السلامة العامة"] --> org
  police --> ops
  analytics["analytics<br/>التحليل الذكي"] --> services
  restructuring["restructuring<br/>إعادة الهيكلة"] --> org
  restructuring --> hr
  restructuring --> finance
  simulator["simulator<br/>محاكي القرارات"] --> org
  simulator --> hr
  simulator --> finance
  simulator --> services
  simulator --> projects
```

### 5. حالات الاستخدام: الحكم والمساءلة

```mermaid
flowchart LR
  gov(["المحافظ"])
  orgdev(["مسؤول التطوير التنظيمي"])
  minister(["الوزير"])
  fin(["وزير المالية"])
  council(["حساب المجلس"])
  judge(["القاضي"])
  auditor(["المدقق"])

  subgraph sys["LGOS"]
    uc1(["متابعة مركز القيادة"])
    uc2(["محاكاة قرار قبل اتخاذه"])
    uc3(["اعتماد خطط الهيكلة<br/>والقرارات التنفيذية وتغييرات الملكية"])
    uc4(["إعداد خطة هيكلة ومعاينة أثرها"])
    uc5(["تنفيذ خطة معتمدة"])
    uc6(["سؤال المستشار الذكي"])
    uc7(["الرد على الملاحظات الرقابية"])
    uc8(["اعتماد المشتريات والرواتب<br/>وترسية المنافسات"])
    uc9(["إقرار اللوائح أو ردّها<br/>بعد تسجيل تصويت المجلس"])
    uc10(["نظر القضايا وإصدار الأحكام"])
    uc11(["فتح الملاحظات الرقابية وإغلاقها وتصعيدها"])
    uc12(["معالجة بلاغات النزاهة المجهولة"])
  end

  gov --> uc1
  gov --> uc2
  gov --> uc3
  gov --> uc6
  orgdev --> uc4
  orgdev --> uc5
  minister --> uc1
  minister --> uc6
  minister --> uc7
  fin --> uc8
  council --> uc9
  judge --> uc10
  auditor --> uc11
  auditor --> uc12
```

### 6. حالات الاستخدام: الخدمات والجمهور

```mermaid
flowchart LR
  citizen(["المواطن"])
  anon(["مُبلِّغ مجهول الهوية"])
  agent(["موظف الخدمة"])
  hr(["مسؤول الموارد البشرية"])
  buyer(["مسؤول المشتريات"])
  admin(["مسؤول النظام"])

  subgraph sys["LGOS"]
    u1(["التقديم على تصريح أو رخصة"])
    u2(["رفع المستندات ودفع الرسوم"])
    u3(["الإبلاغ عن مشكلة على الخريطة"])
    u4(["دفع مخالفة أو الاعتراض عليها"])
    u5(["حجز موعد"])
    u6(["تقديم بلاغ نزاهة مجهول الهوية"])
    u7(["معالجة المعاملات مرحلة بمرحلة"])
    u8(["إدارة الإجازات والتوظيف<br/>وإعداد الرواتب"])
    u9(["رفع طلبات الشراء<br/>وتسجيل دفعات العقود"])
    u10(["تصميم مسارات العمل بلا كود"])
    u11(["إدارة المستخدمين والأدوار والتفويض والوحدات"])
  end

  citizen --> u1
  citizen --> u2
  citizen --> u3
  citizen --> u4
  citizen --> u5
  anon --> u6
  agent --> u7
  hr --> u8
  buyer --> u9
  admin --> u10
  admin --> u11
```

### 7. التسلسل: إعادة هيكلة وحدة

```mermaid
sequenceDiagram
  autonumber
  actor A as مسؤول التطوير التنظيمي
  actor G as المحافظ
  participant API as واجهة إعادة الهيكلة
  participant EX as المنفّذ
  participant DB as PostgreSQL
  participant AU as سجل التدقيق

  A->>API: إنشاء مسودة خطة (دمج، تقسيم، نقل...)
  A->>API: معاينة
  API->>DB: SAVEPOINT
  API->>EX: تشغيل العمليات
  EX->>DB: تطبيق التغييرات
  EX-->>API: تقرير الأثر (الميزانية، الموظفون، السجلات، المشكلات)
  API->>DB: ROLLBACK TO SAVEPOINT
  API-->>A: المعاينة، لم يتغير شيء
  A->>API: تقديم الخطة
  G->>API: اعتماد (بدور المحافظ المباشر)
  API->>AU: تسجيل الاعتماد
  A->>API: تنفيذ
  API->>DB: أخذ قفل استشاري
  API->>EX: تشغيل العمليات فعلياً
  EX->>DB: نقل الميزانيات والموظفين والصلاحيات والمعاملات والعقود والأصول
  EX->>EX: التحقق من الثوابت (مجموع الميزانية، سجلات الموظفين)
  alt الثوابت سليمة
    API->>DB: COMMIT
    API->>AU: تسجيل التنفيذ (متسلسل بالبصمات)
  else مخالفة أو بيانات متغيرة
    API->>DB: ROLLBACK
    API->>AU: تسجيل الفشل (في معاملة مستقلة)
  end
```

### 8. التسلسل: مواطن يتقدم بطلب تصريح

```mermaid
sequenceDiagram
  autonumber
  actor C as المواطن
  participant API as واجهة البوابة
  participant WF as محرك سير العمل
  actor S as موظف الخدمة
  participant PG as بوابة الدفع
  participant SC as المجدول

  C->>API: تسجيل الدخول (جلسة مواطن منفصلة عن الموظفين)
  C->>API: تقديم الطلب (بيانات النموذج، الموقع)
  API->>WF: التحقق من النموذج، حساب الرسوم، تجميد التعريف، تحديد المسار
  WF-->>API: المعاملة في المرحلة الأولى مع موعد نهائي
  C->>API: رفع المستندات (يُفحص النوع من المحتوى)
  S->>API: اعتماد أو إعادة أو رفض (ضمن نطاقه، وبقاعدة الموظف المختلف)
  opt أُعيد الطلب
    API-->>C: مطلوب تصحيح
    C->>API: إعادة التقديم
  end
  SC->>WF: تصعيد المراحل المتأخرة إلى رؤساء الوحدات
  C->>API: دفع الرسوم
  API->>PG: تحصيل
  PG-->>API: إيصال
  S->>API: الاعتماد النهائي (ممنوع قبل سداد الرسوم)
  API-->>C: معتمد، والسجل الكامل ظاهر في البوابة
```

### 9. التسلسل: المستشار الذكي

```mermaid
sequenceDiagram
  autonumber
  actor U as الموظف
  participant API as واجهة المستشار
  participant LLM as مزوّد الذكاء الاصطناعي
  participant T as طبقة الأدوات
  participant DB as PostgreSQL

  U->>API: سؤال
  API->>API: إبقاء الأدوات المسموحة بصلاحيات المستخدم والوحدات المفعّلة فقط
  API->>LLM: قواعد النظام، السؤال، الأدوات المسموحة
  loop حتى العدد المحدد من جولات الأدوات
    LLM-->>API: استدعاء أداة
    API->>T: تشغيل الأداة باسم هذا المستخدم
    T->>DB: قراءة البيانات ضمن نطاق المستخدم
    T-->>API: النتيجة بعد حجب الحقول الحساسة
    API->>LLM: نتيجة الأداة
  end
  LLM-->>API: الإجابة
  API->>DB: تسجيل المحادثة واستدعاءات الأدوات والمصادر
  API-->>U: الإجابة، الأدوات المستخدمة، المصادر
  Note over API,T: أدوات الكتابة تُعدّ مسودات فقط، والاعتماد لإنسان.
```

### 10. الحالات: خطة إعادة الهيكلة

```mermaid
stateDiagram-v2
  state "مسودة" as draft
  state "مقدَّمة" as submitted
  state "معتمدة" as approved
  state "مرفوضة" as rejected
  state "منفَّذة" as executed
  state "فشلت" as failed
  [*] --> draft
  draft --> draft: معاينة (بلا تغيير)
  draft --> submitted: تقديم (المُعِدّ)
  submitted --> approved: اعتماد (المحافظ)
  submitted --> rejected: رفض (المحافظ)
  submitted --> draft: إعادة
  rejected --> draft: إعادة
  approved --> executed: تنفيذ، والثوابت سليمة
  approved --> failed: رُفض التنفيذ
  executed --> [*]
  failed --> [*]
```

### 11. الحالات: المعاملة (تصريح أو رخصة)

```mermaid
stateDiagram-v2
  state "مقدَّمة" as submitted
  state "قيد المراجعة" as in_review
  state "معادة للتصحيح" as returned
  state "مرفوضة" as rejected
  state "معتمدة" as approved
  state "ملغاة" as cancelled
  [*] --> submitted: تقديم (البوابة أو الكاونتر)
  submitted --> in_review: اعتماد مرحلة
  in_review --> in_review: اعتماد المرحلة التالية
  submitted --> returned: إعادة مع السبب
  in_review --> returned: إعادة مع السبب
  returned --> in_review: إعادة التقديم
  submitted --> rejected: رفض مع السبب
  in_review --> rejected: رفض مع السبب
  submitted --> approved: اعتماد آخر مرحلة وسداد الرسوم
  in_review --> approved: اعتماد آخر مرحلة وسداد الرسوم
  submitted --> cancelled: سحب الطلب
  in_review --> cancelled: سحب الطلب
  returned --> cancelled: سحب الطلب
  approved --> [*]
  rejected --> [*]
  cancelled --> [*]
```

### 12. نموذج البيانات الأساسي (مبسّط)

```mermaid
erDiagram
  ORG_UNITS ||--o{ ORG_UNITS : "تتبعها"
  ORG_UNITS ||--o{ POSITIONS : "تضم"
  POSITIONS ||--o| EMPLOYEES : "يشغله"
  ORG_UNITS ||--o{ BUDGET_LINES : "تموّلها"
  BUDGET_LINES ||--o{ BUDGET_LINES : "أصل البند"
  BUDGET_LINES ||--o{ COMMITMENTS : "يحجز"
  PURCHASE_REQUESTS ||--o{ TENDERS : "تُطرح في"
  TENDERS ||--o{ BIDS : "تستقبل"
  VENDORS ||--o{ CONTRACTS : "يملك"
  CONTRACTS }o--|| BUDGET_LINES : "تُحمَّل على"
  USERS ||--o{ ROLE_ASSIGNMENTS : "يحمل"
  ROLES ||--o{ ROLE_ASSIGNMENTS : "يمنح"
  ORG_UNITS ||--o{ ROLE_ASSIGNMENTS : "تحدد نطاق"
  RESTRUCTURING_PLANS ||--o{ RESTRUCTURING_OPERATIONS : "تتضمن"
  WORKFLOW_DEFINITIONS ||--o{ CASES : "قواعد بإصدارات"
  CASES ||--o{ CASE_EVENTS : "سجلها"
  ORG_UNITS ||--o{ CASES : "مسندة إليها"
  DISTRICTS ||--o{ SERVICE_REQUESTS : "تقع فيه"
  DECISIONS ||--o{ DECISION_OUTCOMES : "تُقاس بـ"
  AUDIT_EVENTS {
    int id
    datetime at
    string action
    string prev_hash
    string hash
  }
```

## التشغيل السريع (Docker)

```bash
./scripts/demo-up.sh          # ينشئ .env بأسرار عشوائية، ويبني، ويشغّل، ويحمّل البيانات التجريبية الوهمية
```
أو خطوة بخطوة:
```bash
cp .env.example .env          # اضبط POSTGRES_PASSWORD و LGOS_SECRET_KEY (openssl rand -hex 32)
docker compose up -d --build
docker compose exec api python -m app.cli seed-demo          # بيانات تجريبية   -- أو --
docker compose exec api python -m app.cli create-admin --username admin --full-name "System Administrator"
```

افتح **http://localhost:8080**. بوابة المواطنين على **http://localhost:8080/portal**.

حسابات العرض التجريبي كلها بكلمة المرور **`Demo#Valley2026`**:

| المستخدم | الدور | جرّب |
|---|---|---|
| `governor` | المحافظ | مركز القيادة، والاعتمادات، وإحصاءات القضاء (لا ملفات القضايا) |
| `works` · `municipal` · `transport` | الوزراء | وزارة كل منهم؛ دون اعتماد عام للقرارات المؤسسية |
| `finance` | وزير المالية | اعتماد الرواتب والمشتريات وترسية المنافسات. لديه إفصاح عن تضارب مصالح مع أحد الموردين، فتُمنع ترسيته عليه. |
| `orgdev` | التطوير التنظيمي | خطط إعادة الهيكلة |
| `agent` · `engineer` · `inspector` | موظفو الخدمة | معالجة المعاملات (مع فصل المهام بين المراحل) |
| `hr` | مسؤول الموارد البشرية | الإجازات، والتوظيف، وإعداد الرواتب |
| `buyer` | مسؤول المشتريات | طلبات الشراء، ودفعات العقود |
| `auditor` | الرقابة | الملاحظات الرقابية، وبلاغات النزاهة |
| `council` | حساب المجلس | تسجيل قرارات المجلس في التشريعات والمقترحات التنظيمية بعد التصويت |
| `judge` · `clerk` | المحكمة | القضايا، والجلسات، والأحكام |
| `police` | ضابط السلامة العامة | بيانات السلامة المجمعة |
| `planner` · `deputy` · `ops` · `admin` | أدوار أخرى | التخطيط، والعمليات، والإدارة |

### صلاحيات الاعتماد

- يعتمد المحافظ القرارات المؤسسية غير التنظيمية، وخطط إعادة الهيكلة، وتغييرات الملكية. ويجوز للمحافظ اعتماد مقترحاته التنفيذية بنفسه؛ ويبقى التنفيذ إجراءً مستقلاً حيث يتطلبه مسار العمل.
- يحتفظ المختصون الماليون باعتماد الرواتب والمشتريات؛ ولا تحتاج هذه إلى اعتماد ثانٍ من المحافظ.
- يسجّل حساب المجلس القرارات التشريعية والتنظيمية بعد تصويت المجلس. ويتطلب الإقرار والرفض والإلغاء مرجع المحضر ونتيجة التصويت في سجل التدقيق.
- تبقى الأحكام القضائية بيد القضاء المستقل.

**حسابات بوابة المواطنين:**
- `citizen1@demo.example` و`citizen2@demo.example` و`citizen3@demo.example`، وكلها بكلمة المرور `Demo#Valley2026`.
- رمز متابعة بلاغ النزاهة المجهول: `DEMO-TRACK-2026`.

## التشغيل على GitHub

- **Codespaces:** ‏Code ← Codespaces ← Create codespace. يعمل `scripts/demo-up.sh` تلقائياً ويُفتح المنفذ 8080.
- **CI** (`.github/workflows/ci.yml`): اختبارات الخلفية على PostGIS حقيقي، وفحص الأسلوب، وبناء الواجهة، وبناء صور Docker.
- **الإصدار** (`.github/workflows/release.yml`):
  - كل دفع إلى `main` ينشر `ghcr.io/<owner>/lgos-api` و`lgos-web` و`lgos-db`؛
  - الوسم `v*` يُنشئ أيضاً GitHub Release فيه ملفات الصور (`docker save`) للخوادم غير المتصلة بالإنترنت، مع حزمة نشر وبصمات SHA256.
- **التشغيل من الصور المنشورة:** اضبط `LGOS_IMAGE_OWNER` في `.env`، ثم:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
  docker compose -f docker-compose.yml -f docker-compose.ghcr.yml up -d
  ```

## التطوير المحلي

المتطلبات: Python 3.12 أو أحدث، وPostgreSQL 16 مع PostGIS 3.4 (وpgvector اختياري).

```bash
cd backend && pip install -r requirements-dev.txt
export LGOS_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/lgos LGOS_COOKIE_SECURE=false LGOS_UPLOAD_DIR=/tmp/lgos-uploads
alembic upgrade head && python -m app.cli seed-demo
uvicorn app.main:app --reload            # توثيق الواجهة البرمجية: http://localhost:8000/api/docs
python -m app.cli run-scheduler          # المهام الخلفية (في نافذة طرفية أخرى)
pytest                                   # 79 اختباراً على PostgreSQL/PostGIS حقيقي (انظر tests/conftest.py)

cd frontend && npm ci && npm run dev     # http://localhost:5173 (يوجّه /api إلى المنفذ 8000)
```

## ربط نموذج ذكاء اصطناعي

استخدم أي نقطة نهاية متوافقة مع OpenAI (‏OpenAI، أو Gemini، أو Groq، أو OpenRouter، أو Ollama أو vLLM محلياً) أو Anthropic. اضبطها في `.env`:
```
LGOS_LLM_PROVIDER=openai_compatible
LGOS_LLM_BASE_URL=https://...        LGOS_LLM_MODEL=...        LGOS_LLM_API_KEY=...
LGOS_EMBED_MODEL=...                 # اختياري: البحث الدلالي
LGOS_VISION_MODEL=...                # اختياري: تحليل الصور
```
تبقى المفاتيح على الخادم ولا تُرسَل أبداً إلى المتصفح. إذا لم يُضبط أي نموذج، يعمل كل شيء ما عدا محادثة المستشار وتحليل الصور. التصنيف يرجع إلى قواعد الكلمات المفتاحية، والبحث يرجع إلى مطابقة الكلمات.

## التوثيق

هذه الوثائق بالعربية:
- [التصور المعماري وتصميم قاعدة البيانات](docs/ARCHITECTURE.ar.md)
- [التثبيت والتشغيل والإدارة](docs/OPERATIONS.ar.md)
- [دليل المستخدم](docs/USER_GUIDE.ar.md)
- [الحالة، والاختبارات، والحدود، ومتطلبات الإنتاج](docs/STATUS.ar.md)

مرجع الواجهة البرمجية على `/api/docs` (‏OpenAPI).

## الترخيص

اختر ترخيصاً قبل النشر (مثل MIT أو Apache-2.0). خط IBM Plex Sans Arabic المضمَّن مرخص بموجب SIL Open Font License (`backend/app/reports/fonts/OFL-LICENSE.txt`).

</div>
