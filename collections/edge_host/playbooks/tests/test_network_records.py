import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "filter_plugins"))

from network_records import network_records


def plan(**overrides):
    base = {
        "serial": "2026102618",
        "gateway": "192.0.2.1",
        "range_start": "192.0.2.100",
        "range_end": "192.0.2.200",
        "blueprint": {
            "baseDomain": "example.internal",
            "machineNetworkCidr": "192.0.2.0/24",
            "dnsServers": ["192.0.2.53"],
            "ntpServers": ["192.0.2.53"],
        },
        "hosts": [
            {
                "name": "server-01",
                "variables": {
                    "serial_number": "NODE-SERIAL-01",
                    "node_preferences": {"netType": "single", "singleNic": "eno1"},
                    "ipa_inventory": {
                        "interfaces": [
                            {"name": "eno1", "mac_address": "52:54:00:FA:19:BC"},
                            {"name": "eno2", "mac_address": "52:54:00:aa:00:02"},
                        ],
                        "current_ip": "192.0.2.15",
                    },
                },
            }
        ],
    }
    base.update(overrides)
    return base


class NetworkRecordTests(unittest.TestCase):
    def test_builds_dns_and_dhcp_from_the_selected_nic(self):
        result = network_records(plan())

        self.assertEqual(result["error"], "")
        self.assertEqual(
            result["isc_dhcpd_hosts"],
            [{"fqdn": "server-01.example.internal", "mac": "52:54:00:fa:19:bc", "ipv4_ip": "192.0.2.15"}],
        )
        self.assertEqual(result["isc_dhcpd_subnet"], "192.0.2.0")
        self.assertEqual(result["isc_dhcpd_netmask"], "255.255.255.0")
        self.assertEqual(result["dns_server_ip"], "192.0.2.53")
        self.assertEqual(result["dns_domain"], "example.internal")
        self.assertEqual(result["dns_nameserver"], "ns1.example.internal.")
        self.assertEqual(
            result["dns_forward_records"],
            [
                {"name": "ns1", "value": "192.0.2.53"},
                {"name": "server-01", "value": "192.0.2.15"},
            ],
        )
        self.assertEqual(result["dns_reverse_zone"], "2.0.192.in-addr.arpa")
        self.assertIn({"name": "15", "value": "server-01.example.internal."}, result["dns_ptr_records"])
        self.assertIn({"name": "53", "value": "ns1.example.internal."}, result["dns_ptr_records"])

    def test_ui_inventory_keeps_the_selected_nic_when_a_raw_report_differs(self):
        document = plan()
        document["reports"] = [
            {
                "serial_number": "NODE-SERIAL-01",
                "current_ip": "192.0.2.99",
                "nics": [{"ifname": "eno1", "address": "52:54:00:00:00:01"}],
            }
        ]

        result = network_records(document)

        self.assertEqual(result["error"], "")
        self.assertEqual(result["applied"][0]["ipv4_ip"], "192.0.2.15")
        self.assertEqual(result["applied"][0]["mac"], "52:54:00:fa:19:bc")

    def test_genesis_name_is_published_in_dns(self):
        document = plan()
        document["blueprint"]["genesisHostname"] = "genisis"
        document["blueprint"]["genesisIp"] = "192.0.2.35"
        document["blueprint"]["dnsServers"] = []

        result = network_records(document)

        self.assertEqual(result["error"], "")
        self.assertEqual(result["dns_server_ip"], "192.0.2.35")
        self.assertIn({"name": "genisis", "value": "192.0.2.35"}, result["dns_forward_records"])
        self.assertIn({"name": "ns1", "value": "192.0.2.35"}, result["dns_forward_records"])
        self.assertEqual(
            result["dns_cname_records"],
            [{"name": "edge", "value": "genisis.example.internal."}],
        )
        self.assertIn({"name": "35", "value": "genisis.example.internal."}, result["dns_ptr_records"])
        self.assertEqual(
            [host["fqdn"] for host in result["isc_dhcpd_hosts"]],
            ["server-01.example.internal"],
        )

    def test_host_var_ip_overrides_the_ui_inventory_address(self):
        document = plan()
        document["hosts"][0]["variables"]["ipv4_ip"] = "192.0.2.40"
        document["reports"] = [
            {
                "serial_number": "NODE-SERIAL-01",
                "current_ip": "192.0.2.99",
                "nics": [{"ifname": "eno1", "address": "52:54:00:00:00:01"}],
            }
        ]

        result = network_records(document)

        self.assertEqual(result["applied"][0]["ipv4_ip"], "192.0.2.40")
        self.assertEqual(result["applied"][0]["mac"], "52:54:00:fa:19:bc")

    def test_last_octet_is_combined_with_the_machine_network(self):
        document = plan()
        document["hosts"][0]["variables"]["ipv4LastOctet"] = "40"

        result = network_records(document)

        self.assertEqual(result["error"], "")
        self.assertEqual(result["applied"][0]["ipv4_ip"], "192.0.2.40")

    def test_full_host_address_wins_over_the_last_octet(self):
        document = plan()
        document["hosts"][0]["variables"]["ipv4_ip"] = "192.0.2.40"
        document["hosts"][0]["variables"]["ipv4LastOctet"] = "15"

        result = network_records(document)

        self.assertEqual(result["applied"][0]["ipv4_ip"], "192.0.2.40")

    def test_blank_last_octet_keeps_the_ipa_address(self):
        document = plan()
        document["hosts"][0]["variables"]["ipv4LastOctet"] = ""

        result = network_records(document)

        self.assertEqual(result["error"], "")
        self.assertEqual(result["applied"][0]["ipv4_ip"], "192.0.2.15")

    def test_last_octet_replaces_the_last_octet_of_a_wider_network(self):
        document = plan()
        document["blueprint"]["machineNetworkCidr"] = "192.0.0.0/16"
        document["hosts"][0]["variables"]["ipv4LastOctet"] = "40"

        result = network_records(document)

        self.assertEqual(result["error"], "")
        self.assertEqual(result["applied"][0]["ipv4_ip"], "192.0.0.40")
        self.assertIn({"name": "40.0", "value": "server-01.example.internal."}, result["dns_ptr_records"])

    def test_raw_report_does_not_fill_a_missing_ui_nic(self):
        document = plan()
        document["hosts"][0]["variables"]["ipa_inventory"] = {
            "mac": "52:54:00:00:00:99",
            "current_ip": "192.0.2.15",
        }
        document["reports"] = [
            {
                "serial_number": "NODE-SERIAL-01",
                "current_ip": "192.0.2.15/24",
                "nics": [{"ifname": "eno1", "address": "52:54:00:fa:19:bc"}],
            }
        ]

        result = network_records(document)

        self.assertEqual(result["isc_dhcpd_hosts"], [])
        self.assertEqual(
            result["skipped"][0]["reason"],
            "selected NIC was not in the IPA inventory the UI wrote",
        )

    def test_redfish_inventory_is_left_out(self):
        document = plan()
        document["hosts"][0]["variables"].pop("ipa_inventory")
        document["hosts"][0]["variables"]["redfish_inventory"] = {
            "interfaces": [{"name": "eno1", "mac": "AA:BB:CC:DD:EE:FF"}],
            "current_ip": "192.0.2.21",
        }

        result = network_records(document)

        self.assertEqual(result["isc_dhcpd_hosts"], [])
        self.assertEqual(result["skipped"][0]["reason"], "no IPA inventory from the UI")

    def test_placeholder_and_missing_nic_are_skipped(self):
        document = plan()
        document["hosts"] = [
            {"name": "waiting", "variables": {"node_status": "awaiting_ipa"}},
            {
                "name": "no-nic",
                "variables": {
                    "node_preferences": {},
                    "ipa_inventory": {"interfaces": [{"name": "eno1", "mac_address": "52:54:00:fa:19:bc"}]},
                },
            },
        ]

        result = network_records(document)

        self.assertNotEqual(result["error"], "")
        self.assertEqual(result["isc_dhcpd_hosts"], [])
        self.assertEqual(
            [item["reason"] for item in result["skipped"]],
            ["waiting for an IPA report", "no NIC selected in the UI"],
        )

    def test_mixed_vlans_are_rejected(self):
        document = plan()
        second = {
            "name": "server-02",
            "variables": {
                "serial_number": "NODE-SERIAL-02",
                "node_preferences": {
                    "netType": "single",
                    "singleNic": "eno1",
                    "singleVlanEnabled": True,
                    "singleVlanId": "20",
                },
                "ipa_inventory": {
                    "interfaces": [{"name": "eno1", "mac_address": "52:54:00:aa:00:02"}],
                    "current_ip": "192.0.2.16",
                },
            },
        }
        document["hosts"][0]["variables"]["node_preferences"]["singleVlanEnabled"] = True
        document["hosts"][0]["variables"]["node_preferences"]["singleVlanId"] = "10"
        document["hosts"].append(second)

        result = network_records(document)

        self.assertIn("VLAN", result["error"])
        self.assertEqual(result["isc_dhcpd_hosts"], [])

    def test_one_shared_vlan_is_kept(self):
        document = plan()
        document["hosts"][0]["variables"]["node_preferences"]["singleVlanEnabled"] = True
        document["hosts"][0]["variables"]["node_preferences"]["singleVlanId"] = "1"

        result = network_records(document)

        self.assertEqual(result["error"], "")
        self.assertEqual(result["isc_dhcpd_vlan_id"], "1")

    def test_sixteen_bit_reverse_zone(self):
        document = plan()
        document["blueprint"]["machineNetworkCidr"] = "10.20.0.0/16"
        document["blueprint"]["dnsServers"] = ["10.20.0.53"]
        document["hosts"][0]["variables"]["ipa_inventory"]["current_ip"] = "10.20.5.6"
        document["gateway"] = "10.20.0.1"
        document["range_start"] = "10.20.0.100"
        document["range_end"] = "10.20.0.200"

        result = network_records(document)

        self.assertEqual(result["dns_reverse_zone"], "20.10.in-addr.arpa")
        self.assertIn({"name": "6.5", "value": "server-01.example.internal."}, result["dns_ptr_records"])

    def test_missing_pool_does_not_invent_addresses(self):
        document = plan()
        document["gateway"] = ""
        document["range_start"] = ""
        document["range_end"] = ""

        result = network_records(document)

        self.assertIn("isc_dhcpd_network_gateway", result["error"])
        self.assertEqual(result["dns_domain"], "")
        self.assertEqual(result["dns_reverse_zone"], "")
        self.assertEqual(result["dns_forward_records"], [])
        self.assertEqual(result["dns_ptr_records"], [])


if __name__ == "__main__":
    unittest.main()
