# The first run, and what later runs skip

Author: ReapeRMF, assisted by AI.

The first `playbooks/fetch.yml` for a set of versions downloads and builds a lot. A later run with the same versions keeps what is already good and does the rest. This page says what is big, which check lets each artifact be reused, what to keep between runs, and how to force a refresh. Sizes are labeled: **measured** means read from the server on 2026-12-09, **estimate** means derived, and **not measured** means I could not measure it from a box with no entitlement certificate, `podman`, or `skopeo`. There are no timings here, because none were measured.

## Why the first fetch is slow

| Artifact | Where it goes (under `cache/drive`) | Size |
| --- | --- | --- |
| EPEL 9 (`dnf reposync`, trimmed by default) | `html/pub/repos/epel` | A full mirror is about 19.5 GiB for 26,838 packages, measured from the repository's `primary.xml` package sizes. Trimmed mode (`btb_reposync_mode: trimmed`, the default) syncs only the packages in `pins/packages.yml`, plus `btb_packages_extra`, and their dependency closure: 10 packages, 36 MiB, in a run against the public EPEL 9 mirror on 2026-12-09. |
| RHEL 9 BaseOS and AppStream from the Red Hat CDN | `html/pub/repos/rhel-9-for-x86_64-baseos-rpms`, `...-appstream-rpms` | Not measured against the CDN. They need an entitlement certificate. Without one they are not downloaded at all (see below). Against the public CentOS Stream 9 mirrors as a stand-in, the trimmed sync staged BaseOS 574 packages (1.10 GiB) and AppStream 870 packages (1.25 GiB). |
| OpenShift client, installer, oc-mirror (4.20.36) | `html/pub/openshift-v4/x86_64/clients/ocp/4.20.36/` | About 43 MB, 449 MB, and 130 MB. Measured with HTTP HEAD. |
| RHCOS live ISO (4.20.36) | `html/pub/openshift-v4/x86_64/dependencies/rhcos/4.20/4.20.36/` | About 1.38 GB. Measured with HTTP HEAD. |
| Semaphore RPM (v2.18.12) | `html/pub/semaphoreui/` | About 18 MB. Measured with HTTP HEAD. |
| Host Ansible collections | `html/pub/ansible/collections/` | Not measured. Small tarballs, named in `host_collections`. |
| Registry images, saved as tar | `html/pub/images/` | Not measured. Eight `registry.redhat.io` archives and the others in `pins/catalog.yml`. |
| The oc-mirror imageset for 4.20.36 (the platform release and 29 operators from `collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml`) | `imageset/4.20.36/mirror_000001.tar` | Not measured. Expect the largest single item after EPEL. Run `du -sh cache/drive/imageset` after your first run. |

Two more costs are in other plays:

- `playbooks/build_images.yml` and `playbooks/build_discovery_image.yml` build the airgap UI, IPA builder, services, and hw-interrogator images with `podman build`, then save each as a tar. The UI build runs only when `ocp_metal_ui_enabled` is true, and the IPA builder and hw-interrogator builds only when `hw_collector_enabled` is true. The check that the Airgap UI and Ansible checkouts exist runs on every build run, even when nothing is rebuilt.
- `playbooks/assemble_drive.yml` is where the RHEL Binary DVD is read: it copies and hashes the whole DVD into `cache/rhel-dvd.verified.iso` the first time (the DVD is already on local disk; it cannot be downloaded). Fetch reads the DVD only to copy the MariaDB RPMs when AppStream was not synced.

Fetch also runs a connected check on every run that is cheap by comparison: it downloads the signed `sha256sum.txt` and `.gpg` files for the release and the RHCOS image and verifies them.

## How a later run skips work

One mechanism per artifact. Each only applies to the exact files described.

