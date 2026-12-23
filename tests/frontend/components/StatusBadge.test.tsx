import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { StatusBadge, STATUS_SEVERITIES } from '../../../gui/src/components/core/StatusBadge';

describe('StatusBadge', () => {
  for (const severity of STATUS_SEVERITIES) {
    it(`renders ${severity} as readable text with a decorative icon`, () => {
      const html = renderToStaticMarkup(<StatusBadge value="ON_HOLD" mapping={{ ON_HOLD: { label: 'On hold', severity } }} />);
      expect(html).toContain(`data-status-severity="${severity}"`);
      expect(html).toContain('On hold');
      expect(html).toContain('aria-hidden="true"');
      expect(html).not.toContain('role="alert"');
    });
  }
  it('keeps unmapped and prototype-named values visible and neutral', () => {
    for (const value of ['NEW_STATE', '__proto__', 'constructor', false, 0]) {
      const html = renderToStaticMarkup(<StatusBadge value={value} mapping={{}} />);
      expect(html).toContain('data-status-severity="neutral"');
      expect(html).toContain(String(value));
    }
  });
  it('shows a compact tick while retaining its accessible description', () => {
    const html = renderToStaticMarkup(<StatusBadge value={false} mapping={{ false: { label: 'Inbound allowed', severity: 'success', icon_only: true } }} />);
    expect(html).toContain('lucide-check');
    expect(html).toContain('title="Inbound allowed"');
    expect(html).toContain('class="sr-only">Inbound allowed');
    expect(html).not.toContain('text-xs');
    expect(html).not.toContain('font-medium');
  });
  it('does not present missing data as successful', () => {
    for (const value of [null, undefined, '']) {
      expect(renderToStaticMarkup(<StatusBadge value={value} />)).toBe('<span>—</span>');
    }
  });
});
