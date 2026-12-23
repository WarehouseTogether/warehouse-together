import React, { createContext, useContext, useEffect, useState } from 'react'

const PageGuidancePreferences = createContext({
  showDescriptions: true,
  setShowDescriptions: (_value: boolean) => {},
})

export function PageGuidancePreferencesProvider({
  userId,
  children,
}: {
  userId?: number | string | null
  children: React.ReactNode
}) {
  const storageKey = userId == null ? null : `wms:page-descriptions:${userId}`
  const [preference, setPreference] = useState<{ key: string | null; visible: boolean }>({ key: null, visible: true })

  useEffect(() => {
    const readPreference = () => {
      let visible = true
      try {
        if (storageKey) visible = window.localStorage.getItem(storageKey) !== 'hidden'
      } catch {
        // Keep guidance available when browser storage is unavailable.
      }
      setPreference({ key: storageKey, visible })
    }
    readPreference()
    const onStorage = (event: StorageEvent) => {
      if (event.key === storageKey || event.key === null) readPreference()
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [storageKey])

  const setShowDescriptions = (visible: boolean) => {
    setPreference({ key: storageKey, visible })
    try {
      if (storageKey) window.localStorage.setItem(storageKey, visible ? 'shown' : 'hidden')
    } catch {
      // The selection still applies for this session.
    }
  }

  return (
    <PageGuidancePreferences.Provider
      value={{
        showDescriptions: preference.key === storageKey ? preference.visible : true,
        setShowDescriptions,
      }}
    >
      {children}
    </PageGuidancePreferences.Provider>
  )
}

export function usePageGuidancePreferences() {
  return useContext(PageGuidancePreferences)
}
