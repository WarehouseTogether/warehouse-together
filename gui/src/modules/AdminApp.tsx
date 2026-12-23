import React, { useEffect } from 'react'
import { adminRedirectPage } from '../lib/adminRedirects'
import { buildPageHash } from '../lib/linkBuilder'

/** Old `#/admin/...` addresses. Every admin screen is a page now, so they open the page instead. */
export default function AdminApp({ route }: { route: string }) {
  const page = adminRedirectPage(route || '')

  useEffect(() => {
    if (!page) return
    // Replace, so Back does not land on the old route and bounce forward again.
    const query = window.location.hash.split('?')[1]
    window.location.replace(buildPageHash(page, new URLSearchParams(query || '')))
  }, [page])

  return <div className="text-slate-600">{page ? 'Opening page...' : 'Choose an admin page from the menu'}</div>
}
