import type { ReactNode } from "react";

/** Renders plain bot text, turning "1. x" runs into ordered lists and "- x" runs into bullet lists. */
export function FormattedText({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;

  const flush = () => {
    if (!list) return;
    const items = list.items.map((it, i) => <li key={i}>{it}</li>);
    out.push(list.ordered ? <ol key={out.length}>{items}</ol> : <ul key={out.length}>{items}</ul>);
    list = null;
  };

  for (const line of text.split("\n")) {
    const ordered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    const match = ordered ?? bullet;
    if (match) {
      const isOrdered = ordered !== null;
      if (!list || list.ordered !== isOrdered) {
        flush();
        list = { ordered: isOrdered, items: [] };
      }
      list.items.push(match[1]);
    } else {
      flush();
      if (line.trim()) out.push(<p key={out.length}>{line}</p>);
    }
  }
  flush();
  return <div className="formatted">{out}</div>;
}
