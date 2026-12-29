import { useState } from "react";
import type { FormEvent } from "react";

import { apiPatch, apiPost } from "../api/client";
import { modelOptions } from "../lib/options";
import type { Vehicle } from "../types/api";
import { Button, ErrorNotice, Select, TextField } from "./ui";

/** Register a vehicle, or (when given one) correct its software version. */
export function VehicleForm({ vehicle, onSaved, onCancel }: { vehicle?: Vehicle; onSaved: (vehicle: Vehicle) => void; onCancel?: () => void }) {
  const [identifier, setIdentifier] = useState("");
  const [model, setModel] = useState<string>("model_y");
  const [version, setVersion] = useState(vehicle?.software_version ?? "");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onSaved(
        vehicle
          ? await apiPatch<Vehicle>(`/vehicles/${vehicle.id}`, { software_version: version })
          : await apiPost<Vehicle>("/vehicles", { vehicle_identifier: identifier, model, software_version: version }),
      );
    } catch (reason) {
      setError(reason);
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      {!vehicle && (
        <>
          <TextField label="Vehicle identification number (VIN)" value={identifier} onChange={(e) => setIdentifier(e.target.value)} minLength={3} maxLength={64} required autoComplete="off" hint="Only a scrambled version is stored. Nobody can read the VIN back." />
          <Select label="Model" options={modelOptions} value={model} onChange={setModel} />
        </>
      )}
      <TextField label="Software version" value={version} onChange={(e) => setVersion(e.target.value)} placeholder="2026.48.2" maxLength={32} required hint="In the car: Controls, then Software." />
      {error !== null && <ErrorNotice error={error} />}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" busy={busy}>{vehicle ? "Save version" : "Add vehicle"}</Button>
        {onCancel && <Button onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}