1. **Yum repositories** (`reposync.yml`). A finished sync writes `.btb-reposync-ok` in the repository directory with `packages=N`, and `.btb-reposync-set`, which records the mode and, in trimmed mode, the sha256 of the selected package list. The next run accepts the marker only when N equals the number of `*.rpm` files in the directory, N is more than zero, and the set file matches the current mode and selection (a missing set file counts as a full mirror). Then it does not query or sync that repository again, and it does not rebuild the private signing keyring. Otherwise fetch **keeps the staged packages**: it drops only the stale marker, removes only the staged RPMs that fail `rpmkeys --checksig` against the pinned key, and runs `dnf reposync --gpgcheck --delete`, which downloads what is missing and deletes RPMs the repository (or the trimmed selection) no longer publishes. So a changed selection, or switching between trimmed and full, prunes the old tree in place instead of starting over. The marker is written only when the staged count equals the published count (in trimmed mode, the size of the selection). Because an accepted marker skips the sync, **a repository is not updated from upstream on later runs**. Delete the marker to resync. See [reposync.md](reposync.md).
2. **OpenShift clients, RHCOS ISO, Semaphore RPM** (`release.yml`, `fetch.yml`). These `get_url` tasks pass `checksum: sha256:<digest>`, from the signed checksum files or the GitHub asset digest. `get_url` hashes an existing file and downloads nothing when it matches. A different file at that path is downloaded again. The checksum files and signatures themselves have no checksum. `get_url` sends the file's modified time with its request and keeps the file unless the server has something newer.
3. **Saved image archives** (`pull_image.yml`). An archive is reused when it exists, reads through to the end (`scripts/check_archives.py`), has a digest in `manifest/image-digests.txt`, and its `<archive>.digest` stamp holds that digest and the archive's own sha256 (`scripts/image_archive_stamp.py`). A short, missing, or mismatched archive is deleted and pulled again by digest. A reference with no recorded digest is never pulled: the task fails.
4. **The check that the archive is whole** (`scripts/check_archives.py`). Reading a large tar to the end is slow, so a pass is recorded under `cache/archive-checks` with the file's size and modification time. An unchanged file is not read again.
5. **The registry.redhat.io login** (`btb`, `scripts/rh_images_preflight.py`). With no `registry.redhat.io` entry in the pull secret, `./btb` applies checks 3 and 4 to the eight Red Hat archives, and check 4 (each `mirror_*.tar` reads through to the end) to the imageset, and asks for no login when all pass. In that case it also skips oc-mirror for that run. See [pull-secret.md](pull-secret.md).
6. **The oc-mirror imageset** (`imageset.yml`). oc-mirror runs again on every ordinary fetch (up to three attempts) unless the login was skipped as above. It keeps its own cache in `cache/oc-mirror/<version>`, so a failed or repeated run continues from that cache instead of downloading everything again. After it, `check_archives.py` reads every staged tar, including `mirror_000001.tar`.
7. **Host Ansible collections** (`collections.yml`). A tarball already on the stage is not downloaded again. Each must match the sha256 pinned in `host_collections` or the play stops. Tarballs not named in `host_collections` are deleted.
8. **Built images** (`build_images.yml`, `discovery.yml`, `archive_ready.yml`). Each image is rebuilt only when its saved tar is missing or does not read through. **A changed source or Containerfile does not trigger a rebuild**: delete the tar. `podman build` also uses podman's own layer storage outside this repo; that cache is not managed here.
9. **The MariaDB RPMs** (`stage-mariadb.py`). The set is recorded in `PACKAGES.txt`. When the recorded list and the files match, the script prints `unchanged` and copies nothing.
10. **The RHEL DVD** (`assemble-drive.sh`). `cache/rhel-dvd.verified.iso` and its `.stamp` hold the checksum, size, modification time, and path of the source DVD. When all four match, the copy is skipped. The cached ISO is still hashed again against `secrets/rhel-dvd.sha256` before the disk is erased, so a reuse saves the copy, not the hash.
11. **UBI9** (`imageset.yml`). `podman image exists` is checked first. The pull happens only when the pinned digest is not local.

## "Per version"

The expected digests come from `pins/versions.yml`, `pins/catalog.yml`, `manifest/image-digests.txt`, and the signed checksum files for the release. When you change one:

- A new OpenShift version uses new directories, so it downloads again: `cache/drive/html/pub/openshift-v4/x86_64/clients/ocp/<version>/`, `cache/drive/html/pub/openshift-v4/x86_64/dependencies/rhcos/<minor>/<version>/`, `cache/drive/imageset/<version>/`, `cache/oc-mirror/<version>/`, and `cache/checksums/*-<version>-*`. It also needs its checksums in `openshift_pin_checksums` and an imageset file `collections/drive_builder/roles/btb/files/<version>/ocp-isc.yaml` (the play stops before downloading when either is missing). The old version's directories stay in place. Nothing in fetch deletes them.
- A new image version changes the pulled reference. Its digest must be in `manifest/image-digests.txt` (run `./btb -i <inventory> site.yml` and review). The stamp then no longer matches, and that archive is deleted and pulled again. Images whose references did not change are kept.
- A new host collection version is downloaded. Older tarballs are deleted.
- A new `rhel_version` or DVD filename needs a new DVD, and the cached ISO is rebuilt because the path, size, or time no longer matches.
- Changing `yum_repos` entries or `dest` paths starts those repositories from zero.

