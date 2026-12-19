import { createContext, useContext } from 'react'
import type { Property, Row } from '../lib/api'
import type { Ctx } from './values'

export interface RowPatch {
  title?: string
  properties?: Record<string, unknown>
}

export interface DbActions {
  ctx: Ctx
  canEdit: boolean
  updateRow: (row: Row, patch: RowPatch) => void
  addOption: (prop: Property, name: string) => Promise<string | null>
  openRow: (id: string) => void
}

export const DbContext = createContext<DbActions | null>(null)

export function useDb(): DbActions {
  const v = useContext(DbContext)
  if (!v) throw new Error('useDb 必须在数据库视图内使用')
  return v
}
