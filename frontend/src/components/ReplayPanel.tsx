import { useState } from "react";

import { apiPost } from "../api/client";
import { useAllPages, useApi } from "../api/useApi";
import { useCan } from "../auth/AuthContext";
import { formatDateTime, formatDuration, formatMetres, label } from "../lib/format";
import type { Replay, RouteComputation, RoutingConfiguration } from "../types/api";
import type { Page } from "../types/common";
import { OutcomeBadge } from "./badges";
import { Button, ErrorNotice, Panel, Select } from "./ui";

const describe = ({ name, version }: { name: string; version: string }) => `${name} ${version}`;

/** Recompute the trip's route with a routing configuration. The parent draws whichever
 * route is shown, separately from the recorded track. */
export function ReplayPanel({ tripId, shown, onShow }: { tripId: string; shown: RouteComputation | null; onShow: (route: RouteComputation | null) => void }) {
  const canReplay = useCan("manage_incidents");
  const configurations = useAllPages<RoutingConfiguration>("/routing/configurations");
  const earlier = useApi<Page<RouteComputation>>(`/trips/${tripId}/replays?page_size=10`);
  const [choice, setChoice] = useState("");
  const [result, setResult] = useState<Replay | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const options = (configurations.data?.items ?? []).map((c) => ({ value: c.id, label: `${describe(c)} (${c.engine === "fixture" ? "simulated" : "Valhalla"})` }));
  const selected = choice || (options[0]?.value ?? "");

  const replay = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const next = await apiPost<Replay>(`/trips/${tripId}/replays`, { routing_configuration_id: selected });
      setResult(next);
      onShow(next.computation.route ? next.computation : null);
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
      earlier.reload(); // failed attempts are recorded too
    }
  };

  return (
    <Panel title="Route replay">
      <p className="mb-3 text-sm text-muted">
        Routes from the trip's origin to the requested point again. This is a new calculation, not what the car drove.
      </p>
      {canReplay && (
        <div className="space-y-3">
          <Select label="Routing configuration" options={options} value={selected} onChange={setChoice} disabled={options.length === 0} hint={configurations.data?.items.length === 0 ? "None yet. Run make seed-regression to add some." : undefined} />
          <Button variant="primary" busy={busy} disabled={!selected} onClick={() => void replay()}>
            {busy ? "Routing…" : "Recompute route"}
          </Button>
        </div>
      )}
      <div aria-live="polite" className="mt-3 space-y-3 text-sm empty:hidden">
        {error !== null && <ErrorNotice error={error} />}
        {result?.assessment && (
          <div className="rounded-md border border-line p-3">
            <OutcomeBadge outcome={result.assessment.outcome} />
            <p className="mt-1">{result.assessment.explanation}</p>
          </div>
        )}
        {result && !result.assessment && <p>No route exists between these points with this configuration.</p>}
      </div>
      {earlier.error !== null && <ErrorNotice error={earlier.error} onRetry={earlier.reload} />}
      {earlier.data && earlier.data.items.length > 0 && (
        <div className="mt-4 border-t border-line pt-3">
          <h3 className="mb-1 text-xs font-medium text-muted">Computed routes</h3>
          <ul className="divide-y divide-line text-sm">
            {earlier.data.items.map((route) => (
              <li key={route.id} className="flex items-center justify-between gap-3 py-2">
                <span className="min-w-0">
                  {describe(route.routing_configuration)}
                  <span className="block text-xs text-muted">
                    {route.status === "ok" ? `${formatMetres(route.distance_m)}, ${formatDuration(route.duration_s)}` : label(route.status)}
                    {" · "}
                    {formatDateTime(route.computed_at)}
                    {route.map_data_version && ` · map ${route.map_data_version.slice(0, 24)}`}
                  </span>
                </span>
                {route.route && (
                  <Button aria-pressed={shown?.id === route.id} onClick={() => onShow(shown?.id === route.id ? null : route)}>
                    {shown?.id === route.id ? "Hide" : "Show"}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}
