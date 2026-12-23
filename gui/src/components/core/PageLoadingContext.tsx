import { createContext, useContext, useLayoutEffect } from 'react'

export const PageLoadingContext = createContext<(() => () => void) | null>(null)

/** Report outstanding work independently of whether its loading indicator is visible. */
export function usePageLoading(active: boolean) {
  const register = useContext(PageLoadingContext)
  useLayoutEffect(() => {
    if (active && register) return register()
  }, [active, register])
}
