import { atom, memberOf, read, update } from 'claude-code'
import type { EngineInterface as Engine, Register } from 'claude-code'

import type { BlockEdit, Diagram, FileChanges, Typed, View } from '../types'
import {
  allAdded,
  anchorFor,
  blocks,
  changeOf,
  comments,
  insertComment,
  linesOf,
  linkDefinitions,
  paneIdFor,
  parseDiff,
  quoteOf,
  removeComment,
  replaceLines,
  withDefinitions,
} from './doc'

const BLANK_PANE = 'md-review'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'

const ADMONITION_COLORS: Record<string, 'warning' | 'error' | 'success'> = {
  warning: 'warning',
  caution: 'warning',
  attention: 'warning',
  danger: 'error',
  error: 'error',
  failure: 'error',
  bug: 'error',
  tip: 'success',
  hint: 'success',
  success: 'success',
}

const EMPTY: View = { path: '', mode: 'rendered', pending: null, block: null, notice: '' }

const views = atom({ plugin: 'md-review', key: 'view' } as const, EMPTY)
const typed = atom({ plugin: 'md-review', key: 'typed' } as const, {} as Record<string, Typed>)
const active = atom({ plugin: 'md-review', key: 'active' } as const, BLANK_PANE)
const diagrams = atom(
  { plugin: 'md-review', key: 'diagrams' } as const,
  {} as Record<string, Diagram>,
)
const mtime = atom({ plugin: 'md-review', key: 'mtime' } as const, 0)
const changes = atom(
  { plugin: 'md-review', key: 'changes' } as const,
  {} as Record<string, FileChanges>,
)

const typing = new Map<string, Typed>()
const rendering = new Set<string>()
const diffing = new Set<string>()

const DIFF_SCRIPT = [
  'cd "$(dirname "$1")" || exit 3',
  'f="$(basename "$1")"',
  'ref="$(git rev-parse --abbrev-ref origin/HEAD 2>/dev/null)"',
  '[ -n "$ref" ] || ref=main',
  'base="$(git merge-base HEAD "$ref")" || exit 4',
  'echo "BASE $ref"',
  'if git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then',
  '  git diff --no-color --no-ext-diff -U0 "$base" -- "$f"',
  'else',
  '  echo UNTRACKED',
  'fi',
].join('\n')

const computeChanges = async ($: Engine, file: string) => {
  if (diffing.has(file)) return
  const stamp = await read($, mtime)
  if ((await read($, changes))[file]?.stamp === stamp) return
  diffing.add(file)
  const text = (await load($, file)) ?? ''
  let result: FileChanges
  try {
    const ran = await $.process.run(['/bin/sh', '-c', DIFF_SCRIPT, 'md-review', file], { timeoutMs: 20000 })
    const [first = '', ...rest] = ran.stdout.split('\n')
    const base = first.startsWith('BASE ') ? first.slice(5) : ''
    if (ran.exitCode !== 0 || base === '') {
      result = { base, added: [], changed: [], removed: [], stamp, error: 'not in a git branch' }
    } else if (rest[0] === 'UNTRACKED') {
      result = { ...allAdded(text, base), stamp }
    } else {
      result = { ...parseDiff(rest.join('\n'), base), stamp }
    }
  } catch (error) {
    result = { base: '', added: [], changed: [], removed: [], stamp, error: String(error) }
  }
  diffing.delete(file)
  await update($, changes, all => ({ ...all, [file]: result }))
}

const getView = async ($: Engine, id: string): Promise<View> => (await read($, memberOf(views, { requestId: id }))) ?? EMPTY

const patch = ($: Engine, id: string, change: (current: View) => Partial<View>) =>
  update($, memberOf(views, { requestId: id }), current => {
    const base = current ?? EMPTY
    return { ...base, ...change(base) }
  })

const typedIn = (id: string): Typed => typing.get(id) ?? {}

const setTyped = ($: Engine, id: string, change: Partial<Typed>) => {
  const next = { ...typedIn(id), ...change }
  typing.set(id, next)
  return update($, typed, all => ({ ...all, [id]: next }))
}

