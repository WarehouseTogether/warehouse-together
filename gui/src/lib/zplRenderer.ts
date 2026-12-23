type ZplRendererApi = {
  zplToBase64MultipleAsync: (zpl: string, widthMm?: number, heightMm?: number, dpmm?: number) => Promise<string[]>
}

type ZplRendererModule = {
  getApi?: () => Promise<ZplRendererApi>
  ready?: Promise<{ api: ZplRendererApi }>
}

declare global {
  interface Window {
    zpljs?: ZplRendererModule
  }
}

let loadPromise: Promise<ZplRendererModule> | null = null

function getZplRendererScriptUrl(): string {
  const currentUrl = new URL(import.meta.url)

  if (currentUrl.pathname.includes('/src/')) {
    return new URL('/vendor/zpl-renderer-js/index.umd.js', currentUrl.origin).toString()
  }

  return new URL('../vendor/zpl-renderer-js/index.umd.js', currentUrl).toString()
}

function getLoadedModule(): ZplRendererModule {
  if (!window.zpljs) {
    throw new Error('ZPL renderer did not load correctly')
  }

  return window.zpljs
}

async function loadZplRendererModule(): Promise<ZplRendererModule> {
  if (window.zpljs) {
    return window.zpljs
  }

  if (!loadPromise) {
    loadPromise = new Promise<ZplRendererModule>((resolve, reject) => {
      const existingScript = document.querySelector<HTMLScriptElement>('script[data-zpl-renderer="true"]')

      const handleLoad = () => {
        try {
          resolve(getLoadedModule())
        } catch (error) {
          reject(error)
        }
      }

      const handleError = () => {
        reject(new Error('Failed to load ZPL renderer'))
      }

      if (existingScript) {
        existingScript.addEventListener('load', handleLoad, { once: true })
        existingScript.addEventListener('error', handleError, { once: true })
        return
      }

      const script = document.createElement('script')
      script.src = getZplRendererScriptUrl()
      script.async = true
      script.dataset.zplRenderer = 'true'
      script.addEventListener('load', handleLoad, { once: true })
      script.addEventListener('error', handleError, { once: true })
      document.head.appendChild(script)
    }).catch(error => {
      loadPromise = null
      throw error
    })
  }

  return loadPromise
}

export async function getZplRendererApi(): Promise<ZplRendererApi> {
  const mod = await loadZplRendererModule()

  if (mod.getApi) {
    return mod.getApi()
  }

  if (mod.ready) {
    return (await mod.ready).api
  }

  throw new Error('ZPL renderer API is unavailable')
}
