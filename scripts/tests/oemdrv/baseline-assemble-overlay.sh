#!/bin/bash
# Replay the non-secret OEMDRV overlay from assemble-drive.sh at
# e601cb1ea42d5bd71bf4e65b08cd8729fbe0ef8e.
# Usage: baseline-assemble-overlay.sh <repo-root> <dest-dir>
# The marked block is the command list from that revision. The
# equivalence test refuses a baseline that drifts from it.
# This does not partition, mount, copy secrets, or write the ESP.
set -euo pipefail

root=${1:?repository root}
mnt=${2:?destination directory}
if [ -z "$mnt" ] || [ "$mnt" = "/" ]; then
    echo "Refusing destination." >&2
    exit 1
fi
mkdir -p "$mnt"

# overlay-from-main:begin
install -m 0644 "$root/payload/ks.cfg" "$mnt/ks.cfg"
install -m 0755 "$root/scripts/edge_secret.py" "$mnt/edge_secret.py"
install -m 0755 "$root/scripts/site-vault-id.sh" "$mnt/site-vault-id.sh"
site_file=$(bash "$root/scripts/site-env-path.sh" "$root")
install -m 0644 "$site_file" "$mnt/site.env"
install -m 0755 "$root/payload/apply-site.sh" "$mnt/apply-site.sh"
install -m 0644 "$root/payload/README.md" "$mnt/README.md"
install -m 0644 "$root/payload/RUN-UI-AND-COLLECTOR.md" "$mnt/RUN-UI-AND-COLLECTOR.md"
install -D -m 0644 "$root/collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml" "$mnt/imageset/4.20.36/ocp-isc.yaml"

rpm_src="$root/reference/old-edge/ocp-rpms"
if [ -d "$rpm_src" ]; then
    echo "Copying reference RPMs from reference/old-edge/ocp-rpms"
    mkdir -p "$mnt/ocp-rpms"
    cp -a "$rpm_src/." "$mnt/ocp-rpms/"
else
    echo "reference/old-edge/ocp-rpms is absent. The RPMs are the manual path." >&2
fi
if [ ! -d "$root/collections/edge_host/roles" ] || [ ! -d "$root/collections/edge_host/playbooks" ]; then
    echo "collections/edge_host is absent. The host play is copied from that tree." >&2
    exit 1
fi
rm -rf "$mnt/ansible"
mkdir -p "$mnt/ansible"
cp -a "$root/collections/edge_host/roles" "$mnt/ansible/roles"
cp -a "$root/collections/edge_host/playbooks" "$mnt/ansible/playbooks"
cp -a "$root/collections/edge_host/group_vars" "$mnt/ansible/group_vars"
cp -a "$root/collections/edge_host/host_vars" "$mnt/ansible/host_vars"
install -m 0644 "$root/collections/edge_host/ansible.cfg" "$mnt/ansible/ansible.cfg"
install -m 0644 "$root/collections/edge_host/hosts.yml" "$mnt/ansible/hosts.yml"
bash "$root/scripts/stage-version-pins.sh" "$root" "$mnt/ansible"
# overlay-from-main:end
# These two lines are not in the historical assemble script. Git cannot
# store mode 0600, and the relocate helper did not exist then.
chmod 0600 "$mnt/ansible/group_vars/all/edge_vars.yaml"
install -m 0755 "$root/scripts/relocate-ocp-config.sh" "$mnt/relocate-ocp-config.sh"
# The OpenShift install runner is newer than the historical scripts.
install -d -m 0755 "$mnt/edge"
install -m 0750 "$root/payload/edge/ocp-install-runner" "$mnt/edge/ocp-install-runner"
install -m 0644 "$root/payload/edge/ocp-install-runner.path" "$mnt/edge/ocp-install-runner.path"
install -m 0644 "$root/payload/edge/ocp-install-runner.service" "$mnt/edge/ocp-install-runner.service"
install -m 0644 "$root/payload/edge/ocp-install-runner.sysconfig" "$mnt/edge/ocp-install-runner.sysconfig"
