import { useSyncExternalStore } from 'react'

import { http, HttpError } from './http'

export type Approval = {
  /** The agent asking, when it is not the one the user is talking to. */
  agent?: string
  kind: 'change' | 'handset'
  action: string
  token?: string
  process?: number
  page?: string
  title?: string
  params?: Record<string, string>
  details?: { label: string; value: string; before?: string; from_assistant?: boolean }[]
  columns?: string[]
  rows?: string[][]
  stock?: boolean
  confirm?: string
  /** What the user may allow for the rest of the chat. Left out when each one must be asked about. */
  always?: { key: string; about: string }
}
/** A kind of change the user has allowed without asking, for one agent in this chat. */
export type Allowed = { page: string; agent: string; key: string; about: string }
type Activity = { tool: string; about: string; failed: boolean }
type Asking = { agent: string; title: string; message: string }
/** `agent` marks what another agent said or did, shown to the user but not part of this agent's own conversation. */
export type ChatItem = { agent?: string } & (
  | { kind: 'user'; text: string }
  | { kind: 'assistant'; text: string }
  | { kind: 'activity'; items: Activity[] }
  | {
      kind: 'decision'
      action: string
      outcome: 'done' | 'declined' | 'failed' | 'unknown' | 'opened'
      message: string
      /** What was changed, when it was allowed earlier and no card was shown. */
      details?: string
      /** Shown once, and may be a secret, so it is not saved. */
      private?: boolean
    }
)
export type RunUsage = { used: number; limit: number }
type Step = {
  reply: string
  history: unknown[]
  activity: Activity[]
  approval: Approval | null
  asking?: Asking | null
  done: boolean
  run?: RunUsage
}
type Outcome = { done: boolean; message: string; private?: boolean; result?: unknown; next_page?: unknown }
export type Chat = {
  items: ChatItem[]
  approval: Approval | null
  busy: '' | 'thinking' | 'changing'
  since: number
  /** The other agent at work, if any. */
  helper?: string
  unsaved?: boolean
  allowed: Allowed[]
  error: string
  usage?: RunUsage
  model: string
}

// A mistake in the loop should stop well before the token limit does.
const MAX_STEPS = 60
const DEFAULT_MODEL = 'gemini-3.1-flash-lite'
const empty = (model = DEFAULT_MODEL): Chat => ({
  items: [],
  approval: null,
  busy: '',
  since: 0,
  allowed: [],
  error: '',
  model,
})

// crypto.randomUUID is unavailable on plain HTTP, which many warehouse networks use.
const newId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')

function describe(approval: Approval) {
  const { token: _token, always: _always, ...shown } = approval
  return shown
}

/** One line on what a change did, for a change made without showing its card. */
function summarise({ title, params, details, rows }: Approval) {
  const parts = [
    title,
    ...Object.entries(params || {}).map(([key, value]) => `${key.replace(/_/g, ' ')}: ${value}`),
    ...(details || [])
      .filter(item => item.from_assistant)
      .map(item => `${item.label}: ${item.before ? `${item.before} → ` : ''}${item.value || 'Empty'}`),
    ...(rows || []).map(row => row.filter(Boolean).join(', ')),
  ]
  const text = parts.filter(Boolean).join(' · ')
  return text.length > 600 ? `${text.slice(0, 600)}…` : text
}

/** What one agent remembers. The first is the one the user talks to; the others were asked by another agent. */
type Thread = {
  page: string
  title: string
  id: string
  items: ChatItem[]
  history: unknown[]
  decisions: unknown[]
  /** What was approved, or not, while this agent worked on the current question. */
  changes: { action: string; outcome: string; message: string }[]
}
type Saved = { thread: Thread; helpers: Record<string, Thread>; open: string[]; waiting: boolean }
export type SavedChat = {
  id: string
  title: string
  asked_by: string | null
  params: Record<string, string>
  updated_at: string
}

const newThread = (page: string, title = ''): Thread => ({
  page,
  title,
  id: newId(),
  items: [],
  history: [],
  decisions: [],
  changes: [],
})
const hidePrivate = (_key: string, value: any) =>
  value?.kind === 'decision' && value.private ? { ...value, message: 'Shown once and not saved.' } : value
const conversations = (page: string) => `/gui/page/${encodeURIComponent(page)}/agent/conversations`

/** One conversation with one agent page, and with any agents it asks for help. */
class AgentChat {
  private chat = empty()
  private thread: Thread
  /** Agents asked during this conversation, by the path that led to them, so each remembers what it was asked before. */
  private helpers: Record<string, Thread> = {}
  /** Paths of the agents at work now. The last one is working; the others wait for its answer. */
  private open: string[] = []
  private request: AbortController | undefined
  private listeners = new Set<() => void>()
  private saving: Promise<unknown> = Promise.resolve()
  private closed = false
  /** The page's own title, shown to people who open what another agent was asked. */
  title = ''
  private started = false
  private stopped = false

