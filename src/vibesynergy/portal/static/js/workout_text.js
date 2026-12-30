// A plan workout's text (intervals.icu workout syntax) as structure you can scan:
// the intro as text, section heads (warm-up, main set, 8x), one line per step with the zone
// mark (Z1…Z7 swatch + label, never colour alone), and a strength block ([garmin]) as
// exercises with sets, reps, weight and rest. Each exercise is a numbered row that opens to
// its explanation and pictures from the exercise library (#300, exercise_info.js), one open at
// a time per workout; a long explanation stays out of the way until you want it. The closed
// row shows the name, what to do, and a symbol for each thing it holds (an explanation,
// pictures), so you see at once that there is more. Everything is
// escaped; unknown lines stay text, so nothing the coach wrote disappears.
import { bindExerciseInfo } from "./exercise_info.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";
import { sourceText } from "./strength_source.js";
import { readHtml } from "./workout_read.js";
import { zoneBadge } from "./zone_presentation.js";

const REPEAT = /^(\d+)\s*x$/i;
const STEP = /^-\s+/;

// The section names the plan text carries in English (intervals.icu syntax), in the athlete's
// language; any other head stays as the coach wrote it.
function headText(head) {
  const known = {
    warmup: () => t("Warmup"),
    "main set": () => t("Main set"),
    cooldown: () => t("Cooldown"),
  };
  return (known[head.trim().toLowerCase()] || (() => head))();
}

// One step's text with its zone marks and rest wording; "15m free" is "15 min free".
function stepHtml(text) {
  const free = /^(\d+[smh])\s+free$/i.exec(text.trim());
  if (free) return esc(t("{time} free", { time: duration(free[1]) }));
  const kinds = { rest: t("rest"), recovery: t("recovery"), warmup: t("warm up"), cooldown: t("cool down") };
  return esc(text)
    // "2m free intensity=recovery" is "2 min, recovery"; "20s intensity=rest" is "20 s rest".
    .replace(/\b(\d+[smh])(?:\s+free)?(?=\s+intensity=(?:rest|recovery|warmup|cooldown)\b)/g, (_, time) => esc(duration(time)))
    .replace(/\b(\d+[smh])\s+free\b/g, (_, time) => esc(t("{time} free", { time: duration(time) })))
    // A length on its own: at the start of the step, or right after its effort.
    .replace(/^(|.*\(RPE [^)]*\)\s+)(\d+[smh])(?=\s|$)/, (_, before, time) => `${before}${esc(duration(time))}`)
    .replace(/\bintensity=rest\b/g, esc(kinds.rest))
    .replace(/\s+intensity=(recovery|warmup|cooldown)\b/g, (_, kind) => `, ${esc(kinds[kind])}`)
    .replace(/\bZ([1-7])\b/g, (_, n) => zoneBadge(Number(n)));
}

function duration(value) {
  const m = /^(\d+)(s|m|h)$/.exec(value || "");
  if (!m) return value || "";
  const n = Number(m[1]);
  if (m[2] === "h") return t("{n} h", { n });
  if (m[2] === "m") return t("{n} min", { n });
  return n >= 60 && n % 60 === 0 ? t("{n} min", { n: n / 60 }) : t("{n} s", { n });
}

// `SQUAT/BARBELL_BACK_SQUAT sets=3 reps=10 rest=120s weight=60kg "Back squat"` → parts.
export function parseExercise(line) {
  const label = /"([^"]*)"\s*$/.exec(line)?.[1] || "";
  const head = line.replace(/"[^"]*"\s*$/, "").trim().split(/\s+/);
  const options = Object.fromEntries(
    head.slice(1).filter((p) => p.includes("=")).map((p) => p.split("=", 2)),
  );
  const name = head[0] || "";
  const fallback = (name.split("/").pop() || name).replaceAll("_", " ").toLowerCase();
  return { name, label: label || fallback, options };
}

// Lines that are not an exercise: the warm-up and cool-down of a strength session.
const NOT_EXERCISE = new Set(["warmup", "cooldown", "rest"]);

