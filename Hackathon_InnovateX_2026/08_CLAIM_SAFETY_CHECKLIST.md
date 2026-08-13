# CipherMesh Claim Safety Checklist

Complete this checklist immediately before every Devpost, deck, video or live-demo release.

## Evidence and numbers

- [ ] Every number has a repository path, machine-readable output or approved external source.
- [ ] The 48-case benchmark is described as synthetic, offline and architecture-focused.
- [ ] Development and heldout results are not merged without saying so.
- [ ] Recorded benchmark safety results are not presented as a production security guarantee.
- [ ] Estimated tokens are not described as provider-reported usage or cost.
- [ ] Local simulated latency is not presented as production latency.
- [ ] Test counts and pass rates are current for the exact commit being submitted.
- [ ] Old reports that conflict with later EZKL evidence are not quoted without dates and context.
- [ ] No BUY/SELL fixture result is described as prediction accuracy or trading performance.
- [ ] No fee, slippage, market-impact or profitability estimate appears without real evidence.

## Implementation status

- [ ] Every use of “implemented” maps to current code and an executable or inspected path.
- [ ] Every use of “tested” names the test or machine output and its environment.
- [ ] Every incomplete feature uses “planned,” “proposed,” “target” or “future work.”
- [x] The two-party same-batch demo ran reproducibly end to end on 11 August 2026 and was reverified twice on 13 August 2026 using Fixture Proof, Mock Router and simulated funds.
- [x] Browser verification is described specifically as project-owner manual acceptance: 22/22 checks passed on 13 August 2026.
- [ ] Docker/container runtime is not described as verified unless a clean run is recorded.
- [ ] SQLite is described as a single-host MVP store.
- [ ] Operator authentication is not called complete OAuth or RBAC.
- [ ] No legacy live-router adapter is presented as part of the active safe runtime.

## InnovateX P0 evidence gate (reverified 13 August 2026)

- [x] BUY 100 and SELL 80 use different principals and different required approvers.
- [x] Backend-authoritative Decimal output is match 80 and residual BUY 20.
- [x] Only the residual creates a Mock Router ExecutionJob.
- [x] Wrong actor, rejected, expired and tampered approvals fail closed in tests.
- [x] Duplicate/concurrent settlement does not duplicate receipts or audit events.
- [x] Privacy UI says matching is not private.
- [x] Privacy UI distinguishes Fixture Proof from real EZKL.
- [x] Poseidon v2 is labelled application-layer and not circuit-bound.
- [ ] Do not describe P0 as on-chain settlement, real-money trading, complete RBAC,
  production-ready infrastructure or private ZK matching.

## Proof and privacy

- [ ] Fixture Proof, Mock Proof and real EZKL are visually and verbally distinct.
- [ ] Fixture/Mock output is never called a real zero-knowledge proof.
- [ ] The real-EZKL claim includes the pinned environment qualification.
- [ ] Current circuit inputs and outputs are explicitly described as public.
- [ ] Poseidon v2 is described as an application-layer Witness commitment.
- [ ] No text claims that Poseidon is constrained inside the current circuit.
- [ ] No text claims that ZK proves Research, LLM, Risk, approval or Agent correctness.
- [ ] Artifact SHA-256 digests are called integrity checks, not digital signatures.
- [ ] “Privacy-aware” or “minimal disclosure” is preferred to an unqualified “privacy-preserving.”
- [ ] No claim implies that all strategies, positions or prices are cryptographically hidden.

## Financial lifecycle accuracy

- [ ] Intent generation is distinct from authorization.
- [ ] Risk validation is distinct from human approval.
- [ ] Matching is distinct from execution.
- [ ] Netting is described as reducing compatible gross quantities to residual exposure.
- [ ] Pricing is identified as a prototype batch-auction rule, not guaranteed best execution.
- [ ] Simulated execution is labelled Mock Router / simulated funds.
- [ ] Prototype settlement records are not called on-chain asset delivery.
- [ ] Reconciliation and audit claims refer to current traceable records only.
- [ ] ZK proof is not described as custody or asset control.
- [ ] A DEX and a regulated dark pool are not mischaracterized.

## Existing work disclosure

- [ ] Official hackathon dates are filled in.
- [ ] A pre-hackathon commit/tag is recorded.
- [ ] Completed hackathon commits are listed separately.
- [ ] The core pre-existing protocol/runtime/lifecycle/evaluation work is disclosed.
- [ ] New copy, diagrams and demo packaging are not misrepresented as a new core system.
- [ ] Planned work is updated to completed only after evidence exists.
- [ ] The oral answer, Devpost disclosure and deck one-liner are consistent.

## Team and external information

- [ ] Team type is accurate.
- [ ] Every member's name, role and affiliation is confirmed by that member.
- [ ] Primary contact email is correct and monitored.
- [ ] Student-status documents are prepared separately by the owner.
- [ ] Sponsor tools are listed only when actually used.
- [ ] Sponsor names, logos and trademarks follow the event's permitted use.
- [ ] GitHub, demo, deck and video links are accessible to judges.
- [ ] Third-party data, code, models and media are properly licensed and attributed.
- [ ] No confidential client, employer or partner information is included.

## Security and media hygiene

- [ ] Screenshots contain no API keys, tokens, cookies or environment values.
- [ ] Screenshots contain no local usernames or absolute private paths.
- [ ] No private key, mnemonic, wallet material, PK/SRS or database is uploaded.
- [ ] No Witness plaintext or proof body is exposed in public traces.
- [ ] No private Risk rules or unrestricted source documents are exposed.
- [ ] No Chain-of-Thought or hidden reasoning is included.
- [ ] Task IDs and fixture data are safe to publish.
- [ ] Demo cleanup affects only its isolated run directory.
- [ ] No existing Demo database is deleted for presentation convenience.

## Language consistency

- [ ] Project name is always “CipherMesh.”
- [ ] Primary positioning is always “privacy-aware, human-governed coordination and netting infrastructure for autonomous financial agents.”
- [ ] Tagline is consistent across Devpost, deck and video.
- [ ] The approved tagline is “Coordinate financial agents without exposing everything they know.”
- [ ] The project is called a research/engineering prototype or single-host MVP.
- [ ] “Mock Router,” “simulated funds” and “no live settlement” appear clearly.
- [ ] The target user and core problem remain consistent.
- [ ] No section calls CipherMesh another DEX.
- [ ] No section says multi-agent is always superior.
- [ ] All English has been reviewed for natural wording and unexplained jargon.
- [ ] All placeholders have been replaced or intentionally marked “Not available.”

## Final go/no-go review

- [ ] Technical owner approves every implementation claim.
- [ ] Product owner approves the target-user and impact statements.
- [ ] Team lead approves prior-work disclosure.
- [ ] A person who did not write the materials can explain the demo after one read.
- [ ] If any box above is unresolved, the related claim is removed or qualified before submission.
