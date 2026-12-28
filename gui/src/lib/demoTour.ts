/**
 * What the click-by-click tour of the public demo points at.
 *
 * The next click is worked out from what is on the screen rather than counted, so the tour
 * still points the right way after someone goes back, closes the handset or explores first.
 * The sample records it names come from deployment/demo/seed.py.
 */
const PRODUCT = 'MUG-BLU-350'
const QUANTITY = '24'
const PRINTER = 'PRINTER-1'

/** Facts picked up along the way: the pallet number is only known once its label is printed. */
export type TourNotes = {
  /** The visitor's own purchase order, from Web/demo.py. */
  order?: string
  searched?: boolean
  pallet?: string
  received?: boolean
}

export type TourHint = {
  text: string
  /** Null when there is nothing to point at yet, such as while a page loads. */
  target: HTMLElement | null
  /** Something to type into the target, which must be an input. */
  value?: string
  /** Nothing to click: the visitor reads, then chooses Next. */
  read?: boolean
  notes?: TourNotes
}

export type TourStep = {
  title: string
  /** The next click, or 'done' to move on by itself. */
  next: (notes: TourNotes) => TourHint | 'done'
}

const words = (element: Element | null | undefined) => element?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
const buttons = (root: ParentNode) => [...root.querySelectorAll<HTMLButtonElement>('button')]
const onPage = (name: string) => window.location.hash.split('?')[0] === `#/pages/${name}`
const pageSetting = (name: string) => new URLSearchParams(window.location.hash.split('?')[1]).get(name)
const waiting = (text = 'One moment.'): TourHint => ({ text, target: null })
const read = (text: string, target: HTMLElement | null = null): TourHint => ({ text, target, read: true })
const table = () => document.querySelector<HTMLElement>('[data-page-canvas] table')

const MENU = 'nav[aria-label="Primary navigation"]'
const menuItems = () => [...document.querySelectorAll<HTMLElement>(MENU)].flatMap(buttons)
const menuPage = (page: string) =>
  menuItems().find(item => !item.hasAttribute('aria-expanded') && words(item) === page) ?? null

const searchBox = () => document.querySelector<HTMLInputElement>('input[aria-label="Search pages"]')

/** While there is something in the search box, the menu only shows the pages that match it. */
function clearSearchHint(): TourHint | null {
  const box = searchBox()
  if (!box?.value) return null
  const target = buttons(box.parentElement!).find(button => words(button) === 'Clear') ?? null
  return { text: 'Clear the search to see the whole menu again.', target }
}

function menuHint(folders: string[], page: string): TourHint {
  const clear = clearSearchHint()
  if (clear) return clear
  const items = menuItems()
  for (const folder of folders) {
    const button = items.find(item => item.hasAttribute('aria-expanded') && words(item) === folder)
    if (!button) return waiting(`Find ${folder} in the menu on the left.`)
    if (button.getAttribute('aria-expanded') === 'false') {
      return { text: `To get to ${page}, open ${folder} in the menu.`, target: button }
    }
  }
  return { text: `Choose ${page}.`, target: menuPage(page) }
}

/** Walks through a column's filter. Null once the page is filtered by the value. */
function filterHint(column: string, value: string, reason: string): TourHint | null {
  if (pageSetting('filters')?.includes(value)) return null
  const menu = document.querySelector(`[role="dialog"][aria-label="Filter ${column}"]`)
  if (menu) {
    const target = menu.querySelector('input')
    if (target?.value.trim() !== value) return { text: 'Enter what to look for.', target, value }
    return { text: 'Choose Apply.', target: buttons(menu).find(button => words(button) === 'Apply') ?? null }
  }
  const headings = [...document.querySelectorAll('[data-page-canvas] th')]
  const target = headings.find(heading => words(heading).startsWith(column))?.querySelector('button') ?? null
  return target ? { text: `${reason} Open the filter beside ${column}.`, target } : waiting()
}

/** A button for the selected row. On a narrow page these are kept in a menu called Actions. */
function rowActionHint(label: string, text: string): TourHint | null {
  const shown = buttons(document).filter(button => !button.closest('[aria-hidden="true"]'))
  const target = shown.find(button => words(button) === label)
  if (target) return { text: `${text} Choose ${label}.`, target }
  const actions = shown.find(button => button.getAttribute('aria-haspopup') === 'menu' && words(button) === 'Actions')
  return actions ? { text: `${text} Open Actions.`, target: actions } : null
}

const purchaseOrdersHint = () => menuHint(['Inbound', 'Receiving'], 'Purchase Orders')

