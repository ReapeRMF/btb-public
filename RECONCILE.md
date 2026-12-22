# Build the Builder reconciliation list

Author: ReapeRMF, assisted by AI.

This is the work Build the Builder still covers with a copy, a previously saved image, or a skip. Close the items here later. Writing this list does not change the builder, and it does not update a drive that is already ejected.

Closed work stays off this list. That includes the offline collection requirements file, the archive read-through, and the boot-time rewrite of roles and image names. Those edits now live in `collections/edge_host` and in `collections/edge_host/group_vars/all/edge_vars.yaml`. The kickstart copies those files. It does not patch them on each boot.

Registry archives other than the imageset are on the stage. Fetch leaves a tar in place when that tar already reads through to the last byte. Quay, Clair, PostgreSQL, Valkey, redis-6, postgresql-15, Semaphore, and MariaDB are in that set. The imageset is the archive that was copied from the Lexar.

## OpenShift 4.20.36 imageset

Current: `cache/drive/imageset/4.20.36/mirror_000001.tar` is the Lexar archive. It is 124922673664 bytes, last modified 2026-11-04, and it compared equal to the stick. The 2026-11-11 in-place OEMDRV write left that file at the same size. Kickstart `%post` copies only `mirror_000001.tar` to `/var/ocp/4.20.36/` and does not copy `working-dir/`. `ocp-isc.yaml` is `collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml`. Assemble and refresh install it beside the tar. `working-dir/` is the 2026-11-09 oc-mirror attempt. That run did not replace the tar.

The task that should produce the archive is `roles/btb/tasks/imageset.yml`. It runs oc-mirror v2 inside `registry.access.redhat.com/ubi9/ubi:latest` and writes `imageset/<version>/`. Fetch does not treat an existing `mirror_000001.tar` as finished, so the next fetch runs oc-mirror into the same directory.

Blocked on the pull secret. `secrets/pull-secret.json` is rejected for `quay.io/openshift-release-dev/ocp-v4.0-art-dev`. The public release tag `ocp-release:4.20.36-x86_64` is not the part that fails. Do not retry this file. A replacement comes from the Red Hat console, OpenShift downloads, Pull secret. Do not paste it into chat, and do not overwrite the file until a probe of the release manifest and the operator index succeeds.

Close: a working cluster pull secret, then fetch produces `mirror_000001.tar`. Leave the Lexar copy out of `reference/old-edge/`.

## Custom RPMs

Current: assemble copies `reference/old-edge/ocp-rpms/` onto `ocp-rpms/`. That directory holds the four October RPMs and `reinstall_ocp_rpms.sh`. The kickstart does not install them. It extracts `legacy-configurator-data` into `/var/ocp-config`. The role, playbook, and extra_roles RPMs stay in `/var/apps/ocp-rpms` for a manual install:

```bash
dnf install -y /var/apps/ocp-rpms/legacy-ansible-roles*.rpm \
  /var/apps/ocp-rpms/legacy-ansible-playbooks*.rpm \
  /var/apps/ocp-rpms/extra-site-ansible-roles*.rpm
```

Those RPMs install their tree under `/etc/ansible/playbooks/ocp/` and `/etc/ansible/roles`. The automatic script uses `/var/lib/edge-ansible/playbooks/edge-mirror-registry.yaml` from `collections/edge_host` and does not install those RPMs. The stored Quay role publishes `80:8080` and `443:8443`, PostgreSQL `5432:5432`, and Valkey `6379:6379`. A manual RPM install is the October tree, and it uses the same publish list. `playbooks/build_rpms.yml` copies the Ansible checkout to `cache/drive/ansible` and copies `airgap-deploy-bundle.sh`. It does not run rpmbuild, and that cache directory is not the drive payload. `scripts/build-ocp-rpms.sh` still exits 2. The specs in the Ansible tree do not match those four NEVRAs, and the script stops before rpmbuild even when they do. No play calls the script.

`legacy-configurator-data` stays a copied one-off. It is profile YAML, two templates, and Quay TLS material. Do not build that RPM. Kickstart extracts it. The prepared `edge_vars.yaml` is copied over that profile.

