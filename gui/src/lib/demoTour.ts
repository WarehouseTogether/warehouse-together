/**
 * What the click-by-click tour of the public demo points at.
 *
 * The next click is worked out from what is on the screen rather than counted, so the tour
 * still points the right way after someone goes back, closes the handset or explores first.
 * The sample records it names come from deployment/demo/seed.py.
 */
const PURCHASE_ORDER = 'PO-10490'
const PRODUCT = 'MUG-BLU-350'
const QUANTITY = '24'
const PRINTER = 'PRINTER-1'

/** Facts picked up along the way: the pallet number is only known once its label is printed. */
export type TourNotes = { pallet?: string }

export type TourHint = {
  text: string
  /** Null when there is nothing to click yet, such as while a page loads. */
  target: HTMLElement | null
  /** Something to type into the target, which must be an input. */
  value?: string
  notes?: TourNotes
}

export type TourStep = {
  title: string
  /** The next click, or 'done' to move on by itself. */
  next: (notes: TourNotes) => TourHint | 'done'
  /** Nothing to click: the visitor reads, then chooses Next. */
  read?: boolean
}

const words = (element: Element | null | undefined) => element?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
const buttons = (root: ParentNode) => [...root.querySelectorAll<HTMLButtonElement>('button')]
const onPage = (name: string) => window.location.hash.split('?')[0] === `#/pages/${name}`
const waiting = (text: string): TourHint => ({ text, target: null })

function menuHint(folders: string[], page: string): TourHint {
  const items = [...document.querySelectorAll<HTMLElement>('nav[aria-label="Primary navigation"]')].flatMap(buttons)
  for (const folder of folders) {
    const button = items.find(item => item.hasAttribute('aria-expanded') && words(item) === folder)
    if (!button) return waiting(`Find ${folder} in the menu on the left.`)
    if (button.getAttribute('aria-expanded') === 'false') return { text: `Open ${folder} in the menu.`, target: button }
  }
  const target = items.find(item => !item.hasAttribute('aria-expanded') && words(item) === page) ?? null
  return { text: `Choose ${page}.`, target }
}

type HandsetScreen = {
  title: string
  prompt: string
  input: HTMLInputElement | null
  isError: boolean
  button: (label: string) => HTMLButtonElement | null
}

function readHandset(): HandsetScreen | null {
  const root = document.querySelector('[aria-label="Handset terminal"]')
  if (!root) return null
  const prompt = root.querySelector('[id$="-prompt"]')
  return {
    title: words(root.querySelector('h1')),
    prompt: words(prompt),
    input: root.querySelector<HTMLInputElement>('form input'),
    isError: prompt?.getAttribute('role') === 'alert',
    // Menu entries show a number in front of the name.
    button: label => buttons(root).find(button => words(button).replace(/^\d+\s*/, '') === label) ?? null,
  }
}

function openHandsetHint(): TourHint {
  const maximize = document.querySelector<HTMLElement>('button[title="Maximize"]')
  if (maximize) return { text: 'Open the handset window again.', target: maximize }
  return {
    text: 'Open the handset. It is the same screen your team would use on a scanner.',
    target: document.querySelector<HTMLElement>('button[title="Open Virtual Handset"]'),
  }
}

/** Walks the handset menu to a process. `inside` says that the process is already open. */
function processHint(screen: HandsetScreen, path: string[], inside: boolean): TourHint | null {
  if (inside) return null
  for (const label of [...path].reverse()) {
    const target = screen.button(label)
    // "Receive" is also on the first menu, where it does not lead to receiving.
    if (target && !(screen.title === 'Menu' && label !== path[0])) return { text: `Choose ${label}.`, target }
  }
  const back = screen.button('Back') ?? screen.button('No') ?? screen.button('Continue')
  return { text: 'Go back to the handset menu.', target: back }
}

function typeHint(screen: HandsetScreen, text: string, value: string): TourHint {
  if (screen.input?.value.trim() === value) return { text: 'Choose Continue.', target: screen.button('Continue') }
  return { text, target: screen.input, value }
}

const continueHint = (screen: HandsetScreen, text: string): TourHint => ({ text, target: screen.button('Continue') })

