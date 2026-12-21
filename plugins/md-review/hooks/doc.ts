export type Comment = { line: number; raw: string; quote?: string; note: string }

export type Block =
  | { kind: 'md'; key: string; start: number; end: number; text: string }
  | { kind: 'mermaid'; key: string; start: number; end: number; source: string }
  | { kind: 'comment'; key: string; comment: Comment }
  | {
      kind: 'admonition'
      key: string
      start: number
      end: number
      type: string
      title: string
      collapsible: boolean
      body: string
    }

const ADMONITION = /^(!!!|\?\?\?\+?) ?([\w-]+(?: +[\w-]+)*)(?: +"(.*?)")? *$/
const BODY_INDENT = /^(?: {4}|\t)/

const MARKER = /^\s*<!--\s*review:\s*(.*?)\s*-->\s*$/
const QUOTED = /^“(.*?)”\s*(.*)$/s
const FENCE = /^\s*(```|~~~)\s*([\w-]*)/

const LIST_ITEM = /^ {0,3}(?:[-+*]|\d+[.)])\s/

const QUOTE_LIMIT = 160

const scan = (lines: string[]) => {
  const inFence: boolean[] = []
  const fences: { open: number; close: number; lang: string }[] = []
  let open: { at: number; mark: string; lang: string } | null = null
  lines.forEach((line, i) => {
    const found = FENCE.exec(line)
    if (open !== null) {
      inFence[i] = true
      if (found && found[1] === open.mark && (found[2] ?? '') === '') {
        fences.push({ open: open.at, close: i, lang: open.lang })
        open = null
      }
      return
    }
    if (found) {
      open = { at: i, mark: found[1] ?? '```', lang: (found[2] ?? '').toLowerCase() }
      inFence[i] = true
      return
    }
    inFence[i] = false
  })
  if (open !== null) {
    const left: { at: number; lang: string } = open
    fences.push({ open: left.at, close: lines.length - 1, lang: left.lang })
  }
  return { inFence, fences }
}

const parseMarker = (line: number, raw: string): Comment => {
  const quoted = QUOTED.exec(raw)
  return quoted
    ? { line, raw, quote: quoted[1] ?? '', note: quoted[2] ?? '' }
    : { line, raw, note: raw }
}

const markerAt = (lines: string[], inFence: boolean[], i: number): string | undefined => {
  if (inFence[i]) return undefined
  return MARKER.exec(lines[i] ?? '')?.[1]
}

export const markerFor = (note: string, quote?: string): string => {
  const clean = (s: string) => s.replace(/\s+/g, ' ').replace(/-->/g, '--&gt;').trim()
  const head = quote ? `“${clean(quote).replace(/[“”]/g, '"')}” ` : ''
  return `<!-- review: ${head}${clean(note)} -->`
}

