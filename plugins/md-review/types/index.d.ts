export type Mode = 'rendered' | 'raw'

export type Draft = { text: string; baseMtime: number }

export type Pending = { quote: string; at: number }

export type BlockEdit = { start: number; end: number; original: string }

export type Typed = { comment?: string; block?: string; raw?: Draft }

export type Diagram = { png?: string; width?: number; height?: number; error?: string }

export type View = {
  path: string
  mode: Mode
  pending: Pending | null
  block: BlockEdit | null
  notice: string
  hideChanges?: boolean
  reverts?: number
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
      typed: Record<string, Typed>
      active: string
      diagrams: Record<string, Diagram>
      changes: Record<string, FileChanges>
      mtime: number
    }
  }
}
