"""Compare HPE iLO state with the PXE settings this role wants.

The filters do not open the network. Tasks read Redfish, then call
ilo_pxe_prep_plan. Apply saves ilo_pxe_prep_snapshot before it writes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ansible.errors import AnsibleFilterError

_GENERATION = re.compile(r"\bGen(10|11)\b", re.IGNORECASE)
_ILO_FAMILY = re.compile(r"\biLO\s*([56])\b", re.IGNORECASE)
_NIC_BOOT_ATTRIBUTE = re.compile(
    r"^(NicBoot\d+|Slot\d+NicBoot\d+|FlexLom\d+NicBoot\d+)$"
)
_EXPECTED_ILO = {"Gen10": "5", "Gen11": "6"}
_BIOS_MODE = {"uefi": "Uefi", "legacy": "LegacyBios"}
_OVERRIDE_MODE = {"uefi": "UEFI", "legacy": "Legacy"}
_INACTIVE_OVERRIDE_TARGETS = {"None", "Disabled", ""}


def _text(value):
    if value is None:
        return ""
    return str(value).strip()


def _integer(value, label):
    if isinstance(value, bool) or value is None or _text(value) == "":
        raise AnsibleFilterError(f"{label} must be an integer.")
    try:
        return int(str(value))
    except (TypeError, ValueError) as exc:
        raise AnsibleFilterError(f"{label} must be an integer.") from exc


def _as_bool(value, label):
    if isinstance(value, bool):
        return value
    text = _text(value).lower()
    if text in {"true", "enabled", "yes", "1"}:
        return True
    if text in {"false", "disabled", "no", "0"}:
        return False
    raise AnsibleFilterError(f"{label} {value!r} is not true or false.")


def identify_generation(model, manager_model, firmware_version):
    """Return (generation, ilo_family) or raise a message an operator can act on."""
    model_text = _text(model)
    manager_text = _text(manager_model)
    firmware_text = _text(firmware_version)
    match = _GENERATION.search(model_text)
    if not match:
        raise AnsibleFilterError(
            f"Could not determine the ProLiant generation from model {model_text!r}. "
            "Expected the model to contain Gen10 or Gen11."
        )
    generation = f"Gen{match.group(1)}"
    found = []
    manager_match = _ILO_FAMILY.search(manager_text)
    firmware_match = _ILO_FAMILY.search(firmware_text)
    if manager_match:
        found.append(manager_match.group(1))
    if firmware_match:
        found.append(firmware_match.group(1))
    if not found:
        raise AnsibleFilterError(
            "Could not tell iLO 5 from iLO 6. "
            f"Manager model is {manager_text!r} and firmware is {firmware_text!r}."
        )
    if len(set(found)) != 1:
        raise AnsibleFilterError(
            "Manager model and firmware disagree on the iLO family. "
            f"Manager model is {manager_text!r} and firmware is {firmware_text!r}."
        )
    family_number = found[0]
    expected = _EXPECTED_ILO[generation]
    ilo_family = f"iLO {family_number}"
    if family_number != expected:
        raise AnsibleFilterError(
            f"Model {model_text!r} is {generation}, which uses iLO {expected}, "
            f"but the manager reports {ilo_family} (firmware {firmware_text!r})."
        )
    return generation, ilo_family


def _boot_mode(generation, requested, defaults):
    mode = _text(requested).lower()
    if not mode:
        try:
            mode = _text(defaults[generation]["boot_mode"]).lower()
        except (TypeError, KeyError, AttributeError) as exc:
            raise AnsibleFilterError(
                f"ilo_pxe_prep_generation_defaults has no boot_mode for {generation}."
            ) from exc
    if mode not in {"uefi", "legacy"}:
        raise AnsibleFilterError(
            "ilo_pxe_prep_boot_mode must be uefi, legacy, or empty. "
            f"Empty uses the generation default. Got {mode!r}."
        )
    if mode == "legacy" and generation == "Gen11":
        raise AnsibleFilterError(
            "Gen11 has no legacy BIOS. "
            "ilo_pxe_prep_boot_mode=legacy is refused on Gen11. "
            "Use uefi, or leave ilo_pxe_prep_boot_mode empty."
        )
    return mode


def _nic(nic, boot_mode, attribute_override):
    if not isinstance(nic, dict):
        raise AnsibleFilterError(
            "ilo_pxe_prep_nic must be a dict with location, instance, and port."
        )
    location = _text(nic.get("location")).lower()
    if location not in {"lom", "flexlom", "slot"}:
        raise AnsibleFilterError(
            "ilo_pxe_prep_nic.location must be lom, flexlom, or slot. "
            f"Got {location!r}."
        )
    instance = _integer(nic.get("instance"), "ilo_pxe_prep_nic.instance")
    port = _integer(nic.get("port"), "ilo_pxe_prep_nic.port")
    if instance < 1 or instance > 8 or port < 1:
        raise AnsibleFilterError(
            "ilo_pxe_prep_nic instance and port must be at least 1, "
            f"and instance must be 8 or less. Got instance {instance} port {port}."
        )
    if location == "lom" and port > 12:
        raise AnsibleFilterError(
            f"Embedded LOM port {port} is outside NicBoot1 through NicBoot12."
        )
    if location != "lom" and port > 8:
        raise AnsibleFilterError(
            f"{location} port {port} is outside the HPE port range 1 through 8."
        )
    if location == "lom":
        base = f"NIC.LOM.{instance}.{port}"
        attribute = f"NicBoot{port}" if instance == 1 else ""
        preboot = f"EmbNicPort{port}" if instance == 1 and port <= 8 else ""
    elif location == "flexlom":
        base = f"NIC.FlexLOM.{instance}.{port}"
        attribute = ""
        preboot = f"FlexLom{instance}Port{port}" if port <= 8 else ""
    else:
        base = f"NIC.Slot.{instance}.{port}"
        attribute = f"Slot{instance}NicBoot{port}"
        preboot = f"Slot{instance}NicPort{port}" if port <= 8 else ""
    override = _text(attribute_override)
    if override:
        attribute = override
    structured = base if boot_mode == "legacy" else f"{base}.IPv4"
    return {
        "attribute": attribute,
        "preboot": preboot,
        "structured": structured,
    }


def _source_names(sources):
    names = []
    for item in sources or []:
        if isinstance(item, dict):
            name = item.get("StructuredBootString")
        else:
            name = item
        if _text(name):
            names.append(_text(name))
    return names


def _matching_boot_ref(entries, target):
    for item in entries or []:
        if not isinstance(item, dict):
            continue
        display = _text(item.get("DisplayName"))
        alias = _text(item.get("Alias"))
        if display == target or alias == target:
            return _text(item.get("BootOptionReference"))
    return ""


def _boot_refs(entries):
    return [
        _text(item.get("BootOptionReference"))
        for item in entries or []
        if isinstance(item, dict) and _text(item.get("BootOptionReference"))
    ]


def _move_front(items, target):
    ordered = [_text(item) for item in items]
    if target in ordered:
        return [target] + [item for item in ordered if item != target]
    return [target] + ordered


def _override_active(enabled, target):
    enabled_text = _text(enabled) or "Disabled"
    target_text = _text(target) or "None"
    if enabled_text in {"Once", "Continuous"}:
        return True
    return target_text not in _INACTIVE_OVERRIDE_TARGETS


def _require_attribute(bios, name):
    if name not in bios:
        present = sorted(key for key in bios if _NIC_BOOT_ATTRIBUTE.match(str(key)))
        listed = ", ".join(present) if present else "(none)"
        raise AnsibleFilterError(
            f"BIOS attribute {name} is not on this iLO, so network boot cannot be enabled. "
            f"NIC boot attributes present: {listed}. "
            "Point ilo_pxe_prep_nic at a port that has an attribute, or set "
            "ilo_pxe_prep_nic_boot_attribute to the name from the BIOS attributes."
        )


def _bios_changes(bios, desired):
    changes = {}
    for name, value in desired.items():
        if name not in bios:
            raise AnsibleFilterError(
                f"BIOS attribute {name} is not on this iLO, so it cannot be restored."
            )
        if bios.get(name) != value:
            changes[name] = value
    return changes


def _empty_plan(generation, ilo_family, boot_mode, structured):
    return {
        "bios_attributes": {},
        "set_secure_boot": False,
        "secure_boot_enable": False,
        "set_persistent_boot_order": False,
        "persistent_boot_config_order": [],
        "set_standard_boot_order": False,
        "standard_boot_order": [],
        "set_one_time_boot": False,
        "clear_one_time_boot": False,
        "boot_override_mode": _OVERRIDE_MODE[boot_mode],
        "reboot": False,
        "changes": [],
        "generation": generation,
        "ilo_family": ilo_family,
        "resolved_boot_mode": boot_mode,
        "structured_boot_string": structured,
    }


def _apply_plan(current, boot_mode, nic_choice, bios):
    sources = _source_names(current.get("boot_sources"))
    target = nic_choice["structured"]
    if target not in sources:
        listed = ", ".join(sources) if sources else "(none)"
        raise AnsibleFilterError(
            f"NIC boot source {target} is not in this iLO BootSources list. "
            f"Available structured boot strings: {listed}. "
            "Set ilo_pxe_prep_nic location, instance, and port to one of those strings."
        )
    if "PrebootNetworkEnvPolicy" not in bios:
        raise AnsibleFilterError(
            "This iLO BIOS has no PrebootNetworkEnvPolicy attribute, "
            "so the PXE policy cannot be set to IPv4."
        )
    desired = {"PrebootNetworkEnvPolicy": "IPv4"}
    if "BootMode" in bios:
        desired["BootMode"] = _BIOS_MODE[boot_mode]
    elif boot_mode == "legacy":
        raise AnsibleFilterError(
            "BootMode is not a BIOS attribute on this iLO, so legacy BIOS cannot be selected."
        )
    if nic_choice["attribute"]:
        _require_attribute(bios, nic_choice["attribute"])
        desired[nic_choice["attribute"]] = "NetworkBoot"
    if nic_choice["preboot"] and "PreBootNetwork" in bios:
        desired["PreBootNetwork"] = nic_choice["preboot"]
    plan_bios = _bios_changes(bios, desired)
    secure = _as_bool(current.get("secure_boot_enable"), "SecureBootEnable")
    desired_secure = False
    order = list(current.get("persistent_boot_config_order") or [])
    if not order:
        raise AnsibleFilterError(
            "Redfish Bios/Boot did not include PersistentBootConfigOrder."
        )
    desired_order = _move_front(order, target)
    entries = current.get("standard_boot_entries") or []
    current_refs = _boot_refs(entries)
    matched = _matching_boot_ref(entries, target)
    desired_refs = _move_front(current_refs, matched) if matched else current_refs
    plan = _empty_plan(
        current["generation"], current["ilo_family"], boot_mode, target
    )
    plan["bios_attributes"] = plan_bios
    plan["set_secure_boot"] = secure is not desired_secure
    plan["secure_boot_enable"] = desired_secure
    plan["set_persistent_boot_order"] = desired_order != order
    plan["persistent_boot_config_order"] = desired_order
    plan["set_standard_boot_order"] = bool(matched) and desired_refs != current_refs
    plan["standard_boot_order"] = desired_refs
    changes = [f"{name}={value}" for name, value in plan_bios.items()]
    if plan["set_secure_boot"]:
        changes.append("secure_boot=false")
    if plan["set_persistent_boot_order"]:
        changes.append(f"persistent_boot_order={target} first")
    if plan["set_standard_boot_order"]:
        changes.append(f"standard_boot_order={matched} first")
    reboot = _active_needs_reset(current, desired, desired_secure, desired_order)
    plan["reboot"] = reboot
    plan["set_one_time_boot"] = reboot
    plan["power_action"] = _power_action(current)
    if reboot:
        changes.extend(["one_time_pxe_boot", _power_change(current)])
    plan["changes"] = changes
    return plan


def _restore_plan(current, snapshot, boot_mode, structured):
    if not isinstance(snapshot, dict):
        raise AnsibleFilterError("The iLO snapshot is not a JSON object.")
    if snapshot.get("snapshot_version") != 1:
        raise AnsibleFilterError(
            f"iLO snapshot version {snapshot.get('snapshot_version')!r} is not supported. "
            "Expected snapshot_version 1."
        )
    bios = current.get("bios") or {}
    desired = {}
    boot_mode_value = snapshot.get("boot_mode")
    if boot_mode_value not in {None, ""}:
        if "BootMode" not in bios:
            raise AnsibleFilterError(
                "The snapshot has BootMode and this iLO BIOS does not, so it cannot be restored."
            )
        desired["BootMode"] = boot_mode_value
    nic_boot = snapshot.get("nic_boot")
    if not isinstance(nic_boot, dict):
        raise AnsibleFilterError("The iLO snapshot nic_boot object is missing.")
    desired.update(nic_boot)
    policy = snapshot.get("pxe_policy")
    if policy not in {None, ""}:
        desired["PrebootNetworkEnvPolicy"] = policy
    preboot = snapshot.get("preboot_network")
    if preboot not in {None, ""}:
        desired["PreBootNetwork"] = preboot
    plan_bios = _bios_changes(bios, desired)
    if "secure_boot_enable" not in snapshot:
        raise AnsibleFilterError("The iLO snapshot does not include secure_boot_enable.")
    desired_secure = _as_bool(snapshot.get("secure_boot_enable"), "snapshot secure_boot_enable")
    current_secure = _as_bool(current.get("secure_boot_enable"), "SecureBootEnable")
    saved_order = snapshot.get("persistent_boot_config_order")
    if not isinstance(saved_order, list) or not saved_order:
        raise AnsibleFilterError(
            "The iLO snapshot does not include persistent_boot_config_order."
        )
    current_order = list(current.get("persistent_boot_config_order") or [])
    saved_refs = snapshot.get("standard_boot_order")
    if saved_refs is None:
        saved_refs = []
    if not isinstance(saved_refs, list):
        raise AnsibleFilterError("The iLO snapshot standard_boot_order is not a list.")
    entries = current.get("standard_boot_entries") or []
    current_refs = _boot_refs(entries)
    saved_ref_text = [_text(item) for item in saved_refs]
    plan = _empty_plan(
        current["generation"], current["ilo_family"], boot_mode, structured
    )
    plan["bios_attributes"] = plan_bios
    plan["set_secure_boot"] = current_secure is not desired_secure
    plan["secure_boot_enable"] = desired_secure
    plan["set_persistent_boot_order"] = saved_order != current_order
    plan["persistent_boot_config_order"] = list(saved_order)
    plan["set_standard_boot_order"] = bool(saved_ref_text) and saved_ref_text != current_refs
    plan["standard_boot_order"] = saved_ref_text
    clear_override = _override_active(
        current.get("boot_override_enabled"), current.get("boot_override_target")
    )
    plan["clear_one_time_boot"] = clear_override
    changes = [f"{name}={value}" for name, value in plan_bios.items()]
    if plan["set_secure_boot"]:
        changes.append(f"secure_boot={'true' if desired_secure else 'false'}")
    if plan["set_persistent_boot_order"]:
        changes.append("persistent_boot_order=snapshot")
    if plan["set_standard_boot_order"]:
        changes.append("standard_boot_order=snapshot")
    if clear_override:
        changes.append("clear_one_time_boot")
    reboot = _active_needs_reset(current, desired, desired_secure, list(saved_order))
    plan["reboot"] = reboot
    plan["power_action"] = _power_action(current)
    if reboot:
        changes.append(_power_change(current))
    plan["changes"] = changes
    return plan


def _active_needs_reset(current, desired_bios, desired_secure, desired_order):
    """Reset only when the committed values differ. Pending-only drift is a write."""
    active_bios = current.get("active_bios")
    if not isinstance(active_bios, dict):
        active_bios = current.get("bios") or {}
    for name, value in desired_bios.items():
        if active_bios.get(name) != value:
            return True
    if "active_secure_boot_enable" in current:
        active_secure = _as_bool(current.get("active_secure_boot_enable"), "SecureBootEnable")
    else:
        active_secure = _as_bool(current.get("secure_boot_enable"), "SecureBootEnable")
    if active_secure is not desired_secure:
        return True
    if current.get("active_persistent_boot_config_order") is not None:
        active_order = list(current.get("active_persistent_boot_config_order") or [])
    else:
        active_order = list(current.get("persistent_boot_config_order") or [])
    return active_order != list(desired_order)


def _power_action(current):
    if (_text(current.get("power_state")) or "On") == "Off":
        return "PowerOn"
    return "PowerReboot"


def _power_change(current):
    if _power_action(current) == "PowerOn":
        return "power_on"
    return "reboot"


def ilo_pxe_prep_general_version(_ignored=""):
    """Return the installed community.general version, or fail with a clear path."""
    try:
        import ansible_collections.community.general as general
    except ImportError as exc:
        raise AnsibleFilterError(
            "ilo_pxe_prep needs community.general 7.5.0 or newer. "
            "community.general is not installed. "
            "The repo pin is 8.3.0 in collections/edge_host/requirements.yml."
        ) from exc
    root = Path(general.__file__).resolve().parent
    manifest = root / "MANIFEST.json"
    if manifest.is_file():
        info = json.loads(manifest.read_text(encoding="utf-8"))
        version = str(info.get("collection_info", {}).get("version", "")).strip()
        if version:
            return version
    galaxy = root / "galaxy.yml"
    if galaxy.is_file():
        for line in galaxy.read_text(encoding="utf-8").splitlines():
            if line.startswith("version:"):
                return line.split(":", 1)[1].strip().strip("\"'")
    raise AnsibleFilterError(
        "ilo_pxe_prep needs community.general 7.5.0 or newer. "
        f"The version file under {root} could not be read. "
        "The repo pin is 8.3.0 in collections/edge_host/requirements.yml."
    )


def ilo_pxe_prep_plan(
    current,
    action,
    boot_mode,
    generation_defaults,
    nic,
    nic_boot_attribute="",
    snapshot=None,
):
    """Return the pending iLO edits. Raise before any write when the request is invalid."""
    if not isinstance(current, dict):
        raise AnsibleFilterError("iLO state was not a dict.")
    action_text = _text(action).lower()
    if action_text not in {"apply", "restore"}:
        raise AnsibleFilterError(
            "ilo_pxe_prep_action must be apply or restore. "
            f"Got {action_text!r}."
        )
    generation, ilo_family = identify_generation(
        current.get("model"),
        current.get("manager_model"),
        current.get("firmware_version"),
    )
    current = dict(current)
    current["generation"] = generation
    current["ilo_family"] = ilo_family
    bios = current.get("bios") or {}
    if not isinstance(bios, dict):
        raise AnsibleFilterError("iLO BIOS attributes were not a dict.")
    if action_text == "restore":
        # The snapshot decides the boot mode. A legacy override on the command
        # line must not block putting a Gen11 node back.
        saved_mode = ""
        if isinstance(snapshot, dict):
            saved_mode = _text(snapshot.get("boot_mode"))
        if saved_mode == "LegacyBios":
            resolved = "legacy"
        else:
            resolved = "uefi"
        if resolved == "legacy" and generation == "Gen11":
            raise AnsibleFilterError(
                "The snapshot says LegacyBios, and Gen11 has no legacy BIOS. "
                "Refusing to restore that boot mode."
            )
        return _restore_plan(current, snapshot, resolved, "")
    resolved = _boot_mode(generation, boot_mode, generation_defaults or {})
    nic_choice = _nic(nic, resolved, nic_boot_attribute)
    return _apply_plan(current, resolved, nic_choice, bios)


def ilo_pxe_prep_snapshot(current, ilo_host, inventory_hostname, captured_at):
    """JSON document of the original boot settings. Credentials are not accepted here."""
    if not isinstance(current, dict):
        raise AnsibleFilterError("iLO state was not a dict.")
    generation, ilo_family = identify_generation(
        current.get("model"),
        current.get("manager_model"),
        current.get("firmware_version"),
    )
    bios = current.get("bios") or {}
    if not isinstance(bios, dict):
        raise AnsibleFilterError("iLO BIOS attributes were not a dict.")
    nic_boot = {
        str(key): value
        for key, value in bios.items()
        if _NIC_BOOT_ATTRIBUTE.match(str(key))
    }
    entries = current.get("standard_boot_entries") or []
    refs = _boot_refs(entries)
    order = list(current.get("persistent_boot_config_order") or [])
    if not order:
        raise AnsibleFilterError(
            "Refusing to snapshot this iLO because PersistentBootConfigOrder is empty."
        )
    return {
        "snapshot_version": 1,
        "inventory_hostname": _text(inventory_hostname),
        "ilo_host": _text(ilo_host),
        "captured_at": _text(captured_at),
        "model": _text(current.get("model")),
        "serial": _text(current.get("serial")),
        "generation": generation,
        "ilo_family": ilo_family,
        "firmware_version": _text(current.get("firmware_version")),
        "manager_model": _text(current.get("manager_model")),
        "boot_mode": bios.get("BootMode"),
        "secure_boot_enable": _as_bool(current.get("secure_boot_enable"), "SecureBootEnable"),
        "preboot_network": bios.get("PreBootNetwork"),
        "pxe_policy": bios.get("PrebootNetworkEnvPolicy"),
        "nic_boot": nic_boot,
        "persistent_boot_config_order": order,
        "boot_sources": _source_names(current.get("boot_sources")),
        "standard_boot_order": refs,
        "boot_override": {
            "enabled": _text(current.get("boot_override_enabled")) or "Disabled",
            "target": _text(current.get("boot_override_target")) or "None",
            "mode": _text(current.get("boot_override_mode")) or "UEFI",
        },
    }


class FilterModule:
    def filters(self):
        return {
            "ilo_pxe_prep_plan": ilo_pxe_prep_plan,
            "ilo_pxe_prep_snapshot": ilo_pxe_prep_snapshot,
            "ilo_pxe_prep_general_version": ilo_pxe_prep_general_version,
        }
