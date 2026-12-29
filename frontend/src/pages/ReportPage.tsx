import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { apiPost } from "../api/client";
import { useDestinations } from "../api/lookups";
import { useAllPages, useApi } from "../api/useApi";
import { LazyMap } from "../components/LazyMap";
import { Button, ErrorNotice, Loaded, PageHeader, Panel, Select, TextArea, TextField } from "../components/ui";
import { VehicleForm } from "../components/VehicleForm";
import { formatDateTime, label, shortId, toLocalInput } from "../lib/format";
import { parseCoordinate } from "../lib/geo";
import { createIdempotencyKeys } from "../lib/idempotency";
import { combine, drawPlace } from "../lib/mapLayers";
import { categoryOptions } from "../lib/options";
import type { DestinationDetail, IncidentCreate, IncidentDetail, Trip, Vehicle } from "../types/api";
import type { Coordinate, FailureCategory } from "../types/common";

export function ReportPage() {
  const vehicles = useAllPages<Vehicle>("/vehicles");
  return (
    <>
      <PageHeader title="Report an incident" subtitle="Tell us where you wanted to go and where navigation took you." />
      <Loaded state={vehicles} what="Loading your vehicles">
        {({ items }) =>
          items.length === 0 ? (
            <div className="max-w-md">
              <Panel title="Add your vehicle first">
                <VehicleForm onSaved={vehicles.reload} />
              </Panel>
            </div>
          ) : (
            <ReportForm vehicles={items} onVehiclesChanged={vehicles.reload} />
          )
        }
      </Loaded>
    </>
  );
}

type Place = "intended" | "actual";
interface PlaceText {
  lat: string;
  lon: string;
}
const NOWHERE: PlaceText = { lat: "", lon: "" };
const toText = ({ lat, lon }: Coordinate): PlaceText => ({ lat: lat.toFixed(6), lon: lon.toFixed(6) });

