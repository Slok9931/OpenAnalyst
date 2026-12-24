export type Span = { text: string; bold: boolean };
export type Block = { list: boolean; lines: Span[][] };

function toSpans(line: string): Span[] {
  // Splitting on a group keeps the bold parts, at the odd positions.
  return line.split(/\*\*(?=\S)(.+?)(?<=\S)\*\*/).map((text, i) => ({ text, bold: i % 2 === 1 })).filter((span) => span.text);
}

/** Read the only formatting an answer may hold: **bold** and lines starting with "- ". Anything else stays plain text. */
export function parseRichText(text: string): Block[] {
  const blocks: Block[] = [];
  let open = false;
  for (const line of text.split('\n')) {
    if (!line.trim()) { open = false; continue; }
    const list = line.startsWith('- ');
    if (!open || blocks.at(-1)!.list !== list) blocks.push({ list, lines: [] });
    open = true;
    blocks.at(-1)!.lines.push(toSpans(list ? line.slice(2) : line));
  }
  return blocks;
}
