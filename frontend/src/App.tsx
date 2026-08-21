/** Stable public frontend entry; implementation is split by responsibility. */

export { AppShell as App } from "./app/AppShell";
export { routeFromPath } from "./app/router";
export { STATUS_LABELS } from "./shared/components";
export {
  approvalTiming,
  formatExpiry,
  formatQuantity,
  formatRatioAsPercent,
  orderedEvents,
  sanitiseForDisplay,
  validateDeterministicSeed,
} from "./shared/formatters";
