import type { ReactNode } from "react";

import { label } from "../lib/format";
import type { IncidentStatus, ValidationOutcome } from "../types/common";
import type { RegressionChange } from "../types/api";

type Tone = "good" | "alternate" | "critical" | "warning" | "neutral";

const DOT: Record<Tone, string> = {
  good: "bg-good",
  alternate: "bg-alternate",
  critical: "bg-critical",
  warning: "bg-warning",
  neutral: "bg-neutral",
};

/** A coloured dot next to a word: the word carries the meaning. */
export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-sm">
      <span aria-hidden className={`size-2 shrink-0 rounded-full ${DOT[tone]}`} />
      {children}
    </span>
  );
}

const OUTCOMES: Record<ValidationOutcome, [Tone, string]> = {
  success: ["good", "Successful arrival"],
  acceptable_alternate: ["alternate", "Acceptable alternate"],
  incorrect: ["critical", "Incorrect arrival"],
  unknown: ["neutral", "Unknown"],
};

export function OutcomeBadge({ outcome }: { outcome: ValidationOutcome }) {
  const [tone, text] = OUTCOMES[outcome];
  return <Badge tone={tone}>{text}</Badge>;
}

const STATUSES: Record<IncidentStatus, Tone> = {
  reported: "neutral",
  under_investigation: "warning",
  confirmed: "critical",
  pending_validation: "alternate",
  resolved: "good",
};

export function StatusBadge({ status }: { status: IncidentStatus }) {
  return <Badge tone={STATUSES[status]}>{label(status)}</Badge>;
}

const CHANGES: Record<RegressionChange, [Tone, string]> = {
  new_failure: ["critical", "New failure"],
  resolved_failure: ["good", "Resolved failure"],
  unchanged: ["neutral", "Unchanged"],
};

export function ChangeBadge({ change }: { change: RegressionChange }) {
  const [tone, text] = CHANGES[change];
  return <Badge tone={tone}>{text}</Badge>;
}

export function PassBadge({ passed }: { passed: boolean }) {
  return <Badge tone={passed ? "good" : "critical"}>{passed ? "Pass" : "Fail"}</Badge>;
}

export function SimulatedTag() {
  return (
    <span className="whitespace-nowrap rounded border border-line-strong px-1.5 py-0.5 text-xs text-muted" title="Produced by the vehicle simulator, not a real vehicle">
      Simulated
    </span>
  );
}
