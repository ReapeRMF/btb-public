# Upgrading role directories

The 31 roles that lived under `ocp-infra`, `ocp-cluster`, `ocp-imageset`,
and `ocp-operator` are now flat directories under
`collections/edge_host/roles/`. Plays call the bare name. There are no
aliases. A hand run, an imported Semaphore template, or a custom play
that still uses the old name fails with role-not-found.

`ocp_imageset_imageset_config` keeps the repeated word. It is not
shortened to `ocp_imageset_config`.

| Old name | New name |
| --- | --- |
| `ocp-infra/central-mirror-registry` | `ocp_infra_central_mirror_registry` |
| `ocp-infra/container-image` | `ocp_infra_container_image` |
| `ocp-infra/container-network` | `ocp_infra_container_network` |
| `ocp-infra/dns` | `ocp_infra_dns` |
| `ocp-infra/edge-mirror-registry` | `ocp_infra_edge_mirror_registry` |
| `ocp-infra/isc_dhcpd` | `ocp_infra_isc_dhcpd` |
| `ocp-infra/libvirt` | `ocp_infra_libvirt` |
| `ocp-infra/mariadb` | `ocp_infra_mariadb` |
| `ocp-infra/metal-ui` | `ocp_infra_metal_ui` |
| `ocp-infra/mirror-registry-pickup` | `ocp_infra_mirror_registry_pickup` |
| `ocp-infra/pki` | `ocp_infra_pki` |
| `ocp-infra/semaphore` | `ocp_infra_semaphore` |
| `ocp-infra/service-component` | `ocp_infra_service_component` |
| `ocp-infra/tftp` | `ocp_infra_tftp` |
| `ocp-infra/yum` | `ocp_infra_yum` |
| `ocp-cluster/ocp-clients-oc-mirror` | `ocp_cluster_clients_oc_mirror` |
| `ocp-cluster/ocp-clients-oc` | `ocp_cluster_clients_oc` |
| `ocp-cluster/ocp-configurator` | `ocp_cluster_configurator` |
| `ocp-cluster/ocp-installer` | `ocp_cluster_installer` |
| `ocp-cluster/ocp-post-install` | `ocp_cluster_post_install` |
| `ocp-cluster/ocp-pre-install` | `ocp_cluster_pre_install` |
| `ocp-imageset/central` | `ocp_imageset_central` |
| `ocp-imageset/clair` | `ocp_imageset_clair` |
| `ocp-imageset/copy-imageset` | `ocp_imageset_copy_imageset` |
| `ocp-imageset/edge` | `ocp_imageset_edge` |
| `ocp-imageset/imageset-config` | `ocp_imageset_imageset_config` |
| `ocp-imageset/mirror-imageset` | `ocp_imageset_mirror_imageset` |
| `ocp-imageset/pickup` | `ocp_imageset_pickup` |
| `ocp-imageset/quay` | `ocp_imageset_quay` |
| `ocp-operator/ocp-operator-install` | `ocp_operator_install` |
| `ocp-operator/osus` | `ocp_operator_osus` |

Rewrite those names in a text file. Longer names are replaced first so
`ocp-clients-oc-mirror` is not cut short. This does not rename playbook
files or `ocp-metal-ui` runtime paths.

```
sed -e 's#ocp-infra/central-mirror-registry#ocp_infra_central_mirror_registry#g' -e 's#ocp-infra/container-network#ocp_infra_container_network#g' -e 's#ocp-infra/container-image#ocp_infra_container_image#g' -e 's#ocp-infra/edge-mirror-registry#ocp_infra_edge_mirror_registry#g' -e 's#ocp-infra/mirror-registry-pickup#ocp_infra_mirror_registry_pickup#g' -e 's#ocp-infra/service-component#ocp_infra_service_component#g' -e 's#ocp-infra/isc_dhcpd#ocp_infra_isc_dhcpd#g' -e 's#ocp-infra/libvirt#ocp_infra_libvirt#g' -e 's#ocp-infra/mariadb#ocp_infra_mariadb#g' -e 's#ocp-infra/metal-ui#ocp_infra_metal_ui#g' -e 's#ocp-infra/semaphore#ocp_infra_semaphore#g' -e 's#ocp-infra/dns#ocp_infra_dns#g' -e 's#ocp-infra/pki#ocp_infra_pki#g' -e 's#ocp-infra/tftp#ocp_infra_tftp#g' -e 's#ocp-infra/yum#ocp_infra_yum#g' -e 's#ocp-cluster/ocp-clients-oc-mirror#ocp_cluster_clients_oc_mirror#g' -e 's#ocp-cluster/ocp-clients-oc#ocp_cluster_clients_oc#g' -e 's#ocp-cluster/ocp-configurator#ocp_cluster_configurator#g' -e 's#ocp-cluster/ocp-installer#ocp_cluster_installer#g' -e 's#ocp-cluster/ocp-post-install#ocp_cluster_post_install#g' -e 's#ocp-cluster/ocp-pre-install#ocp_cluster_pre_install#g' -e 's#ocp-imageset/copy-imageset#ocp_imageset_copy_imageset#g' -e 's#ocp-imageset/imageset-config#ocp_imageset_imageset_config#g' -e 's#ocp-imageset/mirror-imageset#ocp_imageset_mirror_imageset#g' -e 's#ocp-imageset/central#ocp_imageset_central#g' -e 's#ocp-imageset/clair#ocp_imageset_clair#g' -e 's#ocp-imageset/pickup#ocp_imageset_pickup#g' -e 's#ocp-imageset/quay#ocp_imageset_quay#g' -e 's#ocp-imageset/edge#ocp_imageset_edge#g' -e 's#ocp-operator/ocp-operator-install#ocp_operator_install#g' -e 's#ocp-operator/osus#ocp_operator_osus#g' play.yml
```

When you run `deploy_airgap_bastion.yml` by hand, put
`$AIRGAP_PAYLOAD/roles` first on `ANSIBLE_ROLES_PATH` so the payload
copy of the roles is used. Keep the edge roles after it, so
`ocp_infra_tftp` and `hw_discovery` still resolve:

```
ANSIBLE_ROLES_PATH=$AIRGAP_PAYLOAD/roles:collections/edge_host/roles
```

A Semaphore project that was already imported keeps its old template
text. Export each template's text, run it through the `sed` command
above, and paste it back, or re-import the project, so the templates use
the new role names.

## Reused drive stage

