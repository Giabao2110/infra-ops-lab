# Rocky Linux 9 "VM": systemd as PID 1, sshd, python3 for Ansible.
# Everything else (web server, firewall, fail2ban...) is installed by Ansible.
FROM rockylinux/rockylinux:9

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ENV container=docker

RUN dnf -y install systemd dbus-broker openssh-server openssh-clients sudo python3 \
        iproute iputils procps-ng hostname passwd \
    && dnf clean all \
    && rm -rf /var/cache/dnf \
    # trim units that make no sense inside a container
    && find /usr/lib/systemd/system/sysinit.target.wants/ -mindepth 1 \
        ! -name systemd-tmpfiles-setup.service -delete \
    && rm -f /usr/lib/systemd/system/multi-user.target.wants/* \
             /etc/systemd/system/*.wants/* \
             /usr/lib/systemd/system/local-fs.target.wants/* \
             /usr/lib/systemd/system/sockets.target.wants/*udev* \
             /usr/lib/systemd/system/sockets.target.wants/*initctl* \
             /usr/lib/systemd/system/basic.target.wants/* \
    # /run/nologin is normally removed by systemd-user-sessions, which this
    # trimmed unit set never starts; without the file nothing blocks logins
    && rm -f /usr/lib/tmpfiles.d/systemd-nologin.conf \
    && systemctl enable sshd.service \
    && rm -f /etc/ssh/ssh_host_* \
    # bootstrap admin account, key injected at boot by lab-init.sh
    && useradd -m -s /bin/bash ansible && usermod -p '*' ansible \
    && echo 'ansible ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ansible \
    && chmod 0440 /etc/sudoers.d/ansible \
    # a leftover account with a weak password, removed by the users role
    && useradd -m -s /bin/bash labtest && echo 'labtest:labtest' | chpasswd

COPY images/common/lab-init.sh /usr/local/sbin/lab-init.sh
RUN chmod 0755 /usr/local/sbin/lab-init.sh

STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/usr/local/sbin/lab-init.sh"]
CMD ["/usr/sbin/init"]
