# `ilo_pxe_prep`

Prepare one HPE ProLiant node so it can PXE-boot, and put those iLO settings
back when you are done. The role talks to iLO over Redfish from the controller.
It does not SSH to the server. One inventory host is one server. `ilo_host` is
the BMC address (`host` or `host:port`).

Gen10 (iLO 5) is the usual node. Gen11 (iLO 6) is UEFI only. The role reads
`Systems/1` `Model` and `Managers/1` `Model` plus `FirmwareVersion`. A model
that is not Gen10 or Gen11 fails before any change. Gen10 must report iLO 5.
Gen11 must report iLO 6.

This role is standalone. It is not part of the bastion install, so it does not
use an `ilo_pxe_prep_enabled` flag. Those flags default to true and gate
components the install already runs. Run this playbook when a node should PXE.

## What apply sets

Secure Boot is turned off. Secure Boot keys are not read or written. Network
boot is enabled on the chosen NIC port. The pre-boot network policy is IPv4.
In UEFI mode, that NIC's IPv4 PXE entry is placed first in the persistent boot
order. In legacy mode (Gen10 only), the BIOS-mode NIC PXE entry is placed
first.

The role reads the active values and overlays anything still pending in the
BIOS settings, Secure Boot settings, and persistent boot order. It writes only
the values that differ from that overlay. Pending settings stay pending until
reset. If anything differed and the node is on, it arms one PXE boot
(`BootSourceOverrideTarget` `Pxe`, `BootSourceOverrideEnabled` `Once`) and
reboots once. If the node is off, it powers the node on instead of sending a
reset. If nothing differed, it does not arm PXE and does not change power:
no iLO change and no reboot. The first apply still reports `changed`
when it creates the snapshot directory and file on the controller. A
later apply that still matches, with the snapshot already present,
reports `changed` as false.

`--check` reports the diff. It does not PATCH, does not reboot, and does not
write the snapshot file.

## What a snapshot holds

Before the first change, apply saves the original settings to one JSON file
per host on the controller. The file mode is `0600`. The directory mode is
`0700`. A later apply keeps that file and logs that it was kept. If the file
cannot be written, apply does not change iLO.

The file contains the boot mode, Secure Boot enabled state, the network-boot
BIOS attributes of the NIC ports, the pre-boot interface, the IPv4/IPv6 policy,
the persistent boot order, the standard BootOrder references, and the boot
override that was set at the time. It does not contain the iLO account or secret.

Default directory: `~/ilo-pxe-prep-snapshots/<inventory_hostname>.json`.
Characters outside `A-Za-z0-9_.-` in the hostname are replaced with `_`.
Override `ilo_pxe_prep_snapshot_dir`.

## Restore

```sh
ansible-playbook collections/edge_host/playbooks/ilo_pxe_prep.yml \
  -i collections/edge_host/roles/ilo_pxe_prep/examples/hosts.yml \
  -e ilo_pxe_prep_action=restore \
  --tags restore
```

The switch is `-e ilo_pxe_prep_action=restore`. `--tags restore` only
limits which tasks run; it does not change the action. The example
passes both so a tag-limited run still restores.

Restore writes the snapshot values back: boot mode, Secure Boot enabled state,
NIC network-boot attributes, pre-boot interface, PXE policy, and both boot
orders. It clears a one-time or continuous boot override instead of arming it
again. It reboots once when a pending setting differs, and it does not reboot
when the only change is clearing that override. A second restore with nothing
left to do does not reboot.

There is no snapshot for that host: restore fails and does not change iLO.

The snapshot file stays after a successful restore. The role never
overwrites it. After you have verified the restore, delete or move that
file if you want the next apply to take a fresh snapshot. If you leave
it in place, a later apply, a manual BIOS change, and another restore
will revert that manual change too.

Restore does not put back firmware, RAID, disk encryption, iLO users, or
Secure Boot keys. Those were never in the snapshot. It also does not touch
the firewall, OpenSCAP, FIPS, or kickstart files.

## Standalone run

