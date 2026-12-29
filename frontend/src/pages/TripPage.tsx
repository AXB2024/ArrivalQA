import { useState } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import { useApi } from "../api/useApi";
import { useCan } from "../auth/AuthContext";
import { SimulatedTag } from "../components/badges";
import { LazyMap } from "../components/LazyMap";
import { ReplayPanel } from "../components/ReplayPanel";
import { Empty, ErrorNotice, Facts, Loaded, PageHeader, Panel } from "../components/ui";
import { VerdictPanel } from "../components/VerdictPanel";
import { formatCoordinate, formatDateTime, formatMetres, label } from "../lib/format";
import { combine, drawArrivalPoints, drawFootprint, drawPlace, drawRoute } from "../lib/mapLayers";
import { trackPath } from "../lib/track";
import type { DestinationDetail, Incident, RouteComputation, TripDetail, TripTrack, Validation } from "../types/api";
import type { Coordinate, Page } from "../types/common";

export function TripPage({ id }: { id: string }) {
  const trip = useApi<TripDetail>(`/trips/${id}`);
  return (
    <Loaded state={trip} what="Loading trip">
      {(data) => <TripView trip={data} />}
    </Loaded>
  );
}

function TripView({ trip }: { trip: TripDetail }) {
  const staff = useCan("view_fleet");
  const track = useApi<TripTrack>(`/trips/${trip.id}/track`);
  const verdict = useApi<Validation>(`/trips/${trip.id}/validation`);
  const destination = useApi<DestinationDetail>(trip.requested_destination_id && `/destinations/${trip.requested_destination_id}`);
  const incidents = useApi<Page<Incident>>(`/incidents?trip_id=${trip.id}`);
  const [replay, setReplay] = useState<RouteComputation | null>(null);

  const drawing = combine(
    drawFootprint(destination.data?.footprint ?? null),
    drawArrivalPoints(destination.data?.arrival_points ?? [], verdict.data?.thresholds.default_acceptance_radius_m ?? 30),
    drawRoute("track", trackPath(track.data), "Recorded GPS track"),
    drawRoute("replay", replay?.route, "Recomputed route"),
    drawPlace("origin", trip.origin),
    drawPlace("intended", trip.requested_point, "Requested point"),
    drawPlace("planned", trip.planned_endpoint),
    drawPlace("replay", replay?.modelled_stop ?? null),
    drawPlace("actual", trip.actual_arrival),
  );
  const [wholeTrip, setWholeTrip] = useState(true);
  const ends = [trip.requested_point, trip.planned_endpoint, trip.actual_arrival].filter((p): p is Coordinate => p !== null);

  return (
    <>
      <PageHeader
        title={`Trip ${trip.external_trip_id}`}
        subtitle={<span className="flex flex-wrap items-center gap-2">{trip.requested_destination_text}{trip.is_simulated && <SimulatedTag />}</span>}
      />
      <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">
          <Panel
            title="Map"
            flush
            actions={
              <button type="button" className="text-sm text-accent underline" onClick={() => setWholeTrip((whole) => !whole)}>
                {wholeTrip ? "Zoom to arrival" : "Show whole trip"}
              </button>
            }
          >
            {track.error !== null && <div className="p-4"><ErrorNotice error={track.error} onRetry={track.reload} /></div>}
            <LazyMap label="Map of the trip" {...drawing} fitTo={wholeTrip ? [trip.origin, ...ends] : ends} className="h-[28rem]" />
          </Panel>
          {verdict.data && <VerdictPanel title="Arrival verdict" validation={verdict.data} />}
          {verdict.error !== null &&
            (verdict.error instanceof ApiError && verdict.error.status === 404 ? (
              <Panel title="Arrival verdict"><Empty title="Not validated yet" /></Panel>
            ) : (
              <ErrorNotice error={verdict.error} onRetry={verdict.reload} />
            ))}
        </div>
        <div className="min-w-0 space-y-4">
          <Panel title="Details">
            <Facts
              items={[
                ["Status", label(trip.status)],
                ["Started", formatDateTime(trip.started_at)],
                ["Ended", trip.ended_at ? formatDateTime(trip.ended_at) : "–"],
                ["Software", trip.software_version],
                ["Vehicle", <span className="break-all font-mono text-xs">{trip.anonymized_vehicle_id}</span>],
                ["Origin", formatCoordinate(trip.origin)],
                ["Requested", formatCoordinate(trip.requested_point)],
                ["Planned end", trip.planned_endpoint ? formatCoordinate(trip.planned_endpoint) : "Not recorded"],
                ["Arrived", trip.actual_arrival ? formatCoordinate(trip.actual_arrival) : "Not recorded"],
                ["GPS accuracy", formatMetres(trip.arrival_accuracy_m)],
                ["GPS events", trip.event_count.toLocaleString()],
                ...(trip.simulation_label ? ([["Simulated as", label(trip.simulation_label)]] as [string, string][]) : []),
              ]}
            />
            {incidents.data && incidents.data.items.length > 0 && (
              <ul className="mt-4 space-y-1 border-t border-line pt-3 text-sm">
                {incidents.data.items.map((incident) => (
                  <li key={incident.id}>
                    <Link className="text-accent hover:underline" to={`/incidents/${incident.id}`}>
                      Incident: {label(incident.category).toLowerCase()}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          {staff && <ReplayPanel tripId={trip.id} shown={replay} onShow={setReplay} />}
        </div>
      </div>
    </>
  );
}
