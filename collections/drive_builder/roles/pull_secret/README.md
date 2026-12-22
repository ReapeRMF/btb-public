# pull_secret

Standalone role. Copy `collections/drive_builder/roles/pull_secret` and point `roles_path` at its parent. `requirements.yml` installs no collections. The role also runs `ansible-vault` from `ansible-core`, and it fails early if that program or `_pull_secret_vault_id_client` is missing.

The prompt in `examples/online.yml` has no timeout. `HTTP_PROXY`, `HTTPS_PROXY`, and `NO_PROXY` are honored by `ansible.builtin.uri`. Module arguments can land in Ansible's local tmp; `ansible_pipelining` in the example avoids a remote copy when the target is not this machine.

| Hand-placed file | Fetch | Refresh | Result |
| --- | --- | --- | --- |
| present | off | off | Use the file. No network. |
| present | on | off | Use the file. No network. |
| absent | off | off | Fail and name both options. |
| absent | on | off | Reuse a vault that opens and validates, otherwise fetch. |
| absent | on | on | Fetch again. |

Troubleshooting: `ansible-vault is not on PATH` means install `ansible-core`. `Set _pull_secret_vault_dest` and `Set _pull_secret_vault_id_client` mean the caller did not pass those inputs. `RH_OFFLINE_TOKEN is empty` means online fetch is on and no token was provided. `not valid JSON`, `no auths object`, `Absent registries`, and `no auth value` name the document problem and do not print the secret.

Every variable is `_pull_secret_<name>`.

| Name | Default | Description |
| --- | --- | --- |
| `_pull_secret_manual_path` | empty | Hand-placed JSON file. When it exists and is not empty, it is used and the network is not contacted. |
| `_pull_secret_online_fetch_enabled` | `false` | Exchange an offline token when the hand-placed file is absent. |
| `_pull_secret_refresh` | `false` | Fetch again even when a saved vault already opens and validates. |
| `_pull_secret_offline_token` | `RH_OFFLINE_TOKEN` | Offline token. Ansible can still copy module arguments into its local tmp. |
| `_pull_secret_sso_url` | `https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token` | Token endpoint. `grant_type` is `refresh_token` and `client_id` is `cloud-services`. |
| `_pull_secret_access_token_url` | `https://api.openshift.com/api/accounts_mgmt/v1/access_token` | Access-token endpoint. The request sends the bearer token from the token endpoint. |
| `_pull_secret_required_registries` | `cloud.openshift.com`, `quay.io`, `registry.redhat.io`, `registry.connect.redhat.com` | Registry names that must be present under `auths`. A failure names the ones that are absent. |
| `_pull_secret_skip_registries` | empty list | Registry names removed from the required list for this run only. The document is not changed. `./btb` sets `registry.redhat.io` here when every Red Hat image is already staged and verified. |
| `_pull_secret_vault_dest` | empty | Encrypted drive copy. The caller sets this. Plaintext is never written here. |
| `_pull_secret_vault_id` | `edge` | Label passed to `ansible-vault --vault-id`. |
| `_pull_secret_vault_id_client` | empty | Vault-id client script. The caller sets this. The password is not argv. |
| `_pull_secret_work_dir` | empty | Private directory outside the drive stage. Empty creates a temporary directory. |
| `_pull_secret_temp_path` | empty | Optional plaintext path. Empty uses `document.json` in the work directory. |
| `_pull_secret_uri_timeout` | `60` | Seconds `ansible.builtin.uri` waits. `HTTP_PROXY`, `HTTPS_PROXY`, and `NO_PROXY` apply. |
| `_pull_secret_validate_certs` | `true` | Verify TLS certificates on the token and access requests. |

## Sources

1. Hand-placed file at `_pull_secret_manual_path` (default `{{ btb_root }}/secrets/pull-secret.json`). When the file exists and is not empty, the role uses it. It does not prompt and it does not use the network. The file is not modified.
2. Otherwise, when `_pull_secret_online_fetch_enabled` is true, the role reads `_pull_secret_offline_token`. `examples/online.yml` sets that with `vars_prompt` and `private: true`. Any other play can export `RH_OFFLINE_TOKEN`. The token is not passed on argv and is not written to a file. The role POSTs it to `_pull_secret_sso_url` (`grant_type=refresh_token`, `client_id=cloud-services`), then POSTs the bearer token to `_pull_secret_access_token_url`. Both calls are `ansible.builtin.uri` with `no_log: true`.
3. When the hand-placed file is absent and online fetch is off, the role fails and names both options.

The document must be JSON with an `auths` object. The default required registries are `cloud.openshift.com`, `quay.io`, `registry.redhat.io`, and `registry.connect.redhat.com`. A failure lists the ones that are absent.

## Drive copy

The validated document is encrypted to `_pull_secret_vault_dest` (default `{{ drive_stage }}/secrets/pull-secret.json`) with `ansible-vault` and `_pull_secret_vault_client`. The password comes from that client. A `.sha256` stamp beside the vault file skips a second encrypt when the document is unchanged.

An online document is also written to `_pull_secret_temp_path`, mode 0600. `_pull_secret_ephemeral` is true and `_pull_secret_runtime_path` points at that file. The caller removes it in an `always` block. The hand-placed file is never removed. `examples/online.yml` shows the block. `collections/drive_builder/roles/btb` does the same.

## Examples

```sh
ansible-playbook -i collections/drive_builder/roles/pull_secret/examples/inventory.yml \
  collections/drive_builder/roles/pull_secret/examples/playbook.yml
ansible-playbook -i collections/drive_builder/roles/pull_secret/examples/inventory.yml \
  collections/drive_builder/roles/pull_secret/examples/online.yml
```

The example inventory groups are `ocp`, `control`, `worker`, and `storage`. Set `btb_root` and `drive_stage` for the path defaults, or override `_pull_secret_manual_path` and `_pull_secret_vault_dest`.
