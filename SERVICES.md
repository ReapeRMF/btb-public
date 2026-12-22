# Edge host services

This is the service map for Build the Builder. It describes the source that a new install runs. The Inland SSD written on 2026-11-11 carries the 81126-byte kickstart and was powered off. An already-installed host keeps the generation it was installed from.

Listeners follow the interview. No service reads a VLAN id to decide its socket. DHCP still sends option 132 to clients when a VLAN id is set. That option is not a listen address.

The interview result is the address `network.address` plus the host octet, on the connection that has `ipv4_ip`. With a VLAN that connection is `nic.vlan`. With no VLAN it is the chosen NIC.

## Listeners

| ID | Service | Bind | Where it comes from |
|---|---|---|---|
| L1 | httpd | `Listen 8080`, every interface | `configure.sh` and the edge http task. Port only. |
| L2 | Quay | host 80 and 443, container 8080 and 8443 | role defaults. The play does not override the ports. |
| L3 | Quay PostgreSQL | host 5432 | Hummingbird image. Not MariaDB. |
| L4 | Valkey | host 6379 | role, when the image name contains `valkey` |
| L5 | Airgap UI | `0.0.0.0:3003` | unit `BIND_ADDRESS` |
| L6 | UI database | `127.0.0.1:5433` | UI script publish. Does not take Quay's 5432. |
| L7 | Interrogator | host 5000. ISO URL uses port 8080 | unit environment. The unused role default `pxe_http_port: 8080` is not in this play. |
| L8 | DNS | interview address plus `127.0.0.1`, port 53 | play passes `services.dns.server_ip` |
| L9 | DHCP | the connection that has `ipv4_ip`, UDP 67 | play. Role fallback `eno5` is not used on this path. |
| L10 | TFTP | interview address, UDP 69 | play passes `network.address` plus the host octet and `:69`. Role fallback `192.0.2.10:69` is not used on this path. |
| L11 | MariaDB | unix socket `/var/lib/mysql/mysql.sock`, and the package TCP listener | RPM role. See below. |
| L12 | Semaphore | TCP 3000 | profile port. The role opens the firewall when that play runs. |
| L13 | Cockpit | 9090 | kickstart |

Quay stays on published ports `80:8080` and `443:8443`. It does not use the host network. PostgreSQL stays `5432:5432`. Valkey stays `6379:6379`.

DNS role fallback `192.0.2.10` and DHCP role fallback `eno5` apply only when a play does not pass the value. The edge play passes both.

## Firewall

`configure.sh` enables firewalld and opens 8080, 9090, 3003, 5000, 80, 443, 53/tcp, 53/udp, 67/udp, 69/udp, 123/udp, 5432/tcp, and 6379/tcp. Each rule is followed by a reload. The matching role opens the same port again for httpd, Quay, DNS, DHCP, and TFTP.

| ID | Port | Opened by | Listener |
|---|---|---|---|
| F1 | 8080, 80, 443, 53, 67, 69, 5432, 6379, 3003, 5000, 9090 | kickstart, and the matching role | yes |
| F2 | 3000 | Semaphore role only | Semaphore, after its play |
| F3 | 3306 | nobody | MariaDB is not published. The Quay role fails the play if 3306 is open in the public zone. |
| F4 | 5433 | Quay role | UI database binds localhost only. Clair is not in this profile. Extra hole, no public listener. |
| F5 | 123/udp | kickstart | chronyd, if the OS starts it |

`container-network` runs inside the Quay role with host services turned off, so it does not open or close DNS, DHCP, or TFTP. Those roles open their own firewalld services. Its forbidden port is 3306. Its reserved host ports are 8008, 8080, and 8081. Quay publishes 80 and 443, not 8080.

## Accounts

| ID | Account | uid/gid | subuids | What it runs | Ownership it needs |
|---|---|---|---|---|---|
| U1 | named | 25/25 | 300000–365535 | BIND, `--userns=keep-id` | zone dir `0755 root:named`, zones `0644 root:named`, key `0640 root:named`, etc dir `0750 root:named`. gid 25 can read. The image has no USER. |
| U2 | quay | 296/296 | 400000–465535 | Quay uid 1001, PostgreSQL uid 999, Valkey uid 65532 | ACLs use subuid start plus container uid minus 1. 400998, 401000, and 465531 sit inside 400000–465535. |
| U3 | hwinterrogator | system, not pinned | 200000–265535 | interrogator container | unit copies the UI cert and chowns it to this user. No overlap with named or quay. |
| U4 | apache | distro | none | httpd | `configure.sh` chowns `/var/ocp-config` to apache and sets yaml mode `0644`. The edge play runs as root. |
| U5 | UI database | host uid 999, rootful podman | none | second PostgreSQL | separate from Quay's rootless mapping of uid 999. |
| U6 | UI app | container uid 10001 | none | host network, port 3003 | cert dir chowned to 10001, mode `0440`. Root can still copy the cert. |
| U7 | semaphore | profile user | none | host RPM | config owned by that user |
| U8 | mysql | distro `mysql` | none | `mariadb.service` | socket under `/var/lib/mysql` |
| U9 | root | 0 | none | DHCP, TFTP, UI script, edge play | DHCP dirs `0755 root`, lease `0644 root`. TFTP root `/var/lib/tftpboot` is `0755 root`. Both images declare no USER. |

