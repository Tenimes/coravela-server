# coravela-server

The Coravela website (https://app.coravela.com): published teams, read only, behind a login.

**Generated. Do not edit here.** Every file comes from the `coravela-software` repo (the commit is in `SOURCE`).
Make the change there, commit it, then:

```
python -m src.app.server_repo --out ../server
```

and commit and push this folder.

Never in this repo: the teams' data and the logins (`/srv/coravela/bundle`) and the API key (`/etc/coravela.env`).
They live on the server only.

On the server, as root:

```
/srv/coravela/app/update.sh          # get the newest version and restart
/srv/coravela/app/update.sh <commit>  # go back to an earlier one
```

Setup of a new server: `src/app/DEPLOY.md`.