function ReportForm({ vehicles, onVehiclesChanged }: { vehicles: Vehicle[]; onVehiclesChanged: () => void }) {
  const navigate = useNavigate();
  const { destinations, options } = useDestinations();
  const [vehicleId, setVehicleId] = useState(vehicles[0]?.id ?? "");
  const [vehicleForm, setVehicleForm] = useState<"add" | "version" | null>(null);
  const [tripId, setTripId] = useState("");
  const [destinationId, setDestinationId] = useState("");
  const [destinationText, setDestinationText] = useState("");
  const [places, setPlaces] = useState<Record<Place, PlaceText>>({ intended: NOWHERE, actual: NOWHERE });
  const [placing, setPlacing] = useState<Place>("intended");
  const [occurredAt, setOccurredAt] = useState(() => toLocalInput(new Date()));
  const [category, setCategory] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const idempotencyKey = useRef(createIdempotencyKeys()).current;

  const vehicle = vehicles.find((candidate) => candidate.id === vehicleId);
  const trips = useAllPages<Trip>(vehicleId ? `/trips?vehicle_id=${vehicleId}` : null).data?.items ?? [];
  const destination = useApi<DestinationDetail>(destinationId && `/destinations/${destinationId}`);
  const primary = destination.data?.arrival_points.find((point) => point.is_primary);

  // A known destination supplies the intended arrival, unless the owner placed one.
  const typed = parseCoordinate(places.intended.lat, places.intended.lon);
  const suggested = primary?.location ?? destination.data?.location ?? null;
  const intended = typed ?? (places.intended.lat || places.intended.lon ? null : suggested);
  const actual = parseCoordinate(places.actual.lat, places.actual.lon);

  const place = (which: Place, text: PlaceText) => setPlaces((current) => ({ ...current, [which]: text }));
  const chooseTrip = (id: string) => {
    setTripId(id);
    const trip = trips.find((candidate) => candidate.id === id);
    if (!trip) return;
    setDestinationId(trip.requested_destination_id ?? "");
    setDestinationText(trip.requested_destination_text);
    setPlaces({
      intended: trip.requested_destination_id ? NOWHERE : toText(trip.requested_point),
      actual: trip.actual_arrival ? toText(trip.actual_arrival) : NOWHERE,
    });
    setOccurredAt(toLocalInput(new Date(trip.ended_at ?? trip.started_at)));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!intended || !actual) return;
    const body: IncidentCreate = {
      vehicle_id: vehicleId,
      trip_id: tripId || null,
      destination_id: destinationId || null,
      intended_destination_text: destinations.find((d) => d.id === destinationId)?.name ?? destinationText.trim(),
      intended_arrival: intended,
      actual_arrival: actual,
      occurred_at: new Date(occurredAt).toISOString(),
      description: description.trim(),
      category: category as FailureCategory,
    };
    setBusy(true);
    setError(null);
    try {
      const incident = await apiPost<IncidentDetail>("/incidents", body, { "Idempotency-Key": idempotencyKey(body) });
      navigate(`/incidents/${incident.id}`);
    } catch (reason) {
      setError(reason);
      setBusy(false);
    }
  };

  const missing = [!intended && "where you wanted to go", !actual && "where you ended up"].filter(Boolean).join(" and ");
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="min-w-0 space-y-4">
        <Panel title="Vehicle" actions={vehicleForm === null && <Button onClick={() => setVehicleForm("add")}>Add another</Button>}>
          {vehicleForm === "add" || (vehicleForm === "version" && vehicle) ? (
            <VehicleForm
              vehicle={vehicleForm === "version" ? vehicle : undefined}
              onCancel={() => setVehicleForm(null)}
              onSaved={(saved) => {
                setVehicleForm(null);
                setVehicleId(saved.id);
                onVehiclesChanged();
              }}
            />
          ) : (
            <div className="space-y-3">
              <Select
                label="Which car?"
                options={vehicles.map((v) => ({ value: v.id, label: `${label(v.model)}, ${v.software_version} (${shortId(v.anonymized_vehicle_id)})` }))}
                value={vehicleId}
                onChange={(id) => {
                  setVehicleId(id);
                  setTripId("");
                }}
              />
              {vehicle && (
                <p className="text-sm text-muted">
                  The report records software {vehicle.software_version}.{" "}
                  <button type="button" className="text-accent underline" onClick={() => setVehicleForm("version")}>Not the right version?</button>
                </p>
              )}
              {trips.length > 0 && (
                <Select label="Trip (optional)" placeholder="Not sure" options={trips.map((t) => ({ value: t.id, label: `${formatDateTime(t.started_at)}, ${t.requested_destination_text}` }))} value={tripId} onChange={chooseTrip} />
              )}
            </div>
          )}
        </Panel>
        <Panel title="What happened">
          <form id="report" onSubmit={submit} className="space-y-3">
            <Select
              label="Destination"
              placeholder="Somewhere else"
              options={options}
              value={destinationId}
              onChange={(id) => {
                setDestinationId(id);
                place("intended", NOWHERE);
                if (id) setPlacing("actual");
              }}
            />
            {!destinationId && <TextField label="Name or address of the destination" value={destinationText} onChange={(e) => setDestinationText(e.target.value)} maxLength={500} required />}
            <Select label="What went wrong?" placeholder="Choose one" options={categoryOptions} value={category} onChange={setCategory} required />
            <TextField label="When did you arrive?" type="datetime-local" value={occurredAt} max={toLocalInput(new Date())} onChange={(e) => setOccurredAt(e.target.value)} required />
            <TextArea label="Describe it" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={4000} required placeholder="Navigation ended at the loading dock behind the building instead of the main entrance." />
          </form>
        </Panel>
      </div>
      <div className="min-w-0 space-y-4">
        <Panel title="Where" flush>
          <fieldset className="flex flex-wrap gap-x-5 gap-y-2 px-4 py-3 text-sm">
            <legend className="sr-only">What a click on the map sets</legend>
            <span className="text-muted">Click the map to set:</span>
            {(["intended", "actual"] as const).map((which) => (
              <label key={which} className="flex items-center gap-1.5">
                <input type="radio" name="placing" checked={placing === which} onChange={() => setPlacing(which)} />
                {which === "intended" ? "Where I wanted to go" : "Where I ended up"}
              </label>
            ))}
          </fieldset>
          <LazyMap
            label="Map for choosing places"
            {...combine(drawPlace("intended", intended), drawPlace("actual", actual))}
            fitTo={suggested ? [suggested] : []}
            onMapClick={(at) => {
              place(placing, toText(at));
              if (placing === "intended") setPlacing("actual");
            }}
            className="h-80"
          />
          <div className="grid gap-3 border-t border-line p-4 sm:grid-cols-2">
            {(["intended", "actual"] as const).map((which) => (
              <fieldset key={which} className="grid grid-cols-2 gap-2">
                <legend className="mb-1 text-sm font-medium">{which === "intended" ? "Wanted to go" : "Ended up"}</legend>
                <TextField label="Latitude" inputMode="decimal" value={places[which].lat} placeholder={which === "intended" ? suggested?.lat.toFixed(6) : undefined} onChange={(e) => place(which, { ...places[which], lat: e.target.value })} />
                <TextField label="Longitude" inputMode="decimal" value={places[which].lon} placeholder={which === "intended" ? suggested?.lon.toFixed(6) : undefined} onChange={(e) => place(which, { ...places[which], lon: e.target.value })} />
              </fieldset>
            ))}
          </div>
        </Panel>
        {error !== null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" form="report" variant="primary" busy={busy} disabled={missing !== ""}>
            {busy ? "Sending…" : "Send report"}
          </Button>
          {missing && <p className="text-sm text-muted">Still needed: {missing}.</p>}
        </div>
      </div>
    </div>
  );
}
