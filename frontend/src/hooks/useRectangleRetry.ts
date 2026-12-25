import { useSyncExternalStore } from 'react'
import { subscribe, nextRetry } from '../services/api/rectangleBudget'

export function useRectangleRetry() {
  return useSyncExternalStore(subscribe, nextRetry, nextRetry)
}
