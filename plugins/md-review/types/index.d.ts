export type Mode = 'rendered' | 'raw'

export type Draft = { text: string; baseMtime: number }

export type Pending = { quote: string; at: number }

export type BlockEdit = { start: number; end: number; original: string; text: string }

export type Diagram = { png?: string; width?: number; height?: number; error?: string }

declare module 'claude-code' {
  interface PluginState {
    'md-review': {
      path: string
      mode: Mode
      draft: Draft | null
      pending: Pending | null
      block: BlockEdit | null
      diagrams: Record<string, Diagram>
      mtime: number
      notice: string
    }
  }
}
