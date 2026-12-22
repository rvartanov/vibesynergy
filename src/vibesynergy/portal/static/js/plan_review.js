// A finding of the plan review (#61) under "Waiting for you", in its own words: ignore it,
// undo that, or say why. Only its own line is drawn again, so a comment being typed at
// another finding stays.
import { post } from "./api.js";
import { esc, longDate } from "./format.js";
import { t } from "./i18n.js";

function ignoredHtml(n) {
  const id = `plan-review-comment-${n.ref}`;
  return `<p class="actions"><span class="sub">${esc(t("You ignored this."))}</span>
      <button class="btn" type="button" data-review-act="restore">${esc(t("Undo"))}</button></p>
    ${n.comment ? `<p class="sub">${esc(t("Your comment: {text}", { text: n.comment }))}</p>` : ""}
    <details name="plan-review-comment"><summary>${esc(n.comment ? t("Change your comment") : t("Add a comment"))}</summary>
      <form data-review-comment>
        <label for="${esc(id)}">${esc(t("Your comment for your AI coach"))}</label>
        <textarea id="${esc(id)}" name="text" rows="3" maxlength="2000" required>${esc(n.comment || "")}</textarea>
        <p><button class="btn" type="submit">${esc(t("Send comment"))}</button></p>
      </form></details>`;
}

export function planReviewHtml(n, stamp) {
  const day = longDate(n.date);
  const head = n.name ? `${n.name}, ${day}` : t("The week of {day}", { day });
  const name = n.level === "problem" && !n.ignored ? "warning" : "info";
  const acts = n.ignored
    ? ignoredHtml(n)
    : `<p class="actions"><button class="btn" type="button" data-review-act="ignore">${esc(t("Ignore"))}</button></p>`;
  return `<li data-plan-review="${esc(n.ref)}"><span class="chip ${name}">${esc(t("Plan review"))}</span>${stamp}
    <a href="${esc(n.link)}">${esc(head)}</a>
    <p class="sub">${esc(n.found)} ${esc(n.fix)}</p>${acts}
    <p class="sub" data-review-status role="status" tabindex="-1"></p></li>`;
}

const DONE = {
  ignore: () => t("Ignored. Your AI coach leaves it too."),
  restore: () => t("The finding is back."),
  comment: () => t("Your AI coach reads your comment at its next run."),
};

/** Wire the finding in ``row``; ``stampOf`` gives the moment beside the new line. */
export function bindPlanReview(row, stampOf) {
  const status = row.querySelector("[data-review-status]");
  const act = async (action, body, button) => {
    button.disabled = true;
    status.textContent = t("Saving…");
    try {
      const { data } = await post(`plan_review/${row.dataset.planReview}/${action}`, body);
      if (!row.isConnected) return;
      const box = document.createElement("ul");
      box.innerHTML = planReviewHtml(data.item, stampOf(data.item));
      const fresh = box.firstElementChild;
      row.replaceWith(fresh);
      bindPlanReview(fresh, stampOf);
      const said = fresh.querySelector("[data-review-status]");
      said.textContent = DONE[action]();
      said.focus();
    } catch (error) {
      button.disabled = false;
      status.textContent = t(error.message);
    }
  };
  row.querySelector("[data-review-act]").addEventListener("click", (event) => {
    act(event.currentTarget.dataset.reviewAct, {}, event.currentTarget);
  });
  row.querySelector("[data-review-comment]")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    act("comment", { text: form.elements.text.value }, form.querySelector("button"));
  });
}
