# Pages

Almost everything in the menu is a page that an administrator can change: which columns a table shows, what a form asks for, what its buttons do and who can open it. This guide covers managing pages. The [page configuration reference](../../components/gui/page-configuration.md) describes the settings themselves.

Page changes are live as soon as you save them, for everyone who uses the page. Try them on a test system first, or on a duplicate of the page.

## Two places to work

| Place | Use it for |
| --- | --- |
| **Admin → Page Manager** | Folders, menu order, names, turning pages on and off, creating, copying and deleting pages, and versions. |
| Design mode on the page itself | What the page shows and does, and who can open it. |

## Arrange the menu

The left side of **Page Manager** lists **Page Folders**. The right side lists the pages in the chosen folder.

- **Add** creates a folder, with a name, an optional parent folder and an icon.
- Select a folder and press **Edit Folder** to change it. **Delete Folder** works only when the folder is empty.
- Drag folders to reorder them.
- Drag a page within the list to reorder it, or onto a folder to move it. Reordering works only when the filter is **All page types**.

A folder appears in someone's menu only when it holds a page they can open. Folders have no permissions of their own.

The **Actions** menu on each page has these choices.

| Action | What it does |
| --- | --- |
| **Hide from menu** / **Make visible on menu** | Hides or shows the menu entry. A hidden page still opens from links and buttons. |
| **Disable page** / **Enable page** | A disabled page cannot be opened by anyone and shows "Page not found". |
| **Edit attributes…** | Changes **Name** and **Alias**. |
| **Duplicate page…** | Copies the page and its versions. |
| **Move to folder** | Moves it without dragging. |
| **Manage versions…** | Lists the saved versions. |
| **Delete page…** | Deletes the page and every version. You must type its name. This cannot be undone. |

The **Alias** is the name in the menu, and you can change it freely. The **Name** is the page's identifier. Buttons and links on other pages use it, so changing it breaks them. Many supplied pages are hidden because another page opens them, such as **Edit Item**. Do not delete them.

## Decide who can open a page

1. Open the page.
2. Choose **Enter Design mode** from the account menu, at the top right.
3. Press the gear, **Configure page**.
4. Open the **Permissions** tab. Move groups between **Available groups** and **Assigned groups** with the arrows. The change saves at once.

A new or duplicated page has no groups, so only administrators can open it until you assign some. When a page opens other pages, such as an edit form, assign the group to those as well. Pages in the **Admin** folder are for administrators whatever groups you assign.

## Create a page

1. In **Page Manager**, choose the folder and press **New**.
2. Enter a **Name**, which must be unique, and an **Alias** for the menu.
3. Choose a **Type**, then create the page.
4. Open it, enter design mode and configure it.
5. Assign its groups on the **Permissions** tab.

| Type | Use it for |
| --- | --- |
| **Table** | A list from a database query, with filters and buttons. |
| **Form** | Entering or changing one record. |
| **Workbench (Form + Table)** | A form with a related list below or beside it. |
| **Record (Details + Tabs)** | One thing, such as a wave, with its facts, progress, buttons and lists on one page. |
| **Dashboard** and **Widget** | Several panels on one screen, and the panels themselves. |
| **Report** | A printable document. |
| **Label** | A label for a label printer. See [labels and printers](labels-and-printers.md). |
| **AI Agent** | A chat that finds things in your other pages and prepares changes for approval. See [AI agents](../../components/ai-agent/agents.md). |

The list also offers special screens for one job each, such as **Pack Bench**, **Inbound Schedule**, **Timeline**, **Matrix**, **Inspection** and **Warehouse 3D**. The quickest way to start one of those is to duplicate the supplied page.

## Change a page

Choose **Enter Design mode** from the account menu. Everyone else keeps seeing the normal page. Choose **Exit Design mode** when you finish.

### Move things on the page

