import { alertDialog, promptDialog, confirmDialog } from '../lib/dialogs'
import { DialogOverlay, DialogPanel } from '../components/core/DialogOverlay'
import React, { useEffect, useMemo, useState } from 'react'
import {
  listFoldersWithPages,
  reorderPages,
  reorderFolders,
  setPageActive,
  setPageVisibility,
  movePage,
  type FolderSummary,
  type PageSummary,
  listVersions,
  setLiveVersion,
  duplicateVersion,
  renameVersion,
  deleteVersion,
  createPage,
  duplicatePage,
  updatePageAttributes,
  updateFolder,
  deletePage,
  createFolder,
  deleteFolder,
} from '../lib/api'
import { revertVersion } from '../lib/api'
import DraggableList from './editor/components/DraggableList'
import ActionMenu from './editor/components/ActionMenu'
import { getIconForName } from '../lib/icons'
import IconPicker from './editor/components/IconPicker'
import { Eye, EyeOff, Power, Pencil, Image as ImageIcon, Plus } from 'lucide-react'
import {
  AdminErrorBanner,
  AdminHeader,
  AdminPrimaryButton,
  AdminSecondaryButton,
  AdminSelect,
  AdminStatusPill,
} from '../components/admin/AdminLayout'

function cls(...a: Array<string | false | null | undefined>) {
  return a.filter(Boolean).join(' ')
}

type PageManagerProps = {
  onNavigateToPage?: (name: string) => void
  routeParams?: URLSearchParams
}

