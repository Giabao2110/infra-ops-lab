# 02: firewalld on rocky01 stops accepting HTTP from the load balancer

Raw output: [`raw-T2-firewalld-blocks-http.log`](../evidence/raw-T2-firewalld-blocks-http.log).

**Break.** Remove the *runtime* rich rule that allows 80/tcp from HAProxy
(10.88.20.10). The permanent configuration is untouched, which is what happens
when someone tests a change with `firewall-cmd` without `--permanent`, or the
other way round.

```
firewall-cmd --zone=public --remove-rich-rule='rule family="ipv4" source address="10.88.20.10/32" port port="80" protocol="tcp" accept'
```

**Symptom.**

- HAProxy marked rocky01 DOWN in both pools: `L4CON`, journal line
  `Server web_pool/rocky01 is DOWN, reason: Layer4 connection problem, info: "No route to host"`.
- Users saw no outage: all requests went to ubuntu01 (`served-by: ubuntu01` four
  times). In `app_pool` rocky01 is the only server, so `/cgi-bin/` would have
  returned 503: a degraded service, not a full outage.

**Diagnosis.**

1. What does the health check status say? `L4CON` means the TCP connection was
   refused or rejected. `L4TOUT` would mean no answer at all (see drill 03), and
   `L7STS` would mean TCP worked but HTTP returned the wrong code.
2. Does it depend on the source? From debian01: `curl: (7) Failed to connect`.
   From the control node (mgmt): `200`. Same server, same port, different
   result, so it is a filter, not the service.
3. Is the service listening? `ss -ltnp | grep :80` shows httpd on `0.0.0.0:80`.
4. Compare runtime and permanent firewall state:

   ```
   runtime:   ssh from mgmt, http from mgmt              <- http from 10.88.20.10 missing
   permanent: ssh from mgmt, http from 10.88.20.10, http from mgmt
   ```

   "No route to host" comes from firewalld's default reject
   (`icmp-host-prohibited`), which is why it is L4CON rather than a timeout.

**Fix.** `ansible-playbook playbooks/site.yml --limit rocky01`: the
`ansible.posix.firewalld` task (permanent + immediate) found the runtime rule
missing and added it back (`changed=1`). HAProxy brought rocky01 back UP after
two good checks (`rise 2`). `firewall-cmd --reload` would also have restored the
permanent set.

**Lesson.** On firewalld always check both views (`--list-all` and
`--permanent --list-all`). Health check codes tell you which layer to look at.
