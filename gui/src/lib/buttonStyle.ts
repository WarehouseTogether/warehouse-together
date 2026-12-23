/** The picker preview for a button that still uses the default theme colour. */
export const DEFAULT_BUTTON_COLOUR = '#ffffff'

type Rgb = { r: number; g: number; b: number }

function parseHexColour(value: string): Rgb | null {
  const hex = value.trim().replace(/^#/, '')
  if (![3, 4, 6, 8].includes(hex.length) || !/^[\da-f]+$/i.test(hex)) return null
  const expanded =
    hex.length <= 4
      ? hex
          .slice(0, 3)
          .split('')
          .map(channel => channel + channel)
          .join('')
      : hex.slice(0, 6)
  return {
    r: Number.parseInt(expanded.slice(0, 2), 16),
    g: Number.parseInt(expanded.slice(2, 4), 16),
    b: Number.parseInt(expanded.slice(4, 6), 16),
  }
}

function parseRgbColour(value: string): Rgb | null {
  const match = value.trim().match(/^rgba?\(\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*[, ]\s*([\d.]+)/i)
  if (!match) return null
  const channels = match.slice(1, 4).map(Number)
  if (channels.some(channel => !Number.isFinite(channel) || channel < 0 || channel > 255)) return null
  return { r: channels[0], g: channels[1], b: channels[2] }
}

function parseColour(value?: string): Rgb | null {
  if (!value) return null
  return parseHexColour(value) || parseRgbColour(value)
}

/** Return a valid value for an HTML colour input without changing config data. */
export function colourInputValue(value?: string): string {
  const rgb = parseColour(value)
  if (!rgb) return DEFAULT_BUTTON_COLOUR
  return `#${[rgb.r, rgb.g, rgb.b].map(channel => channel.toString(16).padStart(2, '0')).join('')}`
}

/** Pick a readable foreground for a configured button colour. */
export function getButtonTextColour(backgroundColour?: string): '#fff' | '#0f172a' {
  const rgb = parseColour(backgroundColour)
  if (!rgb) return '#fff'
  const channels = [rgb.r, rgb.g, rgb.b].map(channel => {
    const normalised = channel / 255
    return normalised <= 0.03928 ? normalised / 12.92 : ((normalised + 0.055) / 1.055) ** 2.4
  })
  const luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
  return luminance > 0.179 ? '#0f172a' : '#fff'
}
