# Run the airgap UI and the hardware interrogator

Author: ReapeRMF, assisted by AI.

This is the host the boot drive installed. The kickstart writes `/root/configure.sh`, mode 0750, and does not run it. The first boot runs that script on tty1 through `edge-configure.service`. The script sets httpd to listen on port 8080, writes the local `file://` repo files, installs `legacy-configurator-data` and `ipa-client`, starts the UI and the hardware interrogator, and runs the edge play. The file remains at `/root/configure.sh`.

The UI archive and `airgap-deploy-bundle.sh` are installed at `/var/lib/ocp-metal-ui/`. The interrogator archive and its scripts are installed at `/var/lib/hw-interrogator/`. There is no `handoff/` directory to copy, and there is no separate discovery menu. The kickstart copies this how-to to `/root/RUN-UI-AND-COLLECTOR.md`.

A finished run writes `/var/lib/edge-configure.done`, shreds `/root/.edge-secret`, and starts the graphical login. A failed run leaves the done file absent, keeps `/root/.edge-secret`, prints `ERROR: /root/.edge-secret was kept so the next boot retries.`, and tries again on the next boot. `TTYReset=yes` clears tty1 when the unit exits, so the failing line can vanish. The script output is not saved. `systemctl status edge-configure.service` reports the unit description, "Configure edge DNS, DHCP, and Quay", and `ExecMainStatus` stays at the unit's exit code. Running `/root/configure.sh` by hand does not update that status. To keep the text from a hand run:

```sh
/root/configure.sh > /root/configure-rerun.log 2>&1
echo $?
```

## Ports on this host

| Service | Address | Port |
| --- | --- | --- |
| Airgap UI | this host, from `site.env` | `3003`, HTTPS |
| Hardware interrogator | this host | `5000` |
| httpd, local repos and the discovery ISO | this host | `8080` |
| SSH | this host | `22` |
| Cockpit | this host | `9090`, HTTPS |
| UI database | `127.0.0.1` | `5433` |

The UI database is the container `ocp-metal-ui-db`. Quay's database is a different container.

`configure.sh` opens 8080/tcp, 9090/tcp, 3003/tcp, and 5000/tcp, then also opens 80/tcp, 443/tcp, 53/tcp, 53/udp, 67/udp, 69/udp, 123/udp, 5432/tcp, and 6379/tcp. It reloads firewalld after each addition. The second list is what the script currently opens. It is not a new port map. Port 8088 is not opened. Semaphore is not started, so nothing on this host is required to listen on 3000 for this install. Whether Semaphore runs beside the UI is still open.

Port 18080 is the UI on the workstation that built this drive. It is not a listener on this host.

## Cockpit

The package transaction installs Cockpit and enables `cockpit.socket`. After boot it listens on port 9090. Open `https://` plus the hostname from `site.env` on port 9090. The example name is `edge.example.internal`. The certificate is the one Cockpit generates. Log in as `ocpadmin`. That account is in the `wheel` group after `configure.sh` succeeds, so Cockpit grants administrative access.

## Ansible

The package transaction installs `ansible-core` 2.14.18 and `podman`. That transaction is not `configure.sh`. The RHEL 9.8 package includes `systemd_service.py`.

The automatic play runs on the host. `configure.sh` runs `ansible-playbook -c local` with `ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg` and inventory `/var/lib/edge-ansible/hosts.yml`. The roles and playbooks are `/var/lib/edge-ansible`.

Other plays can still be tried from that tree with:

```sh
ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg \
ansible-playbook -c local -i /var/lib/edge-ansible/hosts.yml \
  /var/lib/edge-ansible/playbooks/hw_process_discovered.yml
```

The October role, playbook, and extra_roles RPMs stay in `/var/apps/ocp-rpms` for a manual install. `configure.sh` does not install them. A manual install is:

```sh
dnf install -y /var/apps/ocp-rpms/legacy-ansible-roles*.rpm \
  /var/apps/ocp-rpms/legacy-ansible-playbooks*.rpm \
  /var/apps/ocp-rpms/extra-site-ansible-roles*.rpm
```

That manual tree is the October RPM layout, under `/etc/ansible/playbooks/ocp/` and `/etc/ansible/roles`. The automatic tree is `/var/lib/edge-ansible`.

## Install podman when the package transaction did not

`podman` is in the kickstart package list. If it is missing, the repo trees are on the installed host under `/var/www/html/pub/repos`.

```sh
dnf -y --disablerepo='*' \
  --repofrompath=lbaseos,file:///var/www/html/pub/repos/rhel-9-for-x86_64-baseos-rpms \
  --repofrompath=lappstream,file:///var/www/html/pub/repos/rhel-9-for-x86_64-appstream-rpms \
  --enablerepo=lbaseos --enablerepo=lappstream \
  install podman
```

