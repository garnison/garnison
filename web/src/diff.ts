// Diff ligne à ligne (plus longue sous-séquence commune) : suffisant pour des manifestes.
export type Row = { kind: "same" | "del" | "add" | "mod"; left?: string; right?: string };

export function diffLines(a: string[], b: string[]): Row[] {
  const n = a.length, m = b.length;
  const L: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const raw: Row[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { raw.push({ kind: "same", left: a[i], right: b[j] }); i++; j++; }
    else if (L[i + 1][j] >= L[i][j + 1]) raw.push({ kind: "del", left: a[i++] });
    else raw.push({ kind: "add", right: b[j++] });
  }
  while (i < n) raw.push({ kind: "del", left: a[i++] });
  while (j < m) raw.push({ kind: "add", right: b[j++] });
  // une suppression suivie d'un ajout = une ligne modifiée, affichée face à face
  const out: Row[] = [];
  for (let k = 0; k < raw.length; k++) {
    const r = raw[k], nx = raw[k + 1];
    if (r.kind === "del" && nx?.kind === "add") { out.push({ kind: "mod", left: r.left, right: nx.right }); k++; }
    else out.push(r);
  }
  return out;
}
