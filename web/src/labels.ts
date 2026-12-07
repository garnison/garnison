// Recopie l'intitulé de chaque colonne (<th>) dans ses cellules (data-label) : sur téléphone,
// les tableaux deviennent des cartes et cette étiquette nomme chaque valeur. Un observateur
// suffit pour toutes les pages, présentes et futures.
function label(table: HTMLTableElement) {
  const heads = Array.from(table.tHead?.rows[0]?.cells ?? []).map((th) => th.textContent?.trim() ?? "");
  if (!heads.length) return;
  for (const body of Array.from(table.tBodies)) {
    for (const row of Array.from(body.rows)) {
      Array.from(row.cells).forEach((td, i) => {
        if (td.colSpan > 1) return;
        const l = heads[i] ?? "";
        if (td.dataset.label !== l) td.dataset.label = l;
      });
    }
  }
}

export function startTableLabels(root: HTMLElement = document.body) {
  let pending = false;
  const run = () => { pending = false; root.querySelectorAll("table").forEach((t) => label(t as HTMLTableElement)); };
  const obs = new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(run); } });
  obs.observe(root, { childList: true, subtree: true });
  run();
  return () => obs.disconnect();
}
