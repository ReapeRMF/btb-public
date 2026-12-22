#!/bin/bash
# Partition the named whole disk and copy a prepared stage onto it.
# The playbook calls this only after the operator confirms erasure.
# This script checks the device again before any write.
# A signature wipe is not a full-disk zero. It runs only after the
# system-disk, confirmation, secret, bootloader, stage, and DVD checks.
set -euo pipefail

device=${1:?device}
stage=${2:?stage directory}
root=${3:?repository root}

# Where the site secrets live: $BTB_SITE_DIR/secrets when BTB_SITE_DIR is
# set, else the legacy <repo>/secrets (scripts/site-dir.sh).
# shellcheck source=scripts/site-dir.sh
source "$root/scripts/site-dir.sh"
btb_resolve_site_dir "$root"
secrets_dir=$BTB_SITE_SECRETS_DIR

progress() {
    printf '%s\n' "$*"
    if [ -n "${BTB_PROGRESS_LOG:-}" ]; then
        printf '%s\n' "$*" >> "$BTB_PROGRESS_LOG" 2>/dev/null || true
    fi
}
shred_file() {
    [ -n "${1:-}" ] || return 0
    [ -f "$1" ] || return 0
    shred -u "$1" 2>/dev/null || rm -f "$1"
}
shred_tree() {
    [ -n "${1:-}" ] || return 0
    [ -d "$1" ] || return 0
    find "$1" -type f -exec shred -u {} \; 2>/dev/null || true
    rm -rf "$1"
}
# stage_semaphore_os_user_hash: begin
# Defence in depth: check_semaphore_os_user_hash already ran before the
# wipe. This repeat catches a file removed in between. Keep both.
stage_semaphore_os_user_hash() {
    hash_src="${secrets_dir:-$root/secrets}/semaphore-os-user.hash"
    if [ ! -f "$hash_src" ]; then
        echo "secrets/semaphore-os-user.hash is missing." >&2
        echo "First boot installs Semaphore, so assemble stops without this file." >&2
        echo "Create it with one line: mkpasswd --method=sha-512 > secrets/semaphore-os-user.hash" >&2
        exit 1
    fi
    hash_prefix=$(printf '\0446\044')
    plain="$vault_stage/vault_semaphore.yml"
    # The hash must not appear in an xtrace. Restore the previous state after.
    xtrace=0
    case $- in
        *x*) xtrace=1 ;;
    esac
    { set +x; } 2>/dev/null
    hash_value=$(tr -d '[:space:]' < "$hash_src")
    case "$hash_value" in
        "$hash_prefix"*) hash_ok=1 ;;
        *) hash_ok=0 ;;
    esac
    if [ "$hash_ok" -eq 1 ]; then
        printf '%s\n' "---" "vault_semaphore_os_user_password_hash: \"${hash_value}\"" > "$plain"
    fi
    if [ "$xtrace" -eq 1 ]; then
        set -x
    fi
    if [ "$hash_ok" -ne 1 ]; then
        echo "secrets/semaphore-os-user.hash must be one sha512-crypt hash." >&2
        exit 1
    fi
    chmod 0600 "$plain"
    python3 "$root/scripts/edge_secret.py" vault-encrypt \
        --script "$root/scripts/site-vault-id.sh" \
        --src "$plain" \
        --dest "$vault_stage/secrets/vault_semaphore.yml" \
        --password-file "$edge_password_file"
    install -m 0600 "$vault_stage/secrets/vault_semaphore.yml" "$mnt/secrets/vault_semaphore.yml"
    shred_file "$plain"
}
# stage_semaphore_os_user_hash: end
# semaphore_component_enabled: begin
semaphore_component_enabled() {
    components="$root/collections/edge_host/group_vars/all/components.yml"
    if [ ! -f "$components" ]; then
        printf '%s\n' true
        return 0
    fi
    python3 - "$components" << 'PY'
import sys
import yaml

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
except yaml.YAMLError:
    sys.stderr.write("ERROR: %s is not valid YAML.\n" % path)
    sys.exit(1)
if data is None:
    data = {}
if not isinstance(data, dict):
    sys.stderr.write("ERROR: %s must be a mapping.\n" % path)
    sys.exit(1)
value = data.get("semaphore_enabled", True)
true_values = {"y", "yes", "on", "1", "true", "t"}
false_values = {"n", "no", "off", "0", "false", "f"}
if isinstance(value, bool):
    enabled = value
else:
    token = str(value).strip().lower()
    if token in true_values:
        enabled = True
    elif token in false_values:
        enabled = False
    else:
        sys.stderr.write("ERROR: semaphore_enabled must be true or false.\n")
        sys.exit(1)
sys.stdout.write("true\n" if enabled else "false\n")
PY
}
# semaphore_component_enabled: end
# check_semaphore_os_user_hash: begin
# The same file test as stage_semaphore_os_user_hash, run before the
# disk is erased. It reads the hash without printing it.
check_semaphore_os_user_hash() {
    hash_src="${secrets_dir:-$root/secrets}/semaphore-os-user.hash"
    if [ ! -f "$hash_src" ]; then
        echo "secrets/semaphore-os-user.hash is missing. The disk was not changed." >&2
        echo "First boot installs Semaphore, so assemble stops without this file." >&2
        echo "Create it with one line: mkpasswd --method=sha-512 > secrets/semaphore-os-user.hash" >&2
        exit 1
    fi
    if ! python3 - "$hash_src" << 'PY'
import sys
from pathlib import Path
value = "".join(Path(sys.argv[1]).read_text(encoding="utf-8").split())
raise SystemExit(0 if value.startswith("\x246\x24") else 1)
PY
    then
        echo "secrets/semaphore-os-user.hash must be one sha512-crypt hash. The disk was not changed." >&2
        exit 1
    fi
}
# check_semaphore_os_user_hash: end
# check_quay_tls_key: begin
check_quay_tls_key() {
    if [ -f "${secrets_dir:-$root/secrets}/quay-ssl.key" ] && ! grep -q 'BEGIN .*PRIVATE' "${secrets_dir:-$root/secrets}/quay-ssl.key"; then
        echo "secrets/quay-ssl.key is not a plaintext private key. The disk was not changed." >&2
        echo "Assemble needs the PEM so it can encrypt a drive copy with the shared password." >&2
        exit 1
    fi
}
# check_quay_tls_key: end
# check_assemble_tools: begin
# List every program the disk write needs, and the package for each, in
# one message before the wipe. The bootloader path is the Fedora and RHEL
# syslinux layout. Other distributions keep gptmbr.bin elsewhere and are
# not supported, so the message names the host from /etc/os-release.
check_assemble_tools() {
    tools_mbr=$1
    tools_missing=()
    for tools_pair in \
        parted:parted wipefs:util-linux losetup:util-linux \
        partprobe:parted udevadm:systemd-udev mkfs.vfat:dosfstools \
        mkfs.ext4:e2fsprogs rsync:rsync shred:coreutils dd:coreutils \
        fuser:psmisc syslinux:syslinux unshare:util-linux \
        rpmkeys:rpm lsblk:util-linux; do
        tools_cmd=${tools_pair%%:*}
        if ! command -v "$tools_cmd" >/dev/null 2>&1; then
            tools_missing+=("$tools_cmd (package ${tools_pair#*:})")
        fi
    done
    if [ ! -s "$tools_mbr" ]; then
        tools_missing+=("$tools_mbr (package syslinux-nonlinux)")
    fi
    [ "${#tools_missing[@]}" -eq 0 ] && return 0
    tools_host=unknown
    if [ -r "${BTB_OS_RELEASE:-/etc/os-release}" ]; then
        tools_host=$(sed -n 's/^PRETTY_NAME=//p' "${BTB_OS_RELEASE:-/etc/os-release}" | tr -d '"' | head -n 1)
        tools_host=${tools_host:-unknown}
    fi
    echo "Assemble needs programs that are not installed. The disk was not changed." >&2
    for tools_item in "${tools_missing[@]}"; do
        echo "  missing: $tools_item" >&2
    done
    echo "This host is $tools_host. Assemble uses the Fedora and RHEL package names and the syslinux layout under /usr/share/syslinux." >&2
    exit 1
}
# check_assemble_tools: end
# drive_fit_check: begin
# Fail before the wipe when the DVD and the stage cannot fit on OEMDRV.
# OEMDRV starts at 1025 MiB and runs to the end of the disk. 2% of it is
# kept back for ext4 metadata and the journal. du -L counts the artifact
# link targets that rsync -L copies as real files. The stage size is
# the larger of the allocated size (du) and the apparent size, because
# rsync without -S writes sparse files out in full.
drive_fit_check() {
    fit_stage=$1
    fit_iso=$2
    fit_disk_bytes=$3
    fit_part=$(( fit_disk_bytes - 1025 * 1024 * 1024 ))
    fit_usable=$(( fit_part * 98 / 100 ))
    fit_du_status=0
    fit_stage_out=$(du -sL --block-size=1 "$fit_stage" 2>&1) || fit_du_status=$?
    fit_stage_bytes=$(printf '%s\n' "$fit_stage_out" | awk 'END { print $1 }')
    if [ "$fit_du_status" -ne 0 ] || ! [[ "$fit_stage_bytes" =~ ^[0-9]+$ ]]; then
        echo "The size of the stage $fit_stage could not be read. The disk was not changed." >&2
        printf '%s\n' "$fit_stage_out" | sed 's/^/  /' >&2
        echo "A link in the stage may point nowhere. Run fetch again to restage it." >&2
        exit 1
    fi
    fit_apparent_out=$(du -sL --apparent-size --block-size=1 "$fit_stage" 2>&1) || fit_du_status=$?
    fit_apparent_bytes=$(printf '%s\n' "$fit_apparent_out" | awk 'END { print $1 }')
    if [ "$fit_du_status" -ne 0 ] || ! [[ "$fit_apparent_bytes" =~ ^[0-9]+$ ]]; then
        echo "The size of the stage $fit_stage could not be read. The disk was not changed." >&2
        printf '%s\n' "$fit_apparent_out" | sed 's/^/  /' >&2
        echo "A link in the stage may point nowhere. Run fetch again to restage it." >&2
        exit 1
    fi
    if [ "$fit_apparent_bytes" -gt "$fit_stage_bytes" ]; then
        fit_stage_bytes=$fit_apparent_bytes
    fi
    fit_iso_bytes=$(stat -L -c %s "$fit_iso")
    fit_need=$(( fit_stage_bytes + fit_iso_bytes ))
    gib() { awk -v b="$1" 'BEGIN { printf "%.1f GiB", b / 1073741824 }'; }
    if [ "$fit_part" -le 0 ] || [ "$fit_need" -gt "$fit_usable" ]; then
        echo "The stage does not fit on $device. The disk was not changed." >&2
        echo "  Stage: $(gib "$fit_stage_bytes"), RHEL DVD: $(gib "$fit_iso_bytes"), total $(gib "$fit_need")." >&2
        echo "  OEMDRV would hold about $(gib "$fit_usable") after 2% filesystem overhead." >&2
        echo "  Use a larger disk." >&2
        return 1
    fi
    echo "The stage fits: $(gib "$fit_need") of about $(gib "$fit_usable") on OEMDRV."
}
# drive_fit_check: end
if [ -n "${BTB_PROGRESS_LOG:-}" ]; then
    mkdir -p "$(dirname "$BTB_PROGRESS_LOG")" 2>/dev/null || true
    : > "$BTB_PROGRESS_LOG" 2>/dev/null || true
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "assemble-drive.sh must run as root." >&2
    exit 1
