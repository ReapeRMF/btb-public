#!/usr/bin/env bash
# Install every exactly pinned package (pins/packages.yml
# btb_package_exact, today ansible-core 2.14.18) from ONLY the staged
# repositories in a throwaway container, then run `ansible --version`
# and a trivial localhost play. Any failure, or a version other than the
# pin, exits non-zero so fetch fails.
#
# Usage: ansible-closure-check.sh TRIM_DIR DVD_ISO REPOLIST
#   TRIM_DIR  cache/trim: request.json, and rpms/ for the RPM copies
#   DVD_ISO   the RHEL DVD, used for a repository fetch does not sync
#   REPOLIST  file with "REPOID=DIR" lines of the staged repositories
#
# Runs as the operator. The container is rootless podman with
# --network none and --security-opt label=disable, like the selection
# and closure containers (the maintainer kept label=disable, Dec 9, 2026).
set -uo pipefail

trim_dir=$1
dvd_iso=$2
repolist=$3
image=$4

list=${trim_dir}/ansible-closure.tsv
rpms=${trim_dir}/ansible-closure-rpms
rm -rf "$rpms"
mkdir -p "$rpms"

mapfile -t staged < <(sed '/^$/d' "$repolist")
staged_args=()
for item in "${staged[@]}"; do
  staged_args+=(--staged "${item%%=*}=/staged/${item%%=*}")
done
mounts=()
for item in "${staged[@]}"; do
  mounts+=(--volume "${item#*=}:/staged/${item%%=*}:ro")
done

podman run --rm --network none --security-opt label=disable \
  --volume "${BTB_ROOT}/scripts:/btb:ro" \
  --volume "${trim_dir}:/work" \
  "${mounts[@]}" \
  "$image" python3 /btb/repo_trim.py ansible-closure \
  --request /work/request.json --out /work/ansible-closure.tsv "${staged_args[@]}" \
  || { echo "ansible-closure: resolving the pinned install against the staged repositories failed." >&2; exit 1; }

if [[ ! -s $list ]]; then
  echo "ansible-closure: no exactly pinned package to test."
  exit 0
fi

declare -A pin_of=()
while IFS=$'\t' read -r pin source repo location nevra; do
  pin_of[$pin]=1
  base=${location##*/}
  if [[ $source == staged ]]; then
    dir=""
    for item in "${staged[@]}"; do
      [[ ${item%%=*} == "$repo" ]] && dir=${item#*=}
    done
    found=$(find "$dir" -name "$base" -type f -print -quit 2>/dev/null || true)
    if [[ -z $found ]]; then
      echo "ansible-closure: $nevra is listed in the staged $repo metadata but the RPM is missing." >&2
      exit 1
    fi
    cp -f "$found" "$rpms/$base" \
      || { echo "ansible-closure: could not copy $found to $rpms." >&2; exit 1; }
  else
    # A repository fetch does not sync (BaseOS and AppStream without an
    # entitlement) comes from the DVD. Find the RPM on the ISO.
    # Keep only xorriso's quoted path lines. The Fedora xorriso 1.5.8pl2
    # also prints its version banner on stdout (without a tty).
    # </dev/null: xorriso (a container wrapper in the lab) may read the
    # loop's input, which would skip the rest of the list.
    path=$(xorriso -indev "$dvd_iso" -find / -name "$base" </dev/null 2>/dev/null | grep "^'" | head -n 1 | tr -d "'")
    if [[ -z $path ]]; then
      echo "ansible-closure: $nevra is on the DVD metadata but not on $dvd_iso." >&2
      exit 1
    fi
    xorriso -osirrox on -indev "$dvd_iso" -extract "$path" "$rpms/$base" </dev/null >/dev/null 2>&1 \
      || { echo "ansible-closure: could not extract $path from $dvd_iso." >&2; exit 1; }
  fi
done < "$list"

pins=$(printf '%s\n' "${!pin_of[@]}" | sort | tr '\n' ' ')
podman run --rm --network none --security-opt label=disable \
  --volume "$rpms:/rpms:ro" \
  -e "PINS=${pins}" -e "BTB_ANSIBLE_CORE_PIN=${BTB_ANSIBLE_CORE_PIN:-}" \
  "$image" bash -euo pipefail -c '
    # Only the RPMs the pinned install needs, copied from the staged
    # repositories (and the DVD), installed into an empty installroot so
    # the packages of the image itself cannot conflict with or stand in for
    # them. No repository is enabled.
    root=/tmp/target
    # Run the installed binaries from the installroot without chroot
    # (rootless podman cannot bind-mount /dev/shm into a chroot, and
    # ansible-playbook needs it): the dynamic loader of the installroot
    # with its library path.
    inroot() {
      local loader
      loader=$(echo "$root"/lib64/ld-linux-*.so.* "$root"/lib/ld-linux-*.so.* | cut -d " " -f 1)
      "$loader" --library-path "$root/lib64:$root/usr/lib64:$root/lib:$root/usr/lib" \
        "$root/usr/bin/env" -i PATH="$root/usr/bin:$root/usr/sbin" HOME=/root "$@"
    }
    export root
    mkdir -p "$root"
    # ansible-playbook uses multiprocessing, which needs /dev/shm.
    rpm --root "$root" --initdb
    # --nogpgcheck is deliberate and does not weaken a check: this test
    # only proves the RPMs install together. Their signatures were already
    # checked, by reposync --gpgcheck and the rpmkeys --checksig prune for
    # staged RPMs, and the DVD is RHEL media that fetch verifies separately.
    dnf -q --installroot "$root" --releasever 9 --disablerepo="*" \
      --setopt=install_weak_deps=False --nogpgcheck install -y /rpms/*.rpm \
      >/tmp/install.log 2>&1 \
      || { cat /tmp/install.log >&2; echo "ansible-closure: installing $PINS from the staged RPMs failed." >&2; exit 1; }
    # the ansible-core scriptlets write /etc/ansible; make sure it runs
    # from the files in the installroot.
    inroot \
      "$root/usr/bin/python3" "$root/usr/bin/ansible" --version >/tmp/version.txt 2>&1 \
      || { cat /tmp/version.txt >&2; echo "ansible-closure: ansible --version failed." >&2; exit 1; }
    cat /tmp/version.txt
    printf -- "- hosts: localhost\n  gather_facts: false\n  tasks:\n    - ansible.builtin.ping:\n" > /tmp/btb-trivial.yml
    inroot \
      ANSIBLE_LOCALHOST_WARNING=False "$root/usr/bin/python3" "$root/usr/bin/ansible-playbook" -i localhost, -c local /tmp/btb-trivial.yml \
      || { echo "ansible-closure: the trivial localhost play failed." >&2; exit 1; }
    core=$(rpm --root "$root" -q --qf "%{VERSION}\n" ansible-core | head -n 1)
    for pin in $PINS; do
      if [[ $pin == ansible-core ]]; then
        want=${BTB_ANSIBLE_CORE_PIN#*:}; want=${want%%-*}
        if [[ $core != "$want" ]]; then
          echo "ansible-closure: installed ansible-core $core, pinned $want." >&2
          exit 1
        fi
        head -n 1 /tmp/version.txt | grep -q "core ${want}" \
          || { echo "ansible-closure: ansible --version does not report core ${want}." >&2; exit 1; }
      fi
    done
    echo "ansible-closure: OK, $PINS installed from the staged repositories and ran."
  '
