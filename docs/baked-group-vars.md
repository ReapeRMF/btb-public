# Baked group_vars and RPM-only keys

The edge install loads site data from `collections/edge_host/group_vars/all/`. `components.yml` in that directory sets `semaphore_enabled`, `hw_collector_enabled`, and `ocp_metal_ui_enabled`. `semaphore_enabled` defaults to `false` (opt-in rollback during transition); `hw_collector_enabled` and `ocp_metal_ui_enabled` default to `true`. That file is what an unattended first boot reads. The edge play loads it as group vars. `false` skips the Ansible role or play only. Kickstart `%post` still installs the units. `install-semaphore-mariadb.sh` passes `/var/lib/edge-ansible/group_vars/all/versions.yml` to the bundle play with `-e @file`, and it passes `components.yml` from that same directory when the file is present. A missing `versions.yml` is an error and the bundle is not installed. When `components.yml` sets `semaphore_enabled` false, the script logs that Semaphore is disabled, installs nothing, touches `/var/lib/semaphore-mariadb.done`, and exits 0. It does not change systemd units. A key other than `semaphore_enabled` is ignored, including a mistyped name, and the flag stays at its default, true. A value that is not true or false is an error and the bundle is not installed. The done marker is what stops the next boot. To install Semaphore after a disabled first boot, set `semaphore_enabled: true` in `/var/lib/edge-ansible/group_vars/all/components.yml`, run `rm /var/lib/semaphore-mariadb.done`, and run `systemctl start semaphore-mariadb.service`. The bundle play uses `semaphore_enabled | default(false)` because its own `group_vars/all.yaml` does not define the flag. The extra-vars file supplies the flag. The Semaphore role still requires the variable `semaphore_rpm_sha256` when the flag is true. That pin comes from the `versions.yml` extra vars.  `site.yml` holds `config_root_path` (`/var/ocp-config`, the generic staging root, not an inventory path), `hostname`, and the same site and network key names as `site-example/inventory/group_vars/all/site.yml` (`site_name`, `project`, `site`, `network.*`, including `network.hosts.edge_mirror_registry.vlan_id`). `edge_vars.yaml` is the prepared edge vars. Values in the repo are the fake TEST-NET-1 example (`192.0.2.0/24`, VLAN 1, `example.internal`). `apply-site.sh` overwrites the network and hostname fields in `site.yml` from the accepted `site.env`. Site values and the pins both live in `group_vars/all/`.

`openshift_releases` is not set in these files. The pins in `pins/versions.yml` stay the default.

The example inventory key `environment` is not copied into the edge play's group_vars. Ansible reserves that name, and a play sees an empty list when it is set there. It remains in `site-example/inventory/group_vars/all/site.yml`. When the configurator fallback file exists, the edge play loads it with `include_vars` and that file can still define `environment`.

Load order on the edge play, when the RPM tree is present: group vars, then `include_vars` of `global_vars_file`, then `include_vars` of the baked `group_vars/all/edge_vars.yaml`. The second include is what the old `vars_files` list did. Baked edge vars win on a shared key. Without the RPM, only the group vars load, and the second include still reapplies the baked edge file.

`applications.semaphore.service_password` is `{{ vault_semaphore_os_user_password_hash }}` with no default. The hash itself is not in git. Assemble reads `secrets/semaphore-os-user.hash` (one sha512-crypt hash, not committed) and encrypts it with the existing edge vault password into `secrets/vault_semaphore.yml`, mode 0600. When `collections/edge_host/group_vars/all/components.yml` sets `semaphore_enabled` false, assemble skips that step and prints a one-line note. Otherwise a missing hash file still stops the assemble. The kickstart copies that file to `group_vars/all/vault_semaphore.yml` on the host. The variable inside the vault file is `vault_semaphore_os_user_password_hash`. First boot and later Semaphore runs decrypt it with `--vault-id edge@/usr/local/sbin/site-vault-id`. The Semaphore role asserts the value is set and starts with `$6$` before it creates the OS user. A documented placeholder, not a password, is `$6$EXAMPLE$not-a-real-hash`. The old real hash remains in git history. Rotation and history cleanup are the maintainer's decision and are not done here. The staged edge vars file is mode 0600. Git stores that file as 0644 because it cannot record 0600.

