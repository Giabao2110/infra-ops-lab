# Ubuntu 24.04 "VM": systemd as PID 1, sshd, python3 for Ansible.
FROM ubuntu:24.04

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ENV container=docker DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends systemd systemd-sysv dbus \
        openssh-server sudo python3 python3-apt iproute2 iputils-ping procps ca-certificates \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && rm -f /lib/systemd/system/multi-user.target.wants/* \
             /etc/systemd/system/*.wants/* \
             /lib/systemd/system/local-fs.target.wants/* \
             /lib/systemd/system/sockets.target.wants/*udev* \
             /lib/systemd/system/sockets.target.wants/*initctl* \
             /lib/systemd/system/sysinit.target.wants/systemd-tmpfiles-setup* \
    # Ubuntu 24.04 uses socket activation for sshd; a plain service is simpler here
    && (systemctl disable ssh.socket 2>/dev/null || true)

RUN systemctl enable ssh.service \
    && rm -f /etc/ssh/ssh_host_* \
    && useradd -m -s /bin/bash ansible && usermod -p '*' ansible \
    && echo 'ansible ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ansible \
    && chmod 0440 /etc/sudoers.d/ansible \
    && useradd -m -s /bin/bash labtest && echo 'labtest:labtest' | chpasswd

COPY images/common/lab-init.sh /usr/local/sbin/lab-init.sh
RUN chmod 0755 /usr/local/sbin/lab-init.sh

STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/usr/local/sbin/lab-init.sh"]
CMD ["/sbin/init"]
