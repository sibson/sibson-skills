import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

import {
  anchorFor,
  blocks,
  changeOf,
  comments,
  insertComment,
  linkDefinitions,
  paneIdFor,
  parseDiff,
  quoteOf,
  removeComment,
  replaceLines,
  withDefinitions,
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

const fakeDisk = (on: Parameters<TestBody>[1], files: Record<string, string>, git?: string) => {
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
  on('process.run', () => ({
    value: {
      exitCode: git === undefined ? 1 : 0,
      stdout: git ?? '',
      stderr: git === undefined ? 'not a git repository' : '',
      isStdoutTruncated: false,
      isStderrTruncated: false,
    },
  }))
  return { disk, opened }
}

const DIFF = [
  'diff --git c/docs/config.md w/docs/config.md',
  'index 1111111..2222222 100644',
  '--- c/docs/config.md',
  '+++ w/docs/config.md',
  '@@ -3 +3,2 @@',
  '-Intro text.',
  '+Intro text with a **bold** word',
  '+that wraps onto a second line.',
  '@@ -7,0 +8 @@',
  '+- Use a [URL](https://example.com) for the broker.',
  '@@ -12,2 +13,0 @@',
  '-A paragraph that went away',
  '-over two lines.',
].join('\n')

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
  expect(comments('````md\n```\n<!-- review: an example -->\n```\n````\n<!-- review: real -->').map(c => c.note)).toEqual(['real'])
})

test('an admonition is one block with its body dedented', async () => {
  const doc = [
    'Before.',
    '!!! warning "Deprecated since 2.4.2"',
    '    First.',
    '',
    '    - a',
    '    - b',
    'After.',
    '',
    '???+ note inline',
    '',
    '    Folded.',
    '',
    '!!! tip ""',
    '    Untitled.',
    '',
    '!!! note "New in 2.4.3"',
    '',
    '## Next',
    '',
    '```',
    '!!! note',
    '```',
  ].join('\n')
  const found = blocks(doc)
  expect(found.map(b => b.kind)).toEqual([
    'md',
    'admonition',
    'md',
    'admonition',
    'admonition',
    'admonition',
    'md',
    'md',
  ])
  const boxes = found.flatMap(b =>
    b.kind === 'admonition' ? [[b.start, b.end, b.type, b.title, b.collapsible, b.body]] : [],
  )
  expect(boxes).toEqual([
    [1, 6, 'warning', 'Deprecated since 2.4.2', false, 'First.\n\n- a\n- b'],
    [8, 11, 'note', 'Note', true, 'Folded.'],
    [12, 14, 'tip', '', false, 'Untitled.'],
    [15, 16, 'note', 'New in 2.4.3', false, ''],
  ])
})

test('an admonition carries on after a comment or diagram inside it', async () => {
  const doc = [
    '!!! warning',
    '    First.',
    '<!-- review: why? -->',
    '',
    '    Second.',
    '',
    '    ```mermaid',
    '    flowchart LR',
    '    ```',
    '',
    '    Third.',
    '',
    'Outside.',
  ].join('\n')
  const found = blocks(doc)
  expect(found.map(b => b.kind)).toEqual([
    'admonition',
    'comment',
    'admonition',
    'mermaid',
    'admonition',
    'md',
  ])
  const boxes = found.flatMap(b => (b.kind === 'admonition' ? [[b.type, b.title, b.body]] : []))
  expect(boxes).toEqual([
    ['warning', 'Warning', 'First.'],
    ['warning', '', 'Second.'],
    ['warning', '', 'Third.'],
  ])
})

