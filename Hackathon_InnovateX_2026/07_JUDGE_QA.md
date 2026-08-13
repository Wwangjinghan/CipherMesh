# CipherMesh Judge Q&A

## 1. Why does this require Web3?

CipherMesh does not require a blockchain for its current offline prototype. Its Web3 relevance is the need for controlled, proof-bound Agent intents before they interact with programmable assets and settlement venues. A future settlement adapter could submit only authorized residual exposure. That integration is not complete today.

## 2. Why does this require AI agents?

The workflow separates research, quantitative analysis, private risk policy and supervision because they have different tools, data owners and failure modes. The agentic value is bounded specialization and replanning. The core demo uses deterministic offline providers, so we do not claim broad online-LLM performance.

## 3. Why is matching or netting necessary?

It is useful when independently valid intents oppose each other. Matching compatible quantity internally can reduce gross external flow, leaving only residual net exposure. It is not necessary for HOLD, rejected, expired or single unmatched tasks.

In the verified P0 fixture, BUY 100 and SELL 80 enter one shared batch after two
different demo approvers act. The backend matches 80 and creates one Mock
Router job for residual BUY 20. Exact Decimal invariants and idempotent retries
are tested; this is not a claim about profitability or live liquidity.

## P0 security follow-up: can one organization approve for the other?

No in the P0 demo boundary. Each ApprovalRequest binds the originating
principal, required approver, task/intent, version, digest, asset, side,
quantity, limit price and expiry. The backend returns
`APPROVAL_PRINCIPAL_MISMATCH` for the wrong actor. This is resource-bound demo
authorization, not a claim of complete OAuth/RBAC or cross-organization IAM.

## 4. How is this different from a DEX?

A DEX is an execution and liquidity venue. CipherMesh is a pre-execution control and coordination layer: it separates Agent roles, Risk and human authority, verifies intent boundaries and can net compatible instructions before any external venue. It does not replace DEX liquidity or settlement.

## 5. How is this different from a traditional dark pool?

A dark pool is regulated market infrastructure with participants, surveillance, liquidity and legal duties. CipherMesh does not claim those functions. It is a programmable prototype for agent coordination, constrained disclosure, proof receipts and workflow audit.

## 6. What information remains private?

The current application keeps unrestricted role context—such as detailed Risk policy—outside shared artifacts and exposes bounded decisions, digests and references. Operator views redact Witness plaintext, proof bodies, private Risk rules and Chain-of-Thought fields. This is application-level minimization, not a guarantee of complete cryptographic privacy.

## 7. What exactly is proven by ZK?

In the current real-EZKL path, the proof attests to execution of a fixed Bollinger-band circuit for its bound inputs and outputs. It does not prove the Research Agent, LLM, Risk policy, human approval, trading profitability or full workflow is correct.

## 8. Are the current ZK inputs private?

No. The current circuit inputs and outputs are public. We disclose that directly and treat private-input circuits as future work.

## 9. What does Poseidon v2 do?

Poseidon v2 creates an application-layer commitment over the Witness structure. The current Bollinger circuit does not compute or constrain that commitment, so the relationship is enforced by the provider/receipt protocol rather than one end-to-end circuit.

## 10. Who operates the matching layer?

In the prototype, CipherMesh is a single-host application operator using SQLite. The trust and governance model for a multi-operator or decentralized deployment is not yet designed or validated.

## 11. What prevents unauthorized execution?

Tool calls are checked against both the Agent manifest and TaskSpec. Risk emits a bounded capsule. Actionable tasks require exact-plan approval. Proof verification precedes intent registration, and the active worker accepts only Mock Router/simulated-funds configuration.

## 12. Where does human approval occur?

BUY and SELL tasks pause in a persistent `WAITING_APPROVAL` state. The backend accepts only the exact approval request ID and version, validates expiry and digest, and derives operator identity from its authorization boundary rather than trusting a frontend flag.

## 13. What if the approval changes or expires?

Stale versions, digest changes and expiry fail closed. The task cannot proceed to proof, intent registration or execution. Expiry is backend-authoritative; the frontend countdown is only a timely display.

## 14. Is real money being traded?

No. All current execution uses simulated funds and a Mock Router. CipherMesh is not a broker, exchange, custody product or investment service.

## 15. Is settlement on-chain?

