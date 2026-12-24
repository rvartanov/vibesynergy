// Where the chat's photos and files live in this app (#1014): the portal API
// (portal/chat_files_api.py), one conversation at a time (`session`: an extra session's id;
// null: the main one), and the dates and PDF reader the shared parts ask for.
import { call, get, put, remove, url } from "./api.js";
import { dayDateTime } from "./format.js";

export function chatFiles(session = null) {
  const params = session ? { session } : {};
  const waitingPath = (id) => `chat/waiting-files/${id}${session ? `?session=${session}` : ""}`;
  return {
    waiting: async () => (await get("chat/waiting-files", params)).data.files,
    kept: async () => (await get("chat/files")).data.files,
    putIn: async (id) => (await put(waitingPath(id))).data.files,
    takeOut: async (id) => (await remove(waitingPath(id))).data.files,
    remove: (id) => remove(`chat/files/${id}`),
    partUrl: (id, part) => url(`chat/files/${id}/${part}`),
    async add({ file, name, text, pages = [] }) {
      const form = new FormData();
      form.append("file", file, name || "photo.jpg");
      if (text) form.append("text", text);
      pages.forEach((page, i) => form.append("pages", page, `${i + 1}.jpg`));
      const target = url("chat/files", params);
      const { data } = await call("POST", target, () => fetch(target, { method: "POST", headers: { "x-vibesynergy": "portal" }, body: form }));
      return data.file;
    },
    pdf: {
      words: async (bytes) => (await import("./lab_pdf.js")).pdfWords(bytes),
      pictures: async (bytes, how) => (await import("./lab_pdf.js")).pdfPictures(bytes, how),
    },
    // The day alone, with its weekday: "do 12-11-2026".
    when: (iso) => dayDateTime(iso).split(" ").slice(0, 2).join(" "),
  };
}
