# Public demo server

The demo is a normal installation with sample data, a page that lets anyone in without a password, and a nightly reset. It uses about 300 MB of memory when quiet, so a small server is enough.

**Never set `WT_DEMO_MODE=1` on a working warehouse.** It lets anyone in, and the reset replaces the database.

## What visitors get

- Opening the site shows one button, **Open the demo**. Each visitor gets their own temporary account, which ends after 4 hours.
- The welcome page and a **Guide** button inside the demo link to the getting started guide on the website. On a small screen both recommend a desktop.
- On a computer, **Show me, click by click** starts a tour of the desktop, the handset, one receipt and its putaway. An arrow points at each thing to click or type into, and the page stays bright. When there is something to read instead, the tour dims everything else. `gui/src/lib/demoTour.ts` holds its steps. Check them when a menu name, a page, a column title or a handset prompt they use changes.
- Starting the tour gives the visitor a purchase order of their own for 24 mugs, such as `PO-30012`. Nobody else can use it up, and starting again after receiving it gives a new one.
- The getting started guide has every reader receive 24 mugs from `PO-10490`. Each new visit reopens it and tops it up if earlier visitors closed it or used it up.
- `PRINTER-1` accepts labels without printing them. The guide and the tour both name it, so change them together.
- They can use every page and the handset, except the admin tools. Those can run SQL and change code.
- Everyone shares one warehouse, so visitors can see each other's changes until the next reset.
- Up to 500 visitors can be signed in at once. One internet address can start 10 visits an hour.

You sign in at `/login` with the email address and password from `.env`.

## 1. Get a server

You need Linux with 2 GB of memory or more, 20 GB of free disk, and ports 80 and 443 open. Intel, AMD and ARM all work.

**Oracle Cloud Always Free** costs nothing. Create an Ubuntu 24.04 instance with the `VM.Standard.A1.Flex` shape.

- Choose 1 OCPU and 4 GB of memory. Oracle can reclaim a free server that stays nearly idle, and one of its tests is low memory use, so a smaller server is safer.
- If Oracle reports "Out of host capacity", try another availability domain, or try again later.
- Open ports 80 and 443 in **two** places: the subnet's security list in the Oracle console, and the server's own firewall:

  ```bash
  sudo iptables -I INPUT 5 -p tcp -m multiport --dports 80,443 -j ACCEPT && sudo netfilter-persistent save
  ```

**OVH VPS-1** is the low-cost alternative if Oracle has no space or reclaims the server. Choose Ubuntu 24.04. The remaining steps are the same.

## 2. Point the name at it

Add a DNS `A` record for the demo, such as `demo.example.com`, with the server's public IP address. If Cloudflare manages the domain, set the record to **DNS only** (grey cloud). The demo gets its own HTTPS certificate, and limits visits by address.

## 3. Install

On the server, install Docker from the [official instructions for Ubuntu](https://docs.docker.com/engine/install/ubuntu/). Let your account use it, then sign out and in again:

```bash
sudo usermod -aG docker "$USER"
```

On your own computer, make a package of the project. It leaves out passwords and local data:

```bash
python3 deployment/package_release.py
```

Copy the `.tar.gz` file from `output/` to the server with `scp`, unpack it there with `tar -xzf`, and go to the `warehouse-together` folder. Then run this with your demo's name and the email address you will sign in with:

```bash
deployment/demo/demo.sh setup demo.example.com you@example.com
```

The first run builds the application, which can take several minutes on a small server. It writes the passwords to `.env`, creates the sample warehouse and starts everything. Finally, turn on the nightly reset:

```bash
deployment/demo/demo.sh schedule
```

The reset runs at 04:17 server time and writes to `demo-reset.log`.

## Look after it

| To | Run |
| --- | --- |
| Reset now | `deployment/demo/demo.sh reset` |
| Install a new version, after unpacking its package over the old folder | `deployment/demo/demo.sh update` |
| See what is running | `docker compose ps` |
| Read recent messages | `docker compose logs --tail 100 web` |

A reset builds the new warehouse beside the old one, then swaps them. Visitors see a short "being reset" page. If the new one cannot be built, the old one keeps running.

Each reset also restores your own account, so the password goes back to the one in `.env` and you are asked to change it when you sign in.

A reset stops without changing anything if `WT_DEMO_MODE` is off, or if the database does not hold demo data. If it reports a stale lock after the server restarted during a reset, check that no reset is running and delete the folder `.warehouse-together.lock`.

## Deploy releases automatically

To release the version named in `VERSION`, open **Actions → Release** on GitHub, choose **Run workflow** and keep the `main` branch. `.github/workflows/release.yml` runs every check, publishes the package as a GitHub release with its tag, such as `v1.0.0`, then installs it on the demo server. The demo step is skipped until `DEMO_HOST` is set.

`VERSION` and `CHANGELOG.md` must name a version that has not been released yet. Pushing the tag yourself, or publishing a release for it on GitHub's **Releases** page, starts the same pipeline.

The pipeline signs in with a key that can only run one script, so the key cannot be used to open a session on the server.

1. On the server, copy the script out of the project folder, because that folder is replaced by each release:

   ```bash
   install -D -m 700 ~/warehouse-together/deployment/demo/receive-release.sh ~/bin/receive-release
   ```

2. On your own computer, make a key for the pipeline only:

   ```bash
   ssh-keygen -t ed25519 -N '' -C demo-deploy -f demo-deploy
   ```

3. Add this line to `~/.ssh/authorized_keys` on the server, ending with the contents of `demo-deploy.pub`:

   ```text
   restrict,command="$HOME/bin/receive-release" ssh-ed25519 AAAA... demo-deploy
   ```

4. In the GitHub repository, open **Settings → Environments** and create `demo`. Limit it to the `main` branch and tags matching `v*`, and add the secret `DEMO_SSH_KEY` with the contents of `demo-deploy`. Then delete both key files from your computer.
5. Under **Settings → Secrets and variables → Actions → Variables**, add:

   | Variable | Value |
   | --- | --- |
   | `DEMO_HOST` | The demo's name, such as `demo.example.com` |
   | `DEMO_USER` | The account on the server |
   | `DEMO_KNOWN_HOSTS` | The output of `ssh-keyscan -t ed25519 demo.example.com`, after checking it matches the server |

If a release fails to install, the script puts the previous version back and the pipeline reports the failure. If `receive-release.sh` itself changes, repeat step 1.

## The website

The public website is plain files, so it does not need this server. Cloudflare Pages hosts it free: create a Pages project, upload the website's `public` folder, and add your domain. Point its demo button at the address you chose above.
