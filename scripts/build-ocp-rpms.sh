#!/bin/bash
# Build the four custom RPMs when matching specs are present.
# The specs currently in the Ansible tree do not produce the NEVRAs on the
# reference drive. This script refuses to build those other packages and
# call them the drive set.
set -euo pipefail

src=${1:?ansible source tree}
out=${2:?output directory}

required=(
    "legacy-ansible-roles 1.0.0 rc1"
    "legacy-ansible-playbooks 1.0.0 rc1"
    "legacy-configurator-data 1.0.0 rc1"
    "extra-site-ansible-roles 1.0.0 1"
)

mapfile -t specs < <(find "$src" -name '*.spec' -type f | sort)
found=()
for spec in "${specs[@]}"; do
    name=$(awk '/^Name:/ { print $2; exit }' "$spec")
    version=$(awk '/^Version:/ { print $2; exit }' "$spec")
    release=$(awk '/^Release:/ { print $2; exit }' "$spec")
    found+=("${name} ${version} ${release} ${spec}")
done

missing=0
for need in "${required[@]}"; do
    match=0
    for have in "${found[@]}"; do
        if [[ "$have" == "$need "* ]]; then
            match=1
            break
        fi
    done
    if [ "$match" -ne 1 ]; then
        echo "MISSING SPEC: $need" >&2
        missing=1
    fi
done

if [ "$missing" -ne 0 ]; then
    echo "Specs that are present:" >&2
    printf '  %s\n' "${found[@]}" >&2
    echo "The reference drive installs the four NEVRAs above. The specs in this tree do not match them." >&2
    exit 2
fi

mkdir -p "$out"
echo "Matching specs found. rpmbuild is not wired until each spec's Source0 layout is confirmed." >&2
exit 2
