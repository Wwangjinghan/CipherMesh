# CipherMesh Manual Browser Acceptance — 2026-08-21

## Verification record

- Status: `VERIFIED — 22/22 manual acceptance checks passed`
- Visual freeze status: `VERIFIED`
- Acceptance time: `2026-08-21 23:10 UTC+8`
- Browser: Microsoft Edge
- Executor and evidence source: project owner, real-browser manual acceptance
- Runtime profile: `demo-offline`
- Proof boundary: Fixture Proof
- Execution boundary: Mock Router, simulated funds only

This record captures owner-reported manual browser evidence. It is not a
substitute for browser automation and does not claim a public Sepolia
deployment, real-funds execution, or production readiness.

## Correlated business evidence

| Evidence | Identifier |
| --- | --- |
| Batch ID | `c59e6eb8-bc42-4648-981a-fbad543c6671` |
| BUY Intent ID | `7e050b7f-7401-49fa-92b9-6ed7a250325d` |
| SELL Intent ID | `e7d55217-0838-4b72-b7a4-44b200b3e7ed` |
| Execution Job ID | `bceaec2d-9a84-5ffc-9220-11a7f040dc87` |

The accepted deterministic fixture produced:

```text
Gross BUY 100
Gross SELL 80
Internal match 80
External residual BUY 20
Exactly one completed residual Mock Router Execution Job
```

## Acceptance results

| # | Check | Result |
| ---: | --- | --- |
| 1 | Page connection | PASS |
| 2 | Seed 17 demo creation | PASS |
| 3 | Two-principal isolation | PASS |
| 4 | Two-approval isolation | PASS |
| 5 | Wrong approver rejected with HTTP 403 | PASS |
| 6 | Both correct approvals accepted | PASS |
| 7 | Gross BUY 100 | PASS |
| 8 | Gross SELL 80 | PASS |
| 9 | Internal match 80 | PASS |
| 10 | Net BUY 20 | PASS |
| 11 | Exactly one Mock Router job | PASS |
| 12 | Refresh creates no duplicate side effect | PASS |
| 13 | Repeated settlement is idempotent | PASS |
| 14 | Audit ordering and correlation | PASS |
| 15 | Privacy boundary disclosure | PASS |
| 16 | Undeployed Sepolia boundary is represented accurately | PASS |
| 17 | Strategic Arena regression check | PASS |
| 18 | Ether Lattice regression check | PASS |
| 19 | 1280 x 720 visual check | PASS |
| 20 | Mobile visual check | PASS |
| 21 | Application Console has no errors | PASS |
| 22 | Network has no external side effects | PASS |

## Console and network conclusion

- CipherMesh emitted no application Console errors during the accepted flow.
- Browser-extension and Edge built-in content-script messages were excluded
  from the application-error assessment.
- Network inspection found no wallet, signing, transaction, WebSocket, live
  Router, DEX, or public-RPC request.
- The offline acceptance did not submit a public Sepolia transaction. The
  `ciphermesh-testnet-rc-v2.1-undeployed` boundary remains accurate.

## Final conclusion

```text
MANUAL_BROWSER_ACCEPTANCE = VERIFIED
VISUAL_FREEZE_STATUS = VERIFIED
CHECKS = 22/22 PASSED
PUBLIC_SEPOLIA_DEPLOYMENT = NOT_PERFORMED
```
