import { useCallback, useEffect, useState } from "react";

import { useAuth } from "../auth/AuthContext";
import type { Page } from "../types/common";
import { apiGet, withQuery } from "./client";

export interface ApiState<T> {
  data: T | null;
  error: unknown;
  loading: boolean;
  reload: () => void;
}

interface Stored<T> {
  key: string;
  data: T | null;
  error: unknown;
}

function useLoader<T>(
  requested: string | null,
  load: (path: string, signal: AbortSignal) => Promise<T>,
  keepPrevious: boolean,
): ApiState<T> {
  const { sessionKey } = useAuth();
  // Callers write `id && "/things/" + id`, which is "" when nothing is chosen yet.
  const path = requested || null;
  const [version, setVersion] = useState(0);
  const [stored, setStored] = useState<Stored<T> | null>(null);
  const [settled, setSettled] = useState<string | null>(null);
  // A renewed login (sessionKey) loads again whatever failed while the session was expired.
  const requestKey = path === null ? null : `${path}#${version}#${sessionKey}`;

  useEffect(() => {
    if (path === null || requestKey === null) return;
    const controller = new AbortController();
    const finish = (data: T | null, error: unknown) => {
      if (controller.signal.aborted) return;
      // A failed reload keeps what was already shown for this path.
      setStored((previous) => ({ key: path, data: data ?? (previous?.key === path ? previous.data : null), error }));
      setSettled(requestKey);
    };
    load(path, controller.signal).then(
      (data) => finish(data, null),
      (error: unknown) => finish(null, error),
    );
    return () => controller.abort();
  }, [path, requestKey, load]);

  const usable = stored !== null && path !== null && (keepPrevious || stored.key === path);
  return {
    data: usable ? stored.data : null,
    error: usable && settled === requestKey ? stored.error : null,
    loading: requestKey !== null && settled !== requestKey,
    reload: useCallback(() => setVersion((current) => current + 1), []),
  };
}

/** GET `path` (or nothing when null). `keepPrevious` leaves the old data up while a new
 * filter or page loads; leave it off when the path names a different record. */
export function useApi<T>(path: string | null, options: { keepPrevious?: boolean } = {}): ApiState<T> {
  return useLoader<T>(path, apiGet, options.keepPrevious ?? false);
}

export interface AllItems<T> {
  items: T[];
  total: number;
}

const PAGE_SIZE = 100;
const MAX_PAGES = 10;

/** Load every page of a list endpoint, up to 1,000 items; `total` tells if there are more. */
async function loadAll<T>(path: string, signal: AbortSignal): Promise<AllItems<T>> {
  const pagePath = (page: number) =>
    `${path}${path.includes("?") ? "&" : "?"}${withQuery("", { page, page_size: PAGE_SIZE }).slice(1)}`;
  const first = await apiGet<Page<T>>(pagePath(1), signal);
  const pages = Math.min(Math.ceil(first.total / PAGE_SIZE), MAX_PAGES);
  const rest = await Promise.all(
    Array.from({ length: Math.max(0, pages - 1) }, (_, i) => apiGet<Page<T>>(pagePath(i + 2), signal)),
  );
  return { items: [first, ...rest].flatMap((page) => page.items), total: first.total };
}

export function useAllPages<T>(path: string | null): ApiState<AllItems<T>> {
  return useLoader<AllItems<T>>(path, loadAll, false);
}
