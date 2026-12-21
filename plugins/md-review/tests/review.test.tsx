import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

import {
  anchorFor,
  blocks,
  comments,
  insertComment,
  paneIdFor,
  quoteOf,
  removeComment,
  replaceLines,
} from '../hooks/doc'

const PATH = '/repo/.claude/worktrees/x/docs/config.md'
const OTHER = '/repo/.claude/worktrees/x/docs/tasks.md'
const DOC = [
  '# Config',
  '',
  'Intro text with a **bold** word',
  'that wraps onto a second line.',
  '',
  '## Redis',
  '',
  '- Use a [URL](https://example.com) for the broker.',
  '<!-- review: “Use a URL” say which scheme -->',
  '',
  '```mermaid',
  'flowchart LR',
  '  A --> B',
  '```',
  '',
  '```',
  '<!-- review: not a marker -->',
  '```',
  '',
].join('\n')
const TASKS = '# Tasks\n\nDefine a task.\n'

const paneFor = (file: string) =>
  ({
    plugin: 'md-review',
    component: 'Pane',
    requestId: paneIdFor(file),
    surface: 'desktop',
    props: {
      title: file.split('/').pop() ?? '',
      isFocused: false,
      bodyColumns: 60,
      placement: 'dock',
      scroll: { offset: 0, bodyRows: 40 },
      view: {},
    },
  }) as const

const fakeDisk = (on: Parameters<TestBody>[1], files: Record<string, string>) => {
  const disk = { ...files }
  const opened: string[] = []
  on('command.register', () => ({ value: { command: 'md-review' } }))
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('ui.close', () => ({ value: undefined }))
  on('ui.panes', () => ({ value: [] }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.read', (_, e) => {
    const text = disk[e.path]
    if (text === undefined) throw new Error(`ENOENT ${e.path}`)
    return { value: text }
  })
  on('fs.exists', () => ({ value: false }))
  on('tool.register', () => ({ value: { tool: 'mcp__md-review__open' } }))
  on('fs.stat', (_, e) => ({
    value: { kind: 'file', size: (disk[e.path] ?? '').length, mtimeMs: 1, isLink: false },
  }))
  on('fs.write', (_, e) => {
    disk[e.path] = e.text
    return { value: undefined }
  })
  return { disk, opened }
}

const openTab = async ($: Parameters<TestBody>[0], file: string) => {
  await $.tool.call({ tool: 'mcp__md-review__open', path: file })
  return $.ui.mount(paneFor(file))
}

test('blocks split out markers and mermaid fences, not markers inside code', async () => {
  const kinds = blocks(DOC).map(block => block.kind)
  expect(kinds).toEqual(['md', 'md', 'md', 'md', 'comment', 'mermaid', 'md'])
  const intro = blocks(DOC)[1]
  expect(intro?.kind === 'md' && [intro.start, intro.end]).toEqual([2, 4])
  expect(blocks('- a\n\n    more of a\n\nnext').map(b => b.kind === 'md' && b.text)).toEqual([
    '- a\n\n    more of a',
    'next',
  ])
  expect(
    blocks('Rules:\n- one\n  wraps\n  - nested\n- two\n1. three').map(b => b.kind === 'md' && b.text),
  ).toEqual(['Rules:', '- one\n  wraps\n  - nested', '- two', '1. three'])
  expect(anchorFor('- one\n  wraps\n  - nested\n- two', 'one wraps')).toBe(3)
  expect(replaceLines('- a\n- b\n- c', 1, 2, '')).toBe('- a\n- c')
  expect(replaceLines('# T\n\npara\n\n## U', 2, 3, '  \n')).toBe('# T\n\n## U')
  expect(comments(DOC)).toEqual([
    { line: 8, raw: '“Use a URL” say which scheme', quote: 'Use a URL', note: 'say which scheme' },
  ])
})

test('a highlight anchors after its paragraph, through markdown syntax', async () => {
  expect(anchorFor(DOC, 'bold word that wraps')).toBe(4)
  expect(anchorFor(DOC, 'Intro text with a bold word\nthat wraps onto')).toBe(4)
  expect(anchorFor(DOC, 'Use a URL for the broker')).toBe(9)
  expect(anchorFor(DOC, 'Redis')).toBe(6)
  expect(anchorFor(DOC, 'nowhere in the file')).toBeUndefined()
})

