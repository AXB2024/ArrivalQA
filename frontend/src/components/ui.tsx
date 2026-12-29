// Small building blocks shared by every page.
import { useId } from "react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

import { errorMessage } from "../api/client";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <div className="mt-1 text-sm text-muted">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Panel({ title, actions, children, flush = false }: { title?: string; actions?: ReactNode; children: ReactNode; flush?: boolean }) {
  return (
    <section className="min-w-0 rounded-lg border border-line bg-surface">
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
          {title && <h2 className="text-sm font-semibold">{title}</h2>}
          {actions}
        </div>
      )}
      <div className={flush ? "" : "p-4"}>{children}</div>
    </section>
  );
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary"; busy?: boolean };

export function Button({ variant = "secondary", busy = false, disabled, children, className = "", ...rest }: ButtonProps) {
  const look =
    variant === "primary"
      ? "border-accent bg-accent text-white hover:bg-[#1757ac]"
      : "border-line-strong bg-surface hover:bg-canvas";
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled || busy}
      aria-busy={busy}
      className={`rounded-md border px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-55 ${look} ${className}`}
    >
      {children}
    </button>
  );
}

const CONTROL = "w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm disabled:opacity-55";

function Field({ id, label, hint, children }: { id: string; label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-muted">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </div>
  );
}

export function TextField({ label, hint, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: ReactNode }) {
  const id = useId();
  return (
    <Field id={id} label={label} hint={hint}>
      <input id={id} className={CONTROL} {...rest} />
    </Field>
  );
}

export function TextArea({ label, hint, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & { label: string; hint?: ReactNode }) {
  const id = useId();
  return (
    <Field id={id} label={label} hint={hint}>
      <textarea id={id} rows={4} className={CONTROL} {...rest} />
    </Field>
  );
}

export interface Option {
  value: string;
  label: string;
}

type SelectProps = Omit<SelectHTMLAttributes<HTMLSelectElement>, "onChange"> & {
  label: string;
  hint?: ReactNode;
  options: Option[];
  /** Text of the empty choice; leave out when a value is always selected. */
  placeholder?: string;
  onChange: (value: string) => void;
};

export function Select({ label, hint, options, placeholder, onChange, ...rest }: SelectProps) {
  const id = useId();
  return (
    <Field id={id} label={label} hint={hint}>
      <select id={id} className={CONTROL} {...rest} onChange={(event) => onChange(event.target.value)}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

export function FilterBar({ children }: { children: ReactNode }) {
  return (
    <div role="search" className="mb-4 grid grid-cols-2 items-end gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {children}
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <p role="status" className="px-4 py-10 text-center text-sm text-muted">
      {what}…
    </p>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-4 py-10 text-center text-sm">
      <p className="font-medium">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-muted">{children}</div>}
    </div>
  );
}

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-critical/40 bg-critical/5 px-3 py-2 text-sm">
      <span>{errorMessage(error)}</span>
      {onRetry && <Button onClick={onRetry}>Try again</Button>}
    </div>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <div role="status" className="rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm">
      {children}
    </div>
  );
}

/** Loading, error, then content; every page goes through this for its main data. */
export function Loaded<T>({ state, what, children }: { state: { data: T | null; error: unknown; loading: boolean; reload: () => void }; what?: string; children: (data: T) => ReactNode }) {
  const problem = state.error !== null && (
    <div className="p-4">
      <ErrorNotice error={state.error} onRetry={state.reload} />
    </div>
  );
  if (state.data === null) return problem || <Loading what={what} />;
  // Always the same wrapper, so a reload never remounts (and empties) a form inside.
  return (
    <>
      {problem}
      <div className={state.loading ? "opacity-60" : ""}>{children(state.data)}</div>
    </>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-4 gap-y-2 text-sm">
      {items.map(([term, value]) => (
        <div key={term} className="contents">
          <dt className="text-muted">{term}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
