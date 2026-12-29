import { useState } from "react";

import { withQuery } from "../api/client";
import { useApi } from "../api/useApi";
import { ChangeBadge, OutcomeBadge, PassBadge } from "../components/badges";
import { DataTable, Pager } from "../components/DataTable";
import { Dialog } from "../components/Dialog";
import { LazyMap } from "../components/LazyMap";
import { Button, Empty, ErrorNotice, FilterBar, Loaded, Loading, Notice, PageHeader, Panel, Select } from "../components/ui";
import { formatDateTime } from "../lib/format";
import { combine, drawArrivalPoints } from "../lib/mapLayers";
import type { Drawing } from "../lib/mapLayers";
import { useFilters } from "../lib/useFilters";
import type { Comparison, RegressionRun, RegressionTestDetail, RouteComputation, SideResult } from "../types/api";
import type { Coordinate, Page } from "../types/common";
import { configurationName } from "./RegressionPage";

const CHANGES = [
  { value: "new_failure", label: "New failures" },
  { value: "resolved_failure", label: "Resolved failures" },
  { value: "unchanged", label: "Unchanged" },
];

export function RegressionRunPage({ id }: { id: string }) {
  const run = useApi<RegressionRun>(`/regression/runs/${id}`);
  return (
    <Loaded state={run} what="Loading run">
      {(data) => (
        <>
          <PageHeader
            title={`${configurationName(data.baseline)} → ${configurationName(data.candidate)}`}
            subtitle={`Baseline and candidate compared ${formatDateTime(data.started_at)}`}
          />
          {data.status === "failed" && <Notice>This run stopped before it finished, so there are no results. {data.error}</Notice>}
          {data.status === "completed" && (
            <div className="space-y-4">
              {data.summary && <Summary run={data} summary={data.summary} />}
              <Comparisons run={data} />
            </div>
          )}
        </>
      )}
    </Loaded>
  );
}

function Summary({ run, summary }: { run: RegressionRun; summary: NonNullable<RegressionRun["summary"]> }) {
  const figures: [string, string][] = [
    ["New failures", String(summary.new_failures)],
    ["Resolved failures", String(summary.resolved_failures)],
    ["Unchanged", `${summary.unchanged_passing} pass, ${summary.unchanged_failing} fail`],
    [`${configurationName(run.baseline)} passed`, `${summary.baseline_passed} of ${summary.tests}`],
    [`${configurationName(run.candidate)} passed`, `${summary.candidate_passed} of ${summary.tests}`],
  ];
  return (
    <Panel title="Result">
      <dl className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {figures.map(([term, value]) => (
          <div key={term}>
            <dt className="text-sm text-muted">{term}</dt>
            <dd className="text-xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}

function Comparisons({ run }: { run: RegressionRun }) {
  const { values, page, setFilter, setPage } = useFilters(["change"]);
  const [open, setOpen] = useState<Comparison | null>(null);
  const comparisons = useApi<Page<Comparison>>(withQuery(`/regression/runs/${run.id}/comparisons`, { change: values.change, page }), { keepPrevious: true });
  const side = (result: SideResult) => (
    <>
      <PassBadge passed={result.passed} />
      <span className="block text-xs text-muted"><OutcomeBadge outcome={result.outcome} /></span>
    </>
  );
  return (
    <div>
      <FilterBar>
        <Select label="Show" placeholder="All tests" options={CHANGES} value={values.change} onChange={(v) => setFilter("change", v)} />
      </FilterBar>
      <Panel flush>
        <Loaded state={comparisons} what="Loading results">
          {(data) =>
            data.items.length === 0 ? (
              <Empty title="No tests in this group" />
            ) : (
              <>
                <DataTable
                  caption="Results per test, new failures first"
                  rows={data.items}
                  rowKey={(row) => row.regression_test_id}
                  columns={[
                    { header: "Test", cell: (row) => row.test_name },
                    { header: "Change", cell: (row) => <ChangeBadge change={row.change} /> },
                    { header: "Baseline", cell: (row) => side(row.baseline) },
                    { header: "Candidate", cell: (row) => side(row.candidate) },
                    { header: "Compare", cell: (row) => <Button onClick={() => setOpen(row)} aria-label={`Compare routes for ${row.test_name}`}>Compare</Button> },
                  ]}
                />
                <Pager page={data} onPage={setPage} />
              </>
            )
          }
        </Loaded>
      </Panel>
      {open && <ComparisonDialog run={run} comparison={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

const SIDES = {
  baseline: { symbol: "B", color: "#257de0", text: "Baseline route and stop" },
  candidate: { symbol: "C", color: "#c2500f", text: "Candidate route and stop" },
} as const;

function drawSide(side: keyof typeof SIDES, route: RouteComputation | null, stop: Coordinate | null): Drawing {
  const { symbol, color, text } = SIDES[side];
  return {
    markers: stop ? [{ id: side, at: stop, symbol, color, title: text }] : [],
    lines: route?.route ? [{ id: side, coordinates: route.route.coordinates as [number, number][], color, dashed: side === "candidate" }] : [],
    areas: [],
    legend: [{ symbol, color, text }],
  };
}

function ComparisonDialog({ run, comparison, onClose }: { run: RegressionRun; comparison: Comparison; onClose: () => void }) {
  const { baseline, candidate } = comparison;
  const test = useApi<RegressionTestDetail>(`/regression/tests/${comparison.regression_test_id}`);
  const baselineRoute = useApi<RouteComputation>(baseline.route_computation_id && `/route-computations/${baseline.route_computation_id}`);
  const candidateRoute = useApi<RouteComputation>(candidate.route_computation_id && `/route-computations/${candidate.route_computation_id}`);
  const error = test.error ?? baselineRoute.error ?? candidateRoute.error;
  return (
    <Dialog title={comparison.test_name} onClose={onClose} wide>
      {error !== null && <ErrorNotice error={error} />}
      {test.data ? (
        <LazyMap
          label="Map of both routes"
          {...combine(
            drawArrivalPoints(test.data.arrival_points, test.data.thresholds.default_acceptance_radius_m ?? 30),
            drawSide("baseline", baselineRoute.data, baseline.modelled_stop),
            drawSide("candidate", candidateRoute.data, candidate.modelled_stop),
          )}
          fitTo={[test.data.intended_point, baseline.modelled_stop, candidate.modelled_stop].filter((p): p is Coordinate => p !== null)}
          className="h-80"
        />
      ) : (
        error === null && <Loading what="Loading routes" />
      )}
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        {([["Baseline", run.baseline, baseline], ["Candidate", run.candidate, candidate]] as const).map(([title, configuration, result]) => (
          <section key={title} className="text-sm">
            <h3 className="font-semibold">{title}: {configurationName(configuration)}</h3>
            <p className="my-1 flex flex-wrap gap-3"><PassBadge passed={result.passed} /><OutcomeBadge outcome={result.outcome} /></p>
            <p>{result.explanation}</p>
          </section>
        ))}
      </div>
      <div className="mt-4 text-right"><Button onClick={onClose}>Close</Button></div>
    </Dialog>
  );
}
