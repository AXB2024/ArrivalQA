import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { apiPatch, apiPost, withQuery } from "../api/client";
import { useAllPages, useApi } from "../api/useApi";
import { useCan } from "../auth/AuthContext";
import { Badge } from "../components/badges";
import { CreateTestForm } from "../components/CreateTestForm";
import { DataTable, Pager } from "../components/DataTable";
import { Button, Empty, ErrorNotice, Loaded, PageHeader, Panel, Select } from "../components/ui";
import { formatDateTime, label } from "../lib/format";
import { useFilters } from "../lib/useFilters";
import type { ConfigurationRef, RegressionRun, RegressionTest, RegressionTestDetail, RoutingConfiguration } from "../types/api";
import type { Page } from "../types/common";

const TABS = [
  { id: "", text: "Runs" },
  { id: "tests", text: "Tests" },
  { id: "configurations", text: "Routing configurations" },
];

export const configurationName = ({ name, version }: ConfigurationRef) => `${name} ${version}`;

export function RegressionPage() {
  const { values, page, setFilter, setPage } = useFilters(["tab"]);
  return (
    <>
      <PageHeader title="Regression testing" subtitle="Route the same trips with two routing configurations and see which arrivals broke or were fixed." />
      <nav aria-label="Regression testing" className="mb-4 flex gap-1 overflow-x-auto border-b border-line">
        {TABS.map(({ id, text }) => (
          <button
            key={id}
            type="button"
            aria-current={values.tab === id ? "page" : undefined}
            onClick={() => setFilter("tab", id)}
            className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm ${values.tab === id ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-ink"}`}
          >
            {text}
          </button>
        ))}
      </nav>
      {values.tab === "tests" ? <Tests page={page} onPage={setPage} /> : values.tab === "configurations" ? <Configurations /> : <Runs page={page} onPage={setPage} />}
    </>
  );
}

function Runs({ page, onPage }: { page: number; onPage: (page: number) => void }) {
  const qa = useCan("run_regressions");
  const runs = useApi<Page<RegressionRun>>(withQuery("/regression/runs", { page }), { keepPrevious: true });
  return (
    <div className="space-y-4">
      {qa && <NewRun onFailed={runs.reload} />}
      <Panel title="Runs" flush>
        <Loaded state={runs} what="Loading runs">
          {(data) =>
            data.items.length === 0 ? (
              <Empty title="No runs yet">{qa ? "Choose a baseline and a candidate above to compare them." : "QA engineers start runs."}</Empty>
            ) : (
              <>
                <DataTable
                  caption="Regression runs, newest first"
                  rows={data.items}
                  rowKey={(run) => run.id}
                  columns={[
                    { header: "Started", cell: (run) => <Link className="whitespace-nowrap text-accent hover:underline" to={`/regression/runs/${run.id}`}>{formatDateTime(run.started_at)}</Link> },
                    { header: "Baseline", cell: (run) => configurationName(run.baseline) },
                    { header: "Candidate", cell: (run) => configurationName(run.candidate) },
                    { header: "Status", cell: (run) => <Badge tone={run.status === "failed" ? "critical" : run.status === "completed" ? "good" : "warning"}>{label(run.status)}</Badge> },
                    { header: "New failures", align: "right", cell: (run) => run.summary?.new_failures ?? "–" },
                    { header: "Resolved", align: "right", cell: (run) => run.summary?.resolved_failures ?? "–" },
                    { header: "Tests", align: "right", wideOnly: true, cell: (run) => run.summary?.tests ?? "–" },
                  ]}
                />
                <Pager page={data} onPage={onPage} />
              </>
            )
          }
        </Loaded>
      </Panel>
    </div>
  );
}

function NewRun({ onFailed }: { onFailed: () => void }) {
  const navigate = useNavigate();
  const configurations = useAllPages<RoutingConfiguration>("/routing/configurations");
  const [baseline, setBaseline] = useState("");
  const [candidate, setCandidate] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const options = (configurations.data?.items ?? []).map((c) => ({ value: c.id, label: configurationName(c) }));

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const run = await apiPost<RegressionRun>("/regression/runs", { baseline_configuration_id: baseline, candidate_configuration_id: candidate });
      navigate(`/regression/runs/${run.id}`);
    } catch (reason) {
      setError(reason);
      setBusy(false);
      onFailed(); // a run stopped by the routing engine is stored as failed
    }
  };

  return (
    <Panel title="Compare two configurations">
      {configurations.error !== null && <div className="mb-3"><ErrorNotice error={configurations.error} onRetry={configurations.reload} /></div>}
      <div className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_auto]">
        <Select label="Baseline" placeholder="Choose" options={options.filter((o) => o.value !== candidate)} value={baseline} onChange={setBaseline} />
        <Select label="Candidate" placeholder="Choose" options={options.filter((o) => o.value !== baseline)} value={candidate} onChange={setCandidate} />
        <Button variant="primary" busy={busy} disabled={!baseline || !candidate} onClick={() => void start()}>
          {busy ? "Running…" : "Run all active tests"}
        </Button>
      </div>
      {error !== null && <div className="mt-3"><ErrorNotice error={error} /></div>}
    </Panel>
  );
}

