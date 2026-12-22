# Pins

This directory is the repo-level default OpenShift version and the checksums that go with it.

`versions.yml` holds the default release (`openshift_releases`) and the download checksums. `openshift_pin_checksums` maps a release to those checksums. The `4.20.36` entry aliases the top-level keys, so the hashes are stored once. `catalog.yml` holds the download locations that go with those versions.

`host_collections` is the only Ansible collection pin list. Each entry has a version, the sha256 of the Galaxy artifact, and the `requires_ansible` range from the collection. The drive builder copies those tarballs to `html/pub/ansible/collections`, and the kickstart installs them on the edge with `ansible-galaxy --offline`. The legacy connected seed (`seed_airgap_bundle.yml`) downloads the same list and fails closed on a digest mismatch. `deploy_airgap_bastion.yml` installs it on genesis only. `collections/edge_host/requirements.yml` uses the same versions for CI.

A site inventory `group_vars/all` may override the version. The drive builder loads these files as defaults only when the inventory did not set the key, then asserts that the effective OpenShift version already has a checksum entry in `openshift_pin_checksums`. An override with no pinned checksum fails closed.

`openshift_pin_checksums` only gates that check. The staged download pins and `imageset/4.20.36/` still come from the top-level keys. Adding a second release means those keys and that imageset path have to follow the selected version. The map entry alone does not retarget them.

`scripts/test_links.py` (the link test, `./btb -i site-example/inventory/hosts.yml site.yml`) and `scripts/versions.py` always read the files in this directory. They do not apply a site override of `openshift_releases`. Fetch and assemble use the effective release from the inventory.

`scripts/stage-version-pins.sh` copies `versions.yml` onto the drive as a regular file at `ansible/group_vars/all/versions.yml`.

`ipxe_version` selects the iPXE GitHub release. `ipxe_archive_url` is that tag's `ipxeboot.tar.gz`. The drive builder rebuilds the URL from `ipxe_version` and refuses a different one. The connected seed downloads that archive, checks `ipxe_archive_sha256`, stages `ipxe.pxe`, and keeps both UEFI archive members (`ipxeboot/x86_64/snponly.efi` and `ipxeboot/x86_64/ipxe.efi`). The edge copies the member chosen by `ipxe_efi_build` to `ipxe.efi` (default `snponly`). Set `ipxe_archive_mirror_url` to fetch the same archive from another URL. Leave it unset to use `ipxe_archive_url`. A file already at `ipxe_binaries/ipxeboot-<ipxe_version>.tar.gz` whose sha256 matches the pin is not downloaded. The archive and the extracted `ipxeboot/` tree stay in that payload directory, next to the staged `ipxe.pxe`. The seed does not write a flat `ipxe.efi`.

UEFI has two pinned members. The edge sets `ipxe_efi_build` per host or group in `host_vars` or `group_vars` and copies that member to `ipxe.efi`. The role default is `snponly`: `ipxeboot/x86_64/snponly.efi`, checked with `ipxe_efi_snponly_sha256`, using the firmware SNP driver. `full` is opt-in for a NIC or firmware where SNP misbehaves. It is `ipxeboot/x86_64/ipxe.efi`, checked with `ipxe_efi_full_sha256`, and uses iPXE's own NIC drivers. Switching the driver has caused boot failures. BIOS stays `ipxeboot/i386/ipxe.pxe`, staged as `ipxe.pxe` and checked with `ipxe_pxe_sha256`. An invalid `ipxe_efi_build` fails closed. DHCP still offers the staged names. The reason for the archive members is in `docs/adr/0002-ipxe-versioned-release-binaries.md`.

`packages.yml` is the one list of RPMs the build installs from the staged yum repositories: the kickstart `%packages` and `%post` installs, the Anaconda additions, the service VM kickstarts, the edge roles, and fetch's MariaDB staging. Trimmed reposync syncs only these and their dependency closure. `scripts/tests/test_package_list.py` fails when a role, play, or kickstart installs a package that is not listed. `btb_package_floors` names the oldest version to keep for a package. See `docs/reposync.md`.
