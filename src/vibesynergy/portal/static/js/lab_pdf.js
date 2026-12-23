// The words of a PDF with their place (#219), read in the browser with PDF.js: the file is not
// uploaded. PDF.js is large, so it loads only when a PDF is chosen.
const PDFJS = new URL("../vendor/pdfjs/pdf.min.mjs", import.meta.url).href;
const WORKER = new URL("../vendor/pdfjs/pdf.worker.min.mjs", import.meta.url).href;

export const isPdf = (bytes) => new TextDecoder("latin1").decode(bytes.subarray(0, 1024)).includes("%PDF-");

/** Per page the words as ``lab_file.readPages`` takes them. */
export async function pdfWords(bytes) {
  const pdfjs = await import(PDFJS);
  pdfjs.GlobalWorkerOptions.workerSrc = WORKER;
  const task = pdfjs.getDocument({ data: bytes, disableFontFace: true, useWasm: false, stopAtErrors: true });
  try {
    const pdf = await task.promise;
    const pages = [];
    for (let n = 1; n <= pdf.numPages; n += 1) {
      const { items } = await (await pdf.getPage(n)).getTextContent();
      pages.push(
        items
          // Text on its side (a margin note) is no part of a table.
          .filter((item) => item.str && item.transform[1] === 0 && item.transform[0] > 0)
          .map((item) => ({ text: item.str, x: item.transform[4], y: item.transform[5], width: item.width, size: item.height || item.transform[3] })),
      );
    }
    return pages;
  } finally {
    task.destroy();
  }
}
