# Serving Coravela to a client (Hetzner + Cloudflare Tunnel)

Demos never go to the server. The laptop reads them and runs every job; the server only serves the results, read
only, plus the Ask chat. The client cannot upload, delete, edit a roster, rebuild, or see a team you did not
publish to them. Cloudflare gives the domain and HTTPS through a tunnel: the server opens no port.

    laptop: jobs -> python -m src.app.publish -> bundle.tar.gz (+ radars.tar.gz) -> scp -> server: python -m src.app --serve

## 1. Laptop: publish (PowerShell)

```powershell
.\.venv\Scripts\python.exe -m src.app.publish --team eternal --team heroic --team ic --team luminosity --out Y:\Projects\csanalyzer\deploy\bundle --archive
scp Y:\Projects\csanalyzer\deploy\bundle.tar.gz Y:\Projects\csanalyzer\deploy\radars.tar.gz root@SERVER_IP:/srv/coravela/
```

- Keep the bundle folder: the next run writes only what changed (new demos, new results).
- `client.json` in the bundle lists the teams the client sees. To hide one, remove its id there, archive, upload.
- The server must run the code the bundle was made with (the chat's data is pickled by it): update the code first
  (section 3) when it changed.
- `radars.tar.gz`: the refined radar images (aligned to awpy's frame, 1024 px), unpacked over awpy's maps.

## 2. Server: once

Hetzner Cloud: CX22 (2 vCPU, 4 GB), Ubuntu 24.04, your SSH key. Then, as root:

```sh
apt update && apt install -y git software-properties-common
add-apt-repository -y ppa:deadsnakes/ppa && apt install -y python3.13 python3.13-venv
useradd -r -m -d /srv/coravela coravela
sudo -u coravela git clone git@github.com:Tenimes/coravela-server.git /srv/coravela/app   # private: a read-only deploy key
cd /srv/coravela/app
sudo -u coravela python3.13 -m venv .venv && sudo -u coravela .venv/bin/pip install -r requirements.txt
sudo -u coravela mkdir -p /srv/coravela/bundle
```

Copy the laptop's `~/.awpy` (maps, navs, tris) to `/srv/coravela/.awpy`: `awpy get` answers 403 on the server.
`update.sh` uses uv (`/srv/coravela/.local/bin/uv`).

`/etc/coravela.env` (`chmod 600`, owned by root):

```sh
ANTHROPIC_API_KEY=sk-ant-...
```

The service: `cp /srv/coravela/app/coravela.service /etc/systemd/system/` (its `--share` is the site's address).

Cloudflare (the domain on Cloudflare): Zero Trust > Networks > Tunnels > Create a tunnel (cloudflared), name it
`coravela`, copy its install command and run it on the server (it installs cloudflared as a service with your
token). In the tunnel add a Public Hostname: `app.example.com` -> Service `HTTP`, URL `127.0.0.1:8790`. Use the same
address in `--share` above: the app answers that Host and Origin only.

## 3. Server: each upload (and the first)

```sh
sudo -u coravela tar -xzf /srv/coravela/bundle.tar.gz -C /srv/coravela/bundle
sudo -u coravela tar -xzf /srv/coravela/radars.tar.gz -C /srv/coravela/.awpy/maps
systemctl daemon-reload && systemctl enable coravela && systemctl restart coravela
```

Unpacking over the folder keeps the server's own files (users, the client's saved chats, boards, comments, the
chat's daily count): a bundle never holds them.

New code: the website has its own repo, `coravela-server`, generated from this one and never edited by hand. Commit
here, then `python -m src.app.server_repo --out ..\server`, commit and push in `..\server`, and on the server run
`/srv/coravela/app/update.sh` (it goes back by itself when the site does not answer; `update.sh <commit>`: an older one).

## 4. Users

Named, temporary logins, no sign-up (`src/app/users.py`). With any user in the bundle's `users.json`, every request
needs one (the login page, a 7-day session; HTTP Basic still works for tools); an expired one is refused. Each
user sees only his `--teams` (default all), with his own chats, comments and day of questions. Served online, the app
refuses to start without users (or `CORAVELA_SHARE_PASSWORD`): add one before the first start. Changes apply at once.

```sh
cd /srv/coravela/app
sudo -u coravela .venv/bin/python -m src.app.users add coach1 --days 30 --name "Ana, Heroic" --teams heroic --workspace /srv/coravela/bundle   # prints the password
sudo -u coravela .venv/bin/python -m src.app.users teams coach1 heroic,ic --workspace /srv/coravela/bundle   # or: all
sudo -u coravela .venv/bin/python -m src.app.users list --workspace /srv/coravela/bundle
sudo -u coravela .venv/bin/python -m src.app.users remove coach1 --workspace /srv/coravela/bundle
```

## 5. Check

`systemctl status coravela`, `journalctl -u coravela -f`; open `https://app.example.com`: the login prompt, then the
teams. The chat answers up to `CHAT_DAILY_QUESTIONS` a day to each user.
