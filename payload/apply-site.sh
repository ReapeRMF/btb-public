#!/bin/bash
# Copy site.env into the baked group_vars so this host is that site.
# When the generic configurator fallback is on disk, patch that tree too.
# A recorded NIC replaces nic_port. HOSTNAME and DOMAIN replace the
# edge hostname and network.domain_name. DOMAIN is stored for later
# zone work.
# --print writes shell assignments and does not change any file.
# Messages go to stderr so --print stays safe to eval.
set -u

mode=apply
if [ "${1:-}" = "--print" ]; then
    mode=print
fi

say() { printf '%s\n' "$*" >&2; }

SCRIPT_DIR=$(dirname "$(readlink -f "$0" 2>/dev/null || printf '%s' "$0")")
if [ -n "${SITE_FILE:-}" ]; then
    site=$SITE_FILE
elif [ -f /etc/genesis/site.env ]; then
    site=/etc/genesis/site.env
elif [ -f "${SCRIPT_DIR}/site.env" ]; then
    site=${SCRIPT_DIR}/site.env
else
    site=""
fi

if [ -z "$site" ]; then
    say "No site.env. The baked group_vars were not set to this host."
    exit 1
fi

NET_ADDRESS=""
HOST_OCTET=""
GATEWAY_OCTET=""
DNS_OCTET=""
DNS2_OCTET=""
VLAN_ID=""
NETMASK=""
HOSTNAME=""
DOMAIN=""

while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    case "$line" in
        ''|\#*) continue ;;
    esac
    case "$line" in
        [A-Z0-9_]*=*) ;;
        *)
            say "site.env has an unrecognized line."
            exit 1
            ;;
    esac
    key=${line%%=*}
    val=${line#*=}
    case "$key" in
        NET_ADDRESS|HOST_OCTET|GATEWAY_OCTET|DNS_OCTET|DNS2_OCTET|VLAN_ID|NETMASK|HOSTNAME|DOMAIN)
            printf -v "$key" '%s' "$val"
            ;;
        *)
            say "site.env key ${key} is not used."
            exit 1
            ;;
    esac
done < "$site"

: "${DNS2_OCTET:=$GATEWAY_OCTET}"

octet_ok() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$((10#$1))" -le 255 ]
}

case "$NET_ADDRESS" in
    *.*.*.*) say "NET_ADDRESS must be three octets."; exit 1 ;;
    *.*.*) ;;
    *) say "NET_ADDRESS must be three octets."; exit 1 ;;
esac
a=${NET_ADDRESS%%.*}
c=${NET_ADDRESS##*.}
b=${NET_ADDRESS#*.}
b=${b%.*}
if ! octet_ok "$a" || ! octet_ok "$b" || ! octet_ok "$c"; then
    say "NET_ADDRESS is not usable."
    exit 1
fi
octet_ok "$HOST_OCTET" || { say "HOST_OCTET is not usable."; exit 1; }
octet_ok "$GATEWAY_OCTET" || { say "GATEWAY_OCTET is not usable."; exit 1; }
octet_ok "$DNS_OCTET" || { say "DNS_OCTET is not usable."; exit 1; }
octet_ok "$DNS2_OCTET" || { say "DNS2_OCTET is not usable."; exit 1; }
# An empty VLAN_ID means the address is untagged. A number is a VLAN id.
if [ -n "$VLAN_ID" ]; then
    case "$VLAN_ID" in
        *[!0-9]*) say "VLAN_ID is not usable."; exit 1 ;;
    esac
    [ "$((10#$VLAN_ID))" -le 4094 ] || { say "VLAN_ID is not usable."; exit 1; }
fi
IFS=. read -r n1 n2 n3 n4 extra <<EOF
${NETMASK}
EOF
if [ -n "${extra:-}" ] || [ -z "${n4:-}" ] || ! octet_ok "$n1" || ! octet_ok "$n2" || ! octet_ok "$n3" || ! octet_ok "$n4"; then
    say "NETMASK is not usable."
    exit 1
fi
case "$HOSTNAME" in
    ''|*[!A-Za-z0-9.-]*) say "HOSTNAME is not usable."; exit 1 ;;
esac
if [ -z "$DOMAIN" ]; then
    case "$HOSTNAME" in
        *.*) DOMAIN=${HOSTNAME#*.} ;;
        *) DOMAIN=example.internal ;;
    esac
fi
domain_ok() {
    local d="$1" label
    local -a labels
    [ -n "$d" ] || return 1
    [ "${#d}" -le 253 ] || return 1
    case "$d" in
        .*|*.|*..*|*[!A-Za-z0-9.-]*) return 1 ;;
    esac
    IFS=. read -r -a labels <<EOF
