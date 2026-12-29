import { useState } from "react";
import type { FormEvent } from "react";

import { apiPost } from "../api/client";
import { useDestinations } from "../api/lookups";
import { parseCoordinate } from "../lib/geo";
import { expectedOutcomeOptions } from "../lib/options";
import type { IncidentDetail, RegressionTestCreate, RegressionTestDetail } from "../types/api";
import type { ValidationOutcome } from "../types/common";
import { Dialog } from "./Dialog";
import { Button, ErrorNotice, Select, TextArea, TextField } from "./ui";

/** Create a regression test, from an incident or from an origin and a destination. */
export function CreateTestForm({ incident, onClose, onCreated }: { incident?: IncidentDetail; onClose: () => void; onCreated: (test: RegressionTestDetail) => void }) {
  const { options: destinations } = useDestinations();
  const [name, setName] = useState(incident ? `${incident.intended_destination_text.slice(0, 150)}, incident ${incident.id.slice(0, 8)}` : "");
  const [description, setDescription] = useState("");
  const [destination, setDestination] = useState("");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [expected, setExpected] = useState<string>("success");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  // An incident linked to a trip already has an origin; otherwise one must be given.
  const needsOrigin = !incident?.trip_id;
  const needsDestination = !incident?.destination_id;
  const origin = parseCoordinate(lat, lon);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const body: RegressionTestCreate = {
      name: name.trim(),
      description: description.trim() || null,
      incident_id: incident?.id ?? null,
      origin: needsOrigin ? origin : null,
      destination_id: needsDestination ? destination : null,
      expected_outcome: expected as ValidationOutcome,
    };
    try {
      onCreated(await apiPost<RegressionTestDetail>("/regression/tests", body));
    } catch (reason) {
      setError(reason);
      setBusy(false);
    }
  };

  return (
    <Dialog title="Create a regression test" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <p className="text-sm text-muted">The destination's arrival points are copied into the test, so later map edits don't change what it checks.</p>
        <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required />
        {needsDestination && <Select label="Destination" placeholder="Choose a destination" options={destinations} value={destination} onChange={setDestination} required />}
        {needsOrigin && (
          <div className="grid grid-cols-2 gap-3">
            <TextField label="Origin latitude" inputMode="decimal" placeholder="37.7793" value={lat} onChange={(e) => setLat(e.target.value)} required />
            <TextField label="Origin longitude" inputMode="decimal" placeholder="-122.4194" value={lon} onChange={(e) => setLon(e.target.value)} required />
          </div>
        )}
        <Select label="Expected outcome" options={expectedOutcomeOptions} value={expected} onChange={setExpected} />
        <TextArea label="Description (optional)" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} rows={2} />
        {error !== null && <ErrorNotice error={error} />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={busy} disabled={needsOrigin && origin === null}>
            Create test
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