function Tests({ page, onPage }: { page: number; onPage: (page: number) => void }) {
  const qa = useCan("run_regressions");
  const tests = useApi<Page<RegressionTest>>(withQuery("/regression/tests", { page }), { keepPrevious: true });
  const [creating, setCreating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const setActive = async (test: RegressionTest) => {
    setBusyId(test.id);
    setError(null);
    try {
      await apiPatch<RegressionTestDetail>(`/regression/tests/${test.id}`, { is_active: !test.is_active });
      tests.reload();
    } catch (reason) {
      setError(reason);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Panel title="Tests" flush actions={qa && <Button onClick={() => setCreating(true)}>Create test</Button>}>
      {creating && (
        <CreateTestForm
          onClose={() => setCreating(false)}
          onCreated={() => {
            setCreating(false);
            tests.reload();
          }}
        />
      )}
      {error !== null && <div className="p-4"><ErrorNotice error={error} /></div>}
      <Loaded state={tests} what="Loading tests">
        {(data) =>
          data.items.length === 0 ? (
            <Empty title="No tests yet">Create one here, or from an incident's page.</Empty>
          ) : (
            <>
              <DataTable
                caption="Regression tests by name"
                rows={data.items}
                rowKey={(test) => test.id}
                columns={[
                  { header: "Test", cell: (test) => test.name },
                  { header: "Destination", wideOnly: true, cell: (test) => test.destination_name },
                  { header: "Expects", cell: (test) => label(test.expected_outcome) },
                  { header: "Incident", cell: (test) => (test.incident_id ? <Link className="text-accent hover:underline" to={`/incidents/${test.incident_id}`}>Open</Link> : "–") },
                  { header: "State", cell: (test) => (test.is_active ? "Active" : "Retired") },
                  ...(qa ? [{ header: "Change", cell: (test: RegressionTest) => <Button busy={busyId === test.id} onClick={() => void setActive(test)}>{test.is_active ? "Retire" : "Reactivate"}</Button> }] : []),
                ]}
              />
              <Pager page={data} onPage={onPage} />
            </>
          )
        }
      </Loaded>
    </Panel>
  );
}

function Configurations() {
  const configurations = useAllPages<RoutingConfiguration>("/routing/configurations");
  return (
    <Panel title="Routing configurations" flush>
      <Loaded state={configurations} what="Loading configurations">
        {(data) =>
          data.items.length === 0 ? (
            <Empty title="No configurations yet">Run make seed-regression to add the demo configurations.</Empty>
          ) : (
            <DataTable
              caption="Routing configurations"
              rows={data.items}
              rowKey={(c) => c.id}
              columns={[
                { header: "Name", cell: (c) => <span className="whitespace-nowrap">{configurationName(c)}</span> },
                { header: "Engine", cell: (c) => (c.engine === "fixture" ? "Simulated routes" : "Valhalla") },
                { header: "Settings", cell: (c) => c.fixture_description ?? `${label(c.costing)} costing, preferred side: ${c.preferred_side ?? "engine default"}` },
                { header: "Created", wideOnly: true, cell: (c) => <span className="whitespace-nowrap">{formatDateTime(c.created_at)}</span> },
              ]}
            />
          )
        }
      </Loaded>
    </Panel>
  );
}
