# Deployment

> **Nothing is deployed.** This describes a procedure that has been prepared
> and locally verified, not one that has been carried out. Five gates must be
> cleared first — see [Deployment gates](security.md#deployment-blockers).

## The recommended architecture

**One always-free VM running the existing Compose stack**, with Caddy
terminating TLS.

```mermaid
flowchart TB
    subgraph internet["Internet"]
        V["Visitor"]
    end

    subgraph vm["Single VM — Docker Compose"]
        CA["Caddy<br/>:80 :443 — the only public listener<br/>Let's Encrypt, HSTS"]
        FE["frontend (nginx)<br/>127.0.0.1:8080<br/>SPA + /api proxy + CSP"]
        API["api (uvicorn)<br/>127.0.0.1:8000"]
        WK["worker (arq)<br/>no published port<br/>+ orphan sweep, retention cron"]
        PG[("postgres<br/>127.0.0.1:5433<br/>domain rows + checkpoints")]
        RD[("redis<br/>127.0.0.1:6380<br/>queue, locks, rate limits")]
    end

    V -->|https| CA
    CA --> FE
    FE -->|/api| API
    API --> PG
    API -->|enqueue| RD
    RD --> WK
    WK --> PG
    WK --> RD
```

Why this shape rather than a managed platform: the architecture needs an
always-on background worker, two cron schedules, a persistent Postgres and a
Redis that tolerates a polling queue. The free tiers that exist in November
2026 do not supply that combination — the reasoning, with measurements, is in
[the M7A report](milestones/m7a-report.md#hosting).

The compromise it accepts is honest: one host is a single point of failure,
TLS and backups are ours to run, and the free VM carries an idle-reclaim
policy. In exchange the deployed topology is *identical* to the one developed
and tested, which is worth more than managed convenience for a demonstration.

## Before deploying

| Gate | Status |
|---|---|
| Access control for live research | implemented, tested |
| Daily usage and spend ceilings | implemented, tested |
| Per-session task limits | implemented, tested |
| Rate limiting under concurrency and Redis failure | implemented, tested |
| Hosted secret handling | **procedure written, never executed** |

The first four are enforced at admission and verified by
`scripts/abuse-check.sh` against a running stack. The fifth is below, and has
not been carried out because no host exists.

## Secret handling

**Nothing secret is in the repository and nothing secret is baked into an
image.** Secrets reach the containers one way: a `.env` file on the host, read
by Compose at start.

```bash
# On the host, once.
umask 077                                   # the file is created 600
cp deploy/.env.production.example .env
openssl rand -hex 32   # -> SESSION_SECRET
openssl rand -hex 16   # -> DEMO_ACCESS_CODE
openssl rand -base64 32  # -> POSTGRES_PASSWORD
$EDITOR .env
chmod 600 .env && chown root:root .env
```

Rules that the rest of the system already enforces:

- **The image contains no credential.** `docker history` on any image shows no
  secret, because none is passed as a build argument.
- **Secrets never reach a log.** The structured logger redacts credential-shaped
  values, and a test asserts a configured key does not appear in any error
  response.
- **A visitor cannot supply or select credentials.** The request schema forbids
  unknown fields and the API accepts no model or key parameter.
- **A rotated key needs no rebuild**: edit `.env`, `docker compose up -d`.

**For the zero-cost public demo, leave `LLM_PROVIDER=stub` and
`SEARCH_PROVIDER=fixture`.** Then there is no provider credential on the host
at all, which is the strongest form of secret handling available.

## Host hardening

**Do this before deploying, in the order given.** The compose topology publishes
only Caddy's 80/443, so the application's own attack surface is small — but the
host arrives from the provider with password SSH enabled and root reachable, and
that is the part the compose file cannot fix.

**Precondition:** create the server with your SSH key selected, so the provider
installs it at `/root/.ssh/authorized_keys`. If you created it with a password
instead, upload your key first — step 1 copies from that file and there is
nothing to copy otherwise.

```bash
# 1. A non-root user with sudo, and your key.
adduser --disabled-password --gecos "" deploy
usermod -aG sudo deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
install -m 600 -o deploy -g deploy /root/.ssh/authorized_keys \
  /home/deploy/.ssh/authorized_keys

# The account has NO password (--disabled-password), so password sudo can never
# succeed. Grant passwordless sudo, or the user can log in but not administer.
echo 'deploy ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/deploy
chmod 440 /etc/sudoers.d/deploy
visudo -c                      # must print "parsed OK" before you rely on it
```

```bash
# 2. PROVE the key works before you disable anything.
#    From your laptop, in a SECOND terminal -- keep the root shell open:
#        ssh deploy@<host> 'sudo -n true && echo SUDO-OK'
#    Do not continue until that prints SUDO-OK.
```

```bash
# 3. Key-only, no root. Cloud images Include /etc/ssh/sshd_config.d/*.conf at
#    the TOP of sshd_config, and sshd takes the FIRST value it obtains for each
#    parameter -- so a cloud-init drop-in saying "PasswordAuthentication yes"
#    silently beats anything written into the main file. Write a drop-in that
#    sorts last instead, and neutralise the main file too.
cat > /etc/ssh/sshd_config.d/99-hardening.conf <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
EOF
chmod 644 /etc/ssh/sshd_config.d/99-hardening.conf

# Any earlier drop-in that re-enables password auth must go.
grep -rlE '^\s*PasswordAuthentication\s+yes' /etc/ssh/sshd_config.d/ 2>/dev/null \
  | grep -v 99-hardening.conf \
  | xargs -r sed -i 's/^\s*PasswordAuthentication\s\+yes/PasswordAuthentication no/'

sed -i 's/^#*PermitRootLogin.*/PermitRootLogin no/'               /etc/ssh/sshd_config
sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config

sshd -t || { echo "sshd config is INVALID -- do not reload"; exit 1; }
sshd -T | grep -E '^(permitrootlogin|passwordauthentication)'   # the EFFECTIVE values
#   must read: permitrootlogin no / passwordauthentication no
systemctl reload ssh 2>/dev/null || systemctl reload sshd
```

`sshd -T` prints the configuration sshd will actually use, drop-ins resolved.
**Trust it over the file contents** — it is the only check that sees through the
`Include` ordering described above.

```bash
# 4. Firewall: SSH, HTTP, HTTPS, nothing else.
#    Allow 22 BEFORE enabling, or enabling ends your own session.
ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp
ufw default deny incoming
ufw default allow outgoing
ufw --force enable
```

```bash
# 5. Docker's group only exists once Docker does, so this comes after the
#    install in "Deploying" below -- not here.
#        usermod -aG docker deploy && newgrp docker
```

Verify, from your laptop, that the result is what you intended:

```bash
ssh -o PreferredAuthentications=password -o PubkeyAuthentication=no deploy@$HOST
#   expect: "Permission denied (publickey)"
ssh root@$HOST
#   expect: "Permission denied (publickey)"
ssh deploy@$HOST 'sudo -n true && echo SUDO-OK'
#   expect: SUDO-OK
```

```bash
# On the host:
ufw status verbose                        # 22, 80, 443 ALLOW; default deny incoming
ss -ltnpH | grep -vE '127\.0\.0\.1|::1'   # expect only :22, :80, :443
```

### On Oracle Cloud, the firewall is in two places and `ufw` is not one of them

**This subsection applies only to Oracle Cloud Infrastructure.** Step 4 above is
correct for an ordinary VPS. On OCI it is **not sufficient**, and following it
alone leaves a host that answers SSH and nothing else — Caddy will fail to get a
certificate and the site will not load.

Oracle's own documentation states that three independent layers govern access,
and names the instance's own firewall as one of them:

> "Compute instances running platform images also have OS firewall rules that
> control access to the instance. When troubleshooting access to an instance,
> ensure that all the following items are set correctly: the rules in the
> network security groups that the instance is in; the rules in the security
> lists associated with the instance's subnet; **the instance's OS firewall
> rules**."
>
> — [Security Rules](https://docs.oracle.com/en-us/iaas/Content/Network/Concepts/securityrules.htm)

#### 1. The VCN security list does not allow 80 or 443

A new VCN's default security list permits, inbound, only SSH on 22 from
Oracle's authorized ranges plus two ICMP rules; egress is allow-all. **Ports 80
and 443 are not in it**, and all default rules are stateful
([Security Lists](https://docs.oracle.com/en-us/iaas/Content/Network/Concepts/securitylists.htm)).

Add two ingress rules to the subnet's security list — Console → Networking →
Virtual Cloud Networks → *your VCN* → Security Lists → *default* → Add Ingress
Rules:

| Stateless | Source type | Source CIDR | Protocol | Dest. port | Description |
|---|---|---|---|---|---|
| **unchecked** | CIDR | `0.0.0.0/0` | TCP | `80` | Caddy HTTP, ACME challenge and the redirect |
| **unchecked** | CIDR | `0.0.0.0/0` | TCP | `443` | Caddy HTTPS |

**Leave "Stateless" unchecked**, i.e. stateful. Oracle's own Ubuntu tutorials
tick it, but a stateless rule needs a matching egress rule to let replies out
and takes the traffic out of connection tracking; every rule in the default list
is stateful, and a public web listener has no reason to differ. Add 443 as well
as 80 — the tutorials only open 80 because they serve plain HTTP, whereas this
deployment terminates TLS.

**Do not add ingress rules for 5433, 6380, 8000 or 8080.** Nothing needs them
and §"The firewall will not save you here" explains why the overlay publishes
none of them.

#### 2. The Ubuntu image drops 80 and 443 in iptables, regardless

Oracle's Ubuntu images ship a populated `iptables` ruleset whose `INPUT` chain
ends in a REJECT, so inbound 80/443 is dropped at the instance even once the
security list permits it. Oracle's own Ubuntu walkthrough has you edit it
directly — its HTTP step is

```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo netfilter-persistent save
```

— from [Free Tier: Install WordPress on an Ubuntu
Instance](https://docs.oracle.com/en-us/iaas/Content/developer/wp-on-ubuntu/01-summary.htm).

**Do not copy the `6` literally.** It is the position that happened to sit above
the REJECT in the image Oracle wrote that tutorial against. Read the chain and
insert above whatever line the REJECT is actually on, because a rule added after
it never matches:

```bash
# Where is the REJECT? Note its line number.
sudo iptables -L INPUT --line-numbers -n

# Insert both rules immediately above it. Replace N with that line number;
# adding 80 first shifts the REJECT down by one, so 443 also goes at N.
sudo iptables -I INPUT N -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT N -m state --state NEW -p tcp --dport 443 -j ACCEPT

# Persist. Without this the rules vanish on reboot.
sudo netfilter-persistent save
```

**`ufw` is the wrong tool here.** It writes its own chains and does not manage
the rules Oracle's image installs, so enabling it neither removes the REJECT nor
reliably orders around it. On OCI, edit `iptables` as above and leave `ufw`
disabled — `sudo ufw status` should read `inactive`.

**SSH stays reachable throughout.** Both commands insert *above* the REJECT and
neither touches the existing rule permitting 22, so the session you are typing
into is unaffected. Confirm with `sudo iptables -L INPUT --line-numbers -n`
before closing the shell: the rule for 22 must still be present and above the
REJECT.

#### 3. Verify, from off the host

Rule files prove intent, not reachability. Check the chain, then check from
outside — and for the ports that must stay closed, from outside only, because
`127.0.0.1` answers on the host whatever the firewall says.

```bash
# On the host: the two rules sit above the REJECT, and ufw is not involved.
sudo iptables -L INPUT --line-numbers -n | head -20
sudo ufw status                      # expect: inactive

# From your laptop: the public listeners answer.
nc -vz -w5 $DEPLOY_DOMAIN 80         # expect: succeeded
nc -vz -w5 $DEPLOY_DOMAIN 443        # expect: succeeded
curl -sI "http://$DEPLOY_DOMAIN/"  | head -1   # expect: 308 -> https
curl -fsS -o /dev/null -w '%{http_code} %{scheme}\n' "https://$DEPLOY_DOMAIN/"

# From your laptop: nothing internal is reachable. All four must fail.
for p in 5433 6380 8000 8080; do
  nc -vz -w3 "$DEPLOY_DOMAIN" "$p" && echo "EXPOSED on $p -- stop and fix"
done
```

A refusal on 80/443 *after* both layers are set usually means the iptables rule
landed below the REJECT. Re-read the chain with `--line-numbers` rather than
re-running the insert, which would add a second ineffective copy.

#### 4. Docker publishes past the INPUT chain, so check the containers too

Traffic to a published container port is DNAT'd in `nat/PREROUTING` and routed
into the container's namespace, traversing `FORWARD` rather than `INPUT`. The
`INPUT` REJECT therefore does not necessarily govern Caddy at all, and on some
images published ports are reachable before `INPUT` is touched. That cuts both
ways: it is why the ingress rules may appear to work sooner than expected, and
why **the only trustworthy check that Postgres and Redis are closed is the
off-host one above**, not the rule file.

Confirm what Docker itself has published, and that the Compose network is doing
the internal routing:

```bash
# Nothing but Caddy may appear with a host-side mapping.
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml ps
docker ps --format '{{.Names}}\t{{.Ports}}'
#   expect: caddy  0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp, 0.0.0.0:443->443/udp
#   expect: every other service showing only a container port, e.g. 5432/tcp

# The host itself is not listening on the internal ports.
sudo ss -ltnp | grep -E ':(5433|6380|8000|8080)\b' || echo 'nothing bound -- correct'

# Internal reachability is by service name on the Compose network.
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml \
  exec -T api sh -c 'getent hosts postgres redis'
```

`backend/tests/test_deploy_ports.py` asserts the same property in CI, so a
regression in the overlay fails before it reaches a host — but it cannot know
what a particular instance's firewall is doing, which is what §3 is for.

### The firewall will not save you here — only Caddy may publish

**Docker publishes ports by writing `DOCKER` chain rules into iptables, which
`ufw` does not filter.** A container that publishes a port is reachable from the
internet regardless of `ufw` policy. `ufw deny` is simply not in that path. So
the question is never "is the firewall closed" but "what is published at all".

**The production overlay now answers that structurally: Postgres, Redis, the API
and the frontend publish nothing.** Caddy reaches the frontend over the Compose
network, and the API and worker reach Postgres and Redis by service name, so no
host binding is needed in production.

| Service | Published in production | Reached how |
|---|---|---|
| **caddy** | **80/tcp, 443/tcp, 443/udp** | the public listener — intended |
| api | nothing | `caddy -> frontend -> api:8000` over the Compose network |
| frontend | nothing | `caddy -> frontend:80` over the Compose network |
| postgres | nothing | `postgres:5432`, from api/worker/migrate |
| redis | nothing | `redis:6379`, from api/worker |

This is done with Compose's `!override` tag, because **Compose concatenates
`ports` lists rather than replacing them** — an empty list in the overlay would
be appended to the base file's entry and change nothing:

```yaml
# deploy/docker-compose.prod.yml
services:
  postgres: { ports: !override [] }
  redis:    { ports: !override [] }
  api:      { ports: !override [] }
  frontend: { ports: !override [] }
```

**`!override` requires Compose v2.24.4 or newer** — check with
`docker compose version`. Installing via `get.docker.com` gives a far newer one.

#### Why this replaced the bind-address approach

Before this, the same protection came from giving each port variable a
`127.0.0.1:` prefix in `.env`, which Compose substitutes whole, so
`POSTGRES_HOST_PORT=127.0.0.1:5433` became `127.0.0.1:5433:5432` and bound to
loopback. **That worked** — `deploy/.env.production.example` still carries those
prefixes, and a deployment using it published nothing on a public interface.

It was replaced because it depended on the operator keeping the prefix. Setting
`POSTGRES_HOST_PORT=5433` by hand, or copying a development `.env`, published a
database on `0.0.0.0` with nothing but `POSTGRES_PASSWORD` in front of it — and
Redis, which runs without `--requirepass`, with nothing in front of it at all.
`!override` removes the mapping outright, so there is no prefix left to forget
and the result no longer depends on which `.env` is used.

**Verify the merged render, not the overlay file.** Reading the overlay alone
shows no `ports:` entries for these services and tells you nothing about what
the base file contributes:

```bash
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml config \
  | grep -A2 -E '^\s+ports:'
#   expect published: 80, 443, 443/udp -- and nothing else
```

Then confirm from off-host, which is the claim that actually matters:

```bash
nc -vz -w3 $HOST 5433 && echo "POSTGRES IS EXPOSED -- stop and fix"   # expect refused/timeout
nc -vz -w3 $HOST 6380 && echo "REDIS IS EXPOSED -- stop and fix"      # expect refused/timeout
nc -vz -w3 $HOST 8000 && echo "API BYPASSES CADDY -- stop and fix"    # expect refused/timeout
```

## Deploying

```bash
# 1. Host prerequisites. Run "Host hardening" above FIRST, then as deploy:
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker deploy && newgrp docker   # the group exists only now
docker compose version                            # the plugin ships with the above

# 2. Clone and configure.
git clone https://github.com/snmshahzaib/agentflow.git && cd agentflow
cp deploy/.env.production.example .env && $EDITOR .env    # see above

# 3. Point DNS at the host first -- Caddy needs to answer the ACME challenge.
dig +short $DEPLOY_DOMAIN

# 4. Start.
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
```

Migrations run automatically: the `migrate` service applies `alembic upgrade
head` and the API waits for it to complete successfully.

## Health checks

```bash
# External readiness -- database, queue, llm, each reported separately.
curl -fsS https://$DEPLOY_DOMAIN/ready | jq

# API liveness -- from inside the container. See the warning below.
docker compose exec -T api curl -fsS http://127.0.0.1:8000/health

# Container health, including the API's image-level HEALTHCHECK.
docker compose ps
```

`/ready` reports each component separately and returns `ready: false` if any is
down — verified by stopping Redis and watching it flip, then recover without
restarting the API.

### ⚠ Do not check `/health` through the frontend

`frontend/nginx.conf` proxies `/api/`, `/docs`, `/openapi.json` and
`location = /ready` to the API. **There is no `/health` location**, so a request
for it falls through to `location /` → `try_files $uri $uri/ /index.html` and is
answered by the SPA.

Measured against the real `nginx.conf`, with and without the API running:

| Request | API running | API stopped |
|---|---|---|
| `https://$DOMAIN/ready` | `200` + the readiness JSON | **`502`** — `curl -fsS` fails, correctly |
| `https://$DOMAIN/health` | `200` + `<!doctype html>` | **`200`** + `<!doctype html>` — **`curl -fsS` still succeeds** |

So `curl -fsS https://$DOMAIN/health` reports success while the API is entirely
down. It is not a liveness check; it is a check that nginx is serving the SPA.
**Use `/ready` externally, and `/health` only from inside the container.**

A quick way to tell which one you are talking to:

```bash
curl -s https://$DEPLOY_DOMAIN/health | head -c 40
#   starts with "<!doctype html" -> you are reading the SPA, not a probe
```

### Container health

`backend/Dockerfile` defines

```dockerfile
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=4 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1
```

so the API container reports `healthy`/`unhealthy` in `docker compose ps` even
though the Compose files declare no `healthcheck:` for it — it is carried by the
image. Postgres, Redis and the worker declare theirs in `docker-compose.yml`.
`caddy`, `frontend` and `migrate` have none: for those, `restart: always` covers
a crash, but a hung-but-listening process is caught only by the HTTP checks
above.

Post-deploy verification, in order:

```bash
scripts/smoke-test.sh https://$DEPLOY_DOMAIN       # submit -> gate -> approve
scripts/abuse-check.sh https://$DEPLOY_DOMAIN      # limits, isolation, outage
```

`abuse-check.sh` asks the stack which providers it is running and refuses to
continue unless they are `stub fixture`, so it cannot hammer a live-model
deployment. The offline profile is what this deployment runs, so it does apply
here.

## Rollback

Images are tagged by commit, so rollback is a checkout and a restart:

```bash
git log --oneline -5
git checkout <previous-sha>
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
```

**Migrations are the part that needs thought.** Alembic downgrades are written
and tested in both directions, but rolling an application back across a
migration that dropped a column loses the data in it. The procedure:

1. Roll the application back first and confirm `/ready`.
2. Only downgrade the schema if the new revision is actually incompatible:
   `docker compose run --rm migrate alembic downgrade -1`.
3. If the forward migration was destructive, restore from the backup below
   instead of downgrading.

## Backups

```bash
# Nightly, to the host filesystem; copy off-host for anything that matters.
docker compose exec -T postgres pg_dump -U agentflow agentflow \
  | gzip > "backup-$(date -u +%F).sql.gz"
```

Restore:

```bash
gunzip -c backup-YYYY-MM-DD.sql.gz \
  | docker compose exec -T postgres psql -U agentflow -d agentflow
```

Retention deletes visitor research after `DATA_RETENTION_DAYS`, so a backup
older than that window will restore data the retention policy has deleted.
Keep backups for operational recovery, not as an archive.

## What is deliberately not here

- **No Kubernetes, Terraform or service mesh.** One VM and a Compose file is
  the right amount of infrastructure for this, and anything more would be
  resume-driven.
- **No CDN or multi-region.** No performance target requires it, and none is
  claimed.
- **No autoscaling.** The worker's concurrency is capped deliberately, because
  the binding constraint is a provider allowance rather than CPU.
