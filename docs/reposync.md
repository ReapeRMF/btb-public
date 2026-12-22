# Yum reposync: trimmed sets, signature keys, and resuming

Fetch mirrors EPEL, and the Red Hat CDN BaseOS and AppStream when the builder has an entitlement certificate, with `dnf reposync`. This page explains which packages are synced, which key each package is checked against, why fetch needs no root for that, and what happens when a sync stops partway.

## Trimmed and full mode

`btb_reposync_mode` is `trimmed` by default. Fetch then syncs only the packages the build installs and their full dependency closure, instead of a whole mirror. `btb_reposync_mode: full` mirrors whole repositories, as before.

### What is kept

1. The roots are every list in `btb_packages` (`pins/packages.yml`) plus the inventory's `btb_packages_extra`. `scripts/tests/test_package_list.py` scans `payload/ks.cfg`, the service VM kickstarts, the edge roles and playbooks, and fetch's MariaDB staging, and fails when one of them installs a package that is not listed.
2. `scripts/repo_trim.py select` runs in the pinned UBI9 image (RHEL 9 dnf, whatever dnf the builder has) and reads repository metadata only. It resolves each source as its own install: every `btb_packages` key (kickstart, edge_roles, extra_roles, and so on) and `btb_packages_extra` is one transaction in an empty private installroot, with weak dependencies, the way that host installs it. Each source installs on a different host, and dnf can choose a different provider for a virtual requirement (an `mta`, a `config()` capability) when a source installs alone than when the whole list is resolved together. The union of those transactions is the seed, so the trim keeps whatever any one source needs on its own.
3. It then walks the requirements of every kept package until nothing new is added, so every kept package's requirements are met by kept packages.
4. Versions: only the newest version of each package is kept. A floor in `btb_package_floors` (`name: "[epoch:]version[-release]"`) keeps that version through the newest. Each kept version's versioned requirements (`foo >= 2.0`) set a floor on `foo` at the lowest version that satisfies it, and that repeats down the chain. Unversioned requirements add no floor.
5. Each repository gets `cache/trim/selection/<repo id>.include`. Reposync gets it as `includepkgs=`, so only those packages are downloaded and counted. `<repo id>.reasons` says why each package is kept.

Without an entitlement certificate, BaseOS and AppStream still come whole from the DVD at assemble. The selection then reads the DVD's repodata (copied out with `xorriso`) so EPEL's RHEL dependencies resolve, and only EPEL is trimmed.

### Metadata and integrity

A trimmed repository's metadata is rebuilt with `createrepo_c --general-compress-type=gz`, with the upstream comps groups when the repository has them, and `modifyrepo_c` adds AppStream's `modules.yaml` back. The signature checks do not change: `--gpgcheck` against the private keyring, `rpmkeys --checksig` in the resume prune and in `scripts/check-staged-repos.sh`. The published-count assert compares the staged count with the selection, and refuses a selection that the repository no longer publishes in full. `.btb-reposync-set` records the mode and the selection's sha256. When either changes, the marker no longer counts and the next sync runs with `--delete`, so a former full mirror is pruned in place, keeping the packages that are still wanted. Before that sync fetch prints how many of the already staged RPMs it will prune (`mode=trimmed will prune N of the M RPMs already staged ...`), so a flip from a 20 to 200 GiB mirror is never silent.

### Exact pins

`btb_package_exact` in `pins/packages.yml` pins a package to one version. Today it is `ansible-core: "2.14.18"`, the edge version. Only that version is kept (every release of 2.14.18), never a newer one. The pinned package's own Python dependencies, meaning the interpreter it requires and its Python modules, are kept at the one version dnf resolves for the pinned package, not with newer versions on top. The interpreter is whichever one the pinned RPM requires: the stand-in CentOS Stream 9 ansible-core 2.14.18 requires `python(abi) = 3.9` and `/usr/bin/python3`, which `python3` 3.9 provides. A rebuilt RHEL 9.2+ ansible-core that requires python3.11 is followed the same way, because the selection reads the RPM's Requires and does not assume an interpreter. Everything else keeps the general rule: newest, or floor..newest when `btb_package_floors` names it.

### Closure check

After the sync, `scripts/repo_trim.py closure` runs in the same image with `--network none` and only the staged repositories. It dry-runs an install of every root and checks that every staged package's requirements are met by staged packages. The install dry run is per source, and it reports each source (`source edge_roles: ok, 1180 packages ...`), so a failure names the source that cannot install. Any problem fails fetch with the source, the package and the missing requirement. In full mode only the install dry run runs.

This is a fresh-install check. It does not simulate the `dnf update` that `configure.sh` runs on the DVD-installed set, so a package whose DVD version is older than the staged one is covered only by the "newest version of every installed package" rule above, not proved here.

