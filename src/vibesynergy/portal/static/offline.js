// The offline page looks calmly whether the server is back and then opens the same address
// again, with the part after the "#" (#1177). Classic script: the service worker keeps it.
(() => {
  const waits = [3, 5, 10, 20, 30]; // seconds, the last one again and again
  let turn = 0;
  let timer = 0;
  const plan = () => {
    clearTimeout(timer);
    timer = setTimeout(look, waits[Math.min(turn, waits.length - 1)] * 1000);
    turn += 1;
  };
  async function look() {
    clearTimeout(timer);
    if (document.hidden) return; // looked at again when you come back
    try {
      if ((await fetch("/version", { cache: "no-store" })).ok) {
        location.reload();
        return;
      }
    } catch {
      // still away
    }
    plan();
  }
  const link = document.querySelector("[data-again]");
  link.href = location.href;
  link.addEventListener("click", (event) => {
    event.preventDefault(); // the same address would only move within this page
    location.reload();
  });
  addEventListener("online", look);
  document.addEventListener("visibilitychange", look);
  // Opened by its own address there is nothing to go back to.
  if (!location.pathname.endsWith("/offline.html")) plan();
})();