const restoreTyped = async ($: Engine) => {
  for (const [id, was] of Object.entries(await read($, typed))) {
    if (!typing.has(id)) typing.set(id, was)
  }
}

const say = ($: Engine, id: string, notice: string) => patch($, id, () => ({ notice }))

const statMtime = async ($: Engine, file: string): Promise<number> => {
  try {
    return (await $.fs.stat(file)).mtimeMs
  } catch {
    return 0
  }
}

const load = async ($: Engine, file: string): Promise<string | undefined> => {
  try {
    return await $.fs.read(file)
  } catch {
    return undefined
  }
}

const save = async ($: Engine, file: string, text: string) => {
  await $.fs.write(file, text)
  await update($, mtime, () => Date.now())
}

const saveDraft = async ($: Engine, id: string) => {
  const { path: file } = await getView($, id)
  const current = typedIn(id).raw
  if (current === undefined) return
  const onDisk = await statMtime($, file)
  if (onDisk > current.baseMtime) {
    await setTyped($, id, { raw: { ...current, baseMtime: onDisk } })
    await say($, id, 'The file changed on disk since you started editing. Save again to overwrite, or Revert.')
    return
  }
  await save($, file, current.text)
  if (typedIn(id).raw === current) await setTyped($, id, { raw: undefined })
  await say($, id, '')
}

const saveBlock = async ($: Engine, id: string, edit: BlockEdit, next: string) => {
  const { path: file } = await getView($, id)
  const fresh = await load($, file)
  if (fresh === undefined) return
  if (linesOf(fresh, edit.start, edit.end) !== edit.original) {
    await say($, id, 'That block changed on disk while you edited it. Copy your text, then Cancel and edit again.')
    return
  }
  await save($, file, replaceLines(fresh, edit.start, edit.end, next))
  await setTyped($, id, { block: undefined })
  await patch($, id, () => ({ block: null, notice: '' }))
}

const saveComment = async ($: Engine, id: string, note: string) => {
  const { path: file, pending } = await getView($, id)
  await patch($, id, () => ({ pending: null }))
  await setTyped($, id, { comment: undefined })
  if (pending === null || note.trim() === '') return
  const fresh = await load($, file)
  if (fresh === undefined) return
  const at = anchorFor(fresh, pending.quote) ?? pending.at
  await save($, file, insertComment(fresh, at, note, pending.quote))
}

const openFile = async ($: Engine, file: string, from?: string) => {
  const trimmed = file.trim()
  const id = paneIdFor(trimmed)
  const current = await getView($, id)
  if (current.path !== trimmed) await update($, memberOf(views, { requestId: id }), () => ({ ...EMPTY, path: trimmed }))
  await update($, active, () => id)
  await update($, mtime, () => Date.now())
  await $.ui.open({ id, title: trimmed.split('/').pop() || 'Markdown' })
  await computeChanges($, trimmed)
  if (from === BLANK_PANE) {
    try {
      await $.ui.close({ id: BLANK_PANE })
    } catch {
      return
    }
  }
}

const startComment = async ($: Engine, id: string, selection: string | undefined) => {
  const { path: file } = await getView($, id)
  const text = file === '' ? undefined : await load($, file)
  if (text === undefined) return
  if (selection === undefined || selection.trim() === '') {
    await say($, id, 'Highlight the text you want to comment on, then press Enter.')
    return
  }
  const at = anchorFor(text, selection)
  if (at === undefined) {
    await say($, id, 'Could not find the highlighted text in the file. Try a shorter highlight within one paragraph.')
    return
  }
  await openComment($, id, quoteOf(selection), at)
}

const openComment = async ($: Engine, id: string, quote: string, at: number) => {
  if ((await getView($, id)).pending?.at !== at) await setTyped($, id, { comment: undefined })
  await setTyped($, id, { block: undefined })
  await patch($, id, () => ({ notice: '', block: null, mode: 'rendered', pending: { quote, at } }))
  focusSoon($, id, commentKey(at))
}

const commentKey = (at: number) => `comment-text${at}`