```sh
ansible-playbook collections/edge_host/playbooks/ilo_pxe_prep.yml \
  -i collections/edge_host/roles/ilo_pxe_prep/examples/hosts.yml
```

Check mode:

```sh
ansible-playbook collections/edge_host/playbooks/ilo_pxe_prep.yml \
  -i collections/edge_host/roles/ilo_pxe_prep/examples/hosts.yml \
  --check
```

The example inventory uses `192.0.2.10` and `192.0.2.11`. Those addresses are
documentation, not a lab. Put the iLO account in vaulted group vars:

```yaml
ilo_pxe_prep_username: "{{ vault_ilo_username }}"
ilo_pxe_prep_password: "{{ vault_ilo_password }}"
```

If `ilo_pxe_prep_username` or `ilo_pxe_prep_password` is missing or empty
(for example the vault values are not set), `playbooks/ilo_pxe_prep.yml`
asks for it: the username visibly, the password without echo. Values from
the inventory, vault, or `-e` are kept and skip the prompt. Without a
terminal the prompt gets no input and the role's credential check fails.

`examples/group_vars/ilo_pxe_prep.yml` shows that mapping. Every task that
passes the account sets `no_log: true`. Ansible can still copy module
arguments into its local tmp directory on the controller. `no_log` hides them
from the play output.

Limit one host with `--limit dl380-gen10-example`.

## NIC selection

`ilo_pxe_prep_nic` picks the port. The default is embedded LOM port 1.
`location` is compared after lowercasing, so `LOM` and `lom` are the same.

| `location` | `instance` | `port` | BIOS attribute | `PreBootNetwork` | UEFI boot string | Legacy boot string |
| --- | --- | --- | --- | --- | --- | --- |
| `lom` | `1` | `1`–`12` | `NicBoot<port>` | `EmbNicPort<port>` when the port is 1–8 | `NIC.LOM.1.<port>.IPv4` | `NIC.LOM.1.<port>` |
| `flexlom` | `1`–`8` | `1`–`8` | none, unless you set `ilo_pxe_prep_nic_boot_attribute` | `FlexLom<instance>Port<port>` | `NIC.FlexLOM.<instance>.<port>.IPv4` | `NIC.FlexLOM.<instance>.<port>` |
| `slot` | `1`–`8` | `1`–`8` | `Slot<instance>NicBoot<port>` | `Slot<instance>NicPort<port>` | `NIC.Slot.<instance>.<port>.IPv4` | `NIC.Slot.<instance>.<port>` |

Embedded LOM instance 1 is the onboard NIC. A FlexibleLOM is `flexlom`. An
add-in card is `slot`. The boot string has to be in the iLO `BootSources` list.
If it is not, apply fails and prints the strings iLO returned. Use that list
to set `location`, `instance`, and `port`.

If the derived BIOS attribute is missing, apply fails and lists the `NicBoot*`
and `Slot*NicBoot*` attributes that are present. Set
`ilo_pxe_prep_nic_boot_attribute` to one of those names when the platform uses
a different key. FlexibleLOM has no standard `NicBoot` attribute in the iLO 5
registry. The boot-order string and `PreBootNetwork` still select it. Set the
attribute name when that platform exposes one.

Legacy mode uses the boot string without `.IPv4`. UEFI mode uses `.IPv4` and
puts that entry first. Other entries keep their relative order. Setting the
policy to IPv4 is what tells iLO to drop IPv6 PXE targets on the reboot. The
role does not delete those entries itself.

## Gen10 and Gen11

| | Gen10 | Gen11 |
| --- | --- | --- |
| iLO | iLO 5 | iLO 6 |
| Default boot mode | UEFI | UEFI |
| `ilo_pxe_prep_boot_mode: legacy` | BIOS mode, legacy NIC PXE first | Fails. Gen11 has no legacy BIOS. |
| `BootMode` attribute | `Uefi` or `LegacyBios` | Often absent. UEFI is the only mode. |

