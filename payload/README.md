# Boot drive

Author: ReapeRMF, assisted by AI.

This disk is a bootable Red Hat Enterprise Linux 9.8 installer and the payload that install copies onto the new host. Both jobs use the same two partitions.

The machine this drive installs is a different disk, with its own partition layout. That layout is in `ks.cfg` on this drive and is summarized at the end of this document. It is not the layout of the boot drive.

`automation/make-boot-drive.sh` builds an older layout: a large FAT32 volume named `OCP_INSTALL` and a small ext4 volume named `OEMDRV` that holds only `ks.cfg`. That script does not build the drive described here. The kickstart and GRUB files under `automation/ks/` still point stage2 at `LABEL=OCP_INSTALL`. The files that match this drive are the ones on the drive.

## Why the disk has two partitions

UEFI firmware boots an EFI System Partition. That partition is FAT32. The filesystem label is `ESP`.

Legacy BIOS uses that same FAT32 partition. Syslinux is installed on it, and the first 440 bytes of the disk are the syslinux GPT master boot record (`gptmbr.bin`). A separate BIOS boot partition is not used. A second FAT volume is not used.

The rest of the disk is one ext4 filesystem labeled `OEMDRV`. It holds the RHEL tree, `ks.cfg`, `html/`, `ocp-rpms/`, `ansible/`, and `profile/`. Anaconda loads `ks.cfg` from a filesystem labeled `OEMDRV` when the kernel command line does not set `inst.ks`. The label is on the ext4 filesystem, so the kickstart and the install tree are the same volume. The FAT32 filesystem is labeled `ESP` so the name `OEMDRV` exists once.

ext4 keeps file permissions. Scripts on this volume stay executable. A FAT volume would drop that bit.

`images/install.img` is about 1.2 GiB. It does not fit on the 1 GiB EFI System Partition. The boot menu tells Anaconda to read stage2 from `hd:LABEL=OEMDRV`. GRUB and syslinux load the kernel and initrd from the FAT32 partition. Anaconda loads the install image from the ext4 partition.

There is no LVM on the boot drive. `OEMDRV` is the last partition. Copying the drive onto a larger disk is a partition copy followed by `resize2fs` on that filesystem. No volume group has to be activated to read the installer or the payload.

The previous Lexar layout had a third partition named `ARTIFACTS`. It was empty. It is not part of this layout.

## Partition table

GPT. The first partition starts at 1 MiB. On a disk with 512-byte logical sectors that is LBA 2048. The Lexar SSD NS100 2TB uses 512-byte logical sectors and 4096-byte physical sectors.

| Order | Size | Filesystem | Label | GPT name | GPT type GUID | Attribute |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 GiB | FAT32 | ESP | ESP | `C12A7328-F81F-11D2-BA4B-00A0C93EC93B` | legacy BIOS bootable (bit 2) |
| 2 | the rest of the disk | ext4 | OEMDRV | OEMDRV | `0FC63DAF-8483-4772-8E79-3D69D8477DE4` | none |

The legacy BIOS bootable attribute shows up as `PARTFLAGS` `0x4` in `lsblk`.

Device names change from one plug to the next. Identify the disk by its model before writing. At the last check the Lexar was `/dev/sda` and an Apricorn was `/dev/sdb`. The Apricorn is a different disk: `DATA` (ext4) and `OCP_INSTALL` (FAT32). This procedure does not change it.

## How the drive boots

### UEFI

Firmware reads `EFI/BOOT/BOOTX64.EFI` from the FAT32 partition. That file starts GRUB. The menu is `EFI/BOOT/grub.cfg` on the same partition.

The default entry is entry 0. The timeout is 10 seconds.

```
set default="0"
set timeout=10
```

The default title is `Install Red Hat Enterprise Linux 9.8 in FIPS mode (Automated Edge Deployment)`.

Before the entries, GRUB loads `part_gpt`, `fat`, and `ext2`, then runs `search --no-floppy --set=root --file /images/pxeboot/vmlinuz`. The kernel and initrd are on the FAT32 partition and on the OEMDRV partition. The search uses the first copy it can read, so the menu does not depend on GRUB already calling that disk `hd0,gpt1`.

All three entries load that kernel and initrd:

- `/images/pxeboot/vmlinuz`
- `/images/pxeboot/initrd.img`

All three set `inst.stage2=hd:LABEL=OEMDRV`. None of them set `inst.ks`.

| Entry | Extra kernel arguments |
| --- | --- |
| Automated Edge Deployment | `quiet fips=1 inst.stage2=hd:LABEL=OEMDRV rootdelay=15` |
| Manual | `quiet inst.stage2=hd:LABEL=OEMDRV` |
| Test this media | `rd.live.check quiet inst.stage2=hd:LABEL=OEMDRV rootdelay=15` |

### Legacy BIOS

The first 440 bytes of the disk are `gptmbr.bin` from `syslinux-nonlinux` 6.04. Those 440 bytes do not include the partition table. Bytes 446 through 509 stay the protective GPT partition entry. Bytes 510 and 511 stay `55 AA`. The protective partition type byte at offset 450 stays `EE`.

`gptmbr.bin` loads syslinux from the FAT32 partition. The BIOS bootable attribute on that partition is what points the master boot record at it. Syslinux reads `/isolinux/syslinux.cfg` and `/isolinux/ldlinux.sys`.

The menu uses `vesamenu.c32`. The default label is `automated`. The timeout is 100 tenths of a second, which is 10 seconds. The kernel path and the kernel arguments match the UEFI menu, including `inst.stage2=hd:LABEL=OEMDRV` and the absence of `inst.ks`.

