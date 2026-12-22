"""Turn UI host vars into BIND and DHCP role variables.

The MAC is the operator-selected NIC inside the IPA inventory the UI wrote.
ipv4_ip is a full address and wins. ipv4LastOctet replaces the last
octet of the machine network address. ipa_inventory.current_ip is used
when neither is set.
"""

_NETMASKS = {
    8: "255.0.0.0",
    16: "255.255.0.0",
    24: "255.255.255.0",
}


def _text(value):
    if not isinstance(value, str):
        return ""
    return value.strip()


def _last_octet(value):
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        text = str(value)
    else:
        text = _text(value)
    if not text.isdigit():
        return ""
    number = int(text)
    if number > 255:
        return ""
    return str(number)


def _octet_requested(value):
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    return True


def _address_from_last_octet(octet, network):
    parts = network.split(".")
    if len(parts) != 4:
        return ""
    return ".".join(parts[:-1] + [octet])


def _ipv4(value):
    text = _text(value).split("/", 1)[0].strip()
    parts = text.split(".")
    if len(parts) != 4:
        return ""
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return ""
    if any(number < 0 or number > 255 for number in numbers):
        return ""
    return ".".join(str(number) for number in numbers)


def _interfaces(source):
    if not isinstance(source, dict):
        return []
    raw = source.get("interfaces")
    if not isinstance(raw, list):
        raw = source.get("nics")
    if not isinstance(raw, list):
        inventory = source.get("inventory")
        if isinstance(inventory, dict):
            raw = inventory.get("interfaces") or inventory.get("nics")
    if not isinstance(raw, list):
        return []
    interfaces = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name") or item.get("ifname") or item.get("Name"))
        mac = _text(item.get("mac_address") or item.get("mac") or item.get("address") or item.get("MACAddress"))
        if name and mac:
            interfaces.append({"name": name, "mac": mac.lower()})
    return interfaces


def _selected_nic_names(preferences):
    preferences = preferences if isinstance(preferences, dict) else {}
    if preferences.get("netType") == "bond":
        names = preferences.get("bondNics") or []
        return [name for name in names if _text(name)]
    name = _text(preferences.get("singleNic"))
    return [name] if name else []


def _vlan(preferences):
    preferences = preferences if isinstance(preferences, dict) else {}
    if preferences.get("netType") == "bond":
        if preferences.get("bondVlanEnabled"):
            return _text(str(preferences.get("bondVlanId") or ""))
        return ""
    if preferences.get("singleVlanEnabled"):
        return _text(str(preferences.get("singleVlanId") or ""))
    return ""


def _mac_for(interfaces, nic_names):
    by_name = {item["name"]: item["mac"] for item in interfaces}
    for name in nic_names:
        if name in by_name:
            return by_name[name]
    return ""


def _parse_cidr(cidr):
    text = _text(cidr)
    if "/" not in text:
        raise ValueError("machineNetworkCidr must look like 192.0.2.0/24.")
    address, prefix_text = text.split("/", 1)
    address = _ipv4(address)
    try:
        prefix = int(prefix_text)
    except ValueError as error:
        raise ValueError("machineNetworkCidr must look like 192.0.2.0/24.") from error
    if not address or prefix not in _NETMASKS:
        raise ValueError("machineNetworkCidr must be an IPv4 /8, /16, or /24.")
    return address, _NETMASKS[prefix], prefix


def _in_network(address, network, prefix):
    address_parts = [int(part) for part in address.split(".")]
    network_parts = [int(part) for part in network.split(".")]
    octets = prefix // 8
    return address_parts[:octets] == network_parts[:octets]


def _reverse_name(address, prefix):
    parts = address.split(".")
    if prefix == 24:
        return parts[3], ".".join(reversed(parts[:3])) + ".in-addr.arpa"
    if prefix == 16:
        return ".".join(reversed(parts[2:])), ".".join(reversed(parts[:2])) + ".in-addr.arpa"
    return ".".join(reversed(parts[1:])), parts[0] + ".in-addr.arpa"


