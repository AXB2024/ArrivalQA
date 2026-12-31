import { Link } from "react-router-dom";

import { withQuery } from "../api/client";
import { useDestinations } from "../api/lookups";
import { useApi } from "../api/useApi";
import { useCan, useUser } from "../auth/AuthContext";
import { SimulatedTag, StatusBadge } from "../components/badges";
import { DataTable, Pager } from "../components/DataTable";
import { TextFilter } from "../components/TextFilter";
import { Empty, FilterBar, Loaded, PageHeader, Panel, Select } from "../components/ui";
import { formatDateTime, label } from "../lib/format";
import { categoryOptions, sourceOptions, statusOptions } from "../lib/options";
import { useFilters } from "../lib/useFilters";
import type { Incident } from "../types/api";
import type { Page } from "../types/common";

export function IncidentsPage() {
  const user = useUser();
  const staff = useCan("view_fleet");
  const engineer = useCan("manage_incidents");
  const owner = useCan("report_incidents");
  const { options: destinations } = useDestinations();
  const { values, page, setFilter, setPage } = useFilters(["status", "category", "source", "destination_id", "software_version", "assigned"]);
  const { assigned, ...query } = values;
  const incidents = useApi<Page<Incident>>(
    withQuery("/incidents", { ...query, assigned_to: assigned === "me" ? user.id : null, page }),
    { keepPrevious: true },
  );
  const filtered = Object.values(values).some(Boolean);

  return (
    <>
      <PageHeader
        title={staff ? "Navigation incidents" : "My incidents"}
        subtitle={staff ? "Reported by owners or detected from trips, newest first." : "Reports you sent and wrong arrivals detected on your cars, newest first."}
        actions={owner && <Link to="/report" className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white">Report an incident</Link>}
      />
      <FilterBar>
        <Select label="Status" placeholder="Any" options={statusOptions} value={values.status} onChange={(v) => setFilter("status", v)} />
        <Select label="Failure" placeholder="Any" options={categoryOptions} value={values.category} onChange={(v) => setFilter("category", v)} />
        <Select label="Destination" placeholder="Any" options={destinations} value={values.destination_id} onChange={(v) => setFilter("destination_id", v)} />
        <Select label="Source" placeholder="Any" options={sourceOptions} value={values.source} onChange={(v) => setFilter("source", v)} />
        {staff && <TextFilter label="Software version" placeholder="2026.48.2" value={values.software_version} onApply={(v) => setFilter("software_version", v)} />}
        {engineer && <Select label="Assigned to" placeholder="Anyone" options={[{ value: "me", label: "Me" }]} value={assigned} onChange={(v) => setFilter("assigned", v)} />}
      </FilterBar>
      <Panel flush>
        <Loaded state={incidents} what="Loading incidents">
          {(data) =>
            data.items.length === 0 ? (
              filtered || page > 1 ? (
                <Empty title="No incidents match">Change or clear a filter to see more.</Empty>
              ) : (
                <Empty title="No incidents yet">{owner ? "When navigation takes you to the wrong place, report it here. Wrong arrivals detected on your cars also appear here." : "Incorrect arrivals appear here as trips are ingested."}</Empty>
              )
            ) : (
              <>
                <DataTable
                  caption="Incidents"
                  rows={data.items}
                  rowKey={(row) => row.id}
                  columns={[
                    { header: "Destination", cell: (row) => <Link className="text-accent hover:underline" to={`/incidents/${row.id}`}>{row.intended_destination_text}</Link> },
                    { header: "Failure", cell: (row) => label(row.category) },
                    { header: "Status", cell: (row) => <StatusBadge status={row.status} /> },
                    { header: "Occurred", cell: (row) => <span className="whitespace-nowrap">{formatDateTime(row.occurred_at)}</span> },
                    { header: "Version", wideOnly: true, cell: (row) => row.software_version },
                    { header: "Vehicle", wideOnly: true, cell: (row) => label(row.vehicle_model) },
                    { header: "Source", wideOnly: true, cell: (row) => <span className="flex items-center gap-2 whitespace-nowrap">{label(row.source)}{row.is_simulated && <SimulatedTag />}</span> },
                  ]}
                />
                <Pager page={data} onPage={setPage} />
              </>
            )
          }
        </Loaded>
      </Panel>
    </>
  );
}
