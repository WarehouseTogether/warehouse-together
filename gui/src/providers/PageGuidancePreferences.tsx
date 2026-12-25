import React, { createContext, useContext, useEffect, useState } from 'react'

// Descriptions are off until someone turns them on in the account menu.
const PageGuidancePreferences = createContext({
  showDescriptions: false,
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
  const [preference, setPreference] = useState<{ key: string | null; visible: boolean }>({ key: null, visible: false })

  useEffect(() => {
    const readPreference = () => {
      let visible = false
      try {
        if (storageKey) visible = window.localStorage.getItem(storageKey) === 'shown'
      } catch {
        // Without browser storage, use the default.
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
        showDescriptions: preference.key === storageKey && preference.visible,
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
