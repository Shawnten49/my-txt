(() => {
  "use strict";

  const STORAGE_KEY = "novel-reader-eye-comfort-v1";
  const defaults = Object.freeze({
    version: 1,
    enabled: false,
    theme: "paper",
    fontSize: 19,
    lineHeight: 2,
    readingWidth: "wide",
    fontFamily: "serif",
    autoNight: false,
    restReminder: false,
  });
  const widthMap = {
    comfortable: "820px",
    standard: "920px",
    wide: "960px",
  };
  const themeColors = {
    default: "#f3eadb",
    paper: "#efe5d4",
    night: "#1b1815",
  };

  function clamp(value, minimum, maximum, fallback) {
    const parsed = Number(value);
    if (!Number.isFinite(parsed)) {
      return fallback;
    }
    return Math.min(maximum, Math.max(minimum, parsed));
  }

  function sanitize(value) {
    const source = value && typeof value === "object" ? value : {};
    return {
      version: 1,
      enabled: Boolean(source.enabled),
      theme: ["paper", "night"].includes(source.theme)
        ? source.theme
        : defaults.theme,
      fontSize: clamp(source.fontSize, 16, 24, defaults.fontSize),
      lineHeight: clamp(source.lineHeight, 1.7, 2.3, defaults.lineHeight),
      readingWidth: Object.prototype.hasOwnProperty.call(
        widthMap,
        source.readingWidth
      )
        ? source.readingWidth
        : defaults.readingWidth,
      fontFamily: ["serif", "sans"].includes(source.fontFamily)
        ? source.fontFamily
        : defaults.fontFamily,
      autoNight: Boolean(source.autoNight),
      restReminder: Boolean(source.restReminder),
    };
  }

  function read() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      return raw ? sanitize(JSON.parse(raw)) : { ...defaults };
    } catch {
      return { ...defaults };
    }
  }

  function write(settings) {
    const normalized = sanitize(settings);
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(normalized));
    } catch {
      // Reading can continue even when browser storage is unavailable.
    }
    return normalized;
  }

  function resolveTheme(settings) {
    if (!settings.autoNight) {
      return settings.theme;
    }
    const hour = new Date().getHours();
    const colorScheme = window.matchMedia
      ? window.matchMedia("(prefers-color-scheme: dark)")
      : null;
    const systemDark = Boolean(colorScheme?.matches);
    return hour >= 19 || hour < 7 || systemDark ? "night" : "paper";
  }

  function apply(settings) {
    const root = document.documentElement;
    const normalized = sanitize(settings);
    if (!normalized.enabled) {
      root.dataset.eyeComfort = "off";
      delete root.dataset.eyeTheme;
      for (const property of [
        "--eye-font-size",
        "--eye-line-height",
        "--eye-content-width",
        "--eye-font-family",
      ]) {
        root.style.removeProperty(property);
      }
      const themeMeta = document.querySelector('meta[name="theme-color"]');
      themeMeta?.setAttribute("content", themeColors.default);
      return resolveTheme(normalized);
    }

    const theme = resolveTheme(normalized);
    root.dataset.eyeComfort = "on";
    root.dataset.eyeTheme = theme;
    root.style.setProperty("--eye-font-size", `${normalized.fontSize}px`);
    root.style.setProperty("--eye-line-height", String(normalized.lineHeight));
    root.style.setProperty(
      "--eye-content-width",
      widthMap[normalized.readingWidth]
    );
    root.style.setProperty(
      "--eye-font-family",
      normalized.fontFamily === "sans" ? "var(--sans)" : "var(--serif)"
    );

    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) {
      themeMeta.setAttribute("content", themeColors[theme]);
    }
    return theme;
  }

  window.EyeComfort = {
    STORAGE_KEY,
    defaults,
    sanitize,
    read,
    write,
    resolveTheme,
    apply,
  };

  apply(read());
})();