function exerciseHtml(line, group) {
  const { name, label, options } = parseExercise(line);
  const facts = [];
  if (options.sets && options.reps) facts.push(t("{sets} × {reps}", { sets: options.sets, reps: options.reps }));
  else if (options.reps) facts.push(t("{reps} reps", { reps: options.reps }));
  if (options.time) facts.push((options.sets && options.sets !== "1" ? `${options.sets} × ` : "") + duration(options.time));
  if (options.side === "both") facts.push(t("both sides"));
  if (options.weight) {
    const kg = /^(\d+(?:[.,]\d+)?)(kg|lb)$/.exec(options.weight);
    facts.push(options.weight === "bw" ? t("bodyweight") : kg ? `${kg[1]} ${kg[2]}` : options.weight);
  }
  if (options.rest) facts.push(t("rest {time}", { time: duration(options.rest) }));
  const dose = facts.length ? `<p class="exercise-dose">${esc(facts.join(" · "))}</p>` : "";
  if (NOT_EXERCISE.has(name.toLowerCase())) {
    return `<li class="exercise-card is-plain"><p class="exercise-title"><span class="exercise-name">${esc(label)}</span></p>${dose}</li>`;
  }
  const data = `data-exercise-code="${esc(name)}" data-exercise-label="${esc(label)}"`;
  // Where the weight comes from (#448): inside the open row, never in what to do.
  const from = options.weight && sourceText(options.src) ? `<p class="sub exercise-source">${esc(t("Weight"))}: ${esc(sourceText(options.src))}</p>` : "";
  // Closed: the name, what to do and the symbols (filled in as soon as the library is read).
  const todo = facts.length ? `<span class="exercise-dose">${esc(facts.join(" · "))}</span>` : "";
  return `<li class="exercise-card"><details class="collapsible exercise-info" name="${group}" ${data}><summary><span class="exercise-title"><span class="exercise-name">${esc(label)}</span> <span class="exercise-marks" data-exercise-marks></span></span>${todo}</summary>${from}<div class="exercise-explain" data-exercise-body></div></details></li>`;
}

// Each workout's exercises are their own group: one open at a time within it.
let groups = 0;
if (typeof document !== "undefined") bindExerciseInfo(document);

// Split into blocks: text, head, steps, exercises (the [garmin] block, up to a blank line).
export function parseWorkout(description) {
  const lines = String(description || "").replaceAll("\r", "").split("\n");
  const blocks = [];
  let i = 0;
  const next = (n) => (lines[n] || "").trim();
  const push = (type, value) => {
    const last = blocks[blocks.length - 1];
    if (last && last.type === type && type !== "head") last.items.push(value);
    else blocks.push({ type, items: [value] });
  };
  while (i < lines.length) {
    const line = lines[i].trim();
    i += 1;
    if (!line) {
      blocks.push({ type: "gap", items: [] });
      continue;
    }
    if (line.toLowerCase() === "[garmin]") {
      while (i < lines.length && lines[i].trim()) {
        // "sport mobility" or "sport core" only tells Garmin the workout type (#126, #250).
        if (!/^sport\s/i.test(lines[i].trim())) push("exercises", lines[i].trim());
        i += 1;
      }
      continue;
    }
    if (STEP.test(line)) push("steps", line.replace(STEP, ""));
    else if (REPEAT.test(line) || STEP.test(next(i)) || REPEAT.test(next(i))) push("head", line);
    else push("text", line);
  }
  return blocks.filter((b, n) => b.type !== "gap" || (n > 0 && blocks[n - 1].type !== "gap"));
}

// In plain words first (workout_read.js), with the zones and percentages the plan is written in
// behind a tap; without that, those zones and percentages alone.
export function workoutHtml(description, sport) {
  const plain = readHtml(description, sport);
  if (!plain) return planHtml(description);
  return `<div class="plan-note workout-text">${plain}<details class="wr-plan"><summary>${esc(t("Zones and percentages"))}</summary>${planHtml(description)}</details></div>`;
}

function planHtml(description) {
  const blocks = parseWorkout(description);
  if (!blocks.some((b) => b.type === "steps" || b.type === "exercises")) {
    // Free text only: keep it as the coach wrote it.
    return `<div class="plan-note">${esc(String(description || "").trim()).replaceAll("\n", "<br>")}</div>`;
  }
  // A strength block carries its length as one free step ("Main set", "- 40m free") for
  // intervals.icu; the athlete reads the exercises, so that line is left out here.
  const strength = blocks.some((b) => b.type === "exercises");
  const timeOnly = (b) => b?.type === "steps" && b.items.length === 1 && /^\d+[smh]\s+free$/i.test(b.items[0].trim());
  const shown = strength ? blocks.filter((b, n) => !timeOnly(b) && !(b.type === "head" && timeOnly(blocks[n + 1]))) : blocks;
  const html = shown.map((block) => {
    if (block.type === "text") return `<p>${block.items.map(esc).join("<br>")}</p>`;
    if (block.type === "head") {
      const head = block.items[0];
      const repeat = REPEAT.exec(head);
      return `<p class="workout-head"><b>${esc(repeat ? t("{n}× repeat", { n: repeat[1] }) : headText(head))}</b></p>`;
    }
    if (block.type === "steps") return `<ul class="workout-steps">${block.items.map((s) => `<li>${stepHtml(s)}</li>`).join("")}</ul>`;
    if (block.type === "exercises") {
      groups += 1;
      return `<ol class="workout-exercises">${block.items.map((line) => exerciseHtml(line, `exercises-${groups}`)).join("")}</ol>`;
    }
    return "";
  });
  return `<div class="plan-note workout-text">${html.join("")}</div>`;
}