export const blocks = (text: string): Block[] => {
  const lines = text.split('\n')
  const { inFence, fences } = scan(lines)
  const mermaidAt = new Map(fences.filter(f => f.lang === 'mermaid').map(f => [f.open, f]))
  const isBlank = (i: number) => !inFence[i] && (lines[i] ?? '').trim() === ''
  const out: Block[] = []
  let start = -1
  let last = -1
  let box: { at: number; type: string; title: string; collapsible: boolean } | null = null
  const push = (from: number, to: number) => {
    let end = to
    while (end > from && (lines[end - 1] ?? '').trim() === '') end--
    if (end > from) {
      out.push({ kind: 'md', key: `md${from}`, start: from, end, text: lines.slice(from, end).join('\n') })
    }
  }
  const flush = () => {
    if (start >= 0 && box !== null) {
      const opens = start === box.at
      out.push({
        kind: 'admonition',
        key: `ad${start}`,
        start,
        end: last + 1,
        type: box.type,
        title: opens ? box.title : '',
        collapsible: opens && box.collapsible,
        body: lines
          .slice(opens ? start + 1 : start, last + 1)
          .map(line => line.replace(BODY_INDENT, ''))
          .join('\n')
          .replace(/^(?:[ \t]*\n)+/, ''),
      })
    } else if (start >= 0) {
      let from = start
      let base = -1
      const indent = (i: number) => /^ */.exec(lines[i] ?? '')?.[0].length ?? 0
      for (let i = start; i <= last; i++) {
        if (inFence[i] || !LIST_ITEM.test(lines[i] ?? '')) continue
        if (base < 0) base = indent(i)
        if (i > start && indent(i) <= base) {
          push(from, i)
          from = i
        }
      }
      push(from, last + 1)
    }
    start = -1
  }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] ?? ''
    const insideFence = inFence[i] === true && inFence[i - 1] === true
    if (box !== null && !insideFence && !isBlank(i) && !MARKER.test(line) && !BODY_INDENT.test(line)) {
      flush()
      box = null
    }
    const opening = inFence[i] ? null : ADMONITION.exec(line)
    if (opening) {
      flush()
      const type = (opening[2] ?? '').split(' ')[0]?.toLowerCase() ?? ''
      box = {
        at: i,
        type,
        title: opening[3] ?? type.charAt(0).toUpperCase() + type.slice(1),
        collapsible: opening[1] !== '!!!',
      }
      start = i
      last = i
      continue
    }
    const fence = mermaidAt.get(i)
    if (fence) {
      flush()
      const close = fence.close > fence.open ? fence.close : lines.length
      out.push({
        kind: 'mermaid',
        key: `mm${i}`,
        start: i,
        end: Math.min(fence.close + 1, lines.length),
        source: lines.slice(i + 1, close).join('\n'),
      })
      i = fence.close
      continue
    }
    const raw = markerAt(lines, inFence, i)
    if (raw !== undefined) {
      flush()
      out.push({ kind: 'comment', key: `c${i}`, comment: parseMarker(i, raw) })
      continue
    }
    if (isBlank(i)) {
      let next = i + 1
      while (next < lines.length && isBlank(next)) next++
      const continues = start >= 0 && /^\s/.test(lines[next] ?? '') && !mermaidAt.has(next)
      if (!continues) flush()
      continue
    }
    if (start < 0) start = i
    last = i
  }
  flush()
  return out
}

const DEFINITION = /^ {0,3}\[(?!\^)((?:\\.|[^\]\\])+)\]:\s*\S/

const labelKey = (label: string) => label.replace(/\s+/g, ' ').trim().toLowerCase()

export const linkDefinitions = (text: string): Map<string, string> => {
  const lines = text.split('\n')
  const { inFence } = scan(lines)
  const found = new Map<string, string>()
  lines.forEach((line, i) => {
    const label = inFence[i] ? undefined : DEFINITION.exec(line)?.[1]
    if (label !== undefined && !found.has(labelKey(label))) found.set(labelKey(label), line)
  })
  return found
}

export const withDefinitions = (text: string, definitions: Map<string, string>): string => {
  const flat = labelKey(text)
  const own = linkDefinitions(text)
  const used = [...definitions].filter(([label]) => !own.has(label) && flat.includes(`[${label}]`))
  return used.length === 0 ? text : `${text}\n\n${used.map(([, line]) => line).join('\n')}`
}

export type Changes = {
  base: string
  added: number[]
  changed: number[]
  removed: { after: number; text: string }[]
}

const HUNK = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/

export const parseDiff = (diff: string, base: string): Changes => {
  const changes: Changes = { base, added: [], changed: [], removed: [] }
  let hunk: { after: number; removed: string[] } | null = null
  const flush = () => {
    if (hunk !== null && hunk.removed.length > 0) {
      changes.removed.push({ after: hunk.after, text: hunk.removed.join('\n') })
    }
    hunk = null
  }
  for (const line of diff.split('\n')) {
    const head = HUNK.exec(line)
    if (head) {
      flush()
      const oldCount = head[2] === undefined ? 1 : Number(head[2])
      const newStart = Number(head[3])
      const newCount = head[4] === undefined ? 1 : Number(head[4])
      const into = oldCount === 0 ? changes.added : changes.changed
      for (let i = 0; i < newCount; i++) into.push(newStart - 1 + i)
      hunk = newCount === 0 ? { after: newStart - 1, removed: [] } : null
      continue
    }
    if (hunk !== null && line.startsWith('-') && !line.startsWith('---')) {
      hunk.removed.push(line.slice(1))
    }
  }
  flush()
  return changes
}

export const allAdded = (text: string, base: string): Changes => ({
  base,
  added: text.split('\n').map((_, i) => i),
  changed: [],
  removed: [],
})

