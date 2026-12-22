# Payload pieces

This is the place to look, and the place to drop a file by hand.
A file that is already here is not downloaded again.

| Directory | What it holds |
| --- | --- |
| `images/` | Quay, PostgreSQL, Valkey, BIND, DHCP, TFTP, UI, and the other image tars |
| `repos/` | EPEL. BaseOS and AppStream are filled on the drive from the RHEL DVD |
| `iso/` | A link to the RHCOS live ISO |
| `imagesets/` | The oc-mirror imageset for each OpenShift release |
| `openshift/` | `oc`, `openshift-install`, `oc-mirror`, and the RHCOS ISO |
| `collections/` | Ansible collection tarballs |
| `rpms/` | MariaDB |
| `semaphore/` | The Semaphore RPM |
| `secrets/` | Vault password, pull secret, kickstart secrets, and `ks.cfg.working` |

The kickstart tree stays in `payload/`. `payload/ks.cfg` is the template.
The install drive still receives `html/pub/images`, `html/pub/repos`, and
`imageset`. Those stage paths point here. The drive copy follows the
links and writes real files, so the kickstart paths do not change.
Assemble then hardlinks the DVD `BaseOS` and `AppStream` trees into
`html/pub/repos` on the drive. Kickstart copies that whole `html` tree
to `/var/www/html` on the host, so the host has BaseOS, AppStream, and EPEL.

The ImageSetConfiguration is `collections/drive_builder/roles/btb/files/<version>/ocp-isc.yaml`.
Assemble and refresh install it on the drive at
`imageset/<version>/ocp-isc.yaml`. The mirror tar stays in `imagesets/`.

Versions are `pins/versions.yml`.
`./btb -i <your site hosts.yml> playbooks/fetch.yml` retrieves a missing published piece.
`./btb -i <your site hosts.yml> playbooks/build_images.yml` builds a missing authored image,
including the IPA builder and the hw-interrogator. A complete archive
is left in place.
