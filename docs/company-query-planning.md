# Chapter query planning

The progressive chapter path creates a bounded, durable query plan just before
retrieval. The same plan is reused for native ranges and validated facts from
earlier chapters. It does not change the writer's evidence admission rules.

Program-owned inputs are project identity, target, research date and complete
chapter questions. The model proposes up to eight expansions, at most four per
question, with a verbatim requirement binding and expected evidence. Business
context contains only receipt-validated original passages, with source, body
hash and offset. The selected context snapshot is frozen; new reading facts do
not continuously regenerate plans. Its validity is checked against the current
original, not membership in a chapter's transient candidate list. Invalidated context, changed questions,
scope, model configuration or policy create a new plan. Explicit new gaps may
add at most four active expansions; repeat gaps reuse saved results.

The full original queries and tested shared lexical/heading auxiliaries always
run; model suggestions add recall instead of replacing this baseline. Company
names are removed from expansion scoring queries inside the already scoped
project index so repeated names do not drown out evidence terms. Up to sixteen original-query candidates
and 40 baseline-path candidates (overlaps deduplicated) are reserved in the
56-node display; the first half of the 36,000-character
reading budget is allocated to original-query hits before expansion hits.
Unused space is shared. The reading planner may still explicitly reject a
candidate on supplied locator/original evidence, with a recorded reason.
Unselected or budget-deferred ranges remain unread, not "absent".

The same protection reserves sixteen of 48 old-fact candidate slots for
original queries. Facts must still pass project/date/source/hash/native receipt
validation and the chapter purpose decision before becoming writing evidence.

Initial reading plans also have a stable source-directory key. A reading
receipt becoming available changes its reuse cost, not that initial plan's
identity; explicitly requested gap reconciliation remains a separate phase.
Invalid node-ID repair sees only the displayed candidate directory, and a
budget/pause interruption before completion does not consume its retry slot.
If the bounded repair still returns unknown IDs, they remain unresolved and
are discarded exactly; valid model suggestions and program-selected candidates
continue. No approximate ID matching or invented original ranges are allowed.

Malformed suggestions or a bounded provider failure save a visible fallback
and continue with original queries; budget exhaustion, pause and unexpected
programming errors propagate. The existing journal retains paid responses and
accounts for every attempt. Planning does not call a separate untracked SDK.

The real-source test also exposed a native-reader request above the dispatch
limit. Uncached native batches now check their assembled UTF-8 prompt before
sending and split by whole windows when above 54 KB. Every window and its
context is retained, child requests count toward the same per-pass reading
limit, child receipts are saved immediately, and unchanged
successful parent batches keep their original cache identity.

Coverage batches now retain old membership only when the complete current
prompt matches a successful receipt. Stale partial groups are repacked by source
and shared native context, without deleting proofs or invalidating exact cached
groups. A real-source offline checkpoint contained 221 proofs in 137 groups:
78 exact cached groups stay unchanged; pending groups fall from 59 to 31 and
their packed evidence bytes from 2,033,033 to 1,128,278. These are request-size
measurements, not a paid token or writing-quality result.

Source-level verdicts must be singular. Conflicting or duplicate model verdicts
receive one bounded clarification; an unchanged malformed clarification remains
explicitly pending instead of repeatedly requesting the same answer. Disjoint
split-child verdicts are aggregated in code only after child validation; a later
irrelevant child cannot erase another child's supported facts. Failed children
cannot contribute facts through a successful sibling's source verdict.

`COMPANY_CHAPTER_QUERY_PLANNING_ENABLED=false` is the rollback switch to the
previous deterministic expansion path. The production default is enabled in
this isolated branch; no deployment has occurred.

Design references, inspected 2026-11-19:

- [LlamaIndex LLMQuestionGenerator](https://github.com/run-llama/llama_index/blob/main/llama-index-core/llama_index/core/question_gen/llm_generators.py): separate structured subquestion generation.
- [LlamaIndex QueryFusionRetriever](https://github.com/run-llama/llama_index/blob/main/llama-index-core/llama_index/core/retrievers/fusion_retriever.py): keep the original query and bound additional queries.

This is an adaptation of these design patterns, not a copied upstream class or
an installed LlamaIndex dependency. Existing project-scoped BM25/optional
vector retrieval and per-query RRF are retained. No neural reranker was added.

Limits: structural validation cannot prove a suggestion is semantically right,
nor prove every requirement was decomposed. Original-query reservations limit
the damage; they do not guarantee recall or report quality. Cross-industry unit
fixtures validate the contract, not real-company writing accuracy. Real-source
visibility, actual adoption and generated prose must be reported separately.
