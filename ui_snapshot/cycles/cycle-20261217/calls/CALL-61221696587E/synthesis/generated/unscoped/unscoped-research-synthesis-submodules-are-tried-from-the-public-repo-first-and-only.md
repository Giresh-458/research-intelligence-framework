# Synthesis: Unscoped Research Synthesis: Submodules are tried from the public repo first and only...

## Problem
Submodules are tried from the public repo first and only the ones that fail are fetched from internal (over SSH), with their push URL set to internal-soroban-env so unreleased commits can't be pushed public by accident.

## Source Inputs
- /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261217/intermediate/opensource/unscoped/stellar-stellar-core-7e88a004e4822f08-bf6c620ba2b6fb37.md
- /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261217/intermediate/opensource/unscoped/stellar-stellar-protocol-ca50976cb97c0745-714823946dc916a1.md
- /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261217/intermediate/practitioner/unscoped/stellar-core-issues-consensus-throughput-ledger-and-developer-problems-7e88a004e4822f08-11611280ac03ca62.md

## Funding Call IDs
CALL-61221696587E


## Evidence Inputs
- OpenSource | Unknown | evidence_snippet: Description: Reference implementation for the peer-to-peer agent that manages the Stellar network.
- OpenSource | Unknown | evidence_snippet: README: Creating equitable access to the global financial system Stellar Core Stellar-core is a replicated state machine that maintains a local copy of a cryptographic ledger and processes transactions against it, in consensus with a set of peers. It implements the Stellar Consensus Protocol, a _federated_ consensus...
- OpenSource | Unknown | evidence_snippet: - Fix loadgen skipping account cleanup when a step crosses a second (#5521) | https://github.com/stellar/stellar-core/commit/56c259d231cfbde10e1101f0303ca1be3bb27007
- OpenSource | Unknown | evidence_snippet: - Fix loadgen skipping account cleanup when a step crosses a second | https://github.com/stellar/stellar-core/commit/9f444af5897f700e5726625d61f11ebb632e2df3
- OpenSource | Unknown | evidence_snippet: Description: Developer discussion about possible changes to the protocol.
- OpenSource | Unknown | evidence_snippet: README: Creating equitable access to the global financial system Stellar Protocol This repository is home to **Core Advancement Proposals** (CAPs) and **Stellar Ecosystem Proposals** (SEPs). Similar to BIPs and EIPs, CAPs and SEPs are the proposals of standards to improve the Stellar protocol and related client APIs...
- OpenSource | Unknown | evidence_snippet: security_problem:
- OpenSource | Unknown | evidence_snippet: - SEP-50: v0.2.0, extensions for soulbound tokens, dynamic traits and a collection registry (#2042) | https://github.com/stellar/stellar-protocol/commit/347763fe47c4a23d0904ba502b2faa3ee64d70f9
- Practitioner | Unknown | evidence_snippet: However, when two **adjacent** commit counters (`1` and `2`, with no gap between them) are each supported by different v-blocking sets, `stellar-core`'s whole-interval requirement prevents them from fusing into `[1, 2]`, and `setAcceptC Author: gcf3711 | Date: 2026-11-24T08:33:38Z | Title: SCP: EXTERNALIZE sender us...
- Practitioner | Unknown | evidence_snippet: # Checklist - [ ] Reviewed the [contributing](https://github.com/stellar/stellar-core/blob/master/CONTRIBUTING.md#opening-a-pull-request) document - [ ] Rebased on top of master (no merge commits) - [ ] Ran `clang-format` v8.0.0 (via `make format` or th Author: kanwalpreetd | Date: 2026-10-05T16:25:19Z | Title: Add...
- Practitioner | Unknown | evidence_snippet: Stellar Core Issues — consensus, throughput, ledger and developer problems Structured GitHub practitioner source: stellar/stellar-core Author: DangTuanVK | Date: 2026-12-17T05:35:46Z | Title: `manualclose` aborts on `releaseAssert(t >= mVirtualNow)` with `RUN_STANDALONE=true` + `MANUAL_CLOSE=true` (virtual "now" is...
- Practitioner | Unknown | evidence_snippet: ``` scripts/TestCoverage.py --test-list profraw.csv --branch-threshold 90 --function-threshold 95 --line-threshold 65 --exclude-regex '/lib/' --exclude-regex 'test' --exclude-regex 'Backtrace' --update-tests-tags no + llvm-cov-20 export -format=lcov --instr-profile=/tmp/stellar-core-testcov-w7nd0gm1/full.profdata --...

## Layer or Layers
OpenSource, Practitioner

## Synthesis Scope
cross-layer

## Research Area
Unscoped

## Why Important
This synthesis draws on 3 clustered signal(s) from 2 independent source(s) across 2 layer(s). Several independent sources are involved, which is stronger than a single artifact; it is not by itself evidence that they describe the same problem.

## Existing Solutions
Observed solution/activity signals include practitioner pain point, with activity associated with Unknown. These observations show that work or attention exists; they do not by themselves prove that an approach is complete or effective.

## Gap
No defensible unresolved research gap can be established from the current evidence alone. Further corroboration and existing-solution review are required before promoting this cluster as a research gap.

## Idea
No research idea is proposed from this cluster yet: the evidence does not establish a research gap. Review the cited sources first.

## Feasibility
Unassessed

## Confidence
Low

## Tags
#Synthesis #Intelligence #Unscoped #layer-opensource #layer-practitioner #interoperability #scalability

## Priority Readiness
- ready_for_high_priority: False
- rationale: Cross-layer syntheses require corroboration from multiple layers and multiple evidence excerpts. Synthesis marked as insufficient evidence or lacking gap support.
- layer_count: 2
- source_count: 2
- evidence_input_count: 12

## Provenance
- synthesized_at: 2026-12-17T08:55:12.693305+00:00
- synthesis_method: heuristic_agent
- artifact_version: v1

## Evidence Assessment
- independent sources: 2
- independent layers: 2
- research evidence layers: 2
- independence ratio: 0.667
- contradiction status: no_explicit_tension_detected

## Claim Ledger
- Members state a source-grounded problem (not necessarily the same problem). | support=1 | confidence=Low
- The evidence has cross-layer support. | support=2 | confidence=Medium
- There are unresolved-limitation signals in the collected evidence. | support=1 | confidence=Low
- input_files:
  - /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261217/intermediate/opensource/unscoped/stellar-stellar-core-7e88a004e4822f08-bf6c620ba2b6fb37.md
  - /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261217/intermediate/opensource/unscoped/stellar-stellar-protocol-ca50976cb97c0745-714823946dc916a1.md
  - /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261217/intermediate/practitioner/unscoped/stellar-core-issues-consensus-throughput-ledger-and-developer-problems-7e88a004e4822f08-11611280ac03ca62.md
- source_urls:
  - https://github.com/stellar/stellar-core
  - https://github.com/stellar/stellar-protocol
- notes: Cross-cluster synthesis over 1 source clusters.
