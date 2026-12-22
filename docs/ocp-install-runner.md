# OpenShift install runner

`ocp-install-runner` is the root-owned host service that runs allowlisted
Ansible pipeline plays for the Airgap UI (`ocp-metal-ui`), replacing
Semaphore + MariaDB with file-based job handoff and PostgreSQL job tracking
(`job_runs` / `job_run_logs` in `ocp-metal-ui-db` on `127.0.0.1:5433`).

## Install state

`payload/ks.cfg` installs the runner, its systemd units, and its config file
into the edge host at build time, left **disabled** by default:

- `/usr/local/sbin/ocp-install-runner` (root:root, `0750`)
- `/etc/systemd/system/ocp-install-runner.path` (`0644`, disabled)
- `/etc/systemd/system/ocp-install-runner.service` (`0644`)
- `/etc/sysconfig/ocp-install-runner` (root:root, `0600`, `OCP_INSTALL_ENABLED=0`)

Nothing runs until an operator explicitly sets `OCP_INSTALL_ENABLED=1` in
`/etc/sysconfig/ocp-install-runner` and enables `ocp-install-runner.path`.

## Enabling the runner

```bash
sudo sed -i 's/^OCP_INSTALL_ENABLED=.*/OCP_INSTALL_ENABLED=1/' /etc/sysconfig/ocp-install-runner
sudo systemctl enable --now ocp-install-runner.path
```

Before pressing **Install** in the UI for any vault-backed job, unlock the
shared edge password on the host (held on tmpfs in `/run/site-vault.pass` for
15 minutes and shredded as soon as the play finishes):

```bash
sudo /usr/local/sbin/ocp-install-runner unlock
```

## Allowlisted multi-job contract (v2)

The runner accepts both v1 requests (step 03 install-only, backwards-compatible)
and v2 requests carrying `schema_version: 2` and `job_id`. Requests never
supply playbook paths, extra vars, tags, inventory overrides, or shell commands.
Only the five root-compiled pipeline steps below are permitted:

| Step | `job_id` | Playbook (under `/var/lib/edge-ansible`) | Vault / Unlock | Required files | Config flag |
| --- | --- | --- | --- | --- | --- |
| `01` | `mirror-images-from-disk` | `playbooks/mirror-imageset-to-edge.yaml` | Yes / Yes | None | `OCP_JOB_01_ENABLED=0` |
| `02` | `preconfigure-cluster` | `playbooks/ocp-preinstall-config.yaml` | No / No | None | `OCP_JOB_02_ENABLED=0` |
| `03` | `install-cluster` | `playbooks/ocp-cluster-install.yaml` (`OCP_INSTALL_PLAYBOOK`) | Yes / Yes | `install_config`, `agent_config`, `inventory` | Follows `OCP_INSTALL_ENABLED` (or `OCP_JOB_03_ENABLED`) |
| `04` | `postconfigure-cluster` | `playbooks/ocp-postinstall-config.yaml` | Yes / Yes | None | `OCP_JOB_04_ENABLED=0` |
| `05` | `install-operators` | `playbooks/ocp-operators.yaml` | Yes / Yes | None | `OCP_JOB_05_ENABLED=0` |

- Every job other than step `03` is **off by default** until its
  `OCP_JOB_xx_ENABLED=1` flag is explicitly enabled in
  `/etc/sysconfig/ocp-install-runner`.
- Unknown keys in `/etc/sysconfig/ocp-install-runner` invalidate the config and
  keep the runner disabled.
- Optional ordering guard: set `OCP_JOB_ENFORCE_ORDER=1` to refuse step `04`
  until a prior step `03` has succeeded and step `05` until a prior step `04`
  has succeeded (default `0`).
- One global `flock` ensures only one play runs at a time across all steps.

## Status and dual log output

For each request `<request_id>` in `<workspace>/ocp-install-requests/`:

- **Status file (`0644`):** `<workspace>/ocp-install-runner/status/<request_id>.json`
  carries `schema_version: 1`, `request_id`, `job_id`, `step_id`, `state`,
  `message`, `exit_code`, `log_path`, `redacted_log_path`, timestamps, and
  `heartbeat_at` (updated every 30 s while the play runs).
- **Raw log (`0600`, root-only):** `<workspace>/ocp-install-runner/logs/<request_id>.log`
  keeps the unredacted Ansible output for root troubleshooting.
- **Redacted log (`0644`, UI-readable):**
  `<workspace>/ocp-install-runner/logs/<request_id>.redacted.log` is streamed
  line-by-line by the runner with secret redaction (PEM private keys, Bearer/Basic
  tokens, URL credentials, pull-secret `auth` fields, CLI secret flags, and
  key/value or JSON/YAML block values matching `PASSWORD_LIKE`). `ocp-metal-ui`
  ingests only this redacted file into PostgreSQL `job_run_logs` for live UI
  tailing.

## Manual installation on an existing host

From a checkout or the OEMDRV `edge/` directory, as root:

```bash
install -m 0750 -o root -g root edge/ocp-install-runner /usr/local/sbin/ocp-install-runner
install -m 0644 edge/ocp-install-runner.path edge/ocp-install-runner.service /etc/systemd/system/
[ -e /etc/sysconfig/ocp-install-runner ] || install -m 0600 edge/ocp-install-runner.sysconfig /etc/sysconfig/ocp-install-runner
restorecon /usr/local/sbin/ocp-install-runner /etc/systemd/system/ocp-install-runner.* /etc/sysconfig/ocp-install-runner
systemctl daemon-reload
```

This leaves the runner off. Turn it on as shown above.

## Troubleshooting

- `journalctl -u ocp-install-runner.service` shows why a request was rejected
  and whether the config was refused ("config is not safe").
- No status ever appears: the path unit is disabled, `OCP_INSTALL_ENABLED` is
  not `1`, or the config file is not root-owned `0600`.
- "Run ... unlock on the edge host first": the unlock file is missing, too old,
  or unsafe. Unlock again. `unlock` saying "/run is not tmpfs" means the host
  is not set up as expected; do not work around it.
- Check an unlock without showing it: `stat -c '%U:%G %a %y' /run/site-vault.pass`.
  Never `cat` it.
- "The runner stopped before the play finished (reboot or kill)": the runner was
  killed or the host rebooted mid-play. On its next start it marks that status
  `failed` and moves the request into `failed/`, so it is never run again.
- "could not open the run log": the log or redacted log path is not a root-owned
  regular file with one link. Nothing was run, and the request is moved to
  `failed/`.
- Raw run logs are root-only (`0600`, `sudo cat`); UI-readable redacted logs
  are `0644` at `ocp-install-runner/logs/<request_id>.redacted.log`.
- "workspace layout is not safe": something other than root created
  `ocp-install-runner/` in the workspace. Remove it; the runner recreates it.
- Tests: `pytest scripts/tests/test_ocp_install_runner.py`.
