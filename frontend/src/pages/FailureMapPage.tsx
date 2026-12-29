import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { useDestinations } from "../api/lookups";
import { useAllPages, useApi } from "../api/useApi";
import { SimulatedTag, StatusBadge } from "../components/badges";
import { LazyMap } from "../components/LazyMap";
import type { MapArea, MapDot, MapMarker } from "../components/MapView";
import { Button, Empty, ErrorNotice, Facts, FilterBar, Loaded, Loading, Notice, PageHeader, Panel, Select } from "../components/ui";
import { formatDate, formatDateTime, formatMetres, label, plural } from "../lib/format";
import { circlePolygon } from "../lib/geo";
import { combine, drawArrivalPoints, drawFootprint, drawGap, drawPlace, drawRoute } from "../lib/mapLayers";
import { categoryOptions, statusOptions } from "../lib/options";
import { trackPath } from "../lib/track";
import type { Cluster, ClusterDetail, ClusteringRun, DestinationDetail, Incident, TripDetail, TripTrack } from "../types/api";

const OPEN = "open";
const INCIDENT_COLOR = "#dc3c3d";
const CLUSTER_COLOR = "#9a3412";
const STATUS_CHOICES = [{ value: OPEN, label: "All open" }, ...statusOptions];

export function FailureMapPage() {
  const [params, setParams] = useSearchParams();
  const get = (key: string) => params.get(key) ?? "";
  const [status, category, destinationId] = [get("status") || OPEN, get("category"), get("destination")];
  const [incidentId, clusterId] = [get("incident"), get("cluster")];
  const set = (changes: Record<string, string>) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      for (const [key, value] of Object.entries(changes)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      return next;
    }, { replace: true });
  const selectIncident = (id: string) => set({ incident: id, cluster: "" });
  const selectCluster = (id: string) => set({ cluster: id, incident: "" });

  const [showClusters, setShowClusters] = useState(true);
  const { destinations, options } = useDestinations();
  const incidents = useAllPages<Incident>("/incidents");
  const run = useApi<ClusteringRun>("/clustering/runs/latest");
  const noRunYet = run.error instanceof ApiError && run.error.code === "CLUSTERING_RUN_NOT_FOUND";

  const visible = (incidents.data?.items ?? []).filter(
    (incident) =>
      (status === OPEN ? incident.status !== "resolved" : incident.status === status) &&
      (!category || incident.category === category) &&
      (!destinationId || incident.destination_id === destinationId),
  );
  const clusters = (run.data?.clusters ?? []).filter(
    (cluster) => (!category || cluster.category === category) && (!destinationId || cluster.destination_id === destinationId),
  );
  // From everything loaded, not only what the filters show: a link must keep working.
  const incident = incidents.data?.items.find((candidate) => candidate.id === incidentId) ?? null;
  const cluster = run.data?.clusters.find((candidate) => candidate.id === clusterId) ?? null;

  const tripPath = incident?.trip_id ? `/trips/${incident.trip_id}` : null;
  const trip = useApi<TripDetail>(tripPath);
  const track = useApi<TripTrack>(tripPath && `${tripPath}/track`);
  const focus = incident?.destination_id ?? cluster?.destination_id ?? (destinationId || null);
  const destination = useApi<DestinationDetail>(focus && `/destinations/${focus}`);

  const detail = combine(
    drawFootprint(destination.data?.footprint ?? null),
    drawArrivalPoints(destination.data?.arrival_points ?? [], 30),
    ...(incident
      ? [
          drawRoute("track", trackPath(track.data), "Recorded GPS track"),
          drawGap(incident.intended_arrival, incident.actual_arrival),
          drawPlace("origin", trip.data?.origin ?? null),
          drawPlace("intended", incident.intended_arrival),
          drawPlace("actual", incident.actual_arrival),
        ]
      : []),
  );
  const dots: MapDot[] = visible.map(({ id, actual_arrival }) => ({ id, at: actual_arrival, color: INCIDENT_COLOR, selected: id === incidentId }));
  const clusterMarkers: MapMarker[] = !showClusters
    ? []
    : clusters.map((c) => ({
        id: c.id,
        at: c.centroid,
        symbol: String(c.incident_count),
        color: CLUSTER_COLOR,
        size: 34,
        selected: c.id === clusterId,
        title: `${c.destination_name ?? "Unknown destination"}: ${c.incident_count} incidents, ${label(c.category).toLowerCase()}`,
        onSelect: () => selectCluster(c.id),
      }));
  const clusterAreas: MapArea[] = !showClusters
    ? []
    : clusters.map((c) => ({ id: c.id, color: CLUSTER_COLOR, geometry: circlePolygon(c.centroid, Math.max(c.radius_m, 5)) }));
  const places: MapMarker[] = focus
    ? []
    : destinations.map((d) => ({ id: `place:${d.id}`, at: d.location, symbol: "H", color: "#1b64be", size: 20, title: `Destination: ${d.name}`, onSelect: () => set({ destination: d.id, incident: "", cluster: "" }) }));

  const fitTo = incident
    ? [incident.intended_arrival, incident.actual_arrival]
    : cluster
      ? circleCorners(cluster)
      : destinationId && destination.data
        ? destination.data.arrival_points.map((point) => point.location)
        : destinations.map((d) => d.location);
  const truncated = incidents.data !== null && incidents.data.total > incidents.data.items.length;

  return (
    <>
      <PageHeader title="Failure map" subtitle="Where cars actually stopped when navigation went wrong. Select a point or a cluster to inspect it." />
      <FilterBar>
        <Select label="Status" options={STATUS_CHOICES} value={status} onChange={(v) => set({ status: v === OPEN ? "" : v })} />
        <Select label="Failure" placeholder="Any" options={categoryOptions} value={category} onChange={(v) => set({ category: v })} />
        <Select label="Destination" placeholder="Any" options={options} value={destinationId} onChange={(v) => set({ destination: v, incident: "", cluster: "" })} />
        <label className="flex items-center gap-2 pb-2 text-sm">
          <input type="checkbox" checked={showClusters} onChange={(event) => setShowClusters(event.target.checked)} />
          Show clusters
        </label>
      </FilterBar>
      <div className="space-y-4">
        {incidents.error !== null && <ErrorNotice error={incidents.error} onRetry={incidents.reload} />}
        {run.error !== null && !noRunYet && <ErrorNotice error={run.error} onRetry={run.reload} />}
        {truncated && <Notice>Showing the newest {incidents.data?.items.length} of {incidents.data?.total} incidents.</Notice>}
        <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
          <Panel flush>
            <LazyMap
              label="Map of navigation failures"
              markers={[...places, ...detail.markers, ...clusterMarkers]}
              dots={dots}
              lines={detail.lines}
              areas={[...detail.areas, ...clusterAreas]}
              legend={[
                { symbol: "", shape: "dot", color: INCIDENT_COLOR, text: "Incident (actual arrival)" },
                ...(showClusters ? [{ symbol: "n", color: CLUSTER_COLOR, text: "Cluster and its incident count" }] : []),
                ...(places.length ? [{ symbol: "H", color: "#1b64be", text: "Destination" }] : []),
                ...detail.legend,
              ]}
              fitTo={fitTo}
              onDotSelect={selectIncident}
              className="h-[34rem]"
            />
          </Panel>
          <div className="min-w-0 space-y-4">
            {incident ? (
              <IncidentCard incident={incident} onClose={() => set({ incident: "" })} />
            ) : cluster ? (
              <ClusterCard cluster={cluster} onSelect={selectIncident} onClose={() => set({ cluster: "" })} />
            ) : (
              <Panel title={incidents.data ? plural(visible.length, "incident") : "Incidents"} flush>
                {incidents.loading ? (
                  <Loading what="Loading incidents" />
                ) : visible.length === 0 ? (
                  <Empty title="No incidents match">Change or clear a filter to see more.</Empty>
                ) : (
                  <ul className="max-h-[36rem] divide-y divide-line overflow-y-auto">
                    {visible.map((candidate) => (
                      <li key={candidate.id}>
                        <button type="button" onClick={() => selectIncident(candidate.id)} className="w-full px-4 py-2.5 text-left text-sm hover:bg-canvas">
                          {candidate.intended_destination_text}
                          <span className="block text-xs text-muted">
                            {label(candidate.category)}, {formatDate(candidate.occurred_at)}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

const circleCorners = (cluster: Cluster) =>
  circlePolygon(cluster.centroid, Math.max(cluster.radius_m, 40), 4).coordinates[0]!.map(([lon, lat]) => ({ lon: lon!, lat: lat! }));

function IncidentCard({ incident, onClose }: { incident: Incident; onClose: () => void }) {
  return (
    <Panel title="Selected incident" actions={<Button onClick={onClose}>Close</Button>}>
      <p className="mb-3 font-medium">{incident.intended_destination_text}</p>
      <Facts
        items={[
          ["Status", <StatusBadge status={incident.status} />],
          ["Failure", label(incident.category)],
          ["Occurred", formatDateTime(incident.occurred_at)],
          ["Software", incident.software_version],
          ["Vehicle", label(incident.vehicle_model)],
          ["Source", <span className="flex flex-wrap items-center gap-2">{label(incident.source)}{incident.is_simulated && <SimulatedTag />}</span>],
        ]}
      />
      <p className="mt-3 text-sm">{incident.description}</p>
      <p className="mt-4 text-sm">
        <Link className="text-accent underline" to={`/incidents/${incident.id}`}>Open incident</Link>
      </p>
    </Panel>
  );
}

function ClusterCard({ cluster, onSelect, onClose }: { cluster: Cluster; onSelect: (id: string) => void; onClose: () => void }) {
  const detail = useApi<ClusterDetail>(`/clusters/${cluster.id}`);
  return (
    <Panel title="Selected cluster" actions={<Button onClick={onClose}>Close</Button>}>
      <p className="mb-3 font-medium">{cluster.destination_name ?? "Unknown destination"}</p>
      <Facts
        items={[
          ["Failure", label(cluster.category)],
          ["Incidents", cluster.incident_count],
          ["Vehicles", cluster.affected_vehicle_count],
          ["Versions", cluster.affected_software_versions.join(", ")],
          ["First", formatDate(cluster.first_occurred_at)],
          ["Most recent", formatDate(cluster.last_occurred_at)],
          ["Radius", formatMetres(cluster.radius_m)],
        ]}
      />
      <h3 className="mb-1 mt-4 border-t border-line pt-3 text-xs font-medium text-muted">Incidents in this cluster</h3>
      <Loaded state={detail} what="Loading incidents">
        {(data) => (
          <ul className="max-h-64 divide-y divide-line overflow-y-auto text-sm">
            {data.members.map((member) => (
              <li key={member.incident_id}>
                <button type="button" onClick={() => onSelect(member.incident_id)} className="flex w-full items-center justify-between gap-2 py-2 text-left hover:bg-canvas">
                  <span>
                    {formatDate(member.occurred_at)}
                    <span className="block text-xs text-muted">{member.software_version}</span>
                  </span>
                  <StatusBadge status={member.status} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
    </Panel>
  );
}
