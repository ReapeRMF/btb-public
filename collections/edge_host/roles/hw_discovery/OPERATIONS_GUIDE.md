# PXE hardware discovery

Secure Boot must be off before a machine PXE-boots for hardware discovery. iPXE is unsigned and there is no shim.

That applies to the iPXE chain. This product does not add a signed shim.

DHCP and TFTP run only when `hw_collector_enabled` is true. When it is false they are not configured or started, and a `dhcpd` or `tftp` unit left from an earlier run is stopped and disabled. Config files stay. The fallback is static inventory, with no PXE.

## Boot chain

The DHCP role is `ocp_infra_isc_dhcpd`.

1. The firmware sends a PXE request.
2. A client whose user-class is `iPXE` receives `http://<next-server>:<port>/ipxe/boot.ipxe`. The host is `isc_dhcpd_pxe_next_server`. The port is `isc_dhcpd_ipxe_http_port`, default `8080`.
3. UEFI architecture `00:07` or `00:09` receives `ipxe.efi` over TFTP.
4. Any other architecture, including BIOS `00:00`, receives `ipxe.pxe` over TFTP.
5. iPXE loads `boot.ipxe` from host httpd. The script is `/var/www/html/ipxe/boot.ipxe`. Its kernel line includes `hw_discovery_kernel_console` so the discovery output reaches the iLO virtual serial, then `BOOTIF=01-${netX/mac:hexhyp}` so the report can record the NIC that PXE booted. `netX` is that NIC. Kernel and initrd URLs use the same HTTP port. The kernel lines have no `ip=`, so `BOOTIF` only tells dracut which NIC to bring up.

## Files the client must find

| Path | What it is |
| --- | --- |
| `/var/lib/tftpboot/ipxe.pxe` | BIOS iPXE binary. sha256 is `ipxe_pxe_sha256`. |
| `/var/lib/tftpboot/ipxe.efi` | UEFI iPXE binary. Set `ipxe_efi_build` in the edge host or group inventory (`host_vars` or `group_vars`). The default is `snponly`, which copies `ipxeboot/x86_64/snponly.efi` (the firmware SNP driver, pin `ipxe_efi_snponly_sha256`). `full` is opt-in where SNP misbehaves and copies `ipxeboot/x86_64/ipxe.efi` (pin `ipxe_efi_full_sha256`). Switching the driver has caused boot failures. The filename stays `ipxe.efi`. |
| `/var/www/html/ipxe/boot.ipxe` | Menu the HTTP filename points at. |
| `/var/www/html/ipxe/ipxe.pxe` and `ipxe.efi` | Same binaries, same checksums, kept next to the menu. |

`deploy_airgap_bastion.yml` stages the binaries when `hw_collector_enabled` is true. A missing pin, a missing file, or a checksum mismatch stops the play. The binaries are not copied when the flag is false, and DHCP and TFTP are not started.

Variable names and the role interface are in `README.md` next to this file.

## Troubleshooting

`ipxe.pxe` is the all-drivers BIOS build. If a real HPE NIC fails under BIOS, `undionly.kpxe` is the fallback. This tree does not ship `undionly.kpxe`.

Discovery kernel output uses `hw_discovery_kernel_console`, default `console=tty0 console=ttyS0,115200`, so it shows on the iLO virtual serial as well as the local console.
