import { Link } from "react-router-dom";

import { withQuery } from "../api/client";
import { useDestinations } from "../api/lookups";
import { useApi } from "../api/useApi";
import { useCan } from "../auth/AuthContext";
import { SimulatedTag } from "../components/badges";
import { DataTable, Pager } from "../components/DataTable";
import { TextFilter } from "../components/TextFilter";
import { Empty, FilterBar, Loaded, PageHeader, Panel, Select } from "../components/ui";
import { formatDateTime, label, shortId } from "../lib/format";
import { simulationLabelOptions, tripStatusOptions } from "../lib/options";
import { useFilters } from "../lib/useFilters";
import type { Trip } from "../types/api";
import type { Page } from "../types/common";

export function TripsPage() {
  const staff = useCan("view_fleet");
  const { options: destinations } = useDestinations();
  const { values, page, setFilter, setPage } = useFilters(["destination_id", "status", "software_version", "simulation_label"]);
  const trips = useApi<Page<Trip>>(withQuery("/trips", { ...values, page }), { keepPrevious: true });
  const filtered = Object.values(values).some(Boolean);

  return (
    <>
      <PageHeader title="Trip explorer" subtitle={staff ? "Every ingested trip, newest first." : "Trips by your vehicles, newest first."} />
      <FilterBar>
        <Select label="Destination" placeholder="Any" options={destinations} value={values.destination_id} onChange={(v) => setFilter("destination_id", v)} />
        <Select label="Status" placeholder="Any" options={tripStatusOptions} value={values.status} onChange={(v) => setFilter("status", v)} />
        <TextFilter label="Software version" placeholder="2026.48.2" value={values.software_version} onApply={(v) => setFilter("software_version", v)} />
        {staff && <Select label="Simulated as" placeholder="Any" options={simulationLabelOptions} value={values.simulation_label} onChange={(v) => setFilter("simulation_label", v)} />}
      </FilterBar>
      <Panel flush>
        <Loaded state={trips} what="Loading trips">
          {(data) =>
            data.items.length === 0 ? (
              filtered || page > 1 ? (
                <Empty title="No trips match">Change or clear a filter to see more.</Empty>
              ) : (
                <Empty title="No trips yet">Trips appear here once vehicles send telemetry.</Empty>
              )
            ) : (
              <>
                <DataTable
                  caption="Trips"
                  rows={data.items}
                  rowKey={(row) => row.id}
                  columns={[
                    { header: "Trip", cell: (row) => <Link className="whitespace-nowrap text-accent hover:underline" to={`/trips/${row.id}`}>{row.external_trip_id}</Link> },
                    { header: "Destination", cell: (row) => row.requested_destination_text },
                    { header: "Started", cell: (row) => <span className="whitespace-nowrap">{formatDateTime(row.started_at)}</span> },
                    { header: "Status", cell: (row) => label(row.status) },
                    { header: "Version", wideOnly: true, cell: (row) => row.software_version },
                    { header: "Vehicle", wideOnly: true, cell: (row) => <span className="font-mono text-xs">{shortId(row.anonymized_vehicle_id)}</span> },
                    { header: "Data", wideOnly: true, cell: (row) => (row.is_simulated ? <span className="flex items-center gap-2 whitespace-nowrap"><SimulatedTag />{row.simulation_label && label(row.simulation_label)}</span> : "Real") },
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
