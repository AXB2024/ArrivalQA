import { useSearchParams } from "react-router-dom";

/** Filters kept in the page address, so a filtered view can be linked and the back button
 * works. Changing a filter goes back to page 1. */
export function useFilters<K extends string>(keys: readonly K[]) {
  const [params, setParams] = useSearchParams();
  const values = Object.fromEntries(keys.map((key) => [key, params.get(key) ?? ""])) as Record<K, string>;
  const parsedPage = Number(params.get("page") ?? "1");

  const update = (changes: Record<string, string>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(changes)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        return next;
      },
      { replace: true },
    );

  return {
    values,
    page: Number.isInteger(parsedPage) && parsedPage > 0 ? parsedPage : 1,
    setFilter: (key: K, value: string) => update({ [key]: value, page: "" }),
    setPage: (page: number) => update({ page: page > 1 ? String(page) : "" }),
  };
}
