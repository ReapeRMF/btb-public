# Split the drive builder and the edge host, and define sites by inventory

One repo mixed two jobs that run in different places, and identified a site by a directory name. This repo will hold two component directories — the drive builder and the edge host — and a site will be an inventory. The split is a restructure only: a drive built afterwards must boot and install the same way.

- Status: accepted. Written 2026-12-01 (America/New_York) and refreshed the same day after PR #7 merged to `the private source repository` main @ `f3a91460a28f1025f9ac7c06e82a80637f31e324`.
- Rule: restructure only. `payload/grub.cfg` and `payload/syslinux.cfg` stay byte-identical. No encrypted drive, no OpenSCAP, no FIPS change, and no firewall changes in the kickstart. ks.cfg itself may change when a later PR needs it, provided those constraints hold and the staged-drive diff lists every expected change.

The path list the kickstart reads, and how to prove a staged-drive diff, are in [docs/oemdrv-contract.md](../oemdrv-contract.md). Terms are in [GLOSSARY.md](../../GLOSSARY.md).

## Context

| Job | Runs on | Today lives in |
|---|---|---|
| Drive builder: fetch, build images, assemble, refresh the OEMDRV volume | the builder workstation, never on the target | `collections/drive_builder/`, `scripts/`, `build/`, `inventory/`, `btb`, `ansible.cfg` |
| Edge host: first boot and runtime automation | the edge host, copied from OEMDRV | `collections/edge_host/` (roles, playbooks, baked group_vars), `payload/apply-site.sh` |

The two meet only at the OEMDRV volume. Site identity used to be a directory name in the profile tree, a profile variable, `config_root_path`, the Semaphore backup, and the kickstart. That name is gone from the repo, the drive, and the installed host. Site values come from baked group_vars, `site.env` plus install-time prompts, and, when the RPM is present, the generic `/var/ocp-config` fallback.

> Note (later change): the example site moved to `site-example/` (`site-example/inventory/`, `site-example/site.env`). The paths `inventory/example/` and `payload/site.env.example` named below are now compatibility symlinks into `site-example/`.

## Decision

1. One repo, two components first: the **drive builder** and the **edge host**. A later split into two repos is possible once the OEMDRV contract is pinned and tested (`docs/oemdrv-contract.md`).
2. A site is an inventory. Each site gets its own custom drive. Site identity is data in the inventory (`site_name`).
3. The profile directory name is gone entirely: no media-only legacy constant, no profile variable, no profile-named path in the repo, on the drive, or on the installed host. Real site values stay out of the repo. Removal of that name landed in PR4 (repo, drive, ks, plays, and the host fallback path). The flat layout landed in PR5.
4. Builder: generic `inventory/example/` with fake values only (TEST-NET-1 `192.0.2.0/24`, VLAN 1, loud warning while in use). No `inventory =` in `ansible.cfg`; builds need `-i <site hosts.yml>`. Real sites may live outside the repo. Leave legacy-profile, B and baremetal alone. Two inventories stay; the ocp-metal-ui repoint is a later, separate effort.
5. Release pins (`versions.yml`, `catalog.yml`) are product data. They live in one repo-level `pins/` directory. That directory holds the default OpenShift version and the checksums that go with it. A site inventory `group_vars/all` may override the version; the drive builder asserts that a matching checksum is already pinned. Pins are still staged to the same media path the play already reads. The link test and `scripts/versions.py` always read the repo files in `pins/`; they do not apply that override. Fetch and assemble use the effective release.
6. Edge host layout is flat: `/var/lib/edge-ansible/` holds `ansible.cfg`, `hosts.yml`, `group_vars/all/`, `host_vars/`, `playbooks/`, `roles/`, `collections/`. No `group_vars` under `playbooks/`. `config_root_path` is not an inventory path. It remains the generic staging root `/var/ocp-config` for imageset and cluster-install files until the RPM fallback is retired (PR9).
7. ocp-metal-ui is a later, separate effort. This work keeps two inventories and leaves the UI and its workspace unchanged. The UI does not write under `/var/lib/edge-ansible`.
8. Bake `group_vars/all` from what is in the repo plus `edge_vars.yaml`. PR4 lists every key and which ones come only from the configurator RPM (`docs/baked-group-vars.md`). Do not copy real site values from that RPM into the repo. Keep the RPM / `/var/ocp-config` path as a fallback until a baked inventory has been tested on real metal; then retire it (PR9). The fallback is extracted to the generic `/var/ocp-config` root, never a profile-named directory, on the installed host.
9. Install-time `%pre` answers (network, hostname, VLAN, NIC) win over baked defaults. The site inventory supplies the defaults that become `site.env` on the drive; first-boot patching stays.
10. Optional components get `<component>_enabled` flags whose defaults keep today's behaviour.
11. "Component" means a directory with its own README, `requirements.yml`, defaults, argument specs and tests, using the legacy nested role names. Galaxy-format collections (flat role names, FQCN) wait for the repo split.
12. `payload/` stays as the OEMDRV-root folder (`ks.cfg`, `grub.cfg`, `syslinux.cfg`, `apply-site.sh`, `site.env.example`, README files) because the CI boot-blob guard pins those paths. The two components will live under `collections/`:

    ```
    collections/drive_builder/   build-time only
    collections/edge_host/       edge host tree copied onto the target
    payload/                     OEMDRV root files (name kept: CI guard)
    inventory/example/           fake-value example site
    pins/                        versions.yml and catalog.yml
    build/                       container recipes (until the service-images repo)
    ```

