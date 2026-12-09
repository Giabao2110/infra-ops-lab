# Verification evidence

Raw command output from running the lab on a Windows 11 laptop on
17 Nov 2026 (Asia/Ho_Chi_Minh; container logs show UTC, 16 Nov). Environment:
Docker Desktop with Docker Engine 29.5.3 (WSL2, kernel 6.18), Docker Compose
v5.1.4, ansible-core 2.20.11 with ansible.posix 2.2.2 and community.general
14.0.1, Python 3.12 on the control node. Nothing in the logs was edited except
short `# NOTE` lines added at the top of a few files, which say what was added
and why. No local paths or secrets appear in the logs.

In the logs, `ctl` and `dc` are shell helpers for `docker compose exec -T control`
and `docker compose exec -T <service>`; `hp` prints HAProxy server states from
the runtime API.

## Main run

| # | What | Result | Log |
|---|---|---|---|
| 01 | Fresh containers, before Ansible | password login to `labtest` works; sshd defaults (`passwordauthentication yes`, `maxauthtries 6`); `ip_forward=1` in every container | [raw-01](raw-01-before-provisioning.log) |
| 02 | `audit.yml` before | 9 PASS, 27 FAIL, 4 WARN over 4 hosts ([report](audit-before.md)) | [raw-02](raw-02-audit-before.log) |
| 03 | `site.yml`, first run | failed=0; changed 25 (router01), 48 (debian01), 33 (rocky01), 30 (ubuntu01) | [raw-03](raw-03-site-first-run.log) |
| 04 | `site.yml`, second run | **changed=0, failed=0 on all 4 hosts** (the verdict line was a script bug, see the note in the file) | [raw-04](raw-04-site-second-run-idempotent.log), [raw-04b](raw-04b-idempotency-recheck.log) |
| 05 | `verify.yml` | failed=0: sshd policy, leftover accounts gone, fail2ban, per-distro firewall, router forward/NAT, web health, HAProxy pools, NFS root_squash | [raw-05](raw-05-verify.log) |
| 06 | `audit.yml` after | 38 PASS, 0 FAIL, 2 WARN (pending package updates) ([report](audit-after.md)) | [raw-06](raw-06-audit-after.log) |
| 07 | `health_check.py` | mgmt 17/17 (HTTP, HTTPS, TLS expiry, SSH, DNS A/CNAME/forwarding, egress allowed/blocked, NFS closed); edge 7/7 (only DNAT'd 80/443/2222 open); round robin; HTTPS verified against the lab certificate | [raw-07](raw-07-health-checks.log) |
| 08 | SSH hardening from outside | password method no longer offered; root refused; `opsadmin` key + sudo works on 3 hosts; `labtest`/`ubuntu` removed | [raw-08](raw-08-ssh-hardening.log) |
| 09 | SFTP through the router | partner uploads via edge:2222 → DNAT; chroot (`ls /` shows only `upload`), `cd /etc` fails, shell refused; sshd logs the real client IP | [raw-09](raw-09-sftp-chroot.log) |
| 10 | NFSv4 | export with `fsid=0`; mounted on rocky01 + ubuntu01 (vers=4.2, in fstab); file written on one client read on the other; owned by 65534 (root_squash); 2049 closed from mgmt | [raw-10](raw-10-nfs.log) |
| 11 | fail2ban | invalid-user attempts from the edge client → 10.88.1.10 banned (nftables set), further attempts refused, unban restores SFTP | [raw-11](raw-11-fail2ban.log) |
| 12 | Firewall and routing state | router ruleset with counters, traceroute through the router, nftables/firewalld/ufw listings, app → mgmt blocked | [raw-12](raw-12-firewall-routing.log) |
| 13a | Traffic + `log_analyzer.py` (first) | found two config problems: 80× 404 on `/cgi-bin/report` (half went to nginx) and backends logging the LB address | [raw-13a](raw-13a-traffic-finds-backend-mismatch.log) |
| 13 | Same, after the fix | HAProxy 460 requests, 5xx 1.52 % (simulated app errors), p95 221 ms; 0× 404 on `/cgi-bin/`; scan suspect `10.88.1.10` (140× 4xx, 62 paths); backends log the client IP; `--max-p95-ms 150` exits 2 | [raw-13](raw-13-traffic-log-analyzer.log) |
| 14 | Static checks and versions | yamllint clean, ansible-lint production profile 0 failures, pytest 24 passed, hadolint clean on 5 Dockerfiles; package versions on every host | [raw-14](raw-14-lint-tests-versions.log) |
| 15 | Jenkins | local Jenkins 2.580.2 configured as code; pipeline SUCCESS in 15.6 s, JUnit 24 passed, artifact archived with SHA-256 | [raw-15](raw-15-jenkins-pipeline.log) |
| 16 | Final run from scratch, after every fix above | images rebuilt; first run failed=0; **second run changed=0** (`IDEMPOTENCY OK`); `verify.yml` failed=0; health 17/17 + 7/7; audit 38 PASS / 0 FAIL / 2 WARN; lint + 24 tests pass; `lab.sh down` in 8 s | [raw-16](raw-16-final-rerun-from-scratch.log) |

## Troubleshooting drills

| Drill | Log | Write-up |
|---|---|---|
| T1 router `ip_forward=0`; wrong default route on ubuntu01 | [raw-T1](raw-T1-ip-forward-and-route.log), [raw-T1b](raw-T1b-asymmetric-route-where-dropped.log) | [01](../troubleshooting/01-ip-forward-and-wrong-route.md) |
| T2 firewalld runtime rule removed, HAProxy L4CON | [raw-T2](raw-T2-firewalld-blocks-http.log) | [02](../troubleshooting/02-firewalld-blocks-http.md) |
| T3 wrong DNS record, HAProxy L4TOUT | [raw-T3](raw-T3-haproxy-backend-down-dns.log) | [03](../troubleshooting/03-haproxy-backend-down-dns.md) |
| T4 `authorized_keys` 0666 | [raw-T4](raw-T4-ssh-key-permissions.log), [raw-T4a](raw-T4a-ansible-did-not-fix-key-mode.log) | [04](../troubleshooting/04-ssh-key-permissions.md) |

## Problems found while building (not planned)

| Log | What |
|---|---|
| [raw-00](raw-00-dev-router-wrong-default-route.log) | router01's default route on the app bridge; NAT/egress never matched |
| [raw-00b](raw-00b-dev-dnat-masqueraded-by-docker.log) | Docker's masquerade rule rewrote the client's DNAT'd packets (br_netfilter) |
| [raw-00c](raw-00c-dev-idempotency-check-caught-ufw.log) | second run not idempotent: ufw re-applied its own sysctl file |
| [raw-00d](raw-00d-dev-nfs-hard-mount-blocks-shutdown.log) | NFS client unkillable after the server stopped first (hard mount) |

Also fixed during the work, without a separate log: an EPEL mirror sending under
1 KB/s stalled the first official run for 10 minutes (dnf now uses
`fastestmirror`, `minrate`, `timeout`); `rocky01` had `curl-minimal` conflicting
with `curl`; nfsd refused to export overlayfs (export moved to a Docker volume);
`audit.yml` reported a false FAIL because `grep -q` under `pipefail` killed
`nft` with SIGPIPE.

## Not verified

- **GitHub Actions**: the repository was pushed on 17 Nov 2026. On GitHub the
  lint, pytest/bandit and hadolint jobs passed; the integration job failed in
  "Start the lab" and is now manual until the cause is found
  ([08](../troubleshooting/08-ci-integration-on-github-runner.md)). The full
  lab run is verified only on the laptop (this page).
- **Pending updates** were reported (WARN) but not applied.
- **FTPS, Windows/IIS, MySQL, DHCP, a second site over WireGuard, DAST/ZAP**:
  not part of this lab.
- **AWS or any real cloud**: nothing.
