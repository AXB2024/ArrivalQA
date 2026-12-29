import { formatMetres, label } from "../lib/format";
import type { Validation } from "../types/api";
import { OutcomeBadge } from "./badges";
import { DataTable } from "./DataTable";
import { Facts, Panel } from "./ui";

export function VerdictPanel({ title, validation }: { title: string; validation: Validation }) {
  const { metrics } = validation;
  return (
    <Panel title={title} actions={<OutcomeBadge outcome={validation.outcome} />}>
      <p className="max-w-prose text-sm">{validation.explanation}</p>
      <details className="mt-3 text-sm">
        <summary className="text-accent">Measurements and rule</summary>
        <div className="mt-3 space-y-4">
          <Facts
            items={[
              ["Rule", label(validation.reason_code)],
              ["Cause", validation.attribution ? label(validation.attribution) : "–"],
              ["GPS accuracy", formatMetres(metrics.arrival_accuracy_m)],
              ["Planned to actual", formatMetres(metrics.planned_to_actual_m)],
              ["Requested to actual", formatMetres(metrics.requested_to_actual_m)],
              ["Engine", `${validation.engine_version}, thresholds ${validation.thresholds_hash.slice(0, 8)}`],
            ]}
          />
          {metrics.points.length > 0 && (
            <div className="rounded-md border border-line">
              <DataTable
                caption="Distance from the stop to each arrival point"
                rows={metrics.points}
                rowKey={(point) => point.id}
                columns={[
                  { header: "Arrival point", cell: (point) => point.label },
                  { header: "Counts as", cell: (point) => (point.is_primary ? "Primary" : point.is_acceptable ? "Acceptable" : "Wrong place") },
                  { header: "Distance", align: "right", cell: (point) => formatMetres(point.actual_distance_m) },
                  { header: "Radius", align: "right", cell: (point) => formatMetres(point.radius_m) },
                  { header: "Across street", cell: (point) => (point.actual_crosses_frontage === null ? "–" : point.actual_crosses_frontage ? "Yes" : "No") },
                ]}
              />
            </div>
          )}
        </div>
      </details>
    </Panel>
  );
}
