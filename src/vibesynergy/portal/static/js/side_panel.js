// Whether a sheet (a calendar item, a session, a starting weight) opens as a side panel that leaves
// the page usable: on a wide screen, unless something modal is open. Over the chat a panel would
// lie behind it, out of reach (#1049): there the sheet is modal too.
export function sidePanelFits() {
  return Boolean(globalThis.matchMedia?.("(min-width: 900px)").matches) && !document.querySelector("dialog:modal");
}
