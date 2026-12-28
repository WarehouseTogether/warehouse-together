# AI in Warehouse Together

Warehouse Together has two AI features: the **AI page designer**, described here, and [**AI agents**](agents.md), such as Headless WMS, which are pages that answer questions and prepare changes. Both are optional. Receiving, picking, packing, stock control and every other warehouse process work without them, and nothing is sent to an AI provider until someone uses one.

| Area | Uses AI today |
| --- | --- |
| Page designer | Yes, when an administrator asks for a change |
| AI agents: questions about warehouse data, and changes you approve | Yes, when someone sends a message |
| Warehouse processes, handsets and scheduled jobs | No |
| Allocation, waves, replenishment and labour planning | No. These use fixed rules |
| Writing handset processes | No |

## What the page designer does

An administrator opens a page in design mode, describes a change of up to 2,000 characters, and gets a draft. The designer can change tables, forms, dashboards, widgets, reports, labels and the other configurable page types. For built-in screens it can only change the header and which screen is shown.

1. The browser sends the request and page settings to the server.
2. The model can ask for read-only lookups, such as table columns, API details or how a similar page works. Each round of lookups is a separate model call.
3. The server checks the proposed change, including its SQL, links and actions. It rejects changes that break an action that worked before.
4. The change is saved as a draft and shown in the browser. If the page shows an error, the designer tries to repair it.
5. When the draft looks right, the designer makes one more call to review it.
6. The administrator reviews the changes and chooses **Push to live**. The model cannot publish.

Only users with the `admin` role can use it.

## Set it up

You supply your own provider key. Add it as a setting on the **Parameters** page.

| Setting | Where | Purpose |
| --- | --- | --- |
| `google_api_key` | Parameters | Needed for the Gemini models |
| `openai_api_key` | Parameters | Needed for the OpenAI models |
| `ai_run_token_limit` | Parameters | The most tokens one run may use. The default is 1,000,000 |
| `WT_PAGE_AI_MODEL` | `.env` | The model behind the **OpenAI · server default** choice. The default is `gpt-5.4-mini` |
| `WT_PAGE_AI_CONTEXT_TOKENS` | Server environment | Overrides the size of the model's context window. The supplied `compose.yaml` does not pass this one through |

The model list offers Gemini 3.1 Flash-Lite (the default), Gemini 3.5 Flash-Lite, GPT-6 Luna and OpenAI · server default. There is no Anthropic option. `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` appear in `.env.example`, but the application does not read them.

Keys are encrypted in the database with `SECRET_KEY`. The Parameters pages show the encrypted text, never the key. To change a key, type the new one over it. Enter the keys again after changing `SECRET_KEY` or restoring onto a server with a different one. Keys saved by an earlier release are encrypted when you upgrade, but backups made before then still contain them as ordinary text.

## What is sent to the provider

The panel lists what will be sent, and each group can be turned off under **Options**.

| Group | What it contains |
| --- | --- |
| Request | Your description, the page type and the designer's instructions |
| Full JSON | The page's settings, including its SQL and actions |
| Page library | Names, parameters and layouts of other live pages. The model can also ask for their full settings |
| Database tools | Table and column names, model definitions, lookup codes, numbering sequences and SQL check results |
| API docs | Matching parts of the API reference |
| Renderer source | Parts of the code that draws the page |
| Layout | Positions of items on the screen, and any error messages |

**Checks do not send records.** To check that a form loads, the designer loads the record on your server and tells the provider only whether each field was filled or empty. SQL checks return column names and whether a row was found. PostgreSQL's own message is passed on only for mistakes in the query, such as an unknown column. Queries that touch accounts, keys or settings are checked without reading a row.

**Layout** sends the error messages shown on the page. A message written by one of your own actions could name a record, so turn it off if that matters.

Sample table rows shown with a draft stay between your server and your browser. Pages whose settings appear to contain a password or key are not sent. Requests ask OpenAI not to store the exchange; the provider's own terms still apply.

## Limits to know about

- **A token limit for each run.** A run is everything one **Generate draft** starts, including lookups, repairs and the final review. The server counts the tokens the provider reports, and the panel shows the total. At the limit the run stops and your last saved draft is kept. Set `ai_run_token_limit` to change it.
- **Long runs are compacted.** As a run uses its tokens, older lookups are shortened to make each call smaller. The model can look them up again. Near the limit, the designer stops looking things up and finishes.
- **No limit across runs.** Set a spending limit with your provider as well.
- **No usage history.** Token counts and costs are not kept after a run. Failures are logged with the model and the time taken, without the content.
- **Shared web threads.** Each model call holds a web server thread until the provider answers, for up to three minutes. The supplied installation has four threads.

## Where the code is

| File | Purpose |
| --- | --- |
| `gui/src/components/PageAssistant.tsx` | The panel, and the draft, repair and review loop |
| `Web/page_system/routes/configuration/config.py` | The `/gui/page/<page_name>/assistant` route and its permission checks |
| `Web/page_system/page_assistant.py` | Provider calls, instructions and checks on proposed changes |
| `Web/page_system/assistant_library.py` | Lookups, context size and the lookup loop |
| `Web/page_system/assistant_sql.py` | What SQL checks may read and report |
| `Web/page_system/assistant_run.py` | The token limit for each run |
| `Web/services/secret_settings.py` | Encrypts the provider keys |
| `tests/web/page_system/test_assistant_safety*.py` | Tests for keys, live values, the run limit and compaction. The PostgreSQL tests need `WT_ASSISTANT_TEST_DATABASE_URL` set to an empty test database |
| `tests/web/page_system/test_page_assistant.py` | Server tests, using a stand-in for the provider |
| `tests/frontend/components/PageAssistant.test.tsx` | Panel tests |

`.codex/skills` holds instructions for external coding tools that work on this repository. They are not part of the running application.

## Retired features

An earlier assistant offered chat, SQL generation and handset process generation. It was removed. Older installations may still have its `engine.ai_code_memories` table, which nothing uses. Pages made with it continue to work.
