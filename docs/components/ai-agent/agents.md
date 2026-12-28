# AI agents

An AI agent is a page you talk to. It finds and reads the pages you can open, and prepares changes for you to approve. Make one for each job, such as a returns desk or a stock helper, and control who can open it with page permissions, like any other page.

**Headless WMS**, in the **AI Agents** folder, is supplied. It can use every page its user can. Agents are optional and new, so try them on a test warehouse first.

## Set it up

1. Add a `google_api_key` or `openai_api_key` on the **Parameters** page, as for the [page designer](overview.md#set-it-up).
2. Administrators now see **Headless WMS** in the **AI Agents** folder. To let others use it, change its page permissions.
3. To make another agent, add a page of type **AI Agent**.

## Page settings

These go in the `agent` section of the page configuration. All are optional.

| Setting | What it does |
| --- | --- |
| `instructions` | What this agent is for, and local names for things. Up to 6,000 characters |
| `pages` | The only pages it may use. Leave it out for every page the user can open |
| `can_change` | `true` lets it prepare changes for approval. Otherwise it only reads |
| `can_open_handsets` | `true` lets it offer handset processes |
| `can_use_api` | `true` lets it read through the [API](#the-api-the-database-and-the-code), and with `can_change` prepare API calls for approval |
| `can_query` | `true` lets it run read-only SQL and look at the database structure. Administrators only |
| `can_read_code` | `true` lets it look at the application's source. Administrators only |
| `can_ask` | `true` lets it ask any other agent the user can open, or give a list of agent page names |
| `guides` | How to do particular jobs: `{"returns": {"description": "...", "text": "..."}}` |
| `examples` | Questions shown on an empty chat |
| `model` | Always use this model. Otherwise the user chooses |
| `token_limit` | Most tokens one request may use, if lower than `ai_run_token_limit` |

```json
{
  "type": "agent",
  "header": {"title": "Orders desk", "header_text": "Looks after customer orders, and puts them on hold."},
  "parameters": {"order_id": {"type": "string"}},
  "agent": {
    "instructions": "You look after customer orders.",
    "pages": ["order_headers", "order_hold"],
    "can_change": true
  }
}
```

Page parameters work as on other pages. If a link opens this page with an `order_id`, the agent knows which order you mean, and each order has its own chat.

## What agents can do

| Job | How it works |
| --- | --- |
| Find and read | Searches tables, forms, dashboards, widgets, reports, timelines and matrices, including pages you made |
| Change something | Prepares a button press on a form or table. Nothing happens until you approve it |
| Handset work | Offers to open a handset process. You answer its prompts and do the scans |
| Use the API | Finds an operation in the published API and calls it. Anything but a read needs your approval |
| Query the database | Looks up tables and runs one read-only `SELECT` at a time, for administrators |
| Check how something works | Searches and reads the application's source, for administrators |
| Ask another agent | Passes on a question or a job and uses the answer |

They cannot yet:

- use Administration pages. Open those yourself.
- press buttons on the packing bench, inspections, labels, process flows or the 3D warehouse. With `can_use_api` they use the API instead. Without it they give you a link.
- press buttons on timelines, or edit cells in a matrix.
- answer handset prompts, or see what you did on the handset.
- work without someone there to approve.

## The API, the database and the code

Headless WMS has all three. Other agents need the settings above.

- **API**: the operations in the published API, as you. Your own permissions apply, but the agent's `pages` list does not. Administration operations are left out. One call can cover many records, such as the priority of many tasks, so you approve it once.
- **Purpose-built screens**: an agent cannot press the buttons on screens such as the packing bench. It is shown the API operations that screen uses instead, read from the screen's own source.
- **Before it says no**: an agent that can use the API and make changes has to look there before it tells you something cannot be done.
- **SQL**: one `SELECT` at a time, up to 100 rows and 10 seconds, in a transaction that cannot change anything. Accounts, API keys, settings, agent chats and the agent log cannot be read. Page permissions do not apply to SQL, which is why it is for administrators.
- **Structure**: tables, views, columns, keys and allowed values, read from the live database, so your own tables are included.
- **Code**: the files under `Web`, `Handset_Server`, `Scheduler`, `gui/src` and `docs` that are on the server. Configuration files are left out.

What it reads in each of these is sent to your AI provider.

## Agents that ask each other

With `can_ask`, an agent sees the title and description of the other agents you can open, and can send one a message. You see the question, the work and the answer in the same chat.

- The other agent uses its own pages, instructions and settings, and never more than you can open yourself.
- Its changes still come to you for approval. The first agent is told what was approved and what happened.
- It remembers what it was asked earlier in the same chat.
- An agent can ask another, which can ask one more. None can ask an agent that is already waiting, so they cannot go round in circles.
- They all share the token limit of the request you made.

Give each agent a clear `header_text`, because that is how others decide whether to ask it.

## Approving a change

The card shows the button, the page, every value, which values the assistant filled in, and the rows affected. The server writes the card, not the AI model.

- **Allow once** makes this change only.
- **Always allow in this chat** makes it, and then the same button on the same page, or the same API operation, without asking. That covers any record and any values, so read the line under the buttons first. Each change is still checked, listed in the chat and logged.
- What you have allowed is shown above the message box. **Ask again** takes it back. It also ends when you start a new chat, reload the page or open an earlier chat, or if one of the changes does not work.
- It is not offered for a button whose page asks "are you sure?", or for API operations that delete.
- An approval works once, for you, for exactly what the card shows, and for 10 minutes.
- If the record or the page changes first, the approval is refused and nothing is done. API operations that act on something other than one record rely on their own checks.
- The page's own permissions, conditions and checks still apply.
- If the server cannot tell whether a change was made, it says so. Check the record before trying again.
- An agent cannot approve its own changes. It has no tool for it.

Changes are recorded against your name, like any other change you make. The stock transaction log does not yet show which ones came through an agent. The conversation log and the web server log do.

## Saved chats

Your last chat comes back when you open the page again. **Earlier chats** lists the others, including what other agents asked this one for you. Open one of those and you carry on in a copy.

Only you can open your chats. They are deleted after 30 days without use, or when you delete them. Deleting a chat does not delete the log described next.

## Finding out what went wrong

Administrators have **Agent Conversations**, in the same folder. It shows who asked what, which agent asked another, how each conversation ended, how many lookups failed and the slowest step. Open one to see every step: what was looked up, what came back and any error.

- **No answer** means a step never came back.
- **Stopped early** means the user stopped it, left, or closed the page.

`agent_log_days` on the **Parameters** page sets how many days the log and saved chats are kept. The default is 30. Set it to 0 to keep neither. The log holds messages and part of the data that was read, so treat it as warehouse data.

If the AI provider is slow, the chat says so after 10 seconds. A call with no reply is tried once more, after 40 seconds. Then the chat shows an error with **Try again**, which carries on from what was already found.

## What is sent to the provider

Unlike the page designer, agents send **real warehouse data**: your messages, the page descriptions they look up, and the rows and values they read. This can include customer names, addresses and employee records. Give access only to people who may share that data with your provider, and check the provider's terms.

Passwords on forms, provider keys and Administration pages are not sent. One-time messages, such as a new password, are shown to you once. They are not sent, logged or saved.

Text in your records could try to give an agent instructions. It is told to ignore them, links in its answers work only inside the application, and every change still needs you, unless you chose to always allow that kind. Read the card before you approve.

## Job guides

Short guides in `Web/page_system/agent_guides` tell every agent how to approach common jobs, such as a late order or a wave that is not moving. An agent sees each guide's description, and reads the whole guide only when it needs it. A guide of the same name in the page settings replaces the supplied one.

## Try agents with a real model

The automated tests use a stand-in for the provider. To see how a real model does, run the simulation. It builds a throwaway demo warehouse with its own database, sends real requests, and checks the results in that database. It never changes your own warehouse. It needs the PostgreSQL programs installed.

This costs nothing, and checks the simulation itself:

```bash
python -m tests.agent_sim --scripted
```

This **spends tokens with your provider**. Put the key in `WT_SIM_GOOGLE_API_KEY` or `WT_SIM_OPENAI_API_KEY` first, or add `--use-saved-key` to use the one saved in your warehouse:

```bash
python -m tests.agent_sim --only due_in_today hold_an_order
```

`--model` picks the model, `--repeat 3` shows whether results vary, and `--token-limit` caps each request. Full transcripts go in `output/agent-sim/reports`. Add a scenario in `tests/agent_sim/scenarios.py` when an agent gets something wrong.

## Where the code is

| File | Purpose |
| --- | --- |
| `Web/page_system/agents.py` | Page settings, tools, instructions and approvals |
| `Web/page_system/agent_sources.py` | The API description, SQL, database structure and code lookups |
| `Web/page_system/agent_log.py`, `agent_history.py` | The conversation log, and saved chats |
| `Web/page_system/routes/agents.py` | The `/gui/page/<name>/agent/...` routes |
| `Web/page_system/agent_guides/` | The job guides |
| `gui/src/lib/agentChat.ts` | The conversation, which carries on while you look at other pages |
| `gui/src/modules/AgentPage.tsx` | The screen and the approval card |
| `tests/agent_sim/` | The simulation |

The design borrows ideas, but no text or code, from the open source agents Goose, Codex, Cline and OpenHands.
