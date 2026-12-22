# `ocp_cluster_agent_iso`

Builds the OpenShift agent ISO from `install-config.yaml` and
`agent-config.yaml` with `openshift-install-fips agent create image`. A
re-run with the same inputs does nothing. It can also check the pair
without building anything, and copy the ISO where httpd serves it for
Redfish virtual media.

The install dir layout, file owners and how to read the credentials are
in [docs/ocp-install.md](../../../../docs/ocp-install.md).

## Quick start

```bash
ansible-playbook -i examples/hosts.yml examples/playbook.yml
```

The play needs the installer at
`/opt/ocp/baremetal/4.20.36/openshift-install-fips` (the
`ocp_cluster_installer` role puts it there) and the two config files in
`/opt/ocp/baremetal/4.20.36/install` (step 02 renders them).

## What it does

1. Checks the installer and `nmstatectl` exist.
2. Finds the config pair: the source dir first, else the kept copy in
   `<install_dir>/.btb-src/`. The installer deletes its inputs, so the
   role keeps that copy (0700 dir, 0600 files, since `install-config.yaml`
   holds the pull secret).
3. Air-gap preflight (on by default): `install-config.yaml` must have a
   top-level `imageDigestSources` (or the older `imageContentSources`) and
   an `additionalTrustBundle` with a certificate. The file is read with
   `no_log`; only "present or not" is kept.
4. Compares the sha256 of both files and the installer with
   `<install_dir>/.btb-agent-iso.json`. Same sums and the ISO is there:
   nothing runs.
5. Otherwise removes the old stamp, copies the pair into the install dir,
   runs `agent create image`, checks the ISO exists, and writes the stamp
   (0600). The stamp holds sums only, no times, so it is byte-identical on
   a re-run. An interrupted build leaves no stamp, so the next run builds
   again.
6. Sets `auth/` to 0700 and its files to 0600. They stay owned by the
   user that ran the installer (root on the edge host).
   `ocp_cluster_install_wait` enforces the same modes after the install.

### When it refuses to rebuild

A new ISO replaces `auth/` and the installer state, so the kubeadmin
password and kubeconfig of the running or finished install are lost. The
role refuses a rebuild (the inputs or the installer changed, or the ISO is
gone) while any of these is in the install dir, and names the one it found:

| Marker | Written by | Means |
| --- | --- | --- |
| `.btb-nodes-booted.json` | `ocp_cluster_node_boot` | Nodes booted from the ISO |
| `.btb-install-started.json` | `ocp_cluster_install_wait` | The wait started (covers `manual` and `none` boot) |
| `.btb-install-complete.json` | `ocp_cluster_install_wait` | The install finished |
| `.openshift_install_state.json` with no `.btb-agent-iso.json` | a hand-run installer | A dir built by hand; adopting it needs force |

`ocp_cluster_install_force=true` (or `ocp_cluster_agent_iso_force=true`)
rebuilds anyway, and then removes the first three markers, because they
describe the old install. Use it only when you mean to reinstall.

## Variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `ocp_cluster_agent_iso_install_dir` | `ocp_cluster_install_dir`, else `/opt/ocp/baremetal/4.20.36/install` | Where the installer runs |
| `ocp_cluster_agent_iso_source_dir` | install dir | Where the config pair is read from |
| `ocp_cluster_agent_iso_installer_bin` | `<install_dir>/../openshift-install-fips` | Installer binary |
| `ocp_cluster_agent_iso_iso_filename` | `agent.x86_64.iso` | ISO name the installer writes |
| `ocp_cluster_agent_iso_nmstatectl_required` | `true` | Fail early without `nmstatectl` |
| `ocp_cluster_agent_iso_nmstatectl_path` | `/usr/bin/nmstatectl` | Where `nmstatectl` is |
| `ocp_cluster_agent_iso_airgapped` | `true` | Refuse a pair without `imageDigestSources` and `additionalTrustBundle` |
| `ocp_cluster_agent_iso_verify_only` | `false` | Only run `agent create cluster-manifests` on a scratch copy |
| `ocp_cluster_agent_iso_publish_enabled` | `false` | Copy the ISO to the publish dir |
| `ocp_cluster_agent_iso_publish_dir` | `/var/www/html/pub/ocp-agent` | httpd dir for the ISO (0750) |
| `ocp_cluster_agent_iso_publish_group` | `apache` | Group httpd runs as; group of the dir and the ISO |
| `ocp_cluster_agent_iso_publish_mode` | `"0640"` | Mode of the published ISO |
| `ocp_cluster_agent_iso_publish_allowed_networks` | `[]` | CIDRs that may fetch the ISO (httpd `Require ip`); empty means any host |
| `ocp_cluster_agent_iso_publish_httpd_conf` | `/etc/httpd/conf.d/btb-ocp-agent-iso.conf` | The `Require ip` drop-in |
| `ocp_cluster_agent_iso_publish_httpd_reload` | `true` | Reload httpd when the drop-in changes |
| `ocp_cluster_agent_iso_force` | `ocp_cluster_install_force` or `false` | Rebuild anyway, also over a started or finished install |