### Pinned-package install test

After the closure check, `scripts/ansible-closure-check.sh` resolves an install of each exactly pinned package against only the staged repositories (and the DVD for a repository fetch does not sync). It copies just those RPMs into `cache/trim/ansible-closure-rpms`, installs them into an empty installroot in a throwaway UBI9 container (`--network none`), and runs `ansible --version` and a trivial localhost play (`ansible.builtin.ping`). Fetch fails if the install fails, the play fails, or the installed ansible-core version is not the pin.

### Optional packages that are not staged

`btb_packages_optional` lists packages the build tolerates losing (`ntfs-3g`, which `ks.cfg` already treats as a warning). An optional package that no repository has, or whose dependencies cannot be met, is dropped, and that is never quiet:

- Every dropped package is a real Ansible `[WARNING]`, right after the selection and again at the end of fetch. The warning names the sources that need it, the reason, and the note from `btb_packages_optional_notes`.
- `cache/trim/skipped-optional.txt` lists them, one tab separated line per package (name, sources, reason, note). It is rewritten on every run, so an empty file means nothing was dropped.

The configurator role (`ocp_cluster_configurator`) is optional and off by default (`ocp_cluster_configurator_enabled: false`). When it is on, it uses the built-in `python3 -m venv` for the collector venv: the venv module and the pip wheels are in BaseOS through `python3-libs`. It skips that step when the configurator RPM already shipped a venv with `bin/gunicorn`. It stops with a message naming `python3-virtualenv` if the RPM's requirements or scriptlets need virtualenv. `python3-virtualenv` is in no package list, and CodeReady Builder is not synced.

### Turning the checks off

`btb_reposync_closure_check: true` (the default) runs the closure check, the pinned-package install test and the size report after the sync. Set it to `false` to skip all three, for example on a repeat run of a full mirror where only the download matters. The selection, the download and every signature and checksum check run either way.

### Sizes

At the end, fetch prints a table per repository: the size of the whole repository from its metadata (estimated) and the size staged on disk (measured), in GiB (2^30 bytes) like `drive-size-report.py`.

For the whole drive stage, `python3 scripts/drive-size-report.py cache/drive [--dvd ISO] [--json]` prints a read-only, du-based report by component: RPM repos (one row per repository), container images, the oc-mirror imageset, ISOs/DVD, binaries/tools, and other. Missing paths are printed as "missing".

### Adding a package

- The build installs it: add it to the list in `pins/packages.yml` under the source that installs it. The package-list test tells you when you forgot.
- One site needs it: set `btb_packages_extra: [name]` in the inventory.
- It must keep an older version: add `name: "version"` to `btb_package_floors`.

The next fetch sees a new selection and syncs only the difference.

## The signing keyring

`dnf reposync --gpgcheck` checks every downloaded package against the rpm database under `--installroot`, which is `/` by default. It does not import the `gpgkey=` file named in the repo definition. dnf5 reports a package whose key is not in that database as `No corresponding key was found.` and deletes it. dnf4 reports `Public key for <package> is not installed`.

Before this change, fetch passed no `--installroot`, so EPEL packages were checked against the builder's own rpm database. A Fedora or RHEL builder does not have the EPEL 9 key there unless someone imported it as root, so every EPEL package failed. Running as root does not help, because nothing imports the key. That was the metal-test failure.

Fetch now builds one private keyring per repository:

1. `scripts/require_pinned_key.py` checks that the vendored key's primary fingerprint is the pin (`epel-9` is `FF8AD1344597106ECE813B918A3872BF3228467C`, `redhat-release-2` is `567E347AD0044ADE55BA8A5F199E2F91FD431D51`).
2. `scripts/reposync-keyring.sh` rebuilds `cache/reposync-keyring/<repo id>` (`tasks/reposync_keyring.yml`), imports only that key with `rpmkeys --root`, and checks that the keyring now holds exactly that one key.
3. `dnf reposync --gpgcheck --installroot cache/reposync-keyring/<repo id>` checks each package against that keyring.

The keyring belongs to the operator, so no step needs sudo, and the host rpm database is never changed. It trusts only the one pinned key for that repository, which is stricter than the host database: a package signed by some other key the host trusts is rejected. The directory is scratch, holding the keyring and dnf's metadata cache for the installroot, never packages. It is rebuilt on every run.

`tasks/reposync_keyring.yml` is the reusable task file for step 2. Its inputs are `btb_reposync_keyring_file` (the vendored key), `btb_reposync_keyring_pin` (`epel-9` or `redhat-release-2`), and `btb_reposync_keyring_name` (usually the repo id). It sets `btb_reposync_keyring_dir`, which is `{{ cache_dir }}/reposync-keyring/<name>`. Another play can include it and pass `--installroot {{ btb_reposync_keyring_dir }}` to dnf. In `reposync.yml`, this task runs only when the repo's completion marker is not valid. A repo that is already complete is skipped without rpm or rpmkeys, the same as before.

