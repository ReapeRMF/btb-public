#!/bin/bash
# Replay the non-secret overlay from refresh-automation.sh at
# e601cb1ea42d5bd71bf4e65b08cd8729fbe0ef8e.
# Usage: baseline-refresh-overlay.sh <repo-root> <dest-dir>
# Does not rewrite ks.cfg, copy RPMs, or reinstall the html/ scripts.
set -euo pipefail

root=${1:?repository root}
mnt=${2:?destination directory}
if [ -z "$mnt" ] || [ "$mnt" = "/" ]; then
    echo "Refusing destination." >&2
    exit 1
fi
mkdir -p "$mnt"

# overlay-from-main:begin
mkdir -p "$mnt/ansible"
rsync -a --delete \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    "$root/collections/edge_host/roles/" "$mnt/ansible/roles/"
rsync -a --delete \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    "$root/collections/edge_host/playbooks/" "$mnt/ansible/playbooks/"
rsync -a --delete \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    "$root/collections/edge_host/group_vars/" "$mnt/ansible/group_vars/"
rsync -a --delete \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    "$root/collections/edge_host/host_vars/" "$mnt/ansible/host_vars/"
install -m 0644 "$root/collections/edge_host/ansible.cfg" "$mnt/ansible/ansible.cfg"
install -m 0644 "$root/collections/edge_host/hosts.yml" "$mnt/ansible/hosts.yml"
bash "$root/scripts/stage-version-pins.sh" "$root" "$mnt/ansible"

site_file=$(bash "$root/scripts/site-env-path.sh" "$root")
install -m 0644 "$site_file" "$mnt/site.env"
install -m 0755 "$root/scripts/edge_secret.py" "$mnt/edge_secret.py"
install -m 0755 "$root/scripts/site-vault-id.sh" "$mnt/site-vault-id.sh"
install -m 0755 "$root/payload/apply-site.sh" "$mnt/apply-site.sh"
install -m 0644 "$root/payload/README.md" "$mnt/README.md"
install -m 0644 "$root/payload/RUN-UI-AND-COLLECTOR.md" "$mnt/RUN-UI-AND-COLLECTOR.md"
install -D -m 0644 "$root/collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml" \
    "$mnt/imageset/4.20.36/ocp-isc.yaml"
# overlay-from-main:end
# These two lines are not in the historical refresh script.
chmod 0600 "$mnt/ansible/group_vars/all/edge_vars.yaml"
install -m 0755 "$root/scripts/relocate-ocp-config.sh" "$mnt/relocate-ocp-config.sh"
# The OpenShift install runner is newer than the historical scripts.
install -d -m 0755 "$mnt/edge"
install -m 0750 "$root/payload/edge/ocp-install-runner" "$mnt/edge/ocp-install-runner"
install -m 0644 "$root/payload/edge/ocp-install-runner.path" "$mnt/edge/ocp-install-runner.path"
install -m 0644 "$root/payload/edge/ocp-install-runner.service" "$mnt/edge/ocp-install-runner.service"
install -m 0644 "$root/payload/edge/ocp-install-runner.sysconfig" "$mnt/edge/ocp-install-runner.sysconfig"
