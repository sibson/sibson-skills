import { atom, read, update } from 'claude-code'
import type { EngineInterface as Engine, Register } from 'claude-code'

import type { BlockEdit, Diagram, Draft, Mode, Pending } from '../types'
import {
  anchorFor,
  blocks,
  comments,
  insertComment,
  linesOf,
  quoteOf,
  removeComment,
  replaceLines,
} from './doc'

const PANE = 'md-review'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'

const path = atom({ plugin: 'md-review', key: 'path' } as const, '')
const mode = atom({ plugin: 'md-review', key: 'mode' } as const, 'rendered' as Mode)
const draft = atom({ plugin: 'md-review', key: 'draft' } as const, null as Draft | null)
const pending = atom({ plugin: 'md-review', key: 'pending' } as const, null as Pending | null)
const diagrams = atom(
  { plugin: 'md-review', key: 'diagrams' } as const,
  {} as Record<string, Diagram>,
)
const mtime = atom({ plugin: 'md-review', key: 'mtime' } as const, 0)
const notice = atom({ plugin: 'md-review', key: 'notice' } as const, '')

const block = atom({ plugin: 'md-review', key: 'block' } as const, null as BlockEdit | null)

const rendering = new Set<string>()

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

const say = ($: Engine, text: string) => update($, notice, () => text)

const saveDraft = async ($: Engine, file: string) => {
  const current = await read($, draft)
  if (current === null) return
  const onDisk = await statMtime($, file)
  if (onDisk > current.baseMtime) {
    await say($, 'The file changed on disk since you started editing. Save again to overwrite, or Revert.')
    await update($, draft, () => ({ ...current, baseMtime: onDisk }))
    return
  }
  await save($, file, current.text)
  await update($, draft, () => null)
  await say($, '')
}

const saveBlock = async ($: Engine, file: string, edit: BlockEdit) => {
  const fresh = await load($, file)
  if (fresh === undefined) return
  if (linesOf(fresh, edit.start, edit.end) !== edit.original) {
    await say($, 'That block changed on disk while you edited it. Copy your text, then Cancel and edit again.')
    return
  }
  await save($, file, replaceLines(fresh, edit.start, edit.end, edit.text))
  await update($, block, () => null)
  await say($, '')
}

const openFile = async ($: Engine, file: string) => {
  const trimmed = file.trim()
  await update($, path, () => trimmed)
  await update($, draft, () => null)
  await update($, pending, () => null)
  await update($, block, () => null)
  await say($, '')
  await update($, mtime, () => Date.now())
  await $.ui.open({ id: PANE, title: trimmed.split('/').pop() || 'Markdown' })
}

const startComment = async ($: Engine, selection: string | undefined) => {
  const file = await read($, path)
  const text = file === '' ? undefined : await load($, file)
  if (text === undefined) return
  if (selection === undefined || selection.trim() === '') {
    await say($, 'Highlight the text you want to comment on, then press Enter.')
    return
  }
  const at = anchorFor(text, selection)
  if (at === undefined) {
    await say($, 'Could not find the highlighted text in the file. Try a shorter highlight within one paragraph.')
    return
  }
  await openComment($, quoteOf(selection), at)
}

const openComment = async ($: Engine, quote: string, at: number) => {
  await say($, '')
  await update($, block, () => null)
  await update($, mode, () => 'rendered')
  await update($, pending, () => ({ quote, at }))
  await focusOnce($, 'comment-text')
}