`syslinux --install` may print `Hidden (2048) does not match sectors (63)`. The value that matters is the FAT hidden-sectors field at offset 28 of the FAT boot sector. On a 512-byte-sector disk whose partition starts at 1 MiB, that field is 2048. That matches the partition start. The OEM name in the FAT boot sector is `SYSLINUX`.

### After the kernel starts

Dracut uses `inst.stage2=hd:LABEL=OEMDRV` to mount the ext4 volume and load `images/install.img` from `.treeinfo`. The same label is how Anaconda finds `/ks.cfg` when the kernel command line does not set `inst.ks`. Dracut copies that file and unmounts the temporary mount.

That label is also Anaconda's automatic driver-disk label. Before udev settles, dracut mounts a volume named `OEMDRV` and looks for a driver-disk marker, `rhdd3`, and `rpms/<arch>`. This tree has neither. That scan is supposed to release the device so stage2 can mount it. `rootdelay=15` is the wait for the USB disk. `inst.wait_for_disks` is not set.

Dracut parses `ks.cfg` before `%pre` runs. `/tmp/repo-include`, `/tmp/network-include`, and `/tmp/storage-include` do not exist yet. Stage2 is already on the kernel command line. After the installer starts, `%pre` writes the three files. Anaconda reads `%include` after `%pre`. That is the supported order.

`%pre` writes the package source as:

```
harddrive --partition=${REPO_PART} --dir=/
```

`REPO_PART` is the kernel name of the partition labeled `OEMDRV`, from `/dev/disk/by-label/OEMDRV` or `blkid -L OEMDRV`, with `/dev/` removed. `--dir=/` is the root of that ext4 filesystem. `harddrive` accepts ext4. `%pre --erroronfail` stops the install when the script exits non-zero. The wipe of the chosen disk happens inside `%pre`, before Anaconda's own partitioning.

Both `%post` scripts use `set +e` and end with exit 0. Anaconda reboots after them even when the copy or `dnf` failed. On the installed system the logs are:

- `/root/kickstart-pre.log`
- `/root/rsync.log`
- `/root/kickstart-post.log`

## Where files are stored

### FAT32 volume, label ESP

Firmware and syslinux read this volume. `install.img` is not here.

| Path | Role |
| --- | --- |
| `EFI/BOOT/BOOTX64.EFI` | UEFI fallback boot loader |
| `EFI/BOOT/grubx64.efi` | GRUB |
| `EFI/BOOT/mmx64.efi` | GRUB MokManager companion from the RHEL tree |
| `EFI/BOOT/grub.cfg` | UEFI menu |
| `EFI/BOOT/fonts/` | GRUB font |
| `images/pxeboot/vmlinuz` | Kernel the menu loads |
| `images/pxeboot/initrd.img` | Initrd the menu loads |
| `isolinux/syslinux.cfg` | Legacy BIOS menu |
| `isolinux/ldlinux.sys` | Written by `syslinux --install`. Not part of the RHEL tree copy. |
| `isolinux/ldlinux.c32` | Syslinux core module |
| `isolinux/vesamenu.c32` | Menu module named by `syslinux.cfg` |
| `isolinux/libcom32.c32` | Module required by the menu |
| `isolinux/libutil.c32` | Module required by the menu |

`isolinux/` also contains `vmlinuz`, `initrd.img`, `isolinux.bin`, and `isolinux.cfg` because the RHEL `isolinux` directory was copied as a directory. The menu does not load those kernel paths. The menu kernel path is `/images/pxeboot/vmlinuz`.

### ext4 volume, label OEMDRV

This is the volume Anaconda searches because of the label. Sizes below are from the Lexar after the rebuild and will move as the tree changes.

| Path | About | Role |
| --- | --- | --- |
| `ks.cfg` | | Kickstart Anaconda loads |
| `.treeinfo` | | Tells Anaconda that stage2 is `images/install.img` and lists BaseOS and AppStream |
| `.discinfo` | | RHEL media id |
| `media.repo` | | Install media repo file |
| `EULA`, `GPL`, `RPM-GPG-KEY-redhat-release`, `RPM-GPG-KEY-redhat-beta` | | Stock media files |
| `extra_files.json` | | Stock media file |
| `images/install.img` | 1.2 GiB | Stage2 |
| `images/pxeboot/vmlinuz` | 15 MB | Same kernel as the ESP copy. Anaconda's tree metadata points here. |
| `images/pxeboot/initrd.img` | 216 MB | Same initrd as the ESP copy |
| `images/efiboot.img` | 7 MB | Stock image from the RHEL tree |
| `BaseOS/` | 1.6 GB | BaseOS repository, including the syslinux RPMs used to install the BIOS boot sector |
| `AppStream/` | 12 GB | AppStream repository |
| `html/` | 28 GB | Copied onto the installed host at `/var/www/html`, which is the document root. It holds the yum trees, the OpenShift files, and the discovery ISO. The podman archives are still inside `html/pub/images/` as well. |
| `ocp-rpms/` | 167 MB | October RPMs. The kickstart copies them to `/var/apps/ocp-rpms` and does not install them. It extracts `legacy-configurator-data` into `/var/ocp-config`. |
| `ansible/` | | Roles, playbooks, `ansible.cfg`, `hosts.yml`, `group_vars/`, and `host_vars/` for the host edge play. The kickstart copies that flat tree to `/var/lib/edge-ansible`. |
| `ansible/group_vars/all/edge_vars.yaml` | | Baked edge vars. The kickstart copies them with the Ansible tree. |
| `EFI/` | | The RHEL tree's EFI directory. UEFI firmware boots the copy on the ESP, because this volume is ext4. |
| `isolinux/` | | The RHEL tree's isolinux directory, including the same `syslinux.cfg` as the ESP. Legacy BIOS boots the ESP copy. |
| `boot/grub2/` | | Stock GRUB modules from the RHEL tree. BIOS boot on this drive is syslinux on the ESP. |
| `kickstart.ks.bak` | | Older kickstart kept beside the live `ks.cfg` |
| `lost+found/` | | ext4 directory. It remains owned by root. |

