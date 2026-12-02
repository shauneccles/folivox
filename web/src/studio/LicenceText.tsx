import type { ReactNode } from "react";

/**
 * A licence's Markdown as formatted text: headings (#, ##, ###), paragraphs, "- " lists, **bold** and links. Built from
 * React elements, never as HTML, so nothing in the text can run; a link goes out only to https: or mailto:.
 */
export function LicenceText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let para: string[] = [];
  let list: string[] = [];
  const flushPara = () => {
    if (para.length) blocks.push(<p key={blocks.length} className="m-0 mb-3">{inline(para.join(" "))}</p>);
    para = [];
  };
  const flushList = () => {
    if (list.length) {
      blocks.push(
        <ul key={blocks.length} className="m-0 mb-3 grid list-disc gap-1 pl-5">
          {list.map((item, i) => <li key={i}>{inline(item)}</li>)}
        </ul>,
      );
    }
    list = [];
  };
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    const item = /^[-*]\s+(.*)$/.exec(line);
    if (!line) {
      flushPara();
      flushList();
    } else if (heading) {
      flushPara();
      flushList();
      const level = Math.min(heading[1]!.length + 2, 6); // under the sheet's own title
      const Tag = `h${level}` as "h3" | "h4" | "h5" | "h6";
      blocks.push(
        <Tag key={blocks.length} className={`m-0 mb-2 font-semibold ${level === 3 ? "text-base" : "text-sm"}`}>{inline(heading[2]!.replace(/\*\*/g, ""))}</Tag>,
      );
    } else if (item) {
      flushPara();
      list.push(item[1]!);
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara();
  flushList();
  return <>{blocks}</>;
}

/** **bold** and [text](url) inside a line; anything else is the text as it is. */
function inline(line: string): ReactNode[] {
  const out: ReactNode[] = [];
  const pattern = /\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let at = 0;
  for (let m = pattern.exec(line); m !== null; m = pattern.exec(line)) {
    if (m.index > at) out.push(line.slice(at, m.index));
    if (m[1] !== undefined) out.push(<strong key={m.index}>{inline(m[1])}</strong>);
    else if (/^(https:|mailto:)/.test(m[3]!)) {
      out.push(<a key={m.index} href={m[3]} target="_blank" rel="noreferrer" className="text-primary underline">{m[2]}</a>);
    } else out.push(m[2]);
    at = m.index + m[0].length;
  }
  if (at < line.length) out.push(line.slice(at));
  return out;
}
