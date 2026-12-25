# Installation guide

Warehouse Together runs on one Linux server with Docker Compose. This guide is for the administrator who installs it. It takes you from an empty server to a first sign-in. Other methods, such as running each service by hand, are for development only.

Try the software on a test installation first. [Plan your rollout](plan-your-rollout.md) explains what comes before and after this guide.

## What you need

| Item | Requirement |
| --- | --- |
| Server | Linux, with an account that can use Docker. Use a dedicated account that is not root. |
| Docker | Docker Engine 27 or later, and Docker Compose 2.30 or later. |
| Tools | Git to download the project, and OpenSSL to generate passwords. |
| Internet access | The server downloads base images and packages while it builds the application. |
| Disk space | Room for Docker images, the database and backups. Backups and upgrades stop if less than 2 GB is free. |
| Web address | A host name, an HTTPS certificate and a reverse proxy, before anyone signs in from another computer. |
| Devices | A modern browser. Handsets use the browser too, so there is no separate app to install. |

There is no published size for a busy warehouse. It depends on your order volume, users and stock history. Measure a [trial at your expected peak](../operations/acceptance-tests.md#speed-and-peak-volume) before you choose the final server.

Check the versions:

```bash
docker --version
docker compose version
git --version
openssl version
```

You do not need to install Python, Node.js or PostgreSQL. They come inside the containers. If you prefer your own PostgreSQL 16 server, set it up in `.env` before installing. See [configuration](../operations/deployment.md#configuration).

## What gets installed

| Service | Purpose | Reached at |
| --- | --- | --- |
| `web` | The platform pages, the business rules and the API | Port 5002 on the server itself |
| `handset` | Live handset sessions | Port 8081 on the server itself |
| `scheduler` | Background jobs, such as allocation and replenishment | Inside Docker only |
| `db` | PostgreSQL 16, unless you use your own | Inside Docker only |
| `print-worker` | Sends labels to printers. Optional, and off at first. | Inside Docker only |

Both ports accept connections only from the server itself. Other computers and handsets connect through your HTTPS proxy.

The installer also creates two things in the project folder:

- `.env` holds settings and passwords. Keep it private, and keep a copy in a password manager or secrets store.
- `backups/` holds database backups.

## Install

1. Download the project and go to its folder:

   ```bash
   git clone https://github.com/WarehouseTogether/warehouse-together.git
   cd warehouse-together
   ```

2. For a working warehouse, use a released version instead of the latest changes. List the versions, then check one out. `v0.2.1` is an example:

   ```bash
   git tag
   git checkout v1.0.0
   ```

3. Create the settings file and set the first administrator:

   ```bash
   cp .env.example .env
   chmod 600 .env
   ```

   Open `.env` and change `WT_ADMIN_EMAIL` to the administrator's own email address. This is their sign-in name. Leave each `GENERATE_ME` value alone, because the next step replaces it.

4. Run the installer:

   ```bash
   ./warehouse-together install --generate-secrets
   ```

The first run builds the application, so it can take several minutes. It then:

1. Generates the passwords and keys in `.env`.
2. Starts the database, and builds the application image.
3. Creates the database tables, pages, handset processes and background jobs.
4. Creates the first administrator.
5. Starts the services, and waits until they report that they are healthy.

It has finished when you see lines like these:

```text
Warehouse Together is ready at http://localhost:5002
Initial administrator: name@example.com
```

If it stops with an error, correct the cause and run the same command again. The installer refuses a database that holds something it does not recognise. See [troubleshooting](../operations/troubleshooting.md#installation-problems).

## Make it reachable

Do this before anyone signs in from another computer.

1. Point your host name at the server, and get an HTTPS certificate for it.
2. Set up the reverse proxy. An [example for Nginx](../operations/deployment.md#https-reverse-proxy) is included.
3. Set these values in `.env`, using your own address:

   ```text
   WEB_BASE_URL=https://wms.example.com
   HANDSET_ALLOWED_ORIGINS=https://wms.example.com
   PROXY_HOPS=1
   ```

   `WEB_BASE_URL` is the address only, with no page or path after it. `PROXY_HOPS=1` means one proxy in front of the application.

4. Apply the changes:

   ```bash
   docker compose up -d --no-build --force-recreate web scheduler handset
   ```

To look around on the server itself first, open `http://localhost:5002` there. No proxy is needed for that.

## First sign-in

1. Find the first password. It is the value of `WT_ADMIN_PASSWORD` in `.env`.
2. Open your web address. Enter the administrator's **Email address** and **Password**, then choose **Sign in**.
3. **Choose your own password** appears. Enter a **New password** of at least 8 characters, enter it again under **Type it again**, and choose **Save and continue**.
4. Remove the value of `WT_ADMIN_PASSWORD` from `.env`. It has done its job. Changing it later does not change anyone's password.

The start screen shows **Set up your warehouse**, a list of what is still missing: location types, locations, clients, items, email and your team. Only administrators see it. Each entry has an **Open** link, and the list goes away when everything is done.

## Check the installation

Run these from the project folder:

| Command | What a good result looks like |
| --- | --- |
| `docker compose ps` | `web`, `scheduler`, `handset` and, if you use it, `db` are running and healthy. |
| `./warehouse-together health` | `Web, Scheduler, and Handset health checks passed` |
| `./warehouse-together status` | `last_status` is `success`, and `current_version` is the version you installed. |
| `./warehouse-together backup` | The name of a new, verified backup. |
| `./warehouse-together doctor` | `Single-server configuration, deployed version, health and recent backup checks passed` |

`doctor` checks for a live site. It reports problems until HTTPS is set up and there is a backup from the past 24 hours. It does not test your DNS, certificate, firewall or off-site copies.

Then check in a browser on another computer:

1. The web address opens over HTTPS with no certificate warning.
2. You can sign in and open **Items → Items**.
3. The smartphone icon opens the virtual handset, and its menu appears.
4. Ports 5002 and 8081 cannot be reached from the other computer.

## What is already set up

A new installation holds the pages, handset processes, background jobs and some starting values. It holds no warehouse data.

| Ready to use | You must add |
| --- | --- |
| The permission groups **Admin**, **Superuser**, **Shift Manager**, **Operative** and **Stock Control** | Users |
| The unit `EA` (each) | Other units, such as cases |
| Stock conditions `GOOD` and `DAMAGED` | Any other conditions |
| Reasons for counts, damaged, found and lost stock, and short picks | Your own reasons |
| Standard import layouts | Clients, owners, items and barcodes |
| Handset menu and its default settings | The locations and areas those settings name |
| Eight background jobs | Wave strategies and wave profiles |

[Warehouse setup](../user-guide/warehouse-setup.md) covers the right-hand column in order. It also lists [settings that have no page](../user-guide/warehouse-setup.md#settings-that-need-an-administrator) and need an administrator.

## Optional parts

- **Label printing:** set up the [Print Worker](../components/print-worker/overview.md).
- **Password reset emails:** set up a mail server under [Email](../operations/deployment.md#email). Until then, an administrator resets forgotten passwords.
- **Your logo:** open **Admin → Global Settings → Branding**.

## Next steps

1. Set up [off-site backups](../operations/backup-and-rollback.md), and test a restore.
2. Follow [warehouse setup](../user-guide/warehouse-setup.md).
3. Read [deployment and configuration](../operations/deployment.md) before you upgrade or change settings.
4. Finish the [go-live checklist](../operations/go-live-checklist.md) before you use the system for real stock.