`ilo_pxe_prep_boot_mode` empty uses `ilo_pxe_prep_generation_defaults`
(`Gen10` and `Gen11` are both `uefi`). `legacy` is only accepted on Gen10.

## Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `ilo_host` | unset | BMC address from inventory. `host` or `host:port`. |
| `ilo_pxe_prep_host` | empty | Same address when you do not want to use `ilo_host`. |
| `ilo_pxe_prep_username` | required | iLO account. Map it from `vault_ilo_username`. |
| `ilo_pxe_prep_password` | required | iLO secret. Map it from `vault_ilo_password`. |
| `ilo_pxe_prep_action` | `apply` | `apply` or `restore`. |
| `ilo_pxe_prep_boot_mode` | empty | `uefi`, `legacy`, or empty (the same as omitting it) for the generation default. |
| `ilo_pxe_prep_generation_defaults` | Gen10 and Gen11 `uefi` | Per-generation `boot_mode`. |
| `ilo_pxe_prep_nic` | LOM 1 port 1 | `location`, `instance`, `port`. `location` is case-insensitive. |
| `ilo_pxe_prep_nic_boot_attribute` | empty | BIOS attribute name when the derived one is wrong. |
| `ilo_pxe_prep_snapshot_dir` | `~/ilo-pxe-prep-snapshots` | Where original JSON files are stored. |
| `ilo_pxe_prep_timeout` | `60` | Seconds for each Redfish call. |
| `ilo_pxe_prep_system_id` | `1` | Redfish `ComputerSystem` Id. |
| `ilo_pxe_prep_validate_certs` | `true` | Verify the iLO certificate before Redfish modules run. |
| `ilo_pxe_prep_ca_path` | empty | CA bundle. Empty uses the controller trust store. |

## Optional-component matrix

This role is not an install component. The matrix covers only its own
inputs. `hpe.ilo` is not used.

| Component | Switch | Default | When it is absent or off |
| --- | --- | --- | --- |
| This role | none (`ilo_pxe_prep_action` is `apply` or `restore`) | not in `site.yml` | The bastion install does not call it. Run the standalone playbook. There is no `*_enabled` flag. |
| iLO address and credentials | `ilo_host` or `ilo_pxe_prep_host`, plus username and password | required | The role fails before any Redfish call. It does not invent an address or account. |
| `community.general` | repo pin 8.3.0, runtime floor 7.5.0 | required | The role fails on the version assert before it talks to iLO. |
| `hpe.ilo` | not used | not required | No fallback is needed. The role talks to iLO with `community.general` and `ansible.builtin.uri`. |
| TLS verification | `ilo_pxe_prep_validate_certs` | `true` | Set `false` only for a factory self-signed certificate, or set `ilo_pxe_prep_ca_path` to a bundle that trusts the iLO. |

## Troubleshooting

Certificate verification failed before any change. The iLO is using a factory
self-signed certificate, or the controller trust store does not include its
CA. Set `ilo_pxe_prep_ca_path` to a bundle that trusts it, or set
`ilo_pxe_prep_validate_certs` to `false` for that run. The role does not
continue into `community.general` until this GET succeeds.

`Gen11 has no legacy BIOS`. Leave `ilo_pxe_prep_boot_mode` empty or set
`uefi`. Gen11 cannot be switched to legacy.

`Could not determine the ProLiant generation`. The `Model` string did not
contain Gen10 or Gen11. The role does not guess.

`community.general 7.5.0 or newer`. That floor is the release that added
`SetSecureBoot`. This role writes Secure Boot with `uri` instead, and
still uses `SetOneTimeBoot`'s `boot_override_mode` (since 3.5.0). This
repo pins 8.3.0.

`No iLO snapshot exists`. Restore refuses to invent settings. Run apply once
on that host first. The file is
`<ilo_pxe_prep_snapshot_dir>/<inventory_hostname>.json`.

Apply failed at the reboot, and the node still has the old active BIOS. iLO
keeps the new values pending until reset. Run restore. It compares the pending
BIOS attributes, pending Secure Boot value, and pending boot order with the
snapshot and writes the snapshot back into those pending objects.

