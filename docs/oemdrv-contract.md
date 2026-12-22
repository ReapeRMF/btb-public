# OEMDRV handoff contract

Status: accepted. Home: `docs/oemdrv-contract.md`.
Updated 2026-12-01 (America/New_York) after GitHub PR #7 merged to
`the private source repository` main @
`f3a91460a28f1025f9ac7c06e82a80637f31e324`.

`payload/ks.cfg` path references and the line numbers in sections 3–6 were
recorded against blob `8574341987ba149b2b7867d9d57ed0aa060f9dfb` (2306
lines, main @ `03a1796`). PR #6 edited the EDGE-SECRET blocks, so a few
nearby line numbers may have shifted. The paths and behaviours are
unchanged. Reconfirm line numbers in any PR that edits ks.cfg.

Sections 2–8 describe the layout this tree stages. The profile name is
gone. The edge Ansible tree is flat: `ansible.cfg`, `hosts.yml`,
`group_vars/`, and `host_vars/` sit at `ansible/` beside `playbooks/`
and `roles/`. There is no `group_vars` under `playbooks/`. The
configurator RPM remains an optional fallback at `/var/ocp-config/`.
`grub.cfg` and `syslinux.cfg` stay byte-identical. There is no
encrypted drive, OpenSCAP, FIPS, or firewall change. That flat layout
is the oemdrv-2 path change. Appendix A stays the historical oemdrv-1
listing.

## 1. Parties

| Role | Owner | What it promises |
|---|---|---|
| Producer: the drive builder | `scripts/stage-drive-payload.sh` (repo-sourced overlay), called from `scripts/assemble-drive.sh` (full build) and `scripts/refresh-automation.sh` (iteration). Assemble still writes the DVD tree, `html/`, imageset tars, secrets, `.edge-secret.verify`, MariaDB staging, and the ESP boot files. | The OEMDRV volume holds every path in section 3, with the listed modes, labels and checksums. |
| Reader: the installer | `payload/ks.cfg` (`%pre`, `%post`); oemdrv-2 is the current kickstart | Reads only section 3 paths. Fails closed (exit 1) when a required path is missing. |
| Consumer: the edge host | `/root/configure.sh` (written by ks `%post`, 1484-2002), `edge-configure.service`, the edge play | Runs from `/var/lib/edge-ansible` after the copy. |

The builder may change how it builds. It may not change anything in sections 2
to 6 without a contract version bump and a green contract test.

**Contract version:** `oemdrv-2`. The required role-directory paths in
section 3 are the flat names. That is a required-path change, so it is
not an oemdrv-1 label. A change that adds an optional path is
`oemdrv-2.x`. A further change to a required path, label, protocol, or
ks-visible interface needs the next contract version. The oemdrv-2
ks.cfg edits are permitted provided the install still works under the
constraints above. The staged-drive diff for that PR is the record of
what changed.

## 2. Volume and boot layout

| Item | Value | Written by | Read by |
|---|---|---|---|
| Disk label type | GPT; partition 1 `ESP` (FAT32, label `ESP`, starts at sector 2048), partition 2 `OEMDRV` (ext4, label and partlabel `OEMDRV`) | `assemble-drive.sh` ~230-275 | `ks.cfg` 220-257 (finds installer disk by label `OEMDRV`/`OCP_INSTALL`/`ARTIFACTS`), `refresh-automation.sh` (matches ESP at sector 2048) |
| Boot menu | `inst.text fips=1 inst.stage2=hd:LABEL=OEMDRV inst.repo=hd:LABEL=OEMDRV:/` | `payload/grub.cfg` → `EFI/BOOT/grub.cfg` on ESP and OEMDRV; `payload/syslinux.cfg` → `isolinux/syslinux.cfg` on ESP and OEMDRV (still in assemble, not the stager) | firmware / syslinux |
| Kickstart | `/ks.cfg` at OEMDRV root, mode 0644; Anaconda loads it because of the label | `stage-drive-payload.sh` (full build only; `--refresh` does not replace ks.cfg) | Anaconda |
| `grub.cfg`, `syslinux.cfg` | byte-identical to main (CI blob compare) | assemble, including the OEMDRV copies, because those files are also written to the ESP | firmware / syslinux |

