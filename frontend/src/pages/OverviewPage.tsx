import { useState } from "react";
import { Link } from "react-router-dom";

import { apiPost, withQuery } from "../api/client";
import { useApi } from "../api/useApi";
import { useCan } from "../auth/AuthContext";
import { StatusBadge } from "../components/badges";
import { DataTable } from "../components/DataTable";
import { Button, Empty, ErrorNotice, FilterBar, Loaded, PageHeader, Panel, Select } from "../components/ui";
import { formatAge, formatDate, formatRate, label, plural } from "../lib/format";
import { incidentStatuses } from "../lib/options";
import { useFilters } from "../lib/useFilters";
import type { ArrivalCounts, ClusteringRun, ClusteringRunResult, Overview, VersionArrivals } from "../types/api";
import { ApiError } from "../api/client";

const PERIODS = [
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
];
const DATA = [
  { value: "true", label: "Simulated only" },
  { value: "false", label: "Real only" },
];

/** Midnight, so the address of the request stays the same all day. */
function daysAgo(days: string): string | null {
  if (!days) return null;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - Number(days));
  return start.toISOString();
}

export function OverviewPage() {
  const { values, setFilter } = useFilters(["days", "simulated"]);
  const overview = useApi<Overview>(
    withQuery("/analytics/overview", { period_from: daysAgo(values.days), is_simulated: values.simulated }),
    { keepPrevious: true },
  );
  return (
    <>
      <PageHeader title="Overview" subtitle="How reliably trips end where the driver meant to go." />
      <FilterBar>
        <Select label="Period" placeholder="All time" options={PERIODS} value={values.days} onChange={(v) => setFilter("days", v)} />
        <Select label="Data" placeholder="Simulated and real" options={DATA} value={values.simulated} onChange={(v) => setFilter("simulated", v)} />
      </FilterBar>
      <div className="space-y-4">
        <Loaded state={overview} what="Loading metrics">
          {(data) => (
            <div className="space-y-4">
              <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
                <ArrivalsPanel arrivals={data.arrivals} definition={data.failure_rate_definition} />
                <IncidentsPanel incidents={data.incidents} />
              </div>
              <Panel title="Failure rate by software version" flush>
                {data.by_software_version.length === 0 ? (
                  <Empty title="No completed trips in this period" />
                ) : (
                  <VersionTable versions={data.by_software_version} />
                )}
              </Panel>
            </div>
          )}
        </Loaded>
        <ClustersPanel />
      </div>
    </>
  );
}

function ArrivalsPanel({ arrivals, definition }: { arrivals: ArrivalCounts; definition: string }) {
  return (
    <Panel title="Arrivals">
      <div className="grid gap-6 sm:grid-cols-[15rem_1fr]">
        <div>
          <p className="text-sm text-muted">Navigation failure rate</p>
          <p className="text-5xl font-semibold tracking-tight">{formatRate(arrivals.failure_rate)}</p>
          <p className="mt-1 text-sm">
            {arrivals.failed.toLocaleString()} failed of {plural(arrivals.judged_trips, "judged trip")}
          </p>
        </div>
        <dl className="grid grid-cols-2 content-start gap-x-6 gap-y-4">
          <Figure term="Completed trips" value={arrivals.completed_trips} />
          <Figure term="Confirmed arrivals" value={arrivals.confirmed_arrivals} note={`${arrivals.acceptable_alternate.toLocaleString()} at an alternate entrance`} />
          <Figure term="Confirmed failures" value={arrivals.failed} />
          <Figure term="Unknown outcomes" value={arrivals.unknown} note={arrivals.not_validated > 0 ? `${arrivals.not_validated.toLocaleString()} more not validated yet` : "Not enough data to judge"} />
        </dl>
      </div>
      <VerdictBar arrivals={arrivals} />
      <p className="mt-4 text-xs text-muted">{definition}</p>
    </Panel>
  );
}

function Figure({ term, value, note }: { term: string; value: number; note?: string }) {
  return (
    <div>
      <dt className="text-sm text-muted">{term}</dt>
      <dd>
        <span className="text-2xl font-semibold">{value.toLocaleString()}</span>
        {note && <span className="block text-xs text-muted">{note}</span>}
      </dd>
    </div>
  );
}

function VerdictBar({ arrivals }: { arrivals: ArrivalCounts }) {
  if (arrivals.completed_trips === 0) return null;
  const parts = [
    { name: "Successful", count: arrivals.successful, color: "var(--color-good)" },
    { name: "Acceptable alternate", count: arrivals.acceptable_alternate, color: "var(--color-alternate)" },
    { name: "Failed", count: arrivals.failed, color: "var(--color-critical)" },
    { name: "Unknown", count: arrivals.unknown, color: "var(--color-neutral)" },
    { name: "Not validated", count: arrivals.not_validated, color: "var(--color-line-strong)" },
  ].filter((part) => part.count > 0);
  return (
    <div className="mt-5">
      <div aria-hidden className="flex h-2 gap-0.5 overflow-hidden rounded-full">
        {parts.map((part) => (
          <div key={part.name} title={`${part.name}: ${part.count}`} style={{ flexGrow: part.count, background: part.color }} />
        ))}
      </div>
      <ul aria-label="Completed trips by verdict" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        {parts.map((part) => (
          <li key={part.name} className="flex items-center gap-1.5">
            <span aria-hidden className="size-2 rounded-full" style={{ background: part.color }} />
            {part.name} {part.count.toLocaleString()}
          </li>
        ))}
      </ul>
    </div>
  );
}

