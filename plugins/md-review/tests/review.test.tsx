import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

import { anchorFor, blocks, comments, insertComment, quoteOf, removeComment, replaceLines } from '../hooks/doc'

const PATH = '/repo/.claude/worktrees/x/docs/config.md'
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

const PANE = {
  plugin: 'md-review',
  component: 'Pane',
  requestId: 'md-review',
  props: {
    title: 'config.md',
    isFocused: false,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

const fakeDisk = (on: Parameters<TestBody>[1], start: string) => {
  const disk = { text: start }
  on('command.register', () => ({ value: { command: 'md-review' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.read', () => ({ value: disk.text }))
  on('fs.exists', () => ({ value: false }))
  on('tool.register', () => ({ value: { tool: 'mcp__md-review__open' } }))
  on('fs.stat', () => ({
    value: { kind: 'file', size: disk.text.length, mtimeMs: 1, isLink: false },
  }))
  on('fs.write', (_, e) => {
    disk.text = e.text
    return { value: undefined }
  })
  on('process.run', () => ({
    value: {
      exitCode: 0,
      stdout: '<svg xmlns="http://www.w3.org/2000/svg"><text>A</text></svg>',
      stderr: '',
      isStdoutTruncated: false,
      isStderrTruncated: false,
    },
  }))
  return disk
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
  const disk = fakeDisk(on, DOC)
  on('ui.selection', () => ({ value: { text: 'wraps onto a second' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'path', text: PATH })
  expect((await ui.find({ type: 'Text', text: /say which scheme/ }))?.text).toContain('say which scheme')

  await ui.press({ key: 'note-2' })
  await ui.input({ key: 'comment-text', text: 'expand the intro' })
  expect(disk.text.split('\n')[4]).toBe('<!-- review: “wraps onto a second” expand the intro -->')

  await ui.press({ key: 'resolve9' })
  expect(disk.text).not.toContain('say which scheme')
  await ui.unmount()
})

test('a block comment with no highlight in it quotes the block and lands after it', async ($, on) => {
  const disk = fakeDisk(on, DOC)
  on('ui.selection', () => ({ value: { text: 'text from the chat' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'path', text: PATH })
  await ui.press({ key: 'note-2' })
  expect(disk.text).toBe(DOC)
  await ui.input({ key: 'comment-text', text: 'tighten' })
  expect(disk.text.split('\n')[4]).toContain('“Intro text with a **bold** word that wraps onto a second line.” tighten')
  await ui.unmount()
})

test('raw view saves from the toolbar', async ($, on) => {
  const disk = fakeDisk(on, DOC)

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'path', text: PATH })
  await ui.press({ key: 'raw' })
  await ui.input({ key: 'raw-text', text: '# New\n', kind: 'change' })
  await ui.press({ key: 'save' })
  expect(disk.text).toBe('# New\n')
  await ui.unmount()
})

test('a block edits in place and saves only its own lines', async ($, on) => {
  const disk = fakeDisk(on, DOC)

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'path', text: PATH })
  await ui.press({ key: 'edit-2' })
  await ui.input({ key: 'block2', text: 'A shorter intro.' })
  expect(disk.text.split('\n').slice(0, 5)).toEqual(['# Config', '', 'A shorter intro.', '', '## Redis'])
  await ui.unmount()
})

test('a highlight opens the comment box under that passage', async ($, on) => {
  fakeDisk(on, DOC)
  on('ui.selection', () => ({ value: { text: 'wraps onto a second' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'path', text: PATH })
  await ui.press({ key: 'note-2' })

  const order = (await ui.findAll({ type: 'Box' })).map(box => box.key).filter(Boolean)
  expect(order.indexOf('pending')).toBe(order.indexOf('md2') + 1)
  await ui.unmount()
})

test('Claude opens a file in the pane with the open tool', async ($, on) => {
  fakeDisk(on, DOC)

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ran = await $.tool.call({ tool: 'mcp__md-review__open', path: PATH })
  expect(JSON.stringify(ran)).toContain(PATH)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /say which scheme/ }))?.text).toContain('say which scheme')
  await ui.unmount()
})
