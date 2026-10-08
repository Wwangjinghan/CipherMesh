export type Route =
  | { page: "overview" }
  | { page: "create" }
  | { page: "evaluation" }
  | { page: "zk" }
  | { page: "netting"; batchId?: string }
  | { page: "private-negotiation"; sessionId?: string }
  | { page: "strategic" }
  | { page: "privacy" }
  | { page: "ether-lattice" }
  | { page: "private-settlement" }
  | { page: "task"; taskId: string }
  | { page: "approval"; taskId: string };

export const NAV = [
  ["/", "Overview", "O"],
  ["/private-negotiation", "Private negotiation", "P"],
  ["/create", "Create task", "+"],
  ["/netting", "Legacy netting", "N"],
  ["/strategic", "Strategic arena", "S"],
  ["/privacy", "Privacy", "P"],
  ["/evaluation", "Evaluation", "E"],
  ["/zk", "Proof boundary", "Z"],
  ["/private-settlement", "Private settlement", "₿"],
] as const;

export function routeFromPath(pathname: string): Route {
  const parts = pathname.split("/").filter(Boolean);
  if (parts[0] === "tasks" && parts[1] && parts[2] === "approval") {
    return { page: "approval", taskId: parts[1] };
  }
  if (parts[0] === "tasks" && parts[1]) return { page: "task", taskId: parts[1] };
  if (parts[0] === "netting") return { page: "netting", batchId: parts[1] };
  if (parts[0] === "private-negotiation") return { page: "private-negotiation", sessionId: parts[1] };
  if (parts[0] === "strategic") return { page: "strategic" };
  if (parts[0] === "privacy") return { page: "privacy" };
  if (parts[0] === "private-settlement") return { page: "private-settlement" };
  if (parts[0] === "experiments" && parts[1] === "ether-lattice") return { page: "ether-lattice" };
  if (parts[0] === "create") return { page: "create" };
  if (parts[0] === "evaluation") return { page: "evaluation" };
  if (parts[0] === "zk") return { page: "zk" };
  return { page: "overview" };
}

export function navigate(path: string) {
  window.history.pushState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}
