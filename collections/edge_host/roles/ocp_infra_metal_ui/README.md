# ocp_infra_metal_ui

Deploys and starts the airgap `ocp-metal-ui` container as a host-networked
systemd service backed by PostgreSQL (`ocp-metal-ui-db` on `127.0.0.1:5433`),
matching the kickstart bundle deploy script (`airgap-deploy-bundle.sh`).

## Quick start

```yaml
- name: Start the airgap metal UI
  hosts: localhost
  connection: local
  roles:
    - role: ocp_infra_metal_ui
      vars:
        ocp_metal_ui_enabled: true
```

## Variables

| Variable | Default | Description |
| --- | --- | --- |
| `ocp_metal_ui_enabled` | `true` | Set `false` to skip starting the UI container; `/var/lib/ocp-metal-ui` stays intact. |
| `_ocp_infra_metal_ui_image` | `localhost/ocp-metal-ui-engine:latest` | Pre-loaded Podman image tag. |
| `_ocp_infra_metal_ui_bind_address` | `192.0.2.10` (or `genesisIp`) | Bind address passed as `HOST`. |
| `_ocp_infra_metal_ui_port` | `8080` | TCP listen port passed as `PORT` and opened in firewalld. |
| `_ocp_infra_metal_ui_state_dir` | `/var/lib/ocp-metal-ui` | Persistent state and workspace directory. |
| `_ocp_infra_metal_ui_db_host` | `127.0.0.1` | PostgreSQL host for `ocp-metal-ui-db`. |
| `_ocp_infra_metal_ui_db_port` | `5433` | PostgreSQL port for `ocp-metal-ui-db`. |
| `_ocp_infra_metal_ui_db_name` | `ocp_metal_ui` | PostgreSQL database name. |
| `_ocp_infra_metal_ui_db_user` | `ocp_metal_ui` | PostgreSQL user name. |
| `_ocp_infra_metal_ui_db_env_file` | `/var/lib/ocp-metal-ui/db.env` | Mode `0600` env file holding `DATABASE_URL` (never written into the unit file). |
| `_ocp_infra_metal_ui_db_service_name` | `ocp-metal-ui-db` | Database unit ordered before the UI service. |

## Optional-component matrix

| `ocp_metal_ui_enabled` | Behavior |
| --- | --- |
| `true` | Validates Podman and image, creates TLS cert if missing, renders systemd unit with `db.env`, opens firewall port, enables and starts service. |
| `false` | Skips all tasks; no container or systemd unit is modified. |

## Troubleshooting

- If the UI fails to start with a missing `DATABASE_URL` error, verify `/var/lib/ocp-metal-ui/db.env` exists (mode `0600`) and points to `postgresql://ocp_metal_ui:<password>@127.0.0.1:5433/ocp_metal_ui`, and that `ocp-metal-ui-db` is listening on `127.0.0.1:5433`.
- Legacy SQLite (`DATABASE_PATH=.../ocp-metal-ui.sqlite3`) is unsupported and rejected by the role's unit assertion.
