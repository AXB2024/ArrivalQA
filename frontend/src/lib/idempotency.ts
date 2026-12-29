/** Random hex id. Not crypto.randomUUID(), which browsers only offer on HTTPS or localhost. */
function randomKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Hands out one key per distinct body: sending the same report again reuses its key, so a
 * retry after a lost answer can't file it twice, while an edited report gets a new key. */
export function createIdempotencyKeys(): (body: unknown) => string {
  let last: { body: string; key: string } | null = null;
  return (body) => {
    const text = JSON.stringify(body);
    if (last?.body !== text) last = { body: text, key: randomKey() };
    return last.key;
  };
}
