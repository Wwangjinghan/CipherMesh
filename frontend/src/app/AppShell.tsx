import { useEffect, useState } from "react";

import { EtherLatticePage } from "../EtherLattice";
import { StrategicArena } from "../StrategicArena";
import { PrivateNegotiation } from "../PrivateNegotiation";
import { PrivateSettlementWorkspace } from "../private-settlement/PrivateSettlementWorkspace";
import {
  Approval,
  CreateTask,
  Evaluation,
  Netting,
  Overview,
  PrivacyDisclosure,
  TaskDetail,
  ZKProof,
} from "../pages/OperatorPages";
import { NAV, navigate, routeFromPath, type Route } from "./router";


function isActive(route: Route, path: string): boolean {
  return (route.page === "overview" && path === "/") || route.page === path.slice(1);
}


export function AppShell() {
  const [route, setRoute] = useState<Route>(() => routeFromPath(window.location.pathname));
  useEffect(() => {
    const update = () => setRoute(routeFromPath(window.location.pathname));
    window.addEventListener("popstate", update);
    return () => window.removeEventListener("popstate", update);
  }, []);

  if (route.page === "ether-lattice") return <EtherLatticePage />;

  return <div className="shell"><aside><div className="brand"><div className="brand-mark">CM</div><div><strong>CipherMesh</strong><span>Operator Console</span></div></div>
    <nav>{NAV.map(([path, label, icon]) => <button key={path} className={isActive(route, path) ? "active" : ""} onClick={() => navigate(path)}><span>{icon}</span>{label}</button>)}</nav>
    <div className="safety"><span className="safety-dot" />Demo environment<small>Test assets</small></div>
  </aside><div className="content">
    {route.page === "overview" && <Overview />}{route.page === "create" && <CreateTask />}
    {route.page === "task" && <TaskDetail taskId={route.taskId} />}{route.page === "approval" && <Approval taskId={route.taskId} />}
    {route.page === "netting" && <Netting batchId={route.batchId} />}{route.page === "privacy" && <PrivacyDisclosure />}
    {route.page === "private-negotiation" && <PrivateNegotiation sessionId={route.sessionId} />}
    {route.page === "strategic" && <StrategicArena />}
    {route.page === "private-settlement" && <PrivateSettlementWorkspace />}
    {route.page === "evaluation" && <Evaluation />}{route.page === "zk" && <ZKProof />}
  </div></div>;
}
