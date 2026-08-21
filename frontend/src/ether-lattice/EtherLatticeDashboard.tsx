import { useEffect, useMemo, useRef, useState } from "react";
import { etherLatticeMockData, type ConstraintPresentation, type EtherLatticeViewModel, type LifecycleStagePresentation } from "../etherLatticeData";
import styles from "./EtherLatticeDashboard.module.css";

const SCENE_NODES = [
  { left: 17, top: 28, x: 108, y: 126 }, { left: 34, top: 14, x: 218, y: 64 },
  { left: 70, top: 15, x: 448, y: 68 }, { left: 84, top: 42, x: 538, y: 188 },
  { left: 70, top: 77, x: 448, y: 346 }, { left: 24, top: 78, x: 154, y: 350 },
] as const;

const BEAM_CLASSES = [styles.beamCyan, styles.beamViolet, styles.beamRose, styles.beamAmber, styles.beamTeal, styles.beamBlue];

function utcPlus8Time() {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Singapore", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(new Date());
}

function statusSymbol(status: string) {
  if (["PASS", "COMPLETE", "VERIFIED", "BOUND", "ROUTED"].includes(status)) return "✓";
  if (status === "BLOCKED") return "×";
  return "○";
}

function StatusText({ status }: { status: string }) {
  const statusClass = styles[`status${status.replaceAll("_", "")}`] ?? "";
  return <span className={`${styles.status} ${statusClass}`}><span aria-hidden="true">{statusSymbol(status)}</span>{status}</span>;
}

function ModuleHeader({ title, meta }: { title: string; meta?: string }) {
  return <header className={styles.moduleHeader}><h2>{title}</h2>{meta && <span>{meta}</span>}</header>;
}

function TrendChart({ values }: { values: number[] }) {
  const points = values.map((value, index) => `${(index / (values.length - 1)) * 100},${38 - value * .32}`).join(" ");
  return <svg className={styles.trendChart} viewBox="0 0 100 40" preserveAspectRatio="none" aria-label="Simulated proof efficiency trend"><path d="M0 34 H100" /><polyline points={points} /></svg>;
}

function TelemetryRail({ model }: { model: EtherLatticeViewModel }) {
  return <aside className={styles.leftTelemetry} aria-label="Demo telemetry">
    <section className={styles.telemetryModule}><ModuleHeader title="NETWORK HEALTH" meta="DEMO" /><div className={styles.healthValue}><span>{model.telemetry.networkHealth.label}</span><strong>{model.telemetry.networkHealth.value}</strong><small>{model.telemetry.networkHealth.qualifier}</small></div></section>
    <section className={styles.telemetryModule}><ModuleHeader title="ZK-PROOF EFFICIENCY" meta="FIXTURE" /><div className={styles.proofMetric}><strong>{model.telemetry.proofEfficiency.value}</strong><span>{model.telemetry.proofEfficiency.block}</span></div><TrendChart values={model.telemetry.proofEfficiency.trend} /></section>
    <section className={styles.telemetryModule}><ModuleHeader title="LATTICE INTEGRITY" meta="SIMULATED" /><dl className={styles.integrityList}>{model.telemetry.integrity.map((item) => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd><span><i style={{ width: item.value }} /></span></div>)}</dl></section>
    <section className={styles.telemetryModule}><ModuleHeader title="LATTICE LOAD" meta="MODEL" /><div className={styles.loadChart} aria-label="Simulated lattice load bars">{model.telemetry.load.map((value, index) => <span key={`${value}-${index}`} style={{ height: `${value}%` }} />)}</div></section>
  </aside>;
}

function RefractionLog({ model }: { model: EtherLatticeViewModel }) {
  return <aside className={styles.rightTelemetry} aria-label="Refraction telemetry">
    <section className={`${styles.telemetryModule} ${styles.feedModule}`}><ModuleHeader title="REFRACTION LOG · LIVE FEED" meta="DEMO" /><ol className={styles.feed}>{model.telemetry.feed.map((item) => <li key={`${item.time}-${item.event}`}><time>{item.time} UTC+8</time><div><strong>{item.event}</strong><small>{item.stage}</small></div><StatusText status={item.status} /></li>)}</ol></section>
    <section className={`${styles.telemetryModule} ${styles.prismaticModule}`}><ModuleHeader title="PRISMATIC INTENT" meta="READ-ONLY" /><div className={styles.refractionDiagram} aria-label="Intent refraction sequence"><span>ORIGINAL<br />INTENT</span><i /><span className={styles.refractionNode}>◇</span><i /><span className={styles.shards}><b /><b /><b /></span><i /><span>BOUNDED<br />EXECUTION</span></div><ol className={styles.refractionSteps}><li>ORIGINAL INTENT</li><li>REFRACTION NODE</li><li>DE-IDENTIFIED SHARDS</li><li>BOUNDED EXECUTION</li></ol><p><strong>RESEARCH PREVIEW</strong> · Visual metaphor only. Private Matching and Policy ZK are not current capabilities.</p></section>
  </aside>;
}

