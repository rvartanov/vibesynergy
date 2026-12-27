// A scan or photo of a lab report (#219): show its pages, let the athlete cover what must not
// leave the device, and only on a tap let the AI read them. What goes out is a new picture with
// the covers painted in, so what is under them, and the place and time a photo carries, stays
// here. The pictures live in memory until the import closes; they are stored nowhere.
import { get, postPage } from "./api.js";
import { SETTINGS_LINK } from "./coach_talk.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

const LONG_SIDE = 2400; // sharp enough for small print on a full page
const MAX_BYTES = 3_500_000; // as the server (``lab_reader.MAX_BYTES``)
export const MAX_PAGES = 20;

const blobOf = (canvas, quality) => new Promise((done, fail) => canvas.toBlob((blob) => (blob ? done(blob) : fail(new Error("no picture"))), "image/jpeg", quality));

/** A page to show: a picture in memory with its address. */
export async function pageOf(canvas) {
  const blob = await blobOf(canvas, 0.92);
  return { blob, src: URL.createObjectURL(blob), width: canvas.width, height: canvas.height };
}

export const dropPages = (pages) => pages.forEach((page) => URL.revokeObjectURL(page.src));

/** The page of a photo, upright; throws for a file the browser cannot show. */
export async function photoPage(file) {
  const picture = await createImageBitmap(file);
  const scale = Math.min(1, LONG_SIDE / Math.max(picture.width, picture.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(picture.width * scale));
  canvas.height = Math.max(1, Math.round(picture.height * scale));
  const paint = canvas.getContext("2d");
  paint.fillStyle = "#fff"; // a see-through picture would turn black as a JPEG
  paint.fillRect(0, 0, canvas.width, canvas.height);
  paint.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return pageOf(canvas);
}

/** The pages of a PDF without words; ``partial`` when it has more than are shown. */
export async function scanPages(bytes) {
  const { pdfPictures } = await import("./lab_pdf.js");
  return pdfPictures(bytes, { side: LONG_SIDE, most: MAX_PAGES, keep: pageOf });
}

// The page with its covers painted over, as a new picture. ``covers`` are parts of the page
// (0 to 1), rounded outwards to whole pixels.
async function covered(page, covers) {
  const picture = await createImageBitmap(page.blob);
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [picture.width, picture.height];
  const paint = canvas.getContext("2d");
  paint.drawImage(picture, 0, 0);
  picture.close();
  paint.fillStyle = "#000";
  for (const { x, y, w, h } of covers) {
    const [left, top] = [Math.floor(x * canvas.width), Math.floor(y * canvas.height)];
    paint.fillRect(left, top, Math.ceil((x + w) * canvas.width) - left, Math.ceil((y + h) * canvas.height) - top);
  }
  for (const quality of [0.85, 0.7, 0.5]) {
    const blob = await blobOf(canvas, quality);
    if (blob.size <= MAX_BYTES) return { blob, src: URL.createObjectURL(blob), width: canvas.width, height: canvas.height };
  }
  throw new Error("too large");
}

const between = (value, low, high) => Math.min(Math.max(value, low), high);
const STEP = 0.02;
const SMALL = 0.01;

export const pageHtml = (page, label, inner = "") => `<div class="lab-page" tabindex="0" role="group" aria-label="${esc(label)}">
  <div class="lab-page-in"><img src="${esc(page.src)}" width="${page.width}" height="${page.height}" alt="">${inner}</div></div>`;
export const pageLabel = (i, n) => (n === 1 ? t("Your report") : t("Page {i} of {n}", { i: i + 1, n }));

// Why the button is grey, and what helps.
const REASONS = {
  off: () => t("An AI coach is needed to read a scan or photo. Set it up in Settings, or add the results by hand."),
  budget: () => t("The AI coach reached its monthly limit. Raise it in Settings, or add the results by hand."),
  no_images: () => t("Your AI model can't read images. Choose another model in Settings, or add the results by hand."),
};

/** Shows the pages in ``host``. ``onRead`` gets ``{pages, shots}``: what the AI copied per page
 * and the pictures it got; ``onManual`` opens the form to type a result. After ``signal``
 * (Cancel) nothing more is sent. */
export async function labScan(host, { pages, signal, cardHtml, cancelHtml, onRead, onManual }) {
  const title = t("This is a scan or photo");
  // The person stands at the top of most pages; the athlete moves the cover or takes it away.
  const covers = pages.map(() => [{ x: 0, y: 0, w: 1, h: 0.14 }]);
  const left = new Set(); // pages that are not sent
  let placing = false;
  let corner = null; // the first corner, {page, x, y}
  let running = false;

  const unavailable = (state) => {
    host.innerHTML = cardHtml(
      title,
      `<p class="actions"><button class="btn primary" type="button" disabled aria-describedby="lab-scan-why">${esc(t("Let AI read this"))}</button></p>
      <p class="sub" id="lab-scan-why">${esc(REASONS[state]())}</p>
      <p class="actions"><button class="btn" type="button" data-scan-manual>${esc(t("Add result"))}</button><a class="btn" href="${SETTINGS_LINK}">${esc(t("Settings"))}</a>${cancelHtml()}</p>`,
    );
    host.querySelector("[data-scan-manual]").addEventListener("click", onManual);
    host.querySelector("h2").focus();
  };

  let state;
  try {
    state = (await get("lab-results/reader")).data.state;
  } catch {
    state = "ok"; // the reading itself says what is wrong
  }
  if (!host.isConnected || signal.aborted) return;
  if (REASONS[state]) return unavailable(state);

  const n = pages.length;
  host.innerHTML = cardHtml(
    title,
    `<p>${esc(t("AI can read the results. The image then goes to the service you chose for AI in Settings."))}</p>
    ${pages
      .map(
        (page, i) => `<div data-scan-page="${i}">${pageHtml(page, pageLabel(i, n))}
        ${n > 1 ? `<label class="lab-pick"><input type="checkbox" checked data-scan-send><span>${esc(t("Send page {i}", { i: i + 1 }))}</span></label>` : ""}
        <p class="actions"><button class="btn" type="button" data-scan-cover aria-pressed="false">${esc(t("Cover another part"))}</button></p></div>`,
      )
      .join("")}
    <p class="sub">${esc(t("Cover your name, date of birth and patient number. What you cover is not sent."))}</p>
    <p class="sub" id="lab-cover-help">${esc(t("Tap a cover to take it away. With the keyboard: arrow keys move it, Shift with an arrow key changes its size."))}</p>
    <p role="status" data-scan-status></p>
    <p class="notice error" role="alert" data-scan-error hidden></p>
    <p class="actions"><button class="btn primary" type="button" data-scan-read>${esc(t("Let AI read this"))}</button>${cancelHtml()}</p>`,
  );
  const say = (text) => (host.querySelector("[data-scan-status]").textContent = text);
  const holder = (i) => host.querySelector(`[data-scan-page="${i}"]`);

  const draw = (i) => {
    const box = holder(i).querySelector(".lab-page-in");
    box.querySelectorAll(".lab-cover").forEach((x) => x.remove());
    covers[i].forEach((cover, k) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "lab-cover";
      button.dataset.cover = k;
      button.textContent = t("Covered");
      button.setAttribute("aria-describedby", "lab-cover-help");
      for (const [side, value] of [["left", cover.x], ["top", cover.y], ["width", cover.w], ["height", cover.h]]) button.style[side] = `${value * 100}%`;
      box.append(button);
    });
  };
  const place = (on) => {
    placing = on;
    corner = null;
    host.querySelectorAll(".lab-corner").forEach((x) => x.remove());
    host.querySelectorAll(".lab-page-in").forEach((x) => x.classList.toggle("placing", on));
    host.querySelectorAll("[data-scan-cover]").forEach((x) => x.setAttribute("aria-pressed", String(on)));
    say(on ? t("Tap two opposite corners of the part to cover, or drag over it.") : "");
  };
  pages.forEach((_, i) => draw(i));

  // A point on a page, in parts of it.
  const pointOf = (event) => {
    const box = event.target.closest(".lab-page-in");
    if (!box) return null;
    const area = box.getBoundingClientRect();
    return { page: Number(box.closest("[data-scan-page]").dataset.scanPage), box, x: between((event.clientX - area.left) / area.width, 0, 1), y: between((event.clientY - area.top) / area.height, 0, 1) };
  };
  const finish = (a, b) => {
    const [w, h] = [Math.abs(a.x - b.x), Math.abs(a.y - b.y)];
    if (w < SMALL && h < SMALL) return false; // a tap
    // One line of small print is thin: the cover is made high enough, around the drag.
    const side = (from, size) => [between(from - Math.max(SMALL - size, 0) / 2, 0, 1 - SMALL), Math.max(size, SMALL)];
    const [[x, wide], [y, high]] = [side(Math.min(a.x, b.x), w), side(Math.min(a.y, b.y), h)];
    const cover = { x, y, w: wide, h: high };
    covers[a.page].push(cover);
    place(false);
    draw(a.page);
    say(t("Covered."));
    return true;
  };
  const mark = (point) => {
    corner = point;
    host.querySelectorAll(".lab-corner").forEach((x) => x.remove());
    const dot = document.createElement("span");
    dot.className = "lab-corner";
    dot.style.left = `${point.x * 100}%`;
    dot.style.top = `${point.y * 100}%`;
    point.box.append(dot);
  };

  const card = host.firstElementChild; // its listeners go with it
  card.addEventListener("pointerdown", (event) => {
    const point = placing && !running ? pointOf(event) : null;
    if (!point) return;
    event.preventDefault();
    if (corner?.page === point.page && finish(corner, point)) return;
    mark(point);
    point.box.setPointerCapture(event.pointerId);
  });
  card.addEventListener("pointerup", (event) => {
    const point = placing && corner ? pointOf(event) : null;
    // A drag ends at the other corner; a tap leaves the first one standing.
    if (point && point.page === corner.page) finish(corner, point);
  });
  card.addEventListener("keydown", (event) => {
    const button = event.target.closest(".lab-cover");
    if (event.key === "Escape" && placing) place(false);
    const move = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] }[event.key];
    if (!button || !move || running) return;
    event.preventDefault();
    const [i, k] = [Number(button.closest("[data-scan-page]").dataset.scanPage), Number(button.dataset.cover)];
    const cover = covers[i][k];
    if (event.shiftKey) {
      cover.w = between(cover.w + move[0], STEP, 1 - cover.x);
      cover.h = between(cover.h + move[1], STEP, 1 - cover.y);
    } else {
      cover.x = between(cover.x + move[0], 0, 1 - cover.w);
      cover.y = between(cover.y + move[1], 0, 1 - cover.h);
    }
    draw(i);
    holder(i).querySelector(`[data-cover="${k}"]`).focus();
  });
  card.addEventListener("click", (event) => {
    if (running) return;
    const cover = event.target.closest(".lab-cover");
    if (cover && !placing) {
      const i = Number(cover.closest("[data-scan-page]").dataset.scanPage);
      covers[i].splice(Number(cover.dataset.cover), 1);
      draw(i);
      say(t("Cover taken away."));
      holder(i).querySelector("[data-scan-cover]").focus();
    } else if (event.target.closest("[data-scan-cover]")) {
      const i = Number(event.target.closest("[data-scan-page]").dataset.scanPage);
      // From the keyboard there is no place to point at: a cover in the middle, to move.
      if (event.detail === 0) {
        covers[i].push({ x: 0.3, y: 0.45, w: 0.4, h: 0.06 });
        draw(i);
        holder(i).querySelector(".lab-cover:last-of-type").focus();
      } else place(!placing);
    } else if (event.target.closest("[data-scan-read]")) read();
  });
  card.addEventListener("change", (event) => {
    if (!event.target.matches("[data-scan-send]")) return;
    const i = Number(event.target.closest("[data-scan-page]").dataset.scanPage);
    if (event.target.checked) left.delete(i);
    else left.add(i);
    host.querySelector("[data-scan-read]").disabled = left.size === n;
  });

  async function read() {
    const error = host.querySelector("[data-scan-error]");
    const locked = [...card.querySelectorAll("[data-scan-read], [data-scan-cover], [data-scan-send], .lab-cover")];
    const lock = (on) => {
      running = on;
      for (const el of locked) el.disabled = on;
    };
    place(false);
    error.hidden = true;
    lock(true);
    const chosen = pages.map((_, i) => i).filter((i) => !left.has(i));
    const [found, shots] = [[], []];
    let problem = null;
    for (const [k, i] of chosen.entries()) {
      say(chosen.length === 1 ? t("AI is reading your report. This can take a minute.") : t("AI is reading page {i} of {n}. This can take a minute per page.", { i: k + 1, n: chosen.length }));
      try {
        const shot = await covered(pages[i], covers[i]);
        shots.push(shot);
        if (signal.aborted) break;
        const { state: how, page } = (await postPage("lab-results/reader", shot.blob, signal)).data;
        if (how !== "ok") problem = REASONS[how]?.() ?? null;
        if (!page) break;
        found.push(page);
      } catch (failure) {
        // Signed out elsewhere: what was read goes with the session, like its drafts.
        if (failure?.code === "session_revoked") found.length = 0;
        break;
      }
      if (signal.aborted) break;
    }
    // Cancelled while the AI was reading: nothing comes back.
    if (signal.aborted) return dropPages(shots);
    // What was read is not thrown away when a later page fails.
    if (found.length && onRead({ pages: found, shots, partial: found.length < chosen.length })) return;
    dropPages(shots);
    lock(false);
    say("");
    error.textContent = found.length ? t("AI found no results in this image. Add them by hand, or try a sharper photo.") : (problem ?? t("AI could not read this. Try again, or add the results by hand. If it keeps failing, check the AI coach in Settings."));
    error.hidden = false;
  }

  host.querySelector("h2").focus();
}