${d}
EOF
    for label in "${labels[@]}"; do
        case "$label" in
            ''|-*|*-|*[!A-Za-z0-9-]*) return 1 ;;
        esac
        [ "${#label}" -le 63 ] || return 1
    done
}
domain_ok "$DOMAIN" || { say "DOMAIN is not usable."; exit 1; }
case "$HOSTNAME" in
    *.*)
        HOST_SHORT=${HOSTNAME%%.*}
        [ "${HOSTNAME#*.}" = "$DOMAIN" ] || { say "HOSTNAME must use DOMAIN."; exit 1; }
        ;;
    *)
        HOST_SHORT=$HOSTNAME
        ;;
esac
case "$HOST_SHORT" in
    ''|-*|*-|*[!A-Za-z0-9-]*) say "HOSTNAME is not usable."; exit 1 ;;
esac
[ "${#HOST_SHORT}" -le 63 ] || { say "HOSTNAME is not usable."; exit 1; }
HOST_NIC=${HOST_NIC:-}
nic_file=${HOST_NIC_FILE:-/etc/genesis/host-nic}
if [ -z "$HOST_NIC" ] && [ -s "$nic_file" ]; then
    HOST_NIC=$(tr -d '[:space:]' < "$nic_file")
fi
case "$HOST_NIC" in
    '') ;;
    *[!A-Za-z0-9._:-]*) say "Host NIC is not usable."; exit 1 ;;
esac

HOST_IP="${NET_ADDRESS}.${HOST_OCTET}"
GATEWAY_IP="${NET_ADDRESS}.${GATEWAY_OCTET}"
DNS_IP="${NET_ADDRESS}.${DNS_OCTET}"
NET_REVERSE="${c}.${b}.${a}"

if [ "$mode" = "print" ]; then
    printf '%s\n' \
        "NET_ADDRESS=${NET_ADDRESS}" \
        "HOST_OCTET=${HOST_OCTET}" \
        "GATEWAY_OCTET=${GATEWAY_OCTET}" \
        "DNS_OCTET=${DNS_OCTET}" \
        "DNS2_OCTET=${DNS2_OCTET}" \
        "VLAN_ID=${VLAN_ID}" \
        "NETMASK=${NETMASK}" \
        "HOSTNAME=${HOSTNAME}" \
        "DOMAIN=${DOMAIN}" \
        "HOST_IP=${HOST_IP}" \
        "GATEWAY_IP=${GATEWAY_IP}" \
        "DNS_IP=${DNS_IP}" \
        "NET_REVERSE=${NET_REVERSE}"
    exit 0
fi

if [ -z "${GROUP_VARS:-}" ]; then
    say "GROUP_VARS is missing or not writable."
    exit 1
fi

ocp_root=${OCP_CONFIG_ROOT:-/var/ocp-config}
fallback_global=${GLOBAL_VARS:-${ocp_root}/infra/global_vars.yaml}
fallback_edge=${ocp_root}/infra/edge_vars.yaml
# Flat edge layout: GROUP_VARS is group_vars/all/site.yml and the baked
# edge vars file sits beside it. The Semaphore bundle still passes
# group_vars/all.yaml, which has no sibling edge file.
group_dir=$(dirname "$GROUP_VARS")
if [ "$(basename "$group_dir")" = "all" ] && [ -f "$group_dir/edge_vars.yaml" ]; then
    baked_edge="$group_dir/edge_vars.yaml"
else
    baked_edge="$group_dir/all/edge_vars.yaml"
fi

NET_ADDRESS="$NET_ADDRESS" NET_REVERSE="$NET_REVERSE" HOST_OCTET="$HOST_OCTET" \
GATEWAY_OCTET="$GATEWAY_OCTET" DNS_OCTET="$DNS_OCTET" DNS2_OCTET="$DNS2_OCTET" \
VLAN_ID="$VLAN_ID" NETMASK="$NETMASK" \
HOST_NIC="$HOST_NIC" HOST_SHORT="$HOST_SHORT" DOMAIN="$DOMAIN" \
GROUP_VARS="$GROUP_VARS" GLOBAL_VARS="$fallback_global" \
FALLBACK_EDGE="$fallback_edge" BAKED_EDGE="$baked_edge" \
EDGE_VARS="${EDGE_VARS:-}" \
python3 - << 'PY'
import os, re, sys

