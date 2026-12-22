import sys
import unittest
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "filter_plugins"))

from agent_install import agent_hosts


ROLE_TEMPLATES = (
    Path(__file__).resolve().parents[2]
    / "roles"
    / "ocp_cluster_pre_install"
    / "templates"
)


def blueprint(**overrides):
    base = {
        "clusterName": "ocp-baremetal",
        "baseDomain": "example.internal",
        "controlPlaneTopology": "HighlyAvailable",
        "machineNetworkCidr": "192.0.2.0/24",
        "networkGateway": "192.0.2.1",
        "dnsServers": ["192.0.2.10"],
        "ntpServers": ["192.0.2.10"],
        "apiVip": "192.0.2.2",
        "ingressVip": "192.0.2.3",
        "caCertBundle": "TEST-CA",
    }
    base.update(overrides)
    return base


def host(name, role, octet, preferences, interfaces, rendezvous=False, **variables):
    entry = {
        "name": name,
        "variables": {
            "role": role,
            "rendezvous": rendezvous,
            "ipv4LastOctet": str(octet),
            "node_preferences": preferences,
            "ipa_inventory": {"interfaces": interfaces},
        },
    }
    entry["variables"].update(variables)
    return entry


def nic(name, mac):
    return {"name": name, "mac_address": mac}


def single(nic_name, vlan=None):
    return {
        "netType": "single",
        "singleNic": nic_name,
        "singleVlanEnabled": vlan is not None,
        "singleVlanId": "" if vlan is None else str(vlan),
        "rootDisk": f"SERIAL-{nic_name}",
    }


def bond(nic_names, vlan=None):
    return {
        "netType": "bond",
        "bondNics": nic_names,
        "bondVlanEnabled": vlan is not None,
        "bondVlanId": "" if vlan is None else str(vlan),
        "rootDisk": "SERIAL-BOND",
    }


def l3_interface(network_config):
    for interface in network_config["interfaces"]:
        address = (interface.get("ipv4") or {}).get("address") or []
        if address:
            return interface
    return None


