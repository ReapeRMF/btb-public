# `ocp_cluster_admin_user`

Create a cluster-admin user (`ocpadmin` by default) on an OpenShift cluster that
is already installed. The role signs in with the installer's own
`auth/kubeconfig`, stores a bcrypt htpasswd line in a secret in
`openshift-config`, adds an htpasswd identity provider to `oauth/cluster`
without touching the providers already there, binds the user to `cluster-admin`,
waits for the oauth-openshift rollout, and proves the account works with a real
`oc login`. It then prints the console URL, the user name, and where the
break-glass `kubeadmin` files are. The password is the shared edge password and
is never printed. `kubeadmin` is left in place.

It is standalone: copy the role directory and run it with `oc`, `htpasswd` and an
admin kubeconfig. It needs no collection. A second run changes nothing.

## Quick start

On the edge host, after the cluster is up:

```sh
ansible-playbook -i collections/edge_host/hosts.yml \
  collections/edge_host/playbooks/ocp-cluster-admin-user.yaml
```

That play reads the installer directory from `ocp_cluster.install_dir` in the
edge vars. To use another directory, or another host group:

```sh
ansible-playbook -i collections/edge_host/roles/ocp_cluster_admin_user/examples/hosts.yml \
  collections/edge_host/playbooks/ocp-cluster-admin-user.yaml \
  -e ocp_cluster_admin_user_hosts=ocp_cluster_admin_user_hosts \
  -e ocp_cluster_admin_user_ocp_install_dir=/opt/ocp/example/install
```

The same role also runs at the end of step 04
(`playbooks/ocp-postinstall-config.yaml`), after `ocp_cluster_post_install`.
That play passes the installer directory it already uses. Turn it off in either
place with `-e ocp_cluster_admin_user_enabled=false`. `--check` reports what
would change and writes nothing.

## Optional-component matrix

| Setting | Effect |
| --- | --- |
| `ocp_cluster_admin_user_enabled: true` (default) | The user is created or confirmed. |
| `ocp_cluster_admin_user_enabled: false` | Every task is skipped and one message says so. Nothing else in the install depends on the user. |
| `ocp_cluster_admin_user_password` set | The password comes from that variable and the vault-id client is not called. |
| `ocp_cluster_admin_user_login_verify_tls: false` | The verification login skips TLS verification. |

## What it needs (hard requirements)

The role checks these first and stops with a plain message, before any change.

- `auth/kubeconfig` from the installer (`<install dir>/auth/kubeconfig`).
- `oc` at `ocp_cluster_admin_user_oc_path`. The edge host installs it at
  `/usr/local/bin/oc`.
- `htpasswd` at `ocp_cluster_admin_user_htpasswd_path`, from the `httpd-tools`
  package. The kickstart installs `httpd`, and `httpd` requires `httpd-tools`,
  so the edge host has it. On another host, install `httpd-tools` (or
  `apache2-utils`). No Python library is used for hashing.
- A vault-id client that prints the shared edge password
  (`/usr/local/sbin/site-vault-id` on the edge host, `scripts/site-vault-id.sh`
  on the builder), or the password in `ocp_cluster_admin_user_password`.

The role runs on the host that has those. It does not SSH to the cluster.

The installer runs on the edge host and writes `auth/kubeconfig` and
`auth/kubeadmin-password` as root (directory mode 0700, files 0600). The role
makes no assumption about another user or uid: run it as root or with
`become: true`, as the shipped playbooks do. It reads only the kubeconfig. The
`kubeadmin-password` file is named in the final message and never opened. The
kubeconfig path is a variable, so a hand run from the CLI works the same way as
a call from the install playbook:

```sh
sudo ansible-playbook -i hosts.yml collections/edge_host/playbooks/ocp-cluster-admin-user.yaml \
  -e ocp_cluster_admin_user_kubeconfig=/path/to/install/auth/kubeconfig
```

## Hooking it into a real install flow

The repo does not run the cluster install yet (playbooks 03a and 03b are stubs).
When they do, run the role right after
`openshift-install agent wait-for install-complete` returns, with no changes to
the role. It has three inputs:

| Input | Variable |
| --- | --- |
| Installer directory or kubeconfig path | `ocp_cluster_admin_user_ocp_install_dir` (or `ocp_cluster_admin_user_kubeconfig`) |
| API URL (optional, defaults to the kubeconfig server) | `ocp_cluster_admin_user_api_url` |
| Password lookup | `ocp_cluster_admin_user_password_command` (default: the vault-id client) or `ocp_cluster_admin_user_password` |

```yaml
- name: Create the ocpadmin user
  ansible.builtin.include_role:
    name: ocp_cluster_admin_user
  vars:
    ocp_cluster_admin_user_ocp_install_dir: "{{ ocp_cluster.install_dir }}"
```

The role waits for the API and the authentication operator itself, with a
bounded timeout, so it does not depend on the caller having logged in first.

## What it does, in order

1. Checks the inputs, the kubeconfig, `oc` and `htpasswd`.
2. Reads the shared password with the vault-id client.
3. Waits (bounded) for `clusteroperator/authentication` to be Available.
4. Reads the current state: the secret, `oauth/cluster`, the role binding. The
   stored hash is checked against the current password with `htpasswd -v`, so a
   new bcrypt salt is never written for an unchanged password.
5. Writes only what differs: the secret `htpass-secret-ocpadmin` (key
   `htpasswd`) in `openshift-config`, then the provider, then the binding.
6. After a secret or provider change, waits until the authentication operator
   is Available and not Progressing, which is the oauth-openshift rollout.
7. Signs in as the user with a temporary kubeconfig (retried, bounded), asks
   `oc auth can-i '*' '*'`, and deletes the temporary files.
8. Prints how to sign in.

The identity provider is added or replaced with a JSON patch that names only its
own entry (`ocpadmin-htpasswd`). A same-named entry is replaced only when it is
the role's own HTPasswd provider (an HTPasswd provider that reads the same
secret). A same-named provider of another type, or one that reads another
secret, belongs to someone else: the role fails with a message and changes
nothing unless `ocp_cluster_admin_user_idp_replace_existing` is `true`. This
combines the two options: our own provider can be updated without a
flag, and a foreign one is never taken over silently. Other providers with other names are never rewritten. If another
writer changes that entry between the read and the patch, the patch fails and a
rerun picks up the new state.

## Variables

| Name | Default | Description |
| --- | --- | --- |
| `ocp_cluster_admin_user_enabled` | `true` | `false` skips every task. |
| `ocp_cluster_admin_user_name` | `ocpadmin` | User name. Letters, digits, dot, dash, underscore. |
| `ocp_cluster_admin_user_ocp_install_dir` | `""` | Installer output directory. Required unless the kubeconfig is set. |
| `ocp_cluster_admin_user_kubeconfig` | `<install dir>/auth/kubeconfig` | Admin kubeconfig. |
| `ocp_cluster_admin_user_kubeadmin_password_file` | `<install dir>/auth/kubeadmin-password` | Only named in the final message. Never read. |
| `ocp_cluster_admin_user_api_url` | `""` | API URL for the verification login. Empty reads it from the kubeconfig. |
| `ocp_cluster_admin_user_oc_path` | `/usr/local/bin/oc` | Absolute path of `oc`. |
| `ocp_cluster_admin_user_htpasswd_path` | `/usr/bin/htpasswd` | Absolute path of `htpasswd`. |
| `ocp_cluster_admin_user_password` | `""` | The shared edge password. Empty uses the vault-id client. Set it only from a vault. |
| `ocp_cluster_admin_user_password_command` | `/usr/local/sbin/site-vault-id` | Client that prints the password. |
| `ocp_cluster_admin_user_bcrypt_cost` | `10` | bcrypt cost, 4 to 17. |
| `ocp_cluster_admin_user_secret_name` | `htpass-secret-ocpadmin` | Secret in `openshift-config`. |
| `ocp_cluster_admin_user_idp_replace_existing` | `false` | Replace a same-named identity provider that is not the role's own HTPasswd provider. `false` fails with a message. |
| `ocp_cluster_admin_user_idp_name` | `ocpadmin-htpasswd` | Identity provider name in `oauth/cluster`. |
| `ocp_cluster_admin_user_clusterrolebinding_name` | `ocpadmin-cluster-admin` | ClusterRoleBinding to `cluster-admin`. |
| `ocp_cluster_admin_user_request_timeout` | `30s` | Per-call `oc` timeout. |
| `ocp_cluster_admin_user_wait_retries` | `40` | Retries after the first operator check. |
| `ocp_cluster_admin_user_wait_delay` | `15` | Seconds between operator checks (10 minutes in all by default). |
| `ocp_cluster_admin_user_login_retries` | `30` | Retries after the first login try. |
| `ocp_cluster_admin_user_login_delay` | `20` | Seconds between login tries (10 minutes in all by default). |
| `ocp_cluster_admin_user_login_verify_tls` | `true` | Verify TLS in the verification login. |
| `ocp_cluster_admin_user_ca_file` | `""` | CA bundle on the host. Empty builds one from the kubeconfig CA and `default-ingress-cert`. |