The drive builder prunes collection tarballs in
`html/pub/ansible/collections` that are not in `host_collections`
before it downloads the pinned set. That includes any `*.tar.gz`
added by hand. A symlink or directory with such a name is removed too
(a directory with its contents; a symlink's target is untouched). A
reused stage that still has
`community-general-9.5.13.tar.gz` or `kubernetes-core-6.5.0.tar.gz`
loses those files on the next run, so the kickstart does not install
them beside the current pins (8.3.0 and 2.4.2). You do not have to
wipe the stage by hand. The kickstart text is unchanged. A sha256
mismatch stops the build, and so does a symlink or directory with a
pinned name: if the entry is present, delete it and rerun; if it is
missing, the download failed.

## Role-prefixed variable names

ansible-lint's `var-naming[no-role-prefix]` wants each role variable to
start with the role directory name. These roles now follow it:
`ocp_cluster_clients_oc`, `ocp_cluster_clients_oc_mirror`,
`ocp_cluster_configurator`, `ocp_cluster_installer`,
`ocp_cluster_post_install`, `ocp_cluster_pre_install`,
`ocp_operator_osus`, and the eight `ocp_imageset_*` roles (`central`,
`clair`, `copy_imageset`, `edge`, `imageset_config`, `mirror_imageset`,
`pickup`, `quay`), and 13 of the 15 `ocp_infra_*` roles
(`central_mirror_registry`, `container_image`, `container_network`,
`dns`, `edge_mirror_registry`, `libvirt`, `mariadb`, `metal_ui`,
`mirror_registry_pickup`, `pki`, `semaphore`, `service_component`,
`yum`). Every play, template, task and test in this repo uses the new
names. `ocp_infra_isc_dhcpd` and `ocp_infra_tftp` are not renamed: their
variables feed DHCP and TFTP boot options and the iPXE files, and a boot
path change needs the PXE rig (see the table of names that are not
aliases).

The old names still work. Each new name in the role's
`defaults/main.yaml` reads the old name first, for example
`ocp_operator_osus_namespace: "{{ osus_namespace | default('openshift-update-service') }}"`.
A role run that sees an old name prints one
`Deprecated variable names are set: ...` message per role and run
(`tasks/deprecated-names.yaml` in each role). So the warning fires once
per role per run, not once per run: old names set for three roles give three
messages, and a role that a play includes in a loop warns once, not once per
pass. It is not repeated per host either, and a name set for any host of the
play is reported, not only one set for the first host. That holds for the
default `linear` strategy without `serial`: with `strategy: free` a role can
warn once per host, and with `serial:` once per batch. No play in this repo
sets either. Two host facts do
this: `_ocp_deprecated_names_found` holds the old names each host has, and
`_ocp_deprecations_warned` remembers which roles have warned.
`render_agent_install.yml` also accepts `ocp_pre_install_pull_secret_contents`,
`ocp_pre_install_ssh_key_contents` and `ocp_pre_install_ca_cert_contents`
as extra vars.

**Which value wins.** It depends on whether a shipped play sets the new
name itself. Most plays do (203 names: 57 in the `ocp_cluster_*` and `ocp_operator_osus`
roles, 41 in the `ocp_imageset_*` roles and 105 in the `ocp_infra_*` roles,
for example `ocp_operator_osus_namespace` in `ocp-operators.yaml`), and a value that a play or `include_role` sets
outranks a role default and inventory. So the plays now set
`new: "{{ old if old is defined else <the play's own value> }}"`. For
those names, highest first:

1. The new name as an extra var (`-e`, Semaphore).
2. The old name, wherever it is defined (extra var, `group_vars`,
   `host_vars`). Before this change a play overrode an old name unless it
   was an extra var, so an old name in inventory now takes effect too.
3. The play's own value.

A new name set in inventory is still outranked by the play, as before.
For a name that no play sets, the role default reads the old name, so the
new name wins when both are set, and an old name works wherever it is set.
The old name is read lazily: a play's value is only evaluated when the old
name is not set.

Two effects follow from rule 2 and are worth knowing before you upgrade:

- **An old name in inventory overrides per-item loop values.** A play that
  fills a name from the loop item (`ocp_tools.oc`, `ocp_tools.oc_mirror`,
  `ocp_tools.installers`, `ocp_imagesets`, `pkis`, `yum_repositories`) now
  takes the old name instead, for every pass of the loop. 51 names are
  filled this way, for example `ocp_cluster_clients_oc_binary_version` (per
  `ocp_tools.oc` entry), `ocp_imageset_mirror_imageset_cache_dir` (per
  `ocp_imagesets` entry) and `ocp_infra_pki_key_filename` (per `pkis`
  entry). So one inventory value of `imageset_config_oc_mirror_workspace_dir`
  or `mirror_imageset_cache_dir` applies to every entry of `ocp_imagesets`,
  where before each entry used its own value. A new name set in inventory
  does not bring the per-entry values back, because the play outranks it.
  To get per-entry values again, remove the old name from inventory.
- **An inventory `_quay_*_password` replaces the generated shared password.**
  `edge-mirror-registry.yaml` hands each Quay and Clair role a private
  secret hook (`_ocp_imageset_quay_admin_password`,
  `_ocp_imageset_quay_db_password`, `_ocp_imageset_quay_db_admin_password`,
  `_ocp_imageset_quay_redis_password`, `_ocp_imageset_clair_db_password`,
  `_ocp_imageset_clair_db_admin_password`). Each one now reads its old name
  (`_quay_admin_password`, ...) first and falls back to the shared password
  the play prompts for. An old `_quay_*_password` or `_clair_*_password` in
  inventory therefore overrides the shared password for that one account.
  The same holds for the other secret hooks in that play and in
  `semaphore-mariadb.yaml`: `_mariadb_root_password`,
  `_semaphore_admin_password`, `_semaphore_mariadb_password` and
  `_edge_mirror_registry_password` (now `_ocp_infra_mariadb_root_password`,
  `_ocp_infra_semaphore_admin_password`,
  `_ocp_infra_semaphore_mariadb_password` and
  `_ocp_infra_edge_mirror_registry_password`).

The two Quay ports, `ocp_imageset_quay_http_port` and
`ocp_imageset_quay_https_port`, render as text (`'80'`, `'443'`) like every
other templated default. The role only writes them into configuration and
unit files, so the output is the same as with the numbers before the rename.
The same holds for `ocp_infra_semaphore_port` (`'3000'`), which the role only
writes into a firewall rule (`3000/tcp`). No alias adds `| int`, so an old
value that is not a number reaches the role as given and fails there, as it
did before.

`ocp_imageset_quay_etc_hosts` in `edge-mirror-registry.yaml` is a behaviour
change, not only a rename. Ansible does not template dict keys, so the play
used to pass the literal key `{{ hostname }}.{{ network.domain_name }}` into
the Quay container's `etc_hosts`. The default now uses the key expression
`(hostname ~ '.' ~ network.domain_name)`, so the container gets a real host
entry (`hostname.domain`). An old `quay_etc_hosts` set with `-e` or in
inventory still wins. If you relied on the junk literal, update that
assumption; the rendered hostname is what the play always intended.

**Removal.** The old names are deprecated now and will be removed in a
later release, after the remaining role groups are renamed (see
`docs/lint-followups.md`). The groups and the removal steps are tracked in
the private tracking issue; no
release is chosen yet. Rename inventory, `host_vars`, `group_vars`,
Semaphore extra vars and `-e` arguments before then. A one-line `sed`
per prefix is enough, because each old prefix maps to one new prefix:

```sh
sed -i -E \
  -e 's/(^|[^A-Za-z0-9_])(_?)ocp_clients_oc_/\1\2ocp_cluster_clients_oc_/g' \
  -e 's/(^|[^A-Za-z0-9_])ocp_configurator_/\1ocp_cluster_configurator_/g' \
  -e 's/(^|[^A-Za-z0-9_])(_?)ocp_installer_/\1\2ocp_cluster_installer_/g' \
  -e 's/(^|[^A-Za-z0-9_])ocp_post_install_/\1ocp_cluster_post_install_/g' \
  -e 's/(^|[^A-Za-z0-9_])ocp_pre_install_/\1ocp_cluster_pre_install_/g' \
  -e 's/(^|[^A-Za-z0-9_])osus_/\1ocp_operator_osus_/g' \
  path/to/your/vars.yml
```

The `ocp_imageset_*` roles prepend `ocp_imageset_` to the old name
(`quay_db_password` becomes `ocp_imageset_quay_db_password`). Their old
prefixes `central_` and `edge_` are also used by `ocp_infra_*` variables
that keep their names, so one prefix rule would rename too much. This
renames exactly the names in the table below:

```sh
grep -E '^\| `_?[a-z0-9_]+` \| `_?ocp_imageset_' docs/upgrading.md \
  | awk -F'`' '{print "s/(^|[^A-Za-z0-9_])" $2 "([^A-Za-z0-9_]|$)/\\1" $4 "\\2/g"}' \
  > imageset-rename.sed
sed -i -E -f imageset-rename.sed path/to/your/vars.yml
```

The `ocp_infra_*` roles follow the same rule: `ocp_infra_` plus the old
name (`yum_sync_repo_id` becomes `ocp_infra_yum_sync_repo_id`,
`_dns_zones` becomes `_ocp_infra_dns_zones`). Three roles had old names
that did not start with the role name, and those drop the stray word:
`_bind_image` becomes `_ocp_infra_dns_bind_image`,
`_container_firewall_driver` becomes
`_ocp_infra_container_network_firewall_driver`, the `_ui_*` names of the
metal UI become `_ocp_infra_metal_ui_*` (`_ui_port` becomes
`_ocp_infra_metal_ui_port`), and `edge_semaphore_backup_dir` and
`edge_semaphore_backup_filename` gain the role name
(`ocp_infra_edge_mirror_registry_semaphore_backup_dir`). A one-prefix
`sed` would rename too much, so use the table here as well:

```sh
grep -E '^\| `_?[a-z0-9_]+` \| `_?ocp_infra_' docs/upgrading.md \
  | awk -F'`' '{print "s/(^|[^A-Za-z0-9_])" $2 "([^A-Za-z0-9_]|$)/\\1" $4 "\\2/g"}' \
  > infra-rename.sed
sed -i -E -f infra-rename.sed path/to/your/vars.yml
```

| Old name | New name | Role |
| --- | --- | --- |
| `ocp_clients_oc_binary_version` | `ocp_cluster_clients_oc_binary_version` | `ocp_cluster_clients_oc` |
| `ocp_clients_oc_binary_download_url` | `ocp_cluster_clients_oc_binary_download_url` | `ocp_cluster_clients_oc` |
| `ocp_clients_oc_binary_stage_dir` | `ocp_cluster_clients_oc_binary_stage_dir` | `ocp_cluster_clients_oc` |
| `ocp_clients_oc_binary_install_dir` | `ocp_cluster_clients_oc_binary_install_dir` | `ocp_cluster_clients_oc` |
| `ocp_clients_oc_binary_extract` | `ocp_cluster_clients_oc_binary_extract` | `ocp_cluster_clients_oc` |
| `_ocp_clients_oc_sha256` | `_ocp_cluster_clients_oc_sha256` | `ocp_cluster_clients_oc` |
| `ocp_clients_oc_mirror_binary_version` | `ocp_cluster_clients_oc_mirror_binary_version` | `ocp_cluster_clients_oc_mirror` |
| `ocp_clients_oc_mirror_binary_download_url` | `ocp_cluster_clients_oc_mirror_binary_download_url` | `ocp_cluster_clients_oc_mirror` |
| `ocp_clients_oc_mirror_binary_stage_dir` | `ocp_cluster_clients_oc_mirror_binary_stage_dir` | `ocp_cluster_clients_oc_mirror` |
| `ocp_clients_oc_mirror_binary_install_dir` | `ocp_cluster_clients_oc_mirror_binary_install_dir` | `ocp_cluster_clients_oc_mirror` |
| `ocp_clients_oc_mirror_workspace_dir` | `ocp_cluster_clients_oc_mirror_workspace_dir` | `ocp_cluster_clients_oc_mirror` |
| `ocp_clients_oc_mirror_binary_extract` | `ocp_cluster_clients_oc_mirror_binary_extract` | `ocp_cluster_clients_oc_mirror` |
| `_ocp_clients_oc_mirror_sha256` | `_ocp_cluster_clients_oc_mirror_sha256` | `ocp_cluster_clients_oc_mirror` |
| `ocp_configurator_collector_user` | `ocp_cluster_configurator_collector_user` | `ocp_cluster_configurator` |
| `ocp_configurator_collector_group` | `ocp_cluster_configurator_collector_group` | `ocp_cluster_configurator` |
| `ocp_configurator_collector_app_dir` | `ocp_cluster_configurator_collector_app_dir` | `ocp_cluster_configurator` |
| `ocp_configurator_collector_data_dir` | `ocp_cluster_configurator_collector_data_dir` | `ocp_cluster_configurator` |
| `ocp_configurator_collector_port` | `ocp_cluster_configurator_collector_port` | `ocp_cluster_configurator` |
| `ocp_configurator_collector_service_name` | `ocp_cluster_configurator_collector_service_name` | `ocp_cluster_configurator` |
| `ocp_configurator_collector_python_venv` | `ocp_cluster_configurator_collector_python_venv` | `ocp_cluster_configurator` |
| `ocp_configurator_service_user_name` | `ocp_cluster_configurator_service_user_name` | `ocp_cluster_configurator` |
| `ocp_configurator_service_user_group` | `ocp_cluster_configurator_service_user_group` | `ocp_cluster_configurator` |
| `ocp_configurator_service_user_password` | `ocp_cluster_configurator_service_user_password` | `ocp_cluster_configurator` |
| `ocp_installer_ocp_version` | `ocp_cluster_installer_ocp_version` | `ocp_cluster_installer` |
| `ocp_installer_ocp_platform` | `ocp_cluster_installer_ocp_platform` | `ocp_cluster_installer` |
| `ocp_installer_ocp_method` | `ocp_cluster_installer_ocp_method` | `ocp_cluster_installer` |
| `ocp_installer_installer_dir` | `ocp_cluster_installer_installer_dir` | `ocp_cluster_installer` |
| `ocp_installer_install_dir` | `ocp_cluster_installer_install_dir` | `ocp_cluster_installer` |
| `ocp_installer_ocp_installer_stage_dir` | `ocp_cluster_installer_ocp_installer_stage_dir` | `ocp_cluster_installer` |
| `ocp_installer_ocp_installer_url` | `ocp_cluster_installer_ocp_installer_url` | `ocp_cluster_installer` |
| `ocp_installer_ocp_installer_filename` | `ocp_cluster_installer_ocp_installer_filename` | `ocp_cluster_installer` |
| `ocp_installer_ocp_installer_extract` | `ocp_cluster_installer_ocp_installer_extract` | `ocp_cluster_installer` |
| `_ocp_installer_sha256` | `_ocp_cluster_installer_sha256` | `ocp_cluster_installer` |
| `ocp_installer_ocp_rhcos_url` | `ocp_cluster_installer_ocp_rhcos_url` | `ocp_cluster_installer` |
| `ocp_installer_ocp_rhcos_image_filename` | `ocp_cluster_installer_ocp_rhcos_image_filename` | `ocp_cluster_installer` |
| `ocp_installer_ocp_rhcos_image_stage_dir` | `ocp_cluster_installer_ocp_rhcos_image_stage_dir` | `ocp_cluster_installer` |
| `_ocp_installer_rhcos_sha256` | `_ocp_cluster_installer_rhcos_sha256` | `ocp_cluster_installer` |
| `ocp_post_install_site_domain_name` | `ocp_cluster_post_install_site_domain_name` | `ocp_cluster_post_install` |
| `ocp_post_install_ocp_cluster_name` | `ocp_cluster_post_install_ocp_cluster_name` | `ocp_cluster_post_install` |
| `ocp_post_install_ocp_config_staging_root_dir` | `ocp_cluster_post_install_ocp_config_staging_root_dir` | `ocp_cluster_post_install` |
| `ocp_post_install_ocp_install_dir` | `ocp_cluster_post_install_ocp_install_dir` | `ocp_cluster_post_install` |
| `ocp_post_install_ocp_imageset_resources_dir` | `ocp_cluster_post_install_ocp_imageset_resources_dir` | `ocp_cluster_post_install` |
| `ocp_post_install_kubeconfig_filename` | `ocp_cluster_post_install_kubeconfig_filename` | `ocp_cluster_post_install` |
| `ocp_post_install_catalog_sources` | `ocp_cluster_post_install_catalog_sources` | `ocp_cluster_post_install` |
| `ocp_pre_install_platform` | `ocp_cluster_pre_install_platform` | `ocp_cluster_pre_install` |
| `ocp_pre_install_installer_dir` | `ocp_cluster_pre_install_installer_dir` | `ocp_cluster_pre_install` |
| `ocp_pre_install_install_dir` | `ocp_cluster_pre_install_install_dir` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_config_staging_root_dir` | `ocp_cluster_pre_install_ocp_config_staging_root_dir` | `ocp_cluster_pre_install` |
| `ocp_pre_install_site_domain_name` | `ocp_cluster_pre_install_site_domain_name` | `ocp_cluster_pre_install` |
| `ocp_pre_install_site_network_address` | `ocp_cluster_pre_install_site_network_address` | `ocp_cluster_pre_install` |
| `ocp_pre_install_site_network_cidr` | `ocp_cluster_pre_install_site_network_cidr` | `ocp_cluster_pre_install` |
| `ocp_pre_install_edge_mirror_registry_fqdn` | `ocp_cluster_pre_install_edge_mirror_registry_fqdn` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_cluster_name` | `ocp_cluster_pre_install_ocp_cluster_name` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_api_vip` | `ocp_cluster_pre_install_ocp_api_vip` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_apps_vip` | `ocp_cluster_pre_install_ocp_apps_vip` | `ocp_cluster_pre_install` |
| `ocp_pre_install_agent_platform` | `ocp_cluster_pre_install_agent_platform` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_api_vips` | `ocp_cluster_pre_install_ocp_api_vips` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_ingress_vips` | `ocp_cluster_pre_install_ocp_ingress_vips` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ca_cert_contents` | `ocp_cluster_pre_install_ca_cert_contents` | `ocp_cluster_pre_install` |
| `ocp_pre_install_rendezvous_ip` | `ocp_cluster_pre_install_rendezvous_ip` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ntp_sources` | `ocp_cluster_pre_install_ntp_sources` | `ocp_cluster_pre_install` |
| `ocp_pre_install_pull_secret_contents` | `ocp_cluster_pre_install_pull_secret_contents` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_nodes` | `ocp_cluster_pre_install_ocp_nodes` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_worker_replica_count` | `ocp_cluster_pre_install_ocp_worker_replica_count` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ocp_master_replica_count` | `ocp_cluster_pre_install_ocp_master_replica_count` | `ocp_cluster_pre_install` |
| `ocp_pre_install_agent_iso_stage_dir` | `ocp_cluster_pre_install_agent_iso_stage_dir` | `ocp_cluster_pre_install` |
| `ocp_pre_install_agent_iso_filename` | `ocp_cluster_pre_install_agent_iso_filename` | `ocp_cluster_pre_install` |
| `ocp_pre_install_ssh_key_contents` | `ocp_cluster_pre_install_ssh_key_contents` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_rhcos_image_filename` | `ocp_cluster_pre_install_vsphere_rhcos_image_filename` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_fqdn` | `ocp_cluster_pre_install_vsphere_fqdn` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_port_number` | `ocp_cluster_pre_install_vsphere_port_number` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_compute_cluster` | `ocp_cluster_pre_install_vsphere_compute_cluster` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_datacenter_name` | `ocp_cluster_pre_install_vsphere_datacenter_name` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_datastore_name` | `ocp_cluster_pre_install_vsphere_datastore_name` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_vm_network_name` | `ocp_cluster_pre_install_vsphere_vm_network_name` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_resource_pool` | `ocp_cluster_pre_install_vsphere_resource_pool` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_username` | `ocp_cluster_pre_install_vsphere_username` | `ocp_cluster_pre_install` |
| `ocp_pre_install_vsphere_password` | `ocp_cluster_pre_install_vsphere_password` | `ocp_cluster_pre_install` |
| `osus_site_domain_name` | `ocp_operator_osus_site_domain_name` | `ocp_operator_osus` |
| `osus_edge_mirror_registry_fqdn` | `ocp_operator_osus_edge_mirror_registry_fqdn` | `ocp_operator_osus` |
| `osus_operator_name` | `ocp_operator_osus_operator_name` | `ocp_operator_osus` |
| `osus_olm_package_name` | `ocp_operator_osus_olm_package_name` | `ocp_operator_osus` |
| `osus_namespace` | `ocp_operator_osus_namespace` | `ocp_operator_osus` |
| `osus_ocp_graph_data_image_url` | `ocp_operator_osus_ocp_graph_data_image_url` | `ocp_operator_osus` |
| `osus_ocp_releases_url` | `ocp_operator_osus_ocp_releases_url` | `ocp_operator_osus` |
| `osus_update_service_name` | `ocp_operator_osus_update_service_name` | `ocp_operator_osus` |
| `osus_graph_data_image_url` | `ocp_operator_osus_graph_data_image_url` | `ocp_operator_osus` |
| `osus_releases_url` | `ocp_operator_osus_releases_url` | `ocp_operator_osus` |
| `osus_ocp_install_dir` | `ocp_operator_osus_ocp_install_dir` | `ocp_operator_osus` |
| `osus_ocp_imageset_resources_dir` | `ocp_operator_osus_ocp_imageset_resources_dir` | `ocp_operator_osus` |
| `osus_oc_validate_cert` | `ocp_operator_osus_oc_validate_cert` | `ocp_operator_osus` |
| `osus_kubeconfig_filename` | `ocp_operator_osus_kubeconfig_filename` | `ocp_operator_osus` |
| `osus_registry_ssl_cert_filename` | `ocp_operator_osus_registry_ssl_cert_filename` | `ocp_operator_osus` |
| `central_mirror_registry_fqdn` | `ocp_imageset_central_mirror_registry_fqdn` | `ocp_imageset_central` |
| `central_oc_binary_stage_dir` | `ocp_imageset_central_oc_binary_stage_dir` | `ocp_imageset_central` |
| `central_ocp_config_staging_root_dir` | `ocp_imageset_central_ocp_config_staging_root_dir` | `ocp_imageset_central` |
| `central_quay_mirror_push_secret` | `ocp_imageset_central_quay_mirror_push_secret` | `ocp_imageset_central` |
| `_clair_db_admin_password` | `_ocp_imageset_clair_db_admin_password` | `ocp_imageset_clair` |
| `_clair_db_password` | `_ocp_imageset_clair_db_password` | `ocp_imageset_clair` |
| `clair_db` | `ocp_imageset_clair_db` | `ocp_imageset_clair` |
| `clair_db_admin_password` | `ocp_imageset_clair_db_admin_password` | `ocp_imageset_clair` |
| `clair_db_container_image` | `ocp_imageset_clair_db_container_image` | `ocp_imageset_clair` |
| `clair_db_container_local_image` | `ocp_imageset_clair_db_container_local_image` | `ocp_imageset_clair` |
| `clair_db_container_name` | `ocp_imageset_clair_db_container_name` | `ocp_imageset_clair` |
| `clair_db_password` | `ocp_imageset_clair_db_password` | `ocp_imageset_clair` |
| `clair_db_username` | `ocp_imageset_clair_db_username` | `ocp_imageset_clair` |
| `clair_domain_name` | `ocp_imageset_clair_domain_name` | `ocp_imageset_clair` |
| `clair_local_db_dir` | `ocp_imageset_clair_local_db_dir` | `ocp_imageset_clair` |
| `clair_local_dir` | `ocp_imageset_clair_local_dir` | `ocp_imageset_clair` |
| `clair_podman_authfile` | `ocp_imageset_clair_podman_authfile` | `ocp_imageset_clair` |
| `clair_server_fqdn` | `ocp_imageset_clair_server_fqdn` | `ocp_imageset_clair` |
| `copy_imageset_dest_dir` | `ocp_imageset_copy_imageset_dest_dir` | `ocp_imageset_copy_imageset` |
| `copy_imageset_source_dir` | `ocp_imageset_copy_imageset_source_dir` | `ocp_imageset_copy_imageset` |
| `edge_mirror_registry_fqdn` | `ocp_imageset_edge_mirror_registry_fqdn` | `ocp_imageset_edge` |
| `edge_oc_binary_stage_dir` | `ocp_imageset_edge_oc_binary_stage_dir` | `ocp_imageset_edge` |
| `edge_ocp_config_staging_root_dir` | `ocp_imageset_edge_ocp_config_staging_root_dir` | `ocp_imageset_edge` |
| `edge_quay_mirror_pull_secret` | `ocp_imageset_edge_quay_mirror_pull_secret` | `ocp_imageset_edge` |
| `edge_quay_mirror_push_secret` | `ocp_imageset_edge_quay_mirror_push_secret` | `ocp_imageset_edge` |
| `imageset_config_oc_mirror_working_dir` | `ocp_imageset_imageset_config_oc_mirror_working_dir` | `ocp_imageset_imageset_config` |
| `imageset_config_oc_mirror_workspace_dir` | `ocp_imageset_imageset_config_oc_mirror_workspace_dir` | `ocp_imageset_imageset_config` |
| `imageset_config_ocp_imageset_config_operators` | `ocp_imageset_imageset_config_ocp_imageset_config_operators` | `ocp_imageset_imageset_config` |
| `imageset_config_ocp_imageset_config_platform` | `ocp_imageset_imageset_config_ocp_imageset_config_platform` | `ocp_imageset_imageset_config` |
| `mirror_imageset_auth_file` | `ocp_imageset_mirror_imageset_auth_file` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_cache_dir` | `ocp_imageset_mirror_imageset_cache_dir` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_config_file` | `ocp_imageset_mirror_imageset_config_file` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_destination` | `ocp_imageset_mirror_imageset_destination` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_input_file` | `ocp_imageset_mirror_imageset_input_file` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_mode` | `ocp_imageset_mirror_imageset_mode` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_oc_mirror_executable` | `ocp_imageset_mirror_imageset_oc_mirror_executable` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_oc_mirror_log_file` | `ocp_imageset_mirror_imageset_oc_mirror_log_file` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_oc_mirror_version` | `ocp_imageset_mirror_imageset_oc_mirror_version` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_source` | `ocp_imageset_mirror_imageset_source` | `ocp_imageset_mirror_imageset` |
| `mirror_imageset_tmp_dir` | `ocp_imageset_mirror_imageset_tmp_dir` | `ocp_imageset_mirror_imageset` |
| `pickup_ocp_config_staging_root_dir` | `ocp_imageset_pickup_ocp_config_staging_root_dir` | `ocp_imageset_pickup` |
| `pickup_ocp_online_pull_secret_filename` | `ocp_imageset_pickup_ocp_online_pull_secret_filename` | `ocp_imageset_pickup` |
| `_quay_admin_password` | `_ocp_imageset_quay_admin_password` | `ocp_imageset_quay` |
| `_quay_db_admin_password` | `_ocp_imageset_quay_db_admin_password` | `ocp_imageset_quay` |
| `_quay_db_password` | `_ocp_imageset_quay_db_password` | `ocp_imageset_quay` |
| `_quay_redis_password` | `_ocp_imageset_quay_redis_password` | `ocp_imageset_quay` |
| `_quay_robot_org` | `_ocp_imageset_quay_robot_org` | `ocp_imageset_quay` |
| `_quay_robot_token_vault` | `_ocp_imageset_quay_robot_token_vault` | `ocp_imageset_quay` |
| `quay_app_acl_user` | `ocp_imageset_quay_app_acl_user` | `ocp_imageset_quay` |
| `quay_ca_tls_certificate_source_file` | `ocp_imageset_quay_ca_tls_certificate_source_file` | `ocp_imageset_quay` |
| `quay_container_image` | `ocp_imageset_quay_container_image` | `ocp_imageset_quay` |
| `quay_container_local_image` | `ocp_imageset_quay_container_local_image` | `ocp_imageset_quay` |
| `quay_container_name` | `ocp_imageset_quay_container_name` | `ocp_imageset_quay` |
| `quay_db` | `ocp_imageset_quay_db` | `ocp_imageset_quay` |
| `quay_db_acl_permissions` | `ocp_imageset_quay_db_acl_permissions` | `ocp_imageset_quay` |
| `quay_db_acl_user` | `ocp_imageset_quay_db_acl_user` | `ocp_imageset_quay` |
| `quay_db_admin_password` | `ocp_imageset_quay_db_admin_password` | `ocp_imageset_quay` |
| `quay_db_container_image` | `ocp_imageset_quay_db_container_image` | `ocp_imageset_quay` |
| `quay_db_container_local_image` | `ocp_imageset_quay_db_container_local_image` | `ocp_imageset_quay` |
| `quay_db_container_name` | `ocp_imageset_quay_db_container_name` | `ocp_imageset_quay` |
| `quay_db_dir_group` | `ocp_imageset_quay_db_dir_group` | `ocp_imageset_quay` |
| `quay_db_dir_mode` | `ocp_imageset_quay_db_dir_mode` | `ocp_imageset_quay` |
| `quay_db_dir_owner` | `ocp_imageset_quay_db_dir_owner` | `ocp_imageset_quay` |
| `quay_db_env` | `ocp_imageset_quay_db_env` | `ocp_imageset_quay` |
| `quay_db_password` | `ocp_imageset_quay_db_password` | `ocp_imageset_quay` |
| `quay_db_psql_user` | `ocp_imageset_quay_db_psql_user` | `ocp_imageset_quay` |
| `quay_db_username` | `ocp_imageset_quay_db_username` | `ocp_imageset_quay` |
| `quay_db_volume_path` | `ocp_imageset_quay_db_volume_path` | `ocp_imageset_quay` |
| `quay_domain_name` | `ocp_imageset_quay_domain_name` | `ocp_imageset_quay` |
| `quay_etc_hosts` | `ocp_imageset_quay_etc_hosts` | `ocp_imageset_quay` |
| `quay_http_port` | `ocp_imageset_quay_http_port` | `ocp_imageset_quay` |
| `quay_https_port` | `ocp_imageset_quay_https_port` | `ocp_imageset_quay` |
| `quay_listen_dir` | `ocp_imageset_quay_listen_dir` | `ocp_imageset_quay` |
| `quay_listen_mounts` | `ocp_imageset_quay_listen_mounts` | `ocp_imageset_quay` |
| `quay_local_config_dir` | `ocp_imageset_quay_local_config_dir` | `ocp_imageset_quay` |
| `quay_local_db_dir` | `ocp_imageset_quay_local_db_dir` | `ocp_imageset_quay` |
| `quay_local_dir` | `ocp_imageset_quay_local_dir` | `ocp_imageset_quay` |
| `quay_local_storage_dir` | `ocp_imageset_quay_local_storage_dir` | `ocp_imageset_quay` |
| `quay_network_name` | `ocp_imageset_quay_network_name` | `ocp_imageset_quay` |
| `quay_orgs` | `ocp_imageset_quay_orgs` | `ocp_imageset_quay` |
| `quay_persistent_volumes` | `ocp_imageset_quay_persistent_volumes` | `ocp_imageset_quay` |
| `quay_podman_authfile` | `ocp_imageset_quay_podman_authfile` | `ocp_imageset_quay` |
| `quay_podman_executable` | `ocp_imageset_quay_podman_executable` | `ocp_imageset_quay` |
| `quay_preferred_url_scheme` | `ocp_imageset_quay_preferred_url_scheme` | `ocp_imageset_quay` |
| `quay_redis_acl_user` | `ocp_imageset_quay_redis_acl_user` | `ocp_imageset_quay` |
| `quay_redis_container_image` | `ocp_imageset_quay_redis_container_image` | `ocp_imageset_quay` |
| `quay_redis_container_local_image` | `ocp_imageset_quay_redis_container_local_image` | `ocp_imageset_quay` |
| `quay_redis_container_name` | `ocp_imageset_quay_redis_container_name` | `ocp_imageset_quay` |
| `quay_redis_data_dir` | `ocp_imageset_quay_redis_data_dir` | `ocp_imageset_quay` |
| `quay_redis_env` | `ocp_imageset_quay_redis_env` | `ocp_imageset_quay` |
| `quay_redis_password` | `ocp_imageset_quay_redis_password` | `ocp_imageset_quay` |
| `quay_redis_volume_path` | `ocp_imageset_quay_redis_volume_path` | `ocp_imageset_quay` |
| `quay_runtime_home` | `ocp_imageset_quay_runtime_home` | `ocp_imageset_quay` |
| `quay_runtime_uid` | `ocp_imageset_quay_runtime_uid` | `ocp_imageset_quay` |
| `quay_runtime_user` | `ocp_imageset_quay_runtime_user` | `ocp_imageset_quay` |
| `quay_server_fqdn` | `ocp_imageset_quay_server_fqdn` | `ocp_imageset_quay` |
| `quay_tls_certificate_source_file` | `ocp_imageset_quay_tls_certificate_source_file` | `ocp_imageset_quay` |
| `quay_users` | `ocp_imageset_quay_users` | `ocp_imageset_quay` |
| `quay_validate_cert` | `ocp_imageset_quay_validate_cert` | `ocp_imageset_quay` |
| `central_mirror_registry_domain_name` | `ocp_infra_central_mirror_registry_domain_name` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_ethernet_connection` | `ocp_infra_central_mirror_registry_ethernet_connection` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_ethernet_interface` | `ocp_infra_central_mirror_registry_ethernet_interface` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_netmask` | `ocp_infra_central_mirror_registry_netmask` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_network_address` | `ocp_infra_central_mirror_registry_network_address` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_network_dns1` | `ocp_infra_central_mirror_registry_network_dns1` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_network_dns2` | `ocp_infra_central_mirror_registry_network_dns2` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_network_gateway` | `ocp_infra_central_mirror_registry_network_gateway` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_ocp_config_staging_root_dir` | `ocp_infra_central_mirror_registry_ocp_config_staging_root_dir` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_ocp_online_pull_secret_filename` | `ocp_infra_central_mirror_registry_ocp_online_pull_secret_filename` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_podman_authfile` | `ocp_infra_central_mirror_registry_podman_authfile` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_server_fqdn` | `ocp_infra_central_mirror_registry_server_fqdn` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_server_hostname` | `ocp_infra_central_mirror_registry_server_hostname` | `ocp_infra_central_mirror_registry` |
| `central_mirror_registry_server_ip` | `ocp_infra_central_mirror_registry_server_ip` | `ocp_infra_central_mirror_registry` |
| `container_image_images` | `ocp_infra_container_image_images` | `ocp_infra_container_image` |
| `container_image_podman_authfile` | `ocp_infra_container_image_podman_authfile` | `ocp_infra_container_image` |
| `_container_firewall_driver` | `_ocp_infra_container_network_firewall_driver` | `ocp_infra_container_network` |
| `_container_network_conf_dir` | `_ocp_infra_container_network_conf_dir` | `ocp_infra_container_network` |
| `_container_network_conf_file` | `_ocp_infra_container_network_conf_file` | `ocp_infra_container_network` |
| `_container_network_firewalld_services` | `_ocp_infra_container_network_firewalld_services` | `ocp_infra_container_network` |
| `_container_network_forbidden_ports` | `_ocp_infra_container_network_forbidden_ports` | `ocp_infra_container_network` |
| `_container_network_host_ports` | `_ocp_infra_container_network_host_ports` | `ocp_infra_container_network` |
| `_container_network_host_services` | `_ocp_infra_container_network_host_services` | `ocp_infra_container_network` |
| `_container_network_published_ports` | `_ocp_infra_container_network_published_ports` | `ocp_infra_container_network` |
| `_container_network_reserved_host_ports` | `_ocp_infra_container_network_reserved_host_ports` | `ocp_infra_container_network` |
| `_container_network_zone` | `_ocp_infra_container_network_zone` | `ocp_infra_container_network` |
| `_bind_image` | `_ocp_infra_dns_bind_image` | `ocp_infra_dns` |
| `_dns_allow_query` | `_ocp_infra_dns_allow_query` | `ocp_infra_dns` |
| `_dns_cname_records` | `_ocp_infra_dns_cname_records` | `ocp_infra_dns` |
| `_dns_domain` | `_ocp_infra_dns_domain` | `ocp_infra_dns` |
| `_dns_forward_records` | `_ocp_infra_dns_forward_records` | `ocp_infra_dns` |
| `_dns_forwarders` | `_ocp_infra_dns_forwarders` | `ocp_infra_dns` |
| `_dns_local_audit_file_name` | `_ocp_infra_dns_local_audit_file_name` | `ocp_infra_dns` |
| `_dns_local_audit_file_size` | `_ocp_infra_dns_local_audit_file_size` | `ocp_infra_dns` |
| `_dns_local_audit_file_versions` | `_ocp_infra_dns_local_audit_file_versions` | `ocp_infra_dns` |
| `_dns_local_security_file_name` | `_ocp_infra_dns_local_security_file_name` | `ocp_infra_dns` |
| `_dns_local_security_file_size` | `_ocp_infra_dns_local_security_file_size` | `ocp_infra_dns` |
| `_dns_local_security_file_versions` | `_ocp_infra_dns_local_security_file_versions` | `ocp_infra_dns` |
| `_dns_loopback_zone` | `_ocp_infra_dns_loopback_zone` | `ocp_infra_dns` |
| `_dns_mgmt_a_records` | `_ocp_infra_dns_mgmt_a_records` | `ocp_infra_dns` |
| `_dns_mgmt_default_octets` | `_ocp_infra_dns_mgmt_default_octets` | `ocp_infra_dns` |
| `_dns_mgmt_forward_zone` | `_ocp_infra_dns_mgmt_forward_zone` | `ocp_infra_dns` |
| `_dns_mgmt_network` | `_ocp_infra_dns_mgmt_network` | `ocp_infra_dns` |
| `_dns_mgmt_prefix_octets` | `_ocp_infra_dns_mgmt_prefix_octets` | `ocp_infra_dns` |
| `_dns_mgmt_ptr_records` | `_ocp_infra_dns_mgmt_ptr_records` | `ocp_infra_dns` |
| `_dns_mgmt_query` | `_ocp_infra_dns_mgmt_query` | `ocp_infra_dns` |
| `_dns_mgmt_reverse_zone` | `_ocp_infra_dns_mgmt_reverse_zone` | `ocp_infra_dns` |
| `_dns_mgmt_vlan` | `_ocp_infra_dns_mgmt_vlan` | `ocp_infra_dns` |
| `_dns_mgmt_zones` | `_ocp_infra_dns_mgmt_zones` | `ocp_infra_dns` |
| `_dns_nameserver` | `_ocp_infra_dns_nameserver` | `ocp_infra_dns` |
| `_dns_nm_dropin` | `_ocp_infra_dns_nm_dropin` | `ocp_infra_dns` |
| `_dns_nm_mode_conf` | `_ocp_infra_dns_nm_mode_conf` | `ocp_infra_dns` |
| `_dns_podman_cmd` | `_ocp_infra_dns_podman_cmd` | `ocp_infra_dns` |
| `_dns_ptr_records` | `_ocp_infra_dns_ptr_records` | `ocp_infra_dns` |
| `_dns_reverse_zone` | `_ocp_infra_dns_reverse_zone` | `ocp_infra_dns` |
| `_dns_runtime_home` | `_ocp_infra_dns_runtime_home` | `ocp_infra_dns` |
| `_dns_runtime_uid` | `_ocp_infra_dns_runtime_uid` | `ocp_infra_dns` |
| `_dns_runtime_user` | `_ocp_infra_dns_runtime_user` | `ocp_infra_dns` |
| `_dns_server_ip` | `_ocp_infra_dns_server_ip` | `ocp_infra_dns` |
| `_dns_stig_nm_file` | `_ocp_infra_dns_stig_nm_file` | `ocp_infra_dns` |
| `_dns_tsig_algorithm` | `_ocp_infra_dns_tsig_algorithm` | `ocp_infra_dns` |
| `_dns_tsig_key_filename` | `_ocp_infra_dns_tsig_key_filename` | `ocp_infra_dns` |
| `_dns_tsig_key_name` | `_ocp_infra_dns_tsig_key_name` | `ocp_infra_dns` |
| `_dns_zone_serial` | `_ocp_infra_dns_zone_serial` | `ocp_infra_dns` |
| `_dns_zone_ttl` | `_ocp_infra_dns_zone_ttl` | `ocp_infra_dns` |
| `_dns_zones` | `_ocp_infra_dns_zones` | `ocp_infra_dns` |
| `_edge_mirror_registry_password` | `_ocp_infra_edge_mirror_registry_password` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_admin_password` | `ocp_infra_edge_mirror_registry_admin_password` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_admin_username` | `ocp_infra_edge_mirror_registry_admin_username` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_domain_name` | `ocp_infra_edge_mirror_registry_domain_name` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_ethernet_connection` | `ocp_infra_edge_mirror_registry_ethernet_connection` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_ethernet_interface` | `ocp_infra_edge_mirror_registry_ethernet_interface` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_netmask` | `ocp_infra_edge_mirror_registry_netmask` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_network_address` | `ocp_infra_edge_mirror_registry_network_address` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_network_dns1` | `ocp_infra_edge_mirror_registry_network_dns1` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_network_dns2` | `ocp_infra_edge_mirror_registry_network_dns2` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_network_gateway` | `ocp_infra_edge_mirror_registry_network_gateway` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_ocp_config_staging_root_dir` | `ocp_infra_edge_mirror_registry_ocp_config_staging_root_dir` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_ocp_online_pull_secret_filename` | `ocp_infra_edge_mirror_registry_ocp_online_pull_secret_filename` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_podman_authfile` | `ocp_infra_edge_mirror_registry_podman_authfile` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_server_fqdn` | `ocp_infra_edge_mirror_registry_server_fqdn` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_server_hostname` | `ocp_infra_edge_mirror_registry_server_hostname` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_server_ip` | `ocp_infra_edge_mirror_registry_server_ip` | `ocp_infra_edge_mirror_registry` |
| `edge_mirror_registry_vlan_id` | `ocp_infra_edge_mirror_registry_vlan_id` | `ocp_infra_edge_mirror_registry` |
| `edge_semaphore_backup_dir` | `ocp_infra_edge_mirror_registry_semaphore_backup_dir` | `ocp_infra_edge_mirror_registry` |
| `edge_semaphore_backup_filename` | `ocp_infra_edge_mirror_registry_semaphore_backup_filename` | `ocp_infra_edge_mirror_registry` |
| `libvirt_vms` | `ocp_infra_libvirt_vms` | `ocp_infra_libvirt` |
| `_mariadb_root_password` | `_ocp_infra_mariadb_root_password` | `ocp_infra_mariadb` |
| `mariadb_root_password` | `ocp_infra_mariadb_root_password` | `ocp_infra_mariadb` |
| `_ui_bind_address` | `_ocp_infra_metal_ui_bind_address` | `ocp_infra_metal_ui` |
| `_ui_container_name` | `_ocp_infra_metal_ui_container_name` | `ocp_infra_metal_ui` |
| `_ui_hostname` | `_ocp_infra_metal_ui_hostname` | `ocp_infra_metal_ui` |
| `_ui_image` | `_ocp_infra_metal_ui_image` | `ocp_infra_metal_ui` |
| `_ui_port` | `_ocp_infra_metal_ui_port` | `ocp_infra_metal_ui` |
| `_ui_service_name` | `_ocp_infra_metal_ui_service_name` | `ocp_infra_metal_ui` |
| `_ui_state_dir` | `_ocp_infra_metal_ui_state_dir` | `ocp_infra_metal_ui` |
| `_ui_tls_dir` | `_ocp_infra_metal_ui_tls_dir` | `ocp_infra_metal_ui` |
| `_ui_user` | `_ocp_infra_metal_ui_user` | `ocp_infra_metal_ui` |
| `mirror_registry_pickup_domain_name` | `ocp_infra_mirror_registry_pickup_domain_name` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_ethernet_connection` | `ocp_infra_mirror_registry_pickup_ethernet_connection` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_ethernet_interface` | `ocp_infra_mirror_registry_pickup_ethernet_interface` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_netmask` | `ocp_infra_mirror_registry_pickup_netmask` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_network_address` | `ocp_infra_mirror_registry_pickup_network_address` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_network_dns1` | `ocp_infra_mirror_registry_pickup_network_dns1` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_network_dns2` | `ocp_infra_mirror_registry_pickup_network_dns2` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_network_gateway` | `ocp_infra_mirror_registry_pickup_network_gateway` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_server_hostname` | `ocp_infra_mirror_registry_pickup_server_hostname` | `ocp_infra_mirror_registry_pickup` |
| `mirror_registry_pickup_server_ip` | `ocp_infra_mirror_registry_pickup_server_ip` | `ocp_infra_mirror_registry_pickup` |
| `pki_csr_certificate_filename` | `ocp_infra_pki_csr_certificate_filename` | `ocp_infra_pki` |
| `pki_csr_certificate_group` | `ocp_infra_pki_csr_certificate_group` | `ocp_infra_pki` |
| `pki_csr_certificate_mode` | `ocp_infra_pki_csr_certificate_mode` | `ocp_infra_pki` |
| `pki_csr_certificate_owner` | `ocp_infra_pki_csr_certificate_owner` | `ocp_infra_pki` |
| `pki_csr_common_name` | `ocp_infra_pki_csr_common_name` | `ocp_infra_pki` |
| `pki_csr_country` | `ocp_infra_pki_csr_country` | `ocp_infra_pki` |
| `pki_csr_email` | `ocp_infra_pki_csr_email` | `ocp_infra_pki` |
| `pki_csr_filename` | `ocp_infra_pki_csr_filename` | `ocp_infra_pki` |
| `pki_csr_generate` | `ocp_infra_pki_csr_generate` | `ocp_infra_pki` |
| `pki_csr_locality` | `ocp_infra_pki_csr_locality` | `ocp_infra_pki` |
| `pki_csr_org_name` | `ocp_infra_pki_csr_org_name` | `ocp_infra_pki` |
| `pki_csr_org_unit_name` | `ocp_infra_pki_csr_org_unit_name` | `ocp_infra_pki` |
| `pki_csr_private_key` | `ocp_infra_pki_csr_private_key` | `ocp_infra_pki` |
| `pki_csr_sans` | `ocp_infra_pki_csr_sans` | `ocp_infra_pki` |
| `pki_csr_self_sign` | `ocp_infra_pki_csr_self_sign` | `ocp_infra_pki` |
| `pki_csr_staging_dir` | `ocp_infra_pki_csr_staging_dir` | `ocp_infra_pki` |
| `pki_key_filename` | `ocp_infra_pki_key_filename` | `ocp_infra_pki` |
| `pki_key_generate` | `ocp_infra_pki_key_generate` | `ocp_infra_pki` |
| `pki_key_group` | `ocp_infra_pki_key_group` | `ocp_infra_pki` |
| `pki_key_mode` | `ocp_infra_pki_key_mode` | `ocp_infra_pki` |
| `pki_key_owner` | `ocp_infra_pki_key_owner` | `ocp_infra_pki` |
| `pki_key_size` | `ocp_infra_pki_key_size` | `ocp_infra_pki` |
| `pki_key_staging_dir` | `ocp_infra_pki_key_staging_dir` | `ocp_infra_pki` |
| `pki_key_type` | `ocp_infra_pki_key_type` | `ocp_infra_pki` |
| `_semaphore_admin_password` | `_ocp_infra_semaphore_admin_password` | `ocp_infra_semaphore` |
| `_semaphore_mariadb_password` | `_ocp_infra_semaphore_mariadb_password` | `ocp_infra_semaphore` |
| `_semaphore_rpm_dir` | `_ocp_infra_semaphore_rpm_dir` | `ocp_infra_semaphore` |
| `_semaphore_rpm_sha256` | `_ocp_infra_semaphore_rpm_sha256` | `ocp_infra_semaphore` |
| `semaphore_access_key_encryption` | `ocp_infra_semaphore_access_key_encryption` | `ocp_infra_semaphore` |
| `semaphore_admin_user_email` | `ocp_infra_semaphore_admin_user_email` | `ocp_infra_semaphore` |
| `semaphore_admin_user_name` | `ocp_infra_semaphore_admin_user_name` | `ocp_infra_semaphore` |
| `semaphore_admin_user_password` | `ocp_infra_semaphore_admin_user_password` | `ocp_infra_semaphore` |
| `semaphore_backup_dir` | `ocp_infra_semaphore_backup_dir` | `ocp_infra_semaphore` |
| `semaphore_backup_filename` | `ocp_infra_semaphore_backup_filename` | `ocp_infra_semaphore` |
| `semaphore_config_file_dir` | `ocp_infra_semaphore_config_file_dir` | `ocp_infra_semaphore` |
| `semaphore_config_file_name` | `ocp_infra_semaphore_config_file_name` | `ocp_infra_semaphore` |
| `semaphore_download_url` | `ocp_infra_semaphore_download_url` | `ocp_infra_semaphore` |
| `semaphore_mariadb_root_password` | `ocp_infra_semaphore_mariadb_root_password` | `ocp_infra_semaphore` |
| `semaphore_port` | `ocp_infra_semaphore_port` | `ocp_infra_semaphore` |
| `semaphore_project_name` | `ocp_infra_semaphore_project_name` | `ocp_infra_semaphore` |
| `semaphore_restore_backup` | `ocp_infra_semaphore_restore_backup` | `ocp_infra_semaphore` |
| `semaphore_save_download` | `ocp_infra_semaphore_save_download` | `ocp_infra_semaphore` |
| `semaphore_service_user_name` | `ocp_infra_semaphore_service_user_name` | `ocp_infra_semaphore` |
| `semaphore_service_user_password` | `ocp_infra_semaphore_service_user_password` | `ocp_infra_semaphore` |
| `semaphore_systemd_service_name` | `ocp_infra_semaphore_systemd_service_name` | `ocp_infra_semaphore` |
| `semaphore_url` | `ocp_infra_semaphore_url` | `ocp_infra_semaphore` |
| `service_component_root_dir` | `ocp_infra_service_component_root_dir` | `ocp_infra_service_component` |
| `yum_config_client` | `ocp_infra_yum_config_client` | `ocp_infra_yum` |
| `yum_fetch_gpg` | `ocp_infra_yum_fetch_gpg` | `ocp_infra_yum` |
| `yum_gpg_key_url` | `ocp_infra_yum_gpg_key_url` | `ocp_infra_yum` |
| `yum_repository_baseurl` | `ocp_infra_yum_repository_baseurl` | `ocp_infra_yum` |
| `yum_repository_description` | `ocp_infra_yum_repository_description` | `ocp_infra_yum` |
| `yum_repository_enabled` | `ocp_infra_yum_repository_enabled` | `ocp_infra_yum` |
| `yum_repository_gpgcheck` | `ocp_infra_yum_repository_gpgcheck` | `ocp_infra_yum` |
| `yum_repository_gpgkey` | `ocp_infra_yum_repository_gpgkey` | `ocp_infra_yum` |
| `yum_repository_name` | `ocp_infra_yum_repository_name` | `ocp_infra_yum` |
| `yum_sync_log_file` | `ocp_infra_yum_sync_log_file` | `ocp_infra_yum` |
| `yum_sync_package` | `ocp_infra_yum_sync_package` | `ocp_infra_yum` |
| `yum_sync_package_name` | `ocp_infra_yum_sync_package_name` | `ocp_infra_yum` |
| `yum_sync_repo` | `ocp_infra_yum_sync_repo` | `ocp_infra_yum` |
| `yum_sync_repo_id` | `ocp_infra_yum_sync_repo_id` | `ocp_infra_yum` |
| `yum_sync_staging_dir` | `ocp_infra_yum_sync_staging_dir` | `ocp_infra_yum` |

Names that are not aliases:

| Old name | New name | Note |
| --- | --- | --- |
| `ocp_preinstall_site_network_address` | `ocp_cluster_pre_install_site_network_address` | A typo in the old default node list. Nothing defined it, so that default could not render. The default nodes now follow the site network address. Not aliased. |
| `ocp_clients_oc_mirror_version` | `ocp_cluster_clients_oc_mirror_version` | Set by three mirror plays, never read by the role (it reads `..._binary_version`). Renamed only; still not read. |
| `ocp_pre_install_metal_agent_config_template` | `ocp_cluster_pre_install_metal_agent_config_template` | Set by `ocp-preinstall-config.yaml`, never read. Renamed only. |
| `ocp_pre_install_metal_install_config_template` | `ocp_cluster_pre_install_metal_install_config_template` | Set by `ocp-preinstall-config.yaml`, never read. Renamed only. |
| `ocp_operator_ocp_install_dir` | `ocp_operator_install_ocp_install_dir` | A misnamed role var in `ocp-operators.yaml`. The play already set the right name to the same value. |
| `_ocp_clients_oc_archive`, `_ocp_clients_oc_stage`, `_ocp_clients_oc_mirror_archive`, `_ocp_clients_oc_mirror_stage`, `_ocp_installer_archive`, `_ocp_installer_stage`, `_ocp_installer_rhcos_stage`, `osus_package_manifest` | same names with the new prefix | Set inside the role (`set_fact` or `register`). Not inputs, so no alias. |
| `clair_container_image`, `clair_container_local_image`, `clair_container_name` | same names with the `ocp_imageset_` prefix | Set by `edge-mirror-registry.yaml`, never read by the role (it has no Clair container task). Renamed only. |
| `imageset_config_ocp_config_staging_root_dir`, `imageset_config_ocp_imageset_config_filename` | same names with the `ocp_imageset_` prefix | Set by three mirror plays, never read by the role (it writes `<workspace_dir>/ocp-isc.yaml`). Renamed only. |
| `quay_tls_private_key` | not renamed | Read from the vault vars file `secrets/quay-ssl.key` that `deploy_airgap_bastion.yml` stages on the drive. That file is an external contract, so it is not part of this rename. |
| `quay_version`, `clair_version` | not renamed | Pins in `pins/versions.yml`, not role variables. |
| `_quay_*` and `quay_*` facts set inside the role (`quay_podman_volumes`, `quay_db_container_created`, `_quay_subuid_*`, `_quay_robot_*`, ...) | not renamed | Not inputs and not flagged by the lint rule. They are internal `set_fact`/`register` names. |
| every `isc_dhcpd_*` and `tftp_*` variable (roles `ocp_infra_isc_dhcpd`, `ocp_infra_tftp`) | not renamed | They feed the DHCP and TFTP boot options and the iPXE files. A boot-path change needs the PXE rig, so both roles keep their names and their `.ansible-lint-ignore` lines. |
| `semaphore_enabled`, `ocp_metal_ui_enabled` | not renamed | Component flags that `payload/ks.cfg`, `scripts/assemble-drive.sh`, `group_vars`, the example inventory and the drive builder read. Their roles' other variables are renamed. |
| `semaphore_rpm_sha256` | not renamed | A pin in `pins/versions.yml`. The role reads it as the RPM checksum (an external contract), and also accepts `_ocp_infra_semaphore_rpm_sha256`. |
| `semaphore_storage_dir` | not renamed | The staging-drive path used when `ocp_infra_semaphore_save_download` is true. The role has no default for it. |
| `semaphore_version` | not renamed | A pin in `pins/versions.yml`. The vault-password task reads it as an external contract. |
| facts and `register` names set inside the `ocp_infra_*` roles (`_dns_rendered_zones`, ...) | not renamed | Not inputs and not flagged by the lint rule. |
