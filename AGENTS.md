# AGENTS.md

Guidance for coding agents working on TenderDiff.

## Project

TenderDiff is an evidence-first procurement change intelligence tool. It is intended to maintain the current tender state by processing original procurement documents and successive amendments, retaining evidence lineage and surfacing actionable changes.

The repository is currently a minimal foundation. Do not assume planned features are already implemented.

## Repository layout

- `apps/api/`: Python and FastAPI application and backend tests.
- `apps/web/`: React, TypeScript, and Vite application.
- `README.md`: current setup and validation instructions.

## Engineering principles

- Prefer simple, maintainable implementations and focused changes.
- Inspect the existing code and reuse established patterns before introducing abstractions or dependencies.
- Separate probabilistic model outputs from deterministic business rules and validation.
- Preserve original source references, evidence excerpts, and amendment history when implementing document processing.
- Apply amendments in an explicit, reproducible order; preserve unaffected requirements.
- Represent missing facts as unknown. Do not silently resolve ambiguous or conflicting evidence.
- Distinguish source verification from semantic correctness. A matching excerpt alone does not prove a claim is correct.
- Treat action items and impact assessments as derived outputs, not authoritative tender facts.
- Use PostgreSQL for persistence when the domain requires it; do not add a database dependency to the health-only foundation.
- Keep credentials and private data out of source control.
- Use English for repository documentation, code comments, and user-facing copy.

### Database work

- Before changing schemas, migrations, queries, indexes, transactions, connection management, or data access, consult `.agents/skills/supabase-postgres-best-practices/SKILL.md` when present. If it is unavailable, consult its upstream source and record that limitation; do not install it without authorization.
- Check authoritative PostgreSQL, SQLAlchemy, Alembic, Python, and Pydantic documentation that matches the versions in `apps/api/uv.lock`; do not upgrade dependencies just to follow newer examples.
- Keep domain models independent of persistence. Preserve evidence provenance, stable requirement identities, and historical state; represent unresolved facts explicitly.
- Keep transaction ownership explicit: the service or endpoint that owns a logical write also owns its transaction boundary.
- Validate PostgreSQL-specific behavior against real PostgreSQL, using an isolated test database.
- Explain non-obvious domain and database decisions with concise comments that state the reason.
- Avoid unnecessary infrastructure, abstractions, and premature optimization; base indexes and tuning on actual access patterns and measurements.

## Frontend direction

- Introduce Tailwind CSS v4 and shadcn/ui with semantic design tokens when establishing the design foundations.
- Aim for a precise, compact, lavender-accented workspace with neutral surfaces, clear hierarchy, and accessible interactions.
- Keep brand colors distinct from change types and verification states. Never rely on color alone for meaning.
- Introduce shared components only as needed. Do not add Storybook or a separate design system package.
- Keep design guidelines in DESIGN.md once the visual foundations are established.
- Follow [DESIGN.md](DESIGN.md) for the visual direction and frontend styling conventions.
- Keep frontend styles in `apps/web/src/styles/`: `index.css` imports Tailwind and the ordered token, theme, and base files. Keep CSS values canonical there; don't add duplicate variables or a Tailwind v3 config.
- Compose conditional classes with the existing `cn()` helper. Keep short class lists inline; for longer lists, group `cn()` arguments by responsibility (layout, sizing, surfaces, typography, interaction, motion, responsive, conditional, then consumer overrides). Preserve CVA variants and class conflict precedence.
- Use Tailwind CSS v4 CSS-first configuration and the official Vite plugin. Keep semantic values in stylesheet tokens and map them through `@theme inline`; don't add legacy config files or runtime-generated utility names.
- Use semantic z-index tokens from `tokens.css` for shared stacking layers. Avoid undocumented arbitrary z-index values; keep local stacking values only when they serve a component-specific purpose.
- Use TanStack Query for server state and the shared API client in `apps/web/src/lib/api/` for backend calls. Do not duplicate authoritative server state in a global client store, use optimistic updates for authoritative transitions, or retry mutations automatically.
- Use canonical Tailwind utility forms when equivalent (for example, `w-0.5` instead of `w-[2px]`). Keep short class lists inline and group longer `cn()` calls by responsibility.

## Development commands

Use the root Makefile for cross-app tasks:

- `make bootstrap`: initial dependency resolution and lockfile generation.
- `make install`: install from existing lockfiles.
- `make dev-api` and `make dev-web`: run the apps in separate terminals.
- `make check`: lint, formatting checks, type checking, tests, and web build.

Each app owns its dependencies and lockfile. Use npm in `apps/web` and uv in `apps/api`. Keep both lockfiles in version control; update them intentionally. Do not introduce workspace or build orchestration tooling without multiple packages or a concrete need.

Use `.local/` for private documents, credentials, and local experiment output. Keep shared agent instructions and reproducible fixtures in version control. Never expose secrets in browser-facing `VITE_` variables.

## Validation

- Add or update relevant tests alongside behavioral changes.
- Keep deterministic tests independent of external LLM APIs.
- Test frontend behavior with Vitest and Testing Library (`npm test` in `apps/web`); assert user-visible behavior rather than implementation details.
- Keep live model evaluations separate from routine checks.
- Run relevant checks and inspect the diff before handing off work.
- Report actual results, limitations, and checks that could not be run. Never invent metrics or test results.
- Update the README and these instructions when commands or repository conventions change.

## Git

- The initial commit message is `initialize project`. Use Conventional Commits for subsequent changes, with concise imperative descriptions.
- Keep commits atomic and meaningful; group related implementation and tests.
- Develop each roadmap phase on its own phase-based branch, then integrate the completed phase into `main` while preserving its meaningful individual commits.
- Use pull requests to review and integrate phase work when useful; they are optional for trivial changes. Describe the change and report only validation that was actually run, including its result.
- Use meaningful semantic version tags for releases.
- Workflow guidance and skills never grant commit authorization. Commit only with explicit authorization in the current task or applicable existing authorization; never add AI co-author trailers. Push, merge, tag, publish, branch changes outside the task, and destructive Git operations need separate authorization.

## Agent skills

Add repository-specific skills under `.agents/skills/<skill-name>/SKILL.md` only when a recurring workflow or stable implementation pattern warrants one. Prefer concise, task-specific instructions over duplicating this file. Use directory-local `AGENTS.md` files only when distinct rules are needed.

For frontend implementation, refactoring, or UI review, follow [the frontend development skill](.agents/skills/frontend-development/SKILL.md).

For phase planning and authorized milestone execution, follow [the milestone development skill](.agents/skills/milestone-development/SKILL.md), the relevant phase plan, and the project agents in `.codex/agents/`. The supervisor coordinates review, validation, roadmap updates, and explicitly authorized Git checkpoints; it may be an agent session or a human and may work standalone or delegate.

## Roadmap Maintenance

- Read `ROADMAP.md` before starting a new task.
- Use the roadmap to identify the current milestone and development priorities.
- Keep roadmap items synchronized with the actual implementation.
- Mark an item as complete only when its acceptance criteria have been met and relevant validation has passed.
- Update `ROADMAP.md` as part of the same commit as the corresponding implementation.
- Leave unrelated roadmap items unchanged.
- Update the roadmap when scope, requirements, or technical decisions change.
- Do not mark incomplete or unverified work as completed.
- Do not create separate commits solely for routine checklist updates.
