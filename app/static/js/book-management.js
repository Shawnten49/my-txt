(() => {
  "use strict";

  const dialog = document.getElementById("delete-book-dialog");
  const form = dialog?.querySelector("[data-delete-form]");
  const urlTemplate = dialog?.dataset.deleteUrlTemplate;
  if (!dialog || !form || !urlTemplate) {
    return;
  }

  const title = dialog.querySelector("[data-dialog-title]");
  const id = dialog.querySelector("[data-dialog-id]");
  const author = dialog.querySelector("[data-dialog-author]");
  const chapters = dialog.querySelector("[data-dialog-chapters]");
  const words = dialog.querySelector("[data-dialog-words]");
  const categories = dialog.querySelector("[data-dialog-categories]");
  const source = dialog.querySelector("[data-dialog-source]");
  const cancelButton = dialog.querySelector("[data-dialog-cancel]");
  const confirmButton = dialog.querySelector("[data-dialog-confirm]");

  function setText(node, value) {
    if (node) {
      node.textContent = value || "—";
    }
  }

  for (const button of document.querySelectorAll("[data-delete-book]")) {
    button.addEventListener("click", () => {
      const bookId = button.dataset.bookId;
      form.action = urlTemplate.replace("__BOOK_ID__", bookId);
      setText(title, button.dataset.bookTitle);
      setText(id, bookId);
      setText(author, button.dataset.bookAuthor);
      setText(chapters, button.dataset.bookChapters);
      setText(
        words,
        Number(button.dataset.bookWords || 0).toLocaleString("zh-CN")
      );
      setText(categories, button.dataset.bookCategories);
      setText(source, button.dataset.bookSource);
      confirmButton.disabled = false;
      confirmButton.textContent = "确认删除";
      dialog.showModal();
      cancelButton?.focus();
    });
  }

  cancelButton?.addEventListener("click", () => dialog.close());

  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      dialog.close();
    }
  });

  form.addEventListener("submit", () => {
    confirmButton.disabled = true;
    confirmButton.textContent = "正在删除…";
  });
})();
