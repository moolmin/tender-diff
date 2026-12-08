<p align="center">
  <img src="docs/assets/logo.svg" alt="TenderDiff wordmark" width="200">
</p>

<p align="center">
  <strong>Evidence-first procurement change intelligence.</strong><br>
  Track what changed. Understand why it matters. Trace every change back to its source.
</p>

<p align="center">
  <a href="https://moolmin.github.io/tender-diff/"><strong>Demo</strong></a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="ROADMAP.md">Roadmap</a>
</p>

## Overview

Each amendment can change a tender's requirements, making the current version hard to piece together across PDFs.

TenderDiff reconstructs the current tender state, highlights meaningful changes, and links them to source evidence. It keeps LLM extraction separate from deterministic verification and explicit review.

<p align="center">
  <a href="https://moolmin.github.io/tender-diff/"><img src="docs/assets/product-showcase.gif" alt="TenderDiff local workspace showing tender documents, review, current state, and changes" width="900"></a>
</p>

The [read-only demo](https://moolmin.github.io/tender-diff/) replays recorded pipeline results from live-model extraction. Review decisions were scripted or AI-assisted, not human-validated. The backend is for trusted local use. See the [demo guide](docs/demo.md) for provenance, deployment details, and limitations.

## Features

- **Structured Extraction:** Produce unverified, structured candidates from source PDFs.
- **Evidence Verification:** Locate source passages and assess supported claims with deterministic rules.
- **Amendment Reconciliation:** Apply accepted changes in confirmed order.
- **Tender State & History:** Preserve current requirements and their revisions.
- **Change Intelligence:** Show evidence-linked changes and derived actions.
- **Reproducible Evaluation:** Score extraction strategies and end-to-end comparisons on versioned datasets.

## Beyond Textual Diffs

TenderDiff compares reconstructed tender states rather than raw PDF text. The Changes workspace shows meaningful changes with revision context and source evidence. Unaffected requirements remain in the current state.

![Changes workspace showing revision context and applied requirement changes](docs/assets/changes.png)

## How It Works

```mermaid
flowchart TD
    A["Original PDF or amendment"] --> B["Ingest source PDF"]
    B -->|Native PDF default| C["LLM extraction candidates"]
    B --> P["Parse PDF for evidence"]
    P -.->|Optional parsed input| C
    P --> D["Deterministic evidence check"]
    C --> D
    D --> E["Semantic assessment"]
    E --> F{"Explicit review"}
    F -->|Eligible original accepted| G["Initialize baseline"]
    F -->|Amendment accepted| H["Reconcile in confirmed order"]
    F -->|Rejected, deferred, unresolved| U["Review outcomes + issues"]
    G --> I["Authoritative state + revisions"]
    I --> H
    H --> I
    H -->|Conflicts| U
    I -->|Compare revisions| J["Changes, analysis + actions"]
```

Source matching does not prove semantic correctness or authorize acceptance. An accepted original initializes the baseline before ordered amendments change it. Derived actions cannot change authoritative tender state.

## Evaluation

| Mode | Purpose |
| --- | --- |
| **Extraction Strategy** | Compare native PDF and parsed-document extraction. |
| **End-to-End Comparison** | Compare the evidence-first pipeline with an LLM-only baseline. |

Versioned runs use fingerprinted datasets, deterministic scoring, and case-level inspection. Synthetic runs with scripted fake providers validate the workflow, not model accuracy. Human-annotated real-world comparison remains incomplete. See the [Evaluation Guide](docs/evaluation.md) and [Comparative Results](apps/api/evaluation/COMPARATIVE-RESULTS.md).

## Tech Stack

| Layer | Technologies | Rationale |
| --- | --- | --- |
| Frontend | <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/react/react-original.svg" alt="React logo" width="24" height="24"> <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/typescript/typescript-original.svg" alt="TypeScript logo" width="24" height="24"> <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/vitejs/vitejs-original.svg" alt="Vite logo" width="24" height="24"><br>React, TypeScript, Vite | Type-safe tender review and comparison interfaces. |
| UI & State | <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/tailwindcss/tailwindcss-original.svg" alt="Tailwind CSS logo" width="24" height="24"><br>Tailwind CSS, shadcn/ui, TanStack Router and Query | Consistent UI primitives and server-state management. |
| Backend | <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/python/python-original.svg" alt="Python logo" width="24" height="24"> <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/fastapi/fastapi-original.svg" alt="FastAPI logo" width="24" height="24"><br>Python, FastAPI, Pydantic | Validated domain models and typed API contracts. |
| Persistence | <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/postgresql/postgresql-original.svg" alt="PostgreSQL logo" width="24" height="24"> <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/sqlalchemy/sqlalchemy-original.svg" alt="SQLAlchemy logo" width="24" height="24"><br>PostgreSQL, SQLAlchemy, Alembic | Transactional reconciliation and traceable evidence lineage. |
| Document Intelligence | OpenAI, pdfplumber | Structured model extraction and deterministic PDF evidence access. |
| Testing & Quality | <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/pytest/pytest-original.svg" alt="pytest logo" width="24" height="24"> <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/vitest/vitest-original.svg" alt="Vitest logo" width="24" height="24"> <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/githubactions/githubactions-original.svg" alt="GitHub Actions logo" width="24" height="24"><br>pytest, Vitest, GitHub Actions | Automated API and UI regression checks in CI. |
| Infrastructure | <img src="https://cdn.jsdelivr.net/npm/devicon@2.17.0/icons/docker/docker-original.svg" alt="Docker logo" width="24" height="24"><br>Docker, uv, GitHub Pages | Local PostgreSQL, locked Python installs, and configured static demo hosting. |

## Development Workflow

The human maintainer sets scope and authorizes commits. In the Herdr workflow, Claude Opus supervises while separate Codex CLI sessions handle implementation and independent review. One writer owns each change, with validation and re-review after corrections.

```mermaid
flowchart TD
    H["Human maintainer: scope + authorization"] --> S
    subgraph Herdr
        S["Claude Opus — Supervisor: plan + coordinate"] --> I["Codex CLI — Implementer: single writer"]
        I --> V["Claude Opus — Supervisor: validate"]
        V -->|Fail| I
        V -->|Pass| R["Codex CLI — Independent Reviewer"]
        R -->|Findings| I
        R -->|Pass| F["Claude Opus — Supervisor: final gate + roadmap"]
        F -->|Fail| I
    end
    F -->|Pass| A{"Maintainer authorizes commit?"}
    H --> A
    A -->|Yes| C["Atomic milestone commit"]
```

Herdr, Claude Opus, and Codex are development tools, not runtime dependencies. See the [Agent Instructions](AGENTS.md), [Milestone Development Skill](.agents/skills/milestone-development/SKILL.md), and [Role Definitions](.codex/agents/).

## Documentation

- **Product and Setup:** [Product Specification](docs/product.md) · [Local Development](docs/local-development.md) · [Demo and Deployment](docs/demo.md)
- **Document Pipeline:** [Document API](docs/document-api.md) · [PDF Parsing](docs/pdf-parsing.md) · [Evidence Verification](docs/evidence-verification.md)
- **State and Evaluation:** [Domain Models](docs/domain-models.md) · [Persistence](docs/persistence.md) · [Database Infrastructure](docs/database.md) · [Evaluation](docs/evaluation.md)
- **Project Process:** [Roadmap](ROADMAP.md) · [Agent Conventions](AGENTS.md)

## License

TenderDiff source code is [MIT licensed](LICENSE). Procurement documents and [Devicon technology icons](https://github.com/devicons/devicon/blob/master/LICENSE) retain their own rights. See [demo provenance](docs/demo.md#what-the-demo-contains) for unresolved redistribution concerns.
