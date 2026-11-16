# 05: Docker networking problems found while building the lab

These were not planned drills. They happened while building the lab and each
one changed the design. Raw output for B and C:
[`raw-00`](../evidence/raw-00-dev-router-wrong-default-route.log) and
[`raw-00b`](../evidence/raw-00b-dev-dnat-masqueraded-by-docker.log). A was seen
as an SSH hang before the first evidence file existed, so there is no saved log
for it, and the cause given for A is the most likely explanation (Docker's
isolation rules for internal networks), not something I re-tested.

Background: the Docker host (the Docker Desktop VM here, the runner VM in CI)
has `br_netfilter` loaded (`net.bridge.bridge-nf-call-iptables = 1`). That means
frames switched *inside* a Linux bridge also pass through the host's iptables
chains. Docker's own rules were written for traffic that the host routes, so
they can hit traffic that a container (router01) routes.

## A. `internal: true` networks drop routed traffic

**Symptom.** The first version used `internal: true` for mgmt and app. SSH from
control (10.88.10.10) to debian01 (10.88.20.10) through router01 hung.
SSH from control to the router itself worked.

**Likely cause.** For an internal network Docker installs an isolation rule that drops
packets on that bridge whose source or destination is outside the network's
subnet. A packet routed by router01 from mgmt into app has source 10.88.10.10
on the app bridge, so it matched and was dropped on the host, before debian01.

**Fix.** mgmt and app became normal bridges with
`com.docker.network.bridge.enable_ip_masquerade: "false"`, and every host gets
its default route set to router01 at boot (`images/common/lab-init.sh`). The
"only through the router" property now comes from routing and from the router's
nftables policy, not from Docker.

## B. router01's default route pointed at the wrong bridge

**Symptom.** apt on the app hosts failed (`Unable to locate package
python3-apt`), and `socket.create_connection(("1.1.1.1", 443))` from ubuntu01
timed out. The router's forward chain showed `egress http/https: packets 0`
while `forward dropped by policy` kept growing.

**Diagnosis.**

```
$ docker compose exec router01 ip route
default via 10.88.20.1 dev eth0          <- the app bridge, not the uplink
10.88.0.0/24 dev eth1 ...                <- uplink is eth1
```

Once mgmt and app were ordinary bridges, each had a gateway address (.1) and
Docker picked the app bridge's gateway as router01's default route. Traffic for
the Internet left through eth0, so it never matched `oifname "eth1"` (egress
accept and masquerade) and fell into the drop policy.

Before the nftables rules existed, the same wrong path *seemed* to work: the
Docker Desktop VM NATs whatever leaves it, so ubuntu01 reached 1.1.1.1:443 even
though router01 was sending the traffic the wrong way. A permissive environment
hid a routing mistake that a strict firewall exposed.

**Fix.** `LAB_GATEWAY=10.88.0.1` for router01 in `compose.yaml`, plus an
`assert` in `roles/router/tasks/main.yml` that fails the play if the default
route is not on the uplink interface. The role also finds interface names by IP
address, because Docker does not keep eth0/eth1/eth2 stable between runs.

## C. Docker's masquerade rule rewrote the client's DNAT'd packets

**Symptom.** From the edge client, `curl http://<router>/` timed out. On
router01 the DNAT rule counted packets and tcpdump showed the SYN leaving
towards debian01, but conntrack kept the entry `[UNREPLIED]` and tcpdump on
debian01 captured nothing from the client's address. Pings from the router to
debian01 with the client-side source address worked, so L2 was fine.

**Diagnosis.** A read-only `nft list ruleset` on the Docker host before and
after one request showed exactly one counter moving that should not:

```
oifname != "br-<shared>" ip saddr 10.88.0.0/24 ... MASQUERADE    packets 170 -> 173
```

At that time the client and the router's uplink shared one Docker network
(10.88.0.0/24, NAT on). Docker's rule "masquerade anything from this subnet that
leaves through another interface" is meant for Internet traffic, but with
`br_netfilter` it also matched the router's forwarded SYN (source 10.88.0.10,
leaving on the app bridge) and rewrote the source to the app bridge's address.
debian01 saw a different client and answered the Docker host directly instead of
going back through router01, so the router's DNAT never completed.

**Fix.** Split the network: `uplink` 10.88.0.0/24 (Docker NAT on, only
router01) for Internet traffic, and `edge` 10.88.1.0/24 (Docker NAT off) for
outside clients. router01 DNATs on the edge interface and masquerades on the
uplink interface. The edge health checks then passed, including the negative
ones (no direct path from edge to app or mgmt).

## What this taught me

- Read counters before changing rules. In all three cases the counters on the
  router or on the host pointed at the exact rule involved.
- Capture on both ends. "Left the router" and "arrived at the server" are
  different facts; the gap between them is where the problem is.
- Container networking is not a cable. With `br_netfilter`, the host firewall
  sees bridged traffic too, and Docker's rules assume Docker owns the routing.
- A rule that only works because something else is too permissive is a latent
  bug. Make the assumption explicit (the default-route assert) so the play fails
  loudly instead.