test('the pane draws admonitions, nested ones too, with their bodies as Markdown', async ($, on) => {
  const doc = [
    '!!! warning "Careful"',
    '    See [docs][].',
    '',
    '    !!! note',
    '        Inner.',
    '',
    '[docs]: https://example.com',
  ].join('\n')
  const { disk } = fakeDisk(on, { [PATH]: doc })

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  expect((await ui.find({ type: 'Box', key: 'box0' }))?.props.borderColor).toBe('warning')
  expect(await ui.find({ type: 'Text', text: 'Careful' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Note' })).toBeDefined()
  expect((await ui.find({ type: 'Markdown', key: 'md-body0.0' }))?.props.text).toBe(
    'See [docs][].\n\n[docs]: https://example.com',
  )
  expect((await ui.find({ type: 'Markdown', key: 'md-body0.2.0' }))?.props.text).toBe('Inner.')

  await ui.press({ key: 'edit-0' })
  await ui.input({ key: 'block0', text: '!!! note\n    Changed.' })
  expect(disk[PATH]).toBe('!!! note\n    Changed.\n\n[docs]: https://example.com')
  await ui.unmount()
})

test('a diff becomes added, changed and removed lines', async () => {
  const changes = parseDiff(DIFF, 'origin/main')
  expect(changes).toEqual({
    base: 'origin/main',
    added: [7],
    changed: [2, 3],
    removed: [{ after: 12, text: 'A paragraph that went away\nover two lines.' }],
  })
  expect(changeOf(changes, 2, 4)).toBe('changed')
  expect(changeOf(changes, 7, 8)).toBe('added')
  expect(changeOf(changes, 0, 1)).toBeUndefined()
  expect(parseDiff('@@ -3,2 +2,0 @@\n----\n-text', 'main').removed).toEqual([{ after: 1, text: '---\ntext' }])
})

test('the pane marks blocks changed on the branch and can hide the marks', async ($, on) => {
  fakeDisk(on, { [PATH]: DOC }, `BASE origin/main\n${DIFF}\n`)

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  expect((await ui.find({ type: 'Button', key: 'changes' }))?.text).toContain('Changes 2')
  expect((await ui.find({ type: 'Box', key: 'bar2' }))?.props.backgroundColor).toBe('warning')
  expect((await ui.find({ type: 'Box', key: 'bar7' }))?.props.backgroundColor).toBe('diffAdded')
  expect((await ui.find({ type: 'Box', key: 'bar0' }))?.props.backgroundColor).toBeUndefined()
  expect((await ui.find({ type: 'Text', text: /Removed: A paragraph/ }))?.text).toContain('over two lines.')

  await ui.press({ key: 'changes' })
  expect((await ui.find({ type: 'Box', key: 'bar2' }))?.props.backgroundColor).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /Removed:/ })).toBeUndefined()
  await ui.unmount()
})

test('a highlight anchors after its paragraph, through markdown syntax', async () => {
  expect(anchorFor(DOC, 'bold word that wraps')).toBe(4)
  expect(anchorFor(DOC, 'Intro text with a bold word\nthat wraps onto')).toBe(4)
  expect(anchorFor(DOC, 'Use a URL for the broker')).toBe(9)
  expect(anchorFor(DOC, 'Redis')).toBe(6)
  expect(anchorFor(DOC, 'nowhere in the file')).toBeUndefined()
})

test('a block carries the link definitions it uses from elsewhere in the file', async () => {
  const doc = [
    'See [issue',
    '#230][Issue-230] and [docs][].',
    '',
    'No links here.',
    '',
    '```',
    '[docs]: https://example.com/in-code',
    '```',
    '',
    '[issue-230]: https://example.com/230',
    '[docs]: https://example.com/docs "Docs"',
    '[^1]: a footnote',
  ].join('\n')
  const definitions = linkDefinitions(doc)
  const [linked = '', plain = '', , own = ''] = blocks(doc).map(b => (b.kind === 'md' ? b.text : ''))
  expect(withDefinitions(linked, definitions)).toBe(
    `${linked}\n\n[issue-230]: https://example.com/230\n[docs]: https://example.com/docs "Docs"`,
  )
  expect(withDefinitions(plain, definitions)).toBe(plain)
  expect(withDefinitions(own, definitions)).toBe(own)
})

