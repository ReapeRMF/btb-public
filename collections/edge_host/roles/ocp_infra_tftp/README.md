# Ansible role: `ocp_infra_tftp`

Serve PXE files from `/var/lib/tftpboot` with the `localhost/tftp:latest` container.

`stage-ipxe.yaml` is a separate task file. `deploy_airgap_bastion.yml` includes it when `hw_collector_enabled` is true. It copies `ipxe.pxe` and the selected UEFI archive member to `ipxe.efi` in the TFTP root and `/var/www/html/ipxe`. Set `ipxe_efi_build` in the edge host or group inventory (`host_vars` or `group_vars`). The role default is `snponly`, the firmware SNP driver (`ipxeboot/x86_64/snponly.efi`, pin `ipxe_efi_snponly_sha256`). `full` is opt-in where SNP misbehaves and copies `ipxeboot/x86_64/ipxe.efi` (pin `ipxe_efi_full_sha256`), using iPXE's own NIC drivers. Switching the driver has caused boot failures. The seed does not choose the member and does not write a flat `ipxe_binaries/ipxe.efi`. Nothing else reads that flat file. The staged filename stays `ipxe.efi`. BIOS stays `ipxe.pxe`. A mismatch names `ipxe_efi_build`, the member, and the pin, and fails closed. The same flag gates the DHCP and TFTP role includes. With the flag false those services are stopped and disabled, and this staging step does not run.

DHCP offers `ipxe.pxe`, `ipxe.efi`, or the HTTP iPXE script. This role serves those files from the TFTP root. It does not render a BIOS or UEFI netboot menu. The DHCP filenames do not change when `ipxe_efi_build` changes.

Secure Boot must be off during PXE discovery. iPXE is unsigned and there is no shim.

## Role variables

| Variable | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `tftp_image` | `str` | No | `localhost/tftp:latest` | Container image that serves TFTP. |
| `tftp_listen_address` | `str` | No | `genesisIp` or `192.0.2.10`, port 69 | Address and port `in.tftpd` binds. |
| `tftp_publish_rhel97` | `bool` | No | `false` | Copy a RHEL 9.7 installer kernel into the TFTP root. Leave this false. |
| `tftp_rhel97_dir` | `str` | No | `~/artifacts/pxe/rhel-9.7` | Source directory used only when `tftp_publish_rhel97` is true. |
| `tftp_root` | `str` | No | `/var/lib/tftpboot` | Directory the TFTP service serves. |
| `tftp_unit_path` | `str` | No | `/etc/systemd/system/tftp.service` | Unit file this role writes. |
| `tftp_apply_runtime` | `bool` | No | `true` | Check podman, stop the host socket, open the firewall, and start the unit. |
| `tftp_ipxe_root` | `str` | No | `{{ tftp_root }}` | Directory that receives `ipxe.pxe` and `ipxe.efi`. The default follows `tftp_root`. |
| `tftp_ipxe_http_dir` | `str` | No | `/var/www/html/ipxe` | HTTP directory that receives the same binaries. |
| `tftp_ipxe_payload_dir` | `str` | No | empty | Payload directory `stage-ipxe.yaml` reads. Empty fails that task file. |
| `ipxe_efi_build` | `str` | No | `snponly` | `full` or `snponly`. Set in edge `host_vars` or `group_vars`. Chooses which payload member is copied to `ipxe.efi`. |
| `ipxe_pxe_sha256` | `str` | No | from `versions.yml` | Pinned sha256 of `ipxe.pxe`. Staging fails closed on a mismatch. |
| `ipxe_efi_full_sha256` | `str` | No | from `versions.yml` | Pinned sha256 of `ipxeboot/x86_64/ipxe.efi`. Checked when `ipxe_efi_build` is `full`. |
| `ipxe_efi_snponly_sha256` | `str` | No | from `versions.yml` | Pinned sha256 of `ipxeboot/x86_64/snponly.efi`. Checked when `ipxe_efi_build` is `snponly`. |
| `ipxe_efi_full_member` | `str` | No | from `versions.yml` | Archive member copied to `ipxe.efi` when `ipxe_efi_build` is `full`. |
| `ipxe_efi_snponly_member` | `str` | No | from `versions.yml` | Archive member copied to `ipxe.efi` when `ipxe_efi_build` is `snponly`. |
