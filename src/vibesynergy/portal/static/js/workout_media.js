// The workout's photos and videos on its page (#114): the ones you add, and the ones on its
// Strava and Garmin copies, which come in by themselves. A video plays in the browser's own
// player, from a copy without the file's metadata; the poster is one of its frames. Strava and Garmin take no photos from other
// apps, so a photo added here stays in VibeSynergy. Removing one only removes it here; it
// stays on Strava and Garmin and can be put back from the history.
//
// A shared page shows the photos only (no buttons, no history, never a removed photo).
import { summarySpan } from "./accordion.js";
import { get, post, upload, url } from "./api.js";
import { esc, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";

const SOURCE = { vs: "VibeSynergy", strava: "Strava", garmin: "Garmin" };
const ACTION = { added: N("Added"), merged: N("Also came in"), removed: N("Removed"), restored: N("Put back"), edited: N("Changed"), undone: N("Change undone") };
// Who sees an item. A new one is private; share links show only "share" and the later "public_candidate".
const VISIBILITY = { private: N("Only you"), share: N("On share links"), public_candidate: N("Offered for publishing") };
const ACCEPT = "image/jpeg,image/png,image/webp,image/gif,video/mp4,video/quicktime,.mp4,.mov";
const VIDEO_FILE = /\.(mp4|mov|m4v)$/i;

function photoUrl(id, size) {
  return url(`activity-media/photo/${encodeURIComponent(id)}`, { size });
}

// `v` names the playable copy, so a copy made again is never taken from the browser's cache.
function videoUrl(p) {
  return url(`activity-media/video/${encodeURIComponent(p.id)}`, { v: p.stream || "" });
}

function altText(p, n, total) {
  if (p.caption) return p.caption;
  return p.kind === "video" ? t("Video {n} of {total}", { n, total }) : t("Photo {n} of {total}", { n, total });
}

// 75 -> "1:15"
export function clock(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function itemHtml(p, alt) {
  if (p.kind === "video") {
    return `<video controls preload="none" playsinline poster="${esc(photoUrl(p.id, "thumb"))}" aria-label="${esc(alt)}"><source src="${esc(videoUrl(p))}" type="video/mp4"></video>`;
  }
  return `<a href="${esc(photoUrl(p.id, "display"))}" target="_blank" rel="noopener" aria-label="${esc(t("{photo}, full size", { photo: alt }))}"><img src="${esc(photoUrl(p.id, "thumb"))}" alt="${esc(alt)}" loading="lazy" decoding="async"></a>`;
}

// "Strava", "Garmin" or both, in words.
function places(list) {
  const named = list.filter((s) => s === "strava" || s === "garmin");
  if (named.length > 1) return t("Strava and Garmin");
  return named.length ? SOURCE[named[0]] : "";
}

function placeText(p) {
  const from = places(p.places);
  return from ? t("From {places}", { places: from }) : "";
}

// The edit form of one item: caption and visibility, saved only by the Save button.
function editHtml(p, n, draft) {
  const caption = draft?.caption ?? p.caption ?? "";
  const visibility = draft?.visibility ?? p.visibility;
  const choices = ["private", "share", ...(p.visibility === "public_candidate" ? ["public_candidate"] : [])];
  const options = choices.map((v) => `<option value="${esc(v)}"${v === visibility ? " selected" : ""}>${esc(t(VISIBILITY[v]))}</option>`).join("");
  return `<form data-dirty-key="media-${esc(p.id)}" class="wm-edit" data-wm-form="${esc(p.id)}">
    <div class="field"><label for="wm-caption-${n}">${esc(t("Caption"))}</label>
      <input class="btn" id="wm-caption-${n}" name="caption" type="text" maxlength="500" value="${esc(caption)}" data-wm-caption></div>
    <div class="field"><label for="wm-visibility-${n}">${esc(t("Who can see this"))}</label>
      <select class="btn" id="wm-visibility-${n}" name="visibility" data-wm-visibility aria-describedby="wm-visibility-help-${n}">${options}</select>
      <p class="sub field-help" id="wm-visibility-help-${n}">${esc(t("Share links show only what is set to share links. An AI app you allowed to see photos can see everything that is not removed."))}</p></div>
    <div class="ql-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
      <button class="btn" type="button" data-wm-cancel>${esc(t("Cancel"))}</button></div></form>`;
}

function gridHtml(photos, shared, editing, drafts) {
  const total = photos.length;
  const items = photos.map((p, i) => {
    const alt = altText(p, i + 1, total);
    const video = p.kind === "video";
    const from = [video && p.duration_s ? clock(p.duration_s) : "", placeText(p)].filter(Boolean).join(" · ");
    const label = video ? t("Remove video {n}", { n: i + 1 }) : t("Remove photo {n}", { n: i + 1 });
    const editLabel = video ? t("Edit video {n}", { n: i + 1 }) : t("Edit photo {n}", { n: i + 1 });
    const remove = shared ? "" : `<button class="btn wm-remove" type="button" data-wm-remove="${esc(p.id)}" aria-label="${esc(label)}">${esc(t("Remove"))}</button>`;
    const edit = shared ? "" : `<button class="btn" type="button" data-wm-edit="${esc(p.id)}" aria-label="${esc(editLabel)}" aria-expanded="${editing === p.id}">${esc(t("Edit"))}</button>`;
    const who = shared ? "" : t(VISIBILITY[p.visibility] || p.visibility);
    const info = [from, who].filter(Boolean).join(" · ");
    return `<li${editing === p.id ? ' class="wm-editing"' : ""}>${itemHtml(p, alt)}
      ${info || remove ? `<div class="wm-meta">${info ? `<span class="sub">${esc(info)}</span>` : ""}<span class="wm-buttons">${edit}${remove}</span></div>` : ""}
      ${editing === p.id ? editHtml(p, i + 1, drafts[p.id]) : ""}</li>`;
  }).join("");
  return `<ul class="wm-grid" role="list">${items}</ul>`;
}

function whereText(d) {
  const from = places(d.from || []);
  const kept = t("Photos and videos you add stay in VibeSynergy: Strava and Garmin take none from other apps. Removing one only removes it here.");
  if (!from) return kept;
  return `${t("Photos and videos on {places} come in by themselves.", { places: from })} ${kept}`;
}

function historyHtml(d, tz) {
  const removed = d.removed || [];
  const rows = d.history || [];
  if (!rows.length && !removed.length) return "";
  const back = removed.map((p) => `<li class="wm-removed"><img src="${esc(photoUrl(p.id, "thumb"))}" alt="${esc(p.caption || (p.kind === "video" ? t("Removed video") : t("Removed photo")))}" loading="lazy">
      <button class="btn" type="button" data-wm-restore="${esc(p.id)}">${esc(t("Put back"))}</button></li>`).join("");
  const changes = rows.map((h) => {
    const what = h.action === "merged"
      ? t("Also came in from {source}", { source: SOURCE[h.source] || h.source })
      : `${SOURCE[h.source] || h.source} · ${t(ACTION[h.action] || h.action)}`;
    const which = h.number ? ` · ${h.kind === "video" ? t("video {n}", { n: h.number }) : t("photo {n}", { n: h.number })}` : "";
    return `<li><div class="sub">${esc(what)}${esc(which)} · <time datetime="${esc(h.at)}">${esc(userDateTime(h.at, tz))}</time></div></li>`;
  }).join("");
  return `<details class="wt-history" name="wt-history" data-wm-history><summary>${esc(t("History ({n})", { n: rows.length }))} ${summarySpan(rows.length ? t("Latest: {when}", { when: userDateTime(rows[0].at, tz) }) : t("Removed photos and videos"))}</summary>
    ${back ? `<h3>${esc(t("Removed photos and videos"))}</h3><ul class="wm-grid" role="list">${back}</ul>` : ""}
    <ol class="wt-versions">${changes}</ol></details>`;
}

export function mediaHtml(d, { shared, tz, editing = null, drafts = {}, titleId = "wm-title" }) {
  const photos = d.photos || [];
  const grid = photos.length ? gridHtml(photos, shared, editing, drafts) : shared ? "" : `<p class="sub">${esc(t("No photos or videos yet."))}</p>`;
  if (shared) return `<h2 id="${esc(titleId)}">${t("Photos and videos")}</h2>${grid}`;
  return `<h2 id="wm-title">${t("Photos and videos")}</h2>
    <div data-wm-photos tabindex="-1">${grid}</div>
    <div class="ql-actions"><button class="btn" type="button" data-wm-add aria-describedby="wm-where">${esc(t("Add photos or videos"))}</button>
      <input type="file" accept="${ACCEPT}" multiple hidden data-wm-file></div>
    <p class="sub" id="wm-where">${esc(whereText(d))}</p>
    <p class="sub" role="status" data-wm-status></p>
    ${historyHtml(d, tz)}`;
}

// What an upload did, in one or two short sentences.
export function resultText(results, maxMb, maxVideoMb) {
  const added = (r) => r.state === "added" || r.restored;
  const photos = results.filter((r) => added(r) && r.kind !== "video").length;
  const videos = results.filter((r) => added(r) && r.kind === "video").length;
  const same = results.filter((r) => r.state === "same" && !r.restored).length;
  const parts = [];
  if (photos) parts.push(t("Photos added: {n}.", { n: photos }));
  if (videos) parts.push(t("Videos added: {n}.", { n: videos }));
  if (same) parts.push(t("Already here: {n}.", { n: same }));
  for (const r of results.filter((x) => x.state === "refused")) {
    const mb = VIDEO_FILE.test(r.file) ? maxVideoMb : maxMb;
    if (r.code === "too_large") parts.push(t("{file} is larger than {mb} MB.", { file: r.file, mb }));
    else if (r.code === "too_many") parts.push(t("This workout has as many photos and videos as it can hold."));
    else if (r.code === "no_video_tool") parts.push(t("{file} is a video, and videos can't be added here yet. Photos still can.", { file: r.file }));
    else parts.push(t("{file} can't be shown. Choose a JPEG, PNG, WebP or GIF photo, or an MP4 or MOV video.", { file: r.file }));
  }
  return parts.join(" ");
}

// Mount the card into `el`. A shared page with no photos shows nothing.
export async function workoutMedia(el, id, { stale, tz, shared = false, titleId }) {
  if (!el) return;
  let data;
  try {
    data = (await get("activity-media", { id })).data;
  } catch (error) {
    if (!shared && !stale() && el.isConnected) {
      el.innerHTML = `<p class="sub error-text">${esc(error.message)}</p>`;
      el.hidden = false;
    }
    return;
  }
  if (stale() || !el.isConnected) return;
  if (shared && !(data.photos || []).length) return;

  // The item whose edit form is open, and what was typed in it so far (kept across a redraw).
  let editing = null;
  const drafts = {};

  const draw = (message, focus, error = false, undo = null) => {
    const open = el.querySelector("[data-wm-history]")?.open;
    el.innerHTML = mediaHtml(data, { shared, tz, editing, drafts, titleId });
    el.hidden = false;
    if (shared) return;
    if (open) el.querySelector("[data-wm-history]").open = true;
    bind();
    const status = el.querySelector("[data-wm-status]");
    if (message) status.textContent = message;
    status.classList.toggle("error-text", error);
    if (undo) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      button.dataset.wmUndo = String(undo);
      button.textContent = t("Undo");
      status.append(" ", button);
      button.addEventListener("click", () => undoChange(undo));
    }
    if (focus) (el.querySelector(focus) || el.querySelector("[data-wm-photos]"))?.focus();
  };

  const busy = () => {
    const status = el.querySelector("[data-wm-status]");
    status.classList.remove("error-text");
    status.textContent = t("Saving…");
  };

  const change = async (path, media) => {
    busy();
    try {
      const reply = await post(path, { id, media });
      if (stale() || !el.isConnected) return;
      data = { ...data, ...reply.data };
      draw(path.endsWith("restore") ? t("Put back.") : t("Removed from VibeSynergy. Nothing is deleted on Strava or Garmin."), "[data-wm-photos]");
    } catch (error) {
      el.querySelector("[data-wm-status]").classList.add("error-text");
      el.querySelector("[data-wm-status]").textContent = t("Not saved: {error}", { error: error.message });
    }
  };

  const save = async (form) => {
    const media = form.dataset.wmForm;
    busy();
    try {
      const reply = await post("activity-media/edit", {
        id,
        media,
        caption: form.querySelector("[data-wm-caption]").value,
        visibility: form.querySelector("[data-wm-visibility]").value,
      });
      if (stale() || !el.isConnected) return;
      const { change, ...rest } = reply.data;
      data = { ...data, ...rest };
      editing = null;
      delete drafts[media];
      draw(change ? t("Saved.") : t("Nothing was changed."), `[data-wm-edit="${CSS.escape(media)}"]`, false, change);
    } catch (error) {
      const status = el.querySelector("[data-wm-status]");
      status.classList.add("error-text");
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
  };

  const undoChange = async (change) => {
    busy();
    try {
      const reply = await post("activity-media/undo", { id, change });
      if (stale() || !el.isConnected) return;
      const { change: _none, ...rest } = reply.data;
      data = { ...data, ...rest };
      draw(t("Change undone."), "[data-wm-photos]");
    } catch (error) {
      const status = el.querySelector("[data-wm-status]");
      status.classList.add("error-text");
      status.textContent = t("Not undone: {error}", { error: error.message });
    }
  };

  const bind = () => {
    for (const button of el.querySelectorAll("[data-wm-edit]")) {
      button.addEventListener("click", () => {
        editing = editing === button.dataset.wmEdit ? null : button.dataset.wmEdit;
        draw(null, editing ? "[data-wm-caption]" : `[data-wm-edit="${CSS.escape(button.dataset.wmEdit)}"]`);
      });
    }
    for (const form of el.querySelectorAll("[data-wm-form]")) {
      const remember = () => {
        drafts[form.dataset.wmForm] = {
          caption: form.querySelector("[data-wm-caption]").value,
          visibility: form.querySelector("[data-wm-visibility]").value,
        };
      };
      form.addEventListener("input", remember);
      form.addEventListener("change", remember);
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        save(form);
      });
      form.querySelector("[data-wm-cancel]").addEventListener("click", () => {
        const media = form.dataset.wmForm;
        editing = null;
        delete drafts[media];
        draw(null, `[data-wm-edit="${CSS.escape(media)}"]`);
      });
    }
    const input = el.querySelector("[data-wm-file]");
    el.querySelector("[data-wm-add]")?.addEventListener("click", () => input.click());
    input?.addEventListener("change", async () => {
      const files = [...input.files];
      if (!files.length) return;
      busy();
      try {
        const reply = await upload("activity-media/upload", files, { id });
        if (stale() || !el.isConnected) return;
        const { results, ...rest } = reply.data;
        data = { ...data, ...rest };
        const refused = results.some((r) => r.state === "refused");
        draw(resultText(results, data.max_mb, data.max_video_mb), "[data-wm-add]", refused && results.every((r) => r.state === "refused"));
      } catch (error) {
        const status = el.querySelector("[data-wm-status]");
        status.classList.add("error-text");
        status.textContent = t("Not saved: {error}", { error: error.message });
      }
    });
    for (const button of el.querySelectorAll("[data-wm-remove]")) {
      button.addEventListener("click", () => change("activity-media/remove", button.dataset.wmRemove));
    }
    for (const button of el.querySelectorAll("[data-wm-restore]")) {
      button.addEventListener("click", () => change("activity-media/restore", button.dataset.wmRestore));
    }
  };

  draw();
}
