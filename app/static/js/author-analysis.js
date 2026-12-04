(() => {
  "use strict";

  const panel = document.querySelector("[data-author-analysis-run]");
  if (!panel) {
    return;
  }
  const runId = panel.dataset.authorAnalysisRun;
  const initialStatus = Number(panel.dataset.authorAnalysisStatus);

  async function poll() {
    try {
      const response = await fetch(`/base-data/author-analysis/${runId}/status`, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "状态查询失败");
      }
      const progress = document.querySelector(".import-progress-number");
      if (progress) {
        progress.firstChild.textContent = String(data.progress);
      }
      if (data.status !== initialStatus && [2, 4, 5, 6].includes(data.status)) {
        window.location.reload();
        return;
      }
    } catch {
      const message = document.querySelector("[data-analysis-message]");
      if (message) {
        message.textContent = "状态查询暂时失败，正在重试…";
      }
    }
    window.setTimeout(poll, 2000);
  }

  window.setTimeout(poll, 1000);
})();
