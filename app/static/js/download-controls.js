(() => {
  "use strict";

  for (const form of document.querySelectorAll(".download-control-form")) {
    form.addEventListener("submit", () => {
      const button = form.querySelector('button[type="submit"]');
      if (button) {
        button.disabled = true;
        button.textContent = "处理中…";
      }
    });
  }
})();