Facts set: `ocp_cluster_agent_iso_iso_path`, `ocp_cluster_agent_iso_built`,
`ocp_cluster_agent_iso_published_path` (when publishing),
`ocp_cluster_agent_iso_verify_ok` (verify only).

## Optional-component matrix

| Piece | Default | Off means |
| --- | --- | --- |
| Build | on | `verify_only: true` checks the pair and builds nothing |
| `nmstatectl` check | on | Skipped; only safe without `networkConfig` |
| Air-gap preflight | on | `airgapped: false` for a connected install |
| Publish to httpd | off | ISO stays in the install dir; boot it by hand |
| Network limit on the published ISO | off (`[]`) | Any host that reaches httpd can fetch the ISO |

## Air-gap requirements

| Need | Where | Checked by the role |
| --- | --- | --- |
| `imageDigestSources` (or `imageContentSources`) for the mirror registry | `install-config.yaml` | Yes (preflight) |
| `additionalTrustBundle` with the mirror CA | `install-config.yaml` | Yes (preflight) |
| The release images mirrored to that registry | mirror registry | No; the nodes fail at pull time |
| This host trusts the mirror CA (`agent create image` reads the release from the mirror) | system CA trust | No. Step 02 updates the CA trust first; standalone, add the CA to `/etc/pki/ca-trust/source/anchors` and run `update-ca-trust` |

## Published ISO exposure

Read this before you turn publish on. The agent ISO's ignition is expected
to carry the pull secret from `install-config.yaml`, which here is the
mirror registry credentials, and the SSH public key. **Needs live-run
verification:** mount the first real ISO and confirm whether the pull
secret is in it. Until then, treat the ISO as a secret.

The BMC fetches the ISO over plain HTTP with no login, so a password
cannot protect it. The role limits it as far as that allows:

- The ISO is `0640` and its directory `0750`, group `apache`, so local
  users outside the httpd group cannot read it.
- Set `ocp_cluster_agent_iso_publish_allowed_networks` to the BMC network
  (for example `["192.0.2.0/24"]`). The role then writes an httpd
  `Require ip` drop-in for the publish dir and reloads httpd, so other
  networks get 403. With the default `[]` it writes no drop-in and prints
  a warning, and any host that reaches httpd can download the ISO and
  the credentials in it.
- Remove the ISO when the install is done: `include_role` with
  `tasks_from: unpublish` (the step 03 play does this after the eject).

Hard dependencies: the installer binary and the config pair. No other role
is required; `ocp_cluster_installer` and step 02 are just the usual way to
get them.

## Examples

Check the config pair before a maintenance window (also works with
`--check`):

```yaml
- hosts: edge
  roles:
    - role: ocp_cluster_agent_iso
      vars:
        ocp_cluster_agent_iso_verify_only: true
```

Build and publish for Redfish virtual media:

```yaml
- hosts: edge
  become: true
  roles:
    - role: ocp_cluster_agent_iso
      vars:
        ocp_cluster_agent_iso_publish_enabled: true
        # The BMC network; other hosts get 403 (README "Published ISO exposure").
        ocp_cluster_agent_iso_publish_allowed_networks: ["192.0.2.0/24"]
```

## Tags

`ocp_cluster_agent_iso`, `iso`.

## Troubleshooting

- **"is missing or not executable"**: stage the installer
  (`ocp_cluster_installer`) or point `ocp_cluster_agent_iso_installer_bin`
  at it.
- **"Render them first"**: neither the source dir nor `.btb-src/` has both
  files. Run step 02's render, or put the files in the source dir.
- **"lock you out of that cluster"**: the inputs changed after the nodes
  booted, the install started or it finished. The message names the
  marker. Use a new install dir for a new cluster, or force a reinstall.
- **"not ready for an air-gapped install"**: `install-config.yaml` has no
  `imageDigestSources` or no `additionalTrustBundle`. Render it again with
  step 02 (which fills both), or set `ocp_cluster_agent_iso_airgapped=false`
  for a connected install.
- **ISO rebuilt when you did not expect it**: an input or the installer
  changed. Compare `.btb-agent-iso.json` with `sha256sum` of the files in
  `.btb-src/`.
- **httpd returns 403 for the ISO**: SELinux type (`ls -Z` should show
  `httpd_sys_content_t`; run `restorecon -Rv` on the publish dir), the
  group (httpd must run as `ocp_cluster_agent_iso_publish_group`), or the
  BMC is outside `ocp_cluster_agent_iso_publish_allowed_networks`.
- **Publish is slow on every run**: the copy compares checksums, which
  reads the whole multi-GB ISO on each run. It copies only when it changed.

## Check mode

`--check` reports a build as a change and runs nothing. With
`verify_only: true` the scratch-copy check runs in `--check` too, because it
writes nothing outside a temp dir.
