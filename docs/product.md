# TenderDiff Product Specification

## 1. Product overview

TenderDiff transforms an original procurement package and its sequential amendments into a traceable current tender state. It extracts structured procurement information, identifies changes, connects claims to source evidence, and derives items for human review and action. It is a continuing tender record, not a two-document diff, PDF chatbot, or document summarizer.

The repository includes a web tender workspace and trusted-local APIs for document ingestion, parsing, procurement extraction, evidence verification, amendment reconciliation, current-state reconstruction, change analysis, and evaluation run inspection. Extraction results remain unverified candidates until source evidence is independently matched and assessed and an explicit review decision is recorded. The planned public deployment is a read-only replay of recorded pipeline results, with scripted or AI-assisted rather than human-validated review decisions. This document also defines intended product behavior beyond capabilities currently validated in real-world use.

## 2. Problem statement

Procurement information is spread across original documents and later amendments. Readers must determine which requirements changed, which remain in force, and where each conclusion came from. A comparison or summary alone does not establish the current state or make uncertainty visible. TenderDiff aims to make that work traceable by preserving the source documents and amendment history while deriving a reviewable current state.

## 3. Target users

- **Tender owner or coordinator:** maintains the tender record and monitors updates.
- **Bid or proposal team member:** reviews current requirements, changes, and follow-up work.
- **Reviewer or subject matter expert:** checks interpretations against source passages and resolves uncertainty.

These are product assumptions, not validated customer research. The initial product is for people reviewing a tender; vendor-specific impact analysis is outside the MVP.

## 4. Jobs to be done

- When a tender is issued or amended, build and maintain one current, reviewable record from its document history.
- When a requirement may have changed, see the prior and current versions, the amendment responsible, and the supporting source evidence.
- When information is incomplete or contradictory, identify what needs human review instead of relying on an unstated resolution.
- When a change creates follow-up work, review derived action items alongside the evidence and change that produced them.

## 5. Value proposition

TenderDiff is intended to reduce manual cross-document tracking by combining a reconstructed current state with explicit change history, evidence lineage, and visible uncertainty. Every derived change or action item should be reviewable in context. No extraction accuracy or user outcome is claimed before evaluation.

## 6. Core product capabilities

- Extract structured procurement information from original documents and amendments.
- Reconcile amendments in an explicit sequence and preserve unaffected requirements.
- Reconstruct the current tender state and detect semantic changes.
- Retain source references and evidence lineage for extracted facts and changes.
- Apply deterministic checks to extracted evidence, separately from semantic interpretation.
- Surface missing, ambiguous, conflicting, and unverified information for human review.
- Present evidence-backed change analysis and derived action items.
- Evaluate extraction input strategies and the complete pipeline against annotated examples and a competitive LLM-only baseline.

## 7. End-to-end user flows

### Create and review a tender

1. Create a tender record with identifying details.
2. Import the original procurement documents.
3. Extract structured information with references to source locations.
4. Review verification status and resolve or acknowledge items requiring human judgment.
5. Inspect the reconstructed current tender state and its requirements.
6. Review detected changes and open any source evidence in a contextual inspector.
7. Review derived action items and their links to changes and evidence.

### Add amendments incrementally

1. Import a new amendment into an existing tender and record its order and source.
2. Extract its structured information and verify evidence.
3. Reconcile it against the prior current state, preserving unaffected requirements.
4. Refresh the current state, amendment timeline, changes, and derived action items.
5. Show conflicts, ambiguity, or unresolved information for human review; do not silently choose between competing claims.

## 8. Information architecture

- **Tenders** — list, create, and open tender workspaces. Each tender opens a persistent workspace whose tab and relevant selections are part of the URL.
  - **Overview** — tender identity, the authoritative state summary, qualified document and open review item counts, server-reported coverage, and a suggested next step, all derived from existing records. It shows no progress percentages or completion claims.
  - **Documents** — the original document and amendments in their recorded order, processing history, unverified extraction candidates, and native source PDF access.
  - **Review** — verification outcomes, original-document review decisions, conflicts, unresolved issues, one-time baseline establishment, and amendment reconciliation.
  - **Current state** — authoritative current requirements with evidence access.
  - **Changes** — the revision timeline and applied changes with prior and resulting values; proposed changes remain visibly distinct.
  - **Analysis** — findings for an explicit snapshot range, evidence-backed summaries, and derived action items, labelled as derived outputs.
