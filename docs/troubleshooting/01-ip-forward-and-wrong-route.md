# 01: Router loses IP forwarding, then one host has the wrong default route

Raw output: [`raw-T1-ip-forward-and-route.log`](../evidence/raw-T1-ip-forward-and-route.log).

## Part A: `net.ipv4.ip_forward = 0` on router01

**Break.** `sysctl -w net.ipv4.ip_forward=0` on router01 (what a reboot does if
the setting was only changed at runtime and never written to `/etc/sysctl.d`).

**Symptom.** From the control node, 7 of 17 health checks passed. Everything
*behind* the router failed with timeouts (HTTP, SSH, TLS, egress), while
everything *on* the router still worked: SSH to router01 and all DNS queries
answered by its dnsmasq.

That split is the first clue: the router is alive, but it does not pass traffic
through.

**Diagnosis, hop by hop.**

| Test | Result | Meaning |
|---|---|---|
| `ping 10.88.10.254` (router, mgmt side) | reply | L2/L3 to the router is fine |
| `ping 10.88.20.254` (router, app side) | reply | still the router's own address, handled locally |
| `ping 10.88.20.11` (behind the router) | no reply | forwarding is the problem |
| `traceroute -I 10.88.20.11` | `* * *` from hop 1 | not even a "TTL exceeded" from the router: with forwarding off, packets for other hosts are dropped before TTL handling |
| nftables `forward` counters | did not move | packets never reached the forward hook, so it is not a filter rule |
| `sysctl net.ipv4.ip_forward` | `0` | root cause |
| `/etc/sysctl.d/60-router.conf` | `net.ipv4.ip_forward=1` | the persistent setting is right; the running value drifted |

**Fix.** `ansible-playbook playbooks/site.yml --limit router01` reported
`changed=1` (the sysctl task set the value back) and all 17 checks passed again.

**Prevention.** The value lives in `/etc/sysctl.d` (survives reboots), the
`verify.yml` play fails if forwarding is off on the router, and `audit.yml`
control NET-02 checks that only routers forward.

## Part B: ubuntu01's default route points at the Docker bridge

**Break.** `ip route replace default via 10.88.20.1` on ubuntu01. 10.88.20.1 is
the Docker bridge, a real next hop on the same subnet, so nothing complains.

**Symptom.** SSH from mgmt to ubuntu01 timed out ("Connection timed out during
banner exchange"). Every other host was fine, and HAProxy still showed ubuntu01
UP with L7OK, because HAProxy is on the same subnet and never needs a gateway.

**Diagnosis.** tcpdump on ubuntu01 with MAC addresses (`-e`):

```
3e:b5:17:cc:d5:d6 > 66:46:85:52:dc:f6  10.88.10.10.44920 > 10.88.20.12.22: Flags [S]    <- in from router01's MAC
66:46:85:52:dc:f6 > 96:9d:9f:4d:27:8b  10.88.20.12.22 > 10.88.10.10.44920: Flags [S.]   <- out to the Docker bridge's MAC
... the SYN-ACK is retransmitted, the handshake never completes
```

`ip neigh` maps 3e:b5:… to 10.88.20.254 (router01) and 96:9d:… to 10.88.20.1,
and `ip route get 10.88.10.10` confirms the reply path goes via 10.88.20.1. The
request and the reply take different paths (asymmetric routing).

Where does it break? A follow-up capture on the control node
([`raw-T1b`](../evidence/raw-T1b-asymmetric-route-where-dropped.log)) answered
that. My first guess, that the Docker host drops the SYN-ACK, was wrong:

- control **does** receive the SYN-ACK (from the Docker host's MAC, not the
  router's), so for control the TCP connection is open. That is why ssh reports
  "timed out during banner exchange" and not "connection timed out";
- control then sends its ACK and SSH banner the normal way, through router01;
- router01 never saw the SYN-ACK, so its conntrack table still has the
  connection in `SYN_SENT` and classifies the ACK as **invalid**
  (`conntrack -S` invalid count 44 → 57 during one attempt). The forward rule
  `ct state invalid drop` discards it;
- ubuntu01 never gets the ACK and keeps retransmitting the SYN-ACK.

A stateful firewall in the middle turns asymmetric routing into a hard failure.

**Fix.** `ip route replace default via 10.88.20.254`; SSH works again.

**Lesson.** "Some hosts can reach it and some cannot" points at routing on the
target, not at the service. Capturing with `-e` shows the next hop directly.
