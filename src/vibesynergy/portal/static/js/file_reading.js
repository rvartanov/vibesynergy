// What a browser does with a photo or file before it goes up (#1014): a photo becomes a new,
// smaller JPEG, so the place and time the camera wrote in it stay on the device; a PDF is read
// here, its words or, for a scan, pictures of its pages. No app code in here: the PDF reader
// (`words`, `pictures`) comes from the caller, so another chat window can use it as it is.

import { t } from "./i18n.js";

export const PHOTO_SIDE = 1568; // what an AI model sees of a photo; more only costs more
const PAGE_SIDE = 2000; // small print on a full page
export const MAX_PAGES = 20;
const MAX_BYTES = 20 * 1024 * 1024;
const MAX_PHOTO_BYTES = 60 * 1024 * 1024; // before it is made smaller
const FEW_LETTERS = 20; // a scan can hold a page number or a stamp as words

/** Why a file cannot be added; `code` as the server's codes. */
export class FileProblem extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

const jpeg = (canvas, quality) =>
  new Promise((done, fail) => canvas.toBlob((blob) => (blob ? done(blob) : fail(new FileProblem("unreadable"))), "image/jpeg", quality));

export const isPhoto = (file) => /^image\//.test(file.type) || /\.(jpe?g|png|webp|gif|heic|heif|avif)$/i.test(file.name || "");

async function readPhoto(file) {
  if (file.size > MAX_PHOTO_BYTES) throw new FileProblem("too_large");
  let picture;
  try {
    picture = await createImageBitmap(file);
  } catch {
    throw new FileProblem("photo"); // a kind this browser cannot show
  }
  const scale = Math.min(1, PHOTO_SIDE / Math.max(picture.width, picture.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(picture.width * scale));
  canvas.height = Math.max(1, Math.round(picture.height * scale));
  const paint = canvas.getContext("2d");
  paint.fillStyle = "#fff"; // a see-through picture would turn black as a JPEG
  paint.fillRect(0, 0, canvas.width, canvas.height);
  paint.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return { file: await jpeg(canvas, 0.88), name: "" };
}

/** The words of one page as lines: words at one height are a line, a wide gap is a tab. */
export function pageText(items) {
  const lines = [];
  for (const item of items) {
    const line = lines.at(-1);
    const last = line?.at(-1);
    if (last && Math.abs(last.y - item.y) < (item.size || 10) / 2 && item.x >= last.x) line.push(item);
    else lines.push([item]);
  }
  return lines
    .map((line) =>
      line.reduce((text, item, i) => {
        if (!i) return item.text;
        const before = line[i - 1];
        const gap = item.x - (before.x + before.width);
        const size = item.size || 10;
        return text + (gap > size ? "\t" : gap > size * 0.15 && !/\s$/.test(text) ? " " : "") + item.text;
      }, ""),
    )
    .map((line) => line.trim())
    .filter(Boolean)
    .join("\n");
}

async function readPdf(file, bytes, { words, pictures }, photos) {
  try {
    const found = await words(bytes);
    const text = found.map(pageText).filter(Boolean).join("\n\n");
    if (text.replace(/[^\p{L}\p{N}]/gu, "").length >= FEW_LETTERS) {
      const scans = found.some((page) => page.scan);
      if (!scans) return { file, name: file.name, text };
      // Some pages have words and others are a picture: as pictures nothing is missed.
      if (photos && found.length <= MAX_PAGES) {
        const { pages } = await pictures(bytes, { side: PAGE_SIDE, most: MAX_PAGES, keep: (canvas) => jpeg(canvas, 0.8) });
        return { file, name: file.name, pages };
      }
      // Else the text says which pages the AI coach does not have.
      const said = found.map((page, i) => (page.scan ? `[${t("Page {page} is a picture and was not read.", { page: i + 1 })}]` : pageText(page)));
      return { file, name: file.name, text: said.filter(Boolean).join("\n\n") };
    }
    const { pages, partial } = await pictures(bytes, { side: PAGE_SIDE, most: MAX_PAGES, keep: (canvas) => jpeg(canvas, 0.8) });
    if (partial) throw new FileProblem("too_long"); // half a file would answer wrongly
    return { file, name: file.name, pages };
  } catch (error) {
    throw error instanceof FileProblem ? error : new FileProblem("unreadable");
  }
}

/** `{file, name, text?, pages?}`: what goes to the server. Throws a FileProblem. */
export async function readFile(file, { pdf, photos = true }) {
  if (!file.size) throw new FileProblem("empty");
  if (isPhoto(file)) return readPhoto(file);
  if (file.size > MAX_BYTES) throw new FileProblem("too_large");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const start = new TextDecoder("latin1").decode(bytes.subarray(0, 64));
  return /^\s*%PDF-/.test(start) ? readPdf(file, bytes, pdf, photos) : { file, name: file.name };
}