Drag a field, column or dashboard panel by its handle, or use the arrow keys. You can also rename table columns and resize dashboard panels. An **Unsaved layout** bar appears with **Undo**, **Discard** and **Save layout**. Saving publishes the layout for everyone.

### Use the page editor

Press **Configure page** to open the editor. The tabs depend on the page type.

| Tab | What it holds |
| --- | --- |
| **General** | Title and general settings. |
| **Parameters** | Values the page takes from its address or from the button that opened it. |
| **SQL** (tables) or **Load SQL** (forms) | The query that fills the page. |
| **Columns** (tables) | Titles, order, visibility and links. |
| **Buttons** (tables) | The buttons above the table, and what they do. |
| **Form Builder** (forms) | Fields, their order, rules and buttons. |
| **Permissions** | The groups that can open the page. |
| **JSON** | The whole configuration as text. |
| **Version Control** | Earlier versions. |

Press **Deploy to Server** to save. This makes a new version, named with the date and time, and makes it live straight away. The editor cannot save a draft. To prepare a large change safely, duplicate the page, work on the copy without giving it any groups, then copy its **JSON** into the original.

Buttons and queries run SQL against the live database. Someone who does not know SQL and the database should leave the **SQL** tab and button actions alone. The column, title and layout settings are safe to try.

After deploying, open **Version Control** and check that your new version is marked as live. An invalid form or label is refused, and the editor does not always say so.

### Get help from the AI page designer

In design mode, administrators also see a wand, **AI page designer**. It is optional and does nothing until you add your own provider key under **Global Settings → Parameters**: `google_api_key` for Google Gemini or `openai_api_key` for OpenAI. The provider may charge you for each request.

1. Describe the change, in up to 2,000 characters.
2. Choose what to send with it. The panel lists what will be sent, such as the page's configuration, its SQL or details of the database tables.
3. Press **Generate draft**. The page shows the draft, and nothing is live yet.
4. Use **Review changes** to read exactly what differs, or **Undo**.
5. Press **Push to live** to publish.

Treat a draft like work from someone new to your system. Read any SQL before you publish it. The assistant changes pages only; there is no general chat assistant.

## Go back to an earlier version

Use **Actions → Versions → Manage versions…** in **Page Manager**, or **Version Control** in the editor.

| Button | What it does |
| --- | --- |
| **Set Live** | Makes the chosen version the live one. |
| **Revert** | Copies the chosen version to a new version and makes that live. |
| **Duplicate** | Copies a version without making it live. |
| **Rename** | Gives a version a name you will recognise. |
| **Delete** | Removes a version that is not live. |

For example, if a change on Monday broke a form, find Friday's version and press **Set Live**. Nobody needs to restart anything; users refresh the page. A very old version may be refused with "Configuration is invalid" if it uses settings that no longer exist.

Versions cover the page's configuration only. They do not undo stock or records changed with the page.

## Pages and upgrades

Upgrades bring new versions of supplied pages. A page you have changed keeps your version when the supplied page has not changed. If both have changed, the upgrade stops and lists the page, so you can [choose which to keep](../../operations/migration-policy.md#when-your-changes-and-ours-conflict). Changing fewer supplied pages means fewer reviews; consider duplicating a page under a new name for large changes.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| There is no gear on the page | Choose **Enter Design mode**. Only administrators have it. |
| Users cannot see a new page | Assign their group on **Permissions**, and check it is enabled and visible. |
| "Page not found" | The page is disabled, deleted or renamed. |
| Your change is not showing | Check which version is live, then refresh the page. |
| "This page has changed. Reload it before rearranging the layout." | Someone else saved the page. Reload, then make your change again. |
| **Page Manager** itself was hidden | Administrators still get a **Page Manager** link in the menu. |

## Related guides

- [Users and roles](users-and-roles.md)
- [Working with data](../working-with-data.md), for how tables and forms behave
- [Page configuration reference](../../components/gui/page-configuration.md)
