(() => {
  "use strict";

  const api = window.EyeComfort;
  const toggleButton = document.querySelector("[data-eye-toggle]");
  const dialog = document.getElementById("eye-comfort-dialog");
  if (!api || !toggleButton || !dialog) {
    return;
  }

  const controls = {
    enabled: dialog.querySelector('[data-setting="enabled"]'),
    theme: [...dialog.querySelectorAll('input[name="eye-theme"]')],
    fontSize: dialog.querySelector('[data-setting="fontSize"]'),
    lineHeight: dialog.querySelector('[data-setting="lineHeight"]'),
    readingWidth: dialog.querySelector('[data-setting="readingWidth"]'),
    fontFamily: dialog.querySelector('[data-setting="fontFamily"]'),
    autoNight: dialog.querySelector('[data-setting="autoNight"]'),
    restReminder: dialog.querySelector('[data-setting="restReminder"]'),
  };
  const fontSizeValue = dialog.querySelector("[data-font-size-value]");
  const lineHeightValue = dialog.querySelector("[data-line-height-value]");
  const toggleLabel = toggleButton.querySelector("[data-eye-toggle-label]");
  const closeButtons = [...dialog.querySelectorAll("[data-eye-close]")];
  const resetButton = dialog.querySelector("[data-eye-reset]");

  let settings = api.read();
  let restMilliseconds = 0;
  let lastTick = Date.now();
  let restNotice = null;

  function updateButton(theme) {
    const enabled = settings.enabled;
    toggleButton.classList.toggle("active", enabled);
    toggleButton.setAttribute("aria-pressed", String(enabled));
    if (!enabled) {
      toggleLabel.textContent = "护眼模式";
    } else {
      toggleLabel.textContent =
        theme === "night" ? "护眼 · 夜间暖暗" : "护眼 · 柔和纸色";
    }
  }

  function syncControls() {
    controls.enabled.checked = settings.enabled;
    for (const radio of controls.theme) {
      radio.checked = radio.value === settings.theme;
      radio.disabled = settings.autoNight;
    }
    controls.fontSize.value = String(settings.fontSize);
    controls.lineHeight.value = String(settings.lineHeight);
    controls.readingWidth.value = settings.readingWidth;
    controls.fontFamily.value = settings.fontFamily;
    controls.autoNight.checked = settings.autoNight;
    controls.restReminder.checked = settings.restReminder;
    fontSizeValue.textContent = `${settings.fontSize}px`;
    lineHeightValue.textContent = settings.lineHeight.toFixed(1);
  }

  function update() {
    settings = api.write(settings);
    controls.theme.forEach((radio) => {
      radio.disabled = settings.autoNight;
    });
    const theme = api.apply(settings);
    updateButton(theme);
    fontSizeValue.textContent = `${settings.fontSize}px`;
    lineHeightValue.textContent = settings.lineHeight.toFixed(1);
    if (!settings.restReminder) {
      restMilliseconds = 0;
      dismissRestNotice();
    }
  }

  function openDialog() {
    syncControls();
    toggleButton.setAttribute("aria-expanded", "true");
    dialog.showModal();
    controls.enabled.focus();
  }

  function closeDialog() {
    toggleButton.setAttribute("aria-expanded", "false");
    dialog.close();
    toggleButton.focus();
  }

  toggleButton.addEventListener("click", openDialog);
  closeButtons.forEach((button) => {
    button.addEventListener("click", closeDialog);
  });
  dialog.addEventListener("close", () => {
    toggleButton.setAttribute("aria-expanded", "false");
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      closeDialog();
    }
  });

  controls.enabled.addEventListener("change", () => {
    settings.enabled = controls.enabled.checked;
    update();
  });
  controls.theme.forEach((radio) => {
    radio.addEventListener("change", () => {
      if (radio.checked) {
        settings.theme = radio.value;
        update();
      }
    });
  });
  controls.fontSize.addEventListener("input", () => {
    settings.fontSize = Number(controls.fontSize.value);
    update();
  });
  controls.lineHeight.addEventListener("input", () => {
    settings.lineHeight = Number(controls.lineHeight.value);
    update();
  });
  controls.readingWidth.addEventListener("change", () => {
    settings.readingWidth = controls.readingWidth.value;
    update();
  });
  controls.fontFamily.addEventListener("change", () => {
    settings.fontFamily = controls.fontFamily.value;
    update();
  });
  controls.autoNight.addEventListener("change", () => {
    settings.autoNight = controls.autoNight.checked;
    update();
  });
  controls.restReminder.addEventListener("change", () => {
    settings.restReminder = controls.restReminder.checked;
    restMilliseconds = 0;
    lastTick = Date.now();
    update();
  });
  resetButton?.addEventListener("click", () => {
    settings = { ...api.defaults };
    restMilliseconds = 0;
    update();
    syncControls();
  });

  const colorScheme = window.matchMedia?.("(prefers-color-scheme: dark)");
  colorScheme?.addEventListener?.("change", () => {
    if (settings.enabled && settings.autoNight) {
      const theme = api.apply(settings);
      updateButton(theme);
    }
  });

  function dismissRestNotice() {
    restNotice?.remove();
    restNotice = null;
  }

  function showRestNotice() {
    if (restNotice) {
      return;
    }
    restNotice = document.createElement("aside");
    restNotice.className = "eye-rest-notice";
    restNotice.setAttribute("role", "status");

    const message = document.createElement("p");
    const heading = document.createElement("strong");
    heading.textContent = "已经连续阅读 45 分钟";
    const copy = document.createElement("span");
    copy.textContent = "可以看看远处，活动一下再看。";
    message.append(heading, copy);
    const actions = document.createElement("div");
    const snooze = document.createElement("button");
    snooze.type = "button";
    snooze.textContent = "稍后提醒";
    const close = document.createElement("button");
    close.type = "button";
    close.textContent = "关闭提醒";
    actions.append(snooze, close);
    restNotice.append(message, actions);
    document.body.append(restNotice);

    snooze.addEventListener("click", () => {
      restMilliseconds = 0;
      dismissRestNotice();
    });
    close.addEventListener("click", () => {
      settings.restReminder = false;
      controls.restReminder.checked = false;
      api.write(settings);
      dismissRestNotice();
    });
  }

  window.setInterval(() => {
    const now = Date.now();
    if (
      settings.enabled &&
      settings.restReminder &&
      document.visibilityState === "visible"
    ) {
      restMilliseconds += now - lastTick;
      if (restMilliseconds >= 45 * 60 * 1000) {
        showRestNotice();
        restMilliseconds = 0;
      }
    }
    lastTick = now;
  }, 15000);

  document.addEventListener("visibilitychange", () => {
    lastTick = Date.now();
  });

  updateButton(api.resolveTheme(settings));
  syncControls();
})();