const focusSoon = ($: Engine, id: string, key: string) => {
  void $.ui.focus({ requestId: id, key }).catch(() => undefined)
}

const PX_PER_COLUMN = 7.5
const PX_PER_ROW = 17
const PNG_SCALE = 2

const cellsFor = (diagram: Diagram, columns: number): { columns: number; rows: number } => {
  const cssWidth = (diagram.width ?? 400) / PNG_SCALE
  const cssHeight = (diagram.height ?? 200) / PNG_SCALE
  const wide = Math.max(8, Math.min(columns - 5, Math.round(cssWidth / PX_PER_COLUMN), 255))
  const tall = Math.round((wide * PX_PER_COLUMN * cssHeight) / cssWidth / PX_PER_ROW)
  return { columns: wide, rows: Math.max(1, Math.min(tall, 255)) }
}

const pngBytes = new Map<string, string>()

const pngSize = (base64: string): { width: number; height: number } => {
  const head = Uint8Array.from(atob(base64.slice(0, 44)), c => c.charCodeAt(0))
  const view = new DataView(head.buffer)
  return { width: view.getUint32(16), height: view.getUint32(20) }
}

const hashOf = async (source: string): Promise<string> => {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(source))
  return [...new Uint8Array(digest)]
    .slice(0, 12)
    .map(byte => byte.toString(16).padStart(2, '0'))
    .join('')
}

