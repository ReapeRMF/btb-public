# Fetch iPXE from the tagged v2.0.0 release archive

The connected seed needs BIOS and UEFI iPXE binaries whose bytes do not change between runs. A tag on the upstream release is that source. The edge host only copies the staged files.

- Status: accepted. Written 2026-12-03.
- Rule: fetch on the connected seed only. Every fetched file has a sha256 and a mismatch fails closed. Secure Boot stays off during discovery. No shim and no signing.

## Context

The previous pins named two rolling builds, `ipxe.pxe` and `x86_64-efi/snponly.efi`, and stored their sha256. Those digests no longer match the published files (checked 2026-12-03), so `collections/edge_host/playbooks/seed_airgap_bundle.yml` fails closed. On that same day the rolling BIOS file's header is the 64-bit PCBIOS build (`0764`), not the 32-bit `bin/ipxe.pxe` image.

`github.com/ipxe/ipxe` has one GitHub release, `v2.0.0`, published 2026-03-06. Its assets include `ipxeboot.tar.gz` (network boot files for BIOS and UEFI). The BIOS and UEFI binaries are members of that archive. They are not separate release assets. The release is the newest tag that ships them.

DHCP still offers `ipxe.pxe` to BIOS (architecture `00:00` and anything that is not UEFI `00:07` or `00:09`) and `ipxe.efi` to UEFI. Those staged names stay.

## Provenance

Upstream is `ipxe/ipxe` tag `v2.0.0`, commit `12798ec29aa8a64d8675c4378b99f5fe28447afb`, released 2026-03-06. The licence is GPLv2 with the UBDL exception (`COPYING`, `COPYING.GPLv2`, `COPYING.UBDL`). The matching source is that same tag. `ipxe_source_commit` in `pins/versions.yml` records the commit. It is not a download checksum.

## Decision

1. `ipxe_version` is `v2.0.0`. `ipxe_archive_url` is `https://github.com/ipxe/ipxe/releases/download/v2.0.0/ipxeboot.tar.gz`. The seed fetches that variable. `ipxe_archive_mirror_url`, when set, replaces it. The drive-builder pin check rebuilds the GitHub URL from `ipxe_version` and refuses any other `ipxe_archive_url`.
2. The download checks `ipxe_archive_sha256`. After extraction, `ipxe.pxe` must match `ipxe_pxe_sha256`, and both UEFI members must match `ipxe_efi_full_sha256` and `ipxe_efi_snponly_sha256`. A miss stops the play, including a bad `full` pin on a default seed. A copy already at `ipxe_binaries/ipxeboot-<ipxe_version>.tar.gz` whose sha256 matches is not downloaded. The archive and the extracted `ipxeboot/` tree stay in the payload directory. The seed does not write a flat `ipxe.efi`.
3. BIOS is archive member `ipxeboot/i386/ipxe.pxe`, staged as `ipxe.pxe`. Upstream `make bin/ipxe.pxe` is that file: `DEFAULT_ARCH` is i386 and `DEFAULT_PLATFORM` for i386 is pcbios, and `ipxe.pxe` is the all-drivers image (`undionly.kpxe` is the UNDI-only image, and this tree still does not ship it). The archive's top-level `ipxe.pxe` is a symlink to `x86_64/ipxe.pxe`. i386 is chosen because it runs on any x86 CPU, while x86_64 needs a 64-bit CPU. The seed does not follow the symlink.
4. The edge sets `ipxe_efi_build` in host or group inventory (`host_vars` or `group_vars`) and copies that archive member to `ipxe.efi`. The role default is `snponly`: `ipxeboot/x86_64/snponly.efi` (`ipxe_efi_snponly_sha256`), the firmware SNP driver. `full` copies `ipxeboot/x86_64/ipxe.efi` (`ipxe_efi_full_sha256`) and uses iPXE's own NIC drivers. Set it only where SNP misbehaves. Switching the NIC driver has caused boot failures. An invalid value fails closed. Secure Boot files under `x86_64-sb/` are not used. The staged name stays `ipxe.efi`, so DHCP is unchanged. The seed does not choose the member.

Digests of the `v2.0.0` asset, from `sha256sum` of the download and of `tar -xOzf` on the members:

| File | sha256 |
| --- | --- |
| `ipxeboot.tar.gz` | `01a526d4cc791fc30362259c609d6c506cc64a7bdff51b9a5eb788354e17eee1` |
| `ipxeboot/i386/ipxe.pxe` | `a0f144a5f7e10e567d189606c6c2320c1f43a228f9fb6148e7e52f5009fd789f` |
| `ipxeboot/x86_64/snponly.efi` (`snponly`, the default UEFI build) | `f61c2ce34e05d7d857633df2e512d547df75b6aa18b2da152a7c9af222cfe28f` |
| `ipxeboot/x86_64/ipxe.efi` (`full`, opt-in) | `868aa34057ff416ebf2fdfb5781de035e2c540477c04039198a9f8a9c6130034` |

The archive digest is also the `digest` field on the GitHub release asset.

## Alternatives considered

- Keep the rolling builds: rejected. The checksums already drifted, and the BIOS file's architecture moved.
- Build `bin/ipxe.pxe` and `bin-x86_64-efi/snponly.efi` from a sha256-pinned source tarball inside the builder container: not required. The tagged release already ships those binaries.
- Follow the top-level `ipxe.pxe` symlink: not the staged BIOS file. i386 runs on any x86 CPU. The x86_64 PCBIOS build needs a 64-bit CPU.
- Make `full` the default: not taken. Switching off the firmware SNP driver has caused boot failures. `full` stays opt-in for a NIC or firmware where SNP misbehaves.

## Addendum: `ipxe_efi_build` selects the UEFI binary

Written 2026-12-03. The first version of this ADR staged only `ipxeboot/x86_64/snponly.efi` and pinned `ipxeboot/x86_64/ipxe.efi` without staging it. Decision point 4 now selects the member with `ipxe_efi_build`. The default stays `snponly`.

`snponly` uses the firmware SNP driver. The edge copies that member to `ipxe.efi` unless inventory says otherwise. `full` uses iPXE's own NIC drivers and is opt-in, set per host or group in `host_vars` or `group_vars`, for a NIC or firmware where SNP misbehaves. `full` has not been through the PXE rig and is opt-in for that reason and because switching the NIC driver has caused boot failures.

`ipxe_efi_build` accepts `full` or `snponly`. Any other value fails closed. The staged filename is still `ipxe.efi`. BIOS is still `ipxe.pxe`. DHCP is unchanged.
