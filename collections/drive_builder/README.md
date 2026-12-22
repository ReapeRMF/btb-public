# btb.drive_builder

This tree runs on the connected workstation. `roles/btb` is the role. The playbooks only choose an action and apply that role. `./btb -i <your site hosts.yml> playbooks/<file>.yml` runs `collections/drive_builder/playbooks/<file>.yml`. Fetch, image build, and assemble also apply `roles/pull_secret`, which is a standalone role with its own example playbook and inventory.

`collections/edge_host` is the other tree. Assemble and refresh copy it to `ansible/` on the install drive, and the kickstart copies that directory onto the host. Do not put host roles in this tree.

Build-time component. Not published to Galaxy.

`build_images.yml` and `discovery.yml` read `ocp_metal_ui_enabled` and
`hw_collector_enabled` from role defaults and from
`site-example/inventory/group_vars/all/main.yml`. Both default to `true`.
`false` skips only those Ansible image tasks. Kickstart `%post` still
requires the archives. The discovery build asserts
`ansible_src/roles/hw_discovery/tasks/build-ipa.yml` before the IPA
image build. That tasks file is also in this repo at
`collections/edge_host/roles/hw_discovery/`. `ansible_src` still
defaults to `../git-repos/ansible`. `pull_secret` is still resolved
for every image build and is not a flag. The flag matrix is in
`collections/edge_host/README.md`.
