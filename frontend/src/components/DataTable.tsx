import type { ReactNode } from "react";

import type { Page } from "../types/common";
import { Button } from "./ui";

export interface Column<T> {
  header: string;
  cell: (row: T) => ReactNode;
  align?: "right";
  /** Dropped on narrow screens, where the record's own page still shows it. */
  wideOnly?: boolean;
}

export function DataTable<T>({ caption, columns, rows, rowKey }: { caption: string; columns: Column<T>[]; rows: T[]; rowKey: (row: T) => string }) {
  const cellClass = (column: Column<T>) =>
    `px-4 py-2.5 ${column.align === "right" ? "text-right tabular-nums" : "text-left"} ${column.wideOnly ? "hidden lg:table-cell" : ""}`;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-line text-xs text-muted">
            {columns.map((column) => (
              <th key={column.header} scope="col" className={`${cellClass(column)} whitespace-nowrap font-medium`}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className="border-b border-line align-top last:border-0 hover:bg-canvas">
              {columns.map((column) => (
                <td key={column.header} className={cellClass(column)}>
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Pager({ page, onPage }: { page: Page<unknown>; onPage: (page: number) => void }) {
  const last = Math.max(1, Math.ceil(page.total / page.page_size));
  const start = page.total === 0 ? 0 : (page.page - 1) * page.page_size + 1;
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-3 border-t border-line px-4 py-3 text-sm text-muted">
      <span className="tabular-nums">
        {start}–{Math.min(page.page * page.page_size, page.total)} of {page.total}
      </span>
      <span className="flex gap-2">
        <Button disabled={page.page <= 1} onClick={() => onPage(page.page - 1)}>
          Previous
        </Button>
        <Button disabled={page.page >= last} onClick={() => onPage(page.page + 1)}>
          Next
        </Button>
      </span>
    </nav>
  );
}
