import { useState } from "react";

import { ApiError, api } from "../api";
import { navigate } from "../app/router";

export function ResearchCapabilities() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const openBilateralFixture = async () => {
    setBusy(true);
    setError(null);
    try {
      const created = await api.createPrivateNegotiationFixture();
      navigate(`/private-negotiation/${created.session.session_id}`);
    } catch (cause) {
      setError(cause as ApiError);
    } finally {
      setBusy(false);
    }
  };

  return <details className="panel environment-details research-capabilities">
    <summary>Research and compatibility tools</summary>
    <p className="muted">These retained experiments support regression and research. Their fixture proofs, mock execution and legacy disclosure boundaries do not have the same security or settlement meaning as the primary Private negotiation flow.</p>
    {error && <p className="form-error">{error.code}: {error.message}</p>}
    <div className="header-actions">
      <button type="button" className="secondary" onClick={() => navigate("/create")}>Agent task creator</button>
      <button type="button" className="secondary" disabled={busy} onClick={() => void openBilateralFixture()}>{busy ? "Opening fixture…" : "Bilateral negotiation fixture"}</button>
      <button type="button" className="secondary" onClick={() => navigate("/netting")}>Legacy netting compatibility</button>
      <button type="button" className="secondary" onClick={() => navigate("/strategic")}>Strategic arena research</button>
    </div>
  </details>;
}