`EFI/BOOT/grub.cfg` and `isolinux/syslinux.cfg` on this volume match the copies on the ESP. Keep them matching when either menu changes. The running copies are the ones on the ESP.

### Payload the kickstart copies

`handoff/` is not on this drive. Port 8088 and the old discovery menu are not this install. `RUN-UI-AND-COLLECTOR.md` on this volume is the how-to for the installed host. The kickstart copies it to `/root/RUN-UI-AND-COLLECTOR.md` when the file is present.

| Path on OEMDRV | Installed path | Role |
| --- | --- | --- |
| `html/` | `/var/www/html` | Document root. Discovery ISO, OpenShift files, and the yum trees. The podman archives are still in this tree too. They are loaded by podman and are not supposed to be published. |
| `ocp-rpms/` | `/var/apps/ocp-rpms` | Four October RPMs. None are installed. `legacy-configurator-data` is extracted into `/var/ocp-config`. |
| `ansible/roles`, `ansible/playbooks`, `ansible/ansible.cfg`, `ansible/hosts.yml`, `ansible/group_vars`, `ansible/host_vars` | `/var/lib/edge-ansible` | Host edge play. `group_vars` and `host_vars` are at that root, not under `playbooks/`. |
| `ansible/group_vars/all/edge_vars.yaml` | `/var/lib/edge-ansible/group_vars/all/edge_vars.yaml` | Archive image tags and file storage paths |
| `html/pub/images/ui/` | `/var/lib/ocp-metal-ui/` | UI script and engine archive. Podman loads the copy under `/var/lib`. The `html/` copy is still published with the document root. |
| `html/pub/images/hw-interrogator/` | `/var/lib/hw-interrogator/` | Interrogator script, ISO publisher, and image tar. Podman loads the copy under `/var/lib`. The ISO written to `/var/www/html/pub/discovery/` is the file an iLO fetches. |

On the installed host, the UI listens on port 3003. `configure.sh` opens that port and starts `ocp-metal-ui.service` before the edge play. The unit file orders itself before `semaphore.service`. MariaDB and Semaphore are installed by `semaphore-mariadb.service`, not by the edge play. Whether Semaphore keeps running beside the UI after the UI replacement is still open. The UI listens on every address. `https://localhost:3003` and `https://127.0.0.1:3003` reach it. The Ansible workspace is `/var/lib/ocp-metal-ui/ansible-workspace`. hw-interrogator listens on port 5000, forwards reports to `https://127.0.0.1:3003` with the UI certificate, and publishes the virtual-media ISO through httpd on port 8080. The service user is `hwinterrogator`. Logging out does not stop the service. It keeps running, and starts again on the next boot, until `systemctl stop` is used. `systemctl disable --now` keeps it from coming back after a reboot. `configure.sh` gives the UI script and the hw-interrogator scripts the SELinux type `bin_t`, so systemd can execute them after `restorecon`. `ocp-metal-ui.service` sets `Delegate=yes`. When `airgap-deploy-bundle.sh` runs as root it does not use a rootless user namespace. A second start reuses the volume `ocp-metal-ui-data`. The container runs as uid 10001. That user owns the workspace, the certificate, and a copy of the vault file. The workstation UI is a different process and uses port 18080. None of these listen on this boot drive. Genesis, as an optional later bundle, is `playbooks/genesis` in the Ansible tree. This kickstart does not install or enable it.

## What ks.cfg does

`ks.cfg` is a text install. It reboots at the end, skips firstboot, and agrees to the EULA. The installed host keeps LVM for the operating system. `/var` grows and holds the copied repositories.

On a UEFI install, the last post sets the firmware's one-time next boot to the installed disk. It matches that disk's EFI system partition and passes the entry to `efibootmgr --bootnext`. The Lexar entry is left in the normal boot order. A legacy BIOS boot does not change the firmware boot device. Some machines still start the Lexar while it is plugged in. The NIC question appearing again means the firmware booted this drive.

There are three network prompts, then the disk, then the shared password. The network and disk prompts each wait 60 seconds. Enter keeps the default. An unrecognized NIC or disk answer also keeps the default and the install continues. There is no cancel. Progress stays in `/tmp/kickstart-pre.log`. The questions run on virtual terminal 8, because the installer screen does not deliver keystrokes to the script. The network question asks whether there is a VLAN before it shows the other fields. Enter or 60 seconds keeps the VLAN from `site.env`, and then those fields appear. no, n, or none overrides that default: the address goes on the NIC and no VLAN interface is defined. The id is not asked. yes or y then asks for an id from 0 through 4094. A bad answer on this first question is asked again. Enter on the id keeps the current id. After that answer, the screen shows the site values and waits. Enter accepts them. Typing `network`, `host`, `prefix`, `gateway`, `vlan`, `dns`, `hostname`, or `domain` changes that one value, then the same screen returns. `prefix` accepts a length such as `24` or a mask such as `255.255.255.0`. A later `vlan` change uses the same yes or no question. A bad answer there returns to the summary. `hostname` is the short name. Each NIC is one line, with carrier. Each eligible disk is one line, with its size. The disk question says that a 1 TB or larger drive is recommended. A smaller disk can still be chosen. Tree measurement is off. After the disk is chosen, the same console asks for the shared password with `read -rs` and a confirm step. It must be at least 12 characters and at most 72 bytes, and it must match the drive verifier. The value is not echoed and is not written to the pre log.

