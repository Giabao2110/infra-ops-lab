# infra-ops-lab

[![ci](https://github.com/Giabao2110/infra-ops-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Giabao2110/infra-ops-lab/actions/workflows/ci.yml)

A personal infrastructure operations lab: four subnets joined by a Linux router,
three Linux distributions managed from one Ansible control node, a load balancer
in front of Apache and Nginx, partner SFTP with chroot, NFSv4, host firewalls,
fail2ban, two small Python tools with tests, and troubleshooting drills where I
broke things on purpose and fixed them.

> **Scope:** this is a personal learning lab, not a production system. Every
> "machine" is a Docker container running systemd, on one laptop. What has and
> has not been verified is listed in [Verification](#verification) and
> [Limitations](#limitations).

## What it shows

| Area | Implementation |
|---|---|
| Routing and NAT | `router01` (Debian 12): `ip_forward`, nftables with default-drop forward policy, masquerade to the uplink, DNAT publishing HTTP/HTTPS/SFTP to the edge network, per-rule counters ([template](ansible/roles/router/templates/nftables-router.conf.j2)) |
| DNS | dnsmasq on the router: `lab.internal` A and CNAME records from inventory, forwarding for everything else |
| Multi-distro Ansible | Rocky Linux 9, Debian 12, Ubuntu 24.04; OS-family variables; `validate:` on every config file (`sshd -t`, `nft -c`, `haproxy -c`, `visudo -c`); second run reports `changed=0` |
| Accounts and SSH | key-only admin user with sudo, leftover accounts removed, `PermitRootLogin no`, `PasswordAuthentication no`, `MaxAuthTries 3`, `AllowGroups` ([role](ansible/roles/ssh_hardening)) |
| Host hardening | fail2ban (journald backend, nftables bans), `ip_forward` off except on the router, ICMP redirect/source-route off, sensitive file modes, umask 027 |
| Host firewalls | the native tool per distribution: firewalld rich rules on Rocky, ufw on Ubuntu, nftables on Debian; every rule restricted by source subnet ([role](ansible/roles/firewall)) |
| Web and load balancing | Apache httpd and Nginx backends, HAProxy round robin with HTTP health checks, path routing for the app endpoint, TLS termination (self-signed), real client IP in backend logs |
| File services | SFTP chroot for a partner account (internal-sftp, keys outside the chroot); NFSv4 export with `root_squash` mounted on two clients |
| Compliance | `verify.yml` (fails on drift) and `audit.yml` (PASS/FAIL/WARN Markdown report, run before and after) |
| Python | `log_analyzer.py` (Nginx/Apache/HAProxy logs: status mix, top errors, p50/p95/p99, scan suspects, thresholds for alerting) and `health_check.py` (tcp/http/https/dns/tls checks, including "must be closed" firewall checks); 24 pytest tests |
| Troubleshooting | four drills with raw logs and write-ups, plus four real problems found while building ([docs/troubleshooting](docs/troubleshooting)) |
| Incident response | a simulated SSH brute force and web scan written up as timeline, analysis, follow-ups and runbook ([report](docs/incident-report-ssh-bruteforce.md)) |
| CI | GitHub Actions on every push/PR: yamllint, ansible-lint (production profile), pytest, bandit, hadolint, `docker compose config`, shell syntax/shellcheck, and a report-only Trivy + gitleaks scan ([ci.yml](.github/workflows/ci.yml), [triage notes](docs/security-scan.md)). The integration job (build the lab, run the playbook twice, verify) is manual on GitHub until it passes on the runner ([08](docs/troubleshooting/08-ci-integration-on-github-runner.md)). A Jenkinsfile run on a throwaway local Jenkins configured as code ([jenkins/](jenkins)) |

## Architecture

```mermaid
flowchart TB
  inet((Internet))
  uplink["uplink 10.88.0.0/24<br/>(Docker NAT)"]
  subgraph edge["edge 10.88.1.0/24"]
    client["client .10<br/>partner / user"]
  end
  subgraph mgmt["mgmt 10.88.10.0/24"]
    control["control .10<br/>Ansible, health checks"]
  end
  subgraph app["app 10.88.20.0/24"]
    debian01["debian01 .10 · Debian 12<br/>HAProxy :80/:443, SFTP chroot, NFS server"]
    rocky01["rocky01 .11 · Rocky 9<br/>Apache httpd, firewalld, NFS client"]
    ubuntu01["ubuntu01 .12 · Ubuntu 24.04<br/>Nginx, ufw, NFS client"]
  end
  router01{{"router01 · Debian 12<br/>ip_forward, nftables, dnsmasq<br/>.2 / .254"}}
  inet --- uplink --- router01
  client -- "DNAT :80 :443 :2222 only" --> router01
  control -- "ssh, http(s), stats" --> router01
  router01 --> debian01 & rocky01 & ubuntu01
  debian01 -- "web_pool (round robin)" --> rocky01 & ubuntu01
  debian01 -. "app_pool: /cgi-bin/" .-> rocky01
  rocky01 & ubuntu01 -. "NFSv4 /shared" .-> debian01
```

Traffic rules on the router (default drop):

| From → to | Allowed |
|---|---|
| mgmt → app | 22, 80, 443, 8404 (HAProxy stats), ICMP |
| mgmt, app → Internet | 80, 443, 123 only, masqueraded |
| edge → app | only what is DNAT'd: 80 and 443 to HAProxy, 2222 to SFTP on debian01 |
| app → mgmt | nothing |
| mgmt, app → router | DNS; SSH from mgmt only |

## Repository layout

```
compose.yaml            the six containers and four networks
images/                 Dockerfiles: systemd nodes (Rocky 9, Debian 12, Ubuntu 24.04), control node, client
ansible/                inventory, roles, playbooks (site.yml, verify.yml, audit.yml)
tools/                  log_analyzer.py, health_check.py (standard library only)
health/                 health check targets for the mgmt side and the edge side
tests/                  pytest for both tools, with log fixtures
scripts/lab.sh          up / provision / idempotent / verify / lint / traffic / logs / down
scripts/jenkins-local.sh  run the Jenkinsfile on a local Jenkins and clean up
Jenkinsfile, jenkins/   pipeline and Jenkins configuration as code
docs/                   evidence, troubleshooting write-ups, incident report, learning notes (Vietnamese)
```

## Run it

Requirements: Docker with Compose v2 (Docker Desktop on Windows/macOS or Docker
Engine on Linux, cgroup v2), Bash (Git Bash works on Windows), about 2 GB of disk
for images and 1 GB of RAM for the containers. The containers are privileged
(see Limitations), so run this only on a machine you control.

```bash
scripts/lab.sh up          # build images, start containers, wait for SSH
scripts/lab.sh provision   # ansible-playbook site.yml from the control node
scripts/lab.sh idempotent  # run it again; fails unless changed=0 everywhere
scripts/lab.sh verify      # verify.yml + health checks from mgmt and from the edge
scripts/lab.sh traffic 300 && scripts/lab.sh logs   # generate traffic, analyse the logs
scripts/lab.sh lint        # yamllint, ansible-lint, pytest (inside the control node)
scripts/lab.sh down        # remove containers, networks, volumes and lab images

# compliance report before/after
docker compose exec control ansible-playbook playbooks/audit.yml -e audit_report=/lab/.work/audit.md

# the Jenkinsfile on a throwaway Jenkins (commit first; it clones the local repo)
scripts/jenkins-local.sh
```

`scripts/lab.sh all` does up, provision, idempotent and verify in one go.
NFS needs the `nfsd` module in the Docker host's kernel; without it the NFS
roles and checks skip themselves.

## Verification

There are two kinds of evidence: the full lab run on my laptop (below), and
GitHub Actions, which runs only the checks that work on a hosted runner.

### GitHub Actions

| Job | Runs | Status (date, log) |
|---|---|---|
| yamllint + ansible-lint | every push to `main` and every PR | passed on 17 Nov 2026 (runs 44000375684, 44000648746) |
| pytest + bandit | every push/PR | passed on 17 Nov 2026 (same runs) |
| hadolint | every push/PR | passed on 17 Nov 2026 (same runs) |
| compose config + shell syntax | every push/PR | added on 9 Dec 2026, not run on GitHub yet |
| trivy + gitleaks (report only) | every push/PR | added on 9 Dec 2026, not run on GitHub yet; results go to the job summary and the `security-scan` artifact ([how to read them](docs/security-scan.md)) |
| integration (build lab, `site.yml` twice, verify) | manual (`workflow_dispatch`) | **failed** on 17 Nov 2026 in "Start the lab": first run, scripts not executable (fixed); second run, nodes did not accept SSH within 120 s. Cause not confirmed yet; made manual with more diagnostics ([08](docs/troubleshooting/08-ci-integration-on-github-runner.md)) |

The badge above shows the latest run on `main`.

### Laptop run (manual)

Run on a Windows 11 laptop with Docker Desktop (Engine 29.5.3, WSL2 kernel 6.18),
ansible-core 2.20.11, on 17 Nov 2026. Hosts: Debian 12.15, Rocky Linux 9.9,
Ubuntu 24.04.5; HAProxy 2.6.12, Apache 2.4.62, Nginx 1.24.0, fail2ban 1.0.2/1.1.0.
Commands and full output are in [`docs/evidence/`](docs/evidence/README.md).

| Check | Result |
|---|---|
| Audit before provisioning | 9 PASS, 27 FAIL, 4 WARN across 4 hosts ([report](docs/evidence/audit-before.md)) |
| `site.yml` first run | all 4 hosts, failed=0 |
| `site.yml` second run | **changed=0** on all 4 hosts |
| `verify.yml` | failed=0 (SSH policy, accounts, fail2ban, firewalls, router forwarding/NAT, web health, HAProxy pools, NFS) |
| Audit after provisioning | 38 PASS, 0 FAIL, 2 WARN for pending package updates ([report](docs/evidence/audit-after.md)) |
| Health checks from mgmt | 17/17, including HTTPS with certificate and hostname verification and TLS expiry |
| Health checks from the edge | 7/7: only DNAT'd 80/443/2222 reachable; router SSH, HAProxy stats, app and mgmt not reachable |
| SSH hardening | password method not offered, root refused, operator key + sudo works |
| SFTP | partner upload through router DNAT, chroot enforced, shell refused, real client IP logged |
| NFSv4 | mounted on two clients, cross-client read, `root_squash` maps root to 65534 |
| fail2ban | SSH attempts for invalid users from the edge client banned within a second |
| Log analysis | 460 requests through HAProxy: 5xx 1.52 % (simulated), p95 221 ms, scan source flagged; first run exposed a backend mismatch, fixed with path routing |
| Static checks | yamllint clean, ansible-lint production profile 0 failures, pytest 24 passed, hadolint clean, bandit no medium/high findings |
| Jenkins | Jenkins 2.580.2 (local, JCasC): pipeline SUCCESS, JUnit 24 passed |
| Troubleshooting drills | 4 drills reproduced, diagnosed and fixed (T1–T4) |
| Final run from scratch | after all fixes: rebuild, first run failed=0, second run changed=0, verify and health checks pass, teardown in 8 s ([raw-16](docs/evidence/raw-16-final-rerun-from-scratch.log)) |
| GitHub Actions | see the table above: static checks pass on GitHub; the integration job has not passed on a GitHub runner |

## Limitations

- **The full lab is verified only on the laptop run above.** On GitHub the
  integration job has not passed yet (see Verification).
- **Personal lab, containers, not production.** The "VMs" are containers on one
  host, sharing its kernel. The nodes run **privileged** with the host cgroup
  tree mounted so that systemd, firewalld, ufw and fail2ban behave like on a VM.
  That gives each container full control of the host kernel; it is acceptable
  on a disposable lab machine and never in production.
- Kernel-wide settings (`kernel.*` sysctls, kernel modules, NFS server threads)
  belong to the Docker host, not to the containers. The hardening role only sets
  per-namespace `net.*` keys, and NFS depends on the host's `nfsd`.
- No SELinux enforcement inside the Rocky container; on a real RHEL host httpd
  and NFS would also need SELinux contexts and booleans.
- The TLS certificate is self-signed for `www.lab.internal`; there is no CA,
  ACME, or certificate rotation.
- `opsadmin` has passwordless sudo because key-only accounts have no password.
  A real environment would use a password or MFA for sudo, or a PAM module.
- Logs stay on each host (rsyslog/journald); there is no central log store.
- fail2ban bans per IP. A partner behind shared NAT can be locked out (see the
  incident report).
- Pending package updates are reported, not applied.
- Not built here: FTPS, Windows/IIS, databases, DHCP, multi-site VPN, any real
  cloud resources.

## What I learned

- **Counters and captures on both ends beat guessing.** Every network problem
  in this lab was found by reading nftables counters or comparing tcpdump on two
  hosts, including two Docker networking issues I did not plan
  ([05](docs/troubleshooting/05-docker-networking-findings.md)).
- **A permissive environment hides mistakes.** The router's default route was on
  the wrong bridge, and it still "worked" until the strict firewall went in.
- **A stateful firewall turns asymmetric routing into a hard failure:** the
  router dropped the client's ACK as `ct state invalid` because it never saw the
  server's SYN-ACK.
- **Same symptom, different cause.** HAProxy marked a backend DOWN with `L4CON`
  (firewall reject) in one drill and `L4TOUT` (wrong DNS record) in another.
  Reading the check status and the server address told them apart.
- **Idempotency checks find real bugs.** The second run caught ufw resetting a
  sysctl that the hardening role had set.
- **Ansible only fixes what a task manages.** `authorized_key` did not reset a
  wrong file mode, so the role now enforces it explicitly.
- **Health checks have side effects.** A TCP probe of the SSH port counted as a
  failed login for fail2ban.
- **Order matters at shutdown too.** A hard NFS mount made a client unkillable
  after the server stopped first.
- **Logs answer questions you did not ask.** The analyzer showed that half of
  the app requests went to a backend that does not have the app.

## Built with AI assistants

I built this lab with an AI coding assistant (Claude). It drafted most of the
roles, scripts and documents and ran the commands on my laptop; the evidence
logs are the unedited output of those runs. Several fixes above came from
failures in those runs, not from the first draft. The Vietnamese learning notes
in [`docs/LEARNING_NOTES_vi.md`](docs/LEARNING_NOTES_vi.md) are my study guide
for explaining each part. The CI changes of 9 Dec 2026 (security scan,
manual integration job, diagnostics) were also drafted with the assistant;
their status in Verification is what GitHub has actually run.

## License

MIT. See [LICENSE](LICENSE).