group = os.environ["GROUP_VARS"]
nic = os.environ.get("HOST_NIC", "")
addr = os.environ["NET_ADDRESS"]
reverse = os.environ["NET_REVERSE"]
host = str(int(os.environ["HOST_OCTET"]))
gw = str(int(os.environ["GATEWAY_OCTET"]))
dns = str(int(os.environ["DNS_OCTET"]))
dns2 = str(int(os.environ["DNS2_OCTET"]))
raw_vlan = os.environ["VLAN_ID"]
vlan = "" if raw_vlan == "" else str(int(raw_vlan))
mask = os.environ["NETMASK"]
short_name = os.environ["HOST_SHORT"]
domain = os.environ["DOMAIN"]
fqdn = "%s.%s" % (short_name, domain)

def q(value):
    return '"%s"' % value

def rewrite(prefix, key, value):
    return "%s%s: %s\n" % (prefix, key, value)

def load(path):
    if not os.path.isfile(path) or not os.access(path, os.W_OK):
        sys.exit("GROUP_VARS is missing or not writable: %s" % path)
    with open(path) as fh:
        return fh.read().splitlines(keepends=True)

def patch_hostname(path):
    if not path or not os.path.isfile(path):
        return
    if not os.access(path, os.W_OK):
        sys.exit("edge vars are not writable: %s" % path)
    with open(path) as fh:
        lines = fh.read().splitlines(keepends=True)
    replaced = False
    out = []
    for line in lines:
        if not replaced and line.startswith("hostname:"):
            line = "hostname: %s\n" % short_name
            replaced = True
        out.append(line)
    if not replaced:
        sys.exit("edge vars have no hostname: %s" % path)
    with open(path, "w") as fh:
        fh.writelines(out)

def patch_group(path):
    lines = load(path)
    has_network = any(re.match(r"^network:\s*$", line) for line in lines)
    if not has_network:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = lines[-1] + "\n"
        if not any(line.startswith("hostname:") for line in lines):
            lines.append("hostname: %s\n" % short_name)
        else:
            patched = []
            replaced = False
            for line in lines:
                if not replaced and line.startswith("hostname:"):
                    line = "hostname: %s\n" % short_name
                    replaced = True
                patched.append(line)
            lines = patched
        nic_value = nic if nic else "eth0"
        vlan_value = '""' if vlan == "" else vlan
        lines.extend([
            "network:\n",
            "  address: %s\n" % q(addr),
            "  address_reverse: %s\n" % q(reverse),
            "  subnet_mask: %s\n" % q(mask),
            "  domain_name: %s\n" % domain,
            "  dns1_ipv4_ip: %s\n" % q(dns),
            "  dns2_ipv4_ip: %s\n" % q(dns2),
            "  gateway_ipv4_ip: %s\n" % q(gw),
            "  hosts:\n",
            "    edge_mirror_registry:\n",
            "      hostname: %s\n" % fqdn,
            "      ipv4_ip: %s\n" % q(host),
            "      nic_port: %s\n" % nic_value,
            "      vlan_id: %s\n" % vlan_value,
        ])
        with open(path, "w") as fh:
            fh.writelines(lines)
        return

    stack = []
    saw = set()
    out = []
    key_re = re.compile(r"^(\s*)([A-Za-z0-9_]+):(.*)$")
    for line in lines:
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            out.append(line)
            continue
        match = key_re.match(line)
        if not match:
            out.append(line)
            continue
        indent = len(match.group(1))
        key = match.group(2)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path_keys = tuple(item[1] for item in stack) + (key,)
        stack.append((indent, key))
        prefix = match.group(1)
        updated = None
        if path_keys == ("hostname",):
            updated = rewrite(prefix, key, short_name)
            saw.add("hostname")
        elif path_keys == ("network", "address"):
            updated = rewrite(prefix, key, q(addr))
            saw.add("address")
        elif path_keys == ("network", "address_reverse"):
            updated = rewrite(prefix, key, q(reverse))
            saw.add("reverse")
        elif path_keys == ("network", "subnet_mask"):
            updated = rewrite(prefix, key, q(mask))
            saw.add("mask")
        elif path_keys == ("network", "domain_name"):
            updated = rewrite(prefix, key, domain)
            saw.add("domain")
        elif path_keys == ("network", "dns1_ipv4_ip"):
            updated = rewrite(prefix, key, q(dns))
            saw.add("dns1")
        elif path_keys == ("network", "dns2_ipv4_ip"):
            updated = rewrite(prefix, key, q(dns2))
            saw.add("dns2")
        elif path_keys == ("network", "gateway_ipv4_ip"):
            updated = rewrite(prefix, key, q(gw))
            saw.add("gateway")
        elif path_keys == ("network", "hosts", "edge_mirror_registry", "ipv4_ip"):
            updated = rewrite(prefix, key, q(host))
            saw.add("edge_ip")
        elif path_keys == ("network", "hosts", "edge_mirror_registry", "vlan_id"):
            updated = rewrite(prefix, key, '""' if vlan == "" else vlan)
            saw.add("edge_vlan")
        elif path_keys == ("network", "hosts", "edge_mirror_registry", "hostname"):
            updated = rewrite(prefix, key, fqdn)
            saw.add("edge_host")
        elif path_keys == ("network", "hosts", "edge_mirror_registry", "nic_port") and nic:
            updated = rewrite(prefix, key, nic)
            saw.add("edge_nic")
        elif path_keys == ("config_root_path",):
            updated = rewrite(prefix, key, "/var/ocp-config")
        out.append(updated if updated is not None else line)
    need = {"hostname", "address", "reverse", "mask", "domain", "dns1", "dns2", "gateway", "edge_ip", "edge_vlan"}
    if nic:
        need.add("edge_nic")
    missing = sorted(need - saw)
    if missing:
        sys.exit("baked group_vars is missing: " + ", ".join(missing))
    with open(path, "w") as fh:
        fh.writelines(out)

