# Local Jenkins controller for the lab's Jenkinsfile (personal lab, not production).
# Configured entirely as code: plugins.txt + casc.yaml (JCasC + Job DSL).
FROM jenkins/jenkins:lts-jdk21

USER root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/ci \
    && /opt/ci/bin/pip install --no-cache-dir pytest yamllint bandit "ansible-core>=2.18,<2.21" \
    && /opt/ci/bin/ansible-galaxy collection install -p /usr/share/ansible/collections ansible.posix community.general \
    # the job clones the bind-mounted repository, whose files belong to another user
    && git config --system --add safe.directory '*'

USER jenkins
COPY --chown=jenkins:jenkins plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt
COPY --chown=jenkins:jenkins casc.yaml /var/jenkins_home/casc.yaml

ENV CASC_JENKINS_CONFIG=/var/jenkins_home/casc.yaml \
    ANSIBLE_COLLECTIONS_PATH=/usr/share/ansible/collections