  constructor(
    private pageName: string,
    private params: Record<string, string>
  ) {
    this.thread = newThread(pageName)
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }
  current = () => this.chat

  private update(change: Partial<Chat>) {
    this.chat = { ...this.chat, ...change }
    this.listeners.forEach(listener => listener())
  }
  private get stack() {
    return [this.thread, ...this.open.map(key => this.helpers[key])]
  }
  private get active() {
    return this.stack[this.stack.length - 1]
  }

  /** Add to the conversation of the agent at work. The user also sees what other agents do, marked with their name. */
  private add(...items: ChatItem[]) {
    const active = this.active
    active.items = [...active.items, ...items]
    if (active !== this.thread)
      this.thread.items = [...this.thread.items, ...items.map(item => ({ ...item, agent: active.title }))]
    this.update({ items: this.thread.items })
  }

  setModel = (model: string) => this.update({ model })

  private reset(thread = newThread(this.pageName)) {
    this.request?.abort()
    this.thread = thread
    this.helpers = {}
    this.open = []
    this.started = true
    this.update({ ...empty(this.chat.model), usage: undefined, items: thread.items })
  }

  restart = () => {
    if (this.chat.busy !== 'changing') this.reset()
  }

  /** Stop for good, because someone else has signed in. */
  close = () => {
    this.closed = true
    this.request?.abort()
  }

  // --- Changes allowed without asking. Kept only while the page is loaded, never saved.

  private isAllowed(approval: Approval) {
    const { page } = this.active
    return !!approval.always && this.chat.allowed.some(item => item.page === page && item.key === approval.always!.key)
  }

  private disallow = (page: string, key?: string) =>
    this.update({ allowed: this.chat.allowed.filter(item => item.page !== page || item.key !== key) })

  askAgain = ({ page, key }: Allowed) => this.disallow(page, key)

  // --- Saved conversations

  /** Bring back the latest conversation the first time the page is opened. */
  start = async () => {
    if (this.started) return
    this.started = true
    try {
      const same = JSON.stringify(Object.entries(this.params).sort())
      const latest = (await this.saved()).find(
        chat => !chat.asked_by && JSON.stringify(Object.entries(chat.params).sort()) === same
      )
      if (latest && !this.chat.items.length && !this.chat.busy) await this.openSaved(latest, true)
    } catch {
      // Not having the old conversation must not get in the way of a new one.
    }
  }

  saved = async () => (await http.get<{ conversations: SavedChat[] }>(conversations(this.pageName))).conversations

  openSaved = async (chat: SavedChat, unlessUsed = false) => {
    if (this.chat.busy) return
    const { state } = await http.get<{ state: Saved }>(`${conversations(this.pageName)}/${chat.id}`)
    if (this.closed || this.chat.busy || (unlessUsed && this.chat.items.length)) return
    // Another agent goes on using the original, so carry on in a copy.
    this.reset(chat.asked_by ? { ...state.thread, id: newId() } : state.thread)
    this.helpers = state.helpers || {}
    this.open = (state.open || []).filter(key => this.helpers[key])
    if (state.waiting) {
      const note = 'Not approved. The page was closed before the user decided.'
      this.unwind(note)
      this.update({ error: 'The page was closed before you decided on the change. Nothing was done.' })
    } else if (this.open.length || this.thread.items[this.thread.items.length - 1]?.kind === 'user')
      this.update({ error: 'This stopped before it finished.' })
  }

  removeSaved = async (id: string) => {
    if (id === this.thread.id) {
      if (this.chat.busy) return
      const helpers = Object.values(this.helpers)
      this.reset()
      await this.saving
      await Promise.all(helpers.map(helper => http.delete(`${conversations(helper.page)}/${helper.id}`)))
    }
    await http.delete(`${conversations(this.pageName)}/${id}`)
  }

