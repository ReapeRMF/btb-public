import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "files"))

with patch.dict(os.environ, {"BUILDER_API_URL": ""}):
    import collector


class CollectorEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        collector.INVENTORY_DIR = root / "inventory"
        collector.OUTBOX_DIR = collector.INVENTORY_DIR / ".builder-outbox"
        collector.NEXTBOOT_DIR = root / "nextboot"
        self.delivery = patch.object(collector, "deliver_pending", return_value=False)
        self.delivery.start()
        self.addCleanup(self.delivery.stop)
        self.addCleanup(self.temp_dir.cleanup)
        self.client = collector.app.test_client()

    def test_archives_report_and_queues_builder_payload(self):
        report = {
            "primary_id": "NODE-SERIAL-01",
            "serial_number": "NODE-SERIAL-01",
            "system": {
                "uuid": "8a4f91c2-38d1-4bda-912c-bbfa47821001",
                "serial": "NODE-SERIAL-01",
            },
            "cpu_count": 16,
            "ram_total_mb": 32768,
            "disks": [],
            "nics": [],
        }

        response = self.client.post("/api/inventory", json=report)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["forward"], "queued")
        archived = collector.INVENTORY_DIR / "NODE-SERIAL-01.json"
        nextboot = collector.NEXTBOOT_DIR / "NODE-SERIAL-01.ipxe"
        queued = collector.OUTBOX_DIR / "8a4f91c2-38d1-4bda-912c-bbfa47821001.json"
        self.assertEqual(json.loads(archived.read_text()), report)
        self.assertTrue(nextboot.exists())
        self.assertEqual(json.loads(queued.read_text())["serial_number"], "NODE-SERIAL-01")

    def test_rejects_reports_without_a_usable_identifier(self):
        response = self.client.post(
            "/api/inventory",
            json={"primary_id": "UNKNOWN", "serial_number": "UNKNOWN"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(collector.INVENTORY_DIR.exists())

    def test_uses_mac_when_report_uuid_is_the_nil_uuid(self):
        report = {
            "primary_id": "00000000-0000-0000-0000-000000000000",
            "system": {"uuid": "00000000-0000-0000-0000-000000000000"},
            "serial_number": "UNKNOWN",
            "mac": "52:54:00:fa:19:bc",
            "disks": [],
            "nics": [],
        }

        response = self.client.post("/api/inventory", json=report)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            (collector.INVENTORY_DIR / f"{collector.safe_primary_id(report)}.json").exists()
        )
        queued = json.loads(next(collector.OUTBOX_DIR.glob("*.json")).read_text())
        self.assertEqual(queued["serial_number"], "")


if __name__ == "__main__":
    unittest.main()