Close: leave the three Ansible RPMs as the manual path. Building them is not required for the automatic install.

## BaseOS and AppStream

Current: `cache/drive/html/pub/repos/rhel-9-for-x86_64-baseos-rpms` and `rhel-9-for-x86_64-appstream-rpms` are empty. `/etc/pki/entitlement` is empty, so fetch skips the CDN sync for those two repositories. Assemble hardlinks the RHEL 9.8 DVD `BaseOS` and `AppStream` trees into those directory names on the mounted OEMDRV. `DVD-SNAPSHOT.txt` records that snapshot. EPEL is a real reposync and its `repomd.xml` is in the cache.

`manifest/repos/` records the Lexar package lists. Fetch syncs current repositories and does not enforce those lists.

The Binary DVD remains the installer source. Red Hat publishes no anonymous URL for it. That part is already the intended path.

Close: one entitlement certificate in `/etc/pki/entitlement`, then fetch reposyncs CDN BaseOS and AppStream into the cache and assemble uses those trees.

## Airgap UI image

Current: `localhost/ocp-metal-ui-engine:latest` is six days old. `cache/drive/html/pub/images/ui/ocp-metal-ui-engine-bundle.tar` is a save of that image from 2026-11-09 14:47. `playbooks/build_images.yml` rebuilds it from `../airgap-ui` through `airgap-build-bundle.sh`. npm 10.9.8 is installed on this machine. The saved image vaults the pull secret that was current when it was built. Rebuilding now vaults `secrets/pull-secret.json` again, which is the same rejected credential.

Close: rebuild the UI from the current tree when that tree is what the drive should ship. Pair that with the imageset item when the vaulted secret should be a pull secret the cluster install can use online.

## IPA builder archive

Current: `local/ipa-builder:latest` is loaded. `html/pub/images/hw-discovery/ipa-builder-image.tar` is not on the stage. `build_images.yml` is the task that saves it. The hw-interrogator image is on the stage, and kickstart enables that service. The install does not load the IPA builder.

Close: run the save in `build_images.yml` when that archive should ride on the drive.

## Semaphore and MariaDB

Current: `html/pub/images/semaphore/semaphore.tar` and `html/pub/images/mariadb/mariadb.tar` are on the stage. Nothing starts those containers. The edge play installs the host RPMs after Apache and before DNS. `semaphore-mariadb.service` is left disabled. MariaDB requires `ansible.mysql` 4.2.1, and `configure.sh` installs that staged tarball for the play. The edge role stages `semaphore-backup-edge.json` into `/var/apps/semaphore/backup` before Semaphore restores the project, the same way the Lexar role does. The airgap UI and its PostgreSQL are the later replacement. Whether Semaphore keeps running beside the UI after that replacement is still open.

The Semaphore community RPM is already a builder download. `roles/btb/tasks/fetch.yml` saves it at `html/pub/semaphoreui/semaphore/releases/download/v2.18.12/semaphore_community_2.18.12_linux_amd64.rpm`. Its only dependency is `git`. Do not copy that RPM by hand.

MariaDB had no download of its own. The packages were only inside the DVD AppStream tree, and the first-boot unit asked dnf for `mariadb` and `mariadb-server` before `configure.sh` wrote the local repo files. dnf then reported that those packages were not available. `scripts/stage-mariadb.py` now stages the non-modular 10.5 set into `html/pub/rpms/mariadb` from the synced AppStream tree, or from the RHEL Binary DVD when that tree is absent. Fetch and assemble both run it. The role installs those files and points dnf at the local BaseOS and AppStream repositories for the rest of the dependency set. Do not copy those RPMs by hand. The cache stage has them. On 2026-11-11 the role files and `html/pub/rpms/mariadb` were copied onto Inland OEMDRV. The Quay task on that volume already matched the source. ks.cfg stayed 81126 bytes. The boot files were not written. The installed host does not have this until it is reinstalled from that drive.

Close: write the container roles and have the edge play start them, or stop staging the archives once the UI replacement is in place.

## Disk write on this workstation