class AgentInstallTests(unittest.TestCase):
    def test_four_network_shapes_round_trip_through_the_templates(self):
        plan = {
            "blueprint": blueprint(),
            "hosts": [
                host(
                    "control-01",
                    "master",
                    11,
                    single("eno5", 1),
                    [nic("eno5", "52:54:00:AA:00:05"), nic("eno6", "52:54:00:11:00:06")],
                    rendezvous=True,
                ),
                host(
                    "control-02",
                    "master",
                    12,
                    bond(["eno5", "eno6"]),
                    [nic("eno5", "52:54:00:12:00:05"), nic("eno6", "52:54:00:12:00:06")],
                ),
                host(
                    "control-03",
                    "master",
                    13,
                    single("eno5"),
                    [nic("eno5", "52:54:00:13:00:05")],
                ),
                host(
                    "worker-01",
                    "worker",
                    14,
                    bond(["eno5", "eno6"], 1),
                    [nic("eno5", "52:54:00:14:00:05"), nic("eno6", "52:54:00:14:00:06")],
                ),
            ],
        }
        result = agent_hosts(plan)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["platform"], "baremetal")
        self.assertEqual(result["api_vips"], ["192.0.2.2"])
        self.assertEqual(result["ingress_vips"], ["192.0.2.3"])
        self.assertEqual(result["master_replicas"], 3)
        self.assertEqual(result["worker_replicas"], 1)
        self.assertEqual(result["rendezvous_ip"], "192.0.2.11")
        self.assertEqual(result["edge_fqdn"], "edge.example.internal")
        self.assertEqual(result["ntp_sources"], ["192.0.2.10"])

        by_name = {item["hostname"]: item for item in result["hosts"]}
        control = by_name["control-01"]
        self.assertEqual(control["root_device_hints"]["serialNumber"], "SERIAL-eno5")
        self.assertEqual(control["interfaces"], [{"name": "eno5", "macAddress": "52:54:00:aa:00:05"}])
        control_l3 = l3_interface(control["network_config"])
        self.assertEqual(control_l3["name"], "eno5.1")
        self.assertEqual(control_l3["vlan"]["id"], 1)
        self.assertEqual(control_l3["vlan"]["base-iface"], "eno5")
        self.assertEqual(control_l3["ipv4"]["address"][0]["ip"], "192.0.2.11")
        self.assertEqual(control_l3["ipv4"]["address"][0]["prefix-length"], 24)
        self.assertFalse(control["network_config"]["interfaces"][0]["ipv4"]["enabled"])

        bonded = by_name["control-02"]
        bond_l3 = l3_interface(bonded["network_config"])
        self.assertEqual(bond_l3["name"], "bond0")
        self.assertEqual(bond_l3["link-aggregation"]["port"], ["eno5", "eno6"])
        self.assertEqual(bond_l3["link-aggregation"]["mode"], "active-backup")
        self.assertEqual(bond_l3["ipv4"]["address"][0]["ip"], "192.0.2.12")
        self.assertNotIn("vlan", bond_l3)

        plain = by_name["control-03"]
        plain_l3 = l3_interface(plain["network_config"])
        self.assertEqual(plain_l3["name"], "eno5")
        self.assertEqual(plain_l3["ipv4"]["address"][0]["ip"], "192.0.2.13")
        self.assertEqual(len(plain["network_config"]["interfaces"]), 1)

        worker = by_name["worker-01"]
        worker_l3 = l3_interface(worker["network_config"])
        self.assertEqual(worker_l3["name"], "bond0.1")
        self.assertEqual(worker_l3["vlan"]["base-iface"], "bond0")
        self.assertEqual(
            [item["name"] for item in worker["interfaces"]],
            ["eno5", "eno6"],
        )
        bond_iface = next(item for item in worker["network_config"]["interfaces"] if item["type"] == "bond")
        self.assertFalse(bond_iface["ipv4"]["enabled"])
        self.assertEqual(
            worker["network_config"]["routes"]["config"][0]["next-hop-interface"],
            "bond0.1",
        )
        self.assertEqual(
            worker["network_config"]["dns-resolver"]["config"]["server"],
            ["192.0.2.10"],
        )

        rendered = render_templates(result)
        install_config = yaml.safe_load(rendered["install-config.yaml"])
        agent_config = yaml.safe_load(rendered["agent-config.yaml"])
        self.assertEqual(install_config["platform"]["baremetal"]["apiVIPs"], ["192.0.2.2"])
        self.assertEqual(install_config["platform"]["baremetal"]["ingressVIPs"], ["192.0.2.3"])
        self.assertEqual(install_config["controlPlane"]["replicas"], 3)
        self.assertEqual(install_config["compute"][0]["replicas"], 1)
        self.assertEqual(install_config["metadata"]["name"], "ocp-baremetal")
        self.assertEqual(install_config["baseDomain"], "example.internal")
        self.assertIn("TEST-CA", rendered["install-config.yaml"])
        self.assertEqual(agent_config["rendezvousIP"], "192.0.2.11")
        self.assertEqual(agent_config["additionalNTPSources"], ["192.0.2.10"])
        recovered = {item["hostname"]: item for item in agent_config["hosts"]}
        self.assertEqual(recovered["control-01"]["role"], "master")
        self.assertEqual(recovered["control-01"]["rootDeviceHints"]["serialNumber"], "SERIAL-eno5")
        self.assertEqual(recovered["control-01"]["interfaces"][0]["macAddress"], "52:54:00:aa:00:05")
        self.assertEqual(l3_interface(recovered["worker-01"]["networkConfig"])["name"], "bond0.1")
        self.assertEqual(l3_interface(recovered["control-02"]["networkConfig"])["ipv4"]["address"][0]["ip"], "192.0.2.12")
        self.assertEqual(l3_interface(recovered["control-03"]["networkConfig"])["name"], "eno5")

    def test_compact_sno_omits_vips_and_uses_the_ipa_address(self):
        result = agent_hosts(
            {
                "blueprint": blueprint(
                    controlPlaneTopology="SingleNode",
                    apiVip="",
                    ingressVip="",
                ),
                "hosts": [
                    host(
                        "control-01",
                        "master",
                        "",
                        single("eno5"),
                        [nic("eno5", "52:54:00:11:00:05")],
                        rendezvous=True,
                        ipv4LastOctet="",
                        ipa_inventory={
                            "interfaces": [nic("eno5", "52:54:00:11:00:05")],
                            "current_ip": "192.0.2.11",
                        },
                    )
                ],
            }
        )
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["platform"], "none")
        self.assertEqual(result["api_vips"], [])
        self.assertEqual(result["ingress_vips"], [])
        self.assertEqual(result["rendezvous_ip"], "192.0.2.11")
        rendered = render_templates(result)
        install_config = yaml.safe_load(rendered["install-config.yaml"])
        self.assertEqual(install_config["platform"], {"none": {}})
        self.assertNotIn("baremetal", install_config["platform"])

    def test_published_ipv4_wins_over_the_octet(self):
        result = agent_hosts(
            {
                "blueprint": blueprint(controlPlaneTopology="SingleNode"),
                "hosts": [
                    host(
                        "control-01",
                        "master",
                        99,
                        single("eno5"),
                        [nic("eno5", "52:54:00:11:00:05")],
                        rendezvous=True,
                        ipv4_ip="192.0.2.11",
                    )
                ],
            }
        )
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["hosts"][0]["address"], "192.0.2.11")

    def test_compact_cluster_keeps_every_duty_and_schedules_no_workers(self):
        duties = ["master", "worker", "storage"]
        hosts = []
        for index, name in enumerate(("control-01", "control-02", "control-03"), start=11):
            hosts.append(
                host(
                    name,
                    "worker",
                    index,
                    single("eno5"),
                    [nic("eno5", f"52:54:00:{index}:00:05")],
                    rendezvous=(name == "control-01"),
                    roles=duties,
                )
            )
        result = agent_hosts({"blueprint": blueprint(controlPlaneTopology="Compact"), "hosts": hosts})
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["platform"], "baremetal")
        self.assertEqual(result["master_replicas"], 3)
        self.assertEqual(result["worker_replicas"], 0)
        self.assertEqual(result["api_vips"], ["192.0.2.2"])
        self.assertEqual([item["role"] for item in result["hosts"]], ["master", "master", "master"])
        self.assertEqual(result["hosts"][0]["duties"], duties)
        rendered = render_templates(result)
        install_config = yaml.safe_load(rendered["install-config.yaml"])
        self.assertEqual(install_config["controlPlane"]["replicas"], 3)
        self.assertEqual(install_config["compute"][0]["replicas"], 0)
        self.assertEqual(install_config["platform"]["baremetal"]["apiVIPs"], ["192.0.2.2"])

    def test_incomplete_inventory_is_rejected(self):
        complete = host(
            "control-01",
            "master",
            11,
            single("eno5"),
            [nic("eno5", "52:54:00:11:00:05")],
            rendezvous=True,
        )
        cases = [
            ("Highly Available needs three masters.", {"blueprint": blueprint(), "hosts": [complete]}),
            (
                "Highly Available needs apiVip and ingressVip",
                {
                    "blueprint": blueprint(apiVip="", ingressVip=""),
                    "hosts": [
                        complete,
                        host("control-02", "master", 12, single("eno5"), [nic("eno5", "52:54:00:12:00:05")]),
                        host("control-03", "master", 13, single("eno5"), [nic("eno5", "52:54:00:13:00:05")]),
                    ],
                },
            ),
            (
                "apiVip is the same address as a node.",
                {
                    "blueprint": blueprint(apiVip="192.0.2.11"),
                    "hosts": [
                        complete,
                        host("control-02", "master", 12, single("eno5"), [nic("eno5", "52:54:00:12:00:05")]),
                        host("control-03", "master", 13, single("eno5"), [nic("eno5", "52:54:00:13:00:05")]),
                    ],
                },
            ),
            (
                "Exactly one master must be the rendezvous host.",
                {
                    "blueprint": blueprint(controlPlaneTopology="SingleNode"),
                    "hosts": [host("control-01", "master", 11, single("eno5"), [nic("eno5", "52:54:00:11:00:05")])],
                },
            ),
            (
                "needs at least two NICs",
                {
                    "blueprint": blueprint(controlPlaneTopology="SingleNode"),
                    "hosts": [
                        host(
                            "control-01",
                            "master",
                            11,
                            bond(["eno5"]),
                            [nic("eno5", "52:54:00:11:00:05")],
                            rendezvous=True,
                        )
                    ],
                },
            ),
            (
                "VLAN ID must be a number from 1 to 4094.",
                {
                    "blueprint": blueprint(controlPlaneTopology="SingleNode"),
                    "hosts": [
                        host(
                            "control-01",
                            "master",
                            11,
                            single("eno5", 4095),
                            [nic("eno5", "52:54:00:11:00:05")],
                            rendezvous=True,
                        )
                    ],
                },
            ),
            (
                "Compact needs three nodes.",
                {
                    "blueprint": blueprint(controlPlaneTopology="Compact"),
                    "hosts": [
                        host(
                            "control-01",
                            "master",
                            11,
                            single("eno5"),
                            [nic("eno5", "52:54:00:11:00:05")],
                            rendezvous=True,
                            roles=["master", "worker", "storage"],
                        )
                    ],
                },
            ),
            (
                "needs master, worker, and storage roles.",
                {
                    "blueprint": blueprint(controlPlaneTopology="Compact"),
                    "hosts": [
                        host("control-01", "master", 11, single("eno5"), [nic("eno5", "52:54:00:11:00:05")], rendezvous=True, roles=["master", "worker", "storage"]),
                        host("control-02", "master", 12, single("eno5"), [nic("eno5", "52:54:00:12:00:05")], roles=["master"]),
                        host("control-03", "master", 13, single("eno5"), [nic("eno5", "52:54:00:13:00:05")], roles=["master", "worker", "storage"]),
                    ],
                },
            ),
            (
                "still waiting for hardware.",
                {
                    "blueprint": blueprint(controlPlaneTopology="SingleNode"),
                    "hosts": [host("control-01", "master", 11, single("eno5"), [nic("eno5", "52:54:00:11:00:05")], rendezvous=True, node_status="awaiting_ipa")],
                },
            ),
        ]
        for expected, plan in cases:
            with self.subTest(expected=expected):
                result = agent_hosts(plan)
                self.assertFalse(result["ok"])
                self.assertIn(expected, result["error"])