const focusOnce = async ($: Engine, key: string) => {
  try {
    await $.ui.focus({ requestId: PANE, key })
  } catch {
    return
  }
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
    const ran = await $.process.run(
      [
        '/bin/zsh',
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
    await $.command.register({
      name: 'md-review',
      description: 'Open a Markdown file in the review pane: /md-review <path>',
    })
    await $.tool.register({
      name: 'open',
      description:
        'Open a Markdown file in the md-review side pane, where the person reads it rendered, ' +
        'edits it and leaves review comments. Use when the person asks to open, show or review ' +
        'a .md file in the pane. Comments land in the file as <!-- review: “quote” note --> lines.',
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
      const file = await read($, path)
      if (file === '') return
      const seen = await read($, mtime)
      const now = await statMtime($, file)
      if (now > seen) await update($, mtime, () => now)
    })
    return next(e)
  })

  on('command.run', { command: 'md-review' }, async ($, e) => {
    const file = e.args.trim() || (await read($, path))
    if (file === '') {
      await $.ui.open({ id: PANE, title: 'Markdown' })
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
    return { result: `Opened ${file} in the md-review pane.` }
  })

  on('ui.key', { component: 'Pane', requestId: PANE }, async ($, e, next) => {
    if (e.key !== 'return' || e.shift || e.ctrl || e.meta) return next(e)
    if ((await read($, mode)) !== 'rendered') return next(e)
    if ((await read($, pending)) !== null || (await read($, block)) !== null) return next(e)
    const selected = (await $.ui.selection())?.text
    if (selected === undefined || selected.trim() === '') return next(e)
    await startComment($, selected)
    return {}
  })

  on('ui.render', { component: 'ContextMenu' }, async ($, e, next) => {
    const selected = e.props.selection?.text
    if (selected === undefined || selected.trim() === '' || (await read($, path)) === '') {
      return next(e)
    }
    const { Button } = $.ui.resolve(e)
    return (
      <Button key="md-review-comment" onPress={() => startComment($, selected)}>
        Comment on this in md-review
      </Button>
    )
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const table = $.ui.resolve(e)
    const { Box, Text, Button, Input, Markdown, Code } = table
    const Image = 'Image' in table ? table.Image : undefined
    const file = await read($, path)
    const view = await read($, mode)
    const editing = await read($, draft)
    const asking = await read($, pending)
    const rendered = await read($, diagrams)
    const message = await read($, notice)
    const edit = await read($, block)
    await read($, mtime)

    const pathRow = (
      <Input
        key="path"
        placeholder="Path to a .md file, relative or absolute"
        value={file}
        submitLabel="open"
        onSubmit={value => openFile($, value)}
      />
    )

    if (file === '') {
      return (
        <Box flexDirection="column" gap={1}>
          {pathRow}
          <Text dimColor>Open a .md file to read, edit and comment on it.</Text>
        </Box>
      )
    }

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
    const dirty = editing !== null && editing.text !== text
    const toolbar = (
      <Box flexDirection="row" gap={1} flexWrap="wrap">
        <Button
          key="rendered"
          variant={view === 'rendered' ? 'primary' : undefined}
          onPress={() => update($, mode, () => 'rendered')}
        >
          Rendered
        </Button>
        <Button
          key="raw"
          variant={view === 'raw' ? 'primary' : undefined}
          onPress={() => update($, mode, () => 'raw')}
        >
          Raw
        </Button>
        {view === 'raw' && (
          <Button key="save" variant={dirty ? 'primary' : undefined} onPress={() => saveDraft($, file)}>
            {dirty ? 'Save' : 'Saved'}
          </Button>
        )}
        {view === 'raw' && dirty && (
          <Button
            key="revert"
            dimColor
            onPress={async () => {
              await update($, draft, () => null)
              await say($, '')
            }}
          >
            Revert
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
            key="raw-text"
            rows={rows}
            value={editing?.text ?? text}
            submitLabel=""
            onInput={async next => {
              const base = editing?.baseMtime ?? (await statMtime($, file))
              await update($, draft, () => ({ text: next, baseMtime: base }))
            }}
            onSubmit={async next => {
              const base = editing?.baseMtime ?? (await statMtime($, file))
              await update($, draft, () => ({ text: next, baseMtime: base }))
              await saveDraft($, file)
            }}
          />
        </Box>
      )
    }

    const items = blocks(text)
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
          key="comment-text"
          rows={3}
          placeholder="Your comment, then Enter"
          submitLabel="add"
          onSubmit={async note => {
            await update($, pending, () => null)
            if (note.trim() === '') return
            const fresh = await load($, file)
            if (fresh === undefined) return
            const at = anchorFor(fresh, asking.quote) ?? asking.at
            await save($, file, insertComment(fresh, at, note, asking.quote))
          }}
        />
        <Box flexDirection="row" justifyContent="flex-end">
          <Button key="cancel-comment" dimColor onPress={() => update($, pending, () => null)}>
            Cancel
          </Button>
        </Box>
      </Box>
    )

    return (
      <Box flexDirection="column" gap={1}>
        {pathRow}
        {toolbar}
        {status}
        {editing !== null && editing.text !== text && (
          <Text color="warning">Unsaved raw edits: switch to Raw to save or revert them.</Text>
        )}
        {placeAfter < 0 && commentBox}
        {items.flatMap((item, i) => {
          const drawn = drawItem(item, i)
          return i === placeAfter && commentBox ? [drawn, commentBox] : [drawn]
        })}
      </Box>
    )

    function drawItem(item: (typeof items)[number], i: number) {
          if (item.kind === 'md' || item.kind === 'mermaid') {
            if (edit !== null && edit.start === item.start) {
              return (
                <Box key={`edit${item.start}`} flexDirection="column" gap={1}>
                  <Input
                    key={`block${item.start}`}
                    rows={Math.max(2, edit.original.split('\n').length + 1)}
                    value={edit.text}
                    submitLabel=""
                    onInput={next => update($, block, one => (one ? { ...one, text: next } : one))}
                    onSubmit={async next => saveBlock($, file, { ...edit, text: next })}
                  />
                  <Box flexDirection="row" gap={1} justifyContent="flex-end">
                    <Button key={`cancel${item.start}`} dimColor onPress={() => update($, block, () => null)}>
                      Cancel
                    </Button>
                    <Button
                      key={`save${item.start}`}
                      variant="primary"
                      onPress={async () => {
                        const current = await read($, block)
                        if (current) await saveBlock($, file, current)
                      }}
                    >
                      Save
                    </Button>
                  </Box>
                </Box>
              )
            }
            let body
            if (item.kind === 'md') {
              body = <Markdown key={`md-body${item.start}`} text={item.text} />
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
            return (
              <Box
                key={item.key}
                flexDirection="row"
                gap={1}
                hover={{ backgroundColor: 'userMessageBackground' }}
              >
                <Box flexGrow={1} flexShrink={1} flexDirection="column">
                  {body}
                </Box>
                <Box width={3} flexShrink={0}>
                  <Box
                    position="absolute"
                    top={0}
                    left={0}
                    display="none"
                    hover={{ display: 'flex' }}
                    flexDirection="column"
                  >
                    <Button
                      key={`edit-${item.start}`}
                      label="Edit this block"
                      plain
                      dimColor
                      onPress={async () => {
                        await update($, pending, () => null)
                        await update($, block, () => ({
                          start: item.start,
                          end: item.end,
                          original: source,
                          text: source,
                        }))
                        await focusOnce($, `block${item.start}`)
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
                          await openComment($, quoteOf(selected), at)
                        } else {
                          await openComment($, quoteOf(item.kind === 'md' ? item.text : 'diagram'), item.end)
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
            <Box
              key={item.key}
              flexDirection="row"
              gap={1}
              borderStyle="round"
              borderColor="warning"
              paddingX={1}
            >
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
