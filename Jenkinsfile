// Jenkins pipeline for the lab repository (runs on the local controller from
// jenkins/, see scripts/jenkins-local.sh). Mirrors the static part of the
// GitHub Actions workflow; the container integration test stays in Actions.
pipeline {
    agent any
    options {
        timeout(time: 15, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '10'))
    }
    environment {
        CI_VENV = '/opt/ci'
    }
    stages {
        stage('Checkout') {
            steps {
                checkout scm
                sh 'git log -1 --format="commit %h %s"'
            }
        }
        stage('YAML lint') {
            steps {
                sh '"$CI_VENV/bin/yamllint" -s .'
            }
        }
        stage('Ansible syntax check') {
            steps {
                dir('ansible') {
                    sh 'ANSIBLE_CONFIG=ansible.cfg "$CI_VENV/bin/ansible-playbook" --syntax-check playbooks/site.yml playbooks/verify.yml playbooks/audit.yml'
                }
            }
        }
        stage('Unit tests') {
            steps {
                sh 'mkdir -p reports && "$CI_VENV/bin/python" -m pytest -v --junitxml=reports/pytest.xml tests'
            }
            post {
                always {
                    junit 'reports/pytest.xml'
                }
            }
        }
        stage('Bandit') {
            steps {
                sh '"$CI_VENV/bin/bandit" -r tools -ll'
            }
        }
        stage('Smoke test the analyzer') {
            steps {
                sh '"$CI_VENV/bin/python" tools/log_analyzer.py tests/fixtures/*.log'
            }
        }
        stage('Package') {
            steps {
                sh '''
                    tar czf reports/infra-ops-lab-tools.tgz tools health
                    (cd reports && sha256sum infra-ops-lab-tools.tgz > SHA256SUMS && cat SHA256SUMS)
                '''
                archiveArtifacts artifacts: 'reports/*', fingerprint: true
            }
        }
    }
}
