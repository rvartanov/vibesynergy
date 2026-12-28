// The words of a PDF with their place (#219), read in the browser with PDF.js: the file is not
// uploaded. PDF.js is large, so it loads only when a PDF is chosen.
const PDFJS = new URL("../vendor/pdfjs/pdf.min.mjs", import.meta.url).href;
const WORKER = new URL("../vendor/pdfjs/pdf.worker.min.mjs", import.meta.url).href;

export const isPdf = (bytes) => /^\s*%PDF-/.test(new TextDecoder("latin1").decode(bytes.subarray(0, 64)));

// The decoders for the pictures in some scans, as plain JavaScript: the content security policy
// allows no WebAssembly. They load only for a scan that needs one.
const DECODERS = new URL("../vendor/pdfjs/wasm/", import.meta.url).href;

async function open(bytes, pdfjs) {
  pdfjs ||= await import(PDFJS);
  pdfjs.GlobalWorkerOptions.workerSrc = WORKER;
  // PDF.js takes the bytes over, so it gets a copy.
  return pdfjs.getDocument({ data: bytes.slice(), disableFontFace: true, useWasm: false, wasmUrl: DECODERS, stopAtErrors: true });
}

/** Whether a page shows a picture (a scan), read only for a page without words. */
async function hasPicture(page, { OPS }) {
  const { fnArray } = await page.getOperatorList();
  const paints = new Set([OPS.paintImageXObject, OPS.paintInlineImageXObject, OPS.paintImageMaskXObject, OPS.paintImageXObjectRepeat]);
  return fnArray.some((fn) => paints.has(fn));
}

/** Per page the words as ``lab_file.readPages`` takes them; ``scan`` on a page that has none
 * and shows a picture. */
export async function pdfWords(bytes) {
  const pdfjs = await import(PDFJS);
  const task = await open(bytes, pdfjs);
  try {
    const pdf = await task.promise;
    const pages = [];
    for (let n = 1; n <= pdf.numPages; n += 1) {
      const page = await pdf.getPage(n);
      const { items } = await page.getTextContent();
      pages.push(
        items
          // Text on its side (a margin note) is no part of a table.
          .filter((item) => item.str && item.transform[1] === 0 && item.transform[0] > 0)
          .map((item) => ({ text: item.str, x: item.transform[4], y: item.transform[5], width: item.width, size: item.height || item.transform[3] })),
      );
      const letters = items.map((item) => item.str || "").join("").replace(/[^\p{L}]/gu, "");
      if (letters.length < 3 && (await hasPicture(page, pdfjs))) pages.at(-1).scan = true;
    }
    return pages;
  } finally {
    task.destroy();
  }
}

/** ``{pages, partial}``: the pages as pictures, ``side`` pixels at the long side, each made
 * into what ``keep`` returns before the next one; ``partial`` when there are more than ``most``. */
export async function pdfPictures(bytes, { side, most, keep }) {
  const task = await open(bytes);
  try {
    const pdf = await task.promise;
    const pages = [];
    for (let n = 1; n <= Math.min(pdf.numPages, most); n += 1) {
      const page = await pdf.getPage(n);
      const size = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: side / Math.max(size.width, size.height) });
      const canvas = document.createElement("canvas");
      [canvas.width, canvas.height] = [Math.round(viewport.width), Math.round(viewport.height)];
      await page.render({ canvas, viewport }).promise;
      pages.push(await keep(canvas));
      page.cleanup();
    }
    return { pages, partial: pdf.numPages > most };
  } finally {
    task.destroy();
  }
}
