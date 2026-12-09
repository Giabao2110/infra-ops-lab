#!/usr/bin/env bash
# Lab driver. Works on Linux and on Windows (Git Bash + Docker Desktop).
#
#   scripts/lab.sh up          build images and start the containers
#   scripts/lab.sh provision   run ansible/playbooks/site.yml
#   scripts/lab.sh idempotent  run site.yml again and fail unless changed=0 everywhere
#   scripts/lab.sh verify      compliance playbook + health checks from mgmt and edge
#   scripts/lab.sh lint        yamllint + ansible-lint + pytest (inside the control node)
#   scripts/lab.sh traffic N   send N mixed requests through the published frontend
#   scripts/lab.sh logs        run log_analyzer.py on the Nginx, Apache and HAProxy logs
#   scripts/lab.sh all         up, provision, idempotent, verify
#   scripts/lab.sh down        remove containers, networks, volumes and lab images
set -euo pipefail

cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1   # keep /lab/... paths intact under Git Bash

dc() { docker compose "$@"; }
ctl() { dc exec -T control "$@"; }

up() {
    dc up -d --build
    # wait until every systemd node accepts SSH from the control node;
    # keep the output quiet on success but print it on failure (the first CI run
    # threw it away and the log could not say which hosts were unreachable)
    local out
    out=$(mktemp)
    if ! ctl ansible all -m ansible.builtin.wait_for_connection -a "timeout=${LAB_WAIT_TIMEOUT:-120}" >"$out" 2>&1; then
        cat "$out" >&2
        rm -f "$out"
        echo "UP FAILED: not every node accepted SSH from the control node (see above)" >&2
        return 1
    fi
    rm -f "$out"
    dc ps
}

provision() { ctl ansible-playbook playbooks/site.yml "$@"; }

idempotent() {
    local out
    out=$(mktemp)
    ctl ansible-playbook playbooks/site.yml | tee "$out"
    # PLAY RECAP lines look like "host : ok=61 changed=0 unreachable=0 failed=0 ...".
    # One awk instead of grep pipes: with pipefail, 'grep -q' can make the writer
    # die of SIGPIPE and flip the result.
    if ! awk '/^[a-z0-9]+ +: ok=/ { n++; if ($0 !~ /changed=0 +unreachable=0 +failed=0/) bad++ }
              END { exit !(n > 0 && bad == 0) }' "$out"; then
        echo "IDEMPOTENCY FAILED: second run changed something (see recap above)" >&2
        rm -f "$out"
        return 1
    fi
    rm -f "$out"
    echo "IDEMPOTENCY OK: changed=0 and failed=0 on every host"
}

verify() {
    ctl ansible-playbook playbooks/verify.yml
    echo "== health checks from the control node (mgmt)"
    ctl python3 /lab/tools/health_check.py /lab/health/targets-mgmt.json
    echo "== health checks from the client (edge)"
    dc exec -T client python3 /lab/tools/health_check.py /lab/health/targets-edge.json
}

lint() {
    ctl sh -c 'cd /lab && yamllint -s . && cd ansible && ansible-lint && cd /lab && python3 -m pytest -q tests'
}

traffic() {
    local n=${1:-300}
    dc exec -T client sh -c "
        i=0
        while [ \$i -lt $n ]; do
            case \$((i % 10)) in
                0|1|2|3) p=/ ;;
                4|5|6)   p=/cgi-bin/report ;;
                7)       p=/missing-page ;;
                8)       p=/admin ;;
                9)       p=/index.html ;;
            esac
            curl -s -m 5 -o /dev/null http://10.88.1.254\$p
            i=\$((i + 1))
        done
        echo sent $n requests"
}

logs() {
    echo "== HAProxy (debian01)"
    dc exec -T debian01 cat /var/log/haproxy.log | ctl python3 /lab/tools/log_analyzer.py -
    echo "== Apache (rocky01)"
    dc exec -T rocky01 cat /var/log/httpd/lab_access.log | ctl python3 /lab/tools/log_analyzer.py -
    echo "== Nginx (ubuntu01)"
    dc exec -T ubuntu01 cat /var/log/nginx/access.log | ctl python3 /lab/tools/log_analyzer.py -
}

down() {
    # unmount NFS on the clients first; a hard mount whose server is gone hangs
    for h in rocky01 ubuntu01; do
        dc exec -T "$h" umount /mnt/shared 2>/dev/null || true
    done
    dc down -v --rmi local --remove-orphans
}

case "${1:-}" in
    up) up ;;
    provision) shift; provision "$@" ;;
    idempotent) idempotent ;;
    verify) verify ;;
    lint) lint ;;
    traffic) traffic "${2:-300}" ;;
    logs) logs ;;
    all) up; provision; idempotent; verify ;;
    down) down ;;
    *) sed -n '2,15p' "$0"; exit 1 ;;
esac
