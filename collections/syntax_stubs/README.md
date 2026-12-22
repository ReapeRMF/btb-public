# Syntax-check stubs

Empty modules for names CI does not install: `infra.quay_configuration`,
`ansible.mysql`, and `community.libvirt.virt_install`. The lint step puts
this directory first on `ANSIBLE_COLLECTIONS_PATH` so those names resolve.
The installed `community.libvirt` collection has no `virt_install` module.

These files are not copied onto the drive and they are not a substitute
for `collections/edge_host/requirements.yml`. Do not add stubs for
collections that file already pins.
