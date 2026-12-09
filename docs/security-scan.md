# Security scan in CI: what runs and how to read it

The `security-scan` job in [ci.yml](../.github/workflows/ci.yml) runs on every
push to `main` and every pull request.

| Scanner | What it looks at | Output |
|---|---|---|
| Trivy 0.58.1 (`trivy fs`) | vulnerabilities in dependency manifests (`images/control/requirements.txt`), secrets in files, misconfigurations in the Dockerfiles | job summary table, artifact `security-scan/` with `trivy-fs.json`, `.sarif`, `.txt` |
| gitleaks 8.21.2 (`gitleaks git`) | secrets in the whole git history (checkout with `fetch-depth: 0`); matches are redacted in the report | job summary list, `gitleaks.sarif` in the same artifact |
| bandit (existing `python` job) | Python SAST for `tools/`, fails on medium/high | job log |
| hadolint (existing `dockerfiles` job) | Dockerfile lint, fails on findings | job log |

Both scanners run from their official container images at a fixed version.
Pinning the image digest as well would be stricter; that is left as a follow-up.

## Policy: report only, for now

Trivy and gitleaks run with `--exit-code 0`. The job fails only if a scanner
cannot run, not because of a finding. Reasons:

- The lab images are rebuilt from current distribution repositories on purpose
  (see `.hadolint.yaml`), so the finding count changes with upstream releases,
  not with this repository.
- Some findings are expected by design (below). Blocking on them would make CI
  red without telling anything new.

After the first CI run has been triaged, the plan is to fail the job on
CRITICAL vulnerabilities that have a fix and on any gitleaks finding that is
not a documented false positive (`.gitleaksignore`).

## Expected findings and how to classify them

| Finding | Classification | Why |
|---|---|---|
| Dockerfile runs as root / no `USER` (Trivy DS002) on the systemd node images | accepted (lab design) | systemd must be PID 1 as root to behave like a VM; see Limitations in the README |
| Privileged containers, host cgroup mount | not detected by Trivy (Compose is not a supported config type), but **known and accepted** for a disposable lab | stated in the README Limitations |
| `labtest:labtest` password in `images/node-debian12/Dockerfile` and the other node images | accepted, intentional | a weak account that the audit must find and Ansible must remove (audit before/after) |
| Private keys or tokens | must not exist | lab keys are generated at container start into Docker volumes, never committed |
| Vulnerabilities in `ansible-core` / `ansible-lint` ranges | fix if a patched version is inside the allowed range; otherwise record | `requirements.txt` holds ranges, not pins |

Each class:

- **fixed**: changed in the repository, with the commit noted here;
- **accepted**: by lab design, with the reason in this table;
- **false positive**: added to `.gitleaksignore` or a Trivy ignore file with a comment.

## Results

| Date | Run | Trivy | gitleaks | Notes |
|---|---|---|---|---|
| not yet | the job was added on branch `improve/ci-security-20261209` and has not run on GitHub; Trivy and gitleaks were not run locally either | | | fill in from the job summary after the first run |