def render_templates(result):
    environment = Environment(loader=FileSystemLoader(ROLE_TEMPLATES), autoescape=False)
    environment.filters["to_nice_yaml"] = lambda value, indent=2: yaml.safe_dump(
        value, sort_keys=False, default_flow_style=False
    ).rstrip("\n")
    values = {
        "ocp_cluster_pre_install_ocp_cluster_name": result["cluster_name"],
        "ocp_cluster_pre_install_site_domain_name": result["base_domain"],
        "ocp_cluster_pre_install_site_network_cidr": result["machine_network_cidr"],
        "ocp_cluster_pre_install_edge_mirror_registry_fqdn": result["edge_fqdn"],
        "ocp_cluster_pre_install_ocp_master_replica_count": result["master_replicas"],
        "ocp_cluster_pre_install_ocp_worker_replica_count": result["worker_replicas"],
        "ocp_cluster_pre_install_agent_platform": result["platform"],
        "ocp_cluster_pre_install_ocp_api_vips": result["api_vips"],
        "ocp_cluster_pre_install_ocp_ingress_vips": result["ingress_vips"],
        "ocp_cluster_pre_install_ocp_nodes": result["hosts"],
        "ocp_cluster_pre_install_rendezvous_ip": result["rendezvous_ip"],
        "ocp_cluster_pre_install_ntp_sources": result["ntp_sources"],
        "ocp_cluster_pre_install_pull_secret_contents": '{"auths":{}}',
        "ocp_cluster_pre_install_ssh_key_contents": "ssh-ed25519 AAAA test-key",
        "ocp_cluster_pre_install_ca_cert_contents": result["ca_cert_bundle"],
    }
    rendered = {}
    for name in ("ocp-metal-install-config.j2", "ocp-metal-agent-config.j2"):
        output_name = "install-config.yaml" if "install" in name else "agent-config.yaml"
        rendered[output_name] = environment.get_template(name).render(values)
        yaml.safe_load(rendered[output_name])
    return rendered


if __name__ == "__main__":
    unittest.main()
