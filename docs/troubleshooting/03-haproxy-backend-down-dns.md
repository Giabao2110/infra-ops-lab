# 03: A wrong DNS record makes HAProxy mark a healthy backend DOWN

Raw output: [`raw-T3-haproxy-backend-down-dns.log`](../evidence/raw-T3-haproxy-backend-down-dns.log).

HAProxy addresses its backends by name (`ubuntu01.lab.internal`) and re-resolves
them at run time through the router's dnsmasq (`resolvers labdns`). That is
convenient when servers move, and it means DNS is now part of the data path.

**Break.** A hand edit on router01 changes the record to an unused address:

```
host-record=ubuntu01.lab.internal,ubuntu01,10.88.20.21     # was 10.88.20.12
systemctl restart dnsmasq
```

**Symptom.**

- HAProxy log: `web_pool/ubuntu01 changed its IP from 10.88.20.12 to 10.88.20.21 by labdns/router`,
  then about 10 seconds later `Server web_pool/ubuntu01 is DOWN, reason: Layer4 timeout`.
- Stats: `web_pool/ubuntu01 DOWN L4TOUT 10.88.20.21:80`.
- The health check script from mgmt: 16/17 pass. The only failure is
  `dns ubuntu01: A 10.88.20.21 (want 10.88.20.12)`. Checking nginx on ubuntu01
  *by IP* still passes, so the server itself is fine.

**Diagnosis.**

1. The stats page shows the address HAProxy is using. 10.88.20.21 is not
   ubuntu01's address in the inventory (`group_vars/all.yml`) or in `compose.yaml`.
2. `dig +short @10.88.20.254 ubuntu01.lab.internal` returns `10.88.20.21`.
   `ping 10.88.20.21` gets no reply; `ping 10.88.20.12` does.
3. dnsmasq logs every query (`log-queries`), so the router shows who asked and
   what it answered: `query[A] ubuntu01.lab.internal from 10.88.20.10` →
   `config ubuntu01.lab.internal is 10.88.20.21`.
4. `L4TOUT`, not `L4CON`: nothing answers at 10.88.20.21, so the TCP connect just
   times out. In drill 02 a firewall actively rejected the connection instead.

**Fix.** `ansible-playbook playbooks/site.yml --limit router01`: the template
put the record back and the handler restarted dnsmasq (`changed=2`). HAProxy
picked up the right address on its next resolution and marked ubuntu01 UP.

**Lesson.** Same symptom as drill 02 (backend DOWN), different cause. The check
status (L4TOUT vs L4CON) and the server *address* on the stats page separate
them in seconds. DNS records that a load balancer depends on belong in version
control, like this lab's `lab_dns_records`, not in hand edits.
