# semaphore

`semaphore_enabled` defaults to `false` (set `true` to opt back in during transition). When it is `false`, this role
does not install Semaphore or MariaDB and does not check its
dependencies. Run `ansible-playbook` on the host instead of the
Semaphore UI. Kickstart `%post` still installs the bundle script.
When `components.yml` sets the flag false, that script logs that
Semaphore is disabled, installs nothing, and exits 0. A mistyped key
is ignored and the flag stays true. The done marker blocks a later
boot. Set `semaphore_enabled` true, run `rm /var/lib/semaphore-mariadb.done`,
and run `systemctl start semaphore-mariadb.service` to install after that.
When the flag is `true`, the role requires the sibling
`ocp_infra_mariadb` role, `semaphore_rpm_sha256`, and
`vault_semaphore_os_user_password_hash` from
`group_vars/all/vault_semaphore.yml`. That hash has no default and
must be a sha512-crypt hash. The check is skipped when the flag is `false`.
`assemble-drive.sh` skips `secrets/semaphore-os-user.hash` when
`group_vars/all/components.yml` sets `semaphore_enabled` false, and
prints a one-line note. When the flag is true, a missing hash still
stops the assemble. The role does not look for `versions.yml` next
to itself. The bundle script passes that file with `-e @file`.
The argument spec lists the flag and the hash variable. The rest of
the role interface is a follow-up.

Semaphore `v2.18.12` is the inventory pin. That release stores a template's
vault password in `vaults[]`, and each entry of type `password` has
`vault_key_id`. This role attaches the `site-vault` access key there.

Templates created after first boot do not get that key. This task only
updates templates that already exist. Attach `site-vault` to a password
entry in `vaults` on any template created later, or rerun this task.

`/etc/semaphore/site-vault.stamp` is a PBKDF2 hash of the shared password,
mode `0600`, owner root, next to the Semaphore salt. The key is updated
only when that stamp does not match.

When the Semaphore API is down, the shared password is written to
`/var/lib/semaphore/vault/password`, mode `0600`, owned by the Semaphore user.
That file is removed once the API stores the key.
