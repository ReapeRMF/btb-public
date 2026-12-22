# Build the Builder

Author: ReapeRMF, assisted by AI.

This role is Build the Builder. It lives in `collections/drive_builder/roles/btb`. The playbooks under `collections/drive_builder/playbooks/` only choose an action and apply the role. `./btb -i <your site hosts.yml> playbooks/<name>.yml` runs one of those plays. `collections/edge_host` is the separate tree that is copied to the host. On that host, `/var/lib/edge-ansible/` holds `ansible.cfg`, `hosts.yml`, `group_vars/`, and `host_vars/` beside `playbooks/` and `roles/`.

| `btb_action` | Playbook | What it does |
| --- | --- | --- |
| `test_links` | `site.yml` | Checks catalog URLs. It does not download bodies. |
| `fetch` | `collections/drive_builder/playbooks/fetch.yml` | Runs `tasks/fetch_preflight.yml` first (commands, the DVD when AppStream is not synced, a digest for every pinned image, free space), then fills `cache/drive` from the network. A saved image that does not read to the end of its tar is deleted and pulled again. A saved image whose digest stamp does not match is kept until a new save finishes in `<archive>.partial` and is renamed over it. Host collections that are already staged are left in place. |
| `build_rpms` | `collections/drive_builder/playbooks/build_rpms.yml` | Copies the Ansible tree and the UI deploy script. It does not build RPMs. |
| `build_images` | `collections/drive_builder/playbooks/build_images.yml` | Builds the UI, service, and hw-interrogator images, then reads the staged tars. |
| `discovery` | `collections/drive_builder/playbooks/build_discovery_image.yml` | Builds the hw-interrogator image after the IPA builder image exists. |
| `assemble` | `collections/drive_builder/playbooks/assemble_drive.yml` | Takes a device path such as `/dev/sdb`. Refuses the disk that holds `/`, warns that the disk will be erased, and waits for `yes`. It then reads the staged tars and writes that disk from `cache/drive` and the RHEL Binary DVD. |
| `refresh_automation` | `collections/drive_builder/playbooks/refresh_automation.yml` | Copies the automation source onto an existing OEMDRV volume. Leaves the partition table, bootloader, kickstart, and archives in place. |

`scripts/check_archives.py` reads every `.tar` and `.tar.gz` under `cache/drive` through to the last byte. Fetch, the image build, and assemble run that read. A later read of an unchanged file uses a stamp under `cache/archive-checks` and does not read the file again. The first read of `imageset/4.20.36/mirror_000001.tar` reads that whole archive.

`scripts/refresh-automation.sh` is the iteration writer. It mounts the existing OEMDRV partition, copies `collections/edge_host`, `site.env`, `apply-site.sh`, the imageset config, the Airgap UI deploy script, and the hw-interrogator start scripts, then unmounts. It does not mount the ESP. It checks that `ks.cfg`, the boot files, and the image archives still have the same inode, size, and time. A full assemble remains the path that partitions a disk and copies the archives.

| Variable | Default | Purpose |
| --- | --- | --- |
| `btb_action` | empty | `fetch`, `build_rpms`, `build_images`, `discovery`, `assemble`, `refresh_automation`, or `test_links`. The playbook sets it. |
| `btb_write_disk` | `false` | Assemble refuses to partition until this is true. |
| `btb_refresh_automation` | `false` | Refresh refuses to mount the disk until this is true. |
| `btb_rh_login_skipped` | `false` | `./btb` sets this for one run when every registry.redhat.io image and the oc-mirror imageset are staged and verified. Fetch then skips oc-mirror. |
| `btb_image_digests` | `manifest/image-digests.txt` | Digest file used for `podman pull`. |
| `btb_checksum_dir` | `cache/checksums` | Signed OpenShift and RHCOS checksum files. |
| `btb_signing_key` | Red Hat release key 2 in the role `files/keys` | Key that verifies `sha256sum.txt.gpg`. |
| `btb_collector_api_url` | `http://192.0.2.1:5000/api/inventory` | Build-time discovery URL. Documentation range, not a site address. |
| `btb_reposync_mode` | `trimmed` | `trimmed` syncs only the packages in `pins/packages.yml` and `btb_packages_extra` with their dependency closure. `full` mirrors whole repositories. Anything else fails. |
| `btb_packages` | `pins/packages.yml` | Map of source name to package list. Each source is resolved as its own install. An inventory value replaces the whole map. |
| `btb_packages_extra` | `[]` | List of extra package or `@group` names (strings) for one site. Treated as one more source. |
| `btb_packages_optional` | `[ntfs-3g]` | Packages dropped with a `[WARNING]` and an entry in `cache/trim/skipped-optional.txt` when no repository can supply them. |
| `btb_packages_optional_notes` | see `pins/packages.yml` | Map of package name to a sentence shown in the warning for that package. |
| `btb_package_floors` | `{}` | Map of package name to a version string. Keeps that version through the newest. |
| `btb_package_exact` | `{ansible-core: "2.14.18"}` | Map of package name to a version string. Keeps only that version, never newer. |
| `btb_reposync_closure_check` | `true` | `false` skips the offline closure check, the pinned-package install test and the size report. |
| `btb_trim_dir` | `cache/trim` | Scratch for the selection, the closure check, the DVD repodata and `skipped-optional.txt`. |
| `btb_extra_refused_serials` | `extra_refused_serials` or `[]` | Disk serials assemble and refresh will not write. |
| `btb_fetch_required_commands` | `podman`, `dnf`, `rpm`, `gpg`, `ansible-galaxy`, `tar`, `gzip` | Commands the fetch preflight requires before any download. `dnf reposync` is probed too. `xorriso` is required only when fetch must read the DVD. |
| `btb_fetch_space_check_enabled` | `true` | `false` skips the fetch free-space check. The other preflight checks always run. |
| `btb_fetch_space_estimates_gb` | `stage: 300`, `oc_mirror_cache: 100`, `podman_storage: 40`, `tmp: 4` | Free-space budgets in GiB. Estimates, not measurements. Space already used counts toward each budget. |
| `btb_kickstart_imageset_version` | `4.20.36` | The imageset release `payload/ks.cfg` copies. Assemble refuses pins without it. |
| `btb_fetch_tmp_dir` | `ANSIBLE_REMOTE_TMP`, else `/tmp` | Where `get_url` stages one download. `./btb` sets `ANSIBLE_REMOTE_TMP` to `cache/ansible-tmp/<user>`. |
| `btb_hw_discovery_role_dir` | `{{ btb_root }}/collections/edge_host/roles/hw_discovery` | The role whose `build-ipa.yml` builds the discovery ramdisk. |
| `btb_build_inputs_check_enabled` | `true` | Rebuild a built image when its `cache/build-inputs/<archive>.inputs` record (builder cache only, not on the drive) differs. A complete archive with no record is treated as up to date, and its current inputs are recorded. `false` keeps a complete tar even when its record differs. |
| `btb_build_inputs_ui`, `btb_build_inputs_ipa_builder`, `btb_build_inputs_services`, `btb_build_inputs_hw_interrogator` | see `defaults/main.yml` | Files, directories, and `name=value` settings hashed into each record. |

