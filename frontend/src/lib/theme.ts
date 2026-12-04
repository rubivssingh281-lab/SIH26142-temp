import { useEffect, useState } from "react";

export const DARK_MODE_STORAGE_KEY = "bhudristi_dark_mode";

/**
 * Reads the persisted dark mode preference from localStorage.
 * Checks the user profile record first, then falls back to the standalone theme key.
 */
export function getStoredDarkMode(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const rawUser =
      localStorage.getItem("bhudristi_user") || localStorage.getItem("ip-sakti-user");
    if (rawUser) {
      const parsed = JSON.parse(rawUser);
      if (parsed && typeof parsed.darkMode === "boolean") {
        return parsed.darkMode;
      }
    }
    return localStorage.getItem(DARK_MODE_STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

/**
 * Applies dark mode to the document root (`html.dark` and `color-scheme`),
 * persists the standalone flag, and notifies reactive listeners.
 */
export function applyDarkMode(enabled: boolean): void {
  if (typeof window === "undefined" || typeof document === "undefined") return;

  const root = document.documentElement;
  root.classList.toggle("dark", enabled);
  root.style.colorScheme = enabled ? "dark" : "light";

  try {
    localStorage.setItem(DARK_MODE_STORAGE_KEY, String(enabled));
  } catch {
    // Ignore storage quota / privacy mode failures
  }

  window.dispatchEvent(
    new CustomEvent("bhudristi-theme-changed", { detail: { darkMode: enabled } })
  );
}

/**
 * Subscribes to the current dark mode state across theme events, profile updates, and tabs.
 */
export function useDarkMode(): boolean {
  const [isDark, setIsDark] = useState<boolean>(() => {
    if (typeof document !== "undefined") {
      return document.documentElement.classList.contains("dark");
    }
    return false;
  });

  useEffect(() => {
    setIsDark(
      document.documentElement.classList.contains("dark") || getStoredDarkMode()
    );

    const syncFromDomOrStorage = () => {
      setIsDark(
        document.documentElement.classList.contains("dark") || getStoredDarkMode()
      );
    };

    const onThemeChanged = (e: Event) => {
      const detail = (e as CustomEvent<{ darkMode?: boolean }>).detail;
      if (typeof detail?.darkMode === "boolean") {
        setIsDark(detail.darkMode);
      } else {
        syncFromDomOrStorage();
      }
    };

    const onUserUpdated = (e: Event) => {
      const detail = (e as CustomEvent<{ darkMode?: boolean }>).detail;
      if (typeof detail?.darkMode === "boolean") {
        setIsDark(detail.darkMode);
      } else {
        syncFromDomOrStorage();
      }
    };

    const onStorage = (e: StorageEvent) => {
      if (
        e.key === DARK_MODE_STORAGE_KEY ||
        e.key === "bhudristi_user" ||
        e.key === "ip-sakti-user"
      ) {
        const next = getStoredDarkMode();
        applyDarkMode(next);
        setIsDark(next);
      }
    };

    window.addEventListener("bhudristi-theme-changed", onThemeChanged);
    window.addEventListener("bhudristi-user-updated", onUserUpdated);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("bhudristi-theme-changed", onThemeChanged);
      window.removeEventListener("bhudristi-user-updated", onUserUpdated);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  return isDark;
}