Current: `./btb -i <your site hosts.yml> playbooks/assemble_drive.yml` names the disk with `target_device`, refuses the disk that holds `/`, warns that the disk will be erased, and waits for `yes`. `scripts/as-root.sh` then runs `scripts/assemble-drive.sh` once. Passwordless sudo is used when it works. Otherwise one pkexec prompt is used. `syslinux` and `syslinux-nonlinux` have to already be installed. That command checks the DVD checksum, writes the disk, hardlinks the DVD repositories while OEMDRV is mounted, and unmounts. Progress is written to `cache/assemble.log`. `sudo -n` still fails for this login. Ansible become is not used for the write. `dvd_repos.yml` has been removed.

Close: the documented play can write the USB on this machine.

## Kickstart template and the drive file

Current: `secrets/ks.cfg.working` is a stored drive file. `payload/ks.cfg` is the kickstart assemble writes. It prompts for the shared password and has no `@@` placeholders. Both the stored file and the kickstart extract the configurator profile, copy the edited Ansible tree to `/var/lib/edge-ansible`, and run the edge play with host `ansible-playbook -c local`. The drive file runs `/usr/local/sbin/edge-configure-console.sh` on tty1 (`StandardOutput=tty`, `TTYReset=yes`) and `edge-graphical.service` starts `graphical.target` after that unit succeeds. The template's `edge-configure.service` runs `/root/configure.sh` directly and does not install the tty1 wrapper or `edge-graphical.service`. A full merge waits until a boot of that stick is proven. Editing these documents does not change the ejected stick. A host installed from the earlier script still has that older `/root/configure.sh` until it is reinstalled.

The stored Lexar `ks.cfg` under `reference/old-edge/` still starts the old collector and discovery scripts. That stick stays the reference. Do not write `payload/ks.cfg` onto it.

Close: one kickstart tree. The template gains the drive file's first-boot console behavior, and the drive file is regenerated from the template when the next stick is written.

## Podman archives are in the document root

The document root is for HTTP clients. The discovery ISO is published there because an iLO mounts `http://<host>:8080/pub/discovery/hw-discovery.iso`. OpenShift and RHCOS files are published there because the profile downloads them over HTTP.

The install media still carries the archives under `html/pub/images/` so the kickstart can read them. On the installed host, `%post` copies Quay, PostgreSQL, Valkey, BIND, DHCP, and TFTP to `/var/lib/edge-images/` and deletes every `*.tar` under `/var/www/html/pub/images/`. The prepared profile loads the three registry archives from `/var/lib/edge-images`. `configure.sh` runs `podman load` on all six before the edge play. The UI and interrogator tars are copied to `/var/lib` and are included in that delete. The discovery ISO stays in the document root.

Close: the media tree itself stops using `html/pub/images/` as the place those tars are stored. The installed host no longer publishes them.

## Drive layout docs

`payload/README.md` and `payload/RUN-UI-AND-COLLECTOR.md` describe this kickstart: the extracted tree, `hw-interrogator.service`, `file://` repositories, and the first-boot console. `handoff/` is not on this drive. Port 8088 is not this install. The RHEL 9.8 DVD package `ansible-core-2.14.18` includes `systemd_service.py`. The first-boot script runs the edge play with that host package. Existing docs already have an author line. Do not add another.

## Clair configure task and the automation-hub play

These are not part of the edge install. The baked edge vars have no scanner, so the edge play skips Clair. `configure.sh` does not run `automation-hub.yaml`.

Current: `roles/ocp_imageset_clair/tasks/main.yaml` imports `configure-clair.yaml`. That file is absent from the git tree and from the playbook RPM. The Clair image tars are on the stage. `legacy-ansible-playbooks/playbooks/automation-hub.yaml` names the role `ocp_infra_automation_hub`. That role is not in the tree and is not in the RPM.

Close: add `configure-clair.yaml` before a profile with a scanner is installed. Add the automation-hub role, or drop that play, before anything runs it.

## Site defaults from the builder

Defaults are defined, and input overwrites them. `payload/site.env` is that default. The kickstart interview shows it. Enter keeps a field. A typed answer replaces that field. The installed host and `apply-site.sh` use the values after the overwrite. The file on the drive stays the default for the next install.

