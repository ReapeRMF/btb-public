import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "files"))

from report_adapter import to_builder_inspection


class ReportAdapterTests(unittest.TestCase):
    def test_converts_discovery_report_to_builder_inspection(self):
        report = {
            "primary_id": "NODE-SERIAL-01",
            "serial_number": "NODE-SERIAL-01",
            "manufacturer": "Example Systems",
            "cpu_count": 32,
            "ram_total_mb": 65536,
            "management_ip": "192.0.2.10",
            "system": {
                "product": "Rack Server",
                "serial": "NODE-SERIAL-01",
                "uuid": "8a4f91c2-38d1-4bda-912c-bbfa47821001",
            },
            "cpu": {
                "lscpu": [
                    {"field": "Model name:", "data": "Example CPU"},
                ]
            },
            "disks": [
                {"name": "nvme0n1", "type": "disk", "size": 1000, "model": "Drive"},
                {"name": "nvme0n1p1", "type": "part", "size": 100, "model": "Drive"},
                {"name": "sda", "type": "disk", "size": 2000, "model": "HDD"},
            ],
            "nics": [
                {"ifname": "eno1", "address": "52:54:00:fa:19:bc", "operstate": "UP"},
                {"ifname": "eno6", "address": "52:54:00:aa:bb:cc", "operstate": "DOWN"},
            ],
        }

        adapted = to_builder_inspection(report)

        self.assertEqual(adapted["uuid"], report["system"]["uuid"])
        self.assertEqual(adapted["serial_number"], "NODE-SERIAL-01")
        self.assertEqual(adapted["bmc_address"], "192.0.2.10")
        self.assertEqual(adapted["inventory"]["cpu"]["count"], 32)
        self.assertEqual(adapted["inventory"]["cpu"]["model_name"], "Example CPU")
        self.assertEqual(adapted["inventory"]["memory"]["physical_mb"], 65536)
        self.assertEqual(
            [disk["name"] for disk in adapted["inventory"]["disks"]],
            ["/dev/nvme0n1", "/dev/sda"],
        )
        self.assertEqual(
            [interface["name"] for interface in adapted["inventory"]["interfaces"]],
            ["eno1", "eno6"],
        )
        self.assertEqual(
            adapted["inventory"]["interfaces"][0]["mac_address"],
            "52:54:00:fa:19:bc",
        )

    def test_generates_stable_uuid_when_report_has_only_serial_number(self):
        report = {"primary_id": "SERIAL-02", "serial_number": "SERIAL-02"}

        first = to_builder_inspection(report)
        second = to_builder_inspection(report)

        self.assertEqual(first["uuid"], second["uuid"])
        self.assertEqual(first["serial_number"], "SERIAL-02")

    def test_uses_mac_when_serial_and_primary_id_are_placeholder_values(self):
        report = {
            "primary_id": "To be filled by O.E.M.",
            "serial_number": "To be filled by O.E.M.",
            "mac": "52:54:00:fa:19:bc",
        }

        adapted = to_builder_inspection(report)

        self.assertEqual(adapted["serial_number"], "")
        self.assertEqual(
            adapted["uuid"],
            to_builder_inspection(report)["uuid"],
        )

    def test_does_not_treat_system_uuid_as_a_serial_number(self):
        report = {
            "primary_id": "8a4f91c2-38d1-4bda-912c-bbfa47821001",
            "serial_number": "UNKNOWN",
            "system": {
                "uuid": "8a4f91c2-38d1-4bda-912c-bbfa47821001",
                "serial": "To be filled by O.E.M.",
            },
        }

        adapted = to_builder_inspection(report)

        self.assertEqual(adapted["uuid"], report["system"]["uuid"])
        self.assertEqual(adapted["serial_number"], "")

    def test_ignores_nil_system_uuid_and_uses_serial_fallback(self):
        report = {
            "primary_id": "SERIAL-03",
            "serial_number": "SERIAL-03",
            "system": {
                "uuid": "00000000-0000-0000-0000-000000000000",
                "serial": "SERIAL-03",
            },
        }

        adapted = to_builder_inspection(report)

        self.assertNotEqual(adapted["uuid"], report["system"]["uuid"])
        self.assertEqual(adapted["serial_number"], "SERIAL-03")

    def test_rejects_reports_without_a_stable_node_identity(self):
        with self.assertRaisesRegex(ValueError, "usable system UUID"):
            to_builder_inspection({"primary_id": "unknown", "serial_number": "UNKNOWN"})


if __name__ == "__main__":
    unittest.main()