No. The current system persists a prototype batch-settlement record and execution lifecycle in its database. Real on-chain asset delivery and reconciliation are future integrations.

## 16. Which components are simulated?

The default market fixtures, offline Research provider, Fixture Proof mode, funds, Router execution, receipts and benchmark cases are simulated or deterministic. Real EZKL is optional and was tested separately in one pinned native environment.

## 17. What existed before the hackathon?

The core agent protocol, dynamic runtime, HITL, proof-provider boundary, batch engine, simulated execution lifecycle, recovery mechanisms, evaluation framework and real-EZKL isolation were pre-existing. The Git history records those milestones in July 2026.

## 18. What are you building during the hackathon?

P0 completed a focused two-party same-batch simulation, a clear disclosure map, judge-facing success and safety traces, and hackathon-specific validation and presentation material. The reviewed publication is identified by `innovatex-stage1-freeze`. Sponsor/testnet settlement, private-circuit work, full RBAC and production infrastructure remain proposed future work.

## 19. Why use multiple agents instead of one Agent?

Multiple roles can isolate tools and private contexts and can recover bounded conflicts. However, our offline benchmark does not show a universal winner: fixed workflows are cheaper for simple deterministic tasks. We use multiple agents where ownership, conflict and recovery justify the overhead.

## 20. How do you evaluate reliability?

The repository includes a 48-case synthetic dataset, deterministic fault profiles, safety/privacy negative controls and three matched baseline adapters. It measures control-flow behavior, not profitability, production security or online-LLM quality.

## 21. What happens if proof generation or verification fails?

The workflow fails closed and does not register the intent. The real-EZKL path runs in a one-request subprocess so a known PyO3/Rust panic or timeout is classified without silently falling back to Fixture Proof.

## 22. How do you prevent replay or duplicate execution?

The lifecycle binds order ID, task ID, proof digest, nonce, payload hash and idempotency keys. The database rejects conflicting replays, and tested restart paths reuse completed boundaries. We claim tested single-host idempotency, not universal exactly-once delivery.

## 23. What is the target customer?

The initial hypothesis is digital-asset treasury and trading-operations teams coordinating multiple automated strategies under separate Risk and approval ownership. We have not claimed current customers and still need customer discovery and regulatory validation.

## 24. What is the business model?

A plausible future model is enterprise software or managed infrastructure priced by deployment, workflow or verified intent volume. This is a hypothesis only; the project has not validated pricing, procurement or regulatory responsibilities.

## 25. What are the regulatory risks?

Depending on deployment, matching, routing, custody, advice, market operation, record keeping and data handling may be regulated. CipherMesh has not completed legal analysis and avoids real funds. Any pilot would require jurisdiction-specific counsel, licensing analysis, governance and surveillance controls.

## 26. Does internal matching guarantee a better price?

No. The prototype uses a call-auction rule over fixture limit prices. It demonstrates matching and conservation invariants, not best execution, venue-quality pricing or lower slippage.

## 27. Does the proof make bad market data safe?

No. A proof can show that a defined circuit ran on bound inputs; it cannot guarantee that the inputs were accurate, timely or honest. Market-data provenance and oracle design remain separate problems.

## 28. Can a malicious document still influence Research?

It can influence content, so Research output still requires validation. What the prototype demonstrates is that the document cannot grant Research a forbidden tool. Permission is enforced by the Tool Registry, and denied attempts are audited.

## 29. Why is the system called privacy-aware rather than privacy-preserving?

Because the current strongest privacy controls are role isolation, disclosure schemas and redaction, while the current EZKL circuit has public inputs. “Privacy-aware” accurately describes the prototype without implying hidden on-chain orders or complete cryptographic privacy.

## 30. What would make this production-ready?

It would require much more than code completion: private or appropriately disclosed proof semantics, production identity and key management, distributed storage and worker fencing, live venue and custody integration, monitoring, operational controls, threat review, audits, customer validation and jurisdiction-specific regulatory approval.

## 31. Are sponsor tools being used?

No sponsor integration was implemented or claimed in Stage 1. The team owner must confirm that statement before submission.

## 32. What is your strongest evidence today?

The strongest evidence is the combination of explicit authorization boundaries, named failure-path tests, a durable matching/execution lifecycle in simulation, reproducible offline demos, and a narrowly qualified real-EZKL result in a pinned environment.
