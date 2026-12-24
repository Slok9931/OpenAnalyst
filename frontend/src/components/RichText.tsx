import { parseRichText, type Span } from './parseRichText';

const Line = ({ spans }: { spans: Span[] }) => spans.map((span, i) => (span.bold ? <strong key={i} className="text-foreground font-semibold">{span.text}</strong> : span.text));

/** An answer or a note, with bold figures and short lists. */
export function RichText({ text, className = '' }: { text: string; className?: string }) {
  return (
    <div className={`space-y-2 wrap-break-word ${className}`}>
      {parseRichText(text).map((block, i) =>
        block.list ? (
          <ul key={i} className="marker:text-muted-foreground list-disc space-y-1 ps-5">{block.lines.map((spans, j) => <li key={j}><Line spans={spans} /></li>)}</ul>
        ) : (
          <p key={i} className="whitespace-pre-line">{block.lines.map((spans, j) => <span key={j}>{j > 0 && '\n'}<Line spans={spans} /></span>)}</p>
        ),
      )}
    </div>
  );
}
