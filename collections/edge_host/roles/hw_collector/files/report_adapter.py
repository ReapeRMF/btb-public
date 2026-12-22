import re
import uuid


UNUSABLE_IDENTIFIERS = {
    "unknown",
    "none",
    "n/a",
    "not applicable",
    "not specified",
    "default string",
    "system serial number",
    "to be filled by o.e.m.",
}


def is_usable_identifier(value):
    if not isinstance(value, str):
        return False
    identifier = value.strip()
    if not identifier or identifier.casefold() in UNUSABLE_IDENTIFIERS:
        return False
    try:
        parsed = uuid.UUID(identifier)
    except ValueError:
        return True
    return parsed.int not in {0, (1 << 128) - 1}


def _first_string(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _serial_number(*values):
    for value in values:
        serial = _first_string(value)
        if serial and serial.casefold() not in UNUSABLE_IDENTIFIERS:
            return serial
    return ""


def _identifier_serial(value):
    identifier = _first_string(value)
    if not is_usable_identifier(identifier):
        return ""
    try:
        uuid.UUID(identifier)
        return ""
    except ValueError:
        pass
    if re.fullmatch(r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}", identifier):
        return ""
    return identifier


def _integer(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _lscpu_value(cpu, label):
    if not isinstance(cpu, dict):
        return ""
    entries = cpu.get("lscpu")
    if not isinstance(entries, list):
        return ""
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        field = str(entry.get("field", "")).rstrip(":").strip().lower()
        if field == label.lower():
            return str(entry.get("data", "")).strip()
    return ""


def _node_uuid(system, serial_number, primary_id, *fallback_ids):
    reported_uuid = _first_string(system.get("uuid"))
    try:
        parsed_uuid = uuid.UUID(reported_uuid)
    except (ValueError, AttributeError):
        parsed_uuid = None
    if parsed_uuid and parsed_uuid.int not in {0, (1 << 128) - 1}:
        return str(parsed_uuid)
    identity = next(
        (
            value.strip()
            for value in (serial_number, primary_id, *fallback_ids)
            if is_usable_identifier(value)
        ),
        "",
    )
    if not identity:
        raise ValueError("Report must include a usable system UUID, serial number, or primary_id.")
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"urn:hw-discovery:{identity}"))


def _disks(raw_disks):
    if not isinstance(raw_disks, list):
        return []
    result = []
    for disk in raw_disks:
        if not isinstance(disk, dict):
            continue
        name = _first_string(disk.get("path"), disk.get("name"))
        disk_type = str(disk.get("type", "")).lower()
        if disk_type and disk_type not in {"disk", "raid0", "raid1", "raid10", "raid5", "raid6", "lvm"}:
            continue
        if not name:
            continue
        if not name.startswith("/"):
            name = f"/dev/{name}"
        model = _first_string(disk.get("model"), disk.get("vendor"), "Unknown disk")
        if name.startswith("/dev/nvme") and "nvme" not in model.lower():
            model = f"NVMe {model}"
        result.append(
            {
                "name": name,
                "serial": _first_string(disk.get("serial"), disk.get("wwn"), name),
                "model": model,
                "size": _integer(disk.get("size") or disk.get("size_bytes")),
                "wwn": _first_string(disk.get("wwn")),
                "rotational": disk.get("rota"),
            }
        )
    return result


def _interfaces(raw_interfaces):
    if not isinstance(raw_interfaces, list):
        return []
    result = []
    for interface in raw_interfaces:
        if not isinstance(interface, dict):
            continue
        name = _first_string(interface.get("ifname"), interface.get("name"))
        if not name:
            continue
        result.append(
            {
                "name": name,
                "mac_address": _first_string(
                    interface.get("address"), interface.get("mac_address"), interface.get("mac")
                ),
                "state": _first_string(
                    interface.get("operstate"), interface.get("state"), interface.get("link_status")
                ),
                "link_status": _first_string(
                    interface.get("operstate"), interface.get("link_status"), interface.get("state")
                ),
            }
        )
    return result


def to_builder_inspection(payload):
    if not isinstance(payload, dict):
        raise ValueError("Hardware report must be a JSON object.")
    system = payload.get("system")
    system = system if isinstance(system, dict) else {}
    primary_id = _first_string(payload.get("primary_id"), payload.get("serial_number"))
    serial_number = _serial_number(
        payload.get("serial_number"),
        system.get("serial"),
        system.get("serial_number"),
    ) or _identifier_serial(primary_id)
    if not primary_id:
        raise ValueError("Hardware report is missing primary_id.")
    node_uuid = _node_uuid(
        system,
        serial_number,
        primary_id,
        _first_string(payload.get("mac"), payload.get("management_mac")),
    )

    raw_cpu = payload.get("cpu")
    cpu = raw_cpu if isinstance(raw_cpu, dict) else {}
    cpu_count = _integer(payload.get("cpu_count") or _lscpu_value(cpu, "CPU(s)"))
    cpu_model = _first_string(
        payload.get("cpu_model"),
        _lscpu_value(cpu, "Model name"),
        _lscpu_value(cpu, "Model"),
        "Unknown CPU",
    )
    memory_mb = _integer(payload.get("ram_total_mb") or payload.get("memory_mb"))

    inventory = {
        "system_vendor": {
            "manufacturer": _first_string(payload.get("manufacturer"), system.get("manufacturer")),
            "product_name": _first_string(system.get("product"), system.get("product_name")),
            "serial_number": serial_number,
        },
        "system": {
            "serial_number": serial_number,
            "uuid": _first_string(system.get("uuid")),
        },
        "cpu": {"count": cpu_count, "model_name": cpu_model},
        "memory": {"physical_mb": memory_mb},
        "disks": _disks(payload.get("disks")),
        "interfaces": _interfaces(payload.get("nics") or payload.get("interfaces")),
        "bios": payload.get("bios", {}),
        "raid": payload.get("raid", []),
        "lldp": payload.get("lldp", []),
        "root_device_hints": payload.get("root_device_hints", {}),
        "disk_by_id": payload.get("disk_by_id", {}),
        "os_architecture": _first_string(payload.get("os_architecture")),
        "boot_sequence": _first_string(payload.get("boot_sequence")),
        "active_boot_target": _first_string(payload.get("active_boot_target")),
        "cpu_microcode": _first_string(payload.get("cpu_microcode")),
        "wipe_mode": _first_string(payload.get("wipe_mode")),
        "chain_mode": _first_string(payload.get("chain_mode")),
        "current_ip": _first_string(payload.get("current_ip")),
        "mac": _first_string(payload.get("mac")),
        "timestamp": _first_string(payload.get("timestamp")),
    }
    return {
        "uuid": node_uuid,
        "serial_number": serial_number,
        "bmc_address": _first_string(payload.get("management_ip")),
        "inventory": inventory,
    }
