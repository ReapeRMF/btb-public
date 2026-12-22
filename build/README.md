# Image builds

Author: ReapeRMF, assisted by AI.

This directory is the image build for Build the Builder. The connected laptop runs it. The installed host loads the archives from the drive and starts the containers. It does not build them.

| Directory | What it builds |
| --- | --- |
| `services/` | `localhost/bind:latest`, `localhost/dhcp:latest`, and `localhost/tftp:latest`. |
| `ipa-builder/` | `local/ipa-builder:latest`. |
| `hw-interrogator/` | The collector image recipe and the virtual-media ISO script. The image carries the discovery kernel. The host service writes the ISO. The collector application stays in the Ansible role. |

`./btb -i <your site hosts.yml> playbooks/build_images.yml` is the entry. It builds each authored image whose saved archive is missing or short, or whose build inputs changed since the archive was saved (`cache/build-inputs/<archive>.inputs`, `scripts/build_inputs.py`; the record stays in the builder's cache and is not copied to the drive). Otherwise it leaves a complete tar in place. The hw-interrogator build runs in that play. `./btb -i <your site hosts.yml> playbooks/build_discovery_image.yml` runs the same hw-interrogator build by itself. While connected, a missing IPA builder image is built from `ipa-builder/Containerfile`. `centos_stream_version` in `versions.yml` selects the IPA release (`stream9` is `9-stream`). A CentOS tree at `cache/centos-<version>` is used when its BaseOS and AppStream repodata are both present. Otherwise the connected builder downloads CentOS Stream packages. `cache/` is scratch for that build. It is not the payload. This play is not part of `site.yml`.

Quay, PostgreSQL, and Valkey are pulled, not built here.
