import { expect, it } from 'vitest'
import { adminRedirectPage } from '../../../gui/src/lib/adminRedirects'

it.each([
  ['/admin/users', 'admin_users'],
  ['admin/settings', 'admin_settings'],
  ['admin/settings/parameters', 'admin_settings'],
  ['admin/settings/branding', 'admin_branding'],
  ['admin/settings/lifecycle', 'admin_lifecycle'],
  ['admin/settings/sequences', 'admin_sequences'],
  ['admin/settings/lookup-sources', 'admin_lookup_sources'],
  ['admin/settings/search-sources', 'admin_search_sources'],
  ['admin/settings/clients', 'clients'],
  ['admin/settings/printing/queue', 'admin_print_jobs'],
  ['admin/printing/printers', 'admin_printers'],
  ['admin/printing/labels', 'admin_label_pages'],
  ['admin/printing/documents', 'admin_document_pages'],
  ['admin/selection-rules', 'admin_allocation_templates'],
  ['admin/selection-rules/allocation-templates', 'admin_allocation_templates'],
  ['admin/selection-rules/allocation-search', 'admin_allocation_search_rules'],
  ['admin/selection-rules/directed-move', 'admin_directed_move_rules'],
  ['admin/automations', 'admin_automations'],
  ['admin/api', 'admin_api_keys'],
  ['admin/api/keys', 'admin_api_keys'],
])('sends %s to %s', (route, page) => {
  expect(adminRedirectPage(route)).toBe(page)
})

it.each([
  ['admin/api/schema', 'admin_api_schema'],
  ['admin/api/schema-engine', 'admin_api_schema_engine'],
  ['admin/logs', 'admin_logs'],
  ['admin/scheduler', 'admin_scheduler'],
  ['admin/operations', 'admin_operations'],
  ['admin/handset-installs', 'admin_handset_apps'],
  ['admin/handset-sessions', 'admin_handset_sessions'],
])('sends the built-in screen at %s to its page %s', (route, page) => {
  expect(adminRedirectPage(route)).toBe(page)
})

it('keeps #/admin/pages working without its page', () => {
  expect(adminRedirectPage('admin/pages')).toBeNull()
})
