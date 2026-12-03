// Accordions: a group of `<details name="…">` keeps one item open at a time (#247).
// Browsers with exclusive `<details name>` do this themselves; this listener does the same
// where they don't, for every named group inside `root`. Bound once per root.

const bound = new WeakSet();

export function oneOpenPerGroup(root = document) {
  if (bound.has(root)) return;
  bound.add(root);
  root.addEventListener("toggle", (event) => {
    const opened = event.target;
    if (!(opened instanceof HTMLDetailsElement) || !opened.open) return;
    const group = opened.getAttribute("name");
    if (!group) return;
    for (const other of root.querySelectorAll("details[name][open]")) {
      if (other !== opened && other.getAttribute("name") === group) other.open = false;
    }
  }, true);
}

// The one key of `keys` to draw open: the first of them that `open` holds, else none.
export function firstOpen(keys, open) {
  return keys.find((k) => open?.has?.(k)) ?? null;
}
