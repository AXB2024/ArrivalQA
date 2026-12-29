import { useState } from "react";
import type { FormEvent } from "react";

import { ApiError, apiPatch } from "../api/client";
import { useUser } from "../auth/AuthContext";
import { label } from "../lib/format";
import { nextStatuses, resolutionReasons } from "../lib/lifecycle";
import type { Engineer, IncidentDetail, IncidentUpdate } from "../types/api";
import type { IncidentStatus, ResolutionReason } from "../types/common";
import { Button, ErrorNotice, Notice, Panel, Select, TextArea } from "./ui";

export function IncidentActions({ incident, engineers, onChanged }: { incident: IncidentDetail; engineers: Engineer[]; onChanged: () => void }) {
  const user = useUser();
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [conflict, setConflict] = useState(false);

  const send = async (change: Omit<IncidentUpdate, "lock_version">) => {
    setBusy(true);
    setError(null);
    setConflict(false);
    try {
      await apiPatch<IncidentDetail>(`/incidents/${incident.id}`, { lock_version: incident.lock_version, ...change });
      setTarget("");
      setReason("");
      setNote("");
      onChanged();
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === "INCIDENT_VERSION_CONFLICT") {
        // Someone else changed it: show their version and let the engineer decide again.
        setConflict(true);
        setTarget("");
        onChanged();
      } else setError(failure);
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send({
      status: target as IncidentStatus,
      ...(target === "resolved" ? { resolution_reason: reason as ResolutionReason } : {}),
      ...(note.trim() ? { note: note.trim() } : {}),
    });
  };

  const assignable = engineers.filter((engineer) => engineer.is_active || engineer.id === incident.assigned_to);
  return (
    <Panel title="Work on this incident">
      <div className="space-y-4">
        {conflict && <Notice>Someone changed this incident while you had it open. The latest version is shown now; check it and try again.</Notice>}
        <div>
          <Select
            label="Assigned to"
            placeholder="Nobody"
            options={assignable.map((engineer) => ({ value: engineer.id, label: `${engineer.full_name}${engineer.id === user.id ? " (you)" : ""}` }))}
            value={incident.assigned_to ?? ""}
            disabled={busy}
            onChange={(value) => void send({ assigned_to: value || null })}
          />
        </div>
        <form onSubmit={submit} className="space-y-3 border-t border-line pt-4">
          <Select
            label="Change status"
            placeholder="Choose a status"
            required
            options={nextStatuses(incident.status).map((status) => ({ value: status, label: incident.status === "resolved" ? "Reopen (under investigation)" : label(status) }))}
            value={target}
            onChange={setTarget}
          />
          {target === "resolved" && (
            <Select
              label="Reason"
              placeholder="Choose a reason"
              required
              options={resolutionReasons(incident.status).map((value) => ({ value, label: label(value) }))}
              hint={incident.status === "pending_validation" ? undefined : "“Fixed” becomes available once a fix is pending validation."}
              value={reason}
              onChange={setReason}
            />
          )}
          {target && <TextArea label="Note (optional)" value={note} onChange={(event) => setNote(event.target.value)} maxLength={2000} rows={3} />}
          {error !== null && <ErrorNotice error={error} />}
          <Button type="submit" variant="primary" busy={busy} disabled={!target}>
            Save status
          </Button>
        </form>
      </div>
    </Panel>
  );
}
