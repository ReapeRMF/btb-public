# Installing the OpenShift cluster

The bare-metal install runs as three optional roles. Each one works on its
own, and the Semaphore template "03 - Install OCP Cluster" runs them in
order.

| Step | Role | Re-run behavior |
| --- | --- | --- |
| Build the agent ISO | `ocp_cluster_agent_iso` | Skipped when the input sums match |
| Boot the nodes from it | `ocp_cluster_node_boot` | Never reboots a node for a finished install |
| Wait for the install | `ocp_cluster_install_wait` | Re-attaches to a running install; skipped once complete |

## Running it

Semaphore: template **03 - Install OCP Cluster**
(`playbooks/ocp-cluster-install.yaml`), after 02.

By hand on the edge host, no UI and Semaphore off:

```bash
cd /var/lib/edge-ansible
ansible-playbook -i <inventory> playbooks/ocp-cluster-install.yaml \
  -e ocp_cluster_install_source_dir=/root/my-cluster   # optional
```

The play runs these steps in order. Each one is on by default and has its
own flag:

| Step | Flag | What it runs |
| --- | --- | --- |
| iso | `btb_install_step_iso_enabled` | `ocp_cluster_agent_iso`, publish on until the install finishes |
| boot | `btb_install_step_boot_enabled` | `ocp_cluster_node_boot` |
| wait | `btb_install_step_wait_enabled` | `ocp_cluster_install_wait` |
| eject | `btb_install_step_eject_enabled` | ISO eject (Redfish only) and unpublish, once the install finished |
| ocpadmin | `btb_install_step_ocpadmin_enabled` | `ocp_cluster_admin_user` (the `ocpadmin` cluster-admin login) |

