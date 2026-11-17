#!/bin/sh
# Boot script for the lab "machines" (PID 1 wrapper, then exec systemd).
# It plays the part that DHCP and cloud-init play on a real VM:
#   - default route via the lab router instead of Docker's bridge gateway
#   - resolver pointing at the router's dnsmasq
#   - fresh SSH host keys per container
#   - bootstrap public key for the "ansible" user (like an EC2 key pair)
set -eu

if [ -n "${LAB_GATEWAY:-}" ]; then
    ip route replace default via "$LAB_GATEWAY"
fi

if [ -n "${LAB_DNS:-}" ]; then
    printf 'nameserver %s\nsearch lab.internal\noptions timeout:2 attempts:2\n' "$LAB_DNS" > /etc/resolv.conf
fi

if [ ! -f /etc/ssh/ssh_host_ed25519_key ]; then
    ssh-keygen -A >/dev/null 2>&1
fi

if [ -f /bootstrap/ansible_ed25519.pub ]; then
    install -d -m 700 -o ansible -g ansible /home/ansible/.ssh
    if [ ! -f /home/ansible/.ssh/authorized_keys ]; then
        install -m 600 -o ansible -g ansible /bootstrap/ansible_ed25519.pub /home/ansible/.ssh/authorized_keys
    fi
fi

exec "$@"
