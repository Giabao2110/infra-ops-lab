# Incident report (simulated): SSH brute force and web path scan from one edge client

> Lab exercise. The "attacker" is the lab's own edge client (10.88.1.10). The
> activity was generated on purpose to practise detection, containment and
> write-up. Times are from the lab hosts' logs (UTC); the lab ran on
> 16 Nov 2026 UTC (17 Nov in Asia/Ho_Chi_Minh).

Evidence: [`raw-11-fail2ban.log`](evidence/raw-11-fail2ban.log),
[`raw-13-traffic-log-analyzer.log`](evidence/raw-13-traffic-log-analyzer.log),
[`raw-09-sftp-chroot.log`](evidence/raw-09-sftp-chroot.log).

## Summary

| | |
|---|---|
| Affected service | SFTP for partners on debian01 (published by router01 as edge:2222), public website (edge:80) |
| Source | 10.88.1.10 (edge network), the same address the partner normally uses |
| Detection | fail2ban `sshd` jail (journald); `log_analyzer.py` scan report on the HAProxy log |
| Impact | none: no successful login for an unknown user, no file changes; the partner was locked out for the length of the ban |
| Time to contain | under 1 second after the first invalid-user attempt (automatic ban) |

## Timeline (UTC)

| Time | Event | Source |
|---|---|---|
| 18:53:38 | `health_check.py` opens and closes a TCP connection to edge:2222; sshd logs `Connection closed by 10.88.1.10`; fail2ban counts it (`Found 10.88.1.10`) | sshd journal, `/var/log/fail2ban.log` |
| 18:53:51 | Partner `partner1` logs in with its key, uploads `invoice.csv`, session chrooted to `/srv/sftp/partner1` | sshd journal on debian01 |
| 18:54:00 | `Invalid user admin from 10.88.1.10 port 55204` | sshd journal |
| 18:54:00 | fail2ban bans 10.88.1.10: `Currently banned: 1`, address in nftables set `addr-set-sshd` (table `inet f2b-table`) | `fail2ban-client status sshd`, `nft list table inet f2b-table` |
| 18:54:00–01 | Next 5 attempts (`root`, `test`, `oracle`, `guest`, `pi`) get `Connection refused`; the ban rule rejects with ICMP port-unreachable | client output |
| 18:54:01 | The partner's own key also gets `Connection refused`: the ban is per IP, not per user | client output |
| 18:54:37 | Operator unbans 10.88.1.10 after confirming the activity was the exercise; partner SFTP works again | `fail2ban-client set sshd unbanip`, `/var/log/fail2ban.log` |
| 19:2x | 60 requests for `/probe-N.php` from 10.88.1.10 to the website | HAProxy log |
| after | `log_analyzer.py` flags `10.88.1.10` with 140 4xx answers across 62 distinct paths | raw-13 |

## Analysis

- **Why the ban came after one connection.** The jail runs in `mode = aggressive`
  with `maxretry = 3`. One invalid-user connection writes two matching lines
  ("Invalid user …" and "Connection closed by invalid user … [preauth]"), and one
  earlier failure from the same address was already counted. That earlier one
  was the lab's own TCP health check of port 2222, which connects and closes
  without speaking SSH; in aggressive mode fail2ban counts it. Three matches
  inside `findtime` (10 min) triggered the ban.
- **Lesson from that.** Monitoring that probes an SSH port from the same address
  as real users eats into their retry budget. Probe from an ignored address (the
  mgmt subnet here) or check the SSH banner instead of a bare connect.
- **Why the real client IP was visible.** router01 publishes SFTP with DNAT only
  (no SNAT), so debian01 logs and bans the real source address. If the router
  masqueraded inbound traffic, fail2ban would ban the router and lock out every
  partner at once.
- **Why the management network was safe.** `ignoreip` contains 10.88.10.0/24,
  so Ansible and operators cannot be banned by mistake.
- **Scan signal and its limits.** The 4xx count for 10.88.1.10 also includes the
  planned 404s from the lab's traffic generator, because the lab has a single
  edge client. In a real system you would compare against a baseline per client
  and look at the paths (`.php` probes on a site without PHP are a strong sign).
  The backends now log the real client too (X-Forwarded-For with `realip` /
  `mod_remoteip`); before that change they only saw the load balancer's address.

## What went well

- Detection and containment were automatic and fast.
- Password authentication was already disabled, so guessing could not succeed
  even without fail2ban (`Permission denied (publickey)`).
- SFTP users are chrooted and have no shell (`This service allows sftp connections only.`).

## What to improve (not done in the lab)

1. Partners behind a fixed IP should be allow-listed on the router
   (`ip saddr { … } tcp dport 2222`), so scanners never reach sshd at all.
2. A per-IP ban also blocks a legitimate partner who shares the address (NAT
   at the partner's office). Use longer `bantime` with `bantime.increment` for
   repeat offenders, and alert a human instead of silently banning partner IPs.
3. Ship fail2ban and HAProxy logs to a central place (EFK/Loki) so the timeline
   does not depend on logging into each host.
4. Run `log_analyzer.py --json` on a schedule and alert on `scan_suspects`.

## Runbook: suspected SSH brute force

1. **Confirm:** `journalctl -u ssh --since -1h | grep -E "Invalid user|Failed"`;
   count by source address.
2. **Check for success:** `journalctl -u ssh | grep Accepted`, `last -a`; any
   login from the suspicious address means a compromise investigation, not just
   a block.
3. **Contain:** `fail2ban-client status sshd`; if needed
   `fail2ban-client set sshd banip <ip>`, or block on the router/security group.
4. **Verify:** `nft list table inet f2b-table` shows the address; a new attempt
   gets refused.
5. **Communicate:** if the address belongs to a partner, call them before or
   right after banning.
6. **Close:** unban when cleared (`unbanip`), record the timeline, and add the
   follow-up items above to the backlog.
