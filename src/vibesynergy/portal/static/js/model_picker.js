// The model picker of Coach → Settings → Tasks (#295) and the reasoning per task (#291):
// pure helpers over the provider lists the server keeps (`catalog`) and its hints for
// models a list does not describe. No imports, so the node tests run it as is.

const NONE = { kind: "none", values: [] };

// What a model takes: from the provider's list where it says, else the first hint that
// matches the id (the same rule as catalog.hinted on the server).
export function reasoningSpec(catalog, hints, provider, model) {
  const listed = ((catalog || {})[provider]?.models || []).find((m) => m.id === model);
  if (listed?.reasoning) return listed.reasoning;
  for (const hint of hints || []) {
    if (hint.provider === provider && new RegExp(hint.pattern).test(model || "")) {
      return { kind: hint.kind, values: [...hint.values] };
    }
  }
  return NONE;
}

// The level a run sends for `chosen` (the same rule as catalog.resolve): the chosen one when
// the model takes it, else the nearest lower one, else the lowest; null without a setting.
export function resolveLevel(spec, chosen, levels) {
  const values = spec?.values || [];
  if (spec?.kind === "none" || !values.length) return null;
  if (values.includes(chosen)) return chosen;
  const rank = levels.includes(chosen) ? levels.indexOf(chosen) : levels.indexOf("high");
  const lower = values.filter((v) => levels.indexOf(v) <= rank);
  return lower.length ? lower[lower.length - 1] : values[0];
}

// A line under the model field: the provider's display name, or that the model has left
// the provider's list. Nothing before the first fetch (the known list is no reference).
export function modelNote(catalog, provider, model) {
  const list = (catalog || {})[provider];
  if (!list || !model) return { kind: "", name: "" };
  const listed = (list.models || []).find((m) => m.id === model);
  if (listed) return { kind: "name", name: listed.name || "" };
  return list.source === "provider" ? { kind: "missing", name: "" } : { kind: "", name: "" };
}
