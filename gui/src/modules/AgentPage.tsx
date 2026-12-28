import React, { useEffect, useRef, useState } from 'react'
import { Bot, Check, CircleAlert, History, Search, Send, Square, Trash2, X } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { agentChat, useAgentChat, type Approval, type Chat, type ChatItem, type SavedChat } from '../lib/agentChat'
import type { PageConfig } from '../lib/api'

const primary =
  'inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50'
const secondary =
  'inline-flex items-center justify-center gap-2 rounded-lg border bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50'

const tools: Record<string, string> = {
  find: 'Searched for',
  describe: 'Looked at',
  read: 'Read',
  lookup: 'Looked up',
  guide: 'Read the guide',
  prepare: 'Prepared a change on',
  handset: 'Found handset process',
  ask: 'Asked',
  find_api: 'Searched the API for',
  call_api: 'Used the API',
  schema: 'Looked at the database structure of',
  query: 'Queried the database',
  code: 'Looked in the code for',
}
const outcomes = { done: 'Done', declined: 'Not approved', failed: 'Not done', unknown: 'Check this', opened: 'Opened' }

/** Answers can repeat text from warehouse records, so only links inside this application work and no image is loaded. */
export function Answer({ children }: { children: string }) {
  return (
    <div className="space-y-2 break-words text-sm leading-relaxed text-slate-800 [&_code]:rounded [&_code]:bg-slate-100 [&_code]:px-1 [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children: label }) =>
            href?.startsWith('#/pages/') ? (
              <a href={href} className="font-medium text-indigo-600 hover:underline">
                {label}
              </a>
            ) : (
              <span>{label}</span>
            ),
          img: ({ alt }) => <span>{alt}</span>,
          table: ({ children: rows }) => (
            <div className="overflow-x-auto rounded-lg border">
              <table className="w-full text-left text-xs">{rows}</table>
            </div>
          ),
          th: ({ children: cell }) => <th className="whitespace-nowrap bg-slate-50 px-3 py-2 font-medium">{cell}</th>,
          td: ({ children: cell }) => <td className="border-t px-3 py-2">{cell}</td>,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}

function ApprovalCard({
  approval,
  onApprove,
  onDecline,
}: {
  approval: Approval
  onApprove: (always?: boolean) => void
  onDecline: () => void
}) {
  const change = approval.kind === 'change'
  return (
    <section aria-label="Approval needed" className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm">
      <h2 className="font-semibold text-slate-900">{approval.action}</h2>
      {approval.agent && <p className="text-xs text-slate-600">Asked by {approval.agent}</p>}
      {approval.title && <p className="text-xs text-slate-600">Page: {approval.title}</p>}
      {approval.confirm && <p className="mt-1 text-slate-700">{approval.confirm}</p>}
      {!change && (
        <p className="mt-1 text-slate-700">The handset opens here. You answer its prompts and do the scans.</p>
      )}
      {!!Object.keys(approval.params || {}).length && (
        <p className="mt-1 text-xs text-slate-600">
          {Object.entries(approval.params!)
            .map(([key, value]) => `${key.replace(/_/g, ' ')}: ${value}`)
            .join(' · ')}
        </p>
      )}
      {!!approval.details?.length && (
        <dl className="mt-3 max-h-72 divide-y overflow-auto rounded-lg border bg-white">
          {approval.details.map((item, index) => (
            <div key={index} className="flex flex-wrap gap-x-3 px-3 py-1.5">
              <dt className="w-40 shrink-0 text-slate-500">{item.label}</dt>
              <dd className="min-w-0 flex-1 break-words text-slate-900">
                {item.before && <s className="mr-2 text-slate-400">{item.before}</s>}
                <span className={item.from_assistant ? 'font-semibold' : ''}>{item.value || 'Empty'}</span>
                {item.from_assistant && (
                  <span className="ml-2 text-xs text-indigo-600">Filled in by the assistant</span>
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {!!approval.rows?.length && (
        <div className="mt-3 max-h-72 overflow-auto rounded-lg border bg-white">
          <table className="w-full text-left text-xs">
            <thead>
              <tr>
                {approval.columns?.map((column, index) => (
                  <th key={index} className="bg-slate-50 px-3 py-2 font-medium">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {approval.rows.map((row, index) => (
                <tr key={index}>
                  {row.map((cell, column) => (
                    <td key={column} className="border-t px-3 py-2">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {approval.stock && <p className="mt-3 text-slate-700">This can affect stock or warehouse work.</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className={primary} onClick={() => onApprove()}>
          {change ? 'Allow once' : approval.action}
        </button>
        {approval.always && (
          <button type="button" className={secondary} onClick={() => onApprove(true)}>
            Always allow in this chat
          </button>
        )}
        <button type="button" className={secondary} onClick={onDecline}>
          Do not do this
        </button>
      </div>
      {approval.always && (
        <p className="mt-2 text-xs text-slate-600">
          Always allow covers {approval.always.about}, until you start a new chat or reload.
        </p>
      )}
    </section>
  )
}

function Item({ item }: { item: ChatItem }) {
  if (item.agent && item.kind !== 'decision')
    return (
      <div className="ml-3 space-y-1 border-l-2 border-indigo-200 pl-3">
        <div className="text-xs font-medium text-indigo-700">
          {item.kind === 'user' ? `Asked ${item.agent}` : item.agent}
        </div>
        {item.kind === 'user' ? (
          <p className="whitespace-pre-wrap break-words text-sm text-slate-600">{item.text}</p>
        ) : (
          <Item item={{ ...item, agent: undefined }} />
        )}
      </div>
    )
  if (item.kind === 'user')
    return (
      <div className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-2xl bg-indigo-600 px-4 py-2 text-sm text-white">
        {item.text}
      </div>
    )
  if (item.kind === 'assistant') return <Answer>{item.text}</Answer>
  if (item.kind === 'activity')
    return (
      <ul className="space-y-0.5 text-xs text-slate-500">
        {item.items.map((entry, index) => (
          <li key={index} className="flex items-center gap-1.5">
            {entry.failed ? <CircleAlert className="h-3 w-3" /> : <Search className="h-3 w-3" />}
            {tools[entry.tool] || entry.tool} {entry.about.replace(/_/g, ' ')}
            {entry.failed && ' (did not work)'}
          </li>
        ))}
      </ul>
    )
  const good = item.outcome === 'done' || item.outcome === 'opened'
  return (
    <div className="flex items-start gap-2 rounded-lg border bg-white px-3 py-2 text-sm">
      {good ? (
        <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
      ) : (
        <X className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
      )}
      <div className="min-w-0 break-words">
        <span className="font-medium">
          {outcomes[item.outcome]}: {item.action}
        </span>
        {item.details && <div className="text-xs text-slate-500">{item.details}</div>}
        {item.message && <div className="whitespace-pre-wrap text-slate-600">{item.message}</div>}
      </div>
    </div>
  )
}

const providerOf = (model: string) => (model === 'openai' ? 'OpenAI' : 'Google')
const SLOW_SECONDS = 10

/** Says how long the current step has taken, so a slow provider does not look like a page that has stopped. */
function Progress({ chat }: { chat: Chat }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [chat.since])
  if (chat.busy === 'changing') return <p className="text-sm text-slate-500">Making the change…</p>
  const seconds = Math.max(0, Math.floor((now - chat.since) / 1000))
  return (
    <p className="text-sm text-slate-500">
      {chat.helper ? `${chat.helper} is working…` : 'Working…'}
      {seconds >= SLOW_SECONDS && (
        <span aria-live="off">
          {' '}
          {chat.helper ? 'The AI provider' : providerOf(chat.model)} is slow to answer ({seconds} seconds). You can
          wait, or stop and choose another model.
        </span>
      )}
    </p>
  )
}

/** The signed-in user's own earlier conversations with this agent. */
function Earlier({ agent, onClose }: { agent: ReturnType<typeof agentChat>; onClose: () => void }) {
  const [chats, setChats] = useState<SavedChat[]>()
  const [error, setError] = useState('')
  const attempt = async (work: () => Promise<unknown>) => {
    setError('')
    try {
      await work()
      return true
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Something went wrong.')
      return false
    }
  }
  const load = () => attempt(async () => setChats(await agent.saved()))
  useEffect(() => void load(), [agent])
  return (
    <section aria-label="Earlier chats" className="mb-2 max-h-64 overflow-y-auto rounded-xl border bg-white text-sm">
      {error && <p className="px-3 py-2 text-red-700">{error}</p>}
      {!chats && !error && <p className="px-3 py-2 text-slate-500">Loading…</p>}
      {chats?.length === 0 && <p className="px-3 py-2 text-slate-500">No earlier chats.</p>}
      {chats?.map(chat => (
        <div key={chat.id} className="flex items-center gap-2 border-b px-3 py-1.5 last:border-0">
          <button
            type="button"
            className="min-w-0 flex-1 text-left hover:text-indigo-700"
            onClick={async () => (await attempt(() => agent.openSaved(chat))) && onClose()}
          >
            <div className="truncate font-medium">{chat.title}</div>
            <div className="text-xs text-slate-500">
              {new Date(chat.updated_at).toLocaleString()}
              {chat.asked_by && ` · Asked by ${chat.asked_by}`}
              {Object.values(chat.params).map(value => ` · ${value}`)}
            </div>
          </button>
          <button
            type="button"
            aria-label={`Delete ${chat.title}`}
            className="p-1 text-slate-400 hover:text-red-600"
            onClick={async () => (await attempt(() => agent.removeSaved(chat.id))) && load()}
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      ))}
    </section>
  )
}

export default function AgentPage({
  pageName,
  urlParams,
  pageConfig,
  onStartProcess,
}: {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
  onStartProcess?: (installId: number) => void
}) {
  const settings = pageConfig.config.agent || {}
  const examples: string[] = settings.examples || []
  // Only the page's own parameters: other values in the address do not make a different conversation.
  const declared = Object.keys(pageConfig.config.parameters || {})
  const agent = agentChat(
    pageName,
    Object.fromEntries(declared.flatMap(key => (urlParams.get(key) ? [[key, urlParams.get(key)!]] : [])))
  )
  agent.title = pageConfig.config.header?.title || ''
  const chat = useAgentChat(agent)
  const model = settings.model || chat.model
  const [text, setText] = useState('')
  const [earlier, setEarlier] = useState(false)
  useEffect(() => void agent.start(), [agent])
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [chat.items, chat.approval, chat.busy])

  const submit = () => {
    if (chat.busy || !text.trim()) return
    void agent.send(text)
    setText('')
  }

  return (
    <div className="mx-auto flex h-full max-w-4xl flex-col">
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-1 pb-4" role="log" aria-live="polite">
        {!chat.items.length && (
          <div className="space-y-4 py-8">
            <div className="flex items-center gap-2 text-lg font-semibold text-slate-900">
              <Bot className="h-5 w-5" /> What do you need{settings.can_change ? ' done' : ' to know'}?
            </div>
            <p className="text-sm text-slate-600">
              {settings.can_change
                ? 'The assistant uses the same pages you can open. It asks you before it changes anything, unless you allow it to carry on.'
                : 'The assistant reads the same pages you can open. It cannot change anything.'}
            </p>
            <div className="flex flex-wrap gap-2">
              {examples.map(example => (
                <button key={example} type="button" className={secondary} onClick={() => setText(example)}>
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        {chat.items.map((item, index) => (
          <Item key={index} item={item} />
        ))}
        {chat.approval && (
          <ApprovalCard
            approval={chat.approval}
            onApprove={always => void agent.approve(id => onStartProcess?.(id), always)}
            onDecline={() => void agent.decline()}
          />
        )}
        {chat.busy && <Progress chat={{ ...chat, model }} />}
        {chat.error && (
          <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            <p>{chat.error}</p>
            <button type="button" className={`mt-2 ${secondary}`} onClick={() => void agent.retry()}>
              Try again
            </button>
          </div>
        )}
        <div ref={end} />
      </div>
      {!!chat.allowed.length && (
        <ul aria-label="Allowed in this chat" className="mb-2 space-y-1 text-xs text-slate-600">
          {chat.allowed.map(item => (
            <li key={`${item.page} ${item.key}`} className="flex flex-wrap items-center gap-2">
              <Check className="h-3 w-3 shrink-0 text-emerald-600" />
              <span className="min-w-0 break-words">
                Allowed without asking{item.agent && ` for ${item.agent}`}: {item.about}
              </span>
              <button
                type="button"
                className="font-medium text-indigo-600 hover:underline"
                onClick={() => agent.askAgain(item)}
              >
                Ask again
              </button>
            </li>
          ))}
        </ul>
      )}
      {earlier && <Earlier agent={agent} onClose={() => setEarlier(false)} />}
      <form
        className="rounded-xl border bg-white p-2"
        onSubmit={event => {
          event.preventDefault()
          submit()
        }}
      >
        <textarea
          aria-label="Message"
          className="w-full resize-none border-0 bg-transparent px-2 py-1 text-sm outline-none focus:ring-0"
          rows={2}
          maxLength={8000}
          placeholder="Ask a question or say what you want done"
          value={text}
          onChange={event => setText(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              submit()
            }
          }}
        />
        <div className="flex flex-wrap items-center gap-2">
          {!settings.model && (
            <select
              aria-label="Model"
              className="rounded-lg border bg-white py-1 pl-2 pr-7 text-xs text-slate-600"
              value={chat.model}
              onChange={event => agent.setModel(event.target.value)}
            >
              <option value="gemini-3.1-flash-lite">Gemini 3.1 Flash-Lite</option>
              <option value="gemini-3.5-flash-lite">Gemini 3.5 Flash-Lite</option>
              <option value="gpt-6-luna">GPT-6 Luna</option>
              <option value="openai">OpenAI · server default</option>
            </select>
          )}
          {chat.usage && (
            <span className="text-xs text-slate-500">
              {chat.usage.used.toLocaleString()} of {chat.usage.limit.toLocaleString()} tokens
            </span>
          )}
          {chat.unsaved && <span className="text-xs text-amber-700">This chat could not be saved.</span>}
          <div className="ml-auto flex gap-2">
            <button
              type="button"
              className={secondary}
              aria-expanded={earlier}
              disabled={!!chat.busy}
              onClick={() => setEarlier(!earlier)}
            >
              <History className="h-4 w-4" /> Earlier chats
            </button>
            {!!chat.items.length && (
              <button type="button" className={secondary} disabled={chat.busy === 'changing'} onClick={agent.restart}>
                New chat
              </button>
            )}
            {chat.busy ? (
              <button type="button" className={secondary} onClick={agent.stop}>
                <Square className="h-4 w-4" /> Stop
              </button>
            ) : (
              <button type="submit" className={primary} disabled={!text.trim()}>
                <Send className="h-4 w-4" /> Send
              </button>
            )}
          </div>
        </div>
      </form>
      <p className="px-2 pt-1 text-xs text-slate-500">
        What you type and the page data it reads are sent to {providerOf(model)}. Administrators can read conversations.
      </p>
    </div>
  )
}