### Network

`%pre` brings physical Ethernet interfaces up, skips wireless and virtual devices, and chooses the first interface with carrier. If none has carrier, it uses the first physical interface. Carrier is sampled about 3 seconds after the links are brought up.

The network question runs first. `site.env` on this volume defines the defaults. `%pre` runs `apply-site.sh --print` for those values. Enter keeps a field. A typed answer replaces that field. The result is written to `/tmp/site.env` and becomes the kickstart `network` line: address, prefix, gateway, nameserver, VLAN, and full hostname. An empty VLAN leaves the address on the chosen NIC. That line has no `--vlanid` and no `--interfacename`, so no VLAN interface is defined. The installed host keeps that result as `/etc/genesis/site.env`. The `site.env` on the drive is left as the default. If the question does not run, the defaults are kept.

The NIC question then lists the physical NICs on virtual terminal 8, with carrier shown, and marks the default. Enter accepts it. A number or an interface name selects another NIC from that list. It does not change the address. The NIC question runs before the disk question.

`apply-site.sh` copies the accepted file into the baked group_vars: address, mask, gateway, nameserver, VLAN, NIC, short hostname, and `network.domain_name`. The edge play already builds the host name, the Quay name, and the DHCP domain from those variables. The domain is stored for later zone work. The zone text in the edge vars is not rewritten. The DHCP gateway uses `network.gateway_ipv4_ip`. The offered range stays `.80` through `.100`. The gateway and the nameserver are octets on `NET_ADDRESS`.

`site-example/site.env` is the committed site file. It is `192.0.2.10/24` on VLAN 1, gateway `192.0.2.1`, nameserver `192.0.2.10`, name `edge.example.internal`. Those are documentation values (TEST-NET-1), not a site. Copy it to `payload/site.env`, which is gitignored, and put the real values there. Assemble and refresh use `site.env` when it exists and the example otherwise, and they print a warning when they use the example. When a VLAN is set, the static address is the VLAN interface. The parent NIC is not given `--noipv4`, so it can still take a DHCP lease. A second network command for that same NIC is a duplicate device. When the answer is no, that answer overrides the site VLAN. The static address is on the chosen NIC and the profile defines no VLAN connection. That answer is taken before the other network fields.

| Setting | `site.env` | Example |
| --- | --- | --- |
| VLAN | `VLAN_ID` | 1 |
| Address | `NET_ADDRESS` + `HOST_OCTET` | 192.0.2.10 |
| Prefix | `NETMASK` | 255.255.255.0 |
| Gateway | `NET_ADDRESS` + `GATEWAY_OCTET` | 192.0.2.1 |
| Nameserver | `NET_ADDRESS` + `DNS_OCTET` | 192.0.2.10 |
| Hostname | `HOSTNAME` | `edge.example.internal` |
| Domain | `DOMAIN` | `example.internal` |

`DNS2_OCTET` is optional. When it is omitted, the second nameserver octet follows `GATEWAY_OCTET`. The example full name is `edge.example.internal`. The interview can replace the short hostname and the domain. The accepted full name is what kickstart configures. `configure.sh` writes `/etc/hosts` before the edge play, with this host's address, the short name, and the alias `genesis`. Quay calls that name, and the Quay Redis setting uses it too. DNS keeps the address record and adds a `genesis` alias after the play succeeds. With a VLAN set, the interface name is the parent plus the VLAN id, which is the RHEL 9 form for a VLAN name that contains a dot. DHCP listens on that VLAN interface. With no VLAN, DHCP listens on the chosen NIC and the profile has no VLAN connection. The NIC question still chooses the install interface. That NIC is written into the configurator profile. The host address passed to the edge role is `network.address` plus the host octet.

The first `network` command is activated in the installer. This line also sets `--activate`. The packages come from the local disk, so the install does not need the network in order to read RPMs. When `VLAN_ID` is set, Anaconda brings that VLAN up before partitioning. A NIC with no carrier, or a switch port that is not passing that VLAN, stops that network setup. The address is on the chosen NIC with the tag from `site.env` when a VLAN is set. In text mode the installer can open a network screen. The nameserver in the example is this host's own address. Nothing on the new host is serving DNS yet.

### Which disk it installs

The boot drive is never the install target. `%pre` skips USB disks, the disk that holds the installer, and any disk that has a filesystem labeled `OCP_INSTALL`, `OEMDRV`, or `ARTIFACTS`. The Apricorn `OCP_INSTALL` label is covered by that list.

The default target is the first remaining disk, in `lsblk` order. There is no size hard stop. The disk question says that a 1 TB or larger drive is recommended, and a smaller disk can still be chosen. It lists the eligible disks and waits 60 seconds. Enter accepts the default. A number, a disk name, or `/dev/` plus the name selects another eligible disk. Any other answer keeps the default. Disks that were not selected are not partitioned. `clearpart` names only the chosen disk. `ignoredisk --only-use` also lists the installer disk so Anaconda can still read `OEMDRV`.

The physical volume grows to fill the disk after the firmware partition and `/boot`. Swap in the pre-script log follows RAM: twice RAM at or under 2 GiB, RAM at or under 8 GiB, half of RAM at or under 64 GiB, otherwise 4 GiB. The kickstart line is `logvol swap --recommended`, so Anaconda measures RAM again. `/var` grows inside the volume group. The installer disk is identified from the `OEMDRV` label. The pre-script does not call `findmnt` on the install mount.

