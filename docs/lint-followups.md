# Lint follow-ups

Lint sets `ANSIBLE_ROLES_PATH` to `collections/drive_builder/roles` and
`collections/edge_host/roles`. Bare names such as `ocp_infra_dns` and
`ocp_operator_osus` resolve there. The extra `ocp-operator` entry is
gone. `ansible.cfg` stays `collections/drive_builder/roles` for `./btb`.
Findings that remain are `path rule` lines in `.ansible-lint-ignore`.
Short names on that `roles_path` are the contract.
`btb.edge_host.<role>` FQCN is a later change. The collection is not
installed with ansible-galaxy. The stager copies a raw `roles/` tree,
and `collections/edge_host/ansible.cfg` sets `roles_path = roles`.

`var-naming[no-role-prefix]` uses that bare directory name as the
required variable prefix. The old nested directory's last component
(`dns`, `tftp`, `semaphore`) matched the existing prefixes, so the rule
did not fail. The variables are unchanged. The section below lists the
ignore lines this rename made visible and how many are left.
Syntax-check reaches tasks that call `infra.quay_configuration`,
`community.libvirt`, and `ansible.mysql` now that those roles are direct
children of `roles/`. CI does not install those collections.
`collections/syntax_stubs/` holds empty modules so the check can resolve
the names. That path is first on `ANSIBLE_COLLECTIONS_PATH` because the
installed `community.libvirt` has no `virt_install` module. This repo
does not call the other modules in that collection.

## Role-prefix variable names

2026-12-03: flattening the `ocp-*` role directories made 42 existing
`var-naming[no-role-prefix]` findings visible. ansible-lint 24.10 takes
the variable prefix from the role directory name. The nested dns
role used its last component, `dns`, which already matched
the variables. The bare name `ocp_infra_dns` does not. The slash in the
old name hid that debt.

2026-12-04: the `ocp_cluster_*` roles and `ocp_operator_osus` now use
their role prefix, and so do the eight `ocp_imageset_*` roles and 13 of the
15 `ocp_infra_*` roles. The old
names still work as deprecation aliases; `docs/upgrading.md` has the
old-to-new table and the removal note. `.ansible-lint-ignore` works per
file, so a line can go only when the whole file is clean. Counts from
`ansible-lint --profile production` with the CI paths and no ignore file:

| | Before | After `ocp_cluster_*` / osus | After `ocp_imageset_*` | After `ocp_infra_*` |
| --- | --- | --- | --- | --- |
| Ignore lines from the flatten | 42 | 32 | 21 | 7 |
| `no-role-prefix` ignore lines in total | 74 | 64 | 53 | 39 |
| `no-role-prefix` findings in those 42 files | 595 | 443 | 276 | 44 |
| `no-role-prefix` findings in the repo | 741 | 589 | 422 | 190 |

Removed lines (these files have no findings now):
`playbooks/ocp-operators.yaml`, `playbooks/ocp-postinstall-config.yaml`,
`playbooks/ocp-preinstall-config.yaml`,
`playbooks/mirror-imageset-to-central.yaml`,
`playbooks/mirror-imageset-to-edge.yaml`,
`playbooks/mirror-imageset-to-pickup.yaml`,
`playbooks/central-mirror-registry.yaml`,
`playbooks/mirror-registry-pickup.yaml`,
`playbooks/reposync-yum-packages-to-seed.yaml`,
`playbooks/reposync-yum-repos-to-seed.yaml`,
`playbooks/semaphore-mariadb.yaml`, and the defaults of the seven
`ocp_cluster_*`/`ocp_operator_osus` roles, the eight `ocp_imageset_*`
roles and nine `ocp_infra_*` roles (`central_mirror_registry`,
`container_image`, `container_network`, `dns`, `edge_mirror_registry`,
`libvirt`, `mariadb`, `service_component`, `yum`). The other 146
findings are in `extra_roles/*` and `hw_*` files and were never part of
the 42.

Still to do. These seven lines stay on purpose:

- `ocp_infra_isc_dhcpd` and `ocp_infra_tftp` (defaults, 5 and 12
  findings). Their variables feed DHCP and TFTP boot options and the
  iPXE files, and a boot-path change needs the PXE rig. They are not
  renamed.
- `ocp_infra_semaphore/defaults/main.yaml` (1 finding, `semaphore_enabled`)
  and `ocp_infra_metal_ui/defaults/main.yaml` (1 finding,
  `ocp_metal_ui_enabled`). `payload/ks.cfg`, `scripts/assemble-drive.sh`,
  `group_vars`, the example inventory and the drive builder read these two
  component flags, so they keep their names.
- `playbooks/edge-mirror-registry.yaml` (13 findings),
  `playbooks/hw_process_discovered.yml` (11) and
  `playbooks/deploy_airgap_bastion.yml` (1). Each still sets variables for
  `ocp_infra_isc_dhcpd` or `ocp_infra_tftp`. Their lines go when those two
  roles are renamed on the PXE rig.

## Excluded paths

- `cache/`
- `artifacts/`
- `reference/`
- `secrets/`
- `manifest/`
- `payload/profile/`
- `.github/`

## Plays whose roles are not in the tree

Phase 4 removes these. `automation-hub.yaml` is the playbook in
`exclude_paths` that still names a missing role.

- `collections/edge_host/playbooks/automation-hub.yaml` names `ocp_infra_automation_hub`

## Image archive digest

`scripts/image_archive_stamp.py` records the pinned registry digest and
the sha256 of the tar file. It does not measure the digest inside the
archive. `skopeo` is not installed in CI, and the pull task does not call
it. Rewriting the tar and the stamp together is not detected.

Follow-up, once `skopeo` is available where images are pulled: `skopeo
inspect docker-archive:<archive>` and require `Digest` to equal the
pinned registry digest.

## Clair configuration

`collections/edge_host/roles/ocp_imageset_clair/tasks/configure-clair.yaml` was
missing, and the ignore line that named it had no usable path. The file
is present and fails closed. The real Clair configuration tasks are still
not in this tree.
