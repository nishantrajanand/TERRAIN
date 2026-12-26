import type { ReactNode } from "react";

// Safe subset of Markdown rendered as React elements (no raw HTML).
function inline(text: string): ReactNode[] {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((part, i) => {
    if (/^`[^`]+`$/.test(part)) return <code key={i}>{part.slice(1, -1)}</code>;
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={i}>{part.slice(2, -2)}</strong>;
    return part;
  });
}

export function MessageContent({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  text.split("```").forEach((chunk, i) => {
    if (i % 2) {
      blocks.push(<pre key={i}><code>{chunk.replace(/^\w*\n/, "")}</code></pre>);
      return;
    }
    chunk.split("\n").forEach((line, j) => {
      const key = `${i}-${j}`;
      const item = /^\s*([-*]|\d+\.)\s+(.*)$/.exec(line);
      const heading = /^#{1,4}\s+(.*)$/.exec(line);
      if (item) blocks.push(<div key={key} className="msg-item"><span>{/\d/.test(item[1]!) ? item[1] : "•"}</span><span>{inline(item[2]!)}</span></div>);
      else if (heading) blocks.push(<strong key={key} className="msg-heading">{inline(heading[1]!)}</strong>);
      else if (line.trim()) blocks.push(<p key={key}>{inline(line)}</p>);
    });
  });
  return <div className="msg-body">{blocks}</div>;
}