`mdadm --stop --scan` stops every array the installer can see, including arrays on disks that were not chosen. Multipath is not identified. A multipath LUN can appear once per path.

### Layout of the installed machine

This is the target disk, not the boot drive.

Three physical partitions:

| Firmware | Partition |
| --- | --- |
| UEFI | ESP, 1 GiB, mounted at `/boot/efi` |
| Legacy BIOS | biosboot, 1 MiB |

Then, on either firmware: `/boot` 2 GiB XFS, and one LVM physical volume that grows to fill the disk.

The volume group is `rhelVG`. Logical volumes are swap, `/` (51200 MiB), `/home` (15000 MiB), `/tmp` (5000 MiB), `/var/tmp` (5000 MiB), `/var/log` (5000 MiB), `/var/log/audit` (5000 MiB), and `/var`. `/var` grows and holds the copied repositories, which is how the old drive keeps those directories full. `/tmp` is `nodev,nosuid` and `tmp.mount` is left enabled, so the logical volume is what gets mounted. DBus, login, and RealtimeKit each create a private `/tmp`. A masked `tmp.mount` or `noexec` on `/tmp` stops those three, and NetworkManager stops with them.

The package transaction installs `ansible-core` 2.14.18 and `podman`. That package includes `systemd_service.py`. `configure.sh` runs that host `ansible-playbook` against `/var/lib/edge-ansible`.

`%post` copies `html` onto `/var/www/html`, `ocp-rpms` onto `/var/apps/ocp-rpms`, and `ansible/` onto `/var/lib/edge-ansible`. The baked edge vars ride inside that Ansible copy. Anaconda leaves the screen on "Running post-installation scripts" for that whole copy. A window titled "Post-installation" stays above it and names the current step. During the repository copy it updates every 15 seconds with the GiB written. The same lines are appended to `/root/rsync.log`. It extracts `legacy-configurator-data` into `/var/ocp-config` and does not install the RPM. The package repositories are already inside `html/pub/repos`: `rhel-9-for-x86_64-baseos-rpms`, `rhel-9-for-x86_64-appstream-rpms`, and `epel`. The install stops if `/var` is not mounted, or if any of those three repositories is missing `repodata/repomd.xml` or an RPM after the copy. The `BaseOS` and `AppStream` directories at the volume root stay there for Anaconda. `ipa-client` and `python3-jsonschema` are installed by `configure.sh` from those file repositories, not by `%packages`.

`httpd` creates `/var/www/html` as a directory before `%post`. `%post` copies the populated `html` tree into that directory. `configure.sh` writes `local-baseos`, `local-appstream`, and `local-epel` with `file:///var/www/html/pub/repos/...`. It sets `Listen 8080`. It enables httpd and restarts it. A failed restart is a warning, and dnf continues from the files on disk. `dnf update` uses `--disableplugin=subscription-manager`, `--disablerepo='*'`, and only those three local repos. `restorecon` runs on `/var/www/html` and `/var/apps`. `configure.sh` changes the existing TCP 8080 SELinux label to `http_port_t`. RHEL already defines that port, so adding it prints `Port tcp/8080 already defined, modifying instead`. The script modifies the label and does not stop if that command fails. SELinux stays enforcing.

The boot volume carries `.edge-secret.verify`. `%pre` checks the typed password against it. `%post` stores the password at `/root/.edge-secret`, mode 0600, root:root. Anaconda writes `/root/configure.sh` and does not run it. The drive file, `secrets/ks.cfg.working`, enables `edge-configure.service` and `edge-graphical.service` with symlinks. The first boot runs `/usr/local/sbin/edge-configure-console.sh` on tty1 after the network is up. Plymouth is quit, and the console is switched to tty1. The script output is on that screen. It is not written to a file. `/root/kickstart-post.log` records the Anaconda copy, not this run. `TTYReset=yes` clears the screen when the unit exits, so a failing line can disappear before the text login. The unit description is "Configure edge DNS, DHCP, and Quay". `systemctl status` repeats that sentence on failure. `ExecMainStatus` is the exit code of the unit. A later hand run of `/root/configure.sh` does not change it.

`configure.sh` enables firewalld and reloads it after every port it adds. The services for this install are httpd on 8080, the UI on 3003, hw-interrogator on 5000, Cockpit on 9090, and SSH on 22. The script also opens 80/tcp, 443/tcp, 53/tcp, 53/udp, 67/udp, 69/udp, 123/udp, 5432/tcp, and 6379/tcp. Those extra openings are in the script. They are not a new port map. Port 8088 is not opened. The four custom RPMs remain under `/var/apps/ocp-rpms` and are not installed. Baked group_vars are enough when the configurator fallback tree is absent. The script does not rewrite roles.

The play the script actually runs is host `ansible-playbook -c local` with `ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg` and inventory `/var/lib/edge-ansible/hosts.yml`. The roles and playbooks are `/var/lib/edge-ansible`. A missing `/root/.edge-secret` makes `configure.sh` exit 1 before the play. The script keeps that file and does not write `/var/lib/edge-configure.done`, so the next boot tries again. It prints `ERROR: /root/.edge-secret was kept so the next boot retries.` A successful run shreds `/root/.edge-secret`, points `default.target` at `graphical.target`, writes the done file, and prints `Configuration finished. Starting the graphical login.` The install does not create `ocp-firstboot.service`. The decrypted pull secret is `/etc/ocp-metal-ui/pull-secret.json`, mode 0600, root:root.