Before the rebuild removes the old keyring, the script resolves the parent directory with `pwd -P` and requires its real name to be `reposync-keyring`. It rejects a last part that is empty, `.`, `..`, or anything other than a plain id (`[A-Za-z0-9._-]+`). It also refuses a symlinked `reposync-keyring` parent and a symlink in place of the keyring. So a path such as `.../reposync-keyring/x/../../../other` or a symlinked parent can't make the rebuild remove something else.

Step 2 is the preflight. It runs before `dnf repoquery` and before any download, and it fails with `Reposync key preflight failed: ...` when the key file is missing or empty, is not the pinned key, cannot be imported, or does not end up as the only key in the keyring.

dnf4 prints `Unable to detect release version` inside the private installroot. The repository URLs in `pins/catalog.yml` do not use `$releasever`, so the warning is harmless.

## Resuming a sync

A repository is done when `.btb-reposync-ok` holds `packages=N` and `N` still equals the number of staged RPMs. Fetch then skips it.

Otherwise:

- Fetch keeps the staged packages and drops only the stale marker.
- `scripts/prune-unverified-rpms.sh` checks each staged RPM with `rpmkeys --checksig` against the same keyring. It removes only the files whose status is not exactly `digests signatures OK`, such as a truncated download or a package signed by another key. Each removal is printed as `Removed <path>: <status>` and appended to `cache/reposync-removed/<repo id>.log`.
- `dnf reposync --gpgcheck --delete` skips packages that are already present and match the repository metadata, downloads the missing ones, re-downloads any file whose checksum does not match, and deletes RPMs the repository no longer publishes.
- The published-count assert runs, and the marker is written only when the staged count equals the published count.
- The published count comes from
  `dnf repoquery --queryformat '%{name}-%{epoch}:%{version}-%{release}.%{arch}\n'`.
  Only non-empty lines are counted, because dnf4 prints a blank line
  between packages. The earlier `%{nevra}` is not a query tag: dnf5
  prints it literally with no newline (counted as 1) and dnf4 fails.
  If the list is empty, or a line still holds a literal `%{`, fetch
  stops before the download with "Could not count the packages that
  <repo> publishes". Both sides count RPM files: the staged side counts
  every `*.rpm` under the repository directory, and EPEL, EPEL Next,
  and the CDN binary repositories publish no source RPMs in that
  metadata.

So an interrupted EPEL sync continues from where it stopped. Assemble still runs `scripts/check-staged-repos.sh` on every marked repository, which is unchanged.

To force a full re-sync of one repository, delete its directory under `cache/drive/html/pub/repos/`. To force only a re-check, delete its `.btb-reposync-ok`.

## How this was checked

On Fedora 45 (dnf5 5.4.9, rpm 6.1.0) and CentOS Stream 9 (dnf 4.14, rpm 4.16), as a non-root user, against a local repository built from current EPEL 9 packages:

- The old invocation fails every package: dnf5 `No corresponding key was found.`, dnf4 `Public key ... is not installed`. The same happens as root.
- With the private keyring as `--installroot`, every package passes, the host keyring is unchanged, and a rerun after one file was damaged downloads only that file.
- `--delete` removes an RPM the repository does not publish.

The vendored `RPM-GPG-KEY-EPEL-9` is byte-identical to `https://dl.fedoraproject.org/pub/epel/RPM-GPG-KEY-EPEL-9`, and sampled EPEL 9 packages from 2022 to 2026 are all signed with key ID `8a3872bf3228467c`, which is that key.

The trimmed mode was checked as a non-root user against CentOS Stream 9 BaseOS and AppStream and EPEL 9, a stand-in for the RHEL CDN:

- Selection (69 roots, about 10 s): BaseOS keeps 574 of 4909 packages (1.1 of 7.7 GiB), AppStream 866 of 21200 (1.2 of 49.3 GiB), EPEL 10 of 26838 (0.04 of 19.5 GiB). About 2.4 GiB staged instead of about 76.5 GiB for those three mirrors.
- The Fedora 45 dnf5 reposync with `--gpgcheck` and the private keyring staged exactly the selected counts, and the rebuilt AppStream metadata carries `modules.yaml`.
- The closure check passed offline. Separately, `dnf install --assumeno` of all roots against only the staged repositories resolved 1444 packages. Removing `python3-rsa` from the staged EPEL made the closure check fail on `python3-google-auth`.
- Floors `cockpit: "368"` and `ansible-core: "1:2.14.18-4.el9"` kept cockpit 368 through 372 and ansible-core -4 through -6, and set a floor on `python3-resolvelib` from ansible-core's requirement.
