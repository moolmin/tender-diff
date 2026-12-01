# Procurement value normalization

`ProcurementExtractionService.extract()` returns the contract-validated raw `output` and a separate `normalization` result. The latter contains the source document ID and digest, the rule version (`procurement-values-v1`), and every original candidate or proposal. It makes no model call and does not write to the database. Results are deterministic for the same output and source identity.

Normalization is deliberately limited to complete, standalone values:

| Type | Supported representation | Preserved context |
| --- | --- | --- |
| Date and timestamp | ISO date or ISO timestamp with optional `Z` or numeric offset | Timestamp offset as stated; no zone is added when absent |
| Money | `USD`, `CAD`, `EUR`, `GBP`, or `AUD` followed by a number and optional `thousand`, `million`, or `billion` scale | ISO currency code, exact decimal amount |
| Quantity | Number followed by `unit`, `item`, `project`, `person`, `people`, or `staff` | Unit and exact decimal amount; `person`, `persons`, and `people` compare as `person` |
| Percentage | Number followed by `%` or `percent`, from 0 to 100 | Exact decimal percentage |
| Score | Number followed by `point(s)`, or `score/total` with optional `points` | Point unit or explicit denominator |
| Duration | Number followed by `minute`, `hour`, `day`, `week`, `month`, or `year` | Stated unit; calendar units are not converted |

Numbers accept standard comma grouping and decimal fractions. `at least`, `minimum of`, `no less than`, and `>=` retain a minimum operator; `at most`, `maximum of`, `no more than`, and `<=` retain a maximum operator. Without one, the operator is equality. Scale words convert exact decimal amounts, so `USD 5 million` and `USD 5,000,000` compare equally. Currency, operator, unit, score denominator, and stated timestamp zone remain part of the comparable value.

Each value has a status. `normalized` carries a typed comparable value. `absent` represents an explicitly absent candidate or the complete phrases `not required`, `none`, and `no requirement`; it never becomes zero. `unresolved` represents an unstated value, an uncertain candidate status, or the complete phrases `unspecified`, `not specified`, and `unknown`. `ambiguous` covers bare numbers and financial amounts without currency. `invalid` covers recognized malformed dates, monetary amounts, percentages, and scores. `unsupported` covers other text, including conditions surrounding numbers. Every non-normalized result carries a reason, and the original text, status, category, evidence clues, and source identity stay available.

Amendment previous and proposed values are normalized separately. Target descriptions, references, intent, evidence, and unresolved content stay on the original proposal. A missing previous value remains unresolved. Equivalent normalized values do not establish that a proposed amendment has no impact.

These representations aid comparison only. Candidate evidence is still unverified; normalization does not prove that a claim matches its source or is semantically correct. It does not establish stable requirement identity, resolve amendment targets, reconcile amendment history, or create accepted procurement facts. Textual requirements are not equated through aliases or paraphrases. The evaluation harness has its own matching rules and remains independent.
