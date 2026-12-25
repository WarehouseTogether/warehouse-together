# Users and roles

An administrator gives each person a sign-in and puts them in one or more **permission groups**. The groups decide which pages, handset apps and actions they can use. Give everyone their own account: stock movements, counts and activity time are recorded against it.

Open **Configuration → Users → Users** and **Permission Groups**. Only administrators can open them.

## The built-in groups

| Group | For |
| --- | --- |
| **Admin** | Full access, including users, permissions and system administration. |
| **Superuser** | Warehouse operations, stock control and warehouse setup, such as items and locations. |
| **Shift Manager** | Running the shift: orders, waves, staff planning, stock control and daily work. No warehouse setup. |
| **Stock Control** | Daily warehouse work plus counts, adjustments, locks and quality control. |
| **Operative** | Receiving, putaway, replenishment, picking, packing and shipping. |

Someone in several groups can do everything that any of them allows. There is no way to use one group to take access away from another. Built-in groups cannot be renamed or deleted.

Start with the smallest group that covers the job. For example, a picker who also counts stock needs **Stock Control**, not **Superuser**.

## Add a user

1. On **Users**, press **Add User**.
2. Enter the **Email** they will sign in with. **Username** is optional.
3. Enter and confirm a starting **Password** of at least 8 characters.
4. Choose at least one **Permission Group**.
5. Leave **Ask them to choose their own password when they first sign in** ticked, unless the account is for a shared screen.
6. Save, then give the person their email and password. The system does not send an invitation.

At first sign-in they must choose a new password that differs from the starting one. Ask them to check that they can see the pages and handset apps they need.

## Change a user

Select the row, then use the buttons above the table.

| Button | What it does |
| --- | --- |
| **Edit** | Changes the email, username and home page. |
| **Permission Groups** | Shows the person's groups. **Add Group** and **Remove** change them. |
| **Reset Password** | Sets a new password and signs the person out of every browser and handset. |
| **Deactivate** | Stops the person signing in. |
| **Activate** | Lets them sign in again. |

Deactivate people who leave. The page has no delete button, because their name stays on the work they recorded. You cannot deactivate your own account or change your own groups. Ask another administrator, and keep at least two active administrator accounts.

The table shows each person's groups and status. **Must Change Password**, **Home Page**, **Last Login** and **Logins** are hidden at first; [choose the columns](../working-with-data.md#save-a-view) to show them.

## Make your own group

Use your own group to give some people a page or handset app that their built-in group does not include.

1. On **Permission Groups**, press **New Group**. Enter a name and description. Names are saved in lower case.
2. Give the group its pages. Open each page, enter design mode, and assign the group on the page's **Permissions** tab. See [pages](pages.md#decide-who-can-open-a-page).
3. Give the group its handset apps with **Roles** on **Admin → Handset Apps**.
4. Select the group and press **Users**, then **Add User**.

A new group has no access until you do this. It also has none of the built-in groups' permission to carry out warehouse actions. A person who is only in your own group may open a page and still have an action on it refused. Keep people in the closest built-in group and add your own group on top.

For example, suppose two operatives should also see **Count Variances**. Create a group called `count reviewers`, assign it on that page, and add both people to it. They stay in **Operative** for their normal work.

**Delete** works only on a group you made that has no users left in it.

## What controls access

| To allow | Set it in |
| --- | --- |
| Opening a page | The page's **Permissions** tab |
| Starting a handset app | **Roles** on **Handset Apps** |
| Carrying out a warehouse action | The built-in group the person is in |
| Administration pages | The **Admin** group only. Other groups cannot be given these pages. |

Hiding a page from the menu does not stop someone opening it from a link. Remove the group's permission instead.

## Set up email

Email lets people reset their own password. Without it, the sign-in page tells them to ask an administrator.

1. Open **Admin → Global Settings → Email**.
2. Enter the mail server and choose the connection: STARTTLS (normally port 587), SSL (normally port 465) or not encrypted.
3. Enter the user name and password if the server needs them, the address to **Send from**, and the sender name.
4. Enter an address in **Send the test to** and press **Send test and save**.
5. Check that the message arrives.

**Save without testing** keeps the settings without a check. **Turn off** stops the system sending email. A reset link works for 2 hours.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| "User with this email already exists" | The account may be deactivated. Filter **Status** and activate it. |
| "A user must stay in at least one permission group" | Add the new group first, then remove the old one. |
| A page is missing for one person | Check their groups, then the page's **Permissions** tab, then whether the page is enabled. |
| A handset app is missing | Check **Roles** and **Status** on **Handset Apps**. Ask them to sign out and in again. |
| Too many sign-in attempts | As installed, 5 attempts a minute and 20 an hour are allowed for each account. Wait, then try again. |
| "Forgot password?" is not on the sign-in page | Email is not set up. Use **Reset Password**. |

## Related guides

- [Getting started](../getting-started.md), for new users
- [Handset processes](handset-processes.md)
- [Monitoring](monitoring.md), to sign a handset out
