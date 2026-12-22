# The pull secret and the registry.redhat.io login

Author: ReapeRMF, assisted by AI.

`./btb` reads one file, `secrets/pull-secret.json`, for every Red Hat registry. This page covers how to get that file, what to do when its `registry.redhat.io` entry is rejected, and how `./btb` decides whether to ask you for a login. Every command here is checked by `scripts/tests/test_pull_secret_doc.py` on example data, except the ones that talk to a Red Hat site.

## 1. Get the pull secret

1. Sign in at <https://console.redhat.com>.
2. Open OpenShift, then Downloads (or Install), then Pull secret, and download it.
3. Check which registries it covers:

   ```bash
   jq -r '.auths|keys[]' secrets/pull-secret.json
   ```

   You should see `cloud.openshift.com`, `quay.io`, `registry.connect.redhat.com`, and `registry.redhat.io`. Normally the `pull_secret` role refuses a file that lacks any of them, and names the ones that are absent. The exception is `registry.redhat.io` in a run where `./btb` skipped the login because every Red Hat image is already staged and verified (section 4).

## 2. When the registry.redhat.io entry is rejected

On 2026-11-05 `registry.redhat.io` rejected `secrets/pull-secret.json`. Use a Registry Service Account in place of your personal Red Hat password:

1. Create one at <https://access.redhat.com/terms-based-registry>. Its username looks like `12345678|name` and its token is long. Quote the username in a shell.
2. Log in to a temporary auth file. The file is not `secrets/pull-secret.json`:

   ```bash
   ( umask 077; podman login registry.redhat.io --authfile /tmp/rh-auth.json )
   ```

   Enter the service account's username and token at the prompts.
3. Prove the login works against one image this repo pins (any `auth: redhat` image in `pins/catalog.yml`; this one has a fixed tag):

   ```bash
   skopeo inspect --authfile /tmp/rh-auth.json docker://registry.redhat.io/rhel9/redis-6:latest
   ```

   A JSON manifest means it works. `unauthorized` means the username or token is wrong, or the service account lacks the terms for that image.

## 3. Merge the login into the pull secret

The new login must win for `registry.redhat.io`, and the other three registries must stay as they are. Do not use `jq -s '.[0] * .[1]'`: `*` merges recursively, so a stale field in the old `registry.redhat.io` entry, such as `email`, survives next to the new `auth`. Replace the entry outright:

```bash
( umask 077
  jq --slurpfile login /tmp/rh-auth.json \
    '.auths["registry.redhat.io"] = $login[0].auths["registry.redhat.io"]' \
    secrets/pull-secret.json > secrets/pull-secret.merged.json )
```

Check the result before it replaces anything. The first command fails unless the file is JSON with an `auths` object. The second lists the registries. The third is the same check the `pull_secret` role runs:

```bash
jq -e '.auths|type=="object"' secrets/pull-secret.merged.json > /dev/null
jq -r '.auths|keys[]' secrets/pull-secret.merged.json
python3 collections/drive_builder/roles/pull_secret/files/validate_document.py \
  secrets/pull-secret.merged.json cloud.openshift.com,quay.io,registry.redhat.io,registry.connect.redhat.com
```

The last command prints `ok`. Then replace the file and delete the temporary login:

```bash
install -m 0600 secrets/pull-secret.merged.json secrets/pull-secret.json
shred -u secrets/pull-secret.merged.json /tmp/rh-auth.json
```

## 4. Where it lives and what `./btb` does with it

- The file is `secrets/pull-secret.json`, mode 0600. `install -m 0600` above sets that. To fix an existing file: `chmod 0600 secrets/pull-secret.json`.
- `secrets/*` is gitignored, apart from `secrets/README.md` and `secrets/rhel-dvd.sha256.example`. Confirm with `git check-ignore -v secrets/pull-secret.json`. It should print the `/secrets/*` rule.
- With a working `registry.redhat.io` entry in that file, `./btb` never prompts for a login. Nothing else changes.
- Without that entry, `./btb` first checks whether it needs one. When every `registry.redhat.io` image archive in `pins/catalog.yml` and every release's oc-mirror imageset is already staged under the drive stage and verified (the archive reads through to the end, and the digest recorded in `manifest/image-digests.txt` matches its `.digest` stamp), it prints `registry.redhat.io login skipped: all N Red Hat images are staged and verified` and asks for nothing. If anything is missing, short, mismatched, or has no recorded digest, it prints `registry.redhat.io login needed for: <names>` and then asks for a temporary username and password. With no terminal and no `zenity`, it stops there unless `BTB_REGISTRY_AUTH` names an auth file.
- `--refresh-pull-secret` always asks for a temporary login, even when the entry is present or everything is staged. `BTB_REGISTRY_AUTH` is always used when set.
- None of those paths writes `secrets/pull-secret.json`. The temporary login is merged into a temporary copy for one run and shredded on exit.

## 5. The risk

Putting a working `registry.redhat.io` entry into `secrets/pull-secret.json` keeps a long-lived registry credential on the builder's disk, in plaintext, until you remove it. The wrapper itself never writes that credential into the file. Only an operator who runs the merge above does. Keep the file at 0600, never commit it, and prefer a Registry Service Account, which you can delete at <https://access.redhat.com/terms-based-registry> without touching your Red Hat password. Assemble puts an encrypted copy on the drive. If you would rather keep no registry credential at rest, leave the entry out: `./btb` then skips the prompt only when everything is already staged and verified, and asks for a temporary login otherwise.
