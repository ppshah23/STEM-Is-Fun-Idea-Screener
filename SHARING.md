# Sharing the Idea Screener with testers

One command serves the site from this machine at a permanent HTTPS address,
with a password in front of it. Nothing is deployed anywhere.

```powershell
cd <this repo>
.\share-site.ps1
```

It prints the three lines to send your testers:

```
Link:     https://<machine>.<tailnet>.ts.net
Username: <SITE_USER from web/.env.local>
Password: <SITE_PASSWORD from web/.env.local>
```

(The real values are printed by the script. They are deliberately not written
down here, because this repository is public.)

The link never changes, so send it once and reuse it. `Ctrl+C` takes the site
offline (the script switches Funnel back off on its way out); run the script
again to bring the same address back up.

### If testers report "502 Bad Gateway"

That means Funnel is still publishing the address but nothing is listening
behind it — the script was killed hard (window closed, logged off, or the
session that launched it ended) and so never got to unpublish. It is not a
Tailscale fault and not a code fault.

```powershell
.\share-site.ps1          # bring the site back up, or
.\share-site.ps1 -Stop    # unpublish, so the address stops answering at all
```

Prefer `Ctrl+C` over closing the window, and a 502 will not happen.

## How it fits together

```
tester's browser
      |  HTTPS
      v
Tailscale Funnel  (public internet -> this machine)
      |
      v
Next.js  127.0.0.1:3000   <- proxy.ts checks the password here
      |  /api/* rewritten server-side (next.config.ts)
      v
FastAPI  127.0.0.1:8001   <- never exposed to the internet
```

Testers do **not** need Tailscale installed. Funnel publishes to the open
internet; the password is what keeps strangers out.

Two consequences worth remembering:

- **`NEXT_PUBLIC_API_BASE` must stay empty** in `web/.env.local`. It used to be
  `http://localhost:8001`, which works only when the browser is on this
  machine. A tester's browser would resolve `localhost` to *their own*
  computer and every call would fail. Empty means relative URLs, which the
  rewrite then forwards.
- The backend binds `127.0.0.1`, so the password gate cannot be sidestepped by
  hitting the API directly from outside.

## Before you share

- **Live LLM calls are on** (`MOCK_MODE=0` in `.env`). Every screening, level
  classification, interview turn and roadmap a tester runs spends real money on
  your API key. Set `MOCK_MODE=1` and restart for a free click-through demo
  with placeholder output instead.
- **Testers can advance Architect projects.** `/api/projects` reports
  `advanceable: true`, so Adopt / Advance / Approve / Reject are live and write
  into `workspace/`. If you only want feedback on the screener, say so when you
  send the link, or gate those four endpoints.
- **Your machine must be awake and online** for the link to work. It is served
  from here, not from a cloud host.
- Change the password by editing `SITE_PASSWORD` in `web/.env.local`, then
  restart. `.env*` is gitignored, so it never gets committed.

## Options

| Flag | Default | Why |
| --- | --- | --- |
| `-BackendPort <n>` | 8001 | If something already holds the port. |
| `-WebPort <n>` | 3000 | Same. |
| `-Rebuild` | off | Force a fresh production build after code changes. |

The script refuses to start if either port is already in use, and names the
process holding it — a stale server would otherwise serve old code while
looking perfectly healthy.

Logs for both local processes: `%TEMP%\stem-is-fun-site\`.

## After editing the app

`next start` serves a build, not live source, so changes need a rebuild:

```powershell
.\share-site.ps1 -Rebuild
```

For your own development, keep using `npm run dev` in `web/`; the `/api`
rewrite works the same there. Note that `npm run dev` also reads
`web/.env.local`, so the password prompt now appears on `localhost:3000` too —
enter the same credentials once per browser session, or comment out
`SITE_PASSWORD` while working locally and put it back before sharing.

## One-time setup already done

- Tailscale installed and signed in on the serving machine.
- Funnel enabled for the tailnet. If it is ever turned off again,
  `share-site.ps1` reports "Funnel is not enabled on your tailnet" and prints
  the admin-console link that turns it back on.

If you ever sign out, `"C:\Program Files\Tailscale\tailscale.exe" login` puts
it back. To check what is currently published: `tailscale funnel status`.
