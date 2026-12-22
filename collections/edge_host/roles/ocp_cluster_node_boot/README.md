# `ocp_cluster_node_boot`

Boots the cluster nodes from the agent ISO. Three methods:

| Method | What happens |
| --- | --- |
| `manual` (default) | Prints the ISO URL, the node list and the iLO steps. Changes nothing |
| `redfish_virtual_media` | On each HPE iLO: inserts the ISO URL as virtual CD, sets a one-time CD boot, powers the node on (or ForceRestart if it is on) |
| `none` | Does nothing; the nodes are booted some other way |

It never reboots a node twice for the same ISO, and never once the install
has started or finished, unless `ocp_cluster_install_force=true`. With
`ocp_cluster_node_boot_action: eject` it removes the ISO after the install.

## Quick start

```bash
ansible-playbook -i examples/hosts.yml examples/playbook.yml -e @ilo-secret.yml --ask-vault-pass
```

`ilo-secret.yml` (vaulted) holds `ocp_cluster_node_boot_bmc_password`.

## Credentials

One shared iLO account for every node (`ocp_cluster_node_boot_bmc_username`
and `_password`). Every task that carries the password is `no_log`, and
errors name the node and HTTP status only. The argument spec marks both as
`no_log`. Keep the password in the vault, never in the inventory in clear
text.

## Re-run safety

- `<install_dir>/.btb-nodes-booted.json` maps each node name to the sha256
  of the agent ISO stamp (`.btb-agent-iso.json`) it was booted from. It is
  rewritten after each node boots.
- A re-run boots only nodes with no entry for the current ISO. A new URL
  for the same ISO (a hostname rename, http to https) reboots nothing. An
  added worker boots only that worker. If node 3 of 3 fails, the retry
  boots node 3 only.
- A rebuilt ISO (new agent ISO stamp) boots every node again. The ISO role
  refuses that rebuild once nodes booted, unless forced.
- `<install_dir>/.btb-install-started.json` (from
  `ocp_cluster_install_wait`, written before its first wait) stops every
  boot: with every node booted it reports and skips, and with a node not
  yet booted it fails and names the node, because a reset could break the
  install.
- `<install_dir>/.btb-install-complete.json` stops every boot.
- `ocp_cluster_install_force=true` boots every node again.

## Variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `ocp_cluster_node_boot_method` | `manual` | `redfish_virtual_media`, `manual` or `none` |
| `ocp_cluster_node_boot_action` | `boot` | `boot` or `eject` |
| `ocp_cluster_node_boot_iso_url` | `""` | URL the iLO fetches the ISO from; required for boot and eject |
| `ocp_cluster_node_boot_nodes` | `[]` | `[{name, bmc_address}]`; unique names, address is host or host:port; optional `redfish_system`, `redfish_manager` |
| `ocp_cluster_node_boot_bmc_username` | `""` | Shared iLO user |
| `ocp_cluster_node_boot_bmc_password` | `""` | Shared iLO password (vault) |
| `ocp_cluster_node_boot_validate_certs` | `true` | Verify the iLO certificate |
| `ocp_cluster_node_boot_ca_path` | `""` | PEM with the iLO CA; empty uses the system trust store |
| `ocp_cluster_node_boot_install_dir` | `ocp_cluster_install_dir`, else `/opt/ocp/baremetal/4.20.36/install` | Where the stamps live |
| `ocp_cluster_node_boot_force` | `ocp_cluster_install_force` or `false` | Boot anyway |

## Optional-component matrix

| Piece | Default | Off means |
| --- | --- | --- |
| Whole role | `manual` | `none` skips it entirely |
| Redfish (HPE iLO 5/6 only) | off | Operator boots from the printed URL. Dell iDRAC, Supermicro and other BMCs: use `manual` or `none` |
| Eject | not run | Run with `action: eject` after the install, or leave the media in. Needs `iso_url`; ejects only that image |

No hard dependencies. Redfish needs HTTPS to each iLO and an ISO URL the
iLO can reach (`ocp_cluster_agent_iso` with publish on serves one).

## Redfish calls

All with `ansible.builtin.uri` and basic auth, so there is no collection
dependency and the calls are visible here:

1. `GET /redfish/v1`: vendor must be HPE (else use `manual`).
2. `GET /redfish/v1/Systems` and `/redfish/v1/Managers`: the first member
   of each (`Systems/1` and `Managers/1` on iLO 5/6), unless the node entry
   sets `redfish_system` or `redfish_manager`.
3. `GET <manager>/VirtualMedia` and each member: the slot with
   `CD` (or `DVD`) in `MediaTypes`.
4. `POST ...EjectMedia` when other media is in, `POST ...InsertMedia
   {"Image": url}` unless the ISO is already in.
5. `PATCH <system>` `Boot: {BootSourceOverrideTarget: Cd,
   BootSourceOverrideEnabled: Once}`.
6. `POST <system>/Actions/ComputerSystem.Reset`: `On` when off,
   `ForceRestart` when on.

## Tags

`ocp_cluster_node_boot`, `node_boot`.

## Troubleshooting

- **"supports HPE iLO only"**: another BMC vendor. Use `manual`.
- **HTTP 401**: the shared iLO account was refused on that node.
- **Node boots the disk, not the ISO**: the iLO could not fetch the URL.
  From the iLO's network, `curl -I <iso_url>`; check httpd and SELinux
  (`httpd_sys_content_t`).
- **TLS or certificate error** (the failure says the Redfish call failed
  and the response is hidden): iLO ships a self-signed certificate. Keep
  `validate_certs: true`. Export the iLO CA (or, for a self-signed iLO,
  its certificate: iLO web UI, Security > SSL Certificate, or
  `openssl s_client -connect <ilo>:443 -showcerts`) to a PEM file on the
  edge host, for example `/etc/pki/ilo/ilo-ca.pem`, and set
  `ocp_cluster_node_boot_ca_path` to it. Or add it to the system trust
  (`/etc/pki/ca-trust/source/anchors`, then `update-ca-trust`) and leave
  `ca_path` empty. `validate_certs: false` works but is not recommended.
- **"were not booted from this ISO, but the install ... has started"**: a
  node has no boot entry while the agents are installing. Boot it by hand
  if it really needs the ISO, or force a full reboot.
- **"needs ocp_cluster_node_boot_iso_url ..."**: an input is missing, a
  `bmc_address` is empty, or two nodes share a name.

## Check mode

`--check` reads each iLO (GET only) and reports what it would change.
