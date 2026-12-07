// Rendu Markdown minimal et sûr pour les sorties d'agents : tout le texte est échappé, puis
// seuls titres, listes, gras, italique et code en ligne sont reconnus (pas de HTML, pas de lien).
import { Fragment, type ReactNode } from "react";

function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    const k = `${key}-${i++}`;
    if (t.startsWith("`")) out.push(<code key={k}>{t.slice(1, -1)}</code>);
    else if (t.startsWith("**")) out.push(<b key={k}>{t.slice(2, -2)}</b>);
    else out.push(<i key={k}>{t.slice(1, -1)}</i>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: { items: string[]; depth: number[] } | null = null;
  let para: string[] = [];
  const flushPara = () => {
    if (para.length) blocks.push(<p key={`p${blocks.length}`}>{para.flatMap((l, n) => [...(n ? [<br key={`br${n}`} />] : []), ...inline(l, `p${blocks.length}-${n}`)])}</p>);
    para = [];
  };
  const flushList = () => {
    if (list) {
      const l = list;
      blocks.push(<ul key={`u${blocks.length}`}>{l.items.map((it, n) => <li key={n} style={{ marginLeft: l.depth[n] * 16 }}>{inline(it, `u${blocks.length}-${n}`)}</li>)}</ul>);
    }
    list = null;
  };
  for (const raw of text.split("\n")) {
    const line = raw.replace(/\s+$/, "");
    const item = /^(\s*)([-*]|\d+\.)\s+(.*)$/.exec(line);
    const head = /^(#{1,4})\s+(.*)$/.exec(line);
    if (item) {
      flushPara();
      list ??= { items: [], depth: [] };
      list.items.push(item[3]);
      list.depth.push(Math.min(3, Math.floor(item[1].length / 2)));
    } else if (head) {
      flushPara(); flushList();
      blocks.push(<h4 key={`h${blocks.length}`}>{inline(head[2], `h${blocks.length}`)}</h4>);
    } else if (!line.trim()) {
      flushPara(); flushList();
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara(); flushList();
  return <div className="md">{blocks.map((b, n) => <Fragment key={n}>{b}</Fragment>)}</div>;
}