function CrystalCore({ onOpen }: { onOpen: () => void }) {
  return <button type="button" className={styles.intentCore} onClick={onOpen} aria-label="Open complete intent summary"><span className={styles.opticalRing} aria-hidden="true" /><span className={styles.opticalRingInner} aria-hidden="true" /><span className={styles.crystalBody} aria-hidden="true"><i /><i /><i /><i /></span><span className={styles.coreLabel}><small>CRYSTAL INTENT CORE</small><strong>INT-ETHER-017</strong><b>SIMULATED / READ-ONLY</b></span></button>;
}

function LifecycleNode({ stage, index, active, hovered, onSelect, onHover }: { stage: LifecycleStagePresentation; index: number; active: boolean; hovered: boolean; onSelect: () => void; onHover: (active: boolean) => void }) {
  const node = SCENE_NODES[index];
  return <li className={styles.nodePosition} style={{ "--node-left": `${node.left}%`, "--node-top": `${node.top}%` } as React.CSSProperties}><button type="button" className={`${styles.lifecycleNode} ${active ? styles.nodeActive : ""} ${hovered ? styles.nodeHovered : ""}`} aria-pressed={active} aria-label={`${stage.sequence}. ${stage.label}. ${stage.status}. ${stage.summary}`} onClick={onSelect} onMouseEnter={() => onHover(true)} onMouseLeave={() => onHover(false)} onFocus={() => onHover(true)} onBlur={() => onHover(false)}><span aria-hidden="true"><i /><i /><i /></span><strong>{stage.label}</strong><small>{stage.status}</small></button></li>;
}

function LatticeTopology({ selectedIndex, highlightedIndex, playing }: { selectedIndex: number; highlightedIndex: number | null; playing: boolean }) {
  return <svg className={styles.topology} viewBox="0 0 640 450" preserveAspectRatio="xMidYMid meet" aria-hidden="true"><defs><linearGradient id="core-ray-dashboard" x1="0" x2="1"><stop offset="0" stopColor="#fff" stopOpacity="0" /><stop offset=".6" stopColor="#fff" /><stop offset="1" stopColor="#75dce8" /></linearGradient></defs><g className={styles.secondaryTopology}><path d="M52 76 L218 64 L320 220 L108 126 L154 350 L320 220 L448 346 L568 304 L538 188 L448 68 L320 220" /><path d="M218 64 L448 68 M108 126 L52 256 L154 350 M448 346 L538 188" /><circle cx="52" cy="76" r="3" /><circle cx="568" cy="304" r="3" /><circle cx="52" cy="256" r="2" /></g><path className={`${styles.primaryRay} ${playing ? styles.rayPlaying : ""}`} d="M0 220 L320 220" />{SCENE_NODES.map((node, index) => <path key={`${node.x}-${node.y}`} className={`${styles.stageBeam} ${BEAM_CLASSES[index]} ${(selectedIndex === index || highlightedIndex === index) ? styles.beamActive : ""}`} d={`M320 220 Q${(320 + node.x) / 2} ${(220 + node.y) / 2 - 18} ${node.x} ${node.y}`} />)}<g className={styles.packetLayer}><circle cx="286" cy="220" r="3" /><circle cx="305" cy="220" r="2" /><circle cx="334" cy="204" r="2" /><circle cx="342" cy="230" r="2" /></g></svg>;
}

function ConstraintStrip({ constraints, highlighted }: { constraints: ConstraintPresentation[]; highlighted: Set<string> }) {
  return <ul className={styles.constraintStrip} aria-label="Deterministic hard constraints">{constraints.map((constraint) => <li key={constraint.id} data-constraint-id={constraint.id} className={highlighted.has(constraint.id) ? styles.constraintHighlighted : ""}><StatusText status={constraint.status} /><span><strong>{constraint.label}</strong><small>{constraint.detail}</small></span></li>)}</ul>;
}