Inside `configure.sh`, before the play, the script writes and starts `ocp-metal-ui.service` and `hw-interrogator.service`. The UI container and the interrogator can be up while the play is still running. The graphical login waits until the script finishes. Later boots start the UI and the interrogator again. The UI still runs when the vault file is gone. hw-interrogator runs as `hwinterrogator` and trusts a copy of the UI certificate. Logging out does not stop it.

The configurator stays in this install. The edge play reads baked group_vars. `apply-site.sh` fills the network fields from the accepted `site.env`: the address prefix, the host octet, the gateway, the nameserver, the VLAN, the mask, the NIC chosen at install, the short hostname, and the domain. The call uses `GROUP_VARS=/var/lib/edge-ansible/group_vars/all/site.yml`. It leaves the rest of the baked file alone. The address, gateway, nameserver, and VLAN come from the accepted `site.env`. The example is `192.0.2.10/24` on VLAN 1. The DHCP pool stays `.80` through `.100` on `NET_ADDRESS`. The configurator RPM is the 6 October 2026 build. That RPM may still carry older network values and short image names. `apply-site.sh` rewrites the VLAN from `site.env`. The prepared `edge_vars.yaml` supplies the archive tags `registry.redhat.io/quay/quay-rhel9:v3.18.0`, `registry.access.redhat.com/hi/postgresql:latest`, and `registry.access.redhat.com/hi/valkey:latest`. It loads `quay-rhel9.tar`, `postgresql.tar`, and `valkey.tar` from `/var/lib/edge-images/`. `%post` copies those archives, plus BIND, DHCP, and TFTP, to that directory and deletes the tar files from the document root. `configure.sh` enables linger for `named` and `quay`, then loads Quay, PostgreSQL, and Valkey as `quay`, BIND as `named`, and DHCP and TFTP as root, before the play. The discovery ISO stays under `/var/www/html/pub/discovery/` because an iLO mounts it over HTTP. The cache container is named `redis-quay`. Valkey is the process that answers Redis. The airgap UI starts container `ocp-metal-ui-db` from the PostgreSQL image before the edge play. Its data directory is `/var/lib/ocp-metal-ui/postgres`. It listens on `127.0.0.1:5433`. The database and login role are `ocp_metal_ui`. Quay's database container is `postgresql-quay`. The baked edge vars do not define a Clair scanner, so the edge play skips Clair. The six Clair fields are already absent from the stored Quay include. The RPM files on this volume are not rebuilt. Before Quay, the edge play reads the OpenShift 4.20.36 client, `oc-mirror`, and the installer from the files already under `/var/www/html/pub/openshift-v4`. The RHCOS image is copied with `file://` from that same tree. None of those four tasks asks httpd for the file. DNS starts `localhost/bind:latest` as the lingering `named` account. DHCP starts `localhost/dhcp:latest` as root, because dhcpd needs a packet socket. The unit names remain `named-chroot` and `dhcpd`. Quay, PostgreSQL, and Valkey run as the lingering `quay` account and still publish `80:8080`, `443:8443`, `5432:5432`, and `6379:6379`. The edge play applies the TFTP role. The image is `localhost/tftp:latest`. It listens on the interview address, UDP 69, as root. The PXE menu has no operating-system entry. The example short hostname is `edge`, and the example full name is `edge.example.internal`. The interview can replace both, and `apply-site.sh` writes that short name and domain into the baked group_vars. The edge play does not run until the `apply-site.sh` write succeeds. After the play succeeds, `configure.sh` adds `ocpadmin` to the `wheel` group, then adds the `genesis` alias to `/etc/hosts` and to the named zone file.

Genesis in the Ansible tree is `playbooks/genesis`. This kickstart does not copy that bundle and does not enable it. Semaphore and MariaDB are started by the October host roles. Quay publishes `80:8080` and `443:8443`. PostgreSQL publishes `5432:5432`. Valkey publishes `6379:6379`. There is no `host-gateway` entry.

The package set is Server with GUI. That environment includes the server groups plus GNOME and GDM. The kickstart command is `text`, so Anaconda leaves the installed default at `multi-user.target`. The drive file changes that default only after `configure.sh` succeeds. The same transaction installs Firefox and Cockpit. `cockpit.socket` is enabled, so Cockpit listens on port 9090 after boot. `ocpadmin` is in the `wheel` group, so that login has administrative access in Cockpit. SSH stays on port 22. The template `payload/ks.cfg` still has a different `edge-configure.service` and still contains `@@` placeholders. The stick file is `secrets/ks.cfg.working`. Merging the two waits until a boot of that stick is proven.

The bootloader command line always contains `fips=1`. Only the default menu entry boots the installer with `fips=1`. The manual entry and the media-check entry do not. FIPS in the installed system follows the installer boot.

After a boot from the internal disk, check `fips-mode-setup --check`, that `/var/www/html/pub/repos/rhel-9-for-x86_64-baseos-rpms/repodata/repomd.xml` exists and that directory contains RPMs, `semanage port -l` for 8080, and whether `ipa-client` and `legacy-configurator-data` are installed. `/root/kickstart-pre.log`, `/root/rsync.log`, and `/root/kickstart-post.log` cover Anaconda. First-boot script output was on tty1 and is not in those files. If the firmware still boots this drive first, the installer runs again and can wipe the new system.

## Build another disk

This erases the target disk. Run it as root. Confirm the model and serial before `--yes` or before `sfdisk`. Stop if the disk is the running system, or if it carries a label you still need (`DATA`, `OCP_INSTALL`, or an existing `OEMDRV`).