def patch_fallback(path):
    if not os.path.isfile(path):
        return
    if not os.access(path, os.W_OK):
        sys.exit("configurator fallback is not writable: %s" % path)
    with open(path) as fh:
        text = fh.read().splitlines(keepends=True)
    out = []
    in_edge = False
    saw = set()
    for line in text:
        if line.startswith("    edge_mirror_registry:"):
            in_edge = True
        elif in_edge and re.match(r"    [^ \n]", line):
            in_edge = False
        if in_edge and nic and line.startswith("      nic_port:"):
            line = "      nic_port: %s\n" % nic
            saw.add("edge_nic")
        elif in_edge and line.startswith("      ipv4_ip:"):
            line = "      ipv4_ip: %s\n" % host
            saw.add("edge_ip")
        elif in_edge and line.startswith("      vlan_id:"):
            line = '      vlan_id: ""\n' if vlan == "" else "      vlan_id: %s\n" % vlan
            saw.add("edge_vlan")
        elif in_edge and line.startswith("      hostname:"):
            line = "      hostname: %s\n" % short_name
            saw.add("edge_host")
        elif line.startswith("  domain_name:"):
            line = "  domain_name: %s\n" % domain
            saw.add("domain")
        elif line.startswith("  address:"):
            line = "  address: %s\n" % addr
            saw.add("address")
        elif line.startswith("  address_reverse:"):
            line = "  address_reverse: %s\n" % reverse
            saw.add("reverse")
        elif line.startswith("  subnet_mask:"):
            line = "  subnet_mask: %s\n" % mask
            saw.add("mask")
        elif line.startswith("  dns1_ipv4_ip:"):
            line = "  dns1_ipv4_ip: %s\n" % dns
            saw.add("dns1")
        elif line.startswith("  dns2_ipv4_ip:"):
            line = "  dns2_ipv4_ip: %s\n" % dns2
            saw.add("dns2")
        elif line.startswith("  gateway_ipv4_ip:"):
            line = "  gateway_ipv4_ip: %s\n" % gw
            saw.add("gateway")
        elif line.startswith("config_root_path:"):
            line = "config_root_path: /var/ocp-config\n"
        out.append(line)
    need = {"edge_ip", "edge_vlan", "edge_host", "domain", "address", "reverse", "mask", "dns1", "dns2", "gateway"}
    if nic:
        need.add("edge_nic")
    missing = sorted(need - saw)
    if missing:
        sys.exit("configurator fallback is missing: " + ", ".join(missing))
    with open(path, "w") as fh:
        fh.writelines(out)

patch_group(group)
seen = set()
for extra in (os.environ.get("BAKED_EDGE", ""), os.environ.get("FALLBACK_EDGE", ""), os.environ.get("EDGE_VARS", "")):
    if not extra or extra in seen:
        continue
    seen.add(extra)
    if os.path.realpath(extra) == os.path.realpath(group):
        continue
    patch_hostname(extra)
fallback = os.environ.get("GLOBAL_VARS", "")
if fallback and os.path.realpath(fallback) != os.path.realpath(group):
    patch_fallback(fallback)
vlan_text = vlan if vlan else "none"
sys.stderr.write(
    "Baked group_vars address %s.%s vlan %s gateway %s.%s name %s.%s\n"
    % (addr, host, vlan_text, addr, gw, short_name, domain)
)
PY
