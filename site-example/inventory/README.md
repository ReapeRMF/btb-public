# Example inventory

This is a fake site inventory. The network is TEST-NET-1 `192.0.2.0/24`, VLAN 1. It is not a real site. Do not put real hostnames, addresses, or secrets here. A real site inventory lives outside this repo.

Pass this file with `-i`, or set `BTB_INVENTORY`. When neither is given and the checkout has no legacy site files (`payload/site.env`, `secrets/`, `inventory/`), `./btb` uses this example inventory and prints the example-site warning. When `BTB_SITE_DIR` is set, `./btb` defaults to `$BTB_SITE_DIR/inventory/hosts.yml`. With legacy site files and no `-i`, `./btb` still stops and asks for an inventory:

```bash
./btb -i site-example/inventory/hosts.yml site.yml
```

`./btb` prints a warning while this example is in use, including when `-i` is the `site-example/inventory/` directory. A copy of this tree warns too, because `site_name` is `example`. `btb_root` is the repository root. `./btb` passes `-e btb_root=` last, so a user `-e btb_root=` does not point the role at another tree. It is not derived from the inventory directory, so the same play works when `-i` points at a copy of this tree outside the repo.

`group_vars/all/main.yml` holds builder paths (`cache_dir`, `drive_stage`, the DVD filename, sibling checkouts, the pull-secret path). `group_vars/all/site.yml` holds the fake site shape (`site_name`, `project`, `environment`, `site`, `network`). It does not override `openshift_releases`. The default in `pins/` applies.

`network.address` is the first three octets (`192.0.2`). Host `ipv4_ip`, DNS, NTP, and gateway values are the last octet. That is the shape the edge play already concatenates. `ansible_host` on each inventory host is the full TEST-NET-1 address.

The edge play does not load this inventory. Its baked group_vars repeat these key names. Keys that still exist only in the configurator RPM are listed in `docs/baked-group-vars.md`.

Extra refused disk serials for this example belong in `group_vars/all/local.yml` next to these files. That path is gitignored. A site inventory outside the repo uses its own `group_vars/all/local.yml`.