function receiveHint(): TourHint {
  const screen = readHandset()
  if (!screen) return openHandsetHint()
  const menu = processHint(screen, ['Inbound', 'Receive', 'PO Receive'], screen.title === 'Receive Purchase Order')
  if (menu) return menu

  const { prompt } = screen
  if (screen.isError) return continueHint(screen, 'Read the message, then choose Continue.')
  const printed = /Printed label for (\S+)/.exec(prompt)
  if (printed) {
    return {
      ...continueHint(screen, `The pallet label is ready: ${printed[1]}. Choose Continue.`),
      notes: { pallet: printed[1] },
    }
  }
  if (/PO Reference/i.test(prompt)) return typeHint(screen, 'Enter the purchase order.', PURCHASE_ORDER)
  if (/Product Code/i.test(prompt)) return typeHint(screen, 'Enter the product that has arrived.', PRODUCT)
  if (/Enter Quantity/i.test(prompt)) return typeHint(screen, 'Enter how many you counted.', QUANTITY)
  if (/Scan Container/i.test(prompt)) {
    return {
      text: 'The mugs need a pallet. Print a label for a new one.',
      target: screen.button('Print New Container Label'),
    }
  }
  if (/Scan printer/i.test(prompt)) return typeHint(screen, 'Enter the printer for the label.', PRINTER)
  if (screen.button('No')) return { text: 'Choose No to leave the order open.', target: screen.button('No') }
  return waiting('One moment.')
}

function putAwayHint({ pallet }: TourNotes): TourHint {
  const screen = readHandset()
  if (!screen) return openHandsetHint()
  if (/receipt recorded/i.test(screen.prompt)) return continueHint(screen, 'The delivery is in. Choose Continue.')
  const menu = processHint(screen, ['Inbound', 'Put Away', 'Move LP'], screen.title === 'Move License Plate')
  if (menu) return menu

  const { prompt } = screen
  if (screen.isError) return continueHint(screen, 'Read the message, then choose Continue.')
  if (/Container ID/i.test(prompt)) {
    if (pallet) return typeHint(screen, 'Enter the pallet you just labelled.', pallet)
    return { text: 'Enter the number of the pallet you received.', target: screen.input }
  }
  if (/New Location/i.test(prompt)) {
    const suggested = /Suggested: ([^)\s]+)/.exec(prompt)?.[1]
    if (suggested) return typeHint(screen, 'The system has found an empty space. Enter it.', suggested)
    return { text: 'Enter a rack location, such as D08D02.', target: screen.input }
  }
  if (screen.button('Continue')) return continueHint(screen, 'Choose Continue.')
  return waiting('One moment.')
}

const handsetSays = (pattern: RegExp) => pattern.test(readHandset()?.prompt ?? '')

export const TOUR_STEPS: TourStep[] = [
  {
    title: 'Open an order',
    next: () => {
      if (onPage('order_lines')) return 'done'
      if (!onPage('order_headers')) return menuHint(['Pick', 'Orders'], 'Orders')
      const target = document.querySelector<HTMLElement>('[data-page-canvas] tbody a[href*="/order_lines"]')
      return { text: 'These are the orders to send out. Open one.', target }
    },
  },
  {
    title: 'What the customer ordered',
    read: true,
    next: () => ({
      text: 'Each line is a product to pick, with how far it has got. Next, you will bring in stock to fill orders like this one.',
      target: document.querySelector<HTMLElement>('[data-page-canvas] table'),
    }),
  },
  {
    title: 'Receive a delivery',
    next: () => (handsetSays(/receipt recorded/i) ? 'done' : receiveHint()),
  },
  {
    title: 'Put it away',
    next: notes => (handsetSays(/container moved/i) ? 'done' : putAwayHint(notes)),
  },
  {
    title: 'See what you did',
    next: () => {
      const close = document.querySelector<HTMLElement>('button[title="Close Virtual Handset"]')
      if (close) return { text: 'The pallet is on the rack. Close the handset.', target: close }
      return onPage('itl') ? 'done' : menuHint(['Stock', 'Inventory'], 'Inventory Transactions')
    },
  },
  {
    title: 'Every movement is recorded',
    read: true,
    next: () => ({
      text: 'Your receipt and your move are near the top. Each row shows what moved, from where, to where and when.',
      target: document.querySelector<HTMLElement>('[data-page-canvas] table'),
    }),
  },
]
