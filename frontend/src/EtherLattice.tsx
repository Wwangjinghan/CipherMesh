import { useEffect, useMemo, useState } from "react";
import { etherLatticeMockData, type ConstraintPresentation, type EtherLatticeViewModel, type LifecycleStagePresentation } from "./etherLatticeData";
import styles from "./EtherLattice.module.css";

export { EtherLatticeDashboard as EtherLatticePage } from "./ether-lattice/EtherLatticeDashboard";

const STAGE_POSITIONS = [
  { x: 18, y: 25 }, { x: 50, y: 12 }, { x: 82, y: 25 },
  { x: 82, y: 73 }, { x: 50, y: 86 }, { x: 18, y: 73 },
] as const;

const BEAM_COLORS = ["cyan", "violet", "amber", "magenta", "teal", "blue"] as const;

function statusSymbol(status: string) {
  if (status === "PASS" || status === "COMPLETE" || status === "VERIFIED" || status === "BOUND") return "✓";
  if (status === "BLOCKED") return "×";
  return "○";
}

function StatusText({ status }: { status: string }) {
  return <span className={`${styles.status} ${styles[`status${status.replaceAll("_", "")}`] ?? ""}`}>
    <span aria-hidden="true">{statusSymbol(status)}</span>{status}
  </span>;
}

function LifecycleNode({
  stage,
  index,
  active,
  hovered,
  onSelect,
  onHover,
}: {
  stage: LifecycleStagePresentation;
  index: number;
  active: boolean;
  hovered: boolean;
  onSelect: () => void;
  onHover: (active: boolean) => void;
}) {
  const position = STAGE_POSITIONS[index];
  return <li className={styles.nodePosition} style={{ "--node-x": `${position.x}%`, "--node-y": `${position.y}%` } as React.CSSProperties}>
    <button
      type="button"
      className={`${styles.lifecycleNode} ${active ? styles.nodeActive : ""} ${hovered ? styles.nodeHovered : ""}`}
      aria-pressed={active}
      aria-label={`${stage.sequence}. ${stage.label}. ${stage.status}. ${stage.summary}`}
      onClick={onSelect}
      onMouseEnter={() => onHover(true)}
      onMouseLeave={() => onHover(false)}
      onFocus={() => onHover(true)}
      onBlur={() => onHover(false)}
    >
      <span>{String(stage.sequence).padStart(2, "0")}</span>
      <strong>{stage.label}</strong>
      <small>{stage.status}</small>
    </button>
  </li>;
}

function PrismaticBeam({ selectedIndex, highlightedIndex, playing }: { selectedIndex: number; highlightedIndex: number | null; playing: boolean }) {
  return <svg className={styles.beams} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    <defs>
      <linearGradient id="ether-entry" x1="0" x2="1"><stop offset="0" stopColor="#ffffff" stopOpacity="0" /><stop offset=".7" stopColor="#ffffff" /><stop offset="1" stopColor="#d9f7ff" /></linearGradient>
      <filter id="ether-soft-glow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation=".55" /></filter>
    </defs>
    <path className={styles.entryBeamGlow} d="M 0 50 L 50 50" filter="url(#ether-soft-glow)" />
    <path className={`${styles.entryBeam} ${playing ? styles.beamPlaying : ""}`} d="M 0 50 L 50 50" />
    {STAGE_POSITIONS.map((position, index) => <g key={`${position.x}-${position.y}`}>
      <path className={`${styles.refractedGlow} ${styles[`beam${BEAM_COLORS[index]}`]} ${(selectedIndex === index || highlightedIndex === index) ? styles.beamActive : ""}`} d={`M 50 50 L ${position.x} ${position.y}`} filter="url(#ether-soft-glow)" />
      <path className={`${styles.refractedBeam} ${styles[`beam${BEAM_COLORS[index]}`]} ${(selectedIndex === index || highlightedIndex === index) ? styles.beamActive : ""}`} d={`M 50 50 L ${position.x} ${position.y}`} />
    </g>)}
    <polygon className={styles.crystalFacet} points="50,35 62,48 55,65 42,63 37,47" />
    <path className={styles.crystalLine} d="M50 35 L50 52 L42 63 M50 52 L62 48 M50 52 L55 65 M37 47 L50 52" />
  </svg>;
}

function CrystalIntentCore({ onOpen }: { onOpen: () => void }) {
  return <button type="button" className={styles.intentCore} onClick={onOpen} aria-label="Open complete intent summary">
    <span className={styles.coreHalo} aria-hidden="true" />
    <span className={styles.coreShape} aria-hidden="true" />
    <span className={styles.coreCopy}><small>CRYSTAL INTENT CORE</small><strong>INT-017</strong><span>READ-ONLY</span></span>
  </button>;
}

