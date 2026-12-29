import { useEffect, useState } from "react";

import { TextField } from "./ui";

/** A text filter that applies on Enter or when leaving the field, not on every key. */
export function TextFilter({ label, value, placeholder, onApply }: { label: string; value: string; placeholder?: string; onApply: (value: string) => void }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const apply = () => {
    if (draft.trim() !== value) onApply(draft.trim());
  };
  return (
    <TextField
      label={label}
      value={draft}
      placeholder={placeholder}
      maxLength={32}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={apply}
      onKeyDown={(event) => event.key === "Enter" && apply()}
    />
  );
}
