import { renderReportPage } from './api'

/**
 * Print a report page from another screen, using this computer's own printer.
 * Resolves once the print dialog has been answered, so several can follow one another.
 */
export async function printReportPage(pageName: string, params: URLSearchParams): Promise<void> {
  const report = await renderReportPage(pageName, params)
  const frame = document.createElement('iframe')
  frame.title = report.title || pageName
  frame.setAttribute('aria-hidden', 'true')
  frame.style.cssText = 'position:fixed;width:0;height:0;border:0;right:0;bottom:0'
  try {
    await new Promise<void>((resolve, reject) => {
      frame.onload = () => {
        const view = frame.contentWindow
        if (!view) return reject(new Error('the report did not open'))
        view.focus()
        view.print()
        resolve()
      }
      frame.srcdoc = report.html
      document.body.appendChild(frame)
    })
  } finally {
    // Some browsers read the page while the dialog is still open.
    window.setTimeout(() => frame.remove(), 60_000)
  }
}
