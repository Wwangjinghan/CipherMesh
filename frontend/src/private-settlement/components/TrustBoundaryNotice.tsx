export function TrustBoundaryNotice() {
  return <section className="private-settlement-warning" aria-label="Experimental verification boundary">
    <strong>Research/testnet prototype</strong>
    <span>Current artifact check mode: UNSAFE. EZKL evidence is verified offchain. The trusted verifier service separately checks the signed intent and policy, then signs a BatchPermit. The settlement contract verifies the permit, user authorizations and settlement constraints; it does not verify the EZKL proof directly.</span>
  </section>;
}
