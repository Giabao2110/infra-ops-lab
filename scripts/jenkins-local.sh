#!/usr/bin/env bash
# Run the Jenkinsfile on a throwaway local Jenkins controller.
#
#   scripts/jenkins-local.sh          build image, start Jenkins, run the job, print the console, stop
#   KEEP=1 scripts/jenkins-local.sh   leave Jenkins running on http://127.0.0.1:8080 (user admin)
#
# Jenkins is configured as code (jenkins/casc.yaml): one pipeline job that clones
# this repository from a read-only bind mount (file:///repo, branch main), so
# commit before running it. The admin password is random per run.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1

IMG=infra-ops-lab/jenkins:local
NAME=infra-ops-lab-jenkins
URL=http://127.0.0.1:8080
SRC=$(pwd -W 2>/dev/null || pwd)          # Git Bash needs a Windows path for -v
PASS=$(openssl rand -hex 16)
JAR=$(mktemp)
# Git Bash ships a native Windows curl.exe: it cannot open /tmp/... or /dev/null
NULL=/dev/null
if command -v cygpath >/dev/null 2>&1; then JAR=$(cygpath -m "$JAR"); NULL=NUL; fi

cleanup() {
    rm -f "$JAR"
    if [ "${KEEP:-0}" != "1" ]; then docker rm -f "$NAME" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT

docker build -q -t "$IMG" jenkins >/dev/null
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -p 127.0.0.1:8080:8080 \
    -e JENKINS_ADMIN_PASSWORD="$PASS" \
    -e JAVA_OPTS="-Xmx512m -Djenkins.install.runSetupWizard=false -Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true" \
    -v "$SRC:/repo:ro" "$IMG" >/dev/null

echo "waiting for Jenkins..."
for _ in $(seq 1 90); do
    code=$(curl -s -o "$NULL" -w '%{http_code}' -u "admin:$PASS" "$URL/job/infra-ops-lab/api/json" || true)
    [ "$code" = "200" ] && break
    sleep 2
done
[ "$code" = "200" ] || { docker logs --tail 50 "$NAME"; echo "Jenkins did not come up" >&2; exit 1; }
curl -s -u "admin:$PASS" "$URL/api/json?tree=mode,nodeDescription" ; echo
docker exec "$NAME" sh -c 'cat /var/jenkins_home/jenkins.install.InstallUtil.lastExecVersion 2>/dev/null' \
    | sed 's/^/Jenkins version: /'
echo

# A password login needs a CSRF crumb tied to the web session; an API token
# does not. Use the session once to create a token, then use the token.
crumb=$(curl -s -c "$JAR" -u "admin:$PASS" "$URL/crumbIssuer/api/json" | sed -E 's/.*"crumb":"([^"]+)".*/\1/')
TOKEN=$(curl -s -b "$JAR" -u "admin:$PASS" -H "Jenkins-Crumb: $crumb" \
    --data 'newTokenName=lab-script' \
    "$URL/me/descriptorByName/jenkins.security.ApiTokenProperty/generateNewToken" \
    | sed -E 's/.*"tokenValue":"([^"]+)".*/\1/')
code=$(curl -s -o "$NULL" -w '%{http_code}' -u "admin:$TOKEN" -X POST "$URL/job/infra-ops-lab/build")
[ "$code" = "201" ] || { echo "could not queue the build (HTTP $code)" >&2; exit 1; }
echo "build queued (HTTP $code)"

for _ in $(seq 1 150); do
    res=$(curl -s -u "admin:$PASS" "$URL/job/infra-ops-lab/lastBuild/api/json?tree=result,building,number,duration" || true)
    case "$res" in *'"building":false'*'"result":"'*) break ;; esac
    sleep 3
done
echo "$res"
echo "----- console -----"
curl -s -u "admin:$PASS" "$URL/job/infra-ops-lab/lastBuild/consoleText"
echo "----- tests -----"
curl -s -u "admin:$PASS" "$URL/job/infra-ops-lab/lastBuild/testReport/api/json?tree=passCount,failCount,skipCount"; echo
case "$res" in *'"result":"SUCCESS"'*) exit 0 ;; *) exit 1 ;; esac
