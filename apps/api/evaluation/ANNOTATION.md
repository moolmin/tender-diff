# Sequence annotation guidelines v1

- Assign each continuing requirement a stable `key`; use aliases only for legitimate names used by the documents. Keys and aliases are unique after NFKC, case folding, whitespace collapse, and surrounding punctuation removal within each state.
- Keep canonical values short and stable (ISO dates, currency amounts, or concise requirement text). Put legitimate equivalent forms in `value_aliases`; do not use aliases to conceal uncertainty.
- Every state value needs evidence with the source document ID, physical page, and an exact quote found in page text or table cells. A quote establishes location, not semantic correctness.
- Record one state after each ordered document. Add, update, and remove operations must explain every state difference. Omission alone is never a removal.
- Record conflicting, ambiguous, or unsupported amendment instructions as issues and keep affected values unchanged unless evidence resolves them. Reference only keys present before the issue document.
- Use `out_of_scope` for relevant facts the modeled state cannot represent; do not force them into a requirement.
- Mark synthetic fixtures `synthetic_by_construction`; never claim a human review. `human_reviewed` requires a real annotator role and review timestamp. Use `partial` when relevant information is intentionally incomplete.
- For `real_world` cases, set `provenance.artifact_storage_permitted` and `provenance.quote_redistribution_permitted` explicitly. Only JSON `true` grants the corresponding permission; missing flags, strings, and `false` deny it. The free-text `licence` documents the rights assessment but is never parsed by the application.
- Use `development` for cases that may inform method changes and `held_out` only for frozen evaluation. Never tune against held-out results.