fi
if [ -z "${BTB_MOUNT_NS:-}" ]; then
    # osquery and the desktop open a normal mount and umount then says
    # the target is busy. This namespace is invisible to them.
    export BTB_MOUNT_NS=1
    exec unshare --mount --propagation private -- /bin/bash "$0" "$@"
fi
# Right after the unshare re-exec, list every missing program in one
# message. unshare itself is in the list so the report is complete, but
# a missing unshare already stopped the exec above with its own error.
if [ -z "${BTB_TOOLS_CHECKED:-}" ]; then
    export BTB_TOOLS_CHECKED=1
    check_assemble_tools /usr/share/syslinux/gptmbr.bin
fi
if [ ! -b "$device" ]; then
    echo "Not a block device: $device" >&2
    exit 1
fi

kind=$(lsblk -d -no TYPE "$device" | awk 'NF { print; exit }')
if [ "$kind" != "disk" ]; then
    echo "Refusing to write $device. It is a ${kind:-unknown}, not a whole disk." >&2
    exit 1
fi
serial=$(lsblk -d -no SERIAL "$device" | tr -d '[:space:]')
[ -n "$serial" ] || serial=-
tran=$(lsblk -d -no TRAN "$device" | tr -d '[:space:]')
for refused in ${BTB_REFUSED_SERIALS:-}; do
    if [ "$serial" = "$refused" ]; then
        echo "Refusing to write $device serial $serial." >&2
        exit 1
    fi
