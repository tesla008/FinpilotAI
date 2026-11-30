import { Fragment, type ReactNode } from 'react'

// **bold** anywhere, and _italic_ only when the underscores sit at word edges,
// so identifiers like snake_case are left alone.
const INLINE = /\*\*([^*\n]+)\*\*|(?<![\w])_([^_\n]+)_(?![\w])/g

/**
 * Renders Fino's light markdown — bold and italics — as real elements. Built
 * from React nodes rather than HTML, so message text can never inject markup.
 * Line breaks and "- " bullets are preserved by the bubble's
 * `whitespace-pre-wrap`.
 */
export function FormattedMessage({ text }: { text: string }) {
  const nodes: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(INLINE)) {
    const start = match.index ?? 0
    if (start > last) nodes.push(text.slice(last, start))
    if (match[1] !== undefined) {
      nodes.push(<strong key={start} className="font-semibold">{match[1]}</strong>)
    } else {
      nodes.push(<em key={start} className="text-muted">{match[2]}</em>)
    }
    last = start + match[0].length
  }
  if (last < text.length) nodes.push(text.slice(last))
  return <Fragment>{nodes}</Fragment>
}