Facts the role sets for the caller: `ocp_cluster_admin_user_changed` (true when
it wrote anything) and `ocp_cluster_admin_user_console_url`.

## Security notes

- The shared edge password becomes a cluster-admin credential. Anyone who knows
  it can sign in as `ocpadmin`. Rotate it by changing the shared password and
  rerunning the role: the stored hash no longer matches, so it is replaced once.
- The password is passed to `htpasswd` and `oc login` on stdin, never on a
  command line. Every task that holds the password or the hash sets `no_log`,
  and `scripts/check-secret-no-log.py` enforces it in CI.
- The temporary files (the hash being checked, the login kubeconfig, the CA
  bundle) are created mode 0600 or in a 0700 directory and removed in an
  `always` block, also when a task fails.
- The verification login verifies TLS by default, using the kubeconfig CA and
  the default ingress CA. If your cluster serves custom certificates, set
  `ocp_cluster_admin_user_ca_file` to a bundle that trusts them. Setting
  `ocp_cluster_admin_user_login_verify_tls: false` sends the password to an
  unverified endpoint. Use it only on a network you trust.
- `kubeadmin` is not removed. The break-glass files are the installer's
  `auth/kubeadmin-password` and `auth/kubeconfig`.
- bcrypt reads at most 72 bytes of the password.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| "Missing prerequisite" | The install has not written `auth/kubeconfig`, the play is not running as root (the install directory is 0700), or `oc` or `htpasswd` is not at the configured path. |
| "The shared edge password could not be read" | The vault-id client has no password source (no terminal, no `SITE_VAULT_PASS_FILE`). Run it from a session that can answer, or pass the password from a vault. |
| "authentication cluster operator was not ready" | `oc get clusteroperator authentication`. Raise `ocp_cluster_admin_user_wait_retries` for a slow cluster. |
| "oc login as ocpadmin failed" | The last error is printed. Look at the pods in `openshift-authentication`, the CA bundle, and `oc get oauth cluster -o yaml`. |
| "grants a role other than cluster-admin" | Another binding already uses `ocp_cluster_admin_user_clusterrolebinding_name`. A binding's role cannot be edited. Pick another name or delete it. |
| An identity provider with the same name but other settings | If it is the role's own HTPasswd provider (same secret), the role updates that one entry. Otherwise it stops and changes nothing. Rename the provider or the role's `ocp_cluster_admin_user_idp_name`, or set `ocp_cluster_admin_user_idp_replace_existing: true` to replace that one entry. |

## Tests

`scripts/tests/test_ocp_cluster_admin_user.py` runs the role against a fake `oc`
and a fake `htpasswd`: first run, second run with no change, password rotation,
check mode, the flag off, retries, failure messages, the identity-provider
merge, `no_log` on every secret task, and the staged payload layout. It does not
reach a cluster. The first run against a real cluster is the metal test.
