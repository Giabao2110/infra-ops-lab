# 08: the integration job fails on the GitHub runner

Status: **open, root cause not confirmed.** The integration job is manual
(`workflow_dispatch`) until a run on the runner passes. Everything else in CI
runs on every push and pull request.

## What happened

The first two pushes to GitHub (17 Nov 2026) ran the workflow. The lint,
pytest/bandit and hadolint jobs passed both times. The integration job failed
both times, in the step "Start the lab".

| Run | Commit | Failure |
|---|---|---|
| 44000375684 | `861da42` | `scripts/lab.sh: Permission denied` (exit 126). The scripts were committed from Windows without the executable bit. Fixed in the next commit (`96bdee0`, `git update-index --chmod=+x`). |
| 44000648746 | `96bdee0` | Images built and all six containers started at 02:09:35 UTC. `ansible all -m wait_for_connection -a timeout=120` then failed at 02:11:38 (exit 2), so at least one node did not accept SSH from the control node within 120 s. |

What the second run's log does and does not show:

- The output of `wait_for_connection` was sent to `/dev/null` by `lab.sh up`,
  so the log does not say **which** hosts were unreachable or why.
- The "Diagnostics on failure" step showed `systemctl --failed` answering with
  "0 loaded units listed" on router01, debian01, rocky01 and ubuntu01, so
  systemd was running as PID 1 in all four containers.
- `nft` was not found on router01. That is expected: nftables is installed by
  Ansible, which never ran.
- The `pull access denied for infra-ops-lab/debian12` line is harmless: Compose
  tries to pull the local image names before building them.

## Hypotheses (not tested)

The same commit passes end to end on Docker Desktop (Engine 29.5.3, WSL2 kernel
6.18), see [raw-16](../evidence/raw-16-final-rerun-from-scratch.log). The
runner is Docker Engine on Ubuntu 24.04 with a different kernel and iptables
setup. Before Ansible runs, the control node reaches router01 directly
(10.88.10.254 on mgmt) but reaches debian01, rocky01 and ubuntu01 only through
router01. Candidates, in the order I would check them:

1. **router01 does not forward before Ansible runs.** On Docker Desktop every
   container started with `ip_forward=1`
   ([raw-01](../evidence/raw-01-before-provisioning.log)), so the app nodes were
   reachable before the router role ran. A new network namespace on another
   kernel can start with `ip_forward=0`; then only router01 answers and the
   three app nodes time out.
2. **The runner's Docker iptables rules drop the routed traffic.** With
   `br_netfilter` loaded, frames inside each bridge pass the host's iptables
   chains (see [05](05-docker-networking-findings.md)). Docker Engine's rules on
   the runner may differ from the Docker Desktop VM.
3. **sshd or the bootstrap key was not ready in time** (slower start on the
   runner). Less likely: images were already built and 120 s is long for sshd.

## What changed in this branch

- `lab.sh up` keeps the `wait_for_connection` output and prints it when the
  step fails. The timeout can be raised with `LAB_WAIT_TIMEOUT`.
- The integration job runs only on `workflow_dispatch`. A red job on every push
  said nothing new, while the checks that do run on the runner were hidden
  behind it.
- The job prints runner facts first (kernel, Docker version, `br_netfilter`,
  `ip_forward`, `devconf_inherit_init_net`) and, on failure, per-node addresses,
  routes, `ip_forward`, sshd state, ICMP and an Ansible ping from the control node to
  every node, and the host's Docker iptables chains. One manual run should be
  enough to tell the three hypotheses apart.

## Next step

Run the job once by hand (Actions > ci > Run workflow), read the diagnostics,
and update this page with the confirmed cause and fix. If hypothesis 1 is
right, the fix is to enable forwarding on router01 at boot (in `lab-init.sh`,
for the router only), which matches the state the laptop runs already had.