## Start the airgap UI

`configure.sh` writes `ocp-metal-ui.service` and starts it before the edge play. The unit is `WantedBy=multi-user.target`, so it runs again on the next boot. The unit file names `semaphore.service` in `Before=`. Semaphore is installed by `semaphore-mariadb.service`, not by this path. The UI listens on every address, including `https://localhost:3003` and `https://127.0.0.1:3003`.

Start it again with:

```sh
systemctl restart ocp-metal-ui.service
```

The script is `/var/lib/ocp-metal-ui/airgap-deploy-bundle.sh`. It loads `ocp-metal-ui-engine-bundle.tar` from that directory and starts a container named `ocp-metal-ui` on port `3003`. It also starts container `ocp-metal-ui-db` from the PostgreSQL image on this host. The data directory is `/var/lib/ocp-metal-ui/postgres`. The database listens on `127.0.0.1:5433`. The database and login role are `ocp_metal_ui`. The first start writes `/var/lib/ocp-metal-ui/db.env`, mode 0600. Back up that file with the data directory. Ansible files go to `/var/lib/ocp-metal-ui/ansible-workspace`, mounted at `/ansible`.

With no certificate supplied, the script writes a self-signed certificate under `/var/lib/ocp-metal-ui/tls/`. The name on that certificate is `TLS_HOSTNAME`. Open `https://` plus the hostname from `site.env` on port 3003. The example name is `edge.example.internal`. `genesis` is an alias. A browser warns until that certificate is trusted.

The shared password file is `/root/.edge-secret`, mode 0600, root:root. The install copies it from the installer. `configure.sh` passes it to Ansible through `/usr/local/sbin/site-vault-id` and shreds it when configuration succeeds. On failure the file stays so the next boot can retry. After success the OpenShift pull secret is plaintext at `/etc/ocp-metal-ui/pull-secret.json`, mode 0600, root:root, because `ocp-metal-ui.service` runs as root. A later UI change reads that path. The UI still starts when the password file is already gone. A later Ansible run uses the vault-id script, which prompts, or `--ask-vault-pass`. Nothing writes `/root/.edge-secret` again.

Check the API:

```sh
curl --fail --cacert /var/lib/ocp-metal-ui/tls/tls.crt \
  https://127.0.0.1:3003/api/v1/health
```

Stop and remove the UI container with `podman rm -f ocp-metal-ui`. The database container and `/var/lib/ocp-metal-ui/postgres` remain. Run the same script again to replace the UI container.

## Start the hardware interrogator

`configure.sh` writes `hw-interrogator.service` and starts it after the UI, before the edge play. The unit runs as the user `hwinterrogator`. Before the collector listens, the service writes the virtual-media ISO from the image to `/var/www/html/pub/discovery/hw-discovery.iso`, using this host's address. httpd serves that ISO on port 8080. The collector listens on port 5000 and forwards to `https://127.0.0.1:3003` with the UI certificate. The unit starts again on the next boot.

Start it again with:

```sh
systemctl restart hw-interrogator.service
```

Podman loads `/var/lib/hw-interrogator/hw-interrogator-image.tar`. Reports are stored under `/var/lib/hw-interrogator/data`. The health URL is `http://127.0.0.1:5000/healthz`. The file an iLO mounts is `http://<host>:8080/pub/discovery/hw-discovery.iso`. That ISO is the HTTP publish. The container archive is not.

```sh
curl --fail http://127.0.0.1:5000/healthz
```

Stop it with `systemctl stop hw-interrogator.service`. That stop holds until the next boot. `systemctl disable --now hw-interrogator.service` keeps it stopped after a reboot. Logging out does not stop it.

The UI on this host is HTTPS. The service sets `BUILDER_API_URL` to `https://127.0.0.1:3003` and mounts `/var/lib/ocp-metal-ui/tls/tls.crt` as the certificate the forward trusts. The collector keeps a report and retries when that forward fails.

## What the operator does in the UI

Discovered reports appear on the Discovered Nodes page. The UI polls its API every 15 seconds. Link a discovered node to an inventory name, set the disk and NIC, then use Review to write the Ansible files. That action writes files. It does not run Ansible.

Generated files are under the selected workspace directory in `ocp-metal-ui/`. The pull secret and the SSH key, when the operator supplies them, are written beside that tree in `cluster-install/`. That workspace stays outside `/var/ocp-config`, `/opt/ocp`, and `/etc/ansible`. The configurator writes its own install files under `/opt/ocp`.
