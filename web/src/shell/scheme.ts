import { useSyncExternalStore } from "react";
import { createColorScheme, createLocalStorage } from "@ui-sdk/core";
import { usePreference } from "@ui-sdk/react/preferences";

export const colorScheme = createColorScheme({ global: true, storage: createLocalStorage("folivox.color-scheme") });

const DARK_QUERY = "(prefers-color-scheme: dark)";

function subscribeSystem(onChange: () => void) {
  const query = window.matchMedia?.(DARK_QUERY);
  query?.addEventListener("change", onChange);
  return () => query?.removeEventListener("change", onChange);
}

const systemIsDark = () => window.matchMedia?.(DARK_QUERY).matches ?? false;

export function useResolvedScheme(): "light" | "dark" {
  const { value } = usePreference(colorScheme);
  const systemDark = useSyncExternalStore(subscribeSystem, systemIsDark, () => false);
  if (value === "system") return systemDark ? "dark" : "light";
  return value;
}
