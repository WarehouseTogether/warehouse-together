import React from 'react'
import { PenTool, Settings, WandSparkles } from 'lucide-react'

type DesignModeActionsProps = {
  canConfigurePage: boolean
  onConfigurePage: () => void
  onAssistant?: () => void
  onExit: () => void
}

export default function DesignModeActions({
  canConfigurePage,
  onConfigurePage,
  onAssistant,
  onExit,
}: DesignModeActionsProps) {
  return (
    <>
      <div
        className="flex h-8 flex-shrink-0 overflow-hidden rounded-full border border-slate-200 bg-slate-50 text-slate-700"
        data-authoring-surface="compact-header"
      >
        <button
          type="button"
          onClick={onExit}
          className="flex items-center gap-1.5 px-2 text-xs font-semibold transition hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-inset focus:ring-slate-500 sm:px-2.5"
          aria-label="Exit Design mode"
          title="Exit Design mode and discard unsaved authoring changes"
        >
          <PenTool className="h-3.5 w-3.5" />
          <span className="sm:hidden">Design</span>
          <span className="hidden sm:inline">Design mode</span>
          <span className="hidden font-normal text-slate-500 md:inline">· Exit</span>
        </button>
        {canConfigurePage && onAssistant && (
          <button
            type="button"
            aria-label="AI page designer"
            title="AI page designer"
            onClick={onAssistant}
            className="grid w-8 place-items-center border-l border-slate-200 hover:bg-slate-100 lg:hidden"
          >
            <WandSparkles className="h-4 w-4" />
          </button>
        )}
        {canConfigurePage && (
          <button
            type="button"
            className="grid w-8 place-items-center border-l border-slate-200 transition hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-inset focus:ring-slate-500 lg:hidden"
            title="Configure page"
            aria-label="Configure page"
            data-authoring-action="compact-configure-page"
            onClick={onConfigurePage}
          >
            <Settings className="h-4 w-4" />
          </button>
        )}
      </div>

      {canConfigurePage && onAssistant && (
        <button
          type="button"
          aria-label="AI page designer"
          title="AI page designer"
          onClick={onAssistant}
          className="fixed bottom-4 right-[4.25rem] z-40 hidden h-11 w-11 place-items-center rounded-full border bg-white text-slate-700 shadow-lg hover:bg-slate-50 lg:grid"
        >
          <WandSparkles className="h-5 w-5" />
        </button>
      )}
      {canConfigurePage && (
        <button
          type="button"
          className="fixed bottom-4 right-4 z-40 hidden h-11 w-11 place-items-center rounded-full border bg-white shadow-lg transition hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-500 lg:grid"
          title="Configure page"
          aria-label="Configure page"
          data-authoring-action="desktop-configure-page"
          onClick={onConfigurePage}
        >
          <Settings className="h-5 w-5 text-slate-700" />
        </button>
      )}
    </>
  )
}
