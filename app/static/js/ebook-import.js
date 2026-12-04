(() => {
  "use strict";

  const panel = document.querySelector("[data-ebook-status]");
  if (!panel) {
    return;
  }
  const jobId = panel.dataset.ebookJob;
  const endpoint = `/ebooks/import/${jobId}/status`;
  const message = panel.querySelector("[data-import-status-message]");
  let previousStatus = Number(panel.dataset.ebookStatus);

  async function poll() {
    try {
      const response = await fetch(endpoint, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const data = await response.json();
      if (message) {
        message.textContent = data.message || "处理中…";
      }
      const progress = document.querySelector(".import-progress-number");
      if (progress) {
        progress.firstChild.textContent = String(data.progress);
      }
      if (data.status !== previousStatus && [2, 4, 5, 6].includes(data.status)) {
        window.location.reload();
        return;
      }
    } catch {
      if (message) {
        message.textContent = "状态查询暂时失败，正在重试…";
      }
    }
    window.setTimeout(poll, 2000);
  }

  window.setTimeout(poll, 1000);
})();
