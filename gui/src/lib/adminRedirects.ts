/**
 * Admin screens that are now catalog pages. Old `#/admin/...` links open the
 * page instead. The first matching prefix wins, so longer routes come first.
 * `#/admin/pages` is left out on purpose: it opens the Page Manager without
 * needing its page, so a hidden or broken page can always be put right.
 */
const ADMIN_PAGE_REDIRECTS: Array<[route: string, page: string]> = [
  ['settings/printing/queue', 'admin_print_jobs'],
  ['settings/printing/labels', 'admin_label_pages'],
  ['settings/printing/documents', 'admin_document_pages'],
  ['settings/printing', 'admin_printers'],
  ['printing/queue', 'admin_print_jobs'],
  ['printing/labels', 'admin_label_pages'],
  ['printing/documents', 'admin_document_pages'],
  ['printing', 'admin_printers'],
  ['settings/clients', 'clients'],
  ['clients', 'clients'],
  ['settings/owners', 'owners'],
  ['owners', 'owners'],
  ['users', 'admin_users'],
  ['settings/branding', 'admin_branding'],
  ['branding', 'admin_branding'],
  ['settings/sequences', 'admin_sequences'],
  ['sequences', 'admin_sequences'],
  ['settings/lookup-sources', 'admin_lookup_sources'],
  ['lookup-sources', 'admin_lookup_sources'],
  ['settings/search-sources', 'admin_search_sources'],
  ['search-sources', 'admin_search_sources'],
  ['settings/lifecycle', 'admin_lifecycle'],
  ['settings', 'admin_settings'],
  ['parameters', 'admin_settings'],
  ['selection-rules/allocation-search', 'admin_allocation_search_rules'],
  ['allocation-search', 'admin_allocation_search_rules'],
  ['selection-rules/directed-move', 'admin_directed_move_rules'],
  ['directed-move', 'admin_directed_move_rules'],
  ['selection-rules', 'admin_allocation_templates'],
  ['allocation-templates', 'admin_allocation_templates'],
  ['automations', 'admin_automations'],
  ['api/schema-engine', 'admin_api_schema_engine'],
  ['api/schema', 'admin_api_schema'],
  ['api', 'admin_api_keys'],
  ['handset-sessions', 'admin_handset_sessions'],
  ['handset', 'admin_handset_apps'],
  ['operations', 'admin_operations'],
  ['scheduler', 'admin_scheduler'],
  ['logs', 'admin_logs'],
]

/** The catalog page that replaced an admin route, or null if there is none. */
export function adminRedirectPage(route: string): string | null {
  const sub = route.replace(/^\/?admin\/?/, '').split('?')[0]
  const match = ADMIN_PAGE_REDIRECTS.find(([prefix]) => sub.startsWith(prefix))
  return match?.[1] || null
}