test('the pane draws a block with the definitions its links need', async ($, on) => {
  fakeDisk(on, { [PATH]: 'See [issue #230][issue-230].\n\n[issue-230]: https://example.com/230\n' })

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  expect((await ui.find({ type: 'Markdown', key: 'md-body0' }))?.props.text).toBe(
    'See [issue #230][issue-230].\n\n[issue-230]: https://example.com/230',
  )
  await ui.unmount()
})

test('a highlight anchors through reference links', async () => {
  const doc = 'See [issue\n#230][issue-230] and [docs][] or [guide].\n\nNext.\n'
  expect(anchorFor(doc, 'See issue #230 and docs or guide.')).toBe(2)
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
  await ui.input({ key: 'comment-text4', text: 'expand the intro' })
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
  await ui.input({ key: 'comment-text4', text: 'two\nlines', kind: 'change' })
  expect(disk[PATH]).toBe(DOC)
  await ui.press({ key: 'add-comment' })
  expect(disk[PATH]?.split('\n')[4]).toBe('<!-- review: “wraps onto a second” two lines -->')
  await ui.unmount()
})

test('typing never draws a new value into a field, and a later redraw keeps the text', async ($, on) => {
  fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: '' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  const drawn = async (key: string) => (await ui.find({ type: 'Input', key }))?.props.value

  await ui.press({ key: 'note-2' })
  await ui.input({ key: 'comment-text4', text: 'half a th', kind: 'change' })
  expect(await drawn('comment-text4')).toBe('')
  await ui.redraw()
  expect(await drawn('comment-text4')).toBe('half a th')

  await ui.press({ key: 'edit-2' })
  const source = await drawn('block2')
  await ui.input({ key: 'block2', text: 'Shorter', kind: 'change' })
  expect(await drawn('block2')).toBe(source)
  await ui.redraw()
  expect(await drawn('block2')).toBe('Shorter')

  await ui.press({ key: 'raw' })
  await ui.input({ key: 'raw-text', text: '# New', kind: 'change' })
  expect(await drawn('raw-text')).toBe(DOC)
  await ui.redraw()
  expect(await drawn('raw-text')).toBe('# New')
  await ui.unmount()
})

test('a comment opened elsewhere and a reverted draft start from a fresh field', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: '' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'note-2' })
  await ui.input({ key: 'comment-text4', text: 'about the intro', kind: 'change' })
  await ui.press({ key: 'note-0' })
  expect(await ui.find({ type: 'Input', key: 'comment-text4' })).toBeUndefined()
  expect((await ui.find({ type: 'Input', key: 'comment-text1' }))?.props.value).toBe('')

  await ui.press({ key: 'raw' })
  await ui.input({ key: 'raw-text', text: '# New', kind: 'change' })
  await ui.press({ key: 'revert' })
  expect(await ui.find({ type: 'Input', key: 'raw-text' })).toBeUndefined()
  expect((await ui.find({ type: 'Input', key: 'raw-text1' }))?.props.value).toBe(DOC)
  expect(disk[PATH]).toBe(DOC)
  await ui.unmount()
})

test('a block comment with no highlight in it quotes the block and lands after it', async ($, on) => {
  const { disk } = fakeDisk(on, { [PATH]: DOC })
  on('ui.selection', () => ({ value: { text: 'text from the chat' } }))

  await $.session.start({ cwd: '/repo', surface: 'desktop', isInteractive: true })
  const ui = await openTab($, PATH)
  await ui.press({ key: 'note-2' })
  expect(disk[PATH]).toBe(DOC)
  await ui.input({ key: 'comment-text4', text: 'tighten' })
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

  const order = (await ui.findAll({ type: 'Box' }))
    .map(box => box.key ?? '')
    .filter(key => /^(md\d+|pending)$/.test(key))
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