A directory stage from `stage-drive-payload.sh` does not include
`grub.cfg` or `syslinux.cfg`. Point `oemdrv-manifest.sh` at a dest that
does not have those ESP files when comparing overlay trees.

## 3. Tree the kickstart reads (`$src` = `/run/install/repo` = OEMDRV root)

"Req" means the kickstart exits non-zero or aborts first boot when the path is
missing or empty. Mode is the mode the producer sets.

| OEMDRV path | Req | Producer (script:line) | Reader (ks.cfg line) | Lands on host as |
|---|---|---|---|---|
| `ks.cfg` | yes | `stage-drive-payload.sh` (full build) | Anaconda | n/a |
| RHEL 9.8 tree (`images/install.img`, `repodata`, packages) | yes | assemble `rsync` of the cached DVD (verified by hash, `verify-cache-iso.sh`) | Anaconda `inst.repo` | installer source |
| `html/` (whole tree) | yes | stage `rsync -aHL` (assemble) | 1257-1283, `cp -a $src/html/.` | `/var/www/html/` |
| `html/pub/repos/{rhel-9-for-x86_64-baseos-rpms,rhel-9-for-x86_64-appstream-rpms,epel}/` each with `repodata/repomd.xml` and ≥1 `.rpm` | yes | btb role (`reposync`), `link-dvd-repos.sh`, `finish-dvd-repos.sh` | checked after copy, 1396-1411 | `/var/www/html/pub/repos/...` |
| `html/pub/images/quay/quay-rhel9.tar` | yes | btb role (`build_images`/`pull_image`) | 1319-1335 | `/var/lib/edge-images/quay/quay-rhel9.tar`, then **deleted from web root** |
| `html/pub/images/postgresql/postgresql.tar`, `…/valkey/valkey.tar` | yes | same | same | `/var/lib/edge-images/{postgresql,valkey}/…` |
| `html/pub/images/services/{bind,dhcp,tftp}-latest.tar` | yes | `build/services/*`, btb `build_images` | same | `/var/lib/edge-images/services/…` |
| `html/pub/images/ui/airgap-deploy-bundle.sh` (0755), `…/ocp-metal-ui-engine-bundle.tar` | yes | btb role; refresh re-installs the script (stays in refresh, not the stager) | 1417-1427 | `/var/lib/ocp-metal-ui/` |
| `html/pub/images/hw-interrogator/{run-hw-interrogator.sh,publish-hw-interrogator-iso.sh}` (0755), `hw-interrogator-image.tar` | yes | btb role; refresh re-installs the two scripts from `collections/edge_host/roles/hw_collector/files/` (stays in refresh) | 1428-1444 | `/var/lib/hw-interrogator/` |
| `html/pub/ansible/collections/*.tar.gz` incl. `ansible-mysql-4.2.1.tar.gz`, `ansible-posix-1.5.4.tar.gz` | yes (mysql 4.2.1; posix for Semaphore bundle; ≥1 tarball) | btb `collections.yml` | 1922-1945, 2200-2201 | `ansible-galaxy collection install --offline -p /var/lib/edge-ansible/collections` |
| `html/pub/rpms/mariadb/` | not read by ks | assemble (`stage-mariadb.py`) | edge play | web root |
| `imageset/4.20.36/mirror_000001.tar` | yes | btb role (`imageset.yml`) | 1289-1314 | `/var/ocp/4.20.36/mirror_000001.tar` |
| `imageset/4.20.36/ocp-isc.yaml` | no (play input) | `stage-drive-payload.sh` from `collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml` | edge play | with the imageset |
| `ocp-rpms/` and `ocp-configurator*.rpm` | RPM optional | `stage-drive-payload.sh` copies `reference/old-edge/ocp-rpms/` when present (gitignored, workstation only); absent = skip, not fail | `%post` calls `relocate-ocp-config.sh`; a missing configurator RPM skips extract | `/var/apps/ocp-rpms/`; a present RPM is extracted, then every child of the unpacked tree is moved to `/var/ocp-config/`, including `infra`, `imageset`, and `cluster-install` |
| `relocate-ocp-config.sh` (0755) | yes when the RPM path is taken | `stage-drive-payload.sh` | `%post` | runs on the media, then the sysimage |
| `ansible/roles/`, `ansible/playbooks/`, `ansible/ansible.cfg`, `ansible/hosts.yml`, `ansible/group_vars/`, `ansible/host_vars/` | yes | `stage-drive-payload.sh` (copies those paths to `$dest/ansible/`; `--refresh` uses `rsync --delete` with the pyc excludes for the directories, and `install -m 0644` for `ansible.cfg` and `hosts.yml`) | the edge copy in `%post` | `/var/lib/edge-ansible/` (same names at that root; no `group_vars` under `playbooks/`) |
| `ansible/group_vars/all/site.yml` (regular file) | yes (apply-site rewrites network and hostname here) | repo tree; `stage-version-pins.sh` checks it is a regular file | first boot via `apply-site.sh` (`GROUP_VARS`) | `/var/lib/edge-ansible/group_vars/all/site.yml` |
| `ansible/group_vars/all/versions.yml` (regular file, never a symlink) | yes (download pins) | `stage-version-pins.sh`, called from the stager with the ansible root as dest, copies `pins/versions.yml` | the edge play, and the Semaphore bundle via `-e @file` | `/var/lib/edge-ansible/group_vars/all/versions.yml` |
| `ansible/roles/ocp_infra_mariadb`, `ansible/roles/ocp_infra_semaphore`, `ansible/roles/extra_roles/mariadb`, `ansible/playbooks/semaphore-mariadb.yaml`, `ansible/roles/ocp_imageset_quay`, `ansible/roles/ocp_infra_edge_mirror_registry/files/semaphore-backup-edge.json` | yes (oemdrv-2) | repo tree | semaphore bundle copy and the backup install | `/var/lib/semaphore-mariadb/…`, `/var/lib/edge-ansible/roles/…` |
| `ansible/group_vars/all/edge_vars.yaml` | yes (baked edge vars) | rides with the `ansible/group_vars` copy from `collections/edge_host/group_vars/all/edge_vars.yaml`; the stager then sets mode 0600 | `%post` requires it on the media unless a usable `/var/ocp-config` fallback was extracted | `/var/lib/edge-ansible/group_vars/all/edge_vars.yaml` (0600 on the media) |
| `secrets/vault_semaphore.yml` (0600, vault-encrypted) | no (kickstart copies it when present; assemble exits if `secrets/semaphore-os-user.hash` is missing while `semaphore_enabled` is true, and the Semaphore role fails closed without the hash. `semaphore_enabled: false` in `components.yml` skips the hash and prints a one-line note.) | assemble, not the stager. `secrets/semaphore-os-user.hash` is encrypted with `edge_secret.py vault-encrypt` and the edge password | `%post` copies it after the Ansible copy, 1365-1371 | `/var/lib/edge-ansible/group_vars/all/vault_semaphore.yml` and the Semaphore bundle `group_vars/all/vault_semaphore.yml`. Decrypted by `--vault-id edge@/usr/local/sbin/site-vault-id` |
| `site.env` (0644) | no (optional: built-in network defaults when absent, 136-153) | `stage-drive-payload.sh` via `site-env-path.sh` (real `payload/site.env`, else `site-example/site.env` with a warning) | `apply-site.sh --print` in `%pre` 145-146; `%pre` writes `/tmp/site.env` (879-890); copied 1234-1241 | `/etc/genesis/site.env` |
| `apply-site.sh` (0755) | effectively yes (`%pre` falls back to defaults, 153; configure.sh exits 1 if it is missing, 1755-1758) | `stage-drive-payload.sh` from `payload/apply-site.sh` | 145, 1248-1251 | `/etc/genesis/apply-site.sh` |
| `edge_secret.py` (0755), `site-vault-id.sh` (0755) | yes | `stage-drive-payload.sh` | `%pre` password prompt 968-1009; `%post` 1227-1232 | `/usr/local/sbin/edge_secret.py`, `/usr/local/sbin/site-vault-id` |
| `.edge-secret.verify` (0644) | yes | assemble (not the stager; written from the vault stage) | `%pre` password prompt 968-1009 | used during install only |
| `secrets/pull-secret.json` (0600, **vault-encrypted**), `secrets/quay-ssl.key` (0600, vault-encrypted, optional with a warning) | pull secret: yes | assemble (not the stager) | 1216-1222 | `/root/.pull-secret.vault`, `/root/.quay-ssl.key.vault`; decrypted at first boot to `/etc/ocp-metal-ui/pull-secret.json` (0600) and `…/imageset/quay-ssl.key` |
| `README.md`, `RUN-UI-AND-COLLECTOR.md` | no | `stage-drive-payload.sh` | `RUN-UI-AND-COLLECTOR.md` copied to `/root/` (1412-1414) | docs |

