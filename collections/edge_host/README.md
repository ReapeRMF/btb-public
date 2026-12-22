# btb.edge_host

This directory is the edge host collection. The namespace and name in
`galaxy.yml` make the collection FQCN `btb.edge_host`. It stays in this
repo. It is not published to Ansible Galaxy. `galaxy.yml` records the
license as `MIT-0`, the SPDX id already used by files in this tree.
`meta/runtime.yml` requires Ansible `>=2.14`. That is the RHEL 9.8
package `ansible-core-2.14.18` that runs the edge play. Nothing in
this tree needs 2.15. `.ansible-lint` lists `2.14` in
`supported_ansible_also` because ansible-lint 24.10 otherwise starts
its supported list at 2.15. The stager copies these roles and
playbooks onto the media. It does not install this collection with
`ansible-galaxy`.

`scripts/stage-drive-payload.sh` copies the collection onto the OEMDRV
volume as `ansible/`. That copy is `roles/`, `playbooks/`, `ansible.cfg`,
`hosts.yml`, `group_vars/`, and `host_vars/`. `galaxy.yml`,
`requirements.yml`, `meta/runtime.yml`, `CHANGELOG.md`, and this README
stay in the checkout. The kickstart
reads OEMDRV `ansible/` and copies it to `/var/lib/edge-ansible`.

Role directories are flat snake_case names, such as `ocp_infra_dns`.
Plays call those bare names. This tree does not rewrite `roles:` or
`include_role` to `btb.edge_host.<role>`. Old nested names fail with
role-not-found. The old-to-new table is in
[docs/upgrading.md](../../docs/upgrading.md).

`group_vars/all/versions.yml` is a checkout symlink to `pins/versions.yml`.
The relative target is `../../../../pins/versions.yml`. The stager writes
a regular file at media `ansible/group_vars/all/versions.yml`.

`requirements.yml` pins the collections CI installs from that file:
`ansible.posix` 1.5.4, `community.general` 8.3.0, `kubernetes.core`
2.4.2, `containers.podman` 1.20.2, and `community.crypto` 2.26.9.
Those last two load on ansible-core 2.14 and 2.16.

`host_collections` in `pins/catalog.yml` is the only collection pin
list, and the versions above are the same ones. Which path installs what:

- **Kickstart edge (supported).** The drive builder copies every
  `host_collections` tarball to `html/pub/ansible/collections`. The
  kickstart installs each one into `/var/lib/edge-ansible/collections`
  with `ansible-galaxy --offline`. The edge runs ansible-core 2.14.18,
  so every edge-used pin must allow it. A test enforces that.
- **Legacy genesis path (marked for removal).** `seed_airgap_bundle.yml`
  downloads the same `host_collections` list, with a sha256 check that
  fails closed, into `$AIRGAP_PAYLOAD/ansible_collections`.
  `deploy_airgap_bastion.yml` installs those tarballs on genesis with
  `ansible-galaxy --offline` into `airgap_collections_path`
  (default `~/.ansible/collections`). This directory's `ansible.cfg`
  searches `collections` instead, so with that config pass
  `-e airgap_collections_path=$PWD/collections`.

The standalone iLO PXE prep role is documented in
[roles/ilo_pxe_prep/README.md](roles/ilo_pxe_prep/README.md). It is not
part of the bastion install.

## Optional components

`hw_collector_enabled` and `ocp_metal_ui_enabled` default to `true`, and `semaphore_enabled` defaults to `false` (opt-in rollback) in role defaults,
`site-example/inventory/group_vars/all/main.yml`, and
`group_vars/all/components.yml`. `true` is the current Ansible install.
`false` skips only the Ansible role or play. Kickstart `%post` still
installs and enables the UI, hw-interrogator, and Semaphore bundle
units. A drive built without those archives still fails in `%post`
until a follow-up makes the kickstart and the stager flag-aware.
`seed_airgap_bundle.yml` still writes `manifest.yml` with the UI and
collector archive names. That file is part of the same follow-up.
DNS, container networking, Quay, `apply-site.sh`, the pins, the
configurator RPM fallback, and `pull_secret` stay on. They are not
flags. DHCP and TFTP exist only for hardware discovery. With
`hw_collector_enabled` false they do not run, and a `dhcpd` or `tftp`
unit left from an earlier run is stopped and disabled. The fallback
is static inventory, with no PXE. `hw_process_discovered.yml` still
requires `ocp_metal_ui_enabled` because it reads the metal UI
inventory. BIND still runs when the collector is false.