done
bash "$root/scripts/system-disk.sh" --check "$device" "$serial"
model=$(lsblk -d -no MODEL "$device" | sed 's/[[:space:]]*$//')
size=$(lsblk -d -no SIZE "$device" | tr -d '[:space:]')
echo "This will erase $device."
echo "  Model: $model"
echo "  Size: $size"
echo "  Transport: $tran"
if [ "$serial" = "-" ]; then
    echo "  Serial:"
else
    echo "  Serial: $serial"
fi
echo "All data on this disk will be erased."
if [ "${BTB_CONFIRM:-}" = "yes" ]; then
    echo "Erasure confirmed."
elif [ -t 0 ]; then
    read -r -p "Type yes to continue: " typed
    if [ "$typed" != "yes" ]; then
        echo "Erasure was not confirmed. The disk was not changed." >&2
        exit 1
    fi
else
    echo "Refusing to write $device. Type yes at the prompt to confirm erasure." >&2
    exit 1
fi
if [ ! -d "$stage" ]; then
    echo "Stage directory does not exist: $stage" >&2
    exit 1
fi
stage_vault="$stage/secrets/pull-secret.json"
pull_src="${secrets_dir:-$root/secrets}/pull-secret.json"
use_stage_vault=0
vault_mark="\$ANSIBLE_VAULT;"
# A hand-placed file is always re-encrypted with the assemble password.
# A stage vault is used only when that file is absent, and only after it
# opens with this password.
if [ -s "$pull_src" ]; then
    use_stage_vault=0
