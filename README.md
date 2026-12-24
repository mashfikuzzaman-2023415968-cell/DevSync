# DevSync

**Plan the project, hire a fair team, monitor the work, learn from it.**

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.142-009688?logo=fastapi&logoColor=white)
![React 18](https://img.shields.io/badge/React-18-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

DevSync is a web platform for collaborative software crowdsourcing. A client plans a project with the
Critical Path Method, DevSync forms a balanced team of freelance developers with a reputation-aware
optimiser, the work is monitored through evidence, payments run through milestone escrow, and what
actually happened feeds back into reputation, so that the next team is chosen more fairly.

It implements and extends the published model of Akter et al. (2023), *Reputation aware optimal team
formation for collaborative software crowdsourcing in industry 5.0*, as a complete, tested product.

![DevSync homepage](docs/images/homepage.png)

## Contents

- [Why DevSync](#why-devsync)
- [Highlights](#highlights)
- [Screenshots](#screenshots)
- [Features](#features)
- [The algorithms](#the-algorithms)
- [Architecture](#architecture)
- [Technology](#technology)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Security](#security)
- [Testing and quality](#testing-and-quality)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [Project status](#project-status)
- [Limitations](#limitations)
- [Contributing](#contributing)
- [Citation](#citation)
- [License](#license)
- [Team](#team)

## Why DevSync

| Problem on freelance platforms | What DevSync does |
|---|---|
| Newcomers are trapped: without reviews there is no first project, and without a project there are no reviews | A role assessment replaces the missing track record, and the client can guarantee places for newcomers and see exactly what that choice costs |
| Clients are given individuals and must assemble a team themselves | Whole teams are optimised for competency, teamwork, time and cost, and every choice is explained |
| Hiring tools do not track work, and tracking tools do not hire | One workflow from the plan to the final review |
| Star ratings can be inflated, traded or used for revenge | Reputation rests on recorded evidence, blind reviews, reviewer trust and collusion detection |
| Disputes end in one person's word against another's | A five-stage process with frozen evidence, written decisions and an appeal to a different administrator |

## Highlights

- **Research turned into a product.** Equations 1–23 and both algorithms of the paper are implemented
  and mapped, one by one, to functions and tests. Every ambiguity in the paper has a documented default
  and its own named test. A replication mode switches off DevSync's extensions.
- **Decisions people can check.** Small team-formation problems are verified against an exact solver.
  Clients see why a team was chosen; developers see why they were not, and the price at which they
  would have been.
- **Money that always balances.** Payments use an append-only, double-entry ledger in integer paisa,
  with idempotent postings and invariants enforced by the database. Payments are simulated.
- **Security in depth.** Permissions are denied by default in the application and enforced again by
  PostgreSQL row-level security. Audit records are hash-chained and cannot be edited.
- **Evidence, not surveillance.** Progress comes from tasks, check-ins, submissions and optional GitHub
  activity. There are no screenshots, keystroke logs or time trackers.
- **Verified in one command.** A 20-step gate covers static analysis, security, database, API, browser,
  accessibility, visual and performance checks, and stops at the first failure.

| Latest full gate (24 December 2026) | Result |
|---|---|
| Backend tests | 4,353 passed, 94.2 % coverage |
| Frontend tests | 1,171 passed, 88.8 % line coverage |
| Security test suite | 1,113 passed |
| API contract and fuzzing | 1,842 passed |
| End-to-end, accessibility and visual tests | 140, 70 and 311 passed |
| Dynamic security scan (OWASP ZAP, passive) | 0 high, 0 medium |
| Homepage Lighthouse performance | 100 desktop, 94 mobile |

## Screenshots

All people, projects and figures below are seeded demo data.

**Team formation.** The client sets priorities and a minimum number of newcomers. Each member's
contribution to the score, the cost of fairness and the check against the exact optimum are visible.

![Team formation with priorities, team members and the cost of fairness](docs/images/team-formation.png)

| Critical path planning | Project monitoring |
|---|---|
| ![Gantt chart with the critical path](docs/images/project-plan.png) | ![Workspace overview with progress, forecast and risks](docs/images/workspace-overview.png) |
| **Baseline against forecast** | **Escrow and payouts** |
| ![Timeline comparing the baseline with the forecast](docs/images/timeline-forecast.png) | ![Milestone payments with a reward](docs/images/payments.png) |
| **Explained reputation** | **Dispute case for administrators** |
| ![Reputation parameters and radar chart](docs/images/reputation.png) | ![Dispute case in the investigation stage](docs/images/dispute-case.png) |

## Features

```mermaid
flowchart LR
    Plan["Plan<br/>critical path"] --> Bid["Sealed bids<br/>and filtering"]
    Bid --> Form["Form a<br/>fair team"]
    Form --> Work["Work and<br/>monitor"]
    Work --> Pay["Approve<br/>and pay"]
    Pay --> Review["Blind<br/>reviews"]
    Review --> Rep["Update<br/>reputation"]
    Rep -->|next team| Bid
```

### For clients

- **Planning:** a guided project wizard, milestones with dependencies, cycle detection, critical path,
  Gantt chart, dependency graph and frozen baselines.
- **Hiring:** sealed bids, transparent eligibility rules, four team presets, adjustable priorities, a
  fairness dial, comparison of alternative teams, invitations and a recommended team lead.
- **Monitoring:** progress, budget use, forecast finish date, team health and explained risks with
  suggested actions.
- **Continuity:** when a member leaves, ranked replacements show their effect on schedule and budget.
- **Payments:** milestone escrow, approval or requested changes, a bonus pool and a complete history.

### For developers

- **A fair start:** role-specific assessments drawn from a bank of 370 questions, practice tests, and
  coding challenges judged in an isolated sandbox.
- **Profile:** skills, portfolio, reviewed certificates, and a reputation page that explains each change.
- **Finding work:** search, recommendations, and a client trust profile based on verified payment records.
- **Working:** Kanban board, check-ins, files, discussions, blockers and optional GitHub evidence.
- **Getting paid:** agreed contribution splits, automatic approval when a client does not respond, and
  an earnings page.

### Fair work and integrity

- **Project agreement** accepted by the client and every member before work starts, with acceptance
  criteria, revision limits and agreed plan changes.
- **Versioned policies** with recorded acceptance.
- **Blind reviews** in both directions, with contests, reviewer trust and rules that detect rating rings,
  reciprocal inflation, coordinated bids and self-dealing.
- **Five-stage disputes:** direct resolution, formal case, investigation, documented decision and appeal.
- **Proportional sanctions** that can be appealed, and reports that protect the reporter's identity.

### For administrators

- Queues for disputes, integrity flags, reports, certificates, contests and platform alerts.
- User and project management, with step-up authentication for sensitive actions.
- Fairness analytics, formation-run verification, payment tracing and reputation tools.
- Versioned platform settings, and an audit log whose hash chain can be verified on demand.

## The algorithms

The algorithms are pure Python: no database, network or clock, and seeded randomness, so every run can
be reproduced.

| Area | Method | Source |
|---|---|---|
| Reputation | Competency and prior performance from diversity, communication, reviews, re-employment and timeliness | Paper, Eq. 1–12 |
| Bid filtering | Constraint filtering and shortlisting, extended with a newcomer rule | Paper, Algorithm 1, extended |
| Team formation | Binary particle swarm optimisation with a repair operator | Paper, Eq. 13–19 and Algorithm 2, extended |
| Payment policy | Rewards and penalties based on quality and punctuality | Paper, Eq. 20–23 |
| Verification | Exact enumeration for up to 18 candidates | DevSync |
| Fairness | Guaranteed newcomer places and the measured cost of fairness | DevSync |
| Planning | Critical path, slack, schedule forecasting and a risk engine | DevSync |
| Integrity | Reviewer trust, robust aggregation and collusion rules | DevSync |

**Measured results, on simulated data only:**

- The optimiser found the exact optimum in **98.3 %** of 298 random instances, with a mean gap of 0.042 %.
- On 99 simulated jobs it matched or beat a greedy top-rated baseline every time, scoring 12.7 % higher
  on average.
- Computed performance correlates with the simulated developers' hidden quality at a Spearman
  coefficient of **0.797**.

These figures are not evidence about real users. Methods, seeds and worked examples are in
[docs/ALGORITHMS.md](docs/ALGORITHMS.md) and [docs/SIMULATOR.md](docs/SIMULATOR.md); the equation-by-equation
mapping is in [docs/PAPER_ALIGNMENT.md](docs/PAPER_ALIGNMENT.md).

## Architecture

```mermaid
flowchart LR
    Browser["React app"] -->|HTTPS| Nginx["Nginx<br/>TLS, static files,<br/>rate limits, load balancing"]
    Nginx --> API["FastAPI<br/>stateless replicas"]
    API --> PG[("PostgreSQL 16<br/>row-level security")]
    API --> Redis[("Redis 7<br/>sessions, limits, queues")]
    Scheduler["Scheduler"] --> Redis
    Redis --> Worker["RQ workers"]
    Worker --> PG
    Worker --> Judge0["Judge0 sandbox<br/>isolated network"]
    Worker --> GitHub["GitHub API<br/>read-only"]
    Worker --> Mail["Email"]
```

- **Strict layers:** API, services, repositories and models, enforced by an automated import check.
- **Contract first:** 368 API operations are described in OpenAPI. The TypeScript types are generated
  from that contract, and the gate fails if code and contract differ.
- **Asynchronous heavy work:** team formation, judging, exports and synchronisation run in background
  workers, with live updates over server-sent events.
- **Small attack surface:** only Nginx publishes application ports. Application containers run without
  root, with a read-only file system and no Linux capabilities.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), the [architecture diagram](docs/design/architecture.svg),
the [use cases](docs/design/use-cases.svg) and the [entity-relationship diagram](docs/design/erd.svg).

## Technology

| Layer | Technologies |
|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, Radix UI, TanStack Query, React Hook Form, Zod, Framer Motion, React Three Fiber, CodeMirror |
| Backend | Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 (async), Alembic, NumPy, NetworkX |
| Data and jobs | PostgreSQL 16, Redis 7, RQ, APScheduler |
| Infrastructure | Docker Compose, Nginx, Gunicorn and Uvicorn, Judge0, Mailpit for local email |
| Testing | pytest, Hypothesis, Schemathesis, Vitest, Testing Library, Playwright, axe, Lighthouse |
| Security tooling | Bandit, Semgrep, gitleaks, pip-audit, npm audit, Trivy, OWASP ZAP |

## Getting started

### Requirements

- Linux, or Windows with WSL 2 (Ubuntu); clone inside the Linux file system, not under `/mnt/c`
- Docker 24 or newer with Compose v2, usable without `sudo`
- `git`, `make` and Python 3.11 or newer
- Node.js 22, for frontend development and tests
- 8 GB of memory recommended

### Explore the demo

The quickest way to see DevSync is the demo stack, which starts with realistic projects at every stage.

```bash
git clone https://github.com/mashfikuzzaman-2023415968-cell/DevSync.git
cd DevSync
make env                   # creates .env with strong random secrets
make certs                 # creates a local TLS certificate
make demo-up STAGE=3       # builds, starts and seeds the demo
```

Open <https://localhost>. The demo accounts and their passwords are printed at the end of the command and
saved in `runs/demos/accounts-3.txt`. The first build downloads images and can take several minutes. A
self-signed certificate causes a browser warning; install `mkcert` before `make certs` to avoid it.

| Address | Purpose |
|---|---|
| <https://localhost> | The application |
| <http://127.0.0.1:8025> | Mailpit: every email and text message the demo sends |

Stop it with `make demo-down`; the data is kept. `make demo-reset STAGE=3` restores the original demo data.

### Develop

```bash
make env && make certs     # first run only
make up                    # development stack with backend reload
make migrate               # apply database migrations
make create-admin          # optional: create an administrator
```

This starts with no user accounts. Register through the interface: verification emails arrive in Mailpit,
and phone codes appear at <https://localhost/sandbox/sms>, a page that
exists only in development, test and demo environments.

The demo and development stacks use the same ports and separate databases. Stop one before starting the
other. Run `make help` for every command.

### Troubleshooting

| Problem | Solution |
|---|---|
| Port 80 or 443 is in use | Set `HTTP_PORT` and `HTTPS_PORT` in `.env`, and `PUBLIC_ORIGIN` to match, for example `https://localhost:8443` |
| Administrator codes are rejected on WSL after sleep | The clock has drifted: run `sudo hwclock -s` |
| Coding challenges do not run | Judge0 is optional: start it with `make up-sandbox` or `make demo-up STAGE=3 SANDBOX=1`. It needs a host with cgroup v1; see [docs/TESTING.md](docs/TESTING.md) |

## Configuration

`make env` creates `.env` from [.env.example](.env.example), which documents every variable. It never
overwrites existing secrets. The main settings are:

| Variable | Purpose |
|---|---|
| `DEVSYNC_ENV` | Environment; production refuses to start with insecure settings |
| `PUBLIC_ORIGIN`, `ALLOWED_HOSTS` | The address the application is served from |
| `SMTP_HOST`, `SMTP_PORT`, `EMAIL_FROM` | Outgoing email |
| `GITHUB_TOKEN` | Optional read-only token for GitHub evidence |
| `JUDGE0_URL` | Address of the code-execution sandbox |
| `ADMIN_ALLOWED_CIDRS` | Optional network allow-list for the admin area |

Business rules, such as fees, review periods and algorithm weights, are versioned platform settings that
administrators change in the application. Never commit `.env`.

## Security

- **Accounts:** Argon2id passwords, breached-password checks, email and phone verification, lockout, and
  mandatory two-factor authentication for administrators.
- **Sessions:** opaque, rotating, revocable server-side sessions in secure cookies, with CSRF protection.
- **Authorization:** denied by default. A test fails for any route without a declared permission.
- **Database:** row-level security is enabled and forced on 108 of 111 tables. The other three are two
  public catalogues and the migration marker. Each service uses a least-privilege role.
- **Files:** content-based type detection, image re-encoding, metadata removal and short-lived signed links.
- **Browser:** a strict Content Security Policy with no third-party origins.
- **Untrusted code:** runs only in Judge0, on a network with no route to the application or the internet.
- **Audit:** append-only, hash-chained records of sensitive actions.
- **Process:** a threat model, and a written security review for every development phase.

Details are in [docs/SECURITY.md](docs/SECURITY.md) and [docs/security-reviews/](docs/security-reviews/).
Please report a vulnerability privately to the team, not in a public issue.

## Testing and quality

| Command | What it runs |
|---|---|
| `make test-unit` | Fast backend and frontend unit tests |
| `make test` | Backend tests on an isolated stack, and frontend tests |
| `make e2e`, `make a11y` | Browser and accessibility tests on the running test stack |
| `make security` | Static security scans and security tests |
| `make fuzz`, `make zap` | API fuzzing and the dynamic security scan |
| `make gate PHASE=14` | The complete 20-step quality gate |

Backend tests run in Docker. Frontend and browser tests need `npm ci` in `frontend/` first, and the browser
tests also need `make test-stack-up`. A faster local setup is described in [CLAUDE.md](CLAUDE.md). The full gate takes about 3 hours 40 minutes and needs native Linux with a GPU for
the 3D frame-rate check.

The interface is tested for WCAG 2.1 AA problems with axe, in light and dark themes, from phones to
desktops. See [docs/TESTING.md](docs/TESTING.md) for the test layers.

## Repository layout

```text
DevSync/
├── backend/
│   ├── app/
│   │   ├── algorithms/     Pure, seeded research and planning algorithms
│   │   ├── api/            HTTP routes and dependencies
│   │   ├── core/           Security, sessions, configuration, money
│   │   ├── services/       Business rules and transactions
│   │   ├── repositories/   Database queries
│   │   ├── models/         SQLAlchemy models
│   │   ├── integrations/   Email, SMS, GitHub and Judge0
│   │   ├── jobs/           Background workers and schedules
│   │   └── uploads/        File validation and storage
│   ├── alembic/            Database migrations and seed catalogues
│   ├── scripts/            Quality gate, checkers, demo data and experiments
│   └── tests/              Unit, API, integration, security, property and other tests
├── frontend/
│   ├── src/                React application, organised by feature
│   └── e2e/                Playwright tests and visual baselines
├── infra/                  Nginx, PostgreSQL, Judge0 and security-scan configuration
├── docs/                   Architecture, guides, plans, reviews and policies
├── docker-compose*.yml     Base, development, test, production and demo stacks
└── Makefile                Every project command
```

## Documentation

| Topic | Documents |
|---|---|
| User guides | [Client](docs/USER_GUIDE_CLIENT.md), [Developer](docs/USER_GUIDE_DEVELOPER.md), [Administrator](docs/USER_GUIDE_ADMIN.md) |
| Design | [Architecture](docs/ARCHITECTURE.md), [Interface guide](docs/UI_GUIDE.md), [Build specification](DEVSYNC_BUILD_SPEC.md) |
| Research | [Algorithms](docs/ALGORITHMS.md), [Paper alignment](docs/PAPER_ALIGNMENT.md), [Market simulator](docs/SIMULATOR.md), [Role assessment](docs/ROLE_ASSESSMENT.md) |
| API | [Guide](docs/API.md), [OpenAPI contract](docs/api/openapi.json) |
| Quality | [Testing](docs/TESTING.md), [Security](docs/SECURITY.md) |
| Policy | [Rights policy and disputes](docs/POLICY.md) |
| Operations | [Demo tools](docs/DEMO_TOOLS.md) |
| Decisions | [Decision log](DECISIONS.md) |

## Project status

The complete product workflow, from planning to disputes and appeals, is built and has passed its quality
gate (phases 0–14). Two phases remain:

| Phase | Scope | Status |
|---|---|---|
| 0–14 | Platform, algorithms, workspace, payments, reviews, disputes, administration, integrations, fair work | Complete |
| 15 | Load and failure testing, caching, scaling and further hardening | Next |
| 16 | Full experiments, production deployment guide, backup and restore, final release | Planned |

## Limitations

- Payments are simulated; no real money moves. Phone messages are simulated too.
- Research results come from simulated data, not from real users.
- The platform has not yet been load-tested or deployed to production.
- Version 1 of the rights policy is a proposal awaiting review by a qualified lawyer in Bangladesh.
  Platform decisions are not legal judgments.
- GitHub usernames are not yet verified as belonging to the developer who enters them.

## Contributing

DevSync is a university project and is developed by its team. Suggestions and bug reports are welcome as
GitHub issues. Changes must include tests for invalid input and refused access as well as for success, and
must pass the quality gate. The working rules are in [CLAUDE.md](CLAUDE.md).

## Citation

DevSync builds on this paper:

> Akter, S.N., Sinthia, A.K., Roy, P., Razzaque, M.A., Hassan, M.M., Pupo, F., Fortino, G. (2023).
> Reputation aware optimal team formation for collaborative software crowdsourcing in industry 5.0.
> *Journal of King Saud University – Computer and Information Sciences*, 35(8), 101710.

## License

No open-source license has been granted yet, so all rights remain with the authors. Contact the team before
reusing the code. Third-party components keep their own licenses.

## Team

DevSync is developed for CSE 3102, Software Design and Development Project, at the Department of Computer
Science and Engineering, University of Dhaka, under the supervision of **Palash Roy**.

| Member | Role |
|---|---|
| Mashfikuzzaman Taeen | Team leader |
| Salwa Baki | Backend developer |
| Raisa Tabassum | Frontend developer |
| Sara Binte Shafayet | Tester |

The project is built with AI assistance, as disclosed in [docs/AI_ASSISTANCE.md](docs/AI_ASSISTANCE.md).
