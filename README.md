# Build the Builder

## New to Git or Linux? Start here

You do not need to know Git, and you do not need to be a Linux expert, to get this project. Follow these steps in order. For a full walkthrough of the whole air-gapped pipeline, read the beginner [Field Handbook](https://github.com/ReapeRMF/ocp-airgap/blob/main/docs/FIELD_HANDBOOK.md) in `ocp-airgap`.

**This repository contains zero binaries and zero site secrets.** It holds Ansible code, scripts, docs, and a fake example site only. You bring your own Red Hat media, pull secret, and site values.

**New here? Both boot paths work.** If your servers have working iLO/iDRAC BMCs, the OpenShift install boots them through Redfish virtual media. If the iLO/iDRAC is missing, locked, or broken, leave the BMC fields blank and boot the nodes yourself through PXE/iPXE or a USB stick written from `agent.x86_64.iso`. Both paths are described in [docs/ocp-install.md](docs/ocp-install.md).

### Step 1: Download the files

**Without Git (easiest):**
1. On this GitHub page, click the green **Code** button near the top right of the file list.
2. Click **Download ZIP**.
3. Unzip the file. On Linux, open a terminal in the folder where the ZIP was saved and run:
   ```sh
   unzip btb-public-main.zip && cd btb-public-main
   ```
   On Windows or macOS, double-click the ZIP to unzip it, then open a terminal in the new `btb-public-main` folder.

**With Git (optional):**
```sh
git clone https://github.com/ReapeRMF/btb-public.git
cd btb-public
```

### Step 2: Make your own site directory

The repository ships a fake example site in [`site-example/`](site-example/README.md) (TEST-NET-1 `192.0.2.0/24`, `example.internal`, VLAN 1, fake `52:54:00` MAC addresses). Copy it somewhere outside this checkout and fill in your own values:

```sh
cp -a site-example ~/my-site
```

Then edit `~/my-site/site.env` and `~/my-site/inventory/` with your network, domain, and host names. Put credentials in `~/my-site/vault/edge-secrets.yml` (copy it from `edge-secrets.yml.example`, replace every `REPLACE_WITH_...` placeholder) and encrypt that file with your own strong vault password:

```sh
mv ~/my-site/vault/edge-secrets.yml.example ~/my-site/vault/edge-secrets.yml
ansible-vault encrypt ~/my-site/vault/edge-secrets.yml
```

Never commit a vault password, a decrypted secret, or a plaintext pull secret.

### Step 3: Supply your own Red Hat media and pull secret

This repository ships no ISO, RPM, container image, boot blob, or pull secret. Download the RHEL DVD ISO and the OpenShift client, installer, and RHCOS images from your own Red Hat subscription, and download your pull secret from the Red Hat console. Put the pull secret and the other local secret files where [`secrets/README.md`](secrets/README.md) describes, inside your site directory (`~/my-site/secrets/`).

### Step 4: Point the build at your site and run it

```sh
export BTB_SITE_DIR=~/my-site
./btb -i "$BTB_SITE_DIR/inventory/hosts.yml" site.yml
```

Without `BTB_SITE_DIR`, the tools use `site-example/` and print a loud warning that the example site is not a real site. Read [Site directory](#site-directory) and [Run the CI checks locally](#run-the-ci-checks-locally) next. Building a drive writes to a real USB disk, so read the drive steps before you run them.

---

## How these repos fit together

| Repository | What it does |
| --- | --- |
| [ReapeRMF/btb-public](https://github.com/ReapeRMF/btb-public) | **This repo:** public, sanitized bastion/builder Ansible automation (site-overlay architecture) |
| [ReapeRMF/ocp-airgap](https://github.com/ReapeRMF/ocp-airgap) | PXE discovery, hardware collector, preflight/status (`reapermf.ocp_discovery` collection) and beginner [Field Handbook](https://github.com/ReapeRMF/ocp-airgap/blob/main/docs/FIELD_HANDBOOK.md) |
| [ReapeRMF/ocp-metal-ui](https://github.com/ReapeRMF/ocp-metal-ui) | Web UI and PostgreSQL single source of truth for discovered hardware and install jobs |
| [ReapeRMF/ocp-bastion-bootc](https://github.com/ReapeRMF/ocp-bastion-bootc) | Image Mode (`bootc`) + Podman Quadlets air-gapped bastion prototype |
| [ReapeRMF/ocp-virtual-metal-lab](https://github.com/ReapeRMF/ocp-virtual-metal-lab) | Virtual Bare-Metal Lab-in-a-Box (QEMU/KVM + `sushy-tools` Redfish + isolated PXE bridge) |

---

This repository is the automation that builds a Lexar-equivalent RHEL 9.8 FIPS install drive. A later run, on a laptop with internet and a blank USB hard disk, downloads the published files, builds the container images, and writes the disk.

The handoff between the drive builder and the edge host is recorded in [GLOSSARY.md](GLOSSARY.md), [ADR 0001](docs/adr/0001-split-builder-and-edge-collections-inventory-driven-sites.md), and the [OEMDRV contract](docs/oemdrv-contract.md).

The drive build is the Ansible role `collections/drive_builder/roles/btb`. `./btb` runs a playbook from `collections/drive_builder/playbooks/`, and that playbook applies the role. `collections/edge_host` is a separate tree. Assemble copies it to `ansible/` on the drive, and the kickstart copies it onto the host. Partitioning and the bootloader stay in `scripts/assemble-drive.sh`, which the role calls. Edge role directories are flat names. The old nested names and the rewrite command are in [docs/upgrading.md](docs/upgrading.md).

Semaphore, the hw-interrogator collector, and the airgap metal UI are optional Ansible components. `semaphore_enabled` defaults to `false` (opt-in rollback during transition); `hw_collector_enabled` and `ocp_metal_ui_enabled` default to `true`. `false` skips only the Ansible plays and roles. Kickstart `%post` still installs and enables those units, so a drive built without the archives fails until a follow-up changes the kickstart and the stager. The matrix is in [collections/edge_host/README.md](collections/edge_host/README.md).

`site.yml` does not download those files and does not build images. It checks that the URLs in the catalog answer.

## What a later run produces

The finished disk is GPT. Partition 1 is a 1 GiB FAT32 volume named `ESP`. Partition 2 is ext4 named `OEMDRV` and fills the rest of the disk. Anaconda loads `ks.cfg` from the `OEMDRV` label.

`OEMDRV` holds the RHEL 9.8 installer tree, the kickstart, the yum repositories, the OpenShift clients and RHCOS images, the Quay and database image archives, the 4.20.36 oc-mirror imageset, the extracted Ansible tree, the baked edge vars, and the custom RPMs.

The container archives are build outputs, not files stored in git:

| Image | Tag | Drive path |
| --- | --- | --- |
| Airgap UI | `localhost/ocp-metal-ui-engine:latest` | `html/pub/images/ui/ocp-metal-ui-engine-bundle.tar` |
| hw-interrogator | `local/hw-interrogator:latest` | `html/pub/images/hw-interrogator/hw-interrogator-image.tar` |
| IPA builder | `local/ipa-builder:latest` | `html/pub/images/hw-discovery/ipa-builder-image.tar` |
| BIND, DHCP, TFTP | `localhost/bind:latest`, `localhost/dhcp:latest`, `localhost/tftp:latest` | `html/pub/images/services/` |

Quay, Clair, PostgreSQL, Valkey, Redis, and the Iron Bank images are pulled from the registries in `pins/catalog.yml` and saved to the same paths the reference drive uses.

## What is checked

Fetch verifies these, and refuses the download when a check fails:

- OpenShift client archives and the RHCOS live ISO. `get_url` uses the SHA256 from the upstream `sha256sum.txt`. That file is a signed message, `sha256sum.txt.gpg`, checked with the vendored Red Hat release key 2 (`collections/drive_builder/roles/btb/files/keys/redhat-release-2.asc`) before the hash is trusted.
- The Semaphore community RPM. GitHub does not publish `sha256sum.txt` for it. `versions.py` reads the release asset `digest` and `get_url` checks that SHA256.
- Yum sync. `reposync` runs with `--gpgcheck`. EPEL uses the vendored EPEL 9 key and the CDN uses the vendored Red Hat release key 2. Both are checked by primary-key fingerprint before they are imported. The host file `/etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release` is not imported, and neither is the host rpm database. `dnf reposync --gpgcheck` checks packages against the rpm database under `--installroot` and never imports a repo's `gpgkey=` file, so fetch builds a private keyring per repository at `cache/reposync-keyring/<repo id>` that holds only that repository's pinned key and passes it as `--installroot`. This needs no root. Before any download, `scripts/reposync-keyring.sh` fails with a plain "Reposync key preflight failed" message when the key is missing, is not the pinned key, or does not end up as the only key in that keyring. A finished sync writes `.btb-reposync-ok` with `packages=N`. Fetch skips a repository when that file is already present and its count still matches. A failed or interrupted sync keeps the packages it downloaded. The next fetch drops only the stale marker, removes only the staged RPMs that fail `rpmkeys --checksig` against the pinned key (each one listed in the output and in `cache/reposync-removed/<repo id>.log`), and runs `reposync --delete`, which skips packages already present and verified, downloads the rest, and prunes packages the repository no longer publishes. The marker is written only after reposync succeeds and the staged count equals the published count. By default fetch syncs a trimmed set, not the whole repository: only the packages listed in `pins/packages.yml` (plus `btb_packages_extra`) and their full dependency closure, newest version only unless `btb_package_floors` sets an oldest version. Set `btb_reposync_mode: full` to mirror whole repositories. After the sync, a dry-run install of every listed package against only the staged repositories must succeed, or fetch fails. See `docs/reposync.md`. Assemble runs `scripts/check-staged-repos.sh`, which refuses a missing count, a zero count, or a count that no longer matches the staged RPMs, and accepts `rpmkeys --checksig` only when the status is `digests signatures OK`.
- Payload downloads of the OpenShift client, oc-mirror, the installer, the RHCOS live ISO, and the Semaphore RPM. Those `get_url` tasks set `checksum: sha256:<digest>`. The digest comes from `pins/versions.yml` (`openshift_client_sha256`, `oc_mirror_sha256`, `openshift_install_sha256`, `rhcos_live_iso_sha256`, `semaphore_rpm_sha256`) unless the role is given `_ocp_cluster_clients_oc_sha256`, `_ocp_cluster_clients_oc_mirror_sha256`, `_ocp_cluster_installer_sha256`, `_ocp_cluster_installer_rhcos_sha256`, or `_ocp_infra_semaphore_rpm_sha256`. The old `_ocp_clients_oc_*` and `_ocp_installer_*` names still work until they are removed (see `docs/upgrading.md`). A missing or non-sha256 value fails the task before the download. That file is the only copy of the hashes. `collections/edge_host/group_vars/all/versions.yml` is a symlink to it, so a playbook run from this checkout loads the pins. Assemble and refresh replace that symlink on the drive with a regular file of the same bytes (`scripts/stage-version-pins.sh`), because the relative symlink would dangle under `/var/lib/edge-ansible`. The kickstart points `apply-site.sh` at `/var/lib/edge-ansible/group_vars/all/site.yml`. That file lives in `group_vars/all/` with the five pins. Builder fetch does not read those keys. It uses the signed checksum file and the GitHub asset digest above. The Semaphore RPM install sets `disable_gpg_check: true` only after that sha256 check. The community RPM is not signed by the vendored Red Hat or EPEL keys. The iPXE BIOS binary uses `ipxe_pxe_sha256`. `ipxe_efi_build`, set in the edge host or group inventory (`host_vars` or `group_vars`, default `snponly`), chooses which payload member is copied to `ipxe.efi` and checks `ipxe_efi_snponly_sha256` or `ipxe_efi_full_sha256`. `snponly` is the firmware SNP driver. `full` is opt-in where SNP misbehaves and uses iPXE's own NIC drivers. Switching the driver has caused boot failures. The seed does not choose the member. `deploy_airgap_bastion.yml` copies the staged names into the TFTP root and the HTTP directory and checks the same digests again.
- Registry images. `podman pull` uses `repository@sha256:<digest>` from `manifest/image-digests.txt`. A reference with no recorded digest is not pulled. The link test (`./btb -i site-example/inventory/hosts.yml site.yml`) writes that file from `skopeo inspect`. Review it before fetch. `skopeo inspect` reads the manifest and does not pull layers. A saved archive is reused only when its `.digest` stamp matches the recorded digest and the archive's sha256. When it does not, the old archive and its stamp stay in place while the image is pulled again: `podman save` writes `<archive>.partial`, which is renamed over the old archive only after the save finishes, and then the stamp is rewritten. A failed pull (for example a rejected registry.redhat.io login) keeps the old archive. Until the rename, the old archive and the `<archive>.partial` file coexist, so a refresh needs that image's size in extra free space. Assemble leaves `*.partial` off the drive (`--exclude '*.partial'`), so an unfinished save from an interrupted fetch is not copied to OEMDRV. A short archive, which fails the read-through check, is still removed before the pull.
- The RHEL Binary DVD. `assemble-drive.sh` hashes it once into `cache/rhel-dvd.verified.iso` (mode 0444) and checks that hash against `secrets/rhel-dvd.sha256` before it erases the target disk. A later assemble can skip reading the source when its path, size, and mtime still match, but it hashes the cached ISO again before the erase. Immediately before the copy it attaches that ISO read-only with `losetup -r`, hashes the loop device, and mounts that same device. That hash is the Customer Portal checksum. Red Hat does not publish an anonymous DVD URL, so the hash is not fetched.

The link test also saves the signed OpenShift and RHCOS checksum files under `manifest/upstream/` and checks the signature there. It does not download the DVD or the client bodies.

A rebuilt container tar will not have the same SHA256 as the tar on the reference Lexar. A whole-disk hash of a newly formatted disk will not match the reference disk.

## Run the link test

```bash
./btb -i site-example/inventory/hosts.yml site.yml
```

## Run the CI checks locally

The workflow is `.github/workflows/ci.yml`. From a checkout of this branch, with `origin/main` available:

```bash
python -m pip install \
  'ansible-core==2.16.14' \
  'ansible-lint==24.10.0' \
  'yamllint==1.35.1' \
  'pytest==8.3.3' \
  'PyYAML==6.0.2'
ansible-galaxy collection install -r collections/edge_host/requirements.yml
yamllint .
# collections/drive_builder/roles is the builder role. collections/edge_host/roles resolves bare
# names such as ocp_infra_dns and ocp_operator_osus. FQCN btb.edge_host.<role> is a later change.
# syntax_stubs is first so modules CI does not install still resolve.
ANSIBLE_ROLES_PATH='collections/drive_builder/roles:collections/edge_host/roles' \
ANSIBLE_COLLECTIONS_PATH="${PWD}/collections/syntax_stubs:${HOME}/.ansible/collections:/usr/share/ansible/collections" \
  ansible-lint --profile production
ansible-playbook --syntax-check -i site-example/inventory/hosts.yml -e btb_root="$PWD" site.yml
for play in collections/drive_builder/playbooks/*.yml; do
  ansible-playbook --syntax-check -i site-example/inventory/hosts.yml -e btb_root="$PWD" "$play"
done
pytest collections/edge_host/playbooks/tests scripts/tests
mapfile -t shell_files < <(git ls-files '*.sh' 'btb')
shellcheck -x "${shell_files[@]}"
mapfile -t containers < <(git ls-files '*Containerfile' '*Dockerfile')
hadolint "${containers[@]}"
scripts/check-boot-blobs.sh origin/main
gitleaks detect --source . --no-git --no-banner --redact
```

`yamllint` uses `.yamllint` (120-character lines, `document-start` disabled). `ansible-lint` uses `.ansible-lint` at the production profile and the `ANSIBLE_ROLES_PATH` above. That path does not change `ansible.cfg`, which stays `collections/drive_builder/roles` for `./btb`. `.ansible-lint-ignore` is one existing `path rule` per line. One playbook stays in `exclude_paths` because it names a role that is not in the tree (`ocp_infra_automation_hub`). Phase 4 removes that play. `scripts/check-boot-blobs.sh` compares every `grub.cfg` and `syslinux.cfg` git blob with `origin/main`. `payload/ks.cfg` is checked as a normalized hash: the blocks between `# EDGE-SECRET-BEGIN` and `# EDGE-SECRET-END` are the password handling and are removed before the hash, and that hash must match `payload/ks.cfg.normalized.sha256`. `scripts/check-secret-no-log.py` fails when a task that touches the shared password, the pull secret, or a robot token has no `no_log: true`. `hadolint` is 2.14.0. `shellcheck` follows sourced files (`-x`). `gitleaks` scans the worktree only. It does not rewrite history. The Quay basic-auth values in this repository are `REPLACE_WITH_...` placeholders. `.gitleaks.toml` allowlists only the public Red Hat release key fingerprint.

### Run the tests in parallel

The slow test files start `ansible-playbook` many times. Install `pytest-xdist==3.6.1` (it is listed in `scripts/tests/requirements.txt`) and add `-n auto` to run them across all cores. The suite is xdist-safe because the root `conftest.py` gives each worker its own Ansible temp directory (details below). `test_role_prefix_aliases.py` also runs its 84 role-by-host-order alias cases in two `ansible-playbook` starts and its 30 shipped-play cases in two more, one play per case on its own hosts, so host facts and vars cannot leak between cases. Without xdist the same tests run one at a time and pass. Under `-n` the root `conftest.py` gives each worker its own Ansible local and remote temp directory, because `ansible.cfg` points both at the shared `/tmp/btb-ansible` and Ansible deletes files there on exit. A serial run keeps the `ansible.cfg` value.

```bash
python -m pip install 'pytest-xdist==3.6.1'
pytest scripts/tests -n auto
```

### Optional site roles

This public repository does not ship the optional extra hardening roles. The flag `custom_site_role_enabled` defaults to `false`. A site that has its own extra roles puts them in `$BTB_SITE_DIR/roles/extra_roles/` and sets `custom_site_role_enabled: true`. With the flag false, the edge plays never load those roles.

## Site directory

The fake example site lives in `site-example/`: `site-example/site.env` and `site-example/inventory/`. Set `BTB_SITE_DIR` to your own site directory (it holds `site.env`, `inventory/`, `secrets/`, and optionally `edge/` and `roles/`) to build a real site without putting site files in the checkout. `BTB_SITE_DIR` may be absolute or relative to the current directory, and may contain spaces. See `scripts/site-dir.sh` for the order: `BTB_SITE_DIR`, then legacy in-repo site files (`payload/site.env`, `secrets/`, `inventory/`), then `site-example/` with a loud warning.

The old example paths `inventory/example` and `payload/site.env.example` are kept as compatibility symlinks into `site-example/`. Older commands such as `-i inventory/example/hosts.yml` still work and still print the fake-example warning. They will be removed once CI points at `site-example/`.

## Decisions

The automatic install runs on the host. The kickstart package transaction installs `ansible-core` and `podman`. `configure.sh` runs `ansible-playbook -c local` with the tree at `/var/lib/edge-ansible`. Podman commands are the host `podman`.

`collections/edge_host` is that play's roles and playbooks. Assemble copies it to `ansible/` on OEMDRV. The kickstart copies it to `/var/lib/edge-ansible`. That path is not `/etc/ansible`, which is where a manual RPM install writes. `configure.sh` does not rewrite roles on each boot. The four custom RPMs stay on the drive under `ocp-rpms/` and are not installed. Kickstart extracts `legacy-configurator-data` into `/var/ocp-config`. Do not rebuild that RPM. Do not edit `~/git-repos/ansible`, and do not edit saved profiles legacy-profile, legacy-profile, or baremetal, to change this install.

`configure.sh` installs the staged collection tarballs into `/var/lib/edge-ansible/collections` before the play. The inventory is `/var/lib/edge-ansible/hosts.yml`. The play runs with `ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg` and the connection is local. The play uses `infra.quay_configuration` 2.8.1, `ansible.posix` 1.5.4, and `containers.podman` 1.20.2 from those tarballs. It also installs `ansible.mysql` 4.2.1, because MariaDB calls `mysql_user`, `mysql_db`, and `mysql_query`.

`~/present` is a workstation demo. It is not a source for this drive. The collector and discovery roles live in the Ansible tree. This kickstart starts `hw-interrogator.service`. The kickstart stored under `reference/old-edge/` still starts the old collector and discovery scripts. That reference stick stays as it is.

DNS, DHCP, and TFTP are containers: `localhost/bind:latest`, `localhost/dhcp:latest`, and `localhost/tftp:latest`. BIND runs as the lingering `named` account. Quay, PostgreSQL, and Valkey share the lingering `quay` account. `loginctl enable-linger` runs before those images are loaded. DHCP stays a root unit because dhcpd needs `CAP_NET_RAW` on the host network. The systemd unit names remain `named-chroot`, `dhcpd`, and `tftp`. The edge play applies the DNS, DHCP, and TFTP roles. TFTP stays a root container and listens on the interview address, UDP 69. The PXE menu has no operating-system entry. The TFTP role does not publish the RHEL 9.7 kernel unless `tftp_publish_rhel97` is true. That kernel is `~/artifacts/pxe/rhel-9.7/`, outside `~/git-repos`, and it is not Git LFS. Listener, firewall, account, and handoff tables are in `SERVICES.md`. extra_roles roles are in `~/git-repos/ansible/roles/extra_roles`.

Image builds live in `build/`. The installed host renders container config from Ansible variables and starts the containers. It does not build images.

Quay and the UI each use a PostgreSQL container. The pin is PostgreSQL 18.6. The saved archive's tag is `registry.access.redhat.com/hi/postgresql:latest`. Valkey 9.0.6 is Quay's cache, tagged `registry.access.redhat.com/hi/valkey:latest`. Quay is `registry.redhat.io/quay/quay-rhel9:v3.18.0`. The configurator RPM still ships the short names `postgresql:latest`, `valkey:latest`, and `quay-rhel9:v3.18.0`, HTTP storage URLs, and an Iron Bank `redis6-alpine` entry. The prepared profile uses the archive tags. Iron Bank images are not pulled. Do not start the staged redis-6 tar.

`/var/www/html` is the httpd document root. It holds what another machine fetches over HTTP: the discovery ISO, and the OpenShift and RHCOS files this host publishes. Podman loads its archives on this host. Quay, PostgreSQL, Valkey, Clair, BIND, DHCP, TFTP, the UI engine, the interrogator image, Semaphore, and MariaDB do not belong in that directory. The install media still carries the archives under `html/pub/images/` because that is the tree the kickstart reads. On the installed host, `%post` copies Quay, PostgreSQL, Valkey, BIND, DHCP, and TFTP to `/var/lib/edge-images/` and deletes every `*.tar` under `/var/www/html/pub/images/`. The prepared profile loads Quay, PostgreSQL, and Valkey from `/var/lib/edge-images`. `configure.sh` loads Quay, PostgreSQL, and Valkey as `quay`, BIND as `named`, and DHCP and TFTP as root, before the edge play. The UI and interrogator archives are copied to `/var/lib/ocp-metal-ui` and `/var/lib/hw-interrogator`.

Semaphore and MariaDB are one bundle, installed by `semaphore-mariadb.service` with the host Ansible package. The play is `semaphore-mariadb.yaml`. MariaDB is the host `mariadb` packages. Semaphore is the community RPM already on the install media. Either can be removed without stopping the other. Both are expected to be replaced later by the airgap UI and its PostgreSQL. The staged container archives are not what this bundle starts.

Release versions are `pins/versions.yml`. Any value there may be a release or `latest`. The file is filled from the binaries on the reference drive and the RHEL DVD: OpenShift 4.20.36 with RHCOS 4.20.36, PostgreSQL 18.6, Valkey 9.0.6, Quay v3.18.0, Clair v3.18.0, Semaphore v2.18.12, MariaDB 10.11, and RHEL 9.8. The same file lists the container-build components: BIND, DHCP, TFTP, the IPA builder, hw-interrogator, and the Airgap UI, including PatternFly 6.7.0, React 19.3.1, and Gunicorn 23.0.0. A value of `latest` is a package the image build installs without a release pin. Fetch downloads each OpenShift release's clients and its live ISO together. The minors must match. `latest` for OpenShift is the head of the channel, and `latest` for RHCOS is the newest live ISO in that minor that is not newer than the OpenShift release. `latest` for Semaphore is the current GitHub release. `latest` for a container is that registry tag. The operator catalog tag is `v4.20`. Yum content is a current CDN and EPEL sync. Saved configurator profiles legacy-profile, legacy-profile, and baremetal still name older releases and stay as they are. The install no longer uses a named profile directory.

Host `httpd` stays on port 8080. The UI is HTTPS on port 3003. hw-interrogator listens on port 5000 and publishes the discovery ISO through httpd on 8080. Cockpit is HTTPS on 9090. SSH stays on 22. The UI database listens on `127.0.0.1:5433`. `sshd`, Cockpit, and `firewalld` stay on the host. The stored Quay role publishes `80:8080` and `443:8443`. PostgreSQL publishes `5432:5432`. Valkey publishes `6379:6379`. Leave that publish list. Do not move Quay onto the host network.

`configure.sh` is written by the kickstart and is not run during Anaconda. The drive file runs it on tty1 at first boot. The graphical login is set only after the play succeeds and `/root/.edge-secret` is shredded. A failed run leaves the done file absent, keeps that file, and tries again on the next boot. Package installs use `file://` repositories under `/var/www/html/pub/repos/` and do not depend on httpd. When a VLAN is set, the parent NIC is not given `--noipv4`, so it can still take a DHCP lease. The committed site file is `site-example/site.env`: `192.0.2.10/24`, gateway and nameserver in `192.0.2.0/24`, VLAN 1, name `edge.example.internal`. A real `payload/site.env` is gitignored and wins when it is present. The kickstart network question asks whether there is a VLAN before the other fields. Enter keeps the site file's VLAN, then offers that file's address and hostname. no overrides that default: the address is on the chosen NIC and no VLAN interface is defined. yes then asks for the id.

## Dependencies

The builder is a Linux machine that uses `dnf`. This copy runs on Fedora. The package names below are those `dnf` names.

The machine:

- Online for `site.yml`, `playbooks/fetch.yml`, and the image builds. Install `syslinux` before assemble. `site.yml` only checks URLs. Fetch downloads the clients, the RHCOS ISO, the Semaphore RPM, the container archives, and the yum repositories. The image builds pull their base images. Assemble does not need the network once the DVD, the secrets, `syslinux`, and `cache/drive` are already on disk.
- Fetch preflight. Before it downloads anything, fetch (`tasks/fetch_preflight.yml`, `scripts/fetch_preflight.py`) checks, and lists every problem at once: the commands it runs (`podman`, `dnf` with the `reposync` plugin from `dnf-plugins-core`, `rpm`, `gpg`, `ansible-galaxy`, `tar`, `gzip`); the RHEL DVD and `xorriso` when AppStream is not already synced and there is not exactly one entitlement certificate, because `scripts/stage-mariadb.py` then reads the MariaDB RPMs from the DVD; a recorded digest in `manifest/image-digests.txt` for every pinned image (run `./btb site.yml` first on a new checkout); and free space. The space budgets are estimates in GiB (`btb_fetch_space_estimates_gb`: stage 300 under `artifacts/`, oc-mirror cache 100, podman storage 40, `/tmp` 4 for one download, plus a second DVD copy for assemble). Space already used counts toward each budget, so a resumed fetch needs only the rest. Budgets on the same filesystem are added. `-e btb_fetch_space_check_enabled=false` skips only the space check.
- Root for the disk write. `./btb -i <your site hosts.yml> playbooks/assemble_drive.yml -e btb_write_disk=true -e target_device=/dev/sdX` asks for root once: passwordless sudo (`sudo -n`) when that works, otherwise one pkexec prompt. A sudo that needs a password is not used. With neither, `scripts/as-root.sh` stops before the disk is touched and says to allow passwordless sudo or install polkit. Do not run `./btb` itself with sudo: the play would leave root-owned files under `cache/`. Fetch, including the yum reposync and its signature checks, the image builds, and the link test run as the operator and never ask for sudo. The operator does not need to be in group `disk`.
- A terminal, or a graphical session with `zenity`, when `./btb -i <your site hosts.yml> playbooks/fetch.yml` has to ask for a registry login. The login is deleted when that process exits. `BTB_REGISTRY_AUTH` can point at an existing temporary podman auth file instead of prompting. Cancel or an empty answer in either zenity dialog stops the run with `The registry.redhat.io login was cancelled or left empty. Nothing was fetched.`
- A terminal for the shared password, only for plays that use it. `./btb` adds the vault-id client (`scripts/site-vault-id.sh`) to `playbooks/fetch.yml`, `playbooks/build_images.yml`, and `playbooks/assemble_drive.yml`, which vault the drive copy of the pull secret. It also adds it when the inventory, the `group_vars` or `host_vars` beside it, or an `-e @file` holds an Ansible vault, or when `BTB_VAULT=1` is set. `site.yml`, `build_rpms.yml`, `build_discovery_image.yml`, `refresh_automation.yml`, and `test_links.yml` do not ask for it. A `--vault-id`, `--vault-password-file`, or `--ask-vault-pass` you pass is used instead. A new play that decrypts vault data must be added to the case list in `btb` or run with `BTB_VAULT=1`.
- Room for Ansible temporary files. `./btb` sets `ANSIBLE_LOCAL_TMP` and `ANSIBLE_REMOTE_TMP` to `cache/ansible-tmp/<user>`, on the same disk as the downloads, unless they are already set. `get_url` stages each download there, so a small tmpfs `/tmp` is not used. Each user, root included, gets its own directory, so one run as root cannot leave a root-owned `/tmp/btb-ansible` that blocks later runs. `ansible.cfg` keeps `/tmp/btb-ansible` for `ansible-playbook` run without `./btb`.
- Room for `cache/drive`. The reference `cache/drive` stage, which holds the full BaseOS, AppStream, and EPEL mirrors plus the container images, the oc-mirror imageset, ISOs and tools, was about 293 GB. The USB has to hold the RHEL tree plus that stage. A 223 GB disk is large enough for the DVD and the kickstart, and too small for that full payload. The default trimmed reposync keeps a few GB of RPMs instead of a full mirror (about 2.4 GiB measured against CentOS Stream 9 and EPEL 9 as a stand-in; see `docs/reposync.md`). To see what is left, `python3 scripts/drive-size-report.py cache/drive` prints a read-only, per-component size report (`--json` for JSON). Fetch prints the before and after size of each repository at the end.
- A whole disk that does not hold `/`. Name it with `target_device`. A partition path is refused. Unmount waits if a program still has the new volume open, and the repository hardlink is already done by then.

Programs:

- `python3` and `python3-pyyaml`. `scripts/versions.py` uses the standard library. `scripts/test_links.py` imports `yaml`.
- `ansible-core`, which provides `ansible-playbook` and `ansible-galaxy`.
- `skopeo`, for the link test. It reads manifests and does not pull layers.
- `podman`, for image pulls, image builds, and oc-mirror. oc-mirror runs inside `registry.access.redhat.com/ubi9/ubi:latest` because the client binary needs `libgpgme.so.11`. The role does not run that binary on the host. The imageset file is v2, so the role passes `--v2`.
- `npm`, for the Airgap UI. `airgap-build-bundle.sh` runs `npm run build` on the host, then `podman` builds the image.
- `dnf reposync`, from `dnf-plugins-core` (dnf4) or `dnf5-plugins` (dnf5), for the yum repositories. Fetch runs it as the operator, without sudo, against the private keyring under `cache/reposync-keyring/`.
- `rpm` and `rpmkeys` (package `rpm`) and `gpg` (package `gnupg2`), for the reposync key preflight, the private keyring, and the staged-package checks.
- `createrepo_c` (provides `createrepo_c` and `modifyrepo_c`), to rebuild the metadata of a trimmed repository, with its comps groups and, for AppStream, its `modules.yaml`.
- `xorriso`, to read the RHEL DVD: the MariaDB staging and, without an entitlement certificate, the DVD repodata the package selection resolves against.
- The package selection and the closure check run as the operator in the pinned UBI9 image from `manifest/image-digests.txt` (rootless `podman`, `--security-opt label=disable`, read-only mounts, the closure check with `--network none`), so the dependency solver is RHEL 9's dnf whatever dnf the builder has. No root.
- `rsync`, `parted`, `wipefs` from `util-linux`, `mkfs.vfat` from `dosfstools`, `mkfs.ext4` from `e2fsprogs`, `mount`, `partprobe`, and `udevadm`.
- `syslinux` and `syslinux-nonlinux`, installed before assemble. They provide `/usr/share/syslinux/gptmbr.bin` and the `syslinux` command. Assemble does not install packages. That path is the Fedora and RHEL layout; other distributions are not supported. Before it asks for the shared password, assemble lists every missing program with its Fedora package and names the host from `/etc/os-release`.
- For fetch: `xorriso` (it reads the MariaDB RPMs from the DVD when there is no AppStream tree), `rpm` and `gpg` (key and signature checks), `tar`, and `gzip`.
- For assemble: `rpmkeys` from `rpm` (the staged repository signature check), `unshare` and `losetup` from `util-linux`, `fuser` from `psmisc`, `shred` and `dd` from `coreutils`, and `python3-pyyaml` for root's `python3`.
- `mkpasswd` from `whois`, to create `secrets/semaphore-os-user.hash`.
- `zenity`, only when `./btb` has to ask for a registry login without a terminal.

Accounts and files:

- `secrets/semaphore-os-user.hash`, one sha512-crypt hash (`mkpasswd --method=sha-512 > secrets/semaphore-os-user.hash`). Assemble stops before the wipe without it, unless Semaphore is turned off in `components.yml`.
- `secrets/quay-ssl.key`, optional. A plaintext PEM private key for Quay. Assemble encrypts a drive copy with the shared password, and stops before the wipe when the file is not a plaintext key. See `secrets/README.md`.
- `secrets/pull-secret.json` and `secrets/rhel-dvd.sha256`. Assemble and the UI image build ask for the shared password on the terminal. They do not read a vault password file. Assemble runs under the play's command module, so its stdin is not a terminal; it reads the password from `/dev/tty`, the controlling terminal, through sudo or pkexec. Run `./btb` from a terminal. With no terminal, assemble stops before the disk is erased. If pkexec has no terminal, assemble refuses the same way; use passwordless sudo.
- A Customer Portal pull secret for oc-mirror, kept at `secrets/pull-secret.json`. It covers `cloud.openshift.com`, `quay.io`, and `registry.connect.redhat.com`. A registry login covers `registry.redhat.io` only. `./btb` never writes it into that file. An operator may merge one in by hand, which keeps a credential at rest on the builder ([docs/pull-secret.md](docs/pull-secret.md)). When that file has no `registry.redhat.io` entry, `./btb` asks for a login only if a Red Hat image or the oc-mirror imageset is not already staged and verified. `./btb -i <your site hosts.yml> --refresh-pull-secret playbooks/fetch.yml` asks again for this run and still leaves the file unchanged.
- One Red Hat entitlement certificate in `/etc/pki/entitlement`, and `/etc/rhsm/ca/redhat-uep.pem`, for a CDN BaseOS and AppStream sync. Without that certificate, fetch skips those two repositories and continues. Assemble then hardlinks the DVD `BaseOS` and `AppStream` trees into `html/pub/repos`. That copy is the 9.8 DVD snapshot, not a CDN sync. EPEL does not need a certificate.
- The RHEL Binary DVD on local disk. There is no anonymous download URL. `-e rhel_dvd_path=PATH` wins, then `RHEL_DVD`, then the catalog filename beside this repo.
- The Airgap UI and Ansible checkouts. They default to `../airgap-ui` and `../git-repos/ansible`. `AIRGAP_UI_SRC` and `ANSIBLE_SRC` override those paths.
- `reference/old-edge/ocp-rpms/` for the four October RPMs. That directory is local and gitignored. Assemble copies it and does not build the RPMs. The kickstart installs `legacy-configurator-data` from that copy. The other three stay on the drive for a manual install.

## Later stages

These plays are not part of `site.yml`.

```bash
./btb -i <your site hosts.yml> playbooks/fetch.yml
./btb -i <your site hosts.yml> playbooks/build_rpms.yml
./btb -i <your site hosts.yml> playbooks/build_images.yml
./btb -i <your site hosts.yml> playbooks/assemble_drive.yml \
  -e btb_write_disk=true \
  -e target_device=/dev/sdb
./btb -i <your site hosts.yml> playbooks/refresh_automation.yml \
  -e btb_refresh_automation=true \
  -e target_device=/dev/sdb
```

`target_device` is the whole disk to write, for example `/dev/sdb`. The play refuses that disk when it holds `/`. It checks the DVD and the staged archives, then prints the model, size, transport, and serial, warns that all data on the disk will be erased, and waits for `yes`. The disk stays unchanged until that answer is `yes`. A run with no terminal stops at that question. A checkout can also list serials as `extra_refused_serials` in the site inventory's `group_vars/all/local.yml`. For the in-repo example that file is `site-example/inventory/group_vars/all/local.yml`, and it is gitignored. The operator does not type a serial.

After `yes`, root is requested once. Passwordless sudo is used when it works. Otherwise one pkexec prompt is used. That one step checks the DVD checksum, writes the disk, hardlinks the DVD repositories, and unmounts. Install `syslinux` and `syslinux-nonlinux` first. Progress during the copy is written to `cache/assemble.log`. On a machine with neither passwordless sudo nor pkexec, run the same command under `sudo`.

Each of those playbooks applies `collections/drive_builder/roles/btb`. The role creates `cache/drive` before it writes into it. Fetch, image build, and assemble apply `pull_secret`. A hand-placed `secrets/pull-secret.json` is used as-is and the network is not contacted. When that file is absent the role fails and names the file and online fetch, which stays off unless the play enables it. A registry.redhat.io login for the run is temporary. When the pull secret has no `registry.redhat.io` entry, `./btb` skips the login if every Red Hat image archive and the oc-mirror imageset are already staged and verified against `manifest/image-digests.txt`. Otherwise it names the ones that forced the login and asks. `--refresh-pull-secret` always asks again and does not replace the pull secret. Copy a Customer Portal pull secret to that path when you have one. CDN BaseOS and AppStream are skipped when `/etc/pki/entitlement` is empty, and assemble hardlinks the DVD trees in their place. EPEL is still synced. `build_images.yml` writes `html/pub/images/hw-interrogator/hw-interrogator-image.tar`. The kickstart enables `hw-interrogator.service`, so that tar has to be on the stage before an install can finish. Assemble does not build it. If the tar is absent, the script says so and continues.

`playbooks/build_images.yml` rebuilds a saved image this project builds when what built it changed. Each archive has a record at `cache/build-inputs/<archive>.inputs` (`scripts/build_inputs.py`), with one hash per input: the Containerfile and its build context (`build/ipa-builder`, `build/services`, `build/hw-interrogator`), the airgap UI checkout, the `hw_collector` files, the `hw_discovery` role, and `centos_stream_version` and `btb_collector_api_url`. A git checkout hashes the files git reports, so ignored output such as `node_modules` does not count. When a record differs, the play prints which input changed and rebuilds. When a complete archive has no record, as for an archive saved before these records existed, the current inputs are recorded and the archive is treated as up to date. Otherwise the record is written only after a finished save. The records stay in the builder's `cache/`, not beside the archives in the stage, because they list the builder's absolute paths. Assemble also excludes `*.inputs` when it copies the stage onto the disk, so no record reaches the drive.

First run: the first `playbooks/build_images.yml` run after this change finds no record for images saved earlier, so it records the current inputs for each complete one (the airgap UI, IPA builder, BIND/DHCP/TFTP, and hw-interrogator images) and does not rebuild it. A later change to those inputs rebuilds the image. `-e btb_build_inputs_check_enabled=false` turns the input check off and keeps the old rule: a complete tar is never rebuilt. The Containerfiles pin their base images by digest and the builder versions as ARGs, so those pins are covered by the Containerfile hash. Their `dnf install` lines are not pinned, so a rebuild can pick up newer packages.

The discovery ramdisk build uses this repository's `collections/edge_host/roles/hw_discovery` (`btb_hw_discovery_role_dir`), no longer `{{ ansible_src }}/roles/hw_discovery`. It needs the `containers.podman` collection, and the play stops before the build when `ansible-galaxy` does not list it. Install it with `ansible-galaxy collection install -r collections/edge_host/requirements.yml`. The ramdisk build runs a privileged podman container as the operator, and the offline repositories it writes for the local `cache/centos-<version>` tree use `gpgcheck=0` (`hw_discovery/tasks/build-ipa.yml`). Both are unchanged here.

Long steps write their output to logs under `cache/logs/` that can be followed with `tail -f`: `oc-mirror-<version>.log` for each oc-mirror run and `ui-build.log` (mode 0600) for the airgap UI build. The oc-mirror task is no longer `no_log`, because it is given only the path of the auth file, so a failure shows oc-mirror's error. The UI build stays `no_log` because its script, in the airgap-ui repo, is given a vault password file; read its log instead. oc-mirror runs with `--security-opt label=disable` instead of relabeling its volumes with `:Z`, which rewrote the SELinux label of the cache, the imageset tree, and the repository files on every attempt.

Assemble checks `imageset/<version>/mirror_000001.tar` for every release pinned in `pins/versions.yml` (read offline with `scripts/versions.py --pinned-releases`). `payload/ks.cfg` copies only `imageset/4.20.36`, so assemble also refuses a pin set without `btb_kickstart_imageset_version` (4.20.36). Pinning another release needs a kickstart change.

`playbooks/build_rpms.yml` does not build RPMs. It copies the Ansible tree to `cache/drive/ansible` and copies `airgap-deploy-bundle.sh`. That cache copy is not the drive payload. The drive payload is `collections/edge_host`. The four custom RPMs are copied from `reference/old-edge/ocp-rpms/` onto `ocp-rpms/` when that directory is present. That directory is local and gitignored. The assembler does not build those RPMs. Assemble also requires `collections/edge_host`. Baked group_vars, including the edge vars, travel with that tree.

`assemble_drive.yml` refuses the disk that holds `/` and any serial in `extra_refused_serials`. It refuses a partition path and asks for the whole disk. After those checks, the script runs all of its input checks before it asks for the shared password or touches the disk: the bootloader files, `secrets/semaphore-os-user.hash` (one sha512-crypt line, when `semaphore_enabled` is not false), a plaintext PEM in `secrets/quay-ssl.key` when that file is present, PyYAML for root's `python3` when `components.yml` exists, the DVD checksum, the staged repositories, and a size check. The size check adds `du -sL` of the stage to the DVD image size and fails, naming both sizes, when that total is more than 98% of the OEMDRV partition (the disk minus the 1025 MiB ESP). Only then does the script unmount every filesystem on that disk and runs `wipefs -a` on its partitions and on the disk. That clears signatures. It does not zero the disk. `parted` then creates the 1 GiB ESP and the OEMDRV volume.

An iteration does not run that erase. `refresh_automation.yml` copies the automation source onto the OEMDRV volume that is already on the named disk. The source is `collections/edge_host`, `site.env`, `apply-site.sh`, the imageset config, `airgap-deploy-bundle.sh`, and the hw-interrogator start scripts. The partition table, bootloader, `ks.cfg`, and archives stay as they are. The play refuses the disk that holds `/` and any serial in `extra_refused_serials`. It does not read the archives and it does not ask for an erasure confirmation. Root is requested once. Unmount OEMDRV before that run. The volume has to already be the ESP at sector 2048 and OEMDRV at sector 2099200.

The installer tree comes from the RHEL Binary DVD. `-e rhel_dvd_path=PATH` wins, then the `RHEL_DVD` environment variable, then the catalog filename in the parent of this repo. Here that file is `rhel-9.8-x86_64-dvd.iso`. There is no anonymous direct URL. Put the Customer Portal SHA256 in `secrets/rhel-dvd.sha256` before assemble. `parted`, `dosfstools`, `e2fsprogs`, `rsync`, `syslinux`, and `syslinux-nonlinux` are already on this workstation. The DVD repository hardlink runs while OEMDRV is still mounted. Unmount waits and names the process that still has the volume open.

## The ocpadmin user

Once the cluster answers, step 04 (`collections/edge_host/playbooks/ocp-postinstall-config.yaml`) creates a
cluster-admin user named `ocpadmin` with the `ocp_cluster_admin_user` role. It signs in with the installer's
`auth/kubeconfig`, adds an htpasswd identity provider next to any existing ones, and checks the login. The
password is the shared edge password, read with the vault-id client, and is never printed. `kubeadmin` stays as
the break-glass login. A second run changes nothing. Run it alone with
`collections/edge_host/playbooks/ocp-cluster-admin-user.yaml`, or skip it with
`-e ocp_cluster_admin_user_enabled=false`. Step 03 (`ocp-cluster-install.yaml`) also runs it right after
`openshift-install agent wait-for install-complete`; that step is on by default and
`btb_install_step_ocpadmin_enabled=false` turns it off (see `docs/ocp-install.md`). See
`collections/edge_host/roles/ocp_cluster_admin_user/README.md`.

## Security model / accepted risks

One shared password covers the operating system and every application. The OS accounts are root, GRUB, and `ocpadmin`. The applications are the Quay admin, the Semaphore admin, the database admins (MariaDB, Quay, Clair), Valkey, and the vault that stores the Quay robot tokens for `mirror_pull` and `mirror_push`. `ocp_infra_semaphore_access_key_encryption` is not that password. It is `base64(PBKDF2-HMAC-SHA256(password, salt, 600000 iterations, 32 bytes))`. The salt is 16 bytes at `/etc/semaphore/access-key.salt`, mode 0600, created once per install and reused so a later run derives the same value. Include that salt file in a Semaphore backup along with the project export. The shared-password prompt has no timeout. The decrypted pull secret is created for uid 10001 and gid 10001, mode 0600, in a directory mode 0700. That is the placeholder until the UI account is chosen. The airgap UI unit still starts as root because it runs podman.

Accepted risks:

- One password for the OS and all of those apps. A leak of any one of them is a leak of the rest.
- After the first successful boot the OpenShift pull secret is plaintext at `/etc/ocp-metal-ui/pull-secret.json`, mode 0600, owner root:root. The airgap UI service `ocp-metal-ui.service` runs as root (`HOME=/root`, no `User=`). The file stays so that service can restart unattended. A later ocp-metal-ui change reads this path.
- The drive carries `.edge-secret.verify`, a sha512-crypt hash of the password, mode 0644. That is the same exposure the drive used to give the root hash. `%pre` checks the typed password against it and asks again on a mismatch, so the drive vault will decrypt.
- Between install and a successful first boot the password is `/root/.edge-secret`, mode 0600, root:root. `configure.sh` shreds it from an EXIT trap after success. On failure the file stays and the script prints `ERROR: /root/.edge-secret was kept so the next boot retries.`
- `payload/ks.cfg` still has built-in site examples in the network interview: the fallback address, VLAN, and hostname used when `apply-site.sh` is missing, and the three-octet hint in the interview. Those lines are outside this change. The committed site file is `site-example/site.env`.

Assemble (on `/dev/tty`) and the installer prompt with `read -rs`, a confirm step, at least 12 characters, and at most 72 bytes. The password is not passed on argv. Later Ansible runs use the vault-id client (`scripts/site-vault-id.sh` on the builder, `/usr/local/sbin/site-vault-id` on the installed host). It prompts once per `./btb` or `ansible-playbook` run, or reads an inherited fd or environment variable. Nothing writes `/root/.edge-secret` again.

## Secrets

`secrets/` is gitignored except `secrets/README.md` and `secrets/rhel-dvd.sha256.example`. Assemble requires `rhel-dvd.sha256`. It uses `cache/drive/secrets/pull-secret.json` when that file is already an Ansible vault, and otherwise encrypts the hand-placed `secrets/pull-secret.json`. It prompts for one shared password, writes a sha512-crypt verifier to the drive, and encrypts any plaintext Quay TLS key with that password. `payload/ks.cfg` has no `@@ROOTPW_HASH@@` or `@@GRUB_PBKDF2@@` markers. The installer prompts for the same password. `rhel-dvd.sha256` is the Customer Portal checksum checked before the disk is erased. The UI image build uses the same vault-id client. It still embeds a vaulted pull secret for the current UI; a later ocp-metal-ui change reads `/etc/ocp-metal-ui/pull-secret.json` instead.

Iron Bank images need a login that is not in the OpenShift pull secret.

On 2026-11-05, `registry.redhat.io` rejected `secrets/pull-secret.json`. The six Quay, Clair, Redis, and PostgreSQL tags exist, and the link test reports that separately. `./btb -i <your site hosts.yml> playbooks/fetch.yml` asks for a registry.redhat.io username and password when that file has no `registry.redhat.io` entry and some Red Hat image or the oc-mirror imageset is not already staged and verified. With everything staged and verified it prints that the login was skipped and asks for nothing. The login lasts for that process. [docs/pull-secret.md](docs/pull-secret.md) covers getting the pull secret, replacing a rejected `registry.redhat.io` entry with a Registry Service Account, merging it by hand (and the risk of keeping that credential on the builder), and when `./btb` prompts. A Customer Portal pull secret copied to `secrets/pull-secret.json` is used as-is and is not overwritten. oc-mirror needs that file plus the registry login. The Red Hat CDN repository URLs return HTTP 403 until this host has an entitlement certificate. That 403 means the repository path exists. Without the certificate, BaseOS and AppStream on the drive are the DVD snapshot.

## Source trees

Run `./btb` from this directory. It finds the repo from its own path. The UI tree and the Ansible tree default to `../airgap-ui` and `../git-repos/ansible` beside this repo. Set `AIRGAP_UI_SRC` and `ANSIBLE_SRC` when those checkouts live somewhere else. The image build reads the Ansible checkout. `collections/edge_host` is the stored extract for the drive, and the image build does not read it. The Ansible tree contains the RHEL 9.7 TFTP kernel and initrd, which are binaries.

## Ejected stick and reference

`hw-interrogator.service` is what this kickstart enables. It writes the virtual-media ISO from the image using the installed host's address. The stored Lexar `ks.cfg` still starts the old collector and discovery scripts.

`secrets/ks.cfg.working` is a stored drive file from 2026-11-11, 81126 bytes, and it is not the kickstart assemble writes. `payload/ks.cfg` is the kickstart. Its `edge-configure.service` runs `/root/configure.sh`. These documents do not change an ejected stick. A host installed from an earlier script still has that older `/root/configure.sh` until it is reinstalled.

`infra.quay_configuration` 2.8.1 is installed into `/var/lib/edge-ansible/collections`. That release requires Ansible 2.14, and the edge play runs on the RHEL 9.8 package `ansible-core-2.14.18`. The play calls `quay_first_user`, `quay_user`, `quay_organization`, and `quay_team` from that collection. It also calls `ansible.posix` 1.5.4 (`firewalld`, `acl`, `sysctl`, `mount`, and `selinux`). The EPEL package is 1.6.2 and requires Ansible 2.15, so the host does not install that RPM. `configure.sh` installs the staged Galaxy tarballs into that collections directory, including `ansible.mysql` 4.2.1, because MariaDB calls `mysql_user`, `mysql_db`, and `mysql_query`. `community.mysql` only redirects those names.

Package filename lists for the three yum repositories and the installer pools are in `manifest/repos/`. They record the Lexar snapshot. The fetch syncs the current repositories and does not enforce those lists.

`scripts/build-ocp-rpms.sh` remains in the tree and still exits 2. No play calls it.

Copies, saved images, and skips that still stand in for a builder run are listed in `RECONCILE.md`.

## License

This project is licensed under the MIT No Attribution license (SPDX: `MIT-0`). See [LICENSE](LICENSE).
