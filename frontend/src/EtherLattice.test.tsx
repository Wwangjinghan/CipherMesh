import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App, routeFromPath } from "./App";
import { EtherLatticePage } from "./EtherLattice";
import latticeStyles from "./ether-lattice/EtherLatticeDashboard.module.css";
import latticeCss from "./ether-lattice/EtherLatticeDashboard.module.css?raw";

describe("Ether Lattice isolated presentation layer", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/experiments/ether-lattice");
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("is independently routable, renders six stages, and performs no network requests", () => {
    const fetchMock = vi.fn();
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", fetchMock);

    expect(routeFromPath("/experiments/ether-lattice")).toEqual({ page: "ether-lattice" });
    render(<App />);

    expect(screen.getByRole("heading", { name: "ETHER LATTICE" })).toBeInTheDocument();
    expect(screen.queryByText("Autonomy, without surrendering control.")).not.toBeInTheDocument();
    for (const stage of ["Sign", "Propose", "Commit", "Validate", "Allocate", "Settle"]) {
      expect(screen.getByRole("button", { name: new RegExp(`\\d\\. ${stage}\\.`) })).toBeInTheDocument();
    }
    expect(screen.getByText("SIMULATION")).toBeInTheDocument();
    expect(screen.getByText(/TIME: \d{2}:\d{2}:\d{2} UTC\+8/)).toBeInTheDocument();
    expect(screen.getByText("14:37:28 UTC+8")).toBeInTheDocument();
    expect(screen.getByText("DEMO TELEMETRY · READ-ONLY")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /CIPHERMESH/ })).toHaveAttribute("href", "/");
    expect(screen.getByRole("button", { name: "OPEN OPERATIONAL VIEW" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NETWORK HEALTH" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "REFRACTION LOG · LIVE FEED" })).toBeInTheDocument();
    expect(screen.getByText("NODES ONLINE")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Overview" })).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("opens precise stage and intent data without exposing an execution action", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<EtherLatticePage />);

    fireEvent.click(screen.getByRole("button", { name: /5\. Allocate\. PENDING/ }));
    const stagePanel = screen.getByRole("dialog");
    expect(screen.queryByRole("button", { name: "Close operational view backdrop" })).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("hidden");
    expect(within(stagePanel).getByLabelText("Operational drawer content")).toBeInTheDocument();
    expect(within(stagePanel).getByRole("heading", { name: "5. Allocate" })).toBeInTheDocument();
    expect(within(stagePanel).getByText(/Waiting for deterministic validation to complete/)).toBeInTheDocument();
    for (const constraint of ["Authorization", "Funding", "Freshness", "Compliance", "Settlement Feasibility"]) {
      expect(within(stagePanel).getAllByText(constraint).length).toBeGreaterThan(0);
    }
    expect(within(stagePanel).getByText("Signed Policy")).toBeInTheDocument();
    expect(within(stagePanel).getByText("Execution Evidence")).toBeInTheDocument();
    expect(within(stagePanel).getByText("Signed Policy").closest("details")).not.toHaveAttribute("open");
    expect(within(stagePanel).getByText("Execution Evidence").closest("details")).not.toHaveAttribute("open");
    expect(within(stagePanel).queryByRole("button", { name: /execute|settle|sign/i })).not.toBeInTheDocument();
    fireEvent.click(within(stagePanel).getByRole("button", { name: "Close operational view" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("");

    fireEvent.click(screen.getByRole("button", { name: "Open complete intent summary" }));
    const intentPanel = screen.getByRole("dialog");
    expect(within(intentPanel).getByRole("heading", { name: "INT-ETHER-017" })).toBeInTheDocument();
    fireEvent.click(within(intentPanel).getByText("Complete Intent Summary"));
    expect(within(intentPanel).getByText("agent-b-principal")).toBeInTheDocument();
    expect(within(intentPanel).getByText("20 BTC residual BUY")).toBeInTheDocument();
    expect(within(intentPanel).getByText(/Max 40 bps.*PARTIAL_OK/)).toBeInTheDocument();
    expect(within(intentPanel).getByText(/isolated from signing, settlement, wallet, and execution systems/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("resets only the drawer body on stage change and closes with Escape", () => {
    render(<EtherLatticePage />);
    fireEvent.click(screen.getByRole("button", { name: /5\. Allocate\. PENDING/ }));
    const drawerBody = screen.getByLabelText("Operational drawer content");
    drawerBody.scrollTop = 240;

    fireEvent.click(screen.getByRole("button", { name: /2\. Propose\. COMPLETE/ }));
    expect(drawerBody.scrollTop).toBe(0);
    expect(screen.getByRole("heading", { name: "2. Propose" })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe("");
  });

  it("highlights the hovered stage constraints", () => {
    const { container } = render(<EtherLatticePage />);
    fireEvent.click(screen.getByRole("button", { name: "RESET" }));
    const propose = screen.getByRole("button", { name: /2\. Propose\./ });
    fireEvent.mouseEnter(propose);

    expect(container.querySelector('[data-constraint-id="funding"]')).toHaveClass(latticeStyles.constraintHighlighted);
    expect(container.querySelector('[data-constraint-id="freshness"]')).toHaveClass(latticeStyles.constraintHighlighted);
    expect(container.querySelector('[data-constraint-id="authorization"]')).not.toHaveClass(latticeStyles.constraintHighlighted);
    fireEvent.mouseLeave(propose);
    expect(container.querySelector('[data-constraint-id="authorization"]')).toHaveClass(latticeStyles.constraintHighlighted);
  });

  it("plays, pauses, and resets the deterministic lifecycle sequence", () => {
    vi.useFakeTimers();
    render(<EtherLatticePage />);
    const sign = screen.getByRole("button", { name: /1\. Sign\./ });
    const propose = screen.getByRole("button", { name: /2\. Propose\./ });

    fireEvent.click(screen.getByRole("button", { name: "PLAY" }));
    expect(sign).toHaveAttribute("aria-pressed", "true");
    act(() => vi.advanceTimersByTime(1100));
    expect(propose).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: "PAUSE" }));
    act(() => vi.advanceTimersByTime(2200));
    expect(propose).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "RESET" }));
    expect(sign).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps the experiment responsive and information-complete under reduced motion", () => {
    expect(latticeCss).toMatch(/min-height:\s*100svh/);
    expect(latticeCss).toMatch(/@media\(max-width:560px\)/);
    expect(latticeCss).toMatch(/@media\(prefers-reduced-motion:reduce\)/);
    expect(latticeCss).toMatch(/animation:\s*none\s*!important/);
    expect(latticeCss).not.toMatch(/min-width:\s*\d{4}px/);
    expect(latticeCss).not.toMatch(/drawerBackdrop/);
    expect(latticeCss).toMatch(/\.drawerBody\{[^}]*overflow-y:auto/);
    expect(latticeCss).toMatch(/\.operationalPanel\{[^}]*grid-template-rows:auto minmax\(0,1fr\)[^}]*overflow:hidden/);
    expect(latticeCss).toMatch(/\.dashboardShell\s*\{[^}]*grid-template-rows:\s*auto minmax\(0,\s*1fr\) auto/);
    expect(latticeCss).toMatch(/\.centerColumn\s*\{[^}]*grid-template-rows:\s*minmax\(0,1fr\) auto[^}]*overflow:\s*hidden/);
    expect(latticeCss).toMatch(/\.leftTelemetry, \.rightTelemetry\s*\{[^}]*overflow-y:\s*auto[^}]*padding:[^;]*12px/);
    expect(latticeCss).toMatch(/\.performanceFooter\s*\{[^}]*position:relative[^}]*grid-row:3[^}]*z-index:auto/);
    expect(latticeCss).not.toMatch(/\.performanceFooter\s*\{[^}]*(?:position:(?:fixed|absolute|sticky)|bottom:\s*0)/);

    render(<EtherLatticePage />);
    expect(screen.getByText(/Private Matching and Policy ZK are not current capabilities/)).toBeInTheDocument();
    expect(screen.getByText(/RESEARCH PREVIEW/)).toBeInTheDocument();
    expect(document.querySelector('svg[viewBox="0 0 640 450"]')).toHaveAttribute("preserveAspectRatio", "xMidYMid meet");
    expect(screen.getByText("Settlement Feasibility")).toBeInTheDocument();
  });
});