def _fqdn(name, domain):
    if name == domain or name.endswith("." + domain):
        return name
    return f"{name}.{domain}"


def network_records(plan):
    plan = plan if isinstance(plan, dict) else {}
    blueprint = plan.get("blueprint") if isinstance(plan.get("blueprint"), dict) else {}
    domain = _text(blueprint.get("baseDomain")).rstrip(".")
    dns_servers = blueprint.get("dnsServers") if isinstance(blueprint.get("dnsServers"), list) else []
    ntp_servers = blueprint.get("ntpServers") if isinstance(blueprint.get("ntpServers"), list) else []
    genesis_ip = _ipv4(blueprint.get("genesisIp"))
    dns1 = _ipv4(dns_servers[0] if dns_servers else "") or genesis_ip
    gateway = _ipv4(plan.get("gateway"))
    range_start = _ipv4(plan.get("range_start"))
    range_end = _ipv4(plan.get("range_end"))

    error = ""
    if not domain:
        error = "The UI blueprint has no baseDomain."
    try:
        network, netmask, prefix = _parse_cidr(blueprint.get("machineNetworkCidr"))
    except ValueError as exc:
        network, netmask, prefix = "", "", 0
        error = error or str(exc)
    if not error and not dns1:
        error = "The UI blueprint has no DNS server address."
    if not error and not (gateway and range_start and range_end):
        error = (
            "DHCP needs a gateway and a pool. Set networkGateway in "
            "group_vars/ocp.yml or pass isc_dhcpd_network_gateway, and pass "
            "isc_dhcpd_start_ip and isc_dhcpd_end_ip. "
            "group_vars/ocp.yml does not include a DHCP pool."
        )

    applied = []
    skipped = []
    vlans = set()
    for host in plan.get("hosts") or []:
        if not isinstance(host, dict):
            continue
        name = _text(host.get("name"))
        variables = host.get("variables") if isinstance(host.get("variables"), dict) else {}
        if variables.get("node_status") == "awaiting_ipa":
            skipped.append({"name": name, "reason": "waiting for an IPA report"})
            continue
        preferences = variables.get("node_preferences") if isinstance(variables.get("node_preferences"), dict) else {}
        nic_names = _selected_nic_names(preferences)
        if not nic_names:
            skipped.append({"name": name, "reason": "no NIC selected in the UI"})
            continue
        inventory = variables.get("ipa_inventory")
        if not isinstance(inventory, dict):
            skipped.append({"name": name, "reason": "no IPA inventory from the UI"})
            continue
        mac = _mac_for(_interfaces(inventory), nic_names)
        if not mac:
            skipped.append(
                {"name": name, "reason": "selected NIC was not in the IPA inventory the UI wrote"}
            )
            continue
        explicit_ip = _ipv4(variables.get("ipv4_ip"))
        raw_octet = variables.get("ipv4LastOctet")
        octet = _last_octet(raw_octet)
        if not explicit_ip and _octet_requested(raw_octet) and not octet:
            skipped.append({"name": name, "reason": "ipv4LastOctet must be 0 through 255"})
            continue
        composed = _address_from_last_octet(octet, network) if octet and network else ""
        ip_address = explicit_ip or composed or _ipv4(inventory.get("current_ip"))
        if not ip_address:
            skipped.append({"name": name, "reason": "no IP in the UI host vars"})
            continue
        fqdn = _fqdn(name, domain) if domain else name
        applied.append({"name": name, "fqdn": fqdn, "mac": mac, "ipv4_ip": ip_address})
        vlan = _vlan(preferences)
        if vlan:
            vlans.add(vlan)

    if not error and len(vlans) > 1:
        error = "The UI hosts do not share one VLAN: " + ", ".join(sorted(vlans))
        applied = []
    if not error and not applied:
        detail = ", ".join(
            f"{item['name']} ({item['reason']})" for item in skipped
        ) or "the UI inventory has no hosts"
        error = "No host has a selected NIC and an IP. " + detail

    nameserver = f"ns1.{domain}." if domain else "ns1."
    records_a = [{"name": "ns1", "value": dns1}] if dns1 and domain else []
    records_cname = []
    records_ptr = []
    for host in applied:
        short_name = host["name"] if not domain or host["name"].endswith("." + domain) or host["name"] == domain else host["name"]
        if domain and (short_name == domain or short_name.endswith("." + domain)):
            relative = "@" if short_name == domain else short_name[: -(len(domain) + 1)]
        else:
            relative = short_name
        records_a.append({"name": relative, "value": host["ipv4_ip"]})
        if network and _in_network(host["ipv4_ip"], network, prefix):
            ptr_name, _zone_name = _reverse_name(host["ipv4_ip"], prefix)
            records_ptr.append({"name": ptr_name, "value": host["fqdn"] + "."})
    genesis_name = _text(blueprint.get("genesisHostname")).rstrip(".")
    if domain and genesis_name and genesis_ip:
        if genesis_name == domain or genesis_name.endswith("." + domain):
            genesis_relative = "@" if genesis_name == domain else genesis_name[: -(len(domain) + 1)]
            genesis_fqdn = genesis_name
        else:
            genesis_relative = genesis_name
            genesis_fqdn = f"{genesis_name}.{domain}"
        if not any(record["name"] == genesis_relative for record in records_a):
            records_a.append({"name": genesis_relative, "value": genesis_ip})
            if network and _in_network(genesis_ip, network, prefix):
                ptr_name, _zone_name = _reverse_name(genesis_ip, prefix)
                if not any(record["name"] == ptr_name for record in records_ptr):
                    records_ptr.append({"name": ptr_name, "value": genesis_fqdn + "."})
        # edge is the name on the Quay certificate. It follows the genesis
        # address. The hostname string itself stays the genesis DNS name.
        if (
            genesis_relative != "edge"
            and not any(record["name"] == "edge" for record in records_a)
            and not any(record["name"] == "edge" for record in records_cname)
        ):
            records_cname.append({"name": "edge", "value": genesis_fqdn + "."})
    if dns1 and network and _in_network(dns1, network, prefix):
        ptr_name, _zone_name = _reverse_name(dns1, prefix)
        if not any(record["name"] == ptr_name for record in records_ptr):
            records_ptr.append({"name": ptr_name, "value": nameserver})

    reverse_zone = ""
    if network:
        _ptr_name, reverse_zone = _reverse_name(network, prefix)
    if error or not domain:
        domain = ""
        nameserver = ""
        reverse_zone = ""
        records_a = []
        records_cname = []
        records_ptr = []

    ntp = _text(ntp_servers[0] if ntp_servers else "") or dns1
    next_server = _ipv4(plan.get("next_server")) or dns1
    return {
        "error": error,
        "skipped": skipped,
        "applied": [{"fqdn": host["fqdn"], "mac": host["mac"], "ipv4_ip": host["ipv4_ip"]} for host in applied],
        "dns_server_ip": dns1,
        "dns_allow_query": ["localhost", f"{network}/{prefix}"] if network else ["localhost"],
        "dns_domain": domain,
        "dns_nameserver": nameserver,
        "dns_reverse_zone": reverse_zone,
        "dns_forward_records": records_a,
        "dns_cname_records": records_cname,
        "dns_ptr_records": records_ptr,
        "isc_dhcpd_subnet": network,
        "isc_dhcpd_netmask": netmask,
        "isc_dhcpd_start_ip": range_start,
        "isc_dhcpd_end_ip": range_end,
        "isc_dhcpd_network_gateway": gateway,
        "isc_dhcpd_domain_name": domain,
        "isc_dhcpd_dns1": dns1,
        "isc_dhcpd_ntp": ntp,
        "isc_dhcpd_pxe_next_server": next_server,
        "isc_dhcpd_hosts": [
            {"fqdn": host["fqdn"], "mac": host["mac"], "ipv4_ip": host["ipv4_ip"]}
            for host in applied
        ],
        "isc_dhcpd_vlan_id": next(iter(vlans)) if len(vlans) == 1 else "",
    }


class FilterModule:
    def filters(self):
        return {"network_records": network_records}