Rules: no path outside this table is read by the kickstart. A new path the
builder adds is optional until the kickstart reads it.

## 4. `site.env` interface (keys unchanged)

Keys, one per line, `KEY=value`, no spaces around `=`; unknown keys make
`apply-site.sh` exit 1:
`NET_ADDRESS` (3 octets), `HOST_OCTET`, `GATEWAY_OCTET`, `DNS_OCTET`,
`DNS2_OCTET` (optional, defaults to gateway), `VLAN_ID` (empty = untagged),
`NETMASK`, `HOSTNAME`, `DOMAIN`.

`apply-site.sh` interface the kickstart depends on:

| Call | Where | Contract |
|---|---|---|
| `apply-site.sh --print` | `%pre`, configure.sh, Semaphore bundle | Writes shell assignments to stdout (`NET_ADDRESS` through `DOMAIN`, `HOST_IP`, `GATEWAY_IP`, `DNS_IP`, `NET_REVERSE`), messages to stderr, changes no file, exit 0 or 1. The ks `eval`s it. |
| `GROUP_VARS=<file> apply-site.sh` | configure.sh, Semaphore bundle | Exit 0 when it wrote `network:` and hostname / domain fields into `$GROUP_VARS`. Exit 1 if that file is missing or not writable. When `/var/ocp-config/infra/` exists, the same run patches that fallback. The RPM files are not required. |
| Search order | `SITE_FILE`, `/etc/genesis/site.env`, `<script dir>/site.env`; NIC from `HOST_NIC` or `/etc/genesis/host-nic` | |