## Practical guidance

### What to keep between runs

- `cache/` is the builder's work area (gitignored). `cache/drive/` is the stage that assemble writes to the disk. Keep both. Losing `cache/drive/` re-downloads everything above. Losing the rest of `cache/` (everything but `drive/`) loses the stamps, the checksum files, and the oc-mirror cache, which costs time (archives are read again, oc-mirror starts over) but not the staged files.
- `cache/archive-checks/`, `cache/oc-mirror/`, `cache/checksums/`, `cache/rhel-dvd.verified.iso` and `.stamp`, and the `<archive>.digest` files beside the tars are what make a rerun fast.
- `secrets/` and `manifest/image-digests.txt`. The digests file is what lets Red Hat images be verified, so a run on a different checkout needs it.

### Disk space

Budget for at least the measured items: EPEL, which is about 19.5 GiB as a full mirror and tens of MiB when trimmed, plus about 2 GB of OpenShift and RHCOS files, then the unmeasured imageset, image tars, and (with a certificate) BaseOS and AppStream, then a second copy of the DVD in `cache/rhel-dvd.verified.iso`. Measure your own: `du -sh cache/drive/* cache/*`.

### Forcing a refresh

Look first, then remove only what you name.

```bash
du -sh cache/drive/html/pub/repos/*        # what is there
ls cache/drive/html/pub/repos/epel/.btb-reposync-ok
```

- One repository: `rm cache/drive/html/pub/repos/epel/.btb-reposync-ok`. The next fetch keeps the staged RPMs, re-checks their signatures, and syncs only what is missing or changed. To start that repository from zero, delete its directory under `cache/drive/html/pub/repos/`.
- One download (client, ISO, RPM): delete that file. The next run downloads it. The signed checksum still has to match.
- One image archive: delete the tar and its `.digest` file, for example `rm cache/drive/html/pub/images/rhel9/redis-6.tar cache/drive/html/pub/images/rhel9/redis-6.tar.digest`.
- The imageset: `rm -r cache/drive/imageset/<version>`. Also delete `cache/oc-mirror/<version>` to discard the oc-mirror cache. Both together make oc-mirror start over.
- A built image: delete its tar and run the build play. Examples are `cache/drive/html/pub/images/ui/ocp-metal-ui-engine-bundle.tar` and `cache/drive/html/pub/images/hw-discovery/ipa-builder-image.tar`.
- Re-read archives that passed before: `rm -r cache/archive-checks`. This is cheap to be safe; it costs one read of each tar.
- The cached DVD: `rm cache/rhel-dvd.verified.iso cache/rhel-dvd.verified.stamp`.
- Everything: delete `cache/drive`. Do it only on purpose; it re-downloads all of the above.

### If the first run is interrupted

Nothing needs cleanup. Run the same command again.

- A finished `get_url` file is kept (its checksum matches). One that was being written is not left at the destination: `get_url` writes to a temporary file and moves it into place only when the download completes. The next run downloads that file again from the start. It does not resume a partial transfer.
- A repository with no valid marker keeps the packages it already downloaded. The next run removes only the RPMs that fail the signature check and downloads the rest.
- A short archive is detected by `check_archives.py`, deleted, and pulled again. Layers `podman` already stored are not downloaded again (podman behavior).
- oc-mirror retries up to three times, and its cache continues from where it was.
- Assemble stops before touching the disk when a staged archive or the DVD hash does not check.

I did not kill a transfer to test this. The behavior comes from the tasks and `get_url` itself.

### Without an entitlement certificate, and with the login skipped

- Without exactly one `*.pem` (not `*-key.pem`) in `/etc/pki/entitlement`, fetch makes no request to `cdn.redhat.com`. It prints that the repository is not synced and moves on. EPEL is still synced. Assemble then hardlinks the DVD's BaseOS and AppStream trees into those directories, unless a repository there already has `repodata`. The fetch is smaller, and the repositories on the drive are the DVD snapshot.
- When `./btb` skips the registry.redhat.io login, fetch pulls no `registry.redhat.io` image and does not run oc-mirror. Other pulls still happen when an archive is missing, from registries that need no login.
