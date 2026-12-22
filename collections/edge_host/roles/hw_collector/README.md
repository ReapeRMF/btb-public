# `hw_collector` role

`hw_collector_enabled` defaults to `true`. When it is `false`, this role
does not install the collector and does not publish the ISO. The
on-media bundle name stays `hw-interrogator`. Kickstart `%post` still
enables `hw-interrogator.service`. The argument spec lists the flag
only. The rest of the role interface is a follow-up.

This role deploys a containerized Flask/Gunicorn receiver for hardware reports
from the discovery image. The report receiver is a separate service from the
Builder UI and does not store the UI database itself.

## Data flow

1. IPA posts a JSON report to `POST /api/inventory`.
2. The collector archives the original report as
   `/var/lib/hardware-inventory/<primary_id>.json` and generates the existing
   next-boot iPXE file under `/var/www/html/nextboot/`.
3. The collector adapts the report to the Builder inspection format and posts
   it to `POST /api/v1/inspections`.
4. If the Builder is unavailable, the adapted report remains in
   `/var/lib/hardware-inventory/.builder-outbox/` and is retried automatically.
   IPA also retries its report submission and does not reboot until submission
   succeeds (unless chain mode is enabled).

The adapter preserves the hardware UUID when available and otherwise derives a
stable UUID from the serial number or primary identifier. Serial numbers remain
available as first-class fields so operators can link discovered hardware to
Ansible inventory. PostgreSQL for the Builder is container `ocp-metal-ui-db`,
with data in `/var/lib/ocp-metal-ui/postgres`. The collector's JSON archive
and forwarding queue are persisted on the host.

## Portable, air-gapped deployment

Build and export the collector image on a connected workstation with
`playbooks/seed_airgap_bundle.yml`. By default, staging is created under
`$HOME/airgap_shipment`; override `staging_dir` or `roles_source_dir` when the
two source checkouts are not siblings. The `airgap_bundle.tar.gz` includes
`container_images/hw-collector-latest.tar`. Transfer the bundle to the
air-gapped host and run `playbooks/deploy_airgap_bastion.yml` to load the
image. The source checkout for this role must also be present on the target
when Ansible applies the role; the image itself has no runtime internet
dependency.

The systemd unit runs the image with host networking, a non-root service
account, a read-only container filesystem, no Linux capabilities, and only the
report and next-boot directories mounted for persistence. SELinux relabeling is
disabled for this container so the host Apache process retains access to the
next-boot files; access to the mounted directories is still constrained by the
collector's host UID and filesystem permissions.

When firewalld is active, the role opens the configured `collector_port` for
TCP so discovery nodes can submit reports.

## Configuration

See `defaults/main.yml`. Common overrides:

- `collector_port` — the collector's own receiver port (default `5000`).
  Discovery nodes post reports here. This is not the metal UI port.
- `collector_builder_api_url` — metal UI inspections API, without the API path
  (default `http://127.0.0.1:3003`). The collector forwards a stored report
  there. It does not listen on that port.
- `collector_builder_retry_interval` — retry interval for queued Builder
  reports, in seconds
- `collector_data_dir` — persistent JSON archive and forwarding outbox
- `collector_nextboot_dir` — generated next-boot iPXE scripts served by Apache

Set `collector_builder_api_url` to the Builder host reachable from genesis
if the Builder does not run on the same machine. The interface API must be
reachable at `<collector_builder_api_url>/api/v1/inspections`.

## Operations

```sh
systemctl status hw-interrogator.service
curl --fail http://127.0.0.1:5000/healthz
journalctl -u hw-interrogator.service
```

An empty `.builder-outbox` directory means no reports are waiting for delivery.
Reports rejected by the Builder remain queued and are logged for operator
investigation.