  private save() {
    if (this.closed || !this.thread.items.length) return
    const { thread, helpers, open, params } = this
    const title = (thread: Thread) => {
      const first = thread.items.find(item => item.kind === 'user')
      return first?.kind === 'user' ? first.text : ''
    }
    const waiting = !!this.chat.approval
    const bodies = [
      { thread, body: { title: title(thread), params, state: { thread, helpers, open, waiting } } },
      ...Object.entries(helpers).map(([key, helper]) => ({
        thread: helper,
        body: {
          title: title(helper),
          askedBy: this.helpers[JSON.stringify(JSON.parse(key).slice(0, -1))]?.title || this.title || this.pageName,
          state: { thread: helper, helpers: {}, open: [], waiting: false },
        },
      })),
    ].map(({ thread, body }) => ({
      url: `${conversations(thread.page)}/${thread.id}`,
      body: JSON.stringify(body, hidePrivate),
    }))
    // One at a time, so an older copy never replaces a newer one.
    this.saving = this.saving.then(async () => {
      for (const { url, body } of bodies) {
        if (this.closed) return
        try {
          await http.put(url, JSON.parse(body))
        } catch {
          if (this.thread === thread) this.update({ unsaved: true })
          return
        }
      }
      if (this.thread === thread) this.update({ unsaved: false })
    })
  }

  // --- Asking other agents

  /** Hand the work to another agent, which carries on from what it was asked before. */
  private ask({ agent, title, message }: Asking) {
    const key = JSON.stringify([...this.stack.map(thread => thread.page), agent])
    const helper = (this.helpers[key] ??= newThread(agent, title))
    helper.changes = []
    this.open = [...this.open, key]
    this.add({ kind: 'user', text: message })
  }

  /** Give the answer of the agent at work to the one that asked. */
  private answer(note?: string) {
    const helper = this.active
    this.open = this.open.slice(0, -1)
    const last = helper.items[helper.items.length - 1]
    const text = !note && last?.kind === 'assistant' ? last.text : ''
    const result = { agent: helper.page, answer: text, changes: helper.changes, ...(note ? { note } : {}) }
    const asker = this.active
    const asked = asker.history.map(entry => (entry as { name: string }).name).lastIndexOf('ask')
    asker.history = asker.history.map((entry, index) => (index === asked ? { ...(entry as object), result } : entry))
  }

  private unwind(note: string) {
    while (this.open.length) this.answer(note)
  }

  // --- Running

  private run = async () => {
    const controller = new AbortController()
    this.request = controller
    const runId = newId()
    this.started = true
    this.update({ error: '', usage: undefined })
    this.save()
    try {
      for (let step = 0; step < MAX_STEPS; step++) {
        const active = this.active
        const chain = this.stack.slice(0, -1).map(thread => thread.page)
        this.update({ busy: 'thinking', since: Date.now(), helper: active.title })
        const answer = await http.post<Step>(
          `/gui/page/${encodeURIComponent(active.page)}/agent/step`,
          {
            runId,
            conversationId: active.id,
            chain,
            params: chain.length ? {} : this.params,
            model: this.chat.model,
            timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
            messages: active.items.flatMap(item =>
              !item.agent && (item.kind === 'user' || item.kind === 'assistant')
                ? [{ role: item.kind, text: item.text }]
                : []
            ),
            history: active.history,
            decisions: active.decisions,
          },
          { signal: controller.signal }
        )
        if (controller.signal.aborted) return
        active.history = answer.history
        const items: ChatItem[] = []
        if (answer.reply) items.push({ kind: 'assistant', text: answer.reply })
        // A question to another agent is shown in full below, so it needs no line of its own.
        const activity = answer.activity.filter(entry => entry.tool !== 'ask' || entry.failed)
        if (activity.length) items.push({ kind: 'activity', items: activity })
        this.add(...items)
        this.update({ usage: answer.run, approval: answer.approval && { ...answer.approval, agent: active.title } })
        if (answer.approval) {
          if (!this.isAllowed(answer.approval)) return
          // Still part of this run, so the same limits on steps and tokens apply.
          const approval = this.chat.approval!
          this.update({ approval: null, busy: 'changing', since: Date.now() })
          await this.commit(approval, true)
          if (controller.signal.aborted) return
          continue
        }
        if (answer.asking) this.ask(answer.asking)
        else if (answer.done) {
          if (!this.open.length) return
          this.answer()
        }
      }
      this.update({ error: `Stopped after ${MAX_STEPS} steps. Ask for something smaller, or try again to carry on.` })
    } catch (error) {
      if (!controller.signal.aborted)
        this.update({ error: error instanceof Error ? error.message : 'Something went wrong.' })
    } finally {
      if (this.request === controller) {
        this.update({ busy: '' })
        this.save()
      }
    }
  }

  private decide(approval: Approval, item: Extract<ChatItem, { kind: 'decision' }>, outcome: Record<string, unknown>) {
    const active = this.active
    active.decisions = [...active.decisions, { asked: describe(approval), decision: item.outcome, ...outcome }]
    // Every agent waiting on this one is told, whatever the agent itself says it did.
    const change = { action: item.action, outcome: item.outcome, message: String(outcome.message ?? '') }
    this.stack.slice(1).forEach(thread => (thread.changes = [...thread.changes, change]))
    this.add(item)
  }