elif [ -s "$stage_vault" ] && grep -q -F "$vault_mark" "$stage_vault"; then
    use_stage_vault=1
else
    echo "No hand-placed file at $pull_src, and $stage_vault is not an Ansible vault." >&2
    exit 1
fi
bash "$root/scripts/stage-secrets.sh" "$stage"
if ! command -v ansible-vault >/dev/null; then
    echo "ansible-vault is required to encrypt the drive vault. Install ansible-core." >&2
    exit 1
fi
# The play runs this script under the command module, so stdin is not a
# terminal. The controlling terminal is still open as /dev/tty, through
# sudo and pkexec too, so the shared password prompt reads and writes
# there, as scripts/site-vault-id.sh does.
# terminal_check: begin
if ! (exec 3</dev/tty) 2>/dev/null; then
    echo "Refusing to assemble without a terminal for the shared password." >&2
    echo "Run ./btb from a terminal. /dev/tty could not be opened. The disk was not changed." >&2
    exit 1
fi
# terminal_check: end

# Every check that can stop assemble runs here, before the shared
# password prompt and before the disk is erased.
# semaphore_component_enabled reads components.yml with PyYAML.
if [ -f "$root/collections/edge_host/group_vars/all/components.yml" ] \
    && ! python3 -c 'import yaml' 2>/dev/null; then
    echo "python3 cannot import yaml. Install python3-pyyaml (PyYAML) for root's python3. The disk was not changed." >&2
    exit 1
