// What went wrong with a sign-in through your own service (#1139): the callback sends the
// browser back with one fixed word in the address, never a text of its own.
import { N } from "./i18n.js";

const PROBLEMS = {
  not_connected: N("Your account is not connected to this service yet. Log in the way you always do and connect it in Settings → Account."),
  not_allowed: N("The sign-in service does not let you use VibeSynergy. Log in another way."),
  unavailable: N("The sign-in service does not answer. Log in another way."),
  expired: N("This took too long or was started elsewhere. Try again."),
  locked: N("Too many attempts. Try again in 15 minutes."),
  off: N("This way to log in is off."),
  refused: N("That did not work. Try again or log in another way."),
};

// The text for the word in the address, once: the word leaves the address bar.
export function serviceProblem() {
  const url = new URL(location.href);
  const kind = url.searchParams.get("service");
  if (kind === null) return null;
  url.searchParams.delete("service");
  history.replaceState(history.state, "", url.pathname + url.search + url.hash);
  return Object.hasOwn(PROBLEMS, kind) ? PROBLEMS[kind] : PROBLEMS.refused;
}
