import React, { useEffect, useState } from 'react'
import {
  Bot,
  CalendarClock,
  LayoutDashboard,
  Boxes,
  Package,
  Truck,
  Link as LinkIcon,
  Users,
  Settings,
  Smartphone,
  GitBranch,
  LayoutList,
} from 'lucide-react'

type IconName = string | undefined | null
type LucideIconComponent = React.ComponentType<{ className?: string }>

const withSize = (icon: React.ReactNode, className = 'h-4 w-4') => {
  if (!icon) return null
  // Icons are already JSX with size classes below
  return icon
}

let dynamicIconImportsPromise: Promise<Record<string, () => Promise<{ default: LucideIconComponent }>>> | null = null

async function loadDynamicIconImports(): Promise<Record<string, () => Promise<{ default: LucideIconComponent }>>> {
  if (!dynamicIconImportsPromise) {
    dynamicIconImportsPromise = import('lucide-react/dynamicIconImports').then(mod => mod.default)
  }

  return dynamicIconImportsPromise
}

// Direct Lucide name mapping (lowercase kebab-case)
const lucideMap: Record<string, React.ReactNode> = {
  'layout-dashboard': <LayoutDashboard className="h-4 w-4" />,
  boxes: <Boxes className="h-4 w-4" />,
  package: <Package className="h-4 w-4" />,
  truck: <Truck className="h-4 w-4" />,
  link: <LinkIcon className="h-4 w-4" />,
  users: <Users className="h-4 w-4" />,
  settings: <Settings className="h-4 w-4" />,
  smartphone: <Smartphone className="h-4 w-4" />,
  bot: <Bot className="h-4 w-4" />,
}

// Temporary MDI -> Lucide mapping for common icons found in DB
const mdiToLucideMap: Record<string, React.ReactNode> = {
  'mdi-cellphone': <Smartphone className="h-4 w-4" />,
  'mdi-robot': <Bot className="h-4 w-4" />,
  'mdi-settings': <Settings className="h-4 w-4" />,
  'mdi-account-multiple': <Users className="h-4 w-4" />,
  'mdi-view-dashboard': <LayoutDashboard className="h-4 w-4" />,
  'mdi-calendar-clock': <CalendarClock className="h-4 w-4" />,
  'mdi-package-variant': <Package className="h-4 w-4" />,
  'mdi-truck': <Truck className="h-4 w-4" />,
  'mdi-link': <LinkIcon className="h-4 w-4" />,
  'mdi-cube-outline': <Boxes className="h-4 w-4" />,
  'mdi-crosshairs-gps': <Settings className="h-4 w-4" />,
  'mdi-forklift': <Truck className="h-4 w-4" />,
  'mdi-numeric': <Boxes className="h-4 w-4" />,
  'mdi-sitemap-outline': <GitBranch className="h-4 w-4" />,
  'mdi-format-list-bulleted-square': <LayoutList className="h-4 w-4" />,
  'mdi-format-list-numbered': <LayoutList className="h-4 w-4" />,
  'mdi-cube': <Boxes className="h-4 w-4" />,
  'mdi-checkbox-blank-circle-outline': <LayoutDashboard className="h-4 w-4" />,
  'mdi-format-list-checks': <Package className="h-4 w-4" />,
  'mdi-cart': <Package className="h-4 w-4" />,
  'mdi-call-split': <Package className="h-4 w-4" />,
  'mdi-autorenew': <Package className="h-4 w-4" />,
}

function DynamicLucideIcon({ name, className }: { name: string; className: string }) {
  const [Icon, setIcon] = useState<LucideIconComponent | null>(null)

  useEffect(() => {
    let cancelled = false

    const load = async () => {
      try {
        const dynamicIconImports = await loadDynamicIconImports()
        const loader = dynamicIconImports[name]
        if (!loader) return
        const mod = await loader()
        if (!cancelled) {
          setIcon(() => mod.default)
        }
      } catch {
        if (!cancelled) {
          setIcon(null)
        }
      }
    }

    load()
    return () => {
      cancelled = true
    }
  }, [name])

  if (!Icon) {
    return <Package className={className} />
  }

  return <Icon className={className} />
}

export function getIconForName(name: IconName, className = 'h-4 w-4'): React.ReactNode {
  if (!name) return withSize(<Package className="h-4 w-4" />, className)

  const normalized = String(name).trim().toLowerCase()
  const lucideName = normalized.startsWith('lucide:') ? normalized.slice('lucide:'.length) : normalized

  // Allow explicit lucide prefix: e.g. 'lucide:truck'
  if (normalized.startsWith('lucide:')) {
    if (lucideMap[lucideName]) {
      return withSize(lucideMap[lucideName], className)
    }

    return <DynamicLucideIcon name={lucideName} className={className} />
  }

  // If the string directly matches a lucide name
  if (lucideMap[normalized]) {
    return withSize(lucideMap[normalized], className)
  }

  // Fallback to our MDI mapping
  if (mdiToLucideMap[normalized]) {
    return withSize(mdiToLucideMap[normalized], className)
  }

  return <DynamicLucideIcon name={normalized} className={className} />
}

// Export a curated, supported list of icon names for visual selection
export const commonIconNames: string[] = [
  'layout-dashboard',
  'boxes',
  'package',
  'truck',
  'link',
  'users',
  'settings',
  'smartphone',
  'bot',
]

export async function loadAllLucideIconNames(): Promise<string[]> {
  const dynamicIconImports = await loadDynamicIconImports()
  return Object.keys(dynamicIconImports).sort()
}