fi
if ! semaphore_enabled=$(semaphore_component_enabled); then
    echo "components.yml could not be read (see the error above). The disk was not changed." >&2
    exit 1
fi
if [ "$semaphore_enabled" != "false" ]; then
    check_semaphore_os_user_hash
fi
check_quay_tls_key

gptmbr=/usr/share/syslinux/gptmbr.bin
if [ -z "${RHEL_DVD:-}" ] || [ ! -s "$RHEL_DVD" ]; then
    echo "RHEL_DVD must be the RHEL Binary DVD image. The btb role passes rhel_dvd_file." >&2
    exit 1
fi
disk_bytes=$(lsblk -b -d -no SIZE "$device" | tr -d '[:space:]')
drive_fit_check "$stage" "$RHEL_DVD" "$disk_bytes"
checksum_file="${secrets_dir:-$root/secrets}/rhel-dvd.sha256"
if [ ! -s "$checksum_file" ]; then
    echo "secrets/rhel-dvd.sha256 is missing. Save the Customer Portal SHA256 there." >&2
    echo "The file is one line: '<64 hex digits>  <iso filename>'." >&2
    exit 1
fi
iso_base=$(basename "$RHEL_DVD")
dvd_sha=$(python3 - "$checksum_file" "$iso_base" << 'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text().splitlines()
base = sys.argv[2]
expected = ""
named = ""
for line in text:
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    parts = line.split()
    expected = parts[0].lower()
    if len(parts) > 1:
        named = parts[-1].lstrip("*")
    break
if not re.fullmatch(r"[0-9a-f]{64}", expected):
    sys.exit("secrets/rhel-dvd.sha256 must contain one SHA256")
if named and Path(named).name != base:
    sys.exit(f"checksum names {named}, not {base}")
print(expected)
PY
)
mkdir -p "$root/cache"
cache_iso="$root/cache/rhel-dvd.verified.iso"
cache_stamp="$root/cache/rhel-dvd.verified.stamp"
src_size=$(stat -c %s "$RHEL_DVD")
src_mtime=$(stat -c %Y "$RHEL_DVD")
reuse=0
if [ -s "$cache_iso" ] && [ -s "$cache_stamp" ]; then
    if python3 - "$cache_stamp" "$RHEL_DVD" "$src_size" "$src_mtime" "$dvd_sha" << 'PY'
import sys
from pathlib import Path
line = Path(sys.argv[1]).read_text().splitlines()
if not line:
    raise SystemExit(1)
parts = line[0].split(" ", 3)
if len(parts) != 4:
    raise SystemExit(1)
sha, size, mtime, path = parts
if (sha, size, mtime, path) != (sys.argv[5], sys.argv[3], sys.argv[4], sys.argv[2]):
    raise SystemExit(1)
PY
    then
        reuse=1
    fi
fi
if [ "$reuse" -eq 0 ]; then
    tmp_iso="$root/cache/rhel-dvd.verified.iso.partial"
    rm -f "$tmp_iso"
    if ! python3 - "$RHEL_DVD" "$tmp_iso" "$dvd_sha" << 'PY'
