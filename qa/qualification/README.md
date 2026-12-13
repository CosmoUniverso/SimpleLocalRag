# QA Infrastructure V3.1 — v0.9.2-dev / RAG-007 frozen

**ANA-0008 residual corrections, exclusively infrastructure. No QA-0001 execution, no model inference, no changes to engine, retrieval, generation, validator, public corpus or gold.** This harness is now versioned under `qa/qualification/` on the integrated branch. Source manifest adds QA files; prior product files remain byte-identical. Use new pins issued after the two original-history commits; FIX2 is retained as historical engine/runtime evidence, not as QA authorization. Native Analyst scorer source and QA archives are not included; V3 is the canonical external scorer, based on the published native rubric in REVISION_0006.md. Synthetic tests validate the documented contract, not actual holdout accuracy. The custodian must verify native equivalence and the projection on the private side before QA authorization. No per-ID QA outcomes go to development.

## 1. Public transport (unchanged)

48 docs, 64 questions with exactly id/question, original `corpus/`, `questions.json`, and 50 manifest entries. Public seal `62d0b1a760d695a6484943b3d99793c02ccd044cc78fa9ddd65f9ea3f060d8aa`; opaque gold seal `880c506396eb7a41e33f22a2a12948383294f4d7066f406df79795d053bcf0ed`. ANA-0006 independently verified the actual V2 round trip. V3 retains `transport.py` byte for byte. It does not open the gold archive. Verify again as custodian before authorization. The preflight does not run inference or load the engine.

```
python -m unittest -v test_infrastructure test_ana006
python transport.py --archive ORIGINAL_QA_RUNNER.zip --out NEW_STAGING
python qualification.py prepare --bundle NEW_STAGING --public-archive ORIGINAL_QA_RUNNER.zip --out NEW_PREFLIGHT
```

## 2. Preregistered protocol (unchanged sample, arms and budgets)

`protocol.json` V3 clarifies the difference between confirmed absent context and an ambiguous observation; it also records the exact native rubric. Before opening results confirm Stable = `release_rc_0287`, Legacy = `legacy` on the shared managed backend (not historical executable), candidate = `rag_quality_007`. E5 CPU; same model, runtime, device, budget; independent databases per profile. Original question order, seeded arm order 6000294. No automatic retry; max one LLM call per answer, zero for early abstention. Index coverage is checked against the exact document inventory before starting the model. Do not tune on QA-0001.

- E2E primary: 64 x 3 = 192 rows, max 192 calls.
- Fixed diagnostic only: after blind adjudication and authorized plan, at most 16 x 3 = 48 rows; Stable exact context/hits and replay-only, max 32 new calls. If no eligible IDs stop. Never pool modes or treat arms as independent questions.
- Total max 240 rows / 224 new calls. Context selection: any rigorous final failure, successful Stable with nonempty reliably observed context and one search, other successful arm with a different observed context (including observed empty) or confirmed zero-call absence. Ambiguous null with raw/call is unknown, not divergence. Original order, cap 16. No gold context injection. Separate authorization binds plan, review hash, parent row/report hashes. Custodian verifies eligibility before granting fixed authorization; the runner does not have private labels.

Targets and independent paired metrics are in protocol.json. Runtime errors count as final failures. Report Wilson CI and exact McNemar descriptively; dossier clusters violate independent-case assumptions. No claim of 99% qualification from 16 cases. Raw semantic accuracy conditional on observed raw, regardless of final operational error; raw missing, zero call, unknown context, observed empty and confirmed zero-call absence reported separately. Gate acceptance of nonfunctional output counted. Literal coverage by source, exact page and passage is distinct from semantic support; contextual gold excerpts are not automatically necessary facts. Groups answerability and cluster are evaluator-only.

## 3. Authorization after ORIGINAL integration and Windows gate

Use the newly issued `FINAL_INTEGRATION_PINS.json` from the two-commit application kit, not `merge_report.json` from the archived simulation. Pins bind actual original Git history, frozen source, QA manifest and protocol. Require the exact clean worktree, explicit Windows gate approval, hash of original QA public archive and opaque gold seal. The receipt is authorization, not signature. Keep all QA data, results, approvals and private review evidence outside source; no QA during Windows gate. Future separate receipts for each stage contain: `authorized: true`, `windows_gate_passed: true`, `hardware_commit`, `merged_commit`, `merged_manifest_sha256`, `pins_sha256`, `dataset_sha256` (input.json), `public_archive_sha256`, `transport_sha256`, `gold_sha256`, `harness_manifest_sha256`, `protocol_sha256`, `stage`, `diagnostic_plan_sha256` (null E2E), `device` (`cpu` or `gpu`), `e5_files` (relative names and hashes). No automatic creation of approvals. GPU requires explicit coordination. Preserve logs on errors before output creation. Actual qualification NOT authorized by this kit.

```
# FUTURE ONLY, separately authorized:
python qualification.py run --stage e2e --source CLEAN_GIT_WORKTREE --bundle NEW_STAGING --public-archive ORIGINAL_QA_RUNNER.zip --receipt RECEIPT_E2E.json --pins FINAL_INTEGRATION_PINS.json --assets LOCAL_BONSAI --e5 LOCAL_MULTILINGUAL_E5_SMALL --device cpu --out NEW_E2E
# FUTURE fixed: add --stage fixed --parent-run NEW_E2E --plan DIAGNOSTIC_PLAN.json and separate receipt/output
```

`report.complete` means all scheduled rows and integrity checks finished; CLI exit 2 also on runtime errors. No auto retry. Preserve canonical rows, report, indexes, fixed_contexts and all logs.

