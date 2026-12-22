# Example site (`site-example/`)

This directory is a fake example site. Every value in it is a placeholder:

- Network: TEST-NET-1 `192.0.2.0/24` (RFC 5737), VLAN 1.
- Domain: `example.internal`.
- MAC addresses: QEMU-style `52:54:00:xx:xx:xx`.
- Secrets: `vault/edge-secrets.yml.example` holds only `REPLACE_WITH_...` placeholders and is never staged.

It is not a real site. The tools print a loud warning while it is in use.

## Use it for your own site

1. Copy this directory outside the checkout: `cp -a site-example ~/my-site`.
2. Edit `~/my-site/site.env`, `~/my-site/inventory/`, and `~/my-site/edge/` with your site values, and remove the `btb_site_example_marker` key.
3. Copy `vault/edge-secrets.yml.example` to `~/my-site/vault/edge-secrets.yml`, replace every placeholder, and encrypt it with your own strong vault password (`ansible-vault encrypt`).
4. Run the build with `BTB_SITE_DIR=~/my-site`.

## Media and binaries

This repository contains no binaries: no RHEL DVD ISO, no RPM, no container image archive, and no boot blobs beyond the text boot configuration files. Download the RHEL DVD ISO and the OpenShift client, installer, and RHCOS images from your own Red Hat subscription. The expected file names and versions are in `pins/versions.yml`, and `secrets/rhel-dvd.sha256.example` shows where the DVD checksum goes.

## Optional site roles

Optional extra hardening roles are not shipped here. If your site has them, put them in `$BTB_SITE_DIR/roles/extra_roles/` and set `custom_site_role_enabled: true`. The default is `false`.