The operator can override the network at install time (`%pre` prompts, 60 s
timeout, defaults from `site.env`). The accepted answers are written to
`/tmp/site.env` and copied to `/etc/genesis/site.env`. **A baked inventory can
therefore only carry defaults for these fields.** Install-time answers still
win; first-boot patching stays. There is no profile variable in
`site.env`. The key list in this section is what this tree accepts.

## 5. Shared-password protocol (never a secret on media)

- Media holds only: `edge_secret.py`, `site-vault-id.sh`, `.edge-secret.verify`
  (a sha512-crypt verifier, mode 0644) and vault-encrypted `secrets/*`.
- `%pre` prompts twice, checks with `edge_secret.py confirm --hash-file`, writes
  `/tmp/.edge-secret` (0600). `%post` installs it to `/root/.edge-secret` (0600).
  configure.sh shreds it, and `/root/.pull-secret.vault`, only after the play
  succeeds. A failed run keeps it so the next boot retries.
- The edge play and the Semaphore bundle read the password through
  `--vault-id edge@/usr/local/sbin/site-vault-id`. The builder uses
  `site-vault-id.sh` from the repo with `SITE_VAULT_CACHE`.
- Fixed, 12+ characters, 72-byte cap. No vault password file on media (CI:
  `scripts/check-no-legacy-vault.sh`).
- Changes to this block are limited to the `# EDGE-SECRET-BEGIN/END` blocks
  in ks.cfg (CI-enforced through the normalized hash).

## 6. First-boot launch contract (host side)