The ocpadmin step is on by default (the maintainer's call, Dec 9 2026); set
`btb_install_step_ocpadmin_enabled=false` to skip it. The role's own
`ocp_cluster_admin_user_enabled=false` also skips its tasks. The play
prints which steps run and which are off, and ends with the console URL
and where the credentials are, never their contents.

**Setting a flag or knob.** The "03 - Install OCP Cluster" Semaphore
template does not allow extra CLI arguments, so set it as an extra
variable in the Semaphore environment the template uses (or in the edge
inventory or vars). From the command line, pass `-e`, for example
`-e btb_install_step_ocpadmin_enabled=false` or
`-e ocp_cluster_install_force=true`. A flag in the inventory wins over the
play's default, because the play sets no play vars for them. Existing
Semaphore projects need the hand edits in the
[Semaphore template notes](../collections/edge_host/roles/ocp_infra_edge_mirror_registry/README.md); a backup
restore only applies to a new project.

Play knobs (all optional; defaults come from the `ocp_cluster` block of
the edge vars):

| Variable | Default |
| --- | --- |
| `ocp_cluster_install_version` | first `openshift_releases` entry; required when that is empty or `latest` |
| `ocp_cluster_install_dir` | `ocp_cluster.install_dir`, else `/opt/ocp/baremetal/<version>/install` |
| `ocp_cluster_install_installer_bin` | `<ocp_cluster.installer_dir>/openshift-install-fips` (installer dir defaults to `/opt/ocp/baremetal/<version>`) |
| `ocp_cluster_install_source_dir` | `<UI workspace>/cluster-install` if it holds both files, else the install dir |
| `ocp_cluster_install_ui_workspace` | `/var/lib/ocp-metal-ui/ansible-workspace` |
| `ocp_cluster_install_node_inventory_file` | unset; the UI's node inventory, read as data (see below) |
| `ocp_cluster_install_publish_iso` | `true` (off once the install finished) |
| `ocp_cluster_install_publish_dir` | `<ocp_cluster.agent_iso_stage_dir>/ocp-agent` |
| `ocp_cluster_install_http_port` | `pxe_http_port`, else `8080` (the edge httpd; Quay owns port 80) |
| `ocp_cluster_install_iso_url` | `http://<hostname>.<domain>:<port>/<stage dir under /var/www/html>/ocp-agent/agent.x86_64.iso`; required when the stage dir is not under `/var/www/html` |
| `ocp_cluster_install_nodes` | the UI inventory's nodes, else `ocp_cluster.nodes` entries that have `bmc_address` |
| `ocp_cluster_install_force` | `false`; redo every step, also over a finished install |

Node boot is set with the role's own variables in the inventory or vault:
`ocp_cluster_node_boot_method` (`manual` by default,
`redfish_virtual_media`, `none`) and the shared iLO account
`ocp_cluster_node_boot_bmc_username` / `_bmc_password`. For Redfish, add
`bmc_address` to each entry of `ocp_cluster.nodes`, or let the UI
inventory supply it.

The play sets `PATH` to `/usr/local/bin` plus the controller's `PATH`,
like the other `ocp-*` plays. On the edge host the controller is the host,
so that is the host's `PATH`.

## The install dir

Default: `/opt/ocp/baremetal/<version>/install`, where `<version>` is
`ocp_cluster_install_version` or the first entry of `openshift_releases`.
The installer binary sits one level up
(`/opt/ocp/baremetal/<version>/openshift-install-fips`).

| Path | Written by | What it is |
| --- | --- | --- |
| `install-config.yaml`, `agent-config.yaml` | step 02 render | Inputs. The installer deletes them when it builds the ISO |
| `.btb-src/` (0700, files 0600) | `ocp_cluster_agent_iso` | Kept copy of the inputs, so a re-run can compare and rebuild |
| `.btb-agent-iso.json` (0600) | `ocp_cluster_agent_iso` | sha256 of both inputs and the installer, and the ISO name |
| `agent.x86_64.iso` | installer | The agent ISO |
| `.openshift_install_state.json` and friends | installer | Installer state; `wait-for` needs it |
| `auth/kubeconfig`, `auth/kubeadmin-password` | installer | Cluster-admin credentials (see below) |
| `.btb-nodes-booted.json` | `ocp_cluster_node_boot` | Which ISO the nodes were booted from. Blocks an ISO rebuild unless forced |
| `.btb-install-started.json` | `ocp_cluster_install_wait` | The wait started. Blocks an ISO rebuild and a node reboot unless forced |
| `.btb-install-complete.json` | `ocp_cluster_install_wait` | Install finished. Blocks a rebuild or reboot unless forced |

`ocp_cluster_install_force=true` makes all three roles redo their step,
including over a started or finished install. Use it only to reinstall the
cluster. A forced ISO rebuild removes `.btb-nodes-booted.json`,
`.btb-install-started.json` and `.btb-install-complete.json`, because they
describe the old install; the next boot and wait then run for the new ISO.

`ocp_cluster_install_dir` moves the install dir for all three roles at
once (each role's own `*_install_dir` still wins).

## Where the inputs come from

The play needs `install-config.yaml` and `agent-config.yaml` (and an
inventory for the node list). Either source works, and neither needs the
other:

- **Airgap UI (option A).** The UI writes the pair to
  `<workspace>/cluster-install/` in its `/ansible` workspace. On the edge
  host that mount is `ANSIBLE_HOST_DIR`, which the kickstart unit sets to
  `/var/lib/ocp-metal-ui/ansible-workspace`. The play uses
  `<workspace>/cluster-install` when it holds both files. The UI never
  runs the install itself; when the UI asks for one, the
  `ocp-install-runner` on the host copies the pair and the UI's node
  inventory into its run dir and runs this play with
  `ocp_cluster_install_source_dir`, `ocp_cluster_agent_iso_source_dir` and
  `ocp_cluster_install_node_inventory_file` pointing there.
- **Command line, no UI, Semaphore off.** Render the files with step 02
  (`ocp-preinstall-config.yaml` or `render_agent_install.yml`) into the
  install dir, or put them in any directory and pass
  `-e ocp_cluster_install_source_dir=/path/to/dir`.

**The UI node inventory is data, never an inventory.** Inventory values
are templated, so a UI-written value passed with `-i` could run commands
as root. The play reads the file named by
`ocp_cluster_install_node_inventory_file`, takes the hosts in
`all.children.ocp.hosts` (`ocp_cluster_install_ui_node_group` changes the
group), and keeps each host name and `bmc_address` (an
`https://host[:port]` base URL; the scheme and any path are dropped). It
stops when a name or address has anything but letters, digits, `.`, `:`,
`-`, `_` or brackets. Hosts without `bmc_address` are skipped.

## Who owns the credentials

`auth/` is 0700, and `auth/kubeconfig` and `auth/kubeadmin-password` are
0600, owned by root (the installer runs as root on the edge host). The
roles enforce the modes on every run and never change the owner. They
hold cluster-admin access, so nothing else on the host needs to read them.

### Reading them on the edge host

As an operator in the wheel group:

```bash
sudo cat /opt/ocp/baremetal/4.20.36/install/auth/kubeadmin-password
sudo KUBECONFIG=/opt/ocp/baremetal/4.20.36/install/auth/kubeconfig oc get nodes
```

To work as yourself, copy the kubeconfig and own the copy:

```bash
sudo install -m 0600 -o "$USER" /opt/ocp/baremetal/4.20.36/install/auth/kubeconfig ~/.kube/config
```

Do not loosen the modes on the originals; the next role run sets them back.
The roles never print either file: the kubeconfig is read with `no_log`
only to get the API URL, and the summary gives the paths, not the
contents.
