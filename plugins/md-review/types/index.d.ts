export type Mode = 'rendered' | 'raw'

export type Draft = { text: string; baseMtime: number }

export type Pending = { quote: string; at: number; text: string }

export type BlockEdit = { start: number; end: number; original: string; text: string }

export type Diagram = { png?: string; width?: number; height?: number; error?: string }

export type View = {
  path: string
  mode: Mode
  draft: Draft | null
  pending: Pending | null
  block: BlockEdit | null
  notice: string
  hideChanges?: boolean
}

export type FileChanges = {
  base: string
  added: number[]
  changed: number[]
  removed: { after: number; text: string }[]
  stamp: number
  error?: string
}

declare module 'claude-code' {
  interface PluginState {
    'md-review': {
      view: StateFamily<View>
      active: string
      diagrams: Record<string, Diagram>
      changes: Record<string, FileChanges>
      mtime: number
    }
  }
}
