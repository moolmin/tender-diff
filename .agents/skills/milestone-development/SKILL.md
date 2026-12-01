---
name: milestone-development
description: Execute repository milestones as scoped, reviewed, validated checkpoints.
---

# Milestone Development

Use this workflow for one roadmap milestone at a time. The milestone specification and repository instructions are authoritative; this skill defines the execution discipline, not product behavior.

## Inspect

Read `AGENTS.md`, applicable local skills, `ROADMAP.md`, the relevant implementation plan, touched code and tests, and prior milestone reports or commits. Confirm branch and working-tree state. Identify the next eligible incomplete milestone and verify its prerequisites against the repository. Do not repeat completed work.

## Plan

Before editing, record the objective and rationale; current architecture and reusable components; scope; technical decisions and alternatives; domain invariants and trust boundaries; expected files and dependency changes; required tests; completion criteria; and a proposed Conventional Commit subject. Use the milestone specification as the implementation guide. Resolve routine choices from established requirements without stopping for confirmation.

## Implement

Change only the current milestone. Preserve existing layers and conventions. Add regression tests with behavioral changes. Avoid unrelated refactoring, premature abstractions, and dependencies without demonstrated need. Do not use live LLM requests or external procurement documents unless explicitly authorized.

## Review

Review the actual diff against the specification and existing behavior. When available, ask a separate read-only reviewer with independent context to report concrete findings with file references and explanations. Check correctness, regressions, edge cases, domain invariants, trust boundaries, data integrity, maintainability, and missing coverage. Passing tests alone is not proof of correctness.

## Repair

Fix actionable findings with focused changes, then repeat review and validation if behavior materially changed. Never suppress failures, weaken assertions, remove regression coverage, or change acceptance criteria to obtain a pass.

## Validate

Run focused tests and established repository checks. For persistence or schema changes, run PostgreSQL integration tests and migration checks against an isolated test database. For user-facing behavior, validate in a browser. Report results as run, and name skipped or unavailable checks.

## Finalize

Only after validation, update the corresponding roadmap item. Report implemented behavior, important decisions, review findings and repairs, actual validation, limitations, suggested commit message, and next eligible milestone.

## Checkpoint and continue

Follow only the Git actions explicitly authorized by the user. Never infer authorization to commit, push, merge, or change branches. Continue only when the milestone completion criteria and its checkpoint requirements are satisfied. Treat separately authorized subphases as distinct scopes; require an architectural checkpoint before proceeding to a dependent subphase.

## Stop conditions

Stop and report if a material architectural decision cannot be resolved from product requirements; contracts or invariants conflict with the plan; mandatory validation cannot run; a significant finding remains unresolved; required permissions, data, or infrastructure are unavailable; progress requires weakening a trust boundary or expanding scope; repeated repairs make no meaningful progress; or the authorized scope is complete. Do not stop for routine implementation decisions already covered by the specification.