export default function PageManager({ onNavigateToPage, routeParams }: PageManagerProps) {
  const [folders, setFolders] = useState<FolderSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeFolderId, setActiveFolderId] = useState<number | null>(null)
  const [typeFilter, setTypeFilter] = useState(() => (routeParams?.get('type') || 'all').trim() || 'all')
  const [showCreate, setShowCreate] = useState(false)
  const [showCreateFolder, setShowCreateFolder] = useState(false)
  const [newFolderName, setNewFolderName] = useState('')
  const [newFolderIcon, setNewFolderIcon] = useState('package')
  const [newFolderParentId, setNewFolderParentId] = useState('')
  const [attrEdit, setAttrEdit] = useState<{ pageId: number; name: string; alias: string } | null>(null)
  const [versionPanel, setVersionPanel] = useState<{
    pageId: number
    name: string
    versions: { id: number; version: string; live: boolean }[]
  } | null>(null)
  const [folderEdit, setFolderEdit] = useState<{
    id: number
    name: string
    icon: string
    parent_id?: number | null
  } | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<{ pageId: number; name: string; alias: string } | null>(null)
  const [showIconModal, setShowIconModal] = useState(false)
  const [duplicateModal, setDuplicateModal] = useState<{
    pageId: number
    name: string
    alias: string
    folderId: number
  } | null>(null)
  const [draggingPage, setDraggingPage] = useState<{ pageId: number; fromFolderId: number } | null>(null)
  const [dropFolderId, setDropFolderId] = useState<number | null>(null)

  useEffect(() => {
    let mounted = true
    ;(async () => {
      try {
        setLoading(true)
        const res = await listFoldersWithPages()
        if (!mounted) return
        setFolders(res.folders)
        if (res.folders.length && activeFolderId === null) setActiveFolderId(res.folders[0].id)
      } catch (e: any) {
        if (!mounted) return
        setError(e?.message || 'Failed to load')
      } finally {
        if (mounted) setLoading(false)
      }
    })()
    return () => {
      mounted = false
    }
  }, [])

  const activeFolder = useMemo(() => folders.find(f => f.id === activeFolderId) || null, [folders, activeFolderId])
  const folderById = useMemo(() => new Map(folders.map(folder => [folder.id, folder])), [folders])
  const availablePageTypes = useMemo(() => {
    return Array.from(new Set(folders.flatMap(folder => folder.pages.map(page => page.type)).filter(Boolean))).sort(
      (a, b) => a.localeCompare(b)
    )
  }, [folders])
  const effectiveTypeFilter = availablePageTypes.includes(typeFilter) ? typeFilter : 'all'
  const filteredPages = useMemo(() => {
    if (!activeFolder) return []
    if (effectiveTypeFilter === 'all') return activeFolder.pages
    return activeFolder.pages.filter(page => page.type === effectiveTypeFilter)
  }, [activeFolder, effectiveTypeFilter])
  const getFolderDepth = (folder: FolderSummary) => {
    let depth = 0
    let parentId = folder.parent_id
    const seen = new Set<number>()
    while (parentId && folderById.has(parentId) && !seen.has(parentId)) {
      seen.add(parentId)
      depth += 1
      parentId = folderById.get(parentId)?.parent_id
    }
    return depth
  }
  const isDescendantFolder = (folder: FolderSummary, ancestorId?: number | null) => {
    if (!ancestorId) return false
    let parentId = folder.parent_id
    const seen = new Set<number>()
    while (parentId && !seen.has(parentId)) {
      if (parentId === ancestorId) return true
      seen.add(parentId)
      parentId = folderById.get(parentId)?.parent_id
    }
    return false
  }
  const parentFolderOptions = (editingFolderId?: number) => {
    return folders.filter(folder => folder.id !== editingFolderId && !isDescendantFolder(folder, editingFolderId))
  }
  const orderedFolders = useMemo(() => {
    const childrenByParent = new Map<number | null, FolderSummary[]>()
    folders.forEach(folder => {
      const parentId = folder.parent_id && folderById.has(folder.parent_id) ? folder.parent_id : null
      const siblings = childrenByParent.get(parentId) || []
      siblings.push(folder)
      childrenByParent.set(parentId, siblings)
    })

    childrenByParent.forEach(siblings => {
      siblings.sort((a, b) => (a.weight || 0) - (b.weight || 0) || a.name.localeCompare(b.name))
    })

    const ordered: FolderSummary[] = []
    const visited = new Set<number>()
    const appendFolder = (folder: FolderSummary) => {
      if (visited.has(folder.id)) return
      visited.add(folder.id)
      ordered.push(folder)
      ;(childrenByParent.get(folder.id) || []).forEach(appendFolder)
    }

    ;(childrenByParent.get(null) || []).forEach(appendFolder)
    folders.forEach(folder => {
      if (!visited.has(folder.id)) appendFolder(folder)
    })

    return ordered
  }, [folderById, folders])

  useEffect(() => {
    const nextType = (routeParams?.get('type') || 'all').trim() || 'all'
    setTypeFilter(nextType)
  }, [routeParams])

  useEffect(() => {
    if (!folders.length || effectiveTypeFilter === 'all') return
    if (activeFolder && activeFolder.pages.some(page => page.type === effectiveTypeFilter)) return
    const firstMatchingFolder = folders.find(folder => folder.pages.some(page => page.type === effectiveTypeFilter))
    if (firstMatchingFolder && firstMatchingFolder.id !== activeFolderId) {
      setActiveFolderId(firstMatchingFolder.id)
    }
  }, [activeFolder, activeFolderId, effectiveTypeFilter, folders])

  const updatePage = (pageId: number, updater: (p: PageSummary) => PageSummary) => {
    setFolders(prev =>
      prev.map(f => ({
        ...f,
        pages: f.pages.map(p => (p.id === pageId ? updater(p) : p)),
      }))
    )
  }

  const onReorderPages = async (ordered: PageSummary[]) => {
    if (!activeFolder) return

    // Update weights locally so they don't snap back if a re-sort is triggered
    const updatedPages = ordered.map((p, i) => ({ ...p, weight: i + 1 }))

    // Update local state immediately for responsiveness
    setFolders(prev => prev.map(f => (f.id === activeFolder.id ? { ...f, pages: updatedPages } : f)))

    try {
      await reorderPages(
        activeFolder.id,
        updatedPages.map(p => p.id)
      )
    } catch (e) {
      // On failure, refresh to revert to server state
      const res = await listFoldersWithPages()
      setFolders(res.folders)
    }
  }

  const onReorderFolders = async (ordered: FolderSummary[]) => {
    // Update weights locally. Since 'ordered' is the flat tree-order list,
    // assigning sequential weights maintains this order even when useMemo re-sorts siblings.
    const updatedFolders = ordered.map((f, i) => ({ ...f, weight: i + 1 }))

    // Update local state immediately
    setFolders(updatedFolders)

    try {
      await reorderFolders(updatedFolders.map(f => f.id))
    } catch (e) {
      // On failure, refresh to revert to server state
      const res = await listFoldersWithPages()
      setFolders(res.folders)
    }
  }

  const onToggleVisible = async (p: PageSummary) => {
    const next = !p.visible_on_menu
    updatePage(p.id, old => ({ ...old, visible_on_menu: next }))
    try {
      await setPageVisibility(p.id, next)
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to update page visibility')
    }
  }

  const onToggleActive = async (p: PageSummary) => {
    const next = !p.active
    updatePage(p.id, old => ({ ...old, active: next }))
    try {
      await setPageActive(p.id, next)
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to update page status')
    }
  }

  const onMovePage = async (p: PageSummary, toFolderId: number) => {
    if (!Number.isFinite(toFolderId)) return
    try {
      await movePage(p.id, toFolderId)
      // remove from current and optimistically add to target folder end
      setFolders(prev =>
        prev.map(f => {
          if (f.id === activeFolderId) return { ...f, pages: f.pages.filter(x => x.id !== p.id) }
          if (f.id === toFolderId) return { ...f, pages: [...f.pages, p] }
          return f
        })
      )
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to move page')
    }
  }

  const onPageDragStart = (page: PageSummary, event: React.DragEvent) => {
    if (!activeFolder) return
    event.dataTransfer.setData('application/x-page-id', String(page.id))
    event.dataTransfer.setData('application/x-page-folder-id', String(activeFolder.id))
    event.dataTransfer.setData('text/plain', String(page.id))
    setDraggingPage({ pageId: page.id, fromFolderId: activeFolder.id })
  }

  const onPageDragEnd = () => {
    setDraggingPage(null)
    setDropFolderId(null)
  }

  const onFolderDragOver = (event: React.DragEvent, folderId: number) => {
    if (!draggingPage || draggingPage.fromFolderId === folderId) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
  }

  const onFolderDragEnter = (event: React.DragEvent, folderId: number) => {
    if (!draggingPage || draggingPage.fromFolderId === folderId) return
    event.preventDefault()
    if (dropFolderId !== folderId) setDropFolderId(folderId)
  }

  const onFolderDragLeave = (event: React.DragEvent, folderId: number) => {
    if (!draggingPage) return
    const current = event.currentTarget as HTMLElement
    const related = event.relatedTarget as Node | null
    if (related && current.contains(related)) return
    if (dropFolderId === folderId) setDropFolderId(null)
  }

  const onFolderDrop = async (event: React.DragEvent, folderId: number) => {
    event.preventDefault()
    const pageId = Number(event.dataTransfer.getData('application/x-page-id'))
    const fromFolderId = Number(event.dataTransfer.getData('application/x-page-folder-id'))
    if (!Number.isFinite(pageId) || !Number.isFinite(fromFolderId)) return
    if (fromFolderId === folderId) return
    const fromFolder = folders.find(f => f.id === fromFolderId)
    const page = fromFolder?.pages.find(p => p.id === pageId)
    if (!page) return
    await onMovePage(page, folderId)
    setDraggingPage(null)
    setDropFolderId(null)
  }

  const refreshFolder = async (folderId: number | null) => {
    try {
      const res = await listFoldersWithPages()
      setFolders(res.folders)
      if (folderId && !res.folders.find(f => f.id === folderId) && res.folders.length)
        setActiveFolderId(res.folders[0].id)
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to reorder folders')
    }
  }

  const renderPageRow = (p: PageSummary, dragging = false) => (
    <div
      className={cls(
        'grid grid-cols-[minmax(220px,1fr)_120px_130px_110px_48px] items-center gap-3 border-b border-slate-200 px-4 py-1.5 text-sm leading-5 last:border-b-0 hover:bg-slate-50',
        dragging && 'bg-indigo-50'
      )}
    >
      <div className="min-w-0">
        <button
          className="block max-w-full truncate font-medium text-slate-900 hover:underline"
          onClick={() => onNavigateToPage?.(p.name)}
          title="Open page"
        >
          {p.alias || p.name}
        </button>
      </div>
      <div className="truncate text-slate-600">{p.type}</div>
      <div>
        <AdminStatusPill active={p.visible_on_menu} activeLabel="Visible" inactiveLabel="Hidden" />
      </div>
      <div>
        <AdminStatusPill active={p.active} activeLabel="Enabled" inactiveLabel="Disabled" />
      </div>
      <div className="flex items-center justify-end">
        <ActionMenu
          groups={[
            {
              label: 'Quick actions',
              items: [
                {
                  label: p.visible_on_menu ? 'Hide from menu' : 'Make visible on menu',
                  icon: p.visible_on_menu ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />,
                  onClick: () => onToggleVisible(p),
                },
                {
                  label: p.active ? 'Disable page' : 'Enable page',
                  icon: <Power className="h-3.5 w-3.5" />,
                  onClick: () => onToggleActive(p),
                },
                {
                  label: 'Edit attributes…',
                  icon: <Pencil className="h-3.5 w-3.5" />,
                  onClick: () => setAttrEdit({ pageId: p.id, name: p.name, alias: p.alias }),
                },
                {
                  label: 'Duplicate page…',
                  icon: (
                    <svg
                      xmlns="http://www.w3.org/2000/svg"
                      className="h-3.5 w-3.5"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    >
                      <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                    </svg>
                  ),
                  onClick: () =>
                    setDuplicateModal({ pageId: p.id, name: p.name, alias: p.alias, folderId: activeFolder!.id }),
                },
                {
                  label: 'Delete page…',
                  icon: (
                    <svg
                      xmlns="http://www.w3.org/2000/svg"
                      className="h-3.5 w-3.5"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    >
                      <polyline points="3 6 5 6 21 6"></polyline>
                      <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path>
                      <path d="M10 11v6"></path>
                      <path d="M14 11v6"></path>
                      <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"></path>
                    </svg>
                  ),
                  onClick: () => setConfirmDelete({ pageId: p.id, name: p.name, alias: p.alias }),
                },
              ],
            },
            {
              label: 'Move to folder',
              items: [
                {
                  label: 'Select folder…',
                  children: folders.map(f => ({
                    label: f.name + (f.id === activeFolder!.id ? ' (current)' : ''),
                    onClick: f.id === activeFolder!.id ? undefined : () => onMovePage(p, f.id),
                    disabled: f.id === activeFolder!.id,
                  })),
                },
              ],
            },
            {
              label: 'Versions',
              items: [
                {
                  label: 'Manage versions…',
                  onClick: async () => {
                    try {
                      const v = await listVersions(p.id)
                      setVersionPanel({ pageId: p.id, name: p.alias || p.name, versions: v.versions })
                    } catch (e: any) {
                      void alertDialog(e?.message || 'Failed to load versions')
                    }
                  },
                },
              ],
            },
          ]}
        />
      </div>
    </div>
  )

  if (loading) return <div className="p-4 text-sm text-slate-600">Loading pages...</div>
  if (error) return <AdminErrorBanner message={error} />

  return (
    <div className="grid h-full grid-cols-[220px_1fr] gap-3 relative">
      <aside className="border-r pr-3 py-1 overflow-auto">
        <div className="mb-2 flex items-center justify-between">
          <div className="text-xs uppercase tracking-wide text-slate-500">Page Folders</div>
          <button
            className="rounded px-1.5 py-1 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
            onClick={() => {
              setNewFolderName('')
              setNewFolderIcon('package')
              setNewFolderParentId('')
              setShowCreateFolder(true)
            }}
          >
            Add
          </button>
        </div>
        <DraggableList
          items={orderedFolders}
          getId={f => f.id}
          onReorder={onReorderFolders}
          renderItem={(f, dragging) => {
            const depth = getFolderDepth(f)
            return (
              <div
                className={cls(
                  'w-full flex items-center justify-between gap-2 pr-2 py-1 rounded cursor-pointer text-sm',
                  activeFolderId === f.id ? 'bg-indigo-50 text-indigo-700' : 'text-slate-700 hover:bg-slate-50',
                  dragging && 'opacity-50',
                  draggingPage && dropFolderId === f.id && 'ring-2 ring-indigo-400 bg-indigo-100'
                )}
                style={{ paddingLeft: 8 + depth * 16 }}
                onClick={() => setActiveFolderId(f.id)}
                onDragEnter={e => onFolderDragEnter(e, f.id)}
                onDragOver={e => onFolderDragOver(e, f.id)}
                onDragLeave={e => onFolderDragLeave(e, f.id)}
                onDrop={e => onFolderDrop(e, f.id)}
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="flex-shrink-0">{getIconForName(f.icon)}</span>
                  <span className="truncate">{f.name}</span>
                </div>
                {activeFolderId === f.id && (
                  <button
                    className="text-slate-500 hover:text-slate-700 p-1 flex-shrink-0"
                    title="Edit folder"
                    onClick={e => {
                      e.stopPropagation()
                      setFolderEdit({ id: f.id, name: f.name, icon: f.icon, parent_id: f.parent_id })
                    }}
                  >
                    <svg
                      xmlns="http://www.w3.org/2000/svg"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      className="h-4 w-4"
                    >
                      <circle cx="12" cy="12" r="3"></circle>
                      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 8 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09A1.65 1.65 0 0 0 15 4.6a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 8c.36 0 .7.07 1 .2.33.14.6.41.74.74.13.3.2.64.2 1s-.07.7-.2 1c-.14.33-.41.6-.74.74-.3.13-.64.2-1 .2Z"></path>
                    </svg>
                  </button>
                )}
              </div>
            )
          }}
        />
      </aside>
      <main className="overflow-auto">
        {activeFolder ? (
          <div className="space-y-4">
            <AdminHeader
              title={activeFolder.name}
              description={
                filteredPages.length === activeFolder.pages.length
                  ? `${activeFolder.pages.length} pages`
                  : `${filteredPages.length} of ${activeFolder.pages.length} pages`
              }
              actions={
                <>
                  <AdminSelect value={effectiveTypeFilter} onChange={setTypeFilter}>
                    <option value="all">All page types</option>
                    {availablePageTypes.map(type => (
                      <option key={type} value={type}>
                        {type}
                      </option>
                    ))}
                  </AdminSelect>
                  <AdminPrimaryButton onClick={() => setShowCreate(true)}>
                    <Plus className="h-4 w-4" />
                    New
                  </AdminPrimaryButton>
                  <AdminSecondaryButton
                    onClick={() =>
                      setFolderEdit({
                        id: activeFolder.id,
                        name: activeFolder.name,
                        icon: activeFolder.icon,
                        parent_id: activeFolder.parent_id,
                      })
                    }
                  >
                    Edit Folder
                  </AdminSecondaryButton>
                </>
              }
            />

            <div className="overflow-hidden rounded border bg-white">
              <div className="grid grid-cols-[minmax(220px,1fr)_120px_130px_110px_48px] gap-3 border-b border-slate-200 bg-slate-50 px-4 py-2 text-xs font-medium uppercase tracking-wide text-slate-500">
                <div>Page</div>
                <div>Type</div>
                <div>Menu</div>
                <div>Status</div>
                <div className="text-right">Actions</div>
              </div>
              {effectiveTypeFilter === 'all' ? (
                activeFolder.pages.length > 0 ? (
                  <DraggableList
                    key={`folder-${activeFolder.id}`}
                    items={activeFolder.pages}
                    getId={p => p.id}
                    onReorder={onReorderPages}
                    onDragStartItem={onPageDragStart}
                    onDragEndItem={onPageDragEnd}
                    renderItem={(p, dragging) => renderPageRow(p, dragging)}
                  />
                ) : (
                  <div className="px-4 py-10 text-center text-sm text-slate-500">No pages in this folder</div>
                )
              ) : (
                <>
                  <div className="border-b border-slate-200 bg-slate-50 px-4 py-2 text-xs text-slate-600">
                    Showing only <span className="font-medium text-slate-800">{effectiveTypeFilter}</span> pages.
                    Reordering is available when the filter is set to{' '}
                    <span className="font-medium text-slate-800">All page types</span>.
                  </div>
                  {filteredPages.length > 0 ? (
                    filteredPages.map(page => <div key={page.id}>{renderPageRow(page)}</div>)
                  ) : (
                    <div className="px-4 py-10 text-center text-sm text-slate-500">
                      No pages of this type in the current folder
                    </div>
                  )}
                </>
              )}
            </div>

            {showCreate && (
              <DialogOverlay label="Create New Page" onClose={() => setShowCreate(false)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[520px] p-4">
                  <div className="text-lg font-semibold text-slate-800 mb-1">Create New Page</div>
                  <div className="text-xs text-slate-500 mb-3">
                    Provide basic details to create the page and initial version.
                  </div>
                  <form
                    onSubmit={async e => {
                      e.preventDefault()
                      const fd = new FormData(e.currentTarget as HTMLFormElement)
                      const payload = {
                        folder_id: activeFolder!.id,
                        name: String(fd.get('name') || '').trim(),
                        alias: String(fd.get('alias') || '').trim(),
                        type: String(fd.get('type') || 'Table'),
                      }
                      if (!payload.name || !payload.alias) return
                      try {
                        await createPage(payload as any)
                        setShowCreate(false)
                        await refreshFolder(activeFolder!.id)
                      } catch (e: any) {
                        void alertDialog(e?.message || 'Failed to create page')
                      }
                    }}
                    className="space-y-3"
                  >
                    <div className="grid grid-cols-2 gap-3">
                      <label className="space-y-1">
                        <div className="text-xs text-slate-600">Name (unique id)</div>
                        <input name="name" className="border rounded px-2 py-1.5 w-full" required />
                      </label>
                      <label className="space-y-1">
                        <div className="text-xs text-slate-600">Alias (display)</div>
                        <input name="alias" className="border rounded px-2 py-1.5 w-full" required />
                      </label>
                    </div>
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Type</div>
                      <select name="type" className="border rounded px-2 py-1.5 w-full">
                        <option value="Table">Table</option>
                        <option value="Form">Form</option>
                        <option value="widget">Widget</option>
                        <option value="dashboard">Dashboard</option>
                        <option value="report">Report</option>
                        <option value="label">Label</option>
                        <option value="process_flow">Process Flow Diagram</option>
                        <option value="packing_bench">Pack Bench</option>
                        <option value="inbound_schedule">Inbound Schedule</option>
                        <option value="timeline">Timeline</option>
                        <option value="matrix">Matrix</option>
                        <option value="agent">AI Agent</option>
                        <option value="record">Record (Details + Tabs)</option>
                        <option value="workbench">Workbench (Form + Table)</option>
                        <option value="inspection">Inspection</option>
                        <option value="warehouse_3d">Warehouse 3D</option>
                        <option value="builtin">Built-in Screen</option>
                      </select>
                    </label>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        className="text-sm px-3 py-1.5 border rounded"
                        onClick={() => setShowCreate(false)}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-indigo-600 text-white">
                        Create
                      </button>
                    </div>
                  </form>
                </DialogPanel>
              </DialogOverlay>
            )}

            {confirmDelete && (
              <DialogOverlay label="Delete Page" onClose={() => setConfirmDelete(null)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[560px] p-4">
                  <div className="text-lg font-semibold text-slate-800 mb-1">Delete Page</div>
                  <div className="text-sm text-slate-700 mb-2">
                    This will permanently remove the page <span className="font-mono">{confirmDelete.name}</span> and
                    all of its versions. This action cannot be undone.
                  </div>
                  <div className="text-xs text-slate-600 mb-3">Type the page name to confirm.</div>
                  <form
                    onSubmit={async e => {
                      e.preventDefault()
                      const fd = new FormData(e.currentTarget as HTMLFormElement)
                      const val = String(fd.get('confirm') || '')
                      if (val !== confirmDelete.name) return
                      try {
                        await deletePage(confirmDelete.pageId)
                        setConfirmDelete(null)
                        await refreshFolder(activeFolder?.id || null)
                      } catch (e: any) {
                        void alertDialog(e?.message || 'Failed to reorder pages')
                      }
                    }}
                    className="space-y-3"
                  >
                    <input
                      name="confirm"
                      className="border rounded px-2 py-1.5 w-full"
                      placeholder={confirmDelete.name}
                    />
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        className="text-sm px-3 py-1.5 border rounded"
                        onClick={() => setConfirmDelete(null)}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-red-600 text-white">
                        Delete
                      </button>
                    </div>
                  </form>
                </DialogPanel>
              </DialogOverlay>
            )}

            {duplicateModal && (
              <DialogOverlay label="Duplicate Page" onClose={() => setDuplicateModal(null)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[520px] p-4">
                  <div className="text-lg font-semibold text-slate-800 mb-1">Duplicate Page</div>
                  <div className="text-xs text-slate-500 mb-3">
                    Create a copy of <span className="font-mono">{duplicateModal.name}</span> with all its versions.
                  </div>
                  <form
                    onSubmit={async e => {
                      e.preventDefault()
                      const fd = new FormData(e.currentTarget as HTMLFormElement)
                      const payload = {
                        name: String(fd.get('name') || '').trim(),
                        alias: String(fd.get('alias') || '').trim(),
                        folder_id: duplicateModal.folderId,
                      }
                      if (!payload.name || !payload.alias) return
                      try {
                        await duplicatePage(duplicateModal.pageId, payload)
                        setDuplicateModal(null)
                        await refreshFolder(activeFolder!.id)
                      } catch (e: any) {
                        void alertDialog(e?.message || 'Failed to move page')
                      }
                    }}
                    className="space-y-3"
                  >
                    <div className="grid grid-cols-2 gap-3">
                      <label className="space-y-1">
                        <div className="text-xs text-slate-600">Name (unique id)</div>
                        <input
                          name="name"
                          defaultValue={`${duplicateModal.name}_copy`}
                          className="border rounded px-2 py-1.5 w-full"
                          required
                        />
                      </label>
                      <label className="space-y-1">
                        <div className="text-xs text-slate-600">Alias (display)</div>
                        <input
                          name="alias"
                          defaultValue={`${duplicateModal.alias} (Copy)`}
                          className="border rounded px-2 py-1.5 w-full"
                          required
                        />
                      </label>
                    </div>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        className="text-sm px-3 py-1.5 border rounded"
                        onClick={() => setDuplicateModal(null)}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-indigo-600 text-white">
                        Duplicate
                      </button>
                    </div>
                  </form>
                </DialogPanel>
              </DialogOverlay>
            )}

            {attrEdit && (
              <DialogOverlay label="Edit Attributes" onClose={() => setAttrEdit(null)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[480px] p-4">
                  <div className="text-lg font-semibold text-slate-800 mb-1">Edit Attributes</div>
                  <form
                    onSubmit={async e => {
                      e.preventDefault()
                      const fd = new FormData(e.currentTarget as HTMLFormElement)
                      const name = String(fd.get('name') || '')
                      const alias = String(fd.get('alias') || '')
                      try {
                        await updatePageAttributes(attrEdit.pageId, { name, alias })
                        setAttrEdit(null)
                        await refreshFolder(activeFolder!.id)
                      } catch (e: any) {
                        void alertDialog(e?.message || 'Failed to update page')
                      }
                    }}
                    className="space-y-3"
                  >
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Name</div>
                      <input name="name" defaultValue={attrEdit.name} className="border rounded px-2 py-1.5 w-full" />
                    </label>
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Alias</div>
                      <input name="alias" defaultValue={attrEdit.alias} className="border rounded px-2 py-1.5 w-full" />
                    </label>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        className="text-sm px-3 py-1.5 border rounded"
                        onClick={() => setAttrEdit(null)}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-indigo-600 text-white">
                        Save
                      </button>
                    </div>
                  </form>
                </DialogPanel>
              </DialogOverlay>
            )}

            {versionPanel && (
              <DialogOverlay label="Versions" onClose={() => setVersionPanel(null)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[720px] max-w-[95vw] max-h-[90vh] p-3 overflow-auto">
                  <div className="flex items-center justify-between mb-2">
                    <div>
                      <div className="text-slate-800 font-semibold">Versions</div>
                      <div className="text-xs text-slate-500">{versionPanel.name}</div>
                    </div>
                    <button className="text-sm border rounded px-2 py-1" onClick={() => setVersionPanel(null)}>
                      Close
                    </button>
                  </div>
                  <div className="space-y-1">
                    {versionPanel.versions.map(v => (
                      <div key={v.id} className="flex items-center justify-between border rounded px-2 py-1.5 text-sm">
                        <div className="flex items-center gap-2">
                          <span className={v.live ? 'text-emerald-700' : 'text-slate-600'}>{v.version}</span>
                          {v.live && (
                            <span className="text-[10px] bg-emerald-50 text-emerald-700 border border-emerald-200 rounded px-1">
                              LIVE
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1">
                          {!v.live && (
                            <button
                              className="text-xs border rounded px-2 py-0.5"
                              onClick={async () => {
                                await setLiveVersion(versionPanel.pageId, v.id)
                                const res = await listVersions(versionPanel.pageId)
                                setVersionPanel({ ...versionPanel, versions: res.versions })
                              }}
                            >
                              Set Live
                            </button>
                          )}
                          <button
                            className="text-xs border rounded px-2 py-0.5"
                            onClick={async () => {
                              const nn = (await promptDialog('New version name', v.version + ' copy')) || ''
                              if (!nn) return
                              await duplicateVersion(versionPanel.pageId, v.id, nn)
                              const res = await listVersions(versionPanel.pageId)
                              setVersionPanel({ ...versionPanel, versions: res.versions })
                            }}
                          >
                            Duplicate
                          </button>
                          <button
                            className="text-xs border rounded px-2 py-0.5"
                            onClick={async () => {
                              const nn = (await promptDialog('Rename to', v.version)) || ''
                              if (!nn) return
                              await renameVersion(versionPanel.pageId, v.id, nn)
                              const res = await listVersions(versionPanel.pageId)
                              setVersionPanel({ ...versionPanel, versions: res.versions })
                            }}
                          >
                            Rename
                          </button>
                          {!v.live && (
                            <button
                              className="text-xs border rounded px-2 py-0.5"
                              onClick={async () => {
                                if (!(await confirmDialog('Delete version?'))) return
                                await deleteVersion(versionPanel.pageId, v.id)
                                const res = await listVersions(versionPanel.pageId)
                                setVersionPanel({ ...versionPanel, versions: res.versions })
                              }}
                            >
                              Delete
                            </button>
                          )}
                          {!v.live && (
                            <button
                              className="text-xs border rounded px-2 py-0.5"
                              onClick={async () => {
                                const name = await promptDialog('Name for revert version', `Revert to ${v.version}`)
                                if (name === null) return
                                await revertVersion(versionPanel.pageId, v.id, name || undefined)
                                const res = await listVersions(versionPanel.pageId)
                                setVersionPanel({ ...versionPanel, versions: res.versions })
                              }}
                            >
                              Revert
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </DialogPanel>
              </DialogOverlay>
            )}

            {folderEdit && (
              <DialogOverlay label="Edit Folder" onClose={() => setFolderEdit(null)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[480px] p-4">
                  <div className="text-lg font-semibold text-slate-800 mb-1">Edit Folder</div>
                  <form
                    onSubmit={async e => {
                      e.preventDefault()
                      const fd = new FormData(e.currentTarget as HTMLFormElement)
                      const name = String(fd.get('name') || '')
                      const icon = String(fd.get('icon') || folderEdit.icon || '')
                      const parentValue = String(fd.get('parent_id') || '')
                      const parent_id = parentValue ? Number(parentValue) : null
                      try {
                        await updateFolder(folderEdit.id, { name, icon, parent_id })
                        setFolderEdit(null)
                        await refreshFolder(activeFolder!.id)
                      } catch (e: any) {
                        void alertDialog(e?.message || 'Failed to update folder')
                      }
                    }}
                    className="space-y-3"
                  >
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Name</div>
                      <input name="name" defaultValue={folderEdit.name} className="border rounded px-2 py-1.5 w-full" />
                    </label>
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Parent Folder</div>
                      <select
                        name="parent_id"
                        defaultValue={folderEdit.parent_id ?? ''}
                        className="border rounded px-2 py-1.5 w-full"
                      >
                        <option value="">No parent</option>
                        {parentFolderOptions(folderEdit.id).map(folder => (
                          <option key={folder.id} value={folder.id}>
                            {`${'- '.repeat(getFolderDepth(folder))}${folder.name}`}
                          </option>
                        ))}
                      </select>
                    </label>
                    <div className="space-y-1">
                      <div className="text-xs text-slate-600">Icon</div>
                      <div className="flex items-center gap-2">
                        <input
                          name="icon"
                          value={folderEdit.icon}
                          onChange={e => setFolderEdit(prev => (prev ? { ...prev, icon: e.target.value } : prev))}
                          className="border rounded px-2 py-1.5 w-full"
                          placeholder="Type a lucide name"
                        />
                        <button
                          type="button"
                          className="px-2 py-1.5 border rounded text-sm"
                          onClick={() => setShowIconModal(true)}
                        >
                          Choose…
                        </button>
                      </div>
                      <div className="text-[11px] text-slate-500">
                        Preview:{' '}
                        <span className="inline-flex items-center gap-1 align-middle">
                          {getIconForName(folderEdit.icon || 'package')}
                          <span className="ml-1 text-slate-700 text-[11px]">{folderEdit.icon || 'package'}</span>
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        className="text-sm px-3 py-1.5 border rounded text-red-600 border-red-400"
                        onClick={async () => {
                          if (!(await confirmDialog('Delete this folder? It must be empty.'))) return
                          try {
                            await deleteFolder(folderEdit.id)
                            setFolderEdit(null)
                            await refreshFolder(null)
                          } catch (e) {
                            void alertDialog('Folder could not be deleted. Ensure it is empty.')
                          }
                        }}
                      >
                        Delete Folder
                      </button>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          className="text-sm px-3 py-1.5 border rounded"
                          onClick={() => setFolderEdit(null)}
                        >
                          Cancel
                        </button>
                        <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-indigo-600 text-white">
                          Save
                        </button>
                      </div>
                    </div>
                  </form>
                </DialogPanel>
              </DialogOverlay>
            )}

            {showIconModal && folderEdit && (
              <DialogOverlay label="Choose Icon" onClose={() => setShowIconModal(false)}>
                <DialogPanel className="bg-white rounded-xl border shadow-lg w-[760px] max-w-[95vw] p-4">
                  <div className="flex items-center justify-between mb-2">
                    <div className="font-semibold text-slate-800">Choose Icon</div>
                    <button className="text-sm border rounded px-2 py-1" onClick={() => setShowIconModal(false)}>
                      Close
                    </button>
                  </div>
                  <div className="mb-2 text-xs text-slate-600">
                    Current:{' '}
                    <span className="inline-flex items-center gap-1 align-middle">
                      {getIconForName(folderEdit.icon || 'package', 'h-5 w-5')}
                      <span className="ml-1 text-slate-700">{folderEdit.icon || 'package'}</span>
                    </span>
                  </div>
                  <IconPicker
                    value={folderEdit.icon}
                    onChange={iconName => {
                      setFolderEdit(prev => (prev ? { ...prev, icon: iconName } : prev))
                      setShowIconModal(false)
                    }}
                    icons={[
                      'layout-dashboard',
                      'boxes',
                      'package',
                      'truck',
                      'link',
                      'users',
                      'settings',
                      'smartphone',
                      'bot',
                      'axis-3d',
                      'warehouse',
                      'scan',
                      'layers',
                      'tags',
                      'clipboard-list',
                      'repeat',
                      'container',
                      'file-text',
                      'zap',
                    ]}
                  />
                </DialogPanel>
              </DialogOverlay>
            )}
          </div>
        ) : (
          <div className="text-slate-600">Select a folder</div>
        )}
      </main>
      {showCreateFolder && (
        <DialogOverlay label="Create Folder" onClose={() => setShowCreateFolder(false)}>
          <DialogPanel className="bg-white rounded-xl border shadow-lg w-[480px] p-4">
            <div className="text-lg font-semibold text-slate-800 mb-1">Create Folder</div>
            <form
              onSubmit={async e => {
                e.preventDefault()
                if (!newFolderName.trim()) return
                try {
                  await createFolder({
                    name: newFolderName.trim(),
                    icon: newFolderIcon,
                    parent_id: newFolderParentId ? Number(newFolderParentId) : null,
                  })
                  setShowCreateFolder(false)
                  await refreshFolder(activeFolderId)
                } catch (e: any) {
                  void alertDialog(e?.message || 'Failed to create folder')
                }
              }}
              className="space-y-3"
            >
              <label className="space-y-1 block">
                <div className="text-xs text-slate-600">Name</div>
                <input
                  value={newFolderName}
                  onChange={e => setNewFolderName(e.target.value)}
                  className="border rounded px-2 py-1.5 w-full"
                  autoFocus
                />
              </label>
              <label className="space-y-1 block">
                <div className="text-xs text-slate-600">Parent Folder</div>
                <select
                  value={newFolderParentId}
                  onChange={e => setNewFolderParentId(e.target.value)}
                  className="border rounded px-2 py-1.5 w-full"
                >
                  <option value="">No parent</option>
                  {parentFolderOptions().map(folder => (
                    <option key={folder.id} value={folder.id}>
                      {`${'- '.repeat(getFolderDepth(folder))}${folder.name}`}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 block">
                <div className="text-xs text-slate-600">Icon</div>
                <input
                  value={newFolderIcon}
                  onChange={e => setNewFolderIcon(e.target.value)}
                  className="border rounded px-2 py-1.5 w-full"
                />
              </label>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  className="text-sm px-3 py-1.5 border rounded"
                  onClick={() => setShowCreateFolder(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-indigo-600 text-white">
                  Create
                </button>
              </div>
            </form>
          </DialogPanel>
        </DialogOverlay>
      )}
    </div>
  )
}

// Create Folder modal
// Render at end to keep JSX tidy
// Note: Keeping styles consistent with Edit Folder modal above
export function CreateFolderModal({
  open,
  onClose,
  onCreated,
  defaultIcon = 'package',
}: {
  open: boolean
  onClose: () => void
  onCreated: (name: string, icon: string) => Promise<void> | void
  defaultIcon?: string
}) {
  const [name, setName] = React.useState('')
  const [icon, setIcon] = React.useState(defaultIcon)
  React.useEffect(() => {
    if (open) {
      setName('')
      setIcon(defaultIcon)
    }
  }, [open, defaultIcon])

  if (!open) return null
  return (
    <DialogOverlay label="Create Folder" onClose={onClose}>
      <DialogPanel className="bg-white rounded-xl border shadow-lg w-[480px] p-4">
        <div className="text-lg font-semibold text-slate-800 mb-1">Create Folder</div>
        <form
          onSubmit={async e => {
            e.preventDefault()
            if (!name.trim()) return
            await onCreated(name.trim(), icon)
            onClose()
          }}
          className="space-y-3"
        >
          <label className="space-y-1 block">
            <div className="text-xs text-slate-600">Name</div>
            <input
              value={name}
              onChange={e => setName(e.target.value)}
              className="border rounded px-2 py-1.5 w-full"
              autoFocus
            />
          </label>
          <label className="space-y-1 block">
            <div className="text-xs text-slate-600">Icon</div>
            <input value={icon} onChange={e => setIcon(e.target.value)} className="border rounded px-2 py-1.5 w-full" />
          </label>
          <div className="flex items-center justify-end gap-2">
            <button type="button" className="text-sm px-3 py-1.5 border rounded" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="text-sm px-3 py-1.5 border rounded bg-indigo-600 text-white">
              Create
            </button>
          </div>
        </form>
      </DialogPanel>
    </DialogOverlay>
  )
}