function OperationalPanel({ model, stage, mode, onClose }: { model: EtherLatticeViewModel; stage: LifecycleStagePresentation; mode: "stage" | "intent"; onClose: () => void }) {
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  }, [mode, stage.id]);

  return <aside className={styles.operationalPanel} role="dialog" aria-labelledby="operational-title">
    <header className={styles.drawerHeader}><div><p>OPERATIONAL VIEW · SIMULATION DATA</p><h2 id="operational-title">{mode === "intent" ? model.intent.intentId : `${stage.sequence}. ${stage.label}`}</h2><span>{String(stage.sequence).padStart(2, "0")} · {stage.label.toUpperCase()}</span></div><button type="button" onClick={onClose} aria-label="Close operational view">Close</button></header>
    <div ref={bodyRef} className={styles.drawerBody} aria-label="Operational drawer content">
      <section className={styles.drawerSummary}><div className={styles.panelStatus}><StatusText status={mode === "intent" ? "ACTIVE" : stage.status} /><time>{mode === "intent" ? model.generatedAt : stage.timestamp}</time></div><h3>{stage.summary}</h3><p>{stage.reason}</p></section>
      <section className={styles.drawerConstraints}><h3>Hard Constraints</h3><ul className={styles.panelConstraints}>{model.constraints.map((constraint) => <li key={constraint.id}><div><strong>{constraint.label}</strong><StatusText status={constraint.status} /></div><p>{constraint.detail}</p></li>)}</ul></section>
      {mode === "intent" && <details className={styles.drawerSection}><summary>Complete Intent Summary</summary><dl className={styles.panelFacts}><div><dt>Intent ID</dt><dd>{model.intent.intentId}</dd></div><div><dt>Principal</dt><dd>{model.intent.principal}</dd></div><div><dt>Asset Pair</dt><dd>{model.intent.assetPair}</dd></div><div><dt>Target Amount</dt><dd>{model.intent.targetAmount}</dd></div><div><dt>Execution Policy</dt><dd>{model.intent.executionPolicy}</dd></div><div><dt>Valid Until</dt><dd>{model.intent.validUntil}</dd></div><div><dt>Current Stage</dt><dd>{model.intent.currentStage.toUpperCase()}</dd></div><div><dt>Constraint Status</dt><dd>{model.intent.constraintStatus}</dd></div></dl><p>This presentation model is isolated from signing, settlement, wallet, and execution systems.</p></details>}
      <details className={styles.drawerSection}><summary>Signed Policy</summary><dl className={styles.panelFacts}><div><dt>Policy</dt><dd>{model.signedPolicy.policyId}</dd></div><div><dt>Signer</dt><dd>{model.signedPolicy.signer}</dd></div><div><dt>Digest</dt><dd>{model.signedPolicy.digest}</dd></div><div><dt>Authorization</dt><dd>{model.signedPolicy.authorization}</dd></div></dl></details>
      <details className={styles.drawerSection}><summary>Execution Evidence</summary><ul className={styles.evidenceList}>{model.evidence.map((item) => <li key={item.label}><span><strong>{item.label}</strong><small>{item.value}</small></span><StatusText status={item.status} /></li>)}</ul></details>
      <details className={`${styles.drawerSection} ${styles.drawerResearch}`}><summary>Research Preview</summary><p>Private Matching / ZK Policy is future work, not a current production capability.</p></details>
      <details className={styles.drawerSection}><summary>Technical Details</summary><pre>{JSON.stringify({ source: model.source, stage: stage.id, evidence_refs: stage.evidenceRefs, generated_at: model.generatedAt, writes_enabled: false }, null, 2)}</pre></details>
      <p className={styles.safetyNote}>READ-ONLY · No wallet, contract, real Router, or settlement write.</p>
    </div>
  </aside>;
}

