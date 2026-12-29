import { useState } from "react";
import { Link } from "react-router-dom";

import { useEngineers } from "../api/lookups";
import { useApi } from "../api/useApi";
import { useCan, useUser } from "../auth/AuthContext";
import { SimulatedTag, StatusBadge } from "../components/badges";
import { CreateTestForm } from "../components/CreateTestForm";
import { IncidentActions } from "../components/IncidentActions";
import { LazyMap } from "../components/LazyMap";
import { ReplayPanel } from "../components/ReplayPanel";
import { Button, Facts, Loaded, Notice, PageHeader, Panel } from "../components/ui";
import { VerdictPanel } from "../components/VerdictPanel";
import { formatCoordinate, formatDateTime, label } from "../lib/format";
import { combine, drawArrivalPoints, drawFootprint, drawGap, drawPlace, drawRoute } from "../lib/mapLayers";
import { trackPath } from "../lib/track";
import type { DestinationDetail, Engineer, IncidentDetail, IncidentHistoryEntry, RouteComputation, TripDetail, TripTrack } from "../types/api";

export function IncidentPage({ id }: { id: string }) {
  const incident = useApi<IncidentDetail>(`/incidents/${id}`);
  return (
    <Loaded state={incident} what="Loading incident">
      {(data) => <IncidentView incident={data} onChanged={incident.reload} />}
    </Loaded>
  );
}

function IncidentView({ incident, onChanged }: { incident: IncidentDetail; onChanged: () => void }) {
  const staff = useCan("view_fleet");
  const engineer = useCan("manage_incidents");
  const qa = useCan("run_regressions");
  const engineers = useEngineers();
  const trip = useApi<TripDetail>(incident.trip_id && `/trips/${incident.trip_id}`);
  const track = useApi<TripTrack>(incident.trip_id && `/trips/${incident.trip_id}/track`);
  const destination = useApi<DestinationDetail>(incident.destination_id && `/destinations/${incident.destination_id}`);
  const [replay, setReplay] = useState<RouteComputation | null>(null);
  const [creatingTest, setCreatingTest] = useState(false);
  const [createdTest, setCreatedTest] = useState<string | null>(null);
  const [wholeTrip, setWholeTrip] = useState(false);

  const verdict = incident.validation ?? incident.trip_validation;
  const drawing = combine(
    drawFootprint(destination.data?.footprint ?? null),
    drawArrivalPoints(destination.data?.arrival_points ?? [], verdict?.thresholds.default_acceptance_radius_m ?? 30),
    drawRoute("track", trackPath(track.data), "Recorded GPS track"),
    drawRoute("replay", replay?.route, "Recomputed route"),
    drawGap(incident.intended_arrival, incident.actual_arrival),
    drawPlace("origin", trip.data?.origin ?? null),
    drawPlace("intended", incident.intended_arrival),
    drawPlace("planned", trip.data?.planned_endpoint ?? null),
    drawPlace("replay", replay?.modelled_stop ?? null),
    drawPlace("actual", incident.actual_arrival),
  );
  const arrival = [incident.intended_arrival, incident.actual_arrival];

  return (
    <>
      <PageHeader
        title={incident.intended_destination_text}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StatusBadge status={incident.status} />
            <span>{label(incident.category)}</span>
            {incident.is_simulated && <SimulatedTag />}
          </span>
        }
        actions={qa && <Button onClick={() => setCreatingTest(true)}>Create regression test</Button>}
      />
      {createdTest && (
        <div className="mb-4">
          <Notice>
            Created “{createdTest}”. <Link className="text-accent underline" to="/regression?tab=tests">See regression tests</Link>
          </Notice>
        </div>
      )}
      {creatingTest && (
        <CreateTestForm
          incident={incident}
          onClose={() => setCreatingTest(false)}
          onCreated={(test) => {
            setCreatingTest(false);
            setCreatedTest(test.name);
          }}
        />
      )}
      <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">
          <Panel
            title="Map"
            flush
            actions={
              trip.data && (
                <button type="button" className="text-sm text-accent underline" onClick={() => setWholeTrip((whole) => !whole)}>
                  {wholeTrip ? "Zoom to arrival" : "Show whole trip"}
                </button>
              )
            }
          >
            <LazyMap label="Map of the incident" {...drawing} fitTo={wholeTrip && trip.data ? [trip.data.origin, ...arrival] : arrival} className="h-[28rem]" />
          </Panel>
          {/* An auto-detected incident's description is the trip verdict's explanation. */}
          {incident.description !== incident.trip_validation?.explanation && (
            <Panel title="Description">
              <p className="max-w-prose whitespace-pre-wrap text-sm">{incident.description}</p>
            </Panel>
          )}
          {incident.validation && <VerdictPanel title="Verdict on this report" validation={incident.validation} />}
          {incident.trip_validation && <VerdictPanel title="Verdict on the trip" validation={incident.trip_validation} />}
        </div>
        <div className="min-w-0 space-y-4">
          {engineer && <IncidentActions incident={incident} engineers={engineers} onChanged={onChanged} />}
          <Panel title="Details">
            <Facts
              items={[
                ["Occurred", formatDateTime(incident.occurred_at)],
                ["Source", label(incident.source)],
                ["Vehicle", label(incident.vehicle_model)],
                ["Software", incident.software_version],
                ["Intended", formatCoordinate(incident.intended_arrival)],
                ["Actual", formatCoordinate(incident.actual_arrival)],
                ...(incident.resolution_reason ? ([["Resolution", label(incident.resolution_reason)]] as [string, string][]) : []),
                ...(staff ? ([["Assigned to", engineers.find((e) => e.id === incident.assigned_to)?.full_name ?? (incident.assigned_to ? "An engineer" : "Nobody")]] as [string, string][]) : []),
              ]}
            />
            {incident.trip_id && (
              <p className="mt-4 border-t border-line pt-3 text-sm">
                <Link className="text-accent hover:underline" to={`/trips/${incident.trip_id}`}>Open the trip</Link>
              </p>
            )}
          </Panel>
          <Panel title="Status history">
            <History incident={incident} engineers={engineers} />
          </Panel>
          {staff && incident.trip_id && <ReplayPanel tripId={incident.trip_id} shown={replay} onShow={setReplay} />}
        </div>
      </div>
    </>
  );
}

function History({ incident, engineers }: { incident: IncidentDetail; engineers: Engineer[] }) {
  const user = useUser();
  const who = (entry: IncidentHistoryEntry) => {
    if (entry.changed_by === null) return "Automatic detection";
    if (entry.changed_by === user.id) return "You";
    const engineer = engineers.find((candidate) => candidate.id === entry.changed_by);
    return engineer?.full_name ?? (entry.changed_by === incident.reporter_id ? "Vehicle owner" : "An engineer");
  };
  return (
    <ol className="space-y-4 text-sm">
      {[...incident.history].reverse().map((entry) => (
        <li key={entry.id}>
          <StatusBadge status={entry.to_status} />
          <p className="text-xs text-muted">
            {who(entry)}, {formatDateTime(entry.changed_at)}
          </p>
          {entry.note && <p className="mt-1 whitespace-pre-wrap">{entry.note}</p>}
        </li>
      ))}
    </ol>
  );
}
