# Ansible control node (not managed by Ansible itself).
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv openssh-client \
        sshpass iproute2 iputils-ping traceroute tcpdump dnsutils curl ca-certificates git \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

COPY images/control/requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/ansible \
    && /opt/ansible/bin/pip install --no-cache-dir -r /tmp/requirements.txt

ENV PATH=/opt/ansible/bin:$PATH \
    ANSIBLE_CONFIG=/lab/ansible/ansible.cfg \
    ANSIBLE_COLLECTIONS_PATH=/usr/share/ansible/collections

COPY ansible/requirements.yml /tmp/requirements.yml
RUN ansible-galaxy collection install -r /tmp/requirements.yml -p /usr/share/ansible/collections

COPY images/control/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh

WORKDIR /lab/ansible
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["sleep", "infinity"]