const renderDiagram = async ($: Engine, hash: string, source: string) => {
  if (rendering.has(hash)) return
  rendering.add(hash)
  let result: Diagram
  try {
    const env: Record<string, string> = { PUPPETEER_SKIP_DOWNLOAD: '1' }
    if (await $.fs.exists(CHROME)) env.PUPPETEER_EXECUTABLE_PATH = CHROME
    const shell = (await $.fs.exists('/bin/zsh')) ? '/bin/zsh' : '/bin/sh'
    const ran = await $.process.run(
      [
        shell,
        '-lc',
        `mkdir -p ~/.cache/md-review && npx -y @mermaid-js/mermaid-cli@11 -i - -o ~/.cache/md-review/${hash}.png -e png -s ${PNG_SCALE} -b white >/dev/null && echo ~/.cache/md-review/${hash}.png`,
      ],
      { stdin: source, env, timeoutMs: 180000 },
    )
    const png = ran.stdout.trim()
    if (ran.exitCode !== 0 || !png.endsWith('.png')) {
      const reason = ran.stderr.trim().split('\n').slice(-3).join(' ')
      result = { error: reason || `mermaid-cli exited ${ran.exitCode}` }
    } else {
      const { base64 } = await $.fs.read(png, { as: 'bytes' })
      pngBytes.set(png, base64)
      result = { png, ...pngSize(base64) }
    }
  } catch (error) {
    result = { error: String(error) }
  }
  rendering.delete(hash)
  await update($, diagrams, all => ({ ...all, [hash]: result }))
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await restoreTyped($)
    await $.command.register({
      name: 'md-review',
      description: 'Open a Markdown file in the review pane, one tab per file: /md-review <path>',
    })
    await $.tool.register({
      name: 'open',
      description:
        'Open a Markdown file in the md-review side pane, where the person reads it rendered, ' +
        'edits it and leaves review comments. Each file gets its own tab; opening several keeps them all. ' +
        'Use when the person asks to open, show or review a .md file in the pane. ' +
        'Comments land in the file as <!-- review: “quote” note --> lines.',
      inputSchema: {
        type: 'object',
        properties: {
          path: { type: 'string', description: 'The .md file, absolute or relative to the session folder' },
        },
        required: ['path'],
      },
      isDeferred: false,
    })
    $.clock.every(2000, async () => {
      const seen = await read($, mtime)
      let newest = seen
      const files: string[] = []
      for (const pane of await $.ui.panes()) {
        const { path: file } = await getView($, pane.id)
        if (file === '') continue
        files.push(file)
        newest = Math.max(newest, await statMtime($, file))
      }
      if (newest > seen) await update($, mtime, () => newest)
      for (const file of files) await computeChanges($, file)
    })
    return next(e)
  })

  on('command.run', { command: 'md-review' }, async ($, e) => {
    const file = e.args.trim()
    if (file === '') {
      await $.ui.open({ id: BLANK_PANE, title: 'Markdown' })
      return { text: 'Markdown review pane opened. Give it a path.' }
    }
    await openFile($, file)
    return { text: `Opened ${file} in the review pane.` }
  })

  on('tool.call', { tool: 'mcp__md-review__open' }, async ($, e) => {
    const file = String((e as unknown as { path?: unknown }).path ?? '').trim()
    if (file === '') return { deny: 'path is required' }
    if ((await load($, file)) === undefined) return { deny: `Cannot read ${file}` }
    await openFile($, file)
    return { result: `Opened ${file} in its own md-review tab.` }
  })

  on('ui.focus', { component: 'Pane' }, async ($, e, next) => {
    if (e.requestId !== undefined) await update($, active, () => e.requestId ?? BLANK_PANE)
    return next(e)
  }).catch(($, e, next) => next(e))

  on('ui.key', { component: 'Pane' }, async ($, e, next) => {
    if (e.key !== 'return' || e.shift || e.ctrl || e.meta) return next(e)
    const id = e.requestId
    if (id === undefined) return next(e)
    const current = await getView($, id)
    if (current.path === '' || current.mode !== 'rendered') return next(e)
    if (current.pending !== null || current.block !== null) return next(e)
    const selected = (await $.ui.selection())?.text
    if (selected === undefined || selected.trim() === '') return next(e)
    await startComment($, id, selected)
    return {}
  })

  on('ui.render', { component: 'ContextMenu' }, async ($, e, next) => {
    const selected = e.props.selection?.text
    const id = await read($, active)
    if (selected === undefined || selected.trim() === '' || (await getView($, id)).path === '') {
      return next(e)
    }
    const { Button } = $.ui.resolve(e)
    return (
      <Button key="md-review-comment" onPress={() => startComment($, id, selected)}>
        Comment on this in md-review
      </Button>
    )
  })

  on('ui.render', { component: 'Pane' }, async ($, e) => {
    const id = e.requestId
    const table = $.ui.resolve(e)
    const { Box, Text, Button, Input, Markdown, Code } = table
    const Image = 'Image' in table ? table.Image : undefined
    const current = (await read($, memberOf(views, e))) ?? EMPTY
    const { path: file, mode: view, pending: asking, block: edit, notice: message } = current
    const rendered = await read($, diagrams)
    await read($, mtime)
    const allChanges = await read($, changes)

    const pathRow = (
      <Input
        key="path"
        placeholder="Path to a .md file, relative or absolute: opens in a new tab"
        value={file}
        submitLabel="open"
        onSubmit={value => (value.trim() === '' || value.trim() === file ? undefined : openFile($, value, id))}
      />
    )

    if (file === '') {
      return (
        <Box flexDirection="column" gap={1}>
          {pathRow}
          <Text dimColor>Open a .md file to read, edit and comment on it. Each file gets its own tab.</Text>
        </Box>
      )
    }

    const shownMtime = await statMtime($, file)
    const text = await load($, file)
    if (text === undefined) {
      return (
        <Box flexDirection="column" gap={1}>
          {pathRow}
          <Text color="error">Cannot read {file}.</Text>
        </Box>
      )
    }

    const count = comments(text).length
    const editing = typedIn(id).raw
    const fileChanges = allChanges[file]
    const marks = fileChanges !== undefined && fileChanges.error === undefined ? fileChanges : undefined
    const showChanges = marks !== undefined && current.hideChanges !== true
    const changedBlocks =
      marks === undefined
        ? 0
        : blocks(text).filter(item => item.kind !== 'comment' && changeOf(marks, item.start, item.end) !== undefined)
            .length
    const toolbar = (
      <Box flexDirection="row" gap={1} flexWrap="wrap">
        <Button
          key="rendered"
          variant={view === 'rendered' ? 'primary' : undefined}
          onPress={() => patch($, id, () => ({ mode: 'rendered' }))}
        >
          Rendered
        </Button>
        <Button
          key="raw"
          variant={view === 'raw' ? 'primary' : undefined}
          onPress={() => patch($, id, () => ({ mode: 'raw' }))}
        >
          Raw
        </Button>
        {view === 'raw' && (
          <Button key="save" variant="primary" onPress={() => saveDraft($, id)}>
            Save
          </Button>
        )}
        {view === 'raw' && (
          <Button
            key="revert"
            dimColor
            onPress={async () => {
              await setTyped($, id, { raw: undefined })
              await patch($, id, one => ({ notice: '', reverts: (one.reverts ?? 0) + 1 }))
            }}
          >
            Revert
          </Button>
        )}
        {marks !== undefined && (
          <Button
            key="changes"
            label={`Changes against ${marks.base}`}
            variant={showChanges ? 'primary' : undefined}
            onPress={() => patch($, id, one => ({ hideChanges: one.hideChanges !== true }))}
          >
            {`Changes ${changedBlocks}`}
          </Button>
        )}
        <Button key="reload" dimColor onPress={() => update($, mtime, () => Date.now())}>
          Reload
        </Button>
        {count > 0 && (
          <Button
            key="ask"
            onPress={() =>
              $.prompt.submit({
                text:
                  `Address the ${count} review comment${count === 1 ? '' : 's'} in ${file}. ` +
                  'Each is an HTML comment line of the form <!-- review: “quoted text” note --> ' +
                  'placed right after the passage it is about; the quoted text, when present, is ' +
                  'the exact passage the reviewer highlighted. Make the change the note asks for, ' +
                  'then delete that marker line. If a note is a question rather than a request, ' +
                  'answer it in chat and leave its marker in place.',
              })
            }
          >
            {`Send ${count} to Claude`}
          </Button>
        )}
      </Box>
    )

    const status = message !== '' && <Text color="warning">{message}</Text>

    if (view === 'raw') {
      const rows = Math.max(6, (e.viewport?.rows ?? 30) - 6)
      return (
        <Box flexDirection="column" gap={1}>
          {pathRow}
          {toolbar}
          {status}
          <Input
            key={`raw-text${current.reverts ?? ''}`}
            rows={rows}
            value={editing?.text ?? text}
            submitLabel=""
            onInput={next => setTyped($, id, { raw: { text: next, baseMtime: typedIn(id).raw?.baseMtime ?? shownMtime } })}
            onSubmit={async next => {
              await setTyped($, id, { raw: { text: next, baseMtime: typedIn(id).raw?.baseMtime ?? shownMtime } })
              await saveDraft($, id)
            }}
          />
        </Box>
      )
    }

    const items = blocks(text)
    const definitions = linkDefinitions(text)
    const hashes = await Promise.all(
      items.map(item => (item.kind === 'mermaid' ? hashOf(item.source) : Promise.resolve(''))),
    )
    for (const [i, item] of items.entries()) {
      if (Image === undefined || item.kind !== 'mermaid') continue
      const known = rendered[hashes[i] ?? '']
      if (known?.png === undefined && known?.error === undefined) {
        void renderDiagram($, hashes[i] ?? '', item.source)
      } else if (known.png !== undefined && !pngBytes.has(known.png)) {
        try {
          pngBytes.set(known.png, (await $.fs.read(known.png, { as: 'bytes' })).base64)
        } catch {
          void renderDiagram($, hashes[i] ?? '', item.source)
        }
      }
    }

    const itemStart = (item: (typeof items)[number]) =>
      item.kind === 'comment' ? item.comment.line : item.start
    const placeAfter =
      asking === null ? -1 : items.reduce((found, item, i) => (itemStart(item) < asking.at ? i : found), -1)
    const removedAfter = new Map<number, { after: number; text: string }[]>()
    for (const gone of showChanges ? marks.removed : []) {
      const at = items.reduce((found, item, i) => (itemStart(item) <= gone.after ? i : found), -1)
      removedAfter.set(at, [...(removedAfter.get(at) ?? []), gone])
    }
    const commentBox = asking !== null && (
      <Box
        key="pending"
        flexDirection="column"
        gap={1}
        borderStyle="round"
        borderColor="accent"
        paddingX={1}
      >
        <Text dimColor>On “{asking.quote}”</Text>
        <Input
          key={commentKey(asking.at)}
          rows={3}
          value={typedIn(id).comment ?? ''}
          placeholder="Your comment. Enter adds it, Shift+Enter starts a new line"
          submitLabel=""
          onInput={next => setTyped($, id, { comment: next })}
          onSubmit={note => saveComment($, id, note)}
        />
        <Box flexDirection="row" gap={1} justifyContent="flex-end">
          <Button
            key="cancel-comment"
            dimColor
            onPress={async () => {
              await setTyped($, id, { comment: undefined })
              await patch($, id, () => ({ pending: null }))
            }}
          >
            Cancel
          </Button>
          <Button
            key="add-comment"
            variant="primary"
            onPress={() => saveComment($, id, typedIn(id).comment ?? '')}
          >
            Add
          </Button>
        </Box>
      </Box>
    )

    return (
      <Box flexDirection="column" gap={1}>
        {pathRow}
        {toolbar}
        {status}
        {editing !== undefined && editing.text !== text && (
          <Text color="warning">Unsaved raw edits: switch to Raw to save or revert them.</Text>
        )}
        {placeAfter < 0 && commentBox}
        {(removedAfter.get(-1) ?? []).map(drawRemoved)}
        {items.flatMap((item, i) => {
          const drawn = [drawItem(item, i), ...(removedAfter.get(i) ?? []).map(drawRemoved)]
          return i === placeAfter && commentBox ? [...drawn, commentBox] : drawn
        })}
      </Box>
    )

    function drawRemoved(gone: { after: number; text: string }) {
      return (
        <Box key={`removed${gone.after}`} flexDirection="row" gap={1}>
          <Box width={1} flexShrink={0} backgroundColor="diffRemoved" />
          <Box flexGrow={1} flexShrink={1}>
            <Text color="diffRemoved" dimColor>
              {`Removed: ${quoteOf(gone.text)}`}
            </Text>
          </Box>
        </Box>
      )
    }

    function drawAdmonition(item: Extract<(typeof items)[number], { kind: 'admonition' }>, path: string) {
      const color = ADMONITION_COLORS[item.type] ?? 'accent'
      return (
        <Box key={`box${path}`} flexDirection="column" borderStyle="round" borderColor={color} paddingX={1}>
          {item.title !== '' && (
            <Box flexDirection="row" gap={1}>
              <Text bold color={color}>
                {item.title}
              </Text>
              {item.collapsible && <Text dimColor>collapsible</Text>}
            </Box>
          )}
          {blocks(item.body).map(inner => {
            if (inner.kind === 'admonition') return drawAdmonition(inner, `${path}.${inner.start}`)
            if (inner.kind !== 'md') return null
            const key = `md-body${path}.${inner.start}`
            return <Markdown key={key} text={withDefinitions(inner.text, definitions)} />
          })}
        </Box>
      )
    }

    function drawItem(item: (typeof items)[number], i: number) {
      if (item.kind !== 'comment') {
        if (edit !== null && edit.start === item.start) {
          return (
            <Box key={`edit${item.start}`} flexDirection="column" gap={1}>
              <Input
                key={`block${item.start}`}
                rows={Math.max(2, edit.original.split('\n').length + 1)}
                value={typedIn(id).block ?? edit.original}
                submitLabel=""
                onInput={next => setTyped($, id, { block: next })}
                onSubmit={next => saveBlock($, id, edit, next)}
              />
              <Box flexDirection="row" gap={1} justifyContent="flex-end">
                <Button
                  key={`cancel${item.start}`}
                  dimColor
                  onPress={async () => {
                    await setTyped($, id, { block: undefined })
                    await patch($, id, () => ({ block: null }))
                  }}
                >
                  Cancel
                </Button>
                <Button
                  key={`save${item.start}`}
                  variant="primary"
                  onPress={() => saveBlock($, id, edit, typedIn(id).block ?? edit.original)}
                >
                  Save
                </Button>
              </Box>
            </Box>
          )
        }
        let body
        if (item.kind === 'md') {
          body = <Markdown key={`md-body${item.start}`} text={withDefinitions(item.text, definitions)} />
        } else if (item.kind === 'admonition') {
          body = drawAdmonition(item, `${item.start}`)
        } else {
          const diagram = rendered[hashes[i] ?? '']
          const bytes = diagram?.png === undefined ? undefined : pngBytes.get(diagram.png)
          if (Image === undefined) {
            body = <Code key={`code${item.start}`} language="mermaid" source={item.source} />
          } else if (diagram !== undefined && bytes !== undefined) {
            const cells = cellsFor(diagram, e.props.bodyColumns)
            body = (
              <Image
                key={`png${hashes[i] ?? item.start}`}
                source={{ png: bytes }}
                columns={cells.columns}
                rows={cells.rows}
                alt="Mermaid diagram"
              />
            )
          } else {
            body = (
              <Box flexDirection="column">
                <Text dimColor>
                  {diagram?.error ? `Mermaid failed: ${diagram.error}` : 'Rendering Mermaid diagram…'}
                </Text>
                <Code key={`code${item.start}`} language="mermaid" source={item.source} />
              </Box>
            )
          }
        }
        const source = linesOf(text ?? '', item.start, item.end)
        const change = showChanges ? changeOf(marks, item.start, item.end) : undefined
        return (
          <Box key={item.key} flexDirection="row" gap={1} hover={{ backgroundColor: 'userMessageBackground' }}>
            <Box
              key={`bar${item.start}`}
              width={1}
              flexShrink={0}
              backgroundColor={change === 'added' ? 'diffAdded' : change === 'changed' ? 'warning' : undefined}
            />
            <Box flexGrow={1} flexShrink={1} flexDirection="column">
              {body}
            </Box>
            <Box width={3} flexShrink={0}>
              <Box position="absolute" top={0} left={0} display="none" hover={{ display: 'flex' }} flexDirection="column">
                <Button
                  key={`edit-${item.start}`}
                  label="Edit this block"
                  plain
                  dimColor
                  onPress={async () => {
                    await setTyped($, id, { comment: undefined, block: undefined })
                    await patch($, id, () => ({
                      pending: null,
                      block: { start: item.start, end: item.end, original: source },
                    }))
                    focusSoon($, id, `block${item.start}`)
                  }}
                >
                  ✎
                </Button>
                <Button
                  key={`note-${item.start}`}
                  label="Comment on this block"
                  plain
                  dimColor
                  onPress={async () => {
                    const selected = (await $.ui.selection())?.text ?? ''
                    const at = selected.trim() === '' ? undefined : anchorFor(text ?? '', selected)
                    if (at !== undefined && at > item.start && at <= item.end + 1) {
                      await openComment($, id, quoteOf(selected), at)
                    } else {
                      const whole =
                        item.kind === 'md' ? item.text : item.kind === 'admonition' ? item.body || item.title : 'diagram'
                      await openComment($, id, quoteOf(whole), item.end)
                    }
                  }}
                >
                  💬
                </Button>
              </Box>
            </Box>
          </Box>
        )
      }
      const comment = item.comment
      return (
        <Box key={item.key} flexDirection="row" gap={1} borderStyle="round" borderColor="warning" paddingX={1}>
          <Box flexGrow={1} flexDirection="column">
            {comment.quote !== undefined && <Text dimColor>“{comment.quote}”</Text>}
            <Text>💬 {comment.note}</Text>
          </Box>
          <Button
            key={`resolve${comment.line}`}
            dimColor
            onPress={async () => {
              const fresh = await load($, file)
              if (fresh === undefined) return
              await save($, file, removeComment(fresh, comment))
            }}
          >
            Resolve
          </Button>
        </Box>
      )
    }
  })
}
