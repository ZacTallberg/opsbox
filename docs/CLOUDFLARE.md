# The Cloudflare tunnel

## How a request reaches an app

    browser ── https://notes.example.com ──▶ Cloudflare (TLS ends here, on Cloudflare's certificate)
                                                 │  DNS: *.example.com is a proxied CNAME to the tunnel
                                                 ▼
                              the tunnel: a connection cloudflared on the box opened OUTWARD
                                                 │
                                                 ▼
                        cloudflared on the box ──▶ http://127.0.0.1:80 (nginx, installed by dokku)
                                                 │  nginx picks the app by the Host header
                                                 ▼
                                   the app's container (dokku), listening on $PORT

What follows from that picture:

- **Nothing inbound is open.** The box dials out (UDP 7844, falling back to TCP 7844). No port
  forwarding, no static address, and the box's address is never in DNS. ufw allows SSH and nothing else.
- **A new app needs no DNS step.** The wildcard record sends every name under the domain to the tunnel,
  the tunnel's one ingress rule sends them all to nginx, and nginx only answers names an app has
  claimed (`dokku domains:set`). A name nobody claimed gets no answer from nginx, which Cloudflare shows
  as an error page.
- **TLS is Cloudflare's.** The hop from cloudflared to nginx is plain HTTP on loopback. Apps see
  `X-Forwarded-Proto: https` and must trust it (the template does).
- **A more specific DNS record wins over the wildcard.** `www`, mail records and anything else already
  in the zone are untouched.

## What `install/20-tunnel.sh` does

| Command | Effect |
|---|---|
| `install` | adds Cloudflare's apt repository and installs `cloudflared` |
| `login` | `cloudflared tunnel login`: a person authorizes one domain; writes `/root/.cloudflared/cert.pem` |
| `create` | `cloudflared tunnel create opsbox`; copies its credentials to `/etc/cloudflared/<id>.json` (root only); writes `/etc/cloudflared/config.yml` with one rule, `*.<domain>` → `http://127.0.0.1:80`; `cloudflared tunnel route dns` for `*.<domain>`; installs and starts `cloudflared.service`; runs `verify` |
| `verify` | the service is up, and `https://ops.<domain>/` serves the same build stamp nginx serves locally. On success sets `OPSBOX_TUNNEL=1`, after which every `ship` also checks the public address |
| `route <name>` | one more DNS record to the same tunnel (a second domain, or `OPSBOX_DNS=per-app`) |
| `token` | the dashboard-managed alternative: installs a connector from a tunnel token read at the terminal |

The config is a file on the box, not dashboard state, so the agent can read and change it. A dated copy
is kept whenever it is rewritten.

## Limits worth knowing

- **Certificates cover one level.** Free Universal SSL covers `example.com` and `*.example.com`.
  `app.lab.example.com` needs Advanced Certificate Manager (paid) or a different naming plan.
- **Uploads:** 100 MB per request on the free plan. The console caps its own uploads at 25 MB.
- **WebSockets** work without configuration; the console's terminal view uses one.
- **Long requests:** Cloudflare gives up on a response that sends nothing for 100 seconds. The console
  holds requests for at most 15 seconds, by design.
- **Caching:** Cloudflare caches static files by extension. The page that carries the build stamp is
  HTML and is not cached by default; if a "cache everything" rule is added, ships will look stale.
- **Bot and security settings** can challenge the agent's own `curl` checks of public addresses. If
  `verify` gets a 403 with a Cloudflare page, look at Security → Events for that request.

## A second domain

Add the domain to the same Cloudflare account, then on the box:
`sudo install/20-tunnel.sh login` again if the first login was for a different domain (cloudflared
authorizes one zone per certificate; keep the first `cert.pem` aside), add a hostname rule for it to
`/etc/cloudflared/config.yml` above the catch-all `http_status:404`, `sudo install/20-tunnel.sh route
<name>`, `sudo systemctl restart cloudflared`, and `sudo dokku domains:add <app> <name>`.

## Putting Cloudflare Access in front of the console

Optional, and a good idea: an Access application on `ops.<domain>` makes Cloudflare ask for your
identity (a one-time code to your email, or your Google or GitHub login) before any request reaches the
box. It is a dashboard step for a person: **Zero Trust → Access → Applications → Add → Self-hosted**,
the console's host name, a policy allowing your own email. The console's own sign-in stays as it is
behind it. Check afterwards that the console's page, its notifications and the terminal view still
work, and exclude nothing from the policy.

## When the public name does not answer

Work from the box outward. Each line is a question and the command that answers it.

1. **Does nginx on the box serve the app?**
   `curl -s -H "Host: ops.<domain>" -H "X-Forwarded-Proto: https" http://127.0.0.1/ | grep -o 'build-[0-9a-f]*'`
   Nothing: the problem is the app, not the tunnel (`sudo dokku logs ops -n 50`).
2. **Is cloudflared running and connected?**
   `systemctl status cloudflared` and `journalctl -u cloudflared -n 40`. You want four lines saying
   `Registered tunnel connection`. Repeated `failed to dial` means outbound 7844 is blocked: some
   networks block UDP, and `protocol: http2` in the config forces TCP.
3. **Does the name resolve to Cloudflare?**
   `dig +short ops.<domain>` should show Cloudflare addresses (104.x, 172.x, 188.x). Nothing: the `*`
   record is missing or the domain's nameservers are not Cloudflare's yet (`dig +short NS <domain>`).
4. **What does Cloudflare answer?** `curl -sI https://ops.<domain>/ | head -5`
   - **530**, or a page saying **error 1033**: DNS points at the tunnel and the tunnel is not connected.
   - **502** or **520**: the tunnel is connected and nginx refused or closed the connection: the app
     has not claimed that host name (`sudo dokku domains:report <app>`), or it is not running.
   - **404** from cloudflared: the host name matches no ingress rule in `/etc/cloudflared/config.yml`.
   - **403** with a Cloudflare page: a security rule or an Access policy, not the box.
   - A certificate error in the browser: the name is more than one level under the domain.
5. **Does it serve the right build?** `sudo opsbox-doctor` compares the public stamp with the local one.
