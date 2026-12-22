# `ocp_cluster_install_wait`

Waits for an OpenShift agent-based install to finish with
`openshift-install-fips agent wait-for bootstrap-complete`, then
`install-complete`. It re-attaches once after a timeout or error, keeps
`auth/` at 0700/0600, writes a completion stamp, and reports the API and
console URLs. It never rebuilds the ISO and never reboots a node, so it is
safe to re-run at any point of an install.

The install dir layout and how to read the credentials are in
[docs/ocp-install.md](../../../../docs/ocp-install.md).

## Quick start

After the nodes booted the agent ISO:

```bash
ansible-playbook -i examples/hosts.yml examples/playbook.yml
```

## What it does

1. If `<install_dir>/.btb-install-complete.json` and `auth/kubeconfig`
   exist, it only reports the cluster facts (no wait).
2. Otherwise it checks its hard dependencies (the installer state
   `.openshift_install_state.json`, `flock`, `timeout`) and fails with a
   clear message when one is missing. It then writes
   `<install_dir>/.btb-install-started.json` (the agent ISO stamp sum, no
   times). From then on `ocp_cluster_agent_iso` refuses a rebuild and
   `ocp_cluster_node_boot` a reboot unless forced. The marker stays when
   the wait fails.
3. It runs up to `1 + resume_count` attempts within
   `timeout_minutes` overall. Each attempt runs `bootstrap-complete` and,
   if that exits 0, `install-complete`. Both re-attach to a running
   install. Each command runs under:
   - `flock -n <install_dir>/.btb-install.lock` so two runs never wait at
     once (the second fails at once with exit 75);
   - `timeout` set to the time left before the outer deadline (exit 124
     when it is reached).

   Between attempts it pauses `retry_delay_seconds` (clamped to the time
   left), so a fast failure does not use up every attempt at once.
4. On success it checks `auth/` holds both files, sets 0700/0600 (root
   stays the owner), reads the API URL from the kubeconfig with `no_log`,
   and writes `.btb-install-complete.json` (URLs only, no secrets, no
   times). `ocp_cluster_agent_iso` sets the same `auth/` modes at build
   time; both roles do it so each works on its own.

The console URL is derived, not read: the kubeconfig API host
`api.<cluster>.<domain>` becomes
`console-openshift-console.apps.<cluster>.<domain>`. That is right for a
default cluster; a custom console route is not detected.

### Long waits over SSH

One `wait-for` task can block for up to `timeout_minutes` (120 by
default) with no output. Over SSH an idle connection may be dropped
first. Set `ServerAliveInterval` (for example
`ansible_ssh_common_args: -o ServerAliveInterval=60`), or run the play on
the edge host itself with `connection: local`.

## Variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `ocp_cluster_install_wait_install_dir` | `ocp_cluster_install_dir`, else `/opt/ocp/baremetal/4.20.36/install` | Dir the ISO was built in |
| `ocp_cluster_install_wait_installer_bin` | `<install_dir>/../openshift-install-fips` | Installer binary |
| `ocp_cluster_install_wait_timeout_minutes` | `120` | Outer limit for all attempts |
| `ocp_cluster_install_wait_resume_count` | `1` | Re-attach this many times after a failure |
| `ocp_cluster_install_wait_retry_delay_seconds` | `60` | Pause between attempts |
| `ocp_cluster_install_wait_log_level` | `info` | `--log-level` |
| `ocp_cluster_install_wait_force` | `ocp_cluster_install_force` or `false` | Wait again even when stamped complete |

Facts set: `ocp_cluster_install_wait_kubeconfig`,
`ocp_cluster_install_wait_kubeadmin_password_file`,
`ocp_cluster_install_wait_api_url`, `ocp_cluster_install_wait_console_url`.

## Optional-component matrix

| Piece | Default | Off means |
| --- | --- | --- |
| Resume | 1 | `resume_count: 0` fails on the first non-zero exit |
| Whole role | on in the entry playbook | Watch with `openshift-install agent wait-for` by hand |

Hard dependencies: the installer binary and its state in the install dir
(from `ocp_cluster_agent_iso` or a manual `agent create image`), and
`flock` and `timeout` (util-linux, coreutils; both on RHEL 9 by default).
The role asserts all three before it waits.

## Examples

Wait longer with two resumes:

```yaml
- hosts: edge
  become: true
  roles:
    - role: ocp_cluster_install_wait
      vars:
        ocp_cluster_install_wait_timeout_minutes: 180
        ocp_cluster_install_wait_resume_count: 2
```

## Tags

`ocp_cluster_install_wait`, `install_wait`.

## Troubleshooting

- **"there is no install to wait for"**: no `.openshift_install_state.json`
  in the install dir. Wrong dir, or the ISO was never built there.
- **"not found on the host"**: install `util-linux` or `coreutils`.
- **Exit 75, "another run"**: a second play is already waiting on this
  install dir. Let it finish, or stop it.
- **Exit 124**: the outer limit was reached. Re-run the role; it
  re-attaches without rebooting anything. Check node consoles and
  `<install_dir>/.openshift_install.log`.
- **"auth/kubeconfig ... is missing"**: the files are written at ISO build
  time. Restore them from a backup of the install dir; the cluster cannot
  be reached without them.
- **Wrong console URL**: it is derived from the kubeconfig API host
  (`api.<cluster>.<domain>` → `console-openshift-console.apps.<cluster>.<domain>`).

## Check mode

`--check` reports what it would wait for and runs nothing. For a finished
install it still reads the facts (read-only) but does not rewrite the
stamp.
