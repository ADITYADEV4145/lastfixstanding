/** The same key for every press in this tab, so a second press cannot start a second run. */
export function runKey(experimentId: string): string {
  const slot = `forkcast-run-${experimentId}`;
  try {
    const known = sessionStorage.getItem(slot);
    if (known) return known;
  } catch {
    return fresh();
  }
  const key = fresh();
  sessionStorage.setItem(slot, key);
  return key;
}

function fresh(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}
