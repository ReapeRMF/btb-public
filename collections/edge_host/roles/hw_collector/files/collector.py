import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, jsonify, request

from report_adapter import is_usable_identifier, to_builder_inspection


app = Flask(__name__)
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
logger = logging.getLogger("hw_collector")

INVENTORY_DIR = Path(os.environ.get("INVENTORY_DIR", "/var/lib/hardware-inventory"))
NEXTBOOT_DIR = Path(os.environ.get("NEXTBOOT_DIR", "/var/www/html/nextboot"))
OUTBOX_DIR = INVENTORY_DIR / ".builder-outbox"
COLLECTOR_PORT = int(os.environ.get("COLLECTOR_PORT", "5000"))
BUILDER_API_URL = os.environ.get("BUILDER_API_URL", "").rstrip("/")
BUILDER_RETRY_INTERVAL = max(5, int(os.environ.get("BUILDER_RETRY_INTERVAL", "30")))
BASTION_IP = os.environ.get("BASTION_IP", "127.0.0.1")
SAFE_PRIMARY_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def safe_primary_id(data):
    if not isinstance(data, dict):
        raise ValueError("Hardware report must be a JSON object.")
    system = data.get("system")
    system = system if isinstance(system, dict) else {}
    for candidate in (
        data.get("primary_id"),
        data.get("serial_number"),
        system.get("serial"),
        system.get("uuid"),
        data.get("mac"),
        data.get("management_mac"),
    ):
        if not is_usable_identifier(candidate):
            continue
        original = candidate.strip()
        normalized = re.sub(r"[^A-Za-z0-9_.-]+", "-", original).strip(".-")
        if not normalized:
            continue
        if normalized != original or len(normalized) > 128:
            suffix = hashlib.sha256(original.encode("utf-8")).hexdigest()[:10]
            normalized = f"{normalized[:117]}-{suffix}"
        if SAFE_PRIMARY_ID.fullmatch(normalized):
            return normalized
    raise ValueError("Report must include a usable node identifier.")


def atomic_write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as temporary:
        json.dump(data, temporary, indent=2, sort_keys=True)
        temporary.write("\n")
        temporary_path = Path(temporary.name)
    os.replace(temporary_path, path)


def write_nextboot(primary_id):
    NEXTBOOT_DIR.mkdir(parents=True, exist_ok=True)
    script = f"""#!ipxe
echo ================================================
echo Hardware discovery complete for {primary_id}
echo Booting OpenShift Installer (Air-Gapped)...
echo ================================================
kernel http://{BASTION_IP}/openshift/vmlinuz
initrd http://{BASTION_IP}/openshift/initrd.img
imgargs vmlinuz initrd=initrd.img coreos.live.rootfs_url=http://{BASTION_IP}/openshift/rootfs.img ip=dhcp rd.neednet=1 quiet
boot
"""
    path = NEXTBOOT_DIR / f"{primary_id}.ipxe"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8")


def forward_report(report):
    if not BUILDER_API_URL:
        raise ValueError("BUILDER_API_URL is not configured.")
    request = Request(
        f"{BUILDER_API_URL}/api/v1/inspections",
        data=json.dumps(report, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        if response.status not in (200, 201, 202):
            raise URLError(f"Builder API returned HTTP {response.status}")


def deliver_pending(path):
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        logger.error("Unable to read queued Builder report %s: %s", path.name, error)
        return False
    try:
        forward_report(report)
    except HTTPError as error:
        logger.warning(
            "Builder rejected queued report %s with HTTP %s: %s",
            path.name,
            error.code,
            error.reason,
        )
        return False
    except (URLError, TimeoutError, OSError) as error:
        logger.warning("Builder is unavailable for queued report %s: %s", path.name, error)
        return False
    try:
        path.unlink()
    except OSError as error:
        logger.error("Report was delivered but queue file %s could not be removed: %s", path.name, error)
        return False
    logger.info("Forwarded report %s to the Builder API", path.name)
    return True


def retry_pending_reports():
    while True:
        time.sleep(BUILDER_RETRY_INTERVAL)
        try:
            queued_reports = sorted(OUTBOX_DIR.glob("*.json"))
        except OSError as error:
            logger.error("Unable to scan Builder report outbox: %s", error)
            continue
        for path in queued_reports:
            deliver_pending(path)


def start_retry_worker():
    if BUILDER_API_URL:
        worker = threading.Thread(
            target=retry_pending_reports,
            name="builder-report-retry",
            daemon=True,
        )
        worker.start()


@app.get("/healthz")
def health():
    return jsonify({"status": "ok"})


@app.post("/api/inventory")
def receive():
    data = request.get_json(force=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Report must be a JSON object."}), 400
    try:
        primary_id = safe_primary_id(data)
        INVENTORY_DIR.mkdir(parents=True, exist_ok=True)
        atomic_write_json(INVENTORY_DIR / f"{primary_id}.json", data)
        write_nextboot(primary_id)
    except ValueError as error:
        logger.error("Unable to store hardware report: %s", error)
        return jsonify({"status": "error", "message": str(error)}), 400
    except OSError as error:
        logger.error("Unable to persist hardware report %s: %s", primary_id, error)
        return jsonify(
            {
                "status": "error",
                "message": "Unable to persist hardware report or next-boot script.",
            }
        ), 500

    try:
        builder_report = to_builder_inspection(data)
    except ValueError as error:
        logger.error("Stored report %s could not be forwarded: %s", primary_id, error)
        return jsonify(
            {
                "status": "stored",
                "primary_id": primary_id,
                "forward": "rejected",
                "message": str(error),
            }
        ), 422

    try:
        OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
        queued_report = OUTBOX_DIR / f"{builder_report['uuid']}.json"
        atomic_write_json(queued_report, builder_report)
    except OSError as error:
        logger.error("Unable to queue report %s for Builder forwarding: %s", primary_id, error)
        return jsonify(
            {
                "status": "stored",
                "primary_id": primary_id,
                "forward": "queue_failed",
                "message": "Report was archived, but Builder forwarding could not be queued.",
            }
        ), 500

    forwarded = deliver_pending(queued_report)
    return jsonify(
        {
            "status": "ok",
            "primary_id": primary_id,
            "next": "openshift_installer",
            "forward": "sent" if forwarded else "queued",
        }
    ), 200


start_retry_worker()
