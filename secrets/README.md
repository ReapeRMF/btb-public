# Secrets

Author: ReapeRMF, assisted by AI.

This directory is not committed. The playbooks stop when a required file is missing.

| File | Mode | Purpose |
| --- | --- | --- |
| `pull-secret.json` | 0600 | OpenShift pull secret. Registries: cloud.openshift.com, quay.io, registry.connect.redhat.com, registry.redhat.io. When this file is present, `pull_secret` uses it and does not contact the network. Assemble encrypts a drive copy with the shared password. The original file is not modified. |
| `quay-ssl.key` | 0600 | Optional plaintext Quay TLS private key. Assemble wraps it as `quay_tls_private_key` and encrypts a drive copy. A file that is already an Ansible vault is refused, and the original is left as it is. |
| `semaphore-os-user.hash` | 0600 | Sha512-crypt hash for the Semaphore OS user. First boot installs Semaphore, so assemble exits if this file is missing. Create it with one line: `mkpasswd --method=sha-512 > secrets/semaphore-os-user.hash`. Assemble encrypts it with the shared password into `vault_semaphore.yml` on the drive. The original file is not modified. |
| `rhel-dvd.sha256` | 0600 | Customer Portal SHA256 of the Binary DVD. Copy `rhel-dvd.sha256.example`. The cached ISO is hashed against this value again before it is mounted. |

Assemble prompts for one shared password. It does not read `kickstart.env`. There is no `@@ROOTPW_HASH@@` or `@@GRUB_PBKDF2@@` substitution. The installer asks for the same password. The UI image build uses `scripts/site-vault-id.sh` as well. `./btb` passes that client.

Quay basic-auth defaults are placeholders in the edge roles. Fill them from a local secrets file before a production run. Those values used to be in git. Rotating them is required, because deleting them here does not remove them from history.

Iron Bank images are not pulled. Quay and the UI use the Red Hat PostgreSQL image, and Quay uses Valkey.

`pull-secret.json` is the Customer Portal pull secret and is left as it was placed. `./btb -i <your site hosts.yml> playbooks/fetch.yml` asks for a registry.redhat.io username and password when that file has no `registry.redhat.io` entry and some Red Hat image or the oc-mirror imageset is not already staged and verified, or when `--refresh-pull-secret` is set. When everything is staged and verified it skips the prompt. The login is a temporary auth file for that process. It is deleted when `./btb` exits. `./btb` never writes it into `pull-secret.json`. An operator may merge one in by hand, which keeps a credential at rest. See [docs/pull-secret.md](../docs/pull-secret.md). A registry login covers `registry.redhat.io` and does not include `cloud.openshift.com`, `quay.io`, or `registry.connect.redhat.com`. oc-mirror needs both.

On the installed host, the first successful boot writes the decrypted pull secret to `/etc/ocp-metal-ui/pull-secret.json`, mode 0600, owner root:root. The airgap UI runs as root. That path is what a later ocp-metal-ui change reads.
