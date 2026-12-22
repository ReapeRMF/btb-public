# hw_discovery role

This role publishes the iPXE menu used for hardware discovery and can build the discovery ramdisk. ISC DHCP and TFTP are `ocp_infra_isc_dhcpd` and `ocp_infra_tftp`. This role does not write `dhcpd.conf`.

Secure Boot must be off before a machine PXE-boots for hardware discovery. iPXE is unsigned and there is no shim.

## Boot chain

DHCP offers iPXE only when `hw_collector_enabled` is true. With that flag false, DHCP and TFTP are not configured or started. A unit left from an earlier run is stopped and disabled. The fallback is static inventory, with no PXE.

| Client | Filename |
| --- | --- |
| user-class `iPXE` | `http://<isc_dhcpd_pxe_next_server>:<isc_dhcpd_ipxe_http_port>/ipxe/boot.ipxe` |
| architecture `00:07` or `00:09` (UEFI) | `ipxe.efi` over TFTP |
| any other architecture, including BIOS `00:00` | `ipxe.pxe` over TFTP |

The host is `isc_dhcpd_pxe_next_server`. The port defaults to `8080`, which is host httpd. Port 80 on this host is Quay. Set `isc_dhcpd_ipxe_boot_url` to replace the whole URL. Nothing in the role hardcodes a site address.

`ipxe.pxe` and `ipxe.efi` are staged into `/var/lib/tftpboot` and copied to `/var/www/html/ipxe`. `deploy_airgap_bastion.yml` does that when `hw_collector_enabled` is true, and it refuses a sha256 that does not match `versions.yml`. `boot.ipxe` is rendered to `/var/www/html/ipxe/boot.ipxe`. That is the file the HTTP URL names.

`hw_collector_enabled` gates this role in `setup_bastion.yml`, the iPXE staging, and the DHCP and TFTP roles.

## What this role does

- Renders `boot.ipxe` under the HTTP document root. The script's kernel and initrd URLs use `pxe_http_port`.
- Builds the discovery ramdisk when `build_ipa_image` is true.
- Warns when `bastion_ip`, `dhcp_interface`, or `dhcp_subnet` are still the example values.

The iPXE menu passes `chain=yes`, `wipe=strong`, and `BOOTIF=01-${netX/mac:hexhyp}` on the `kernel` line. `imgargs` after the kernel did not reliably show up in `/proc/cmdline`. `netX` is iPXE's name for the NIC that fetched the script. `hexhyp` writes that MAC in pxelinux hyphen form, and `01-` is the Ethernet hardware type. The kernel command line then carries `BOOTIF=01-aa-bb-cc-dd-ee-ff`.

## Variables

See `defaults/main.yml`. The values operators change most often:

| Variable | Default | What it does |
| --- | --- | --- |
| `bastion_ip` | `genesisIp`, or `192.0.2.10` | Address baked into `boot.ipxe`. |
| `pxe_http_port` | `8080` | Standalone HTTP port for the script. `deploy_airgap_bastion.yml` asserts this equals `isc_dhcpd_ipxe_http_port` and passes that one port to both roles. |
| `pxe_ipxe_menu_path` | `/var/www/html/ipxe/boot.ipxe` | Where `boot.ipxe` is written. |
| `collector_api_url` | genesis address and `collector_port` | `POST /api/inventory` on the collector. |
| `hw_discovery_kernel_console` | `console=tty0 console=ttyS0,115200` | Appended to every discovery kernel line, before `BOOTIF`, so output reaches the local console and the iLO virtual serial. |

## Typical usage

`setup_bastion.yml` and `deploy_airgap_bastion.yml` include `deploy_ipxe_menu.yml` when the collector is enabled. Cluster DHCP is applied later by `hw_process_discovered.yml`.

```yaml
- name: Deploy the iPXE boot menu
  ansible.builtin.include_role:
    name: hw_discovery
    tasks_from: deploy_ipxe_menu.yml
```

## Discovery report

The image posts one JSON document to `collector_api_url`. `mac` and `boot_mac` answer different questions.

`mac` is the first physical NIC. Names are sorted with `LC_ALL=C sort`. A NIC is physical when `/sys/class/net/<name>/device` exists. `lo` is excluded. Virtual interfaces are excluded too: bridges (a `bridge` sysfs directory, or a `br-*` name), bonds (a `bonding` directory, or a `bond*` name), VLANs (`DEVTYPE=vlan`), veth, tun/tap (a `tun_flags` file, `DEVTYPE` of `veth`/`tun`/`tap`, or a `veth*`/`tun*`/`tap*` name), and `docker*` / `virbr*` names. An address that is missing or all zeros is skipped and the next physical NIC is used. The stored value is lowercase and hyphen-separated (`52-54-00-00-00-11`), the same encoding this field has always used. When no physical NIC has a usable address, `mac` is `unknown`.

`boot_mac` is the NIC the machine PXE booted from, read from `BOOTIF` on `/proc/cmdline`. The accepted forms are pxelinux `01-aa-bb-cc-dd-ee-ff` and a plain colon MAC `aa:bb:cc:dd:ee:ff`, in either case. The report stores lowercase colon form (`aa:bb:cc:dd:ee:ff`). When `BOOTIF` is absent or malformed, `boot_mac` is JSON `null` and the script continues. `mac` uses hyphens and `boot_mac` uses colons, so normalize with `.replace('-', ':').lower()` before comparing them.

`nics` is the full `ip -j addr show` list, including `lo` and virtual interfaces.

`hw_collector` archives that JSON at `/var/lib/hardware-inventory/<primary_id>.json`. The archive keeps `mac` and `boot_mac`. `report_adapter.to_builder_inspection` copies `mac` onto the Builder inspection and uses it as a fallback node identity when the serial number and `primary_id` are unusable. The forwarded inspection includes `mac`. `boot_mac` stays on the archived report.

## Troubleshooting

`ipxe.pxe` is the all-drivers BIOS build. If a real HPE NIC fails under BIOS, `undionly.kpxe` is the fallback. This tree does not ship `undionly.kpxe`.

## Related roles

- `ocp_infra_isc_dhcpd` — DHCP filenames for BIOS, UEFI, and an iPXE user-class
- `ocp_infra_tftp` — TFTP service and iPXE binary staging
- `hw_collector` — receives the JSON reports from the discovery image