function ConstraintLegend({ constraints, highlighted }: { constraints: ConstraintPresentation[]; highlighted: Set<string> }) {
  return <ul className={styles.constraintLegend} aria-label="Deterministic hard constraints">
    {constraints.map((constraint) => <li key={constraint.id} data-constraint-id={constraint.id} className={highlighted.has(constraint.id) ? styles.constraintHighlighted : ""}>
      <StatusText status={constraint.status} /><span><strong>{constraint.label}</strong><small>{constraint.detail}</small></span>
    </li>)}
  </ul>;
}

function IntentSummary({ model, onOpen }: { model: EtherLatticeViewModel; onOpen: () => void }) {
  const entries = [
    ["Intent ID", model.intent.intentId], ["Principal", model.intent.principal], ["Asset Pair", model.intent.assetPair],
    ["Target Amount", model.intent.targetAmount], ["Max Slippage / Fill Policy", model.intent.executionPolicy],
    ["Valid Until", model.intent.validUntil], ["Current Stage", model.intent.currentStage.toUpperCase()],
    ["Constraint Status", model.intent.constraintStatus],
  ];
  return <section className={styles.intentSummary} aria-labelledby="intent-summary-title">
    <div className={styles.sectionHeading}><div><p>SIMULATION DATA</p><h2 id="intent-summary-title">Intent Summary</h2></div><StatusText status="ACTIVE" /></div>
    <dl>{entries.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    <button type="button" className={styles.quietButton} onClick={onOpen}>Inspect intent evidence</button>
  </section>;
}

function OperationalPanel({ model, stage, mode, onClose }: { model: EtherLatticeViewModel; stage: LifecycleStagePresentation; mode: "stage" | "intent"; onClose: () => void }) {
  return <aside className={styles.operationalPanel} role="dialog" aria-modal="true" aria-labelledby="operational-title">
    <header><div><p>OPERATIONAL VIEW · SIMULATION DATA</p><h2 id="operational-title">{mode === "intent" ? model.intent.intentId : `${stage.sequence}. ${stage.label}`}</h2></div><button type="button" onClick={onClose} aria-label="Close operational view">Close</button></header>
    <div className={styles.panelBody}>
      <section><div className={styles.panelStatus}><StatusText status={mode === "intent" ? "ACTIVE" : stage.status} /><time>{mode === "intent" ? model.generatedAt : stage.timestamp}</time></div>
        <h3>{mode === "intent" ? "Bounded intent presentation" : stage.summary}</h3>
        <p>{mode === "intent" ? "This presentation model is isolated from signing, settlement, wallet, and execution systems." : stage.reason}</p>
      </section>

      {mode === "intent" && <section><h3>Complete Intent summary</h3><dl className={styles.panelFacts}>
        <div><dt>Intent ID</dt><dd>{model.intent.intentId}</dd></div><div><dt>Principal</dt><dd>{model.intent.principal}</dd></div>
        <div><dt>Asset Pair</dt><dd>{model.intent.assetPair}</dd></div><div><dt>Target Amount</dt><dd>{model.intent.targetAmount}</dd></div>
        <div><dt>Execution Policy</dt><dd>{model.intent.executionPolicy}</dd></div><div><dt>Valid Until</dt><dd>{model.intent.validUntil}</dd></div>
        <div><dt>Current Stage</dt><dd>{model.intent.currentStage.toUpperCase()}</dd></div><div><dt>Constraint Status</dt><dd>{model.intent.constraintStatus}</dd></div>
      </dl></section>}

      <section><h3>Deterministic hard gates</h3><ul className={styles.panelConstraints}>{model.constraints.map((constraint) => <li key={constraint.id}>
        <div><strong>{constraint.label}</strong><StatusText status={constraint.status} /></div><p>{constraint.detail}</p>
      </li>)}</ul></section>

      <section><h3>Signed Policy summary</h3><dl className={styles.panelFacts}><div><dt>Policy</dt><dd>{model.signedPolicy.policyId}</dd></div><div><dt>Signer</dt><dd>{model.signedPolicy.signer}</dd></div><div><dt>Digest</dt><dd>{model.signedPolicy.digest}</dd></div><div><dt>Authorization</dt><dd>{model.signedPolicy.authorization}</dd></div></dl></section>

      <section><h3>Execution Evidence</h3><ul className={styles.evidenceList}>{model.evidence.map((item) => <li key={item.label}><span><strong>{item.label}</strong><small>{item.value}</small></span><StatusText status={item.status} /></li>)}</ul></section>

      <details><summary>View technical details</summary><pre>{JSON.stringify({ source: model.source, stage: stage.id, evidence_refs: stage.evidenceRefs, generated_at: model.generatedAt, writes_enabled: false }, null, 2)}</pre></details>
      <p className={styles.safetyNote}>Read-only presentation. No wallet, contract, real Router, or settlement write is available here.</p>
    </div>
  </aside>;
}

export function LegacyEtherLatticePage() {
  const model = etherLatticeMockData;
  const initialIndex = Math.max(0, model.stages.findIndex((stage) => stage.id === model.intent.currentStage));
  const [selectedIndex, setSelectedIndex] = useState(initialIndex);
  const [highlightedIndex, setHighlightedIndex] = useState<number | null>(null);
  const [panelMode, setPanelMode] = useState<"stage" | "intent">("stage");
  const [panelOpen, setPanelOpen] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [playbackStarted, setPlaybackStarted] = useState(false);
  const [pageVisible, setPageVisible] = useState(() => document.visibilityState !== "hidden");

  useEffect(() => {
    const handleVisibility = () => setPageVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", handleVisibility);
    return () => document.removeEventListener("visibilitychange", handleVisibility);
  }, []);

  useEffect(() => {
    if (!playing || !pageVisible) return;
    const timer = window.setTimeout(() => {
      setSelectedIndex((current) => {
        if (current >= model.stages.length - 1) {
          setPlaying(false);
          return current;
        }
        return current + 1;
      });
    }, 1100);
    return () => window.clearTimeout(timer);
  }, [model.stages.length, pageVisible, playing, selectedIndex]);

  const selectedStage = model.stages[selectedIndex];
  const focusStage = highlightedIndex === null ? selectedStage : model.stages[highlightedIndex];
  const highlightedConstraints = useMemo(() => new Set(focusStage.constraintIds), [focusStage]);
  const selectStage = (index: number) => {
    setPlaying(false);
    setPlaybackStarted(false);
    setSelectedIndex(index);
    setPanelMode("stage");
    setPanelOpen(true);
  };
  const openIntent = () => { setPanelMode("intent"); setPanelOpen(true); };
  const play = () => {
    if (!playbackStarted || selectedIndex >= model.stages.length - 1) setSelectedIndex(0);
    setPlaybackStarted(true);
    setPanelMode("stage");
    setPlaying(true);
  };
  const reset = () => { setPlaying(false); setPlaybackStarted(false); setSelectedIndex(0); setHighlightedIndex(null); };

  return <div className={styles.page} data-playing={playing && pageVisible ? "true" : "false"} data-motion={pageVisible ? "running" : "paused"}>
    <nav className={styles.topNav} aria-label="Ether Lattice navigation">
      <a className={styles.identity} href="/"><span>CM</span><strong>CipherMesh</strong></a>
      <div className={styles.experimentName}><span>EXPERIMENT 01</span><strong>Ether Lattice</strong></div>
      <div className={styles.network}><span aria-hidden="true" />Simulation · Offline</div>
      <div className={styles.navActions}><a href="/">Return to Operator Console</a><button type="button" onClick={() => { setPanelMode("stage"); setPanelOpen(true); }}>Open Operational View</button></div>
    </nav>

    <main className={styles.main}>
      <header className={styles.heroCopy}>
        <div><p>PRIVACY-AWARE EXECUTION · EXPERIMENTAL PRESENTATION LAYER</p><h1>Autonomy, without surrendering control.</h1></div>
        <p>CipherMesh coordinates multiple principals and bounded agents through deterministic execution gates — never direct Agent or LLM execution.</p>
      </header>

      <div className={styles.workspace}>
        <section className={styles.stageCard} aria-labelledby="lattice-title">
          <div className={styles.stageHeading}><div><p>PROTECTED INTENT PROPAGATION</p><h2 id="lattice-title">Lifecycle lattice</h2></div><span>Simulation Data</span></div>
          <div className={styles.latticeStage}>
            <PrismaticBeam selectedIndex={selectedIndex} highlightedIndex={highlightedIndex} playing={playing} />
            <CrystalIntentCore onOpen={openIntent} />
            <ol className={styles.nodeList}>{model.stages.map((stage, index) => <LifecycleNode key={stage.id} stage={stage} index={index} active={selectedIndex === index} hovered={highlightedIndex === index} onSelect={() => selectStage(index)} onHover={(active) => setHighlightedIndex(active ? index : null)} />)}</ol>
          </div>
          <div className={styles.playbackControls} aria-label="Lifecycle playback controls">
            <button type="button" onClick={play} disabled={playing}>Play lifecycle</button>
            <button type="button" onClick={() => setPlaying(false)} disabled={!playing}>Pause</button>
            <button type="button" onClick={reset}>Reset</button>
            <p aria-live="polite"><strong>{selectedStage.label}</strong><span>{selectedStage.summary}</span></p>
          </div>
        </section>

        <aside className={styles.readout}>
          <IntentSummary model={model} onOpen={openIntent} />
          <section className={styles.constraints}><div className={styles.sectionHeading}><div><p>NO COMPOSITE SCORE</p><h2>Hard Constraints</h2></div><span>{model.intent.constraintStatus}</span></div><ConstraintLegend constraints={model.constraints} highlighted={highlightedConstraints} /></section>
          <section className={styles.researchPreview}><p>RESEARCH PREVIEW · FUTURE WORK</p><strong>Private Matching / ZK Policy</strong><span>Threshold encryption, MPC coordination, and Policy ZK are not current capabilities.</span></section>
        </aside>
      </div>
    </main>
    {panelOpen && <OperationalPanel model={model} stage={selectedStage} mode={panelMode} onClose={() => setPanelOpen(false)} />}
  </div>;
}