/** The visitor's order in the list. A hint instead when it cannot be seen yet. */
function findOrder(order: string): { link: HTMLElement; row: HTMLTableRowElement } | TourHint {
  if (!onPage('purchase_orders')) return purchaseOrdersHint()
  const links = [...document.querySelectorAll<HTMLElement>('[data-page-canvas] tbody a')]
  const link = links.find(item => words(item) === order)
  if (link) return { link, row: link.closest('tr')! }
  return filterHint('Purchase Order', order, `Find ${order}.`) ?? waiting()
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

const closeHandsetButton = () => document.querySelector<HTMLElement>('button[title="Close Virtual Handset"]')

function openHandsetHint(): TourHint {
  const maximize = document.querySelector<HTMLElement>('button[title="Maximize"]')
  if (maximize) return { text: 'Open the handset window again.', target: maximize }
  return {
    text: 'Open the virtual handset.',
    target: document.querySelector<HTMLElement>('button[title="Open Virtual Handset"]'),
  }
}

/** Walks the handset menu to a process. `inside` says that the process is already open. */
function processHint(screen: HandsetScreen, path: string[], inside: boolean): TourHint | null {
  if (inside) return null
  for (const label of [...path].reverse()) {
    const target = screen.button(label)
    // "Receive" is also on the first menu, where it does not lead to receiving.
    if (target && !(screen.title === 'Menu' && label !== path[0])) {
      const goal = path[path.length - 1]
      return { text: label === goal ? `Choose ${label}.` : `To get to ${goal}, choose ${label}.`, target }
    }
  }
  const back = screen.button('Back') ?? screen.button('No') ?? screen.button('Continue')
  return { text: 'Go back to the handset menu.', target: back }
}

function typeHint(screen: HandsetScreen, text: string, value: string): TourHint {
  if (screen.input?.value.trim() === value) return { text: 'Choose Continue.', target: screen.button('Continue') }
  return { text, target: screen.input, value }
}

const continueHint = (screen: HandsetScreen, text: string): TourHint => ({ text, target: screen.button('Continue') })

function receiveHint({ order }: TourNotes): TourHint {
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
  if (/receipt recorded/i.test(prompt)) {
    return { ...continueHint(screen, 'The mugs are now in stock. Choose Continue.'), notes: { received: true } }
  }
  if (/close PO/i.test(prompt)) {
    return { text: 'Everything on the order has arrived. Choose Yes to close it.', target: screen.button('Yes') }
  }
  if (/PO \S+ closed/i.test(prompt)) return continueHint(screen, 'The order is finished. Choose Continue.')
  if (/PO Reference/i.test(prompt)) {
    if (!order) return waiting()
    return typeHint(screen, 'Your team would scan the barcode on the worksheet. Here, enter the order.', order)
  }
  if (/Product Code/i.test(prompt)) {
    return typeHint(screen, 'Next they would scan the product. Enter the one that has arrived.', PRODUCT)
  }
  if (/Enter Quantity/i.test(prompt)) return typeHint(screen, 'Enter how many you counted.', QUANTITY)
  if (/Scan Container/i.test(prompt)) {
    return {
      text: 'The mugs need a pallet. Print a label for a new one.',
      target: screen.button('Print New Container Label'),
    }
  }
  if (/Scan printer/i.test(prompt)) return typeHint(screen, 'Enter the printer for the label.', PRINTER)
  return waiting()
}

function putAwayHint({ pallet }: TourNotes): TourHint {
  const screen = readHandset()
  if (!screen) return openHandsetHint()
  const menu = processHint(screen, ['Inbound', 'Put Away', 'Move LP'], screen.title === 'Move Licence Plate')
  if (menu) return menu

  const { prompt } = screen
  if (screen.isError) return continueHint(screen, 'Read the message, then choose Continue.')
  if (/Container ID/i.test(prompt)) {
    if (pallet) return typeHint(screen, 'Enter the pallet you just labelled.', pallet)
    return { text: 'Enter the number of the pallet you received.', target: screen.input }
  }
  if (/New Location/i.test(prompt)) {
    const suggested = /Suggested: ([^)\s]+)/.exec(prompt)?.[1]
    if (suggested) {
      return typeHint(
        screen,
        'The system suggests where to put it. Suggestions come from Putaway Rules, which you can configure to suit your warehouse. This rule looks for an empty space in reserve storage. Enter the location.',
        suggested
      )
    }
    return { text: 'Enter a rack location, such as D08D02.', target: screen.input }
  }
  if (screen.button('Continue')) return continueHint(screen, 'Choose Continue.')
  return waiting()
}

const handsetSays = (pattern: RegExp) => pattern.test(readHandset()?.prompt ?? '')