import hashlib
import sys
from pathlib import Path
src, dest, expected = sys.argv[1:]
digest = hashlib.sha256()
with open(src, "rb") as handle, open(dest, "wb") as out:
    while True:
        chunk = handle.read(1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
        out.write(chunk)
got = digest.hexdigest()
if got != expected:
    raise SystemExit(f"got {got}, expected {expected}")
PY
    then
        rm -f "$tmp_iso"
        echo "RHEL DVD checksum did not match secrets/rhel-dvd.sha256. The disk was not changed." >&2
        exit 1
    fi
    mv "$tmp_iso" "$cache_iso"
    printf '%s %s %s %s\n' "$dvd_sha" "$src_size" "$src_mtime" "$RHEL_DVD" > "$cache_stamp"
fi
if ! bash "$root/scripts/verify-cache-iso.sh" "$cache_iso" "$dvd_sha"; then
    echo "The disk was not changed." >&2
    exit 1
fi
echo "RHEL DVD SHA256 matches secrets/rhel-dvd.sha256."

bash "$root/scripts/check-staged-repos.sh" "$stage" "$root"

edge_password_file=$(mktemp)
chmod 0600 "$edge_password_file"
trap 'shred_file "$edge_password_file"' EXIT
# read_shared_password: begin
while true; do
    printf 'Shared password: ' > /dev/tty
    read -rs edge_first < /dev/tty || {
        echo "The shared password was not read." >&2
        exit 1
    }
    printf '\n' > /dev/tty
    printf 'Confirm shared password: ' > /dev/tty
    read -rs edge_second < /dev/tty || {
        echo "The shared password was not read." >&2
        exit 1
    }
    printf '\n' > /dev/tty
    if python3 "$root/scripts/edge_secret.py" confirm 3<<< "$edge_first" 4<<< "$edge_second"; then
        python3 "$root/scripts/edge_secret.py" write-password --dest "$edge_password_file" 3<<< "$edge_first"
        unset edge_first edge_second
        break
    fi
    unset edge_first edge_second
done
# read_shared_password: end

if [ "$use_stage_vault" -eq 1 ]; then
    probe_dir=$(mktemp -d)
    chmod 0700 "$probe_dir"
    probe=$probe_dir/probe
    if ! ROOT="$root" PASS="$edge_password_file" CLIENT="$root/scripts/site-vault-id.sh" \
        SRC="$stage_vault" DEST="$probe" python3 - << 'PY'
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["ROOT"]) / "scripts"))
import edge_secret

dest = Path(os.environ["DEST"])
try:
    edge_secret.vault_decrypt(
        Path(os.environ["CLIENT"]),
        Path(os.environ["SRC"]),
        dest,
        edge_secret.read_password_file(Path(os.environ["PASS"])),
    )
except Exception:
    sys.exit(1)
finally:
    if dest.exists():
        dest.write_bytes(b"")
        dest.unlink()
PY
    then
        shred_file "$probe"
        rm -rf "$probe_dir"
        echo "The stage copy cannot be opened with this shared password. The disk was not changed." >&2
        exit 1
    fi
    shred_file "$probe"
    rm -rf "$probe_dir"
fi

echo "Writing $device serial $serial"

# Children first. umount fails while a program still has the volume open.
while read -r mountpoint; do
    [ -n "$mountpoint" ] || continue
    umount "$mountpoint"
done < <(lsblk -nr -o MOUNTPOINT "$device" | awk 'NF' | tac)

while read -r part; do
    [ -n "$part" ] || continue
    [ "$part" = "$device" ] && continue
    wipefs -a "$part"
done < <(lsblk -nr -o PATH "$device")
wipefs -a "$device"
partprobe "$device" || true

parted -s "$device" mklabel gpt
parted -s "$device" mkpart ESP fat32 1MiB 1025MiB
parted -s "$device" set 1 esp on
parted -s "$device" set 1 legacy_boot on
parted -s "$device" name 1 ESP
parted -s "$device" mkpart OEMDRV ext4 1025MiB 100%
parted -s "$device" name 2 OEMDRV
partprobe "$device" || true
udevadm settle || true
esp_part=""
oem_part=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
    esp_part=$(lsblk -ln -o PATH,PARTLABEL "$device" | awk '$2 == "ESP" { print $1 }')
    oem_part=$(lsblk -ln -o PATH,PARTLABEL "$device" | awk '$2 == "OEMDRV" { print $1 }')
    if [ -n "$esp_part" ] && [ -n "$oem_part" ]; then
        break
    fi
    sleep 1
