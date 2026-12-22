# Build the Builder

This repository builds a RHEL install drive for an air-gapped OpenShift edge host. The drive is the handoff between two components that run in different places.

## Language

**Drive builder**:
The component that fetches, builds images, and assembles or refreshes the install drive. It runs on the builder workstation, never on the target.
_Avoid_: builder role (too narrow; the role is one piece of this component)

**Edge host**:
The component that first-boots and runs the runtime automation on the installed target. Its Ansible tree is copied from the drive.
_Avoid_: target (ambiguous), edge play (one playbook, not the component)

**OEMDRV**:
The labeled ext4 volume on the install drive that holds the kickstart, the installer tree, and the overlay the edge host consumes. It is the contract surface between the drive builder and the edge host.

**Site inventory**:
The Ansible inventory that identifies a site (`site_name` and its `group_vars`). Each site gets its own custom drive. The repo ships `site-example/inventory/` with fake values only (TEST-NET-1 `192.0.2.0/24`, VLAN 1). **Loud warning:** those example values are fake and must never be used on a real site. A real site inventory lives outside the repo.
_Avoid_: profile, a site-name variable, directory profile

**Pins**:
Repo-level product data in `pins/` (`versions.yml` and `catalog.yml`). It names the default OpenShift version and the checksums that go with it. A site inventory `group_vars/all` may override the version; the drive builder asserts that a matching checksum is pinned.
_Avoid_: `versions.yml` alone (that file is one pin, not the concept)

**Payload**:
The `payload/` directory, kept as the OEMDRV-root folder (`ks.cfg`, boot files, `apply-site.sh`) because the CI boot-blob guard pins those paths.

**Component**:
A directory with its own README, `requirements.yml`, defaults, argument specs and tests. The edge host component is the in-repo collection `collections/edge_host` (`btb.edge_host`). Its role directories are flat snake_case names such as `ocp_infra_dns`. It is not published to Ansible Galaxy. The drive builder component is the in-repo collection `collections/drive_builder` (`btb.drive_builder`). It builds the OEMDRV drive. It is not published to Ansible Galaxy. FQCN role calls (`btb.edge_host.<role>`) wait for a later change. The old nested names and the rewrite command are in [docs/upgrading.md](docs/upgrading.md).
_Avoid_: a published Galaxy collection, or calling a role by its old nested name

**Optional component**:
A piece the product can run without; callers must tolerate its absence. Optional components get a `<component>_enabled` flag whose default keeps today's behaviour.

**Hard dependency**:
A piece that must be present for this piece to work. The OEMDRV contract paths the kickstart marks required are hard dependencies of the install.

**Staged-drive diff**:
The unified diff from `scripts/oemdrv-manifest.sh --diff` of two directory-staged OEMDRV overlays. Every PR that changes the drive must show only the changes that PR lists.