export const TOUR_STEPS: TourStep[] = [
  {
    title: 'Welcome',
    next: () =>
      read(
        'To start, we will run through the basics: receiving a delivery and putting it away. More advanced workflows will be shown later.'
      ),
  },
  {
    title: 'Find your way around',
    next: () =>
      read(
        'Every page is in this menu, grouped by the job it is for. Inbound is for deliveries, Pick is for customer orders and Stock is for what you hold. Open a group to see its pages.',
        document.querySelector<HTMLElement>(MENU)
      ),
  },
  {
    title: 'Search for a page',
    next: ({ searched }) => {
      if (searched && onPage('purchase_orders')) return clearSearchHint() ?? 'done'
      const target = searchBox()
      const found = target?.value.trim().toLowerCase() === 'purchase orders' ? menuPage('Purchase Orders') : null
      if (found)
        return { text: 'The menu now shows only what matches. Choose it.', target: found, notes: { searched: true } }
      return { text: 'If you know the page you want, search for it by name.', target, value: 'Purchase Orders' }
    },
  },
  {
    title: 'Filter the list',
    next: ({ order }) => {
      if (!order) return waiting()
      if (!onPage('purchase_orders')) return purchaseOrdersHint()
      return (
        filterHint(
          'Purchase Order',
          order,
          `These are the orders you have placed with suppliers. We have added ${order} for you to receive. Every column can be filtered.`
        ) ??
        read(
          'Only your order is left. You can filter several columns at once, and save the result as a view to use again.',
          table()
        )
      )
    },
  },
  {
    title: 'Look at the purchase order',
    next: ({ order }) => {
      if (!order) return waiting()
      if (onPage('purchase_order_lines') && pageSetting('po_number') === order) {
        return read(
          'Each line is a product on the order, with how many you expect and how many have arrived. This order is for 24 blue mugs, and none have arrived yet.',
          table()
        )
      }
      const found = findOrder(order)
      return 'link' in found ? { text: `Open ${order} to see what is on it.`, target: found.link } : found
    },
  },
  {
    title: 'See the receiving worksheet',
    next: ({ order }) => {
      if (!order) return waiting()
      if (onPage('po_receiving_worksheet')) {
        return read(
          'Goods in can print this and check the delivery against it. The barcode is the order number, so a scanner can read it.',
          document.querySelector<HTMLElement>('[data-page-canvas] iframe')
        )
      }
      const found = findOrder(order)
      if (!('link' in found)) return found
      const selected = found.row.classList.contains('bg-indigo-50')
      const print = rowActionHint('Print Receiving Worksheet', 'You can now choose what to do with the order.')
      if (selected && print) return print
      // The order number is a link, so point at a part of the row that selects it.
      const target = [...found.row.cells].find(cell => !cell.querySelector('a') && words(cell).length > 3) ?? found.row
      return { text: `Click the row for ${order} to select it.`, target }
    },
  },
  {
    title: 'Desktop and handset',
    next: () =>
      read(
        'There are two interfaces. The desktop, which you are using now, is for planning and managing the work. The handset is for doing it on the shop floor: receiving, putting away and picking.',
        closeHandsetButton() ?? document.querySelector<HTMLElement>('button[title="Open Virtual Handset"]')
      ),
  },
  {
    title: 'The virtual handset',
    next: () =>
      readHandset()
        ? read(
            'This emulates a handheld scanner. On the shop floor your team would use a real one and scan barcodes, so they would not type all this in. You only need to type here because there is nothing to scan.',
            document.querySelector<HTMLElement>('[aria-label="Handset terminal"]')
          )
        : openHandsetHint(),
  },
  {
    title: 'Receive the delivery',
    next: notes => {
      const screen = readHandset()
      if (notes.received && (!screen || /PO Reference/i.test(screen.prompt))) return 'done'
      return receiveHint(notes)
    },
  },
  {
    title: 'Find it awaiting putaway',
    next: ({ pallet }) => {
      const close = closeHandsetButton()
      if (close) {
        return {
          text: 'The mugs are in the receiving area. Close the handset to find them on the desktop.',
          target: close,
        }
      }
      if (!onPage('stock_for_putaway')) return menuHint(['Inbound', 'Putaway'], 'Stock Awaiting Putaway')
      if (!pallet) return read('Everything received but not yet put away waits on this list.', table())
      return (
        filterHint(
          'Container / LPN',
          pallet,
          'This lists everything received but not yet put away. Find your pallet.'
        ) ??
        read(
          'Here is the pallet you received, in the receiving area, INB. It stays on this list until someone puts it away.',
          table()
        )
      )
    },
  },
  {
    title: 'Put it away',
    next: notes => (handsetSays(/container moved/i) ? 'done' : putAwayHint(notes)),
  },
  {
    title: 'Every movement is recorded',
    next: () => {
      const close = closeHandsetButton()
      if (close) {
        const left = onPage('stock_for_putaway') ? ', so it has left this list' : ''
        return { text: `The pallet is on the rack${left}. Close the handset.`, target: close }
      }
      if (!onPage('itl')) return menuHint(['Stock', 'Inventory'], 'Inventory Transactions')
      return read(
        'Your receipt and your move are near the top. Each row shows what moved, from where, to where and when.',
        table()
      )
    },
  },
]