export const changeOf = (changes: Changes, start: number, end: number): 'added' | 'changed' | undefined => {
  const within = (line: number) => line >= start && line < end
  if (changes.changed.some(within)) return 'changed'
  if (changes.added.some(within)) return 'added'
  return undefined
}

export const paneIdFor = (file: string): string => {
  let hash = 0x811c9dc5
  for (let i = 0; i < file.length; i++) {
    hash ^= file.charCodeAt(i)
    hash = Math.imul(hash, 0x01000193) >>> 0
  }
  return `md-${hash.toString(16).padStart(8, '0')}`
}

export const replaceLines = (text: string, start: number, end: number, source: string): string => {
  const lines = text.split('\n')
  if (source.trim() !== '') {
    lines.splice(start, end - start, ...source.replace(/\n+$/, '').split('\n'))
    return lines.join('\n')
  }
  lines.splice(start, end - start)
  const isBlank = (i: number) => (lines[i] ?? '').trim() === ''
  while (start > 0 && start < lines.length && isBlank(start - 1) && isBlank(start)) {
    lines.splice(start, 1)
  }
  return lines.join('\n')
}

export const linesOf = (text: string, start: number, end: number): string =>
  text.split('\n').slice(start, end).join('\n')

export const comments = (text: string): Comment[] =>
  blocks(text).flatMap(block => (block.kind === 'comment' ? [block.comment] : []))

const normalize = (s: string): string =>
  s
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\]\[[^\]]*\]/g, ']')
    .replace(/^\s*(?:[-+*]|\d+[.)])\s+/, '')
    .replace(/[*_`~#>|\\[\]]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase()

const probes = (selection: string): string[] => {
  const parts = selection
    .split('\n')
    .map(normalize)
    .filter(part => part.length > 0)
  const last = parts[parts.length - 1]
  const first = parts[0]
  return [last, first]
    .filter((part): part is string => part !== undefined)
    .map(part => (part.length > 60 ? part.slice(0, 60) : part))
}

export const anchorFor = (text: string, selection: string): number | undefined => {
  const lines = text.split('\n')
  const { inFence, fences } = scan(lines)
  const pieces: { line: number; start: number }[] = []
  let joined = ''
  lines.forEach((line, i) => {
    const text = normalize(line)
    if (text === '' || markerAt(lines, inFence, i) !== undefined) return
    if (joined !== '') joined += ' '
    pieces.push({ line: i, start: joined.length })
    joined += text
  })
  for (const probe of probes(selection)) {
    const found = joined.indexOf(probe)
    if (found < 0) continue
    const end = found + probe.length - 1
    const hit = pieces.filter(piece => piece.start <= end).pop()?.line
    if (hit === undefined) continue
    const fence = fences.find(f => f.open <= hit && hit <= f.close)
    if (fence) return fence.close + 1
    let at = hit + 1
    const isHeading = (i: number) => /^#{1,6}\s/.test(lines[i] ?? '')
    if (!isHeading(hit)) {
      while (
        at < lines.length &&
        (lines[at] ?? '').trim() !== '' &&
        !inFence[at] &&
        !isHeading(at) &&
        !/^ {0,1}(?:[-+*]|\d+[.)])\s/.test(lines[at] ?? '')
      )
        at++
    }
    return at
  }
  return undefined
}

export const quoteOf = (selection: string): string => {
  const flat = selection.replace(/\s+/g, ' ').trim()
  return flat.length > QUOTE_LIMIT ? `${flat.slice(0, QUOTE_LIMIT - 1)}…` : flat
}

export const insertComment = (text: string, at: number, note: string, quote?: string): string => {
  const lines = text.split('\n')
  lines.splice(Math.min(at, lines.length), 0, markerFor(note, quote))
  return lines.join('\n')
}

export const removeComment = (text: string, comment: Comment): string => {
  const lines = text.split('\n')
  const { inFence } = scan(lines)
  const matches = (i: number) => markerAt(lines, inFence, i) === comment.raw
  const line = matches(comment.line) ? comment.line : lines.findIndex((_, i) => matches(i))
  if (line < 0) return text
  lines.splice(line, 1)
  return lines.join('\n')
}