export function EtherLatticeDashboard() {
  const model = etherLatticeMockData;
  const initialIndex = Math.max(0, model.stages.findIndex((stage) => stage.id === model.intent.currentStage));
  const [selectedIndex, setSelectedIndex] = useState(initialIndex);
  const [highlightedIndex, setHighlightedIndex] = useState<number | null>(null);
  const [panelMode, setPanelMode] = useState<"stage" | "intent">("stage");
  const [panelOpen, setPanelOpen] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [playbackStarted, setPlaybackStarted] = useState(false);
  const [pageVisible, setPageVisible] = useState(() => document.visibilityState !== "hidden");
  const [time, setTime] = useState(utcPlus8Time);
  const [view, setView] = useState<"TOPOLOGY" | "GEOMETRIC" | "FLOW">("TOPOLOGY");

  useEffect(() => { const handler = () => setPageVisible(document.visibilityState !== "hidden"); document.addEventListener("visibilitychange", handler); return () => document.removeEventListener("visibilitychange", handler); }, []);
  useEffect(() => { if (!pageVisible) return; const timer = window.setInterval(() => setTime(utcPlus8Time()), 1000); return () => window.clearInterval(timer); }, [pageVisible]);
  useEffect(() => { if (!playing || !pageVisible) return; const timer = window.setTimeout(() => setSelectedIndex((current) => { if (current >= model.stages.length - 1) { setPlaying(false); return current; } return current + 1; }), 1100); return () => window.clearTimeout(timer); }, [model.stages.length, pageVisible, playing, selectedIndex]);
  useEffect(() => {
    if (!panelOpen) return undefined;
    const previousOverflow = document.body.style.overflow;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPanelOpen(false);
    };
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      window.removeEventListener("keydown", closeOnEscape);
      document.body.style.overflow = previousOverflow;
    };
  }, [panelOpen]);

  const selectedStage = model.stages[selectedIndex];
  const focusStage = highlightedIndex === null ? selectedStage : model.stages[highlightedIndex];
  const highlightedConstraints = useMemo(() => new Set(focusStage.constraintIds), [focusStage]);
  const selectStage = (index: number) => { setPlaying(false); setPlaybackStarted(false); setSelectedIndex(index); setPanelMode("stage"); setPanelOpen(true); };
  const play = () => { if (!playbackStarted || selectedIndex >= model.stages.length - 1) setSelectedIndex(0); setPlaybackStarted(true); setPanelMode("stage"); setPlaying(true); };
  const reset = () => { setPlaying(false); setPlaybackStarted(false); setSelectedIndex(0); setHighlightedIndex(null); };

  return <div className={styles.page} data-playing={playing && pageVisible ? "true" : "false"} data-motion={pageVisible ? "running" : "paused"}><div className={styles.dashboardShell}>
    <nav className={styles.dashboardHeader} aria-label="Ether Lattice navigation"><a className={styles.brand} href="/"><span>CM</span><strong>CIPHERMESH</strong></a><div className={styles.productLabel}><strong>LATTICE VISUALIZER</strong><span>ZK-REFRACTION ENABLED · VISUAL METAPHOR</span></div><div className={styles.topStatus}><b>SIMULATION</b><time>TIME: {time} UTC+8</time><span><i />STATUS</span></div><button type="button" onClick={() => { setPanelMode("stage"); setPanelOpen(true); }}>OPEN OPERATIONAL VIEW</button></nav>
    <main className={styles.dashboardMain}><TelemetryRail model={model} /><section className={styles.centerColumn}><section className={styles.latticeStage} aria-labelledby="lattice-title"><header className={styles.stageHeader}><div><p>PROTECTED INTENT PROPAGATION</p><h1 id="lattice-title">ETHER LATTICE</h1></div><span>DEMO TELEMETRY · READ-ONLY</span></header><div className={styles.scene}><LatticeTopology selectedIndex={selectedIndex} highlightedIndex={highlightedIndex} playing={playing} /><CrystalCore onOpen={() => { setPanelMode("intent"); setPanelOpen(true); }} /><ol className={styles.nodeList}>{model.stages.map((stage, index) => <LifecycleNode key={stage.id} stage={stage} index={index} active={selectedIndex === index} hovered={highlightedIndex === index} onSelect={() => selectStage(index)} onHover={(active) => setHighlightedIndex(active ? index : null)} />)}</ol></div></section><section className={styles.lifecycleControls} aria-label="Lifecycle controls"><div className={styles.sceneControls}><div><button type="button" onClick={play} disabled={playing}>PLAY</button><button type="button" onClick={() => setPlaying(false)} disabled={!playing}>PAUSE</button><button type="button" onClick={reset}>RESET</button></div><p aria-live="polite"><strong>{String(selectedStage.sequence).padStart(2, "0")} · {selectedStage.label}</strong><span>{selectedStage.summary}</span></p></div><ConstraintStrip constraints={model.constraints} highlighted={highlightedConstraints} /></section></section><RefractionLog model={model} /></main>
    <footer className={styles.performanceFooter}><div className={styles.footerMetrics}>{model.telemetry.footer.map((item) => <span key={item.label}><small>{item.label}</small><strong>{item.value}</strong></span>)}</div><div className={styles.viewModes}><small>LATTICE VIEW</small>{(["TOPOLOGY", "GEOMETRIC", "FLOW"] as const).map((mode) => <button type="button" key={mode} aria-pressed={view === mode} onClick={() => setView(mode)}>{mode}</button>)}</div></footer>
  </div>{panelOpen && <OperationalPanel model={model} stage={selectedStage} mode={panelMode} onClose={() => setPanelOpen(false)} />}</div>;
}