Later, those defaults are filled when the drive is built, from the builder's Ansible inventory together with its group vars and host vars. That fill writes the defaults only. It does not remove the interview. That is the same job as a profile, and it belongs on the builder. Profiles do not belong on the edge. Do not add a configurator profile to the edge host to do this. `payload/site.env` is still written by hand until that fill exists.

## Left as decided

These are choices, not open substitutions.

- There is no seed host. The `ocp_infra_seed_node` role and `playbooks/seed.yaml` are removed. `playbooks/seed_airgap_bundle.yml`, the yum reposync plays, `host_vars/seed.yaml`, and `build/services/seed_build-services.sh` stay, because the image build and the yum role still use them.
- Do not edit `~/ansible`. Do not edit profiles legacy-profile, legacy-profile, or baremetal. Do not edit `~/git-repos/ansible` to patch this install. The image build still reads that checkout. `collections/edge_host` is the drive copy.
- `pins/versions.yml` stays on the concrete testing pins, including OpenShift 4.20.36. Role defaults stay as they are until a change to `latest` is asked for.
- `legacy-configurator-data` is copied, not built.
- Iron Bank `redis6-alpine` is not pulled. Quay's cache is Valkey. The staged `redis-6` tar is not started. The prepared profile has no `redis6-alpine` entry.
- The edge play applies the TFTP container `localhost/tftp:latest` as root. It listens on the interview address, UDP 69. Image checks go through `edge-user-podman` with no `EDGE_PODMAN_USER`. The unit itself stays `/usr/bin/podman`. The `tftp-server` RPM stays removed. TFTP serves the iPXE binaries. It does not publish the RHEL 9.7 kernel unless `tftp_publish_rhel97` is true.
- `~/present` is a workstation demo.
- The drive has to match the Lexar in function. It does not have to match byte for byte.
- When a VLAN is set, the static address is on the VLAN interface. The parent NIC is not given `--noipv4`, so it can still take a DHCP lease. A second network command for that same NIC is a duplicate device. With no VLAN, the static address is on the chosen NIC and the profile defines no VLAN connection. The VLAN yes or no is asked before the other network fields. no overrides the VLAN in `site.env`. The committed example is `192.0.2.10/24` on VLAN 1, name `edge.example.internal`. A real `payload/site.env` is gitignored.
- `configure.sh` is not run in Anaconda `%post`. On the drive file, first boot shows it on tty1. The graphical target is set only after the play succeeds and the vault file is shredded. A failed run does not write `/var/lib/edge-configure.done`, so the next boot retries, and the machine stays on a text login. `TTYReset=yes` clears that screen when `edge-configure.service` exits. The script output is not saved. A manual `/root/configure.sh` does not update `ExecMainStatus`. The unit description is "Configure edge DNS, DHCP, and Quay". A failed status that repeats that sentence is the unit, not the step that failed.
- Package installs use `file:///var/www/html/pub/repos/`. A failed httpd restart is a warning. dnf does not need httpd. httpd still listens on 8080.
- `/var/www/html` holds what a client fetches over HTTP. Podman archives are not that. The discovery ISO stays on port 8080. On the installed host the container tars live under `/var/lib/edge-images` and `/var/lib`.
- The services for this install are httpd on 8080, the UI on 3003, hw-interrogator on 5000, the discovery ISO through httpd on 8080, Cockpit on 9090, SSH on 22, and the UI database on `127.0.0.1:5433`. `configure.sh` also opens 80/tcp, 443/tcp, 53/tcp, 53/udp, 67/udp, 69/udp, 123/udp, 5432/tcp, and 6379/tcp, and it reloads firewalld after each one. That second list is what the script opens today. Port 8088 is absent from this install. Reload firewalld immediately after each rule that is added. The stored roles do that. Do not add a Podman `host-gateway` mapping.
- The `metal-ui` role default `_ocp_infra_metal_ui_port` is 8080. This kickstart does not start the UI from that role. The UI unit in `configure.sh` listens on 3003.
