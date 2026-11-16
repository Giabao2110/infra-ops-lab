#!/bin/sh
# Control node start-up: route via the router, generate lab SSH keys once.
#   /keys       private keys, only mounted here
#   /bootstrap  public bootstrap key, mounted read-only into the nodes
#   /partner    the SFTP partner's key pair, mounted into the client
set -eu

if [ -n "${LAB_GATEWAY:-}" ]; then
    ip route replace default via "$LAB_GATEWAY"
fi
if [ -n "${LAB_DNS:-}" ]; then
    printf 'nameserver %s\nsearch lab.internal\noptions timeout:2 attempts:2\n' "$LAB_DNS" > /etc/resolv.conf
fi

umask 077
mkdir -p /keys /bootstrap /partner
for k in ansible ops; do
    [ -f "/keys/${k}_ed25519" ] || ssh-keygen -q -t ed25519 -N '' -C "${k}@infra-ops-lab" -f "/keys/${k}_ed25519"
done
[ -f /partner/partner_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -C "partner1@infra-ops-lab" -f /partner/partner_ed25519
cp /partner/partner_ed25519.pub /keys/partner_ed25519.pub
chmod 0644 /partner/partner_ed25519.pub
cp /keys/ansible_ed25519.pub /bootstrap/ansible_ed25519.pub
chmod 0644 /bootstrap/ansible_ed25519.pub

exec "$@"