done
if [ -z "$esp_part" ] || [ -z "$oem_part" ]; then
    echo "Partitions were not created." >&2
    exit 1
fi

mkfs.vfat -F 32 -n ESP "$esp_part"
mkfs.ext4 -F -L OEMDRV "$oem_part"

mnt=$(mktemp -d)
esp_mnt=$(mktemp -d)
vault_stage=$(mktemp -d)
chmod 0700 "$vault_stage"
loopdev=""
cleanup_assemble() {
    shred_tree "$vault_stage"
    shred_file "$edge_password_file"
    if [ -n "$loopdev" ]; then
        losetup -d "$loopdev" 2>/dev/null || true
    fi
    umount "$mnt" 2>/dev/null || true
    umount "$esp_mnt" 2>/dev/null || true
    rmdir "$mnt" "$esp_mnt" 2>/dev/null || true
}
trap cleanup_assemble EXIT
mount "$oem_part" "$mnt"
mount "$esp_part" "$esp_mnt"

if [ -n "${RHEL_DVD:-}" ]; then
    # Attach the cached ISO read-only, hash that loop device, and mount
    # the same device. A later open of the file is not the copy that was hashed.
    loopdev=$(losetup -r --find --show "$cache_iso")
    if ! bash "$root/scripts/verify-cache-iso.sh" "$loopdev" "$dvd_sha"; then
        echo "Refusing to copy the cached DVD onto ${device}." >&2
        exit 1
    fi
    iso_mnt=$(mktemp -d)
    mount -o ro "$loopdev" "$iso_mnt"
    progress "Copying the RHEL DVD onto $device"
    rsync -aH --exclude lost+found "$iso_mnt"/ "$mnt"/
    umount "$iso_mnt"
    rmdir "$iso_mnt"
    losetup -d "$loopdev"
    loopdev=""
fi

progress "Copying the stage onto $device. This is the long step."
# -L copies artifact link targets as real files. The kickstart reads
# html/pub and imageset on the drive, not the workstation artifacts tree.
rsync -aHL \
    --exclude lost+found \
    --exclude 'secrets/.auth-document' \
    --exclude 'secrets/*.sha256' \
    --exclude 'secrets/.*.sha256' \
    --exclude '.ui-image-pass' \
    --exclude '*.partial' \
    --exclude '*.inputs' \
    "$stage"/ "$mnt"/

python3 "$root/scripts/edge_secret.py" sha512-crypt --password-file "$edge_password_file" \
    > "$vault_stage/edge-secret.verify"
install -m 0644 "$vault_stage/edge-secret.verify" "$mnt/.edge-secret.verify"
mkdir -p "$mnt/secrets" "$vault_stage/secrets"
if [ "$use_stage_vault" -eq 1 ]; then
    install -m 0600 "$stage_vault" "$mnt/secrets/pull-secret.json"
else
    python3 "$root/scripts/edge_secret.py" vault-encrypt \
        --script "$root/scripts/site-vault-id.sh" \
        --src "$pull_src" \
        --dest "$vault_stage/secrets/pull-secret.json" \
        --password-file "$edge_password_file"
    install -m 0600 "$vault_stage/secrets/pull-secret.json" "$mnt/secrets/pull-secret.json"
fi
if [ -f "${secrets_dir:-$root/secrets}/quay-ssl.key" ]; then
    if grep -q 'BEGIN .*PRIVATE' "${secrets_dir:-$root/secrets}/quay-ssl.key"; then
        python3 "$root/scripts/edge_secret.py" prepare-tls-vars \
            --src "${secrets_dir:-$root/secrets}/quay-ssl.key" \
            --dest "$vault_stage/secrets/quay-ssl.key"
        python3 "$root/scripts/edge_secret.py" vault-encrypt \
            --script "$root/scripts/site-vault-id.sh" \
            --src "$vault_stage/secrets/quay-ssl.key" \
            --dest "$vault_stage/secrets/quay-ssl.key.vault" \
            --password-file "$edge_password_file"
        install -m 0600 "$vault_stage/secrets/quay-ssl.key.vault" "$mnt/secrets/quay-ssl.key"
        shred_file "$vault_stage/secrets/quay-ssl.key"
    else
        # Defence in depth: check_quay_tls_key already ran before the wipe.
        echo "secrets/quay-ssl.key is not a plaintext private key. The original file was not modified." >&2
        echo "Assemble needs the PEM so it can encrypt a drive copy with the shared password." >&2
        exit 1
    fi
