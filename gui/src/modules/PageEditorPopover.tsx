import TableEditorPopover from './TableEditorPopover'
import type { PageConfig } from '../lib/api'
import React from 'react'
import { FormEditorPopover } from './editor'
import ReportEditorPopover from './editor/ReportEditorPopover'
import LabelEditorPopover from './editor/LabelEditorPopover'

type PageEditorPopoverProps = {
  initialConfig: PageConfig
  onClose: () => void
  onDeployed?: () => void
}

export default function PageEditorPopover(props: PageEditorPopoverProps) {
  const pageType = props.initialConfig?.page?.type
  if (pageType && ['report', 'dashboard', 'widget'].includes(String(pageType).toLowerCase())) {
    return <ReportEditorPopover {...props} />
  }
  if (pageType && String(pageType).toLowerCase() === 'label') {
    return <LabelEditorPopover {...props} />
  }
  if (pageType && String(pageType).toLowerCase() !== 'table') {
    return <FormEditorPopover {...props} />
  }
  return <TableEditorPopover {...props} />
}