  send = (text: string) => {
    if (this.chat.busy || !text.trim()) return
    const waiting = this.chat.approval
    if (waiting) {
      this.update({ approval: null })
      const note = 'Not approved. The user sent a new message instead.'
      this.decide(waiting, { kind: 'decision', action: waiting.action, outcome: 'declined', message: '' }, { note })
    }
    this.unwind('Stopped before it finished. The user sent a new message instead.')
    this.add({ kind: 'user', text: text.trim() })
    return this.run()
  }

  /** Carry on after a problem, keeping what was already found. Nothing is changed without a new approval. */
  retry = () => {
    if (this.chat.busy || !this.chat.error) return
    return this.run()
  }

  stop = () => {
    this.request?.abort()
    // A change that has been sent is finished and recorded first, then nothing more is done.
    if (this.chat.busy === 'changing') this.stopped = true
    else this.update({ busy: '' })
  }

  decline = () => {
    const approval = this.chat.approval
    if (!approval || this.chat.busy) return
    this.update({ approval: null })
    this.decide(approval, { kind: 'decision', action: approval.action, outcome: 'declined', message: '' }, {})
    return this.run()
  }

  /** Send one approval and record what came of it. */
  private async commit(approval: Approval, always = false) {
    const { page, id } = this.active
    const item = {
      kind: 'decision' as const,
      action: approval.action,
      ...(always ? { details: summarise(approval) } : {}),
    }
    try {
      const result = await http.post<Outcome>(`/gui/page/${encodeURIComponent(page)}/agent/commit`, {
        token: approval.token,
        conversationId: id,
        action: approval.action,
        always,
      })
      // Something did not go as expected, so ask about the next one.
      if (!result.done) this.disallow(page, approval.always?.key)
      this.decide(
        approval,
        { ...item, outcome: result.done ? 'done' : 'failed', message: result.message, private: result.private },
        {
          message: result.private ? 'Shown to the user only.' : result.message,
          result: result.result,
          next_page: result.next_page,
        }
      )
    } catch (error) {
      // Refused before anything ran, or lost afterwards. Only the first is safe to call a failure.
      const refused = error instanceof HttpError && [400, 401, 403, 409].includes(error.status)
      const message = refused ? error.message : 'The result is not known. Check the record before trying again.'
      this.disallow(page, approval.always?.key)
      this.decide(approval, { ...item, outcome: refused ? 'failed' : 'unknown', message }, { message })
    }
  }

  /** ``always`` also allows the same kind of change, by the same agent, for the rest of this chat. */
  approve = async (startProcess: (id: number) => void, always = false) => {
    const approval = this.chat.approval
    if (!approval || this.chat.busy) return
    if (approval.kind === 'handset') {
      this.update({ approval: null })
      startProcess(approval.process!)
      const note = 'The handset is open. The user answers its prompts, so you cannot see what they did.'
      this.decide(approval, { kind: 'decision', action: approval.action, outcome: 'opened', message: '' }, { note })
      this.unwind(note)
      this.save()
      return
    }
    if (always && approval.always && !this.isAllowed(approval)) {
      const { page, title } = this.active
      this.update({ allowed: [...this.chat.allowed, { page, agent: title, ...approval.always }] })
    }
    // Take the approval away first, so a second click cannot send it again.
    this.stopped = false
    this.update({ approval: null, busy: 'changing', since: Date.now(), error: '' })
    await this.commit(approval)
    this.update({ busy: '' })
    if (this.stopped) return this.save()
    return this.run()
  }
}

// Held outside React so work carries on, and nothing is lost, while the user looks at another page.
// The server keeps a copy for this user only. Nothing is stored in the browser: a conversation contains warehouse data.
const chats = new Map<string, AgentChat>()
let owner: number | null | undefined

/** The conversation for a page. Opened from another record, the same agent starts a separate one. */
export function agentChat(pageName: string, params: Record<string, string> = {}) {
  const key = JSON.stringify([pageName, Object.entries(params).sort()])
  let chat = chats.get(key)
  if (!chat) chats.set(key, (chat = new AgentChat(pageName, params)))
  return chat
}

/** Never show one person's conversations to the next person who signs in. */
export function openChatsFor(userId: number | null) {
  if (owner != null && owner !== userId) {
    chats.forEach(chat => chat.close())
    chats.clear()
  }
  owner = userId
}

export const useAgentChat = (chat: AgentChat) => useSyncExternalStore(chat.subscribe, chat.current)