You need:

- A whole disk larger than the data, with room for a 1 GiB ESP plus the tree.
- A RHEL 9.8 x86_64 tree containing `.treeinfo`, `images/install.img`, `images/pxeboot/vmlinuz`, `images/pxeboot/initrd.img`, `EFI/BOOT/BOOTX64.EFI`, `BaseOS`, and `AppStream`.
- The live `ks.cfg`, `html/`, `ocp-rpms/`, `ansible/`, and `profile/` from a current `OEMDRV` volume. `automation/ks/ks.cfg` is the older kickstart. The product writer is `scripts/assemble-drive.sh`.
- The packages `syslinux` and `syslinux-nonlinux` 6.04 from that tree: `BaseOS/Packages/syslinux-6.04-0.23.el9.x86_64.rpm` and `BaseOS/Packages/syslinux-nonlinux-6.04-0.23.el9.noarch.rpm`.

Set `DISK` to the whole disk and `SRC` to a directory that already contains the RHEL tree, the live `ks.cfg`, and the payload directories. Copying an existing `OEMDRV` volume to `SRC` satisfies that.

```sh
DISK=/dev/disk/by-id/REPLACE_ME
SRC=/path/to/staged-tree
lsblk -o NAME,MODEL,SERIAL,SIZE,TYPE,LABEL,TRAN "$DISK"
```

### Partition and format

```sh
umount $(lsblk -lnpo MOUNTPOINTS "$DISK" | awk 'NF') 2>/dev/null || true

sfdisk "$DISK" << 'EOF'
label: gpt
start=1MiB, size=1GiB, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="ESP"
type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="OEMDRV"
EOF

partprobe "$DISK"
udevadm settle --timeout=15
sgdisk --attributes=1:set:2 "$DISK"

mapfile -t parts < <(lsblk -lnpo NAME,TYPE "$DISK" | awk '$2=="part"{print $1}')
ESP_DEV=${parts[0]}
OEM_DEV=${parts[1]}

mkfs.vfat -F 32 -n ESP "$ESP_DEV"
mkfs.ext4 -L OEMDRV "$OEM_DEV"
```

`sgdisk --attributes=1:set:2` sets the legacy BIOS bootable flag on the first partition. The FAT label is `ESP`. The ext4 label is `OEMDRV`.

### Copy the files

```sh
mkdir -p /mnt/esp /mnt/oemdrv
mount "$ESP_DEV" /mnt/esp
mount "$OEM_DEV" /mnt/oemdrv

rsync -a --exclude lost+found "$SRC"/ /mnt/oemdrv/

mkdir -p /mnt/esp/EFI/BOOT /mnt/esp/images/pxeboot /mnt/esp/isolinux
rsync -a /mnt/oemdrv/EFI/BOOT/ /mnt/esp/EFI/BOOT/
cp -a /mnt/oemdrv/images/pxeboot/vmlinuz /mnt/oemdrv/images/pxeboot/initrd.img /mnt/esp/images/pxeboot/
rsync -a /mnt/oemdrv/isolinux/ /mnt/esp/isolinux/
```

Do not copy `images/install.img` onto the ESP.

### Menus

If `SRC` is a copy of a current `OEMDRV` volume, `grub.cfg` and `syslinux.cfg` are already correct. If `SRC` is a stock RHEL tree, replace both menus before installing syslinux.

`/mnt/esp/EFI/BOOT/grub.cfg` and `/mnt/oemdrv/EFI/BOOT/grub.cfg`:

```
set default="0"
set timeout=10

set color_normal=white/black
set color_highlight=black/light-gray

insmod part_gpt
insmod fat
insmod ext2
search --no-floppy --set=root --file /images/pxeboot/vmlinuz

menuentry 'Install Red Hat Enterprise Linux 9.8 in FIPS mode (Automated Edge Deployment)' --class fedora --class gnu-linux {
    linuxefi /images/pxeboot/vmlinuz quiet fips=1 inst.stage2=hd:LABEL=OEMDRV rootdelay=15
    initrdefi /images/pxeboot/initrd.img
}

menuentry 'Install Red Hat Enterprise Linux 9.8 (Manual)' --class fedora --class gnu-linux {
    linuxefi /images/pxeboot/vmlinuz quiet inst.stage2=hd:LABEL=OEMDRV
    initrdefi /images/pxeboot/initrd.img
}

menuentry 'Test this media & install Red Hat Enterprise Linux 9.8' --class fedora --class gnu-linux {
    linuxefi /images/pxeboot/vmlinuz rd.live.check quiet inst.stage2=hd:LABEL=OEMDRV rootdelay=15
    initrdefi /images/pxeboot/initrd.img
}
```

`/mnt/esp/isolinux/syslinux.cfg` and `/mnt/oemdrv/isolinux/syslinux.cfg`:

```
ui vesamenu.c32
default automated
prompt 0
timeout 100

menu title Red Hat Enterprise Linux 9.8
menu color title 1;36;44 #ffffffff #00000000 std

label automated
  menu label Install Red Hat Enterprise Linux 9.8 in FIPS mode (Automated Edge Deployment)
  menu default
  kernel /images/pxeboot/vmlinuz
  append initrd=/images/pxeboot/initrd.img quiet fips=1 inst.stage2=hd:LABEL=OEMDRV rootdelay=15

label manual
  menu label Install Red Hat Enterprise Linux 9.8 (Manual)
  kernel /images/pxeboot/vmlinuz
  append initrd=/images/pxeboot/initrd.img quiet inst.stage2=hd:LABEL=OEMDRV

label check
  menu label Test this media and install Red Hat Enterprise Linux 9.8
  kernel /images/pxeboot/vmlinuz
  append initrd=/images/pxeboot/initrd.img rd.live.check quiet inst.stage2=hd:LABEL=OEMDRV rootdelay=15
```