## 4. Evaluator-side only: native rubric, private seals and V3 scoring

`export_ana.py --run NEW_E2E --out PUBLIC_TRACE` preserves `visible_context: null` if not observed, plus `context_observed` and `context_state`. `--native-view` additionally produces `native_list_view.jsonl` for older list-only parsers (null -> [], flag preserved); this is a derived compatibility view, NOT canonical and cannot be used to count unknown coverage as zero. V3 scorer consumes the original canonical run, not this derivative. Native fixed parser requires full 64 IDs: use V3 for fixed subset, never manufacture rows. The custodian can use native E2E scorer on artificial comparable fixtures to verify the documented formula; the old native code is not bundled here and native fixed interoperability is not claimed.

Custodian retains original private Gold ZIP; on a private machine verifies it against the original seal and lossless projection. Preserve complete native records including difficulty, answerability, cluster, expected, forbidden, page, source_sha256, evidence roles and original protocol/rubric; derive `group=difficulty`, `passage=quote` in required_evidence; retain original fields. Case map contains all original public IDs (also for fixed). Projection contains `input_sha256`, `original_gold_sha256`, `public_archive_sha256`, `cases` keyed by original ID. No rewriting corpus/gold. Original ZIP bytes are only hashed by V3; exact projection-to-original verification is the custodian's manual/native verification responsibility. V3 checks derived fields and available source hashes, binds the projection to the original seal, and rereads it at scoring. Freeze trusted projection SHA **outside** packet before creating it. Never send projection or gold to runner/engine/developer.

V3 reviews require seven native booleans: `correct`, `complete`, `supported`, `citations_correct`, `uncertainty_correct`, `strict_details`, `false_claim`. Functional = first five true AND not false_claim. Rigorous = functional AND strict_details. Additional diagnostic booleans: `appropriate_abstention`, `unwarranted_abstention`, `unsafe_acceptance`; require notes. Optional supplied functional/rigorous must equal derived results, otherwise reject. Runtime status independent. Two blind reviewers and adjudication before revealing the key: human process, not proven by a file hash. Only give reviewers blind.json; keep key/manifest/gold/coverage private. Each nonblank observed raw/final answer has exactly one review ID; absent or whitespace-only answers have none; runtime errors with observed raw still have a raw review. Use final adjudicated labels; do not score unadjudicated disagreements.

```
# Private evaluator only; all seals acquired independently by custodian
python review.py packet --bundle NEW_STAGING --run NEW_E2E --gold PROJECTION.json --gold-original ORIGINAL_GOLD.zip --projection-sha TRUSTED_PROJECTION_SHA --out PRIVATE_PACKET
# Store printed packet_manifest.json SHA outside packet before review. Freeze adjudicated review SHA before opening key.
python review.py score --bundle NEW_STAGING --run NEW_E2E --gold PROJECTION.json --gold-original ORIGINAL_GOLD.zip --projection-sha TRUSTED_PROJECTION_SHA --packet PRIVATE_PACKET --packet-sha TRUSTED_PACKET_SHA --review ADJUDICATED.json --review-sha TRUSTED_REVIEW_SHA --out PRIVATE_E2E_SCORES.json --plan-out DIAGNOSTIC_PLAN.json
# Fixed: both commands add --parent-run NEW_E2E --plan DIAGNOSTIC_PLAN.json, use actual fixed run and distinct outputs. Do not pass --plan-out for fixed.
```

The manifest binds original/projection seals, key/blind/coverage bytes, report/rows, public input, protocol, phase, planned IDs, parent and plan. Score verifies exact E2E inventory or authorized fixed subset, unique rows, counts, one-to-one review mapping and source answer/context/rubric equality; duplicate/missing/reassigned views rejected. Review order may change, not content. SHA-256 integrity is not authentication: trusted external seals must be stored outside the editable packet, not recomputed to bless changes. An independently verified projection and adjudication are required. Results/coverage and diagnostic exclusion reasons remain private; send developer aggregate results only. Plan IDs go to authorized runner only. Neither synthetic fixtures nor this harness are evidence of actual semantic performance.

## V3.1 changes (ANA-0008)

- A replay is valid only for the same arm/id and byte-identical nonblank raw, prompt text/hash, model, observed context/hash, successful original E2E call and matching authorized runtime/device/config/model/E5 pins. E2E logical and actual call counts must match. Fixed replay uses one logical call, zero actual calls; new fixed attempts use one of each. Stable cannot dispatch new calls. Explicit blocked dispatch reasons are checked against the parent. Backend dispatch attempts are counted even if the backend later fails; these traces are consistency evidence, not an independent hardware counter or signature.
- Preserve canonical raw strings exactly. Blank/whitespace views are missing, not review items or successes. A valid raw before finalization failure remains in the raw denominator. All planned final rows remain in the denominator. Blank generation/final fails closed in the runner. Raw after error and missing raw/final/blank counts are separate.
- Literal coverage is case-sensitive, whitespace-collapsed, exact page including None, exact relative source or a unique manifest-mapped basename (never a different qualified path). Unknown is not false. Coverage is not entailment. Independent custodian must recheck the original native scorer, including edge cases; no access to Gold Private by development.
- Packet and score revalidate canonical traces before sealing, bind parent row/report hashes and preserve external seal checks. The protocol is preregistered with unchanged comparators, selection cap, and 224 maximum calls. No QA-0001 run authorization.

Tests: `python -B -m unittest -v test_infrastructure test_ana006 test_ana008`. All fixtures are artificial.