## What the edge play loads without the RPM

`edge-mirror-registry.yaml` does not `vars_files` the RPM. Group vars supply:

- `config_root_path`, `global_vars_file`, `hostname`, `site_name`, `project`, `site`
- `network.address`, `network.subnet_mask`, `network.gateway_ipv4_ip`, `network.dns1_ipv4_ip`, `network.dns2_ipv4_ip`, `network.domain_name`
- `network.hosts.edge_mirror_registry.ipv4_ip`, `vlan_id`, `nic_port`, `hostname`
- from `all/cluster.yml`: `boot_drive_device`, `connections`, `site_cluster`, `site_dhcp_hosts` (overlaid by `$BTB_SITE_DIR/edge/group_vars/all/cluster.yml`)
- from `all/edge_vars.yaml`: `name`, `container_images`, `container_registry`, `applications`, `databases`, `services`, `ocp_tools`, `ocp_imagesets`, `ocp_cluster`

`container_registry.scanner` is not in the baked edge vars. The edge play skips Clair when that value is undefined.

## Missing / RPM-only

These files are not in the repo. `host_vars` still point at them under `{{ config_root_path }}/infra/`, which is `/var/ocp-config/infra/` after the optional RPM is extracted and moved to the generic root. The edge install does not require them. Plays that `vars_files` them fail if the file is absent.

| File | Still required by |
| --- | --- |
| `infra/global_vars.yaml` | Optional overlay on the edge play when the file exists. Other plays below also load it. Keys beyond `project`, `environment`, `site`, and `network.*` are whatever the RPM shipped. |
| `infra/edge_vars.yaml` | Not used by the edge install play (that play uses the baked file). `ocp-preinstall-config.yaml`, `ocp-postinstall-config.yaml`, `mirror-imageset-to-edge.yaml`, and `ocp-operators.yaml` still load this path. `apply-site.sh` patches `hostname` here when the file exists. |
| `infra/seed_vars.yaml` | `reposync-yum-packages-to-seed.yaml`, `reposync-yum-repos-to-seed.yaml` |
| `infra/central_vars.yaml` | `central-mirror-registry.yaml`, `mirror-imageset-to-central.yaml` |
| `infra/pickup_vars.yaml` | `mirror-registry-pickup.yaml`, `mirror-imageset-to-pickup.yaml` |
| `infra/automation_hub_vars.yaml` | `automation-hub.yaml` |

The configurator RPM is optional. When it is present, kickstart extracts it and moves every child of the unpacked tree up to `/var/ocp-config/`, including `infra`, `imageset`, and `cluster-install`. A sibling such as `docs/` is moved with them. It is not deleted. When the RPM is absent, baked group_vars are enough.

No play under `collections/edge_host/` reads `/etc/genesis/edge_vars.yaml`. `edge_vars_file` remains on the non-install plays (`ocp-preinstall-config.yaml`, `ocp-postinstall-config.yaml`, `mirror-imageset-to-edge.yaml`, `ocp-operators.yaml`, `semaphore-mariadb.yaml`) and in `host_vars/edge.yaml`, pointed at the generic fallback path. The edge install play does not `vars_files` that path. The Semaphore first-boot bundle passes the baked edge vars file, or the fallback file when the baked one is absent. It also passes `versions.yml` and, when present, `components.yml` with `-e @file`.

`edge.example.internal` and `genesis.example.internal` in the kickstart hosts file are intentional. Quay calls `https://edge.example.internal`, and `genesis` is the install alias. They are not the example site domain. The prompt example for a domain is `example.internal`.

A first boot whose baked `site_name` is still `example` prints a warning. It does not stop the install. Off-repo readers of the old `/var/ocp-config/ocp/dev/<name>` path will not find it. The path is `/var/ocp-config`.