`scripts/assemble-drive.sh` is the disk writer. Partitioning, the bootloader, the DVD repository hardlink, and the signature wipe stay in that script. The operator names the target with `target_device`. The role refuses the disk that holds `/`, refuses `extra_refused_serials` when that list is set, warns that the named disk will be erased, and waits for `yes`. It passes that answer to the script as `BTB_CONFIRM`. `scripts/as-root.sh` runs the writer once, through sudo when that works and through one pkexec prompt otherwise. The script repeats the system-disk check, erases the disk only after confirmation, links the DVD repositories while OEMDRV is mounted, and then unmounts. A direct run from a terminal asks for `yes`. A direct run with no terminal stops before the wipe. The script reads the shared password from `/dev/tty`, because the command module gives it no terminal on stdin. It checks the Semaphore hash, the Quay key, PyYAML, the DVD, the staged repositories, and that the stage fits on OEMDRV before the password prompt and the wipe. Confirming does not override the system-disk refusal.

oc-mirror v2 runs inside the UBI9 image whose digest is recorded for `registry.access.redhat.com/ubi9/ubi:latest`, because the client binary needs `libgpgme.so.11`. The host does not run that binary. The container is given `--authfile`. `REGISTRY_AUTH_FILE` is left unset there, because this binary reads that variable as local-storage YAML. The blob cache is `cache/oc-mirror/<version>`. A mirror that exits is tried three more times and continues from that cache.

A registry.redhat.io login is a temporary auth file for one `./btb` process. `./btb` never writes it into `secrets/pull-secret.json`. An operator may merge one in by hand ([docs/pull-secret.md](../../../../docs/pull-secret.md)).

When the pull secret has no `registry.redhat.io` entry, `./btb` runs `scripts/rh_images_preflight.py` first. If every `auth: redhat` archive in `pins/catalog.yml` and every release's `imageset/<version>/mirror_*.tar` is staged and verified, `./btb` skips the login and passes `-e btb_rh_login_skipped=true` and `-e _pull_secret_skip_registries=[registry.redhat.io]` for that run. Fetch then pulls no Red Hat image (the archive checks in `pull_image.yml` already say so) and skips oc-mirror, which would read the Red Hat operator index. Run the role without `./btb` and both variables stay at their defaults, so nothing is skipped.

Two safeguards keep that skip tied to the check. `./btb` passes `-e btb_rh_login_skipped=false` as its last extra var whenever it did not skip the login, so a user `-e btb_rh_login_skipped=true` cannot skip oc-mirror on its own. Fetch also checks that `imageset/<version>/mirror_000001.tar` exists and is not empty for every release before it honors the skip, and stops with a message if one is missing. The preflight takes the releases and the Red Hat image versions from `pins/versions.yml` and `pins/catalog.yml`, the same files the role resolves, not from the inventory or `-e`. The inventory supplies only `drive_stage` and `cache_dir`. A vault argument you give `./btb` (`--vault-id`, `--vault-password-file`, `--ask-vault-pass`) is passed to the inventory probe. The default vault client is not added to the probe, because without a password it fails even when nothing is vaulted. A vaulted inventory that the probe cannot open counts as "login needed".

When `/etc/pki/entitlement` has no certificate, fetch skips the CDN repositories and continues. Assemble then hardlinks the DVD `BaseOS` and `AppStream` trees into `html/pub/repos`. That copy is the DVD snapshot, not a CDN sync. EPEL is still a reposync. Reposync checks signatures against a private keyring at `cache/reposync-keyring/<repo id>` with only the pinned key, needs no root, and resumes an interrupted sync instead of starting over. By default (`btb_reposync_mode: trimmed`) only the packages in `pins/packages.yml`, `btb_packages_extra`, and their dependency closure are synced; `full` mirrors whole repositories. See `docs/reposync.md`.
