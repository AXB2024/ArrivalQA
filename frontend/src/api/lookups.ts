// Lists used on several pages: destinations for filters and forms, engineers for names.
import { useCan } from "../auth/AuthContext";
import type { Destination, Engineer } from "../types/api";
import { useAllPages } from "./useApi";

export function useDestinations() {
  const { data } = useAllPages<Destination>("/destinations");
  const destinations = data?.items ?? [];
  return {
    destinations,
    options: destinations.map(({ id, name }) => ({ value: id, label: name })),
  };
}

/** Empty for vehicle owners, who may not see the engineers' names. */
export function useEngineers(): Engineer[] {
  const allowed = useCan("view_fleet");
  return useAllPages<Engineer>(allowed ? "/users/engineers" : null).data?.items ?? [];
}