else
    echo "WARNING: secrets/quay-ssl.key is absent. The drive has no Quay TLS key." >&2
fi
# stage_semaphore_call: begin
# The preflight already read the flag. A standalone call reads it here.
semaphore_enabled=${semaphore_enabled:-$(semaphore_component_enabled)}
if [ "$semaphore_enabled" = "false" ]; then
    echo "semaphore_enabled is false. Skipping the Semaphore OS user hash."
else
    stage_semaphore_os_user_hash
fi
# stage_semaphore_call: end
shred_tree "$vault_stage"
vault_stage=""
shred_file "$edge_password_file"
edge_password_file=""
# Non-secret repo overlay. grub.cfg and syslinux.cfg stay below;
# they are also copied onto the ESP.
bash "$root/scripts/stage-drive-payload.sh" "$root" "$mnt"
if [ ! -s "$mnt/html/pub/images/hw-interrogator/hw-interrogator-image.tar" ]; then
    echo "Stage has no hw-interrogator image. The btb role writes html/pub/images/hw-interrogator/hw-interrogator-image.tar. Kickstart enables hw-interrogator.service." >&2
fi

if [ -d "$mnt/EFI/BOOT" ]; then
    mkdir -p "$esp_mnt/EFI/BOOT" "$esp_mnt/images/pxeboot" "$esp_mnt/isolinux"
    cp -a "$mnt/EFI/BOOT/." "$esp_mnt/EFI/BOOT/"
    if [ -d "$mnt/images/pxeboot" ]; then
        cp -a "$mnt/images/pxeboot/." "$esp_mnt/images/pxeboot/"
    fi
    if [ -d "$mnt/isolinux" ]; then
        cp -a "$mnt/isolinux/." "$esp_mnt/isolinux/"
    fi
fi
install -m 0644 "$root/payload/grub.cfg" "$esp_mnt/EFI/BOOT/grub.cfg"
if [ -d "$mnt/EFI/BOOT" ]; then
    install -m 0644 "$root/payload/grub.cfg" "$mnt/EFI/BOOT/grub.cfg"
fi
install -m 0644 "$root/payload/syslinux.cfg" "$esp_mnt/isolinux/syslinux.cfg"
install -m 0644 "$root/payload/syslinux.cfg" "$mnt/isolinux/syslinux.cfg"

dd if="$gptmbr" of="$device" bs=440 count=1 conv=notrunc status=none
syslinux --directory /isolinux --install "$esp_part"
python3 - "$esp_part" << 'PY'
import sys
path = sys.argv[1]
with open(path, "rb") as handle:
    handle.seek(28)
    hidden = int.from_bytes(handle.read(4), "little")
if hidden != 2048:
    sys.exit(f"FAT hidden-sectors is {hidden}, expected 2048")
print("FAT hidden-sectors is 2048")
PY

progress "Linking DVD repositories on $device"
bash "$root/scripts/link-dvd-repos.sh" "$mnt"
progress "Staging MariaDB packages on $device"
python3 "$root/scripts/stage-mariadb.py" \
    --repo "$mnt/html/pub/repos/rhel-9-for-x86_64-appstream-rpms" \
    --dest "$mnt/html/pub/rpms/mariadb"
sync
progress "Unmounting $device"
bash "$root/scripts/release-mount.sh" "$mnt"
bash "$root/scripts/release-mount.sh" "$esp_mnt"
rmdir "$mnt" "$esp_mnt" 2>/dev/null || true
trap - EXIT
progress "Drive $serial is assembled."