13. ks.cfg may change in the PRs that need it (profile removal and the flat layout). Each such PR keeps the same boot and install behaviour under the constraints at the top of this ADR, and is proven by green CI plus a staged-drive diff that shows only the expected changes. the maintainer tests on real metal at the end of the sequence, before the RPM fallback is retired.
14. Every PR is small, draft, restructure only, and is reviewed (max two rounds). Nothing is merged or pushed to main by the bots.

## ks.cfg constraints that remain

The profile-name removal and the flat layout have landed. The kickstart:

- copies `ansible/roles`, `ansible/playbooks`, `ansible.cfg`, `hosts.yml`, `group_vars/`, and `host_vars/` to `/var/lib/edge-ansible`;
- runs `ansible-playbook -c local` with `ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg` and `-i /var/lib/edge-ansible/hosts.yml`;
- treats the configurator RPM as optional and, when it is present, extracts it to `/var/ocp-config/`;
- calls apply-site against `/var/lib/edge-ansible/group_vars/all/site.yml` and, for the Semaphore bundle only, that bundle's `group_vars/all.yaml`.

It does not require a profile directory on the media, it does not hardwire a profile name, and it does not write an INI inventory.

Line numbers for those behaviours were recorded against the kickstart blob at main @ `03a1796` (2306 lines, `8574341…`) and are listed in `docs/oemdrv-contract.md`. PR #6 edited the EDGE-SECRET blocks, so a few nearby numbers may have shifted. Paths and behaviours are unchanged.

`scripts/check-boot-blobs.sh` still fails if `payload/ks.cfg`, `payload/grub.cfg` or `payload/syslinux.cfg` are renamed or if grub/syslinux differ from main. The ks.cfg identity check (`payload/ks.cfg.normalized.sha256`) will need a deliberate update in any PR that edits ks.cfg outside the EDGE-SECRET blocks.

## Consequences

- PR1 of this sequence landed as GitHub PR #7 on main @ `f3a9146`. `scripts/stage-drive-payload.sh` stages the repo-sourced overlay. `scripts/oemdrv-manifest.sh --diff` is the per-PR proof. How to run that diff, including that the stager dest has no ESP boot files, is in `docs/oemdrv-contract.md` section 8. Every later PR must show a diff that contains only the changes that PR lists.
- `.ansible-lint-ignore` has 226 path-keyed entries under `collections/edge_host/...`. PR6 rewrote those prefixes.
- Main has no branch protection (`protected: false`). "CI required" is not enforced by GitHub today.
- The configurator RPM's own payload may still contain a profile directory. PR4 extracts it to `/var/ocp-config/` so that directory is not left on the installed host.

## Alternatives considered

- Two tracks with a media-only compat shim for the old profile name: rejected. The profile name must disappear from the repo, the drive, and the host.
- Move everything in one PR: unreviewable, no equivalence proof. Rejected.
- Galaxy-format collections now: renames roles the kickstart and the edge play still use. Waits for the repo split.
- Repoint ocp-metal-ui at `/var/lib/edge-ansible` in this sequence: deferred; the UI's delete of `host_vars/*.yml` would risk wiping edge host_vars. Later, separate effort.

## PR sequence

PR1 safety net (landed as GitHub PR #7: staging script, manifest/diff, contract test, CI) · PR2 docs (this ADR + contract + glossary) · PR3 builder inventory + repo-level pins, including the OpenShift version default, site override, and checksum assert · PR4 removes the profile name from repo, drive, ks, plays, and the host fallback path; bake group_vars; keep the RPM fallback · PR5 flat `/var/lib/edge-ansible` layout (ks + staging) · PR6 moves the edge tree to `collections/edge_host` · PR7 `builder/` → `collections/drive_builder` · PR8 `<component>_enabled` flags · after metal test, optional PR9 retire the RPM fallback.
The ocp-metal-ui repoint is not in this sequence.
