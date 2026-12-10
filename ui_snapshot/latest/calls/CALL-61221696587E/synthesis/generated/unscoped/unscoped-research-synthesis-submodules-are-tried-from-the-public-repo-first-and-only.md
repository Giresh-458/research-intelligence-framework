# Synthesis: Unscoped Research Synthesis: Submodules are tried from the public repo first and only...

## Problem
Submodules are tried from the public repo first and only the ones that fail are fetched from internal (over SSH), with their push URL set to internal-soroban-env so unreleased commits can't be pushed public by accident.

## Source Inputs
- /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261210/intermediate/opensource/unscoped/stellar-stellar-core-7e88a004e4822f08-7b7a194ffa0841e5.md
- /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261210/intermediate/opensource/unscoped/stellar-stellar-protocol-ca50976cb97c0745-f2312d66f383b6d0.md
- /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261210/intermediate/practitioner/unscoped/stellar-core-issues-consensus-throughput-ledger-and-developer-problems-7e88a004e4822f08-c395a3af843ed5dc.md

## Funding Call IDs
CALL-61221696587E


## Evidence Inputs
- OpenSource | Unknown | evidence_snippet: Description: Reference implementation for the peer-to-peer agent that manages the Stellar network.
- OpenSource | Unknown | evidence_snippet: README: Creating equitable access to the global financial system Stellar Core Stellar-core is a replicated state machine that maintains a local copy of a cryptographic ledger and processes transactions against it, in consensus with a set of peers. It implements the Stellar Consensus Protocol, a _federated_ consensus...
- OpenSource | Unknown | evidence_snippet: - Fix loadgen skipping account cleanup when a step crosses a second (#5521) | https://github.com/stellar/stellar-core/commit/56c259d231cfbde10e1101f0303ca1be3bb27007
- OpenSource | Unknown | evidence_snippet: - Sync testnet_settings_upgrade.json with testnet (protocol 30) (#5513) | https://github.com/stellar/stellar-core/commit/35bd0f9f66d3a1e5fe04ef34b32fc6ba81340692
- OpenSource | Unknown | evidence_snippet: Description: Developer discussion about possible changes to the protocol.
- OpenSource | Unknown | evidence_snippet: README: Creating equitable access to the global financial system Stellar Protocol This repository is home to **Core Advancement Proposals** (CAPs) and **Stellar Ecosystem Proposals** (SEPs). Similar to BIPs and EIPs, CAPs and SEPs are the proposals of standards to improve the Stellar protocol and related client APIs...
- OpenSource | Unknown | evidence_snippet: - SEP-89: Clarify external authorization requirements for host functions (#2063) | https://github.com/stellar/stellar-protocol/commit/ced008c3727005ca4a775f430fe6fe346c30f58f
- OpenSource | Unknown | evidence_snippet: - SEP-50: v0.2.0, extensions for soulbound tokens, dynamic traits and a collection registry | https://github.com/stellar/stellar-protocol/pull/2042
- Practitioner | Unknown | evidence_snippet: However, when two **adjacent** commit counters (`1` and `2`, with no gap between them) are each supported by different v-blocking sets, `stellar-core`'s whole-interval requirement prevents them from fusing into `[1, 2]`, and `setAcceptC Author: gcf3711 | Date: 2026-11-24T08:33:38Z | Title: SCP: EXTERNALIZE sender us...
- Practitioner | Unknown | evidence_snippet: # Checklist - [ ] Reviewed the [contributing](https://github.com/stellar/stellar-core/blob/master/CONTRIBUTING.md#opening-a-pull-request) document - [ ] Rebased on top of master (no merge commits) - [ ] Ran `clang-format` v8.0.0 (via `make format` or th Author: kanwalpreetd | Date: 2026-10-05T16:25:19Z | Title: Add...
- Practitioner | Unknown | evidence_snippet: Author: sisuresh | Date: 2026-12-04T20:53:14Z | Title: Run the RPC integration workflow from protocol-next | Labels: | URL: https://github.com/stellar/stellar-core/pull/5522 | Body: The RPC integration tests ran stellar-rpc's protocol-next code with a workflow pinned to a June commit, and the two had drifted: the da...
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
#Synthesis #Intelligence #Unscoped #layer-opensource #layer-practitioner #depin #interoperability #scalability

## Priority Readiness
- ready_for_high_priority: False
- rationale: Cross-layer syntheses require corroboration from multiple layers and multiple evidence excerpts. Synthesis marked as insufficient evidence or lacking gap support.
- layer_count: 2
- source_count: 2
- evidence_input_count: 12

## Provenance
- synthesized_at: 2026-12-10T17:21:09.242327+00:00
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
  - /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261210/intermediate/opensource/unscoped/stellar-stellar-core-7e88a004e4822f08-7b7a194ffa0841e5.md
  - /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261210/intermediate/opensource/unscoped/stellar-stellar-protocol-ca50976cb97c0745-f2312d66f383b6d0.md
  - /home/runner/work/research-intelligence-framework/research-intelligence-framework/outputs/pipeline_run/cycle-20261210/intermediate/practitioner/unscoped/stellar-core-issues-consensus-throughput-ledger-and-developer-problems-7e88a004e4822f08-c395a3af843ed5dc.md
- source_urls:
  - https://github.com/stellar/stellar-core
  - https://github.com/stellar/stellar-protocol
- notes: Cross-cluster synthesis over 1 source clusters.
