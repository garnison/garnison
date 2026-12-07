// Langue de l'interface : anglais ou français. Le texte français du code sert de clé ;
// src/locales/en.json donne sa traduction (core/tests/test_i18n.py vérifie qu'aucune ne manque).
// Choix gardé dans le navigateur ; à défaut, la langue du navigateur (français → fr, sinon en).
import EN from "./locales/en.json";

export type Lang = "en" | "fr";
export const LANGS: [Lang, string][] = [["en", "English"], ["fr", "Français"]];
const KEY = "garnison-lang";

function detect(): Lang {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "en" || v === "fr") return v;
  } catch { /* stockage indisponible */ }
  return (navigator.language || "en").toLowerCase().startsWith("fr") ? "fr" : "en";
}

export const lang: Lang = detect();
document.documentElement.lang = lang;

/** Locale des nombres et des dates. */
export const locale = lang === "fr" ? "fr-FR" : "en-GB";

const dict = EN as Record<string, string>;

/** Traduit un texte français ; `{nom}` est remplacé par vars.nom. */
export function t(fr: string, vars?: Record<string, string | number | null | undefined>): string {
  let s = lang === "fr" ? fr : (dict[fr] ?? fr);
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k] ?? "") : m));
  return s;
}

/** Change la langue : rechargement, l'interface entière se recompose. */
export function setLang(l: Lang) {
  try { localStorage.setItem(KEY, l); } catch { /* ignore */ }
  location.reload();
}
