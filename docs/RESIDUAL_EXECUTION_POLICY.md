# Residual Execution Policy

> When agents reach only a partial agreement, CipherMesh finalizes the agreed portion and returns the residual to the originating agent.

The default is **partial agreement finality + independently managed residual**.
In the reviewed fixture, the agents co-sign 80 BTC units and the 20-unit BUY
residual is returned to Alice Agent. Settling 80 creates zero external jobs.
Residual failure never rolls back that settlement.

The originating agent may explicitly choose:

- `CONTINUE_NEGOTIATION` — derive a new minimal-disclosure session from the
  public residual, without disclosing the original complete target;
- `DIRECT_ROUTE_MOCK` — request the approved Mock Adapter;
- `DELEGATE_EDGE_EXECUTION_MOCK` — create a bounded child mandate for a
  replaceable Mock edge executor;
- `CARRY_FORWARD`;
- `CANCEL`.

Only the two Mock route actions create an `ExecutionJob`. The canonical action
digest and unique action nonce are its durable idempotency boundary, so a retry
cannot create a second job. Asset, side, maximum residual quantity, approved
venues, limit-condition commitment, slippage, deadline, gas budget, nonce and
recipient bound the child mandate.

> Edge nodes execute residuals; they do not coordinate principals.

External routing is simulated. No DEX/CEX/RFQ integration, live wallet, public
testnet transaction, real asset or execution-quality claim is made. The 88.9%
number, when shown for the frozen 100/80 fixture, means only fixture-specific
reduction in externally routed quantity.
