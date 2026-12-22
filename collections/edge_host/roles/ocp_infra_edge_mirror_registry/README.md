# Ansible role: `ocp_infra_edge_mirror_registry`

Sets basic configuration options on the Mirror Registry (Edge) host.  This host is used to serve container images to the OpenShift Container Platform (OCP), and serves as a maintenance host for OCP.  It also contains the media required to install OCP from scratch.

The Semaphore project backup this role stages is described in [Semaphore templates](#semaphore-templates).

<a id="toc"></a>
<!-- ANSIBLE DOCSMITH TOC START -->
* [Role variables](#variables)
  * [`ocp_infra_edge_mirror_registry_domain_name`](#variable-ocp_infra_edge_mirror_registry_domain_name)
  * [`ocp_infra_edge_mirror_registry_server_fqdn`](#variable-ocp_infra_edge_mirror_registry_server_fqdn)
  * [`ocp_infra_edge_mirror_registry_podman_authfile`](#variable-ocp_infra_edge_mirror_registry_podman_authfile)
  * [`ocp_infra_edge_mirror_registry_ocp_config_staging_root_dir`](#variable-ocp_infra_edge_mirror_registry_ocp_config_staging_root_dir)
  * [`ocp_infra_edge_mirror_registry_ocp_online_pull_secret_filename`](#variable-ocp_infra_edge_mirror_registry_ocp_online_pull_secret_filename)
  * [`ocp_infra_edge_mirror_registry_admin_username`](#variable-ocp_infra_edge_mirror_registry_admin_username)
  * [`ocp_infra_edge_mirror_registry_admin_password`](#variable-ocp_infra_edge_mirror_registry_admin_password)
<!-- ANSIBLE DOCSMITH TOC END -->

<!-- ANSIBLE DOCSMITH MAIN START -->

## Role variables<a id="variables"></a>

The following variables can be configured for this role:

| Variable | Type | Required | Default | Description (abstract) |
|----------|------|----------|---------|------------------------|
| `ocp_infra_edge_mirror_registry_domain_name` | `str` | No | `"example.internal"` | Define the network domain of the Mirror Registry (Edge) host. |
| `ocp_infra_edge_mirror_registry_server_fqdn` | `str` | No | `"edge.example.internal"` | Define the fully-qualified domain name of the Mirror Registry (Edge) host. |
| `ocp_infra_edge_mirror_registry_podman_authfile` | `str` | No | `"/root/.docker/config.json"` | Full path and filename of the authentication file used to pull container images from registries requiring authentication. Relies on the pull secret placed in the configuration directory. |
| `ocp_infra_edge_mirror_registry_ocp_config_staging_root_dir` | `str` | No | `"/var/ocp-config/ocp/dev/baremetal"` | The root configuration content directory for the site/environment/cluster. |
| `ocp_infra_edge_mirror_registry_ocp_online_pull_secret_filename` | `str` | No | `"/var/ocp-config/ocp/dev/baremetal/imageset/pull-secret"` | Full path and filename of the pull secret used to access Red Hat container registries. |
| `ocp_infra_edge_mirror_registry_admin_username` | `str` | No | `"ocpadmin"` | Username for a default privileged Linux user. This user provides initial access after deploying the Mirror Registry (Edge) host. |
| `ocp_infra_edge_mirror_registry_admin_password` | `str` | No | `"encrypted string"` | Encrypted password for the default privileged Linux user. |

### `ocp_infra_edge_mirror_registry_domain_name`<a id="variable-ocp_infra_edge_mirror_registry_domain_name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Define the network domain of the Mirror Registry (Edge) host.

- **Type**: `str`
- **Required**: No
- **Default**: `"example.internal"`



### `ocp_infra_edge_mirror_registry_server_fqdn`<a id="variable-ocp_infra_edge_mirror_registry_server_fqdn"></a>

[*⇑ Back to ToC ⇑*](#toc)

Define the fully-qualified domain name of the Mirror Registry (Edge) host.

- **Type**: `str`
- **Required**: No
- **Default**: `"edge.example.internal"`



### `ocp_infra_edge_mirror_registry_podman_authfile`<a id="variable-ocp_infra_edge_mirror_registry_podman_authfile"></a>

[*⇑ Back to ToC ⇑*](#toc)

Full path and filename of the authentication file used to pull container images from registries requiring authentication.  Relies on the pull secret placed in the configuration directory.

- **Type**: `str`
- **Required**: No
- **Default**: `"/root/.docker/config.json"`



### `ocp_infra_edge_mirror_registry_ocp_config_staging_root_dir`<a id="variable-ocp_infra_edge_mirror_registry_ocp_config_staging_root_dir"></a>

[*⇑ Back to ToC ⇑*](#toc)

The root configuration content directory for the site/environment/cluster.

- **Type**: `str`
- **Required**: No
- **Default**: `"/var/ocp-config/ocp/dev/baremetal"`



### `ocp_infra_edge_mirror_registry_ocp_online_pull_secret_filename`<a id="variable-ocp_infra_edge_mirror_registry_ocp_online_pull_secret_filename"></a>

[*⇑ Back to ToC ⇑*](#toc)

Full path and filename of the pull secret used to access Red Hat container registries.

- **Type**: `str`
- **Required**: No
- **Default**: `"/var/ocp-config/ocp/dev/baremetal/imageset/pull-secret"`



### `ocp_infra_edge_mirror_registry_admin_username`<a id="variable-ocp_infra_edge_mirror_registry_admin_username"></a>

[*⇑ Back to ToC ⇑*](#toc)

Username for a default privileged Linux user.  This user provides initial access after deploying the Mirror Registry (Edge) host.

- **Type**: `str`
- **Required**: No
- **Default**: `"ocpadmin"`



### `ocp_infra_edge_mirror_registry_admin_password`<a id="variable-ocp_infra_edge_mirror_registry_admin_password"></a>

[*⇑ Back to ToC ⇑*](#toc)

Encrypted password for the default privileged Linux user.

- **Type**: `str`
- **Required**: No
- **Default**: `"encrypted string"`




<!-- ANSIBLE DOCSMITH MAIN END -->

## Semaphore templates

`files/semaphore-backup-edge.json` is the project backup. `tasks/semaphore-backup.yaml` copies that file. It does not edit template names or playbook paths. `ocp_infra_semaphore` restores the backup only when Semaphore has no project with that name (`semaphore-restore-backup.yaml`, `when: not project_exists`). A new install therefore receives the templates below. A host that already has the project keeps whatever templates it has, including `03 - Install OCP Cluster` from an older backup.

On an existing project, edit Semaphore by hand:

1. If the project has `03 - Install OCP Cluster` from an older backup, change its playbook to `playbooks/ocp-cluster-install.yaml` (older backups pointed at `playbooks/ocp-install.yaml`, which does not exist).
2. Otherwise add `03 - Install OCP Cluster` with playbook `playbooks/ocp-cluster-install.yaml`, inventory `OCP Inventory`, repository `OCP Playbooks`, environment `Configuration Root Path`, vault key `ansible-vault`, empty survey vars, and the task params of the other templates.
3. Delete `03a - Install OCP Cluster (bare metal) (not yet implemented)` and `03b - Install OCP Cluster (vSphere) (not yet implemented)` if they exist. vSphere is not supported (the maintainer, Dec 9 2026).

The install is bare metal only. It is safe to re-run; see `docs/ocp-install.md`.

| Template | Playbook | When to run |
|----------|----------|-------------|
| `01 - Mirror Images from Disk to Edge Mirror Registry` | `playbooks/mirror-imageset-to-edge.yaml` | Mirror an imageset from disk into the edge registry before the cluster pulls those images. |
| `02- Preconfigure OCP Cluster` | `playbooks/ocp-preinstall-config.yaml` | Before install. The play selects its tasks from `ocp_cluster.platform`. |
| `03 - Install OCP Cluster` | `playbooks/ocp-cluster-install.yaml` | After preconfigure. Builds the agent ISO, boots the nodes (manual or iLO Redfish), waits for the install, creates `ocpadmin` (on by default; `btb_install_step_ocpadmin_enabled=false` skips it). Bare metal only. Step flags: `docs/ocp-install.md`. |
| `04 - Postconfigure OCP Cluster` | `playbooks/ocp-postinstall-config.yaml` | After the install. |
| `05 - Install OCP Operators` | `playbooks/ocp-operators.yaml` | After postconfigure, to install the cluster's operators. |