function IncidentsPanel({ incidents }: { incidents: Overview["incidents"] }) {
  return (
    <Panel title="Incidents">
      <dl className="mb-4 grid grid-cols-2 gap-4">
        <Figure term="Open" value={incidents.open} />
        <Figure term="Resolved" value={incidents.resolved} />
      </dl>
      <ul className="divide-y divide-line border-t border-line text-sm">
        {incidentStatuses.map((status) => (
          <li key={status}>
            <Link to={`/incidents?status=${status}`} className="flex justify-between py-2 hover:underline">
              <StatusBadge status={status} />
              <span className="tabular-nums">{incidents.by_status[status].toLocaleString()}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

/** Bars share one 0–100% scale, and every number a bar stands for is in its row. */
function VersionTable({ versions }: { versions: VersionArrivals[] }) {
  return (
    <DataTable
      caption="Failure rate by software version, oldest version first"
      rows={versions}
      rowKey={(row) => row.software_version}
      columns={[
        { header: "Version", cell: (row) => <Link className="text-accent hover:underline" to={`/trips?software_version=${encodeURIComponent(row.software_version)}`}>{row.software_version}</Link> },
        {
          header: "Failure rate",
          cell: (row) => (
            <div className="flex min-w-40 items-center gap-2 sm:min-w-64">
              <div className="h-4 flex-1 border-l border-line-strong">
                <div className="h-full rounded-r bg-[#257de0]" style={{ width: `${(row.failure_rate ?? 0) * 100}%` }} />
              </div>
              <span className="w-14 text-right tabular-nums">{formatRate(row.failure_rate)}</span>
            </div>
          ),
        },
        { header: "Failed", align: "right", cell: (row) => row.failed },
        { header: "Judged", align: "right", cell: (row) => row.judged_trips },
        { header: "Unknown", align: "right", wideOnly: true, cell: (row) => row.unknown },
        { header: "Completed", align: "right", wideOnly: true, cell: (row) => row.completed_trips },
      ]}
    />
  );
}

function ClustersPanel() {
  const canRun = useCan("manage_incidents");
  const latest = useApi<ClusteringRun>("/clustering/runs/latest");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState<string | null>(null);

  const rerun = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await apiPost<ClusteringRunResult>("/clustering/runs");
      setMessage(result.created ? "Clusters updated." : "Already up to date: no open incidents have changed since this run.");
      latest.reload();
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  };

  const noRunYet = latest.error instanceof ApiError && latest.error.code === "CLUSTERING_RUN_NOT_FOUND";
  return (
    <Panel
      title="Recurring failure locations"
      flush
      actions={
        <div className="flex flex-wrap items-center gap-3 text-sm text-muted">
          <span role="status">{message ?? (latest.data && `Clustered ${formatAge(latest.data.created_at)}`)}</span>
          {canRun && (
            <Button busy={busy} onClick={() => void rerun()}>
              {busy ? "Clustering…" : "Update clusters"}
            </Button>
          )}
        </div>
      }
    >
      {error !== null && <div className="p-4"><ErrorNotice error={error} /></div>}
      {noRunYet ? (
        <Empty title="Incidents haven't been clustered yet">
          {canRun ? "Update clusters to find places where failures keep happening." : "An engineer can do this from their overview."}
        </Empty>
      ) : (
        <Loaded state={latest} what="Loading clusters">
          {(run) =>
            run.clusters.length === 0 ? (
              <Empty title="No recurring locations">
                No {run.min_points} open incidents of one kind lie within {run.eps_m} m of each other.
              </Empty>
            ) : (
              <>
                <DataTable
                  caption="Clusters of open incidents, biggest first"
                  rows={run.clusters}
                  rowKey={(cluster) => cluster.id}
                  columns={[
                    { header: "Location", cell: (c) => <Link className="text-accent hover:underline" to={`/map?cluster=${c.id}`}>{c.destination_name ?? "Unknown destination"}</Link> },
                    { header: "Failure", cell: (c) => label(c.category) },
                    { header: "Incidents", align: "right", cell: (c) => c.incident_count },
                    { header: "Vehicles", align: "right", cell: (c) => c.affected_vehicle_count },
                    { header: "Versions", wideOnly: true, cell: (c) => c.affected_software_versions.join(", ") },
                    { header: "First", wideOnly: true, cell: (c) => formatDate(c.first_occurred_at) },
                    { header: "Most recent", cell: (c) => formatDate(c.last_occurred_at) },
                  ]}
                />
                <p className="border-t border-line px-4 py-3 text-xs text-muted">
                  At least {run.min_points} open incidents of one kind within {run.eps_m} m. The period and data filters above don't apply here.
                </p>
              </>
            )
          }
        </Loaded>
      )}
    </Panel>
  );
}
