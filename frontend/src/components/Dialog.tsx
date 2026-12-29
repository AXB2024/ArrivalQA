import { useEffect, useRef } from "react";
import type { ReactNode } from "react";

/** A native modal dialog: the browser traps focus and blocks the page behind it. */
export function Dialog({ title, children, onClose, wide = false }: { title: string; children: ReactNode; onClose?: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault(); // Escape: the parent decides whether this may close
        onClose?.();
      }}
      className={`m-auto ${wide ? "w-[min(56rem,calc(100vw-2rem))]" : "w-[min(26rem,calc(100vw-2rem))]"} rounded-lg border border-line bg-surface p-5 text-ink shadow-xl backdrop:bg-black/40`}
    >
      <h2 className="mb-3 text-base font-semibold">{title}</h2>
      {children}
    </dialog>
  );
}
