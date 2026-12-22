# Ansible role: `ocp_infra_central_mirror_registry`

Sets basic configuration options on the Mirror Registry (Central) host.  This host is used to serve container images to all Mirror Registry (Edge) hosts.

<a id="toc"></a>
<!-- ANSIBLE DOCSMITH TOC START -->
* [Role variables](#variables)
  * [`ocp_infra_central_mirror_registry_domain_name`](#variable-ocp_infra_central_mirror_registry_domain_name)
  * [`ocp_infra_central_mirror_registry_server_fqdn`](#variable-ocp_infra_central_mirror_registry_server_fqdn)
  * [`ocp_infra_central_mirror_registry_podman_authfile`](#variable-ocp_infra_central_mirror_registry_podman_authfile)
  * [`ocp_infra_central_mirror_registry_ocp_config_staging_root_dir`](#variable-ocp_infra_central_mirror_registry_ocp_config_staging_root_dir)
  * [`ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename`](#variable-ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename)
<!-- ANSIBLE DOCSMITH TOC END -->

<!-- ANSIBLE DOCSMITH MAIN START -->

## Role variables<a id="variables"></a>

The following variables can be configured for this role:

| Variable | Type | Required | Default | Description (abstract) |
|----------|------|----------|---------|------------------------|
| `ocp_infra_central_mirror_registry_domain_name` | `str` | No | `"example.internal"` | Define the network domain of the Mirror Registry (Central) host. |
| `ocp_infra_central_mirror_registry_server_fqdn` | `str` | No | `"central.example.internal"` | Define the fully-qualified domain name of the Mirror Registry (Central) host. |
| `ocp_infra_central_mirror_registry_podman_authfile` | `str` | No | `"/root/.docker/config.json"` | Full path and filename of the authentication file used to pull container images from Red Hat registries. Relies on the pull secret placed in the configuration directory and defined in the […](#variable-ocp_infra_central_mirror_registry_podman_authfile) |
| `ocp_infra_central_mirror_registry_ocp_config_staging_root_dir` | `str` | No | `"/var/ocp-config/ocp/dev/baremetal"` | The root configuration content directory for the site/environment/cluster. |
| `ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename` | `str` | No | `"/var/ocp-config/ocp/dev/baremetal/imageset/pull-secret"` | Full path and filename of the pull secret used to access Red Hat container registries. |

### `ocp_infra_central_mirror_registry_domain_name`<a id="variable-ocp_infra_central_mirror_registry_domain_name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Define the network domain of the Mirror Registry (Central) host.

- **Type**: `str`
- **Required**: No
- **Default**: `"example.internal"`



### `ocp_infra_central_mirror_registry_server_fqdn`<a id="variable-ocp_infra_central_mirror_registry_server_fqdn"></a>

[*⇑ Back to ToC ⇑*](#toc)

Define the fully-qualified domain name of the Mirror Registry (Central) host.

- **Type**: `str`
- **Required**: No
- **Default**: `"central.example.internal"`



### `ocp_infra_central_mirror_registry_podman_authfile`<a id="variable-ocp_infra_central_mirror_registry_podman_authfile"></a>

[*⇑ Back to ToC ⇑*](#toc)

Full path and filename of the authentication file used to pull container images from Red Hat registries. Relies on the pull secret placed in the configuration directory and defined in the [`ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename`](#variable-ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename) option.

- **Type**: `str`
- **Required**: No
- **Default**: `"/root/.docker/config.json"`



### `ocp_infra_central_mirror_registry_ocp_config_staging_root_dir`<a id="variable-ocp_infra_central_mirror_registry_ocp_config_staging_root_dir"></a>

[*⇑ Back to ToC ⇑*](#toc)

The root configuration content directory for the site/environment/cluster.

- **Type**: `str`
- **Required**: No
- **Default**: `"/var/ocp-config/ocp/dev/baremetal"`



### `ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename`<a id="variable-ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename"></a>

[*⇑ Back to ToC ⇑*](#toc)

Full path and filename of the pull secret used to access Red Hat container registries.

- **Type**: `str`
- **Required**: No
- **Default**: `"/var/ocp-config/ocp/dev/baremetal/imageset/pull-secret"`




<!-- ANSIBLE DOCSMITH MAIN END -->