- **Evaluations** — an inspection workspace for recorded Extraction Strategy and End-to-End Comparison runs, separate from routine tender review. The evaluation CLI creates runs; human-annotated real-world comparison remains incomplete.

There is no cross-tender overview until an aggregate contract exists; the Tenders list is the global entry point. Source evidence opens in a contextual inspector from a requirement, change, finding, action item, or review item, and retains the user's place in the workspace. Do not add a separate evidence destination. The approved Phase 8 architecture is in [the Phase 8 plan](plans/phase-8.md).

## 9. MVP scope

The MVP supports a human-reviewed, document-based tender record: create a tender, import original documents and sequential amendments, extract and reconcile structured requirements, inspect current state and changes, access evidence, review uncertainty, and see evidence-linked action items. Processing must support later amendments without rebuilding the tender manually. Evaluation against an LLM-only baseline is part of product validation, not a user-facing production claim.

Document formats, file size limits, extraction provider, and evaluation dataset size remain subject to implementation and validation. The current service uses native PDF as a provisional default based on architectural simplicity and limited synthetic comparison; real-world comparative validation remains incomplete. Model-generated claims and evidence references remain candidates until verified. The MVP does not assume unattended approval or automatic resolution of uncertain facts.

## 10. Functional requirements

1. A user can create and reopen a tender record.
2. A user can import an original document package and later amendments; each source and its amendment order remain identifiable.
3. Extracted information is structured as procurement facts and retains a reference to the source and relevant passage or location when available.
4. The system distinguishes source-backed facts, model-generated interpretations, verification results, and human review status.
5. Amendments are applied in an explicit, reproducible order. Unaffected requirements remain in the current state.
6. Each detected change links the prior state, resulting state, responsible amendment, and supporting evidence when available.
7. Missing, ambiguous, conflicting, or unverified information is represented explicitly and routed for review rather than silently resolved.
8. A user can inspect source evidence contextually without losing the current requirement or change view.
9. Action items are derived outputs, linked to the change and evidence that motivated them, and are not presented as authoritative tender facts.
10. Adding an amendment updates the reconstructed state and derived change view while preserving prior sources and history.
11. Evaluation can compare native PDF with parsed-document extraction and the complete system with an LLM-only baseline using reproducible, human-annotated examples and report limitations.

## 11. Success criteria

- A reviewer can follow each current requirement back through its amendment history to available source evidence.
- Applying an amendment in sequence produces an explainable current state while retaining unchanged requirements.
- Uncertainty and conflicts remain visible until reviewed; the product does not silently assert a resolution.
- A reviewer can inspect a change and its evidence, then understand why any linked action item was derived.
- Evaluation results compare extraction and reconciliation with an LLM-only baseline and disclose dataset and method limitations before any accuracy claim is made.

These are acceptance criteria for product and evaluation work, not claims that the current foundation meets them.

## 12. Non-goals and future considerations

**MVP non-goals:** vendor-specific impact analysis; unattended legal or compliance decisions; automatic submission of bids; a general-purpose PDF chatbot or summarizer; broad procurement analytics; automated amendment monitoring; and claims of accuracy or business outcomes without evaluation.

**Future considerations:** vendor-specific impact analysis, extended document formats, automated amendment monitoring, expanded evaluation datasets, and dark mode. These should be prioritized only when MVP use and evaluation provide supporting evidence.

## Assumptions and open questions

- The initial workflow is organized around one tender with one original package and an ordered series of amendments.
- Human review is required wherever evidence or interpretation is uncertain; exact review roles and permissions are not defined yet.
- Supported procurement jurisdictions, languages, document formats, and source-location precision need definition before implementation.
- Retention, access control, and deployment requirements need definition before storing real procurement documents.
- Evaluation dataset composition and acceptance thresholds need definition before reporting performance.