The node is off. A differing setting is applied with `PowerOn`, not
`PowerReboot`. The one-time PXE override is armed first, then the node is
powered on.

`NIC boot source ... is not in this iLO BootSources list`. The failure lists
the structured boot strings. Set `ilo_pxe_prep_nic` from that list.

Redfish task output is hidden. The task carries the iLO secret, so `no_log`
is set. The task name and the failure text name the host. They do not repeat
the secret.

## Modules

`community.general` is pinned at `8.3.0` in `collections/edge_host/requirements.yml`.
That pin already contains every parameter this role uses. It is not bumped.

| Call | Since | Used for |
| --- | --- | --- |
| `redfish_info` `GetSystemInventory`, `GetBiosAttributes`, `GetBootOrder`, `GetBootOverride`, `GetManagerInventory` | 0.2.0 | Read model, BIOS, boot order, and firmware. |
| `uri` PATCH `Bios/Settings` | built in | Boot mode, NIC network boot, IPv4 policy, pre-boot NIC. 8.3.0 `SetBiosAttributes` skips a value that already matches the active BIOS, so a pending value would stay. |
| `redfish_config` `SetBootOrder` | 0.2.0 | Standard `Boot.BootOrder` when a boot option's name matches the structured string. |
| `uri` PATCH `SecureBoot` | built in | Turn Secure Boot on or off. Keys are not touched. 8.3.0 `SetSecureBoot` has the same active-value skip as the BIOS module, so the role does not call it. |
| `redfish_command` `SetOneTimeBoot` (`boot_override_mode`) | 3.5.0 for the mode | One PXE boot, UEFI or Legacy. |
| `redfish_command` `DisableBootOverride` | 0.2.0 | Clear a one-time override on restore. |
| `redfish_command` `PowerReboot` | 0.2.0 | One reset when the node is on and a setting differs. |
| `redfish_command` `PowerOn` | 0.2.0 | One power-on when the node is off and a setting differs. A reset is not sent. |

The runtime floor is `community.general` 7.5.0, the release that added
`redfish_config` `SetSecureBoot`. This role does not call that module; it
PATCHes Secure Boot with `uri` because 8.3.0 `SetSecureBoot` skips a value
that already matches the active resource. The only versioned
`community.general` parameter still in use is `boot_override_mode` on
`SetOneTimeBoot` (since 3.5.0). This repo stays on 8.3.0.

`SetBootOrder` in 8.3.0 writes `ComputerSystem.Boot.BootOrder` only. iLO keeps
the persistent order at `/redfish/v1/Systems/1/Bios/Boot/Settings`
(`PersistentBootConfigOrder`). The role PATCHes that URL with
`ansible.builtin.uri`. `hpe.ilo` is not required and is not added to the
offline seed.

`community.general` 8.3.0 Redfish modules cannot verify the iLO TLS
certificate. Before those modules run, a `uri` GET of `/redfish/v1/` checks
the certificate and fails closed. `ilo_pxe_prep_validate_certs` defaults to
`true`. `ilo_pxe_prep_ca_path` is an optional CA bundle. Factory iLO
certificates are self-signed. Set `ilo_pxe_prep_validate_certs` to `false`
only when you accept that on this management network. Every `uri` call uses
the same two settings.

Pass `timeout`. In 8.3.0 the implicit 10 second default is deprecated and warns.

## What this role does not change

Secure Boot keys, firmware, RAID, disk encryption, iLO users, firewall,
OpenSCAP, FIPS, and kickstart or boot files.

## Proof

`scripts/tests/test_ilo_pxe_prep.py` runs the role against a local Redfish stub
shaped like iLO 5/6, including Gen10 UEFI, Gen10 legacy, a Gen11 legacy
refusal, an already-matching host, check mode, snapshot retention, and
restore. That stub is not an iLO. A run on a real Gen10 iLO 5 and a real
Gen11 iLO 6 is the proof that the pending settings and the one reboot behave
on hardware.
