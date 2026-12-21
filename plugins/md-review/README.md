# md-review

A side pane in Claude Code for reading, editing and commenting on Markdown files, one tab per file.

## Install

    claude plugin marketplace add sibson/sibson-skills
    claude plugin install md-review@sibson-skills --scope user

## Use

- Ask Claude to open a file in the pane (it has an `open` tool), or type `/md-review <path>`. Paths are relative to the session's folder or absolute; `.claude/worktrees/...` works. You can also type a path in the pane's path field. Each file opens in its own tab, which keeps its own view, edits and comment box; opening a file that is already open switches to its tab.
- **Rendered** draws the file, one block per paragraph or top-level bullet. Mermaid fences are drawn as diagrams, and MkDocs admonitions (`!!! note "Title"`, `??? note`) as boxes. A collapsible box is always drawn open, so nothing is hidden from review. An admonition indented inside a list item still shows as source.
- Hover a block for its gutter: **✎** edits that block's source in place, **💬** comments on it.
- To comment on a passage, **highlight it in the pane and press Enter** (or right-click the highlight and choose *Comment on this in md-review*). The comment box opens under that passage; type the note and press Enter (Shift+Enter for a new line), or press **Add** beside **Cancel**.
- **Raw** is an editor for the whole file. Enter or the toolbar's **Save** writes it to disk. If the file changed on disk after you started editing, the pane warns you first, and a second Save overwrites it.
- **Changes N** marks what the branch changed in the file, against where it left the default branch (`origin/HEAD`, else `main`), uncommitted edits included. A green bar beside a block means added, amber means changed, and a dim *Removed:* line shows deleted text where it was. A file not yet in git counts as all added. Press it to hide or show the marks; the count is changed blocks. It refreshes within 2 s of the file changing; after a commit, press **Reload**.
- **Send N to Claude** asks Claude to make each change a comment asks for and then delete that comment's marker.
- The pane checks the file every 2 s, so Claude's edits show up without a reload.

## Where comments live

Each comment is an inline HTML comment on its own line, right after the paragraph, list or code block the highlight was in. It quotes the highlighted text:

```markdown
<!-- review: “Use a URL” say which scheme -->
```

Claude sees comments whenever it reads the file, with no tool or sidecar needed. They stay next to their text when the file is edited, and they show up in `git diff`. GitHub and most renderers hide them. **Resolve** removes a comment. The catch: comments sit in the file itself, so resolve them or ask Claude to address them before you commit.

To find where to put a comment, the pane matches the highlighted text against the source with link, emphasis, list and heading syntax stripped and wrapped lines joined back together. If the highlight isn't in the file, the pane says so and writes nothing.

## Mermaid

Diagrams are rendered by `npx @mermaid-js/mermaid-cli@11` to a PNG in `~/.cache/md-review/<hash>.png`, using the installed Google Chrome, so there's no Chromium download. npm fetches the package on first use, and each new diagram takes a few seconds. The pane draws the PNG with `Image` at a fixed size in cells.

They are PNGs drawn with `Image`, not `Svg`, because in the desktop pane an `Svg` pulled the scroll position back to the diagram on every redraw. The pane redraws on every scroll step, so scrolling past a diagram kept bouncing back to it. If rendering fails, the pane shows the error and the source.