| Flag | Default | What Ansible skips | Kickstart when it is false |
| --- | --- | --- | --- |
| `semaphore_enabled` | `false` | `roles/ocp_infra_semaphore`, `playbooks/semaphore-mariadb.yaml`, the MariaDB bundle tasks in `playbooks/edge-mirror-registry.yaml`, and the Semaphore backup staged by `roles/ocp_infra_edge_mirror_registry` | `install-semaphore-mariadb.sh` reads `components.yml`. When the flag is false it logs that Semaphore is disabled, installs nothing, touches `semaphore-mariadb.done`, and exits 0. It does not change the systemd unit. A mistyped key is ignored and the flag stays true. To install after a disabled boot, set `semaphore_enabled` true, run `rm /var/lib/semaphore-mariadb.done`, and run `systemctl start semaphore-mariadb.service`. Run `ansible-playbook` on the host if you do not want the Semaphore UI. |
| `hw_collector_enabled` | `true` | `roles/hw_collector`, `playbooks/setup_bastion.yml`, the hw-interrogator image build, the iPXE binaries and `boot.ipxe` in `deploy_airgap_bastion.yml`, and the DHCP and TFTP roles in `edge-mirror-registry.yaml`, `deploy_airgap_bastion.yml`, and `hw_process_discovered.yml`. Those plays stop and disable `dhcpd` and `tftp` when this flag is false. Config files stay. | `%post` still requires the hw-interrogator archive and enables `hw-interrogator.service`. The on-media bundle name stays `hw-interrogator`. |
| `ocp_metal_ui_enabled` | `true` | `roles/ocp_infra_metal_ui` and the UI tasks in `playbooks/seed_airgap_bundle.yml` and `playbooks/deploy_airgap_bastion.yml` | `%post` still requires the UI archive and enables `ocp-metal-ui.service`. Ansible does not start the UI container. |
| `custom_site_role_enabled` | `false` | the optional extra hardening roles in `playbooks/mirror-registry-pickup.yaml`, `playbooks/semaphore-mariadb.yaml`, `playbooks/central-mirror-registry.yaml`, `playbooks/edge-mirror-registry.yaml`, and `playbooks/automation-hub.yaml`. The fallback is no STIG hardening: the plays run their service roles only. When false, the plays skip those roles with `include_role` and `when`, so they also work when the optional roles are not installed. The flag is read at run time, so it can be set in `group_vars`, `host_vars`, or the site overlay (`$BTB_SITE_DIR/edge/group_vars/all/`), not only with `-e`. Set true only when those roles are present under `roles/`; otherwise the play stops early and says so | not read by the kickstart |

A role checks its hard dependencies only when its flag is true, and
before the expensive work. Semaphore requires the sibling
`ocp_infra_mariadb` role and `semaphore_rpm_sha256` (a 64-character
sha256). It does not look for `group_vars/all/versions.yml` next to
the role, because the kickstart bundle only has `group_vars/all.yaml`.
The bundle script passes `/var/lib/edge-ansible/group_vars/all/versions.yml`
with `-e @file`.
The metal UI requires its unit template. `_ocp_infra_metal_ui_state_dir` is checked
against the role default `/var/lib/ocp-metal-ui`. The interrogator
image build requires `ansible_src/roles/hw_discovery/tasks/build-ipa.yml`
before it builds the IPA image. That tasks file is also at
`collections/edge_host/roles/hw_discovery/tasks/build-ipa.yml`.
`ansible.posix` stays in `requirements.yml`. Argument specs list the
flag only. The rest of each role interface is a follow-up. The metal UI
role directory is `ocp_infra_metal_ui`, which satisfies ansible-lint
`role-name`. `meta/main.yml` for that role is still a follow-up.
Includes use the bare directory name on `roles_path`.
`btb.edge_host.<role>` stays a later change: the collection is not
installed with ansible-galaxy, the stager copies the raw `roles/` tree,
and `ansible.cfg` sets `roles_path = roles`.

## PXE discovery

DHCP offers iPXE by firmware, and only when hardware discovery is on. A user-class of `iPXE` gets an HTTP URL for `/ipxe/boot.ipxe`. Architecture `00:07` or `00:09` gets `ipxe.efi` from the TFTP root. BIOS and every other architecture get `ipxe.pxe`. With `hw_collector_enabled` false there is no PXE; use static inventory.

Secure Boot must be off before a machine PXE-boots for hardware discovery. iPXE is unsigned and there is no shim. The chain and the checksums are in `roles/hw_discovery/OPERATIONS_GUIDE.md` and [SERVICES.md](../../SERVICES.md).