| Item | Value | ks line |
|---|---|---|
| Edge play | `/var/lib/edge-ansible/playbooks/edge-mirror-registry.yaml`, hosts group `edge_mirror_registry` | 1592, 1951-1954 |
| Inventory | Baked `hosts.yml`. It does not set `ansible_connection`. First boot passes `-c local`. Semaphore templates use the same file with the `ansible-local` ssh key. configure.sh does not write an INI `hosts`. | 1952 |
| Command | `ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg ansible-playbook -c local -i /var/lib/edge-ansible/hosts.yml <play> --vault-id edge@/usr/local/sbin/site-vault-id` | 1946-1954 |
| Env | `ANSIBLE_CONFIG` points at the edge `ansible.cfg`, which sets `roles_path = roles` and `collections_path = collections`. The launch also exports `ANSIBLE_COLLECTIONS_PATH` and `ANSIBLE_REMOTE_TEMP`. `ANSIBLE_FORCE_COLOR=1` stays. | 1946-1949 |
| Vars the play needs | `config_root_path` (generic `/var/ocp-config` staging root) and `network.*` from baked `group_vars/all/site.yml`, edge vars from `group_vars/all/edge_vars.yaml`, the five checksum pins from `all/versions.yml`. `global_vars_file` is loaded only when `/var/ocp-config/infra/global_vars.yaml` exists. | 1751 |
| Collections | every `*.tar.gz` under `/var/www/html/pub/ansible/collections` except `ansible-mysql-5.2.0`, plus `ansible-mysql-4.2.1`, installed offline | 1922-1945 |
| Semaphore bundle | `/usr/local/sbin/install-semaphore-mariadb.sh`: own `roles/`, `group_vars/all.yaml`, `hosts`, `install.yaml` under `/var/lib/semaphore-mariadb`. That tree is not the flat edge layout. `edge_vars_file` is `/var/lib/edge-ansible/group_vars/all/edge_vars.yaml`, or the generic fallback when the baked file is absent. `global_vars_file` is the generic fallback when that file exists, otherwise the bundle's `group_vars/all.yaml`. The play also receives `-e @/var/lib/edge-ansible/group_vars/all/versions.yml`. A missing versions file is an error. When `components.yml` is present it is passed the same way. `semaphore_enabled: false` logs that Semaphore is disabled, installs nothing, writes the done marker, and exits 0. | 2265 |
| UI | `ocp-metal-ui.service`, `ANSIBLE_HOST_DIR=/var/lib/ocp-metal-ui/ansible-workspace`; UI refuses output under `/var/ocp-config`, `/opt/ocp`, `/etc/ansible` | 1815, 2060 |

`semaphore_enabled`, `hw_collector_enabled`, and `ocp_metal_ui_enabled`
default to `true`. `false` skips the Ansible plays and roles. The
Semaphore bundle script also installs nothing when `semaphore_enabled`
is false. The kickstart `%post` in this section still installs and
enables the UI, hw-interrogator, and Semaphore bundle units. Building a drive with
either image flag false makes `%post` exit 1 until a follow-up makes
`%post` and the stager flag-aware. `seed_airgap_bundle.yml` still
writes `manifest.yml` with those archive names. The flag matrix is in
`collections/edge_host/README.md`.

## 7. Content and tag contract

- Image names, tags and tar names: [`SERVICES.md`](../SERVICES.md) section C3 (BIND, DHCP,
  TFTP, quay, postgresql, valkey, hw-interrogator, UI). Tar names in section 3
  are fixed; the tag inside the tar is read by the edge play from
  `edge_vars.yaml: container_images` and `container_registry`.
- Imageset: `imageset/<version>/mirror_000001.tar` plus `ocp-isc.yaml`. The
  default OpenShift release and its checksums live in `pins/versions.yml`.
  Assemble still stages `imageset/4.20.36/`. A site inventory
  `group_vars/all` may override the version; the drive builder asserts
  that `openshift_pin_checksums` in `pins/versions.yml` already has an
  entry for that version. The media path the play reads stays
  `ansible/group_vars/all/versions.yml`.
- Collection tarballs: names and versions pinned in `html/pub/ansible/collections`.

## 8. How to prove a staged-drive diff