test('a comment inserts with its quote and resolves away', async () => {
  const added = insertComment(DOC, 4, 'too --> vague', 'bold word')
  expect(added.split('\n')[4]).toBe('<!-- review: “bold word” too --&gt; vague -->')
  const made = comments(added).find(one => one.quote === 'bold word')!
  expect(removeComment(added, made)).toBe(DOC)
  expect(quoteOf('a  b\nc')).toBe('a b c')
})

test('the pane comments on a highlight and writes the marker under its paragraph', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: 'wraps onto a second' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  expect((await ui.find({ type: 'Text', text: /say which scheme/ }))?.text).toContain('say which scheme')

  await ui.press({ key: 'note-2' })
  await ui.input({ key: 'comment-text', text: 'expand the intro' })
  expect(disk[PATH]?.split('\n')[4]).toBe('<!-- review: “wraps onto a second” expand the intro -->')

  await ui.press({ key: 'resolve9' })
  expect(disk[PATH]).not.toContain('say which scheme')
  await ui.unmount()
})

test('the comment box adds from the button beside Cancel', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: 'wraps onto a second' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'note-2' })
  await ui.input({ key: 'comment-text', text: 'two\nlines', kind: 'change' })
  expect(disk[PATH]).toBe(DOC)
  await ui.press({ key: 'add-comment' })
  expect(disk[PATH]?.split('\n')[4]).toBe('<!-- review: “wraps onto a second” two lines -->')
  await ui.unmount()
})

test('a block comment with no highlight in it quotes the block and lands after it', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: 'text from the chat' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'note-2' })
  expect(disk[PATH]).toBe(DOC)
  await ui.input({ key: 'comment-text', text: 'tighten' })
  expect(disk[PATH]?.split('\n')[4]).toContain(
    '“Intro text with a **bold** word that wraps onto a second line.” tighten',
  )
  await ui.unmount()
})

test('raw view saves from the toolbar', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'raw' })
  await ui.input({ key: 'raw-text', text: '# New\n', kind: 'change' })
  await ui.press({ key: 'save' })
  expect(disk[PATH]).toBe('# New\n')
  await ui.unmount()
})

test('a block edits in place and saves only its own lines', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'edit-2' })
  await ui.input({ key: 'block2', text: 'A shorter intro.' })
  expect(disk[PATH]?.split('\n').slice(0, 5)).toEqual(['# Config', '', 'A shorter intro.', '', '## Redis'])
  await ui.unmount()
})

test('a highlight opens the comment box under that passage', async ($, on) => {
  fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: 'wraps onto a second' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'note-2' })

  const order = (await ui.findAll({ type: 'Box' })).map(box => box.key).filter(Boolean)
  expect(order.indexOf('pending')).toBe(order.indexOf('md2') + 1)
  await ui.unmount()
})

test('each opened file gets its own tab and keeps its own state', async ($, on) => {
  const { opened } = fakeDisk(on, { [PATH]: DOC, [OTHER]: TASKS })

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ran = await $.tool.call({ tool: 'mcp__md-review__open', path: PATH })
  expect(JSON.stringify(ran)).toContain(PATH)
  const config = await $.ui.mount(paneFor(PATH))
  await config.press({ key: 'raw' })

  const tasks = await openTab($, OTHER)
  expect(new Set(opened).size).toBe(2)
  expect((await tasks.find({ type: 'Markdown', text: /Define a task/ }))?.text).toContain('Define a task')
  expect(await config.find({ type: 'Input', key: 'raw-text' })).toBeDefined()
  expect(await tasks.find({ type: 'Input', key: 'raw-text' })).toBeUndefined()

  await $.tool.call({ tool: 'mcp__md-review__open', path: PATH })
  expect(await config.find({ type: 'Input', key: 'raw-text' })).toBeDefined()
  await config.unmount()
  await tasks.unmount()
})