`configure.sh` creates named and quay before the play and loads their images into those accounts. DHCP and TFTP images are loaded as root. The units for those two stay root and call `/usr/bin/podman`. Image checks from the play go through `/usr/local/sbin/edge-user-podman` with no `EDGE_PODMAN_USER`, which is root.

SELinux: DNS, DHCP, and TFTP mount with `label=disable`, and the roles assert `:Z` is absent. Quay mounts with `:Z`. `ip_unprivileged_port_start=53` is set before the image loads, so named and quay can bind 53, 80, and 443. DHCP stays root because it needs `CAP_NET_RAW`.

The named zone directory is not writable by named. Static zone files are readable. This install does not send dynamic updates. `configure.sh` appends the genesis CNAME as root.

## PXE

DHCP and TFTP exist only for hardware discovery. `edge-mirror-registry.yaml`, `deploy_airgap_bastion.yml`, and `hw_process_discovered.yml` apply those roles only when `hw_collector_enabled` is true. When it is false they do not configure or start either service, and they stop and disable a `dhcpd` or `tftp` unit left from an earlier run. The unit files and DHCP config stay on disk. The fallback is static inventory, with no PXE.

DHCP does not deliver boot files. It tells the client the next server and a filename. The filename is always the iPXE chain: the HTTP script for an iPXE user-class, `ipxe.efi` for architecture `00:07` or `00:09`, and `ipxe.pxe` otherwise.

Secure Boot must be off before a machine PXE-boots for hardware discovery. iPXE is unsigned and there is no shim.

| Client | Filename | Transport |
| --- | --- | --- |
| user-class `iPXE` | `http://<isc_dhcpd_pxe_next_server>:<isc_dhcpd_ipxe_http_port>/ipxe/boot.ipxe` | HTTP, port 8080 |
| architecture `00:07` or `00:09` | `ipxe.efi` | TFTP, UDP 69 |
| any other architecture, including BIOS `00:00` | `ipxe.pxe` | TFTP, UDP 69 |

The host in that URL is the DHCP next-server. No site address is built into the template. Host httpd listens on 8080. Port 80 is Quay. `boot.ipxe` is `/var/www/html/ipxe/boot.ipxe`.

`deploy_airgap_bastion.yml` copies `ipxe.pxe` and one UEFI member to `ipxe.efi` in `/var/lib/tftpboot` and `/var/www/html/ipxe` when `hw_collector_enabled` is true. Set `ipxe_efi_build` in the edge host or group inventory (`host_vars` or `group_vars`). The role default is `snponly`, which copies `ipxeboot/x86_64/snponly.efi` (the firmware SNP driver, pin `ipxe_efi_snponly_sha256`). `full` is opt-in for a NIC or firmware where SNP misbehaves and copies `ipxeboot/x86_64/ipxe.efi` (pin `ipxe_efi_full_sha256`), using iPXE's own NIC drivers. Switching the driver has caused boot failures. The seed leaves both members in the payload and does not choose. A mismatch names `ipxe_efi_build`, the member, and the pin, and fails closed. The staged filename stays `ipxe.efi`, so DHCP is unchanged. The same flag gates that staging, the iPXE menu, and the DHCP and TFTP roles. When hardware discovery is on, the play also asserts `pxe_http_port` equals `isc_dhcpd_ipxe_http_port` and sets both to that one port.

The TFTP role serves the iPXE binaries from the TFTP root. It does not render a BIOS or UEFI netboot menu. `tftp_publish_rhel97` stays false. The RHEL 9.7 kernel is not in this product.

TFTP is the container `localhost/tftp:latest`. The unit name is `tftp`. `configure.sh` loads `services/tftp-latest.tar` as root before the play. The edge play then applies `ocp_infra_tftp`. The host `tftp-server` RPM is not used. extra_roles CM-6 removes that package, and that task runs before the TFTP role. The container installs `tftp-server` and does not add a BIOS or UEFI netboot loader.

The listen address is the interview address plus `:69`. The role default `192.0.2.10:69` stays for other plays. The unit runs `in.tftpd` as root, host network, with the TFTP directory mounted read-only.

## Quay TLS

The play selects `quay-ssl.cert`, `quay-ca-cert.pem`, and the vault key. The role writes `ssl.cert` and `ssl.key` next to `config.yaml` before the Quay container starts. `ssl.cert` is the leaf followed by the CA. `PREFERRED_URL_SCHEME` is already `https`. Ports stay `80:8080` and `443:8443`.