GitHub PR #7 landed `scripts/stage-drive-payload.sh` and
`scripts/oemdrv-manifest.sh`. Those tools are the per-PR proof for every
later change to the staged drive.

`oemdrv-manifest.sh <dir>` prints one line per path, `mode type size sha256 path`
(and symlink targets). Bulk trees (`html/`, `images/`, `repodata/`,
`ocp-rpms/`, `imageset/*/mirror_*.tar`, and `*.rpm` at the dest root) are
listed with mode, type and size, and their sha256 is `-`. Everything the
stager copies from the repo is hashed. Directory modes follow the creating
process's umask, and uid/gid are omitted, so compare trees built the same
way.

`grub.cfg` and `syslinux.cfg` stay in `assemble-drive.sh`, including the
OEMDRV copies, because those files are also written to the ESP. A
directory stage from `stage-drive-payload.sh` does not include them.
Point `oemdrv-manifest.sh` at a dest that does not have the ESP files
when comparing overlay trees. The stager also refuses a dest that is the
repository, inside it, or a directory that contains it.

How to show the diff for a PR, from a checkout of the PR branch with
`origin/main` available. Stage each tree with that tree's own stager:

```
git worktree add --detach /tmp/btb-main origin/main
/tmp/btb-main/scripts/stage-drive-payload.sh /tmp/btb-main /tmp/oemdrv-main
scripts/stage-drive-payload.sh "$(git rev-parse --show-toplevel)" /tmp/oemdrv-pr
scripts/oemdrv-manifest.sh --diff /tmp/oemdrv-main /tmp/oemdrv-pr
git worktree remove /tmp/btb-main
```

`--diff` exits 0 when the manifests match and 1 when they differ, and
prints a unified diff. An empty diff means the overlay is still identical
to main. A later PR that changes the staged drive must show this diff in
the PR body, and the diff must contain only the path, mode, or hash
changes that PR lists.

The contract test (`scripts/tests/test_oemdrv_contract.py`) parses
`payload/ks.cfg` for every `/run/install/repo/`, `$src/`, `"$src"/`, and
`${src}/` reference and asserts each path is either in a tree staged by
`stage-drive-payload.sh` or on the allowlist. The equivalence test
(`scripts/tests/test_oemdrv_equivalence.py`) diffs the stager against a
replay of the overlay commands. The replay keeps the commands from
`e601cb1` (main before PR #7) and adds the flat-layout copies. The
diff against that replay is empty. The `--diff` against `origin/main`
remains the per-PR proof and is not empty after the layout move.

CI also keeps the grub/syslinux blob check (byte-identical to main) and
the ks.cfg identity check. The normalized hash is updated only in a PR
that deliberately edits ks.cfg outside the EDGE-SECRET blocks, and that
PR must still show a staged-drive diff of only its expected changes.

## 9. Flat layout

Sections 2–8 are the flat layout. `/var/lib/edge-ansible/` holds
`ansible.cfg`, `hosts.yml`, `group_vars/all/`, `host_vars/`,
`playbooks/`, `roles/`, and `collections/`. `group_vars/all/site.yml`
is the file `apply-site.sh` rewrites. `config_root_path` in that file
is the generic staging root `/var/ocp-config`. It is not an inventory
path and not a profile path. Plays that still need imageset or
cluster-install files keep that root. The RPM fallback stays until
PR9. The Semaphore install tree under `/var/lib/semaphore-mariadb/`
is separate and is not flattened. Its backup JSON points the OCP
repository at `/var/lib/edge-ansible`, the inventory at `hosts.yml`,
and template playbooks at `playbooks/<name>.yaml`.

Unchanged: GPT labels (`ESP`, `OEMDRV`); boot menu and the
byte-identical `grub.cfg` / `syslinux.cfg`; the shared-password protocol
and the rule that no vault password is on the media; image and imageset
paths and names in section 3; the `html/`, `imageset/`, collection
tarball and edge-image contracts; install-time `%pre` prompts still win
over baked defaults. No profile directory and no profile variable.

## Appendix A. Historical profile references

An earlier private revision carried a site-specific configurator profile name in
several files. That profile directory and its variable were removed. The historical
listing that named the profile is kept only in the private repository.
