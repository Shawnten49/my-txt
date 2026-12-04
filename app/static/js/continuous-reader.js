(() => {
  "use strict";

  const reader = document.querySelector(
    '.reader[data-reader-mode="continuous"]'
  );
  if (!reader) {
    return;
  }

  const status = document.getElementById("continuous-status");
  const sentinel = document.getElementById("continuous-sentinel");
  if (!status || !sentinel) {
    return;
  }

  const apiTemplate = reader.dataset.chapterApiTemplate;
  const pageTemplate = reader.dataset.chapterPageTemplate;
  const catalogUrl = reader.dataset.catalogUrl;
  const bookTitle = reader.dataset.bookTitle || "";

  let lastLoadedChapterId = Number(reader.dataset.currentChapterId);
  let nextChapterId = numberOrNull(reader.dataset.nextChapterId);
  let loading = false;
  let failed = false;
  let finished = !nextChapterId;
  let activeChapterId = lastLoadedChapterId;
  let requestController = null;

  const loadedChapterIds = new Set([lastLoadedChapterId]);
  const initialHeading = reader.querySelector(".reader-heading");
  if (initialHeading) {
    initialHeading.dataset.chapterId = String(lastLoadedChapterId);
  }

  const chapterObserver = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((entry) => entry.isIntersecting)
        .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
      if (!visible.length) {
        return;
      }
      const chapterId = Number(visible[0].target.dataset.chapterId);
      if (chapterId && chapterId !== activeChapterId) {
        activeChapterId = chapterId;
        updateReadingUrl(chapterId);
      }
    },
    {
      rootMargin: "-20% 0px -65% 0px",
      threshold: [0, 0.25, 0.5],
    }
  );

  const loadObserver = new IntersectionObserver(
    (entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        loadNextChapter();
      }
    },
    {
      rootMargin: "0px 0px 1200px 0px",
      threshold: 0,
    }
  );

  function numberOrNull(value) {
    const parsed = Number(value);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }

  function chapterApiUrl(chapterId) {
    return apiTemplate.replace("__CHAPTER_ID__", String(chapterId));
  }

  function chapterPageUrl(chapterId) {
    const path = pageTemplate.replace("__CHAPTER_ID__", String(chapterId));
    const url = new URL(path, window.location.origin);
    url.searchParams.set("mode", "continuous");
    return url.toString();
  }

  function updateReadingUrl(chapterId) {
    const url = new URL(chapterPageUrl(chapterId));
    window.history.replaceState(
      { readerMode: "continuous", chapterId },
      "",
      url
    );
  }

  function setLoading() {
    status.className = "continuous-status is-loading";
    status.replaceChildren(document.createTextNode("正在加载下一章…"));
  }

  function showFailure(message, retryChapterId) {
    status.className = "continuous-status is-error";
    status.setAttribute("role", "alert");

    const messageNode = document.createElement("p");
    messageNode.textContent = message || "下一章加载失败";

    const actions = document.createElement("div");
    actions.className = "continuous-status-actions";

    const retryButton = document.createElement("button");
    retryButton.type = "button";
    retryButton.className = "reader-inline-button";
    retryButton.textContent = "重试";
    retryButton.addEventListener("click", () => {
      failed = false;
      status.removeAttribute("role");
      loadNextChapter(retryChapterId, true);
    });

    const manualLink = document.createElement("a");
    manualLink.className = "reader-inline-link";
    manualLink.textContent = "手动打开下一章";
    manualLink.href = chapterPageUrl(retryChapterId);

    actions.append(retryButton, manualLink);
    status.replaceChildren(messageNode, actions);
  }

  function showFinished() {
    finished = true;
    loading = false;
    failed = false;
    status.className = "continuous-status is-complete";
    status.removeAttribute("role");

    const message = document.createElement("strong");
    message.textContent = "全书已读完";
    const link = document.createElement("a");
    link.className = "reader-inline-link";
    link.href = catalogUrl;
    link.textContent = "返回章节目录";
    status.replaceChildren(message, link);
    loadObserver.disconnect();
  }

  function showWaiting() {
    status.className = "continuous-status";
    status.removeAttribute("role");
    status.replaceChildren(
      document.createTextNode("继续向下滚动，将自动加载下一章")
    );
  }

  function createChapterHeader(data) {
    const header = document.createElement("header");
    header.className = "continuous-chapter-heading";
    header.dataset.chapterId = String(data.chapter.id);

    const kicker = document.createElement("p");
    kicker.className = "eyebrow";
    kicker.textContent = bookTitle;

    const title = document.createElement("h2");
    title.className = "continuous-chapter-title";
    title.id = `continuous-chapter-${data.chapter.id}`;
    title.textContent = data.chapter.title;

    const meta = document.createElement("p");
    meta.className = "reader-meta";
    meta.textContent = `${data.chapter.word_count} 字`;

    header.append(kicker, title, meta);
    chapterObserver.observe(header);
    return header;
  }

  function createChapterContent(data) {
    const content = document.createElement("div");
    content.className = "chapter-content continuous-content";

    if (data.content_error) {
      const notice = document.createElement("div");
      notice.className = "content-notice";
      const heading = document.createElement("strong");
      heading.textContent = "正文暂时无法显示";
      const text = document.createElement("p");
      text.textContent = data.content_error;
      notice.append(heading, text);
      content.append(notice);
      return content;
    }

    if (!data.chapter.paragraphs.length) {
      const notice = document.createElement("div");
      notice.className = "content-notice";
      const heading = document.createElement("strong");
      heading.textContent = "本章暂无正文";
      const text = document.createElement("p");
      text.textContent = "可以继续向下阅读下一章。";
      notice.append(heading, text);
      content.append(notice);
      return content;
    }

    const fragment = document.createDocumentFragment();
    for (const value of data.chapter.paragraphs) {
      const paragraph = document.createElement("p");
      paragraph.textContent = value;
      fragment.append(paragraph);
    }
    content.append(fragment);
    return content;
  }

  function appendChapter(data) {
    const section = document.createElement("section");
    section.className = "continuous-chapter";
    section.dataset.chapterId = String(data.chapter.id);
    section.setAttribute(
      "aria-labelledby",
      `continuous-chapter-${data.chapter.id}`
    );

    const endMark = document.createElement("div");
    endMark.className = "reader-end-mark";
    endMark.setAttribute("aria-hidden", "true");
    const left = document.createElement("span");
    const label = document.createElement("b");
    label.textContent = "本章完";
    const right = document.createElement("span");
    endMark.append(left, label, right);

    section.append(
      createChapterHeader(data),
      createChapterContent(data),
      endMark
    );
    reader.insertBefore(section, status);
  }

  async function loadNextChapter(manualChapterId, isManual = false) {
    const targetChapterId = manualChapterId || nextChapterId;
    if (loading || finished || failed || !targetChapterId) {
      return;
    }
    if (loadedChapterIds.has(targetChapterId)) {
      showFinished();
      return;
    }

    loading = true;
    setLoading();
    requestController = new AbortController();

    try {
      const response = await fetch(chapterApiUrl(targetChapterId), {
        headers: { Accept: "application/json" },
        signal: requestController.signal,
      });
      if (!response.ok) {
        throw new Error(
          response.status === 404
            ? "下一章不存在"
            : `加载失败（HTTP ${response.status}）`
        );
      }
      const data = await response.json();
      const loadedId = Number(data.chapter.id);
      if (!loadedId || loadedChapterIds.has(loadedId)) {
        showFinished();
        return;
      }

      appendChapter(data);
      loadedChapterIds.add(loadedId);
      lastLoadedChapterId = loadedId;
      nextChapterId = data.next ? Number(data.next.id) : null;

      if (isManual) {
        document
          .getElementById(`continuous-chapter-${loadedId}`)
          ?.scrollIntoView({ behavior: "smooth", block: "start" });
      }

      if (!nextChapterId || loadedChapterIds.has(nextChapterId)) {
        showFinished();
      } else {
        showWaiting();
        loadObserver.unobserve(sentinel);
        window.requestAnimationFrame(() => loadObserver.observe(sentinel));
      }
    } catch (error) {
      if (error.name === "AbortError") {
        return;
      }
      failed = true;
      showFailure(error.message, targetChapterId);
    } finally {
      loading = false;
      requestController = null;
    }
  }

  chapterObserver.observe(initialHeading);

  if (finished) {
    showFinished();
  } else {
    showWaiting();
    loadObserver.observe(sentinel);
  }

  window.addEventListener("beforeunload", () => {
    requestController?.abort();
  });
})();
