#!/bin/bash
# Fail when grub.cfg or syslinux.cfg blobs differ from a git ref.
# payload/ks.cfg is not compared byte for byte. Password handling is
# inside `# EDGE-SECRET-BEGIN` / `# EDGE-SECRET-END` blocks. Those
# blocks are stripped, and the sha256 of what remains must match
# payload/ks.cfg.normalized.sha256. Any other edit to ks.cfg fails
# until that hash is updated on purpose. Other ks.cfg paths, if one
# is added, are still compared as blobs.
set -euo pipefail

main_ref=${1:-origin/main}
cd "$(git rev-parse --show-toplevel)"
base_ref=$(git merge-base HEAD "$main_ref")

pattern='(^|/)(ks\.cfg|grub\.cfg|syslinux\.cfg)$'

mapfile -t base_files < <(git ls-tree -r --name-only "$base_ref" | grep -E "$pattern" | sort)
mapfile -t head_files < <(git ls-files | grep -E "$pattern" | sort || true)
mapfile -t untracked < <(git ls-files --others --exclude-standard | grep -E "$pattern" | sort || true)

if ((${#base_files[@]} == 0)); then
  echo "no kickstart or boot files on $base_ref" >&2
  exit 1
fi

base_text=$(printf '%s\n' "${base_files[@]}")
head_text=$(printf '%s\n' "${head_files[@]+"${head_files[@]}"}")
if [[ "$base_text" != "$head_text" ]]; then
  echo "kickstart or boot path set differs from $base_ref" >&2
  echo "base:" >&2
  printf '%s\n' "${base_files[@]}" >&2
  echo "head:" >&2
  printf '%s\n' "${head_files[@]+"${head_files[@]}"}" >&2
  exit 1
fi

if ((${#untracked[@]} > 0)); then
  echo "untracked kickstart or boot files:" >&2
  printf '%s\n' "${untracked[@]}" >&2
  exit 1
fi

for path in "${base_files[@]}"; do
  if [[ "$path" == "payload/ks.cfg" ]]; then
    # grub.cfg and syslinux.cfg stay byte-identical to the merge-base.
    # ks.cfg may change. The normalized hash file is the lock.
    python3 scripts/kickstart_identity.py check "$path" payload/ks.cfg.normalized.sha256
    continue
  fi
  base_blob=$(git rev-parse "$base_ref:$path")
  head_blob=$(git hash-object "$path")
  if [[ "$base_blob" != "$head_blob" ]]; then
    echo "blob mismatch $path base=$base_blob head=$head_blob" >&2
    exit 1
  fi
  echo "$path $head_blob"
done