`isolinux/ldlinux.c32`, `libcom32.c32`, `libutil.c32`, and `vesamenu.c32` must be in `/mnt/esp/isolinux` before the next step. They are in the RHEL `isolinux` directory and in the `syslinux-nonlinux` package.

### Install the BIOS boot sector

Unmount the ESP first. Syslinux writes the FAT itself. The 440-byte write goes to the start of the whole disk and does not change the ext4 filesystem.

```sh
umount /mnt/esp

workdir=$(mktemp -d)
rpm2cpio "$SRC/BaseOS/Packages/syslinux-6.04-0.23.el9.x86_64.rpm" | (cd "$workdir" && cpio -idm)
rpm2cpio "$SRC/BaseOS/Packages/syslinux-nonlinux-6.04-0.23.el9.noarch.rpm" | (cd "$workdir" && cpio -idm)

"$workdir/usr/bin/syslinux" --directory /isolinux --install "$ESP_DEV"

# Save the partition table, then write 440 bytes. conv=notrunc keeps
# bytes 440-511, which are the protective GPT entry and the 55 AA signature.
dd if="$DISK" of="$workdir/mbr-before.bin" bs=512 count=1 status=none
dd if="$workdir/usr/share/syslinux/gptmbr.bin" of="$DISK" bs=440 count=1 conv=notrunc
sync

python3 - << PY
import os
disk = "$DISK"
workdir = "$workdir"
before = open(workdir + "/mbr-before.bin", "rb").read(512)
fd = os.open(disk, os.O_RDONLY)
after = os.pread(fd, 512, 0)
os.close(fd)
gpt = open(workdir + "/usr/share/syslinux/gptmbr.bin", "rb").read()
esp = os.open("$ESP_DEV", os.O_RDONLY)
bs = os.pread(esp, 90, 0)
os.close(esp)
hidden = int.from_bytes(bs[28:32], "little")
if after[:440] != gpt[:440]:
    raise SystemExit("first 440 bytes do not match gptmbr.bin")
if after[446:512] != before[446:512]:
    raise SystemExit("partition table bytes changed")
if after[510:512] != bytes([0x55, 0xAA]) or after[450] != 0xEE:
    raise SystemExit("protective MBR signature changed")
if bs[3:11] != b"SYSLINUX":
    raise SystemExit("FAT OEM name is not SYSLINUX")
print("mbr ok; FAT hidden sectors", hidden)
PY

rm -rf "$workdir"
```

The printed hidden-sectors number must equal the starting LBA of the ESP. For a 1 MiB start on a 512-byte-sector disk, that number is 2048.

### Check

```sh
mount "$ESP_DEV" /mnt/esp
mount "$OEM_DEV" /mnt/oemdrv

lsblk -o NAME,SIZE,FSTYPE,LABEL,PARTLABEL,PARTTYPE,PARTFLAGS "$DISK"
findmnt -S LABEL=OEMDRV
findmnt -S LABEL=ESP

test -f /mnt/esp/EFI/BOOT/BOOTX64.EFI
test -f /mnt/esp/images/pxeboot/vmlinuz
test -f /mnt/esp/images/pxeboot/initrd.img
test -f /mnt/esp/isolinux/ldlinux.sys
test -f /mnt/esp/isolinux/syslinux.cfg
test ! -e /mnt/esp/images/install.img

test -f /mnt/oemdrv/ks.cfg
test -f /mnt/oemdrv/.treeinfo
test -f /mnt/oemdrv/images/install.img
test -d /mnt/oemdrv/BaseOS/repodata
test -d /mnt/oemdrv/AppStream/repodata
test -d /mnt/oemdrv/ansible/roles
test -f /mnt/oemdrv/ansible/group_vars/all/edge_vars.yaml
test -f /mnt/oemdrv/ansible/hosts.yml
test -f /mnt/oemdrv/ansible/ansible.cfg

grep -n 'inst.stage2=hd:LABEL=OEMDRV' /mnt/esp/EFI/BOOT/grub.cfg /mnt/esp/isolinux/syslinux.cfg
grep -n 'inst.ks' /mnt/esp/EFI/BOOT/grub.cfg /mnt/esp/isolinux/syslinux.cfg && echo 'unexpected inst.ks' || echo 'no inst.ks'
grep -n 'harddrive --partition=${REPO_PART}' /mnt/oemdrv/ks.cfg
```

One `OEMDRV` symlink should exist under `/dev/disk/by-label`, and it should point at the ext4 partition.

### A larger disk later

Keep the ESP at 1 GiB and at the same 1 MiB offset. Let the second partition use the rest of the new disk. Copy the files with `rsync -a`, then run `resize2fs` on the new ext4 filesystem if it was copied with `dd` from a smaller filesystem. Re-run `syslinux --install` and the 440-byte `gptmbr.bin` write on the new disk. The boot sector is not a file that `rsync` copies.

After a successful install, the firmware has to boot the installed internal disk ahead of this drive. If this drive remains first in the boot order, the machine returns to the installer.

## `edge/` (OpenShift install runner)

`edge/` holds the OpenShift install runner and its two systemd units, staged
from `payload/edge/`. They let the Airgap UI Install button start the host
install play. They are off by default, and this kickstart does not install
them yet. See [docs/ocp-install-runner.md](../docs/ocp-install-runner.md).