Both files are mode `0644` and owned by root. Container uid 1001 can read that mode. A `0640` root:root key would not be readable. The config directory is `0755`, so a local user who can enter it can read the key.

Other plays that do not pass the certificate variables skip these tasks.

## MariaDB and Semaphore

Semaphore does not use the unix socket. `semaphore.config.j2` sets the MySQL host to `127.0.0.1:3306`, user `root`, database `semaphore`.

The MariaDB role uses `/var/lib/mysql/mysql.sock` for Ansible admin work: set the root password, drop anonymous users, drop the test database, and delete root hosts other than `localhost`, `127.0.0.1`, and `::1`. The role does not set `bind-address`. The package TCP listener is what Semaphore connects to. Do not remove that listener.

Nothing opens 3306. The Quay role includes `container-network`, which fails the play if 3306/tcp is open in the public zone. Do not publish MariaDB.

Both stay RPM installs: `mariadb`, `mariadb-server`, and the Semaphore community RPM. The edge play installs them after Apache and before DNS, using the Lexar MariaDB, extra_roles MariaDB, and Semaphore tasks. MariaDB requires `ansible.mysql` 4.2.1. `configure.sh` installs that staged tarball into `/var/lib/edge-ansible/collections` before the play. `semaphore-mariadb.service` is left disabled.

## Image load

`configure.sh` loads Quay, PostgreSQL, and Valkey into the root Podman store before the play. The profile sets `load: false` on those three images. The container-image role then skips its load. The play is the host `ansible-core` package.

## DNS reload

`configure.sh` appends `genesis` as a CNAME of `edge.<domain>` to `db.<domain>` after the play, bumps the serial on the line that contains `; Serial`, and runs `systemctl reload named-chroot`. The unit's `ExecReload` is `podman kill --signal HUP named-chroot`. `named -g` is PID 1. The service user is `named`, and that account can signal its own container. The reload line is `/usr/bin/podman`, not `edge-user-podman`.

## Handoffs this generation wires

| ID | Writer | Reader |
|---|---|---|
| C1 | `apply-site.sh` | Baked `group_vars/all/site.yml`, then the sibling `edge_vars.yaml` hostname. `configure.sh` passes `GROUP_VARS=/var/lib/edge-ansible/group_vars/all/site.yml`. The Semaphore bundle still passes its own `group_vars/all.yaml`. |
| C2 | interview address | DNS `listen-on`, DHCP's addressed connection, TFTP `--address` |
| C3 | archive tags | `localhost/bind:latest`, `localhost/dhcp:latest`, `localhost/tftp:latest`, `quay-rhel9:v3.18.0`, `hi/postgresql:latest`, `hi/valkey:latest` |
| C4 | profile zone `db.example.internal` | the file `configure.sh` appends, then the HUP reload |
| C5 | play-selected Quay PEM and vault key | `/var/quay/config/ssl.cert` and `ssl.key` |
| C6 | `configure.sh` image load into the `quay` account | Quay role. The second load is off. |
| C7 | DHCP next-server and boot filenames | TFTP root `ipxe.pxe` and `ipxe.efi`, then `in.tftpd` |
| C8 | OpenShift client, oc-mirror, installer, RHCOS ISO | those roles. Kickstart deletes `*.tar` only. |
| C9 | Semaphore backup in the role files | the path the kickstart copies |
| C10 | UI unit `POSTGRES_IMAGE_TAR` and `POSTGRES_IMAGE` | the UI script |
| C11 | empty `pkis` | the PKI loop does not run |

## Left as they are

These are real, and changing them here would move a working path.

- The Apache IA include still names `extra_roles/apache_HTTPd/CM`, so CM runs twice. Those IA tasks do not stop a service.
- Quay still opens firewall 5433/tcp. Nothing public listens there in this profile.
- `/var/ocp-config` yaml stays mode `0644` after the apache chown.
- The named zone directory stays `0755` root:named. The role asserts that mode.
- `semaphore-mariadb.service` does not wait on `edge-configure.service`. `configure.sh` writes the prepared profile later and runs `apply-site.sh` again.
- Kickstart `enable --now` versus `enable`, the third `%post` ending, secret lines, GRUB, the ESP, and the MBR stay as they are.
- The drive file can still exit `configure.sh` before this play if `ocp-metal-ui.service` fails its `enable --now`. The UI environment that points at the PostgreSQL archive is already in the kickstart source. This pass did not edit either kickstart.
- `metal-ui` port 8080 is a default of a role this play does not run. The iPXE script uses `pxe_http_port` 8080, the same port as host httpd.

Quay, BIND, DHCP, TFTP, MariaDB, and Semaphore were not started to prove this file. The DHCP interface expression was rendered on ansible-core 2.17.14 for both interview shapes: VLAN returns `eno1.1`, and a bare NIC returns `eno1`. The folded `connections` value in the profile is a list after that render.
