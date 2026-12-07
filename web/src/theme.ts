// Thème du tableau de bord : clair, sombre, système (suit le navigateur) ou Garnison.
// Le choix est mémorisé dans ce navigateur ; index.html l'applique avant le premier rendu.
import { useEffect, useState } from "react";
import { t as tr } from "./i18n";

export type ThemeChoice = "system" | "light" | "dark" | "garnison";
export const THEMES: [ThemeChoice, string][] = [
  ["system", tr("Système")], ["light", tr("Clair")], ["dark", tr("Sombre")], ["garnison", tr("Garnison (gueules et or)")],
];
const KEY = "garnison-theme";
const media = () => window.matchMedia("(prefers-color-scheme: dark)");

export function getChoice(): ThemeChoice {
  const v = localStorage.getItem(KEY);
  return THEMES.some(([k]) => k === v) ? (v as ThemeChoice) : "system";
}

export function resolve(choice: ThemeChoice): Exclude<ThemeChoice, "system"> {
  return choice === "system" ? (media().matches ? "dark" : "light") : choice;
}

function apply(choice: ThemeChoice) {
  const t = resolve(choice);
  if (document.documentElement.dataset.theme !== t) {
    document.documentElement.dataset.theme = t;
    window.dispatchEvent(new CustomEvent("garnison-theme", { detail: t }));
  }
}

export function setChoice(choice: ThemeChoice) {
  localStorage.setItem(KEY, choice);
  apply(choice);
}

/** Suit les changements du système quand le choix est « Système ». */
export function watchSystem() {
  const m = media();
  const on = () => { if (getChoice() === "system") apply("system"); };
  m.addEventListener("change", on);
  apply(getChoice());
  return () => m.removeEventListener("change", on);
}

/** Thème effectif courant (pour redessiner ce qui lit les couleurs une fois : 3D, graphe). */
export function useTheme(): string {
  const [t, setT] = useState(() => document.documentElement.dataset.theme ?? "light");
  useEffect(() => {
    const on = (e: Event) => setT((e as CustomEvent<string>).detail);
    window.addEventListener("garnison-theme", on);
    return () => window.removeEventListener("garnison-theme", on);
  }, []);
  return t;
}
