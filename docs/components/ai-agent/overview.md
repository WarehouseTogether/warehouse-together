# AI page designer

Warehouse Together has one optional AI feature: an assistant that helps administrators change pages. It has no general chat assistant, and no AI is involved in receiving, allocation, picking or any other warehouse decision.

The earlier chat assistant was removed. It is separate from the page designer. Pages made with it continue to work.

## Who can use it

Only people in the **Admin** group see it. They choose **Enter Design mode** from the account menu, then press the wand, **AI page designer**. [Pages](../../user-guide/admin/pages.md#get-help-from-the-ai-page-designer) gives the steps.

## Turn it on

It is off until you add your own key from a model provider under **Admin → Global Settings → Parameters**.

| Setting | Provider |
| --- | --- |
| `google_api_key` | Google Gemini |
| `openai_api_key` | OpenAI |

Requests go from your server to that provider, on your account. The provider may charge for each one. Delete the setting to turn the feature off.

## What is sent

The panel lists what each request will include. You choose from:

- the page's layout and the error messages on screen, or its full configuration;
- the page's SQL;
- details of database tables and columns;
- other pages, for examples and links;
- parts of the application's source code and API reference.

It is designed to send configuration and database structure, not warehouse records or values typed in fields. Page SQL, names and your own description are sent as they are, so do not put confidential values in them. Check the provider's terms before you add a key.

## Nothing is live until you publish

**Generate draft** shows a draft on the page for you alone. **Review changes** shows what differs. **Push to live** saves it as a new version for everyone. You can return to the earlier version at any time.

A draft can be wrong. Read its SQL and button actions as carefully as you would a person's work, and try it on a test system first.

You never need the assistant. The page editor, SQL previews, label designer and version control do the same work by hand.
