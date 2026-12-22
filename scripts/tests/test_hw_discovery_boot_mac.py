"""The discovery report records the PXE boot NIC and a stable first MAC."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

ROOT = Path(__file__).resolve().parents[2]
ROLE = ROOT / "collections/edge_host/roles/hw_discovery"
BOOT_TEMPLATE = ROLE / "templates/ipxe/boot.ipxe.j2"
DISCOVERY_TEMPLATE = ROLE / "files/hardware-discovery.sh.j2"
BOOTIF = "BOOTIF=01-${netX/mac:hexhyp}"

# What `ip -j addr show` returns in the test. lo and virbr0 stay in nics.
HOST_NICS = [
    {"ifname": "lo", "address": "00:00:00:00:00:00"},
    {"ifname": "virbr0", "address": "52:54:00:bb:bb:bb"},
    {"ifname": "eth0", "address": "52:54:00:00:00:11"},
    {"ifname": "eth1", "address": "52:54:00:00:00:22"},
]


def _render(template: str, variables: dict) -> str:
    loader = DataLoader()
    rendered = Templar(loader=loader, variables=variables).template(
        template,
        convert_data=False,
    )
    assert isinstance(rendered, str)
    return rendered


def _menu() -> str:
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text(encoding="utf-8"))
    return _render(
        BOOT_TEMPLATE.read_text(encoding="utf-8"),
        {
            "bastion_ip": "192.0.2.10",
            "pxe_http_port": defaults["pxe_http_port"],
            "hw_discovery_kernel_console": defaults["hw_discovery_kernel_console"],
        },
    )


def _kernel_lines(menu: str) -> list[str]:
    return [line.strip() for line in menu.splitlines() if line.strip().startswith("kernel ")]


def test_rendered_kernel_lines_pass_the_boot_nic() -> None:
    menu = _menu()
    lines = _kernel_lines(menu)
    assert len(lines) == 4
    for line in lines:
        assert line.endswith(BOOTIF), line
        assert "console=tty0 console=ttyS0,115200" in line
        assert "http://192.0.2.10:8080/discovery/vmlinuz" in line
    assert "chain=yes" not in lines[0]
    assert "wipe=strong" not in lines[0]
    assert lines[1].endswith(f"chain=yes {BOOTIF}")
    assert lines[2].endswith(f"wipe=strong {BOOTIF}")
    assert "chain=yes" not in lines[2]
    assert lines[3].endswith(f"wipe=strong chain=yes {BOOTIF}")
    assert "net0" not in menu


def test_rendered_gap_items_end_their_options() -> None:
    gaps = [line for line in _menu().splitlines() if line.startswith("item --gap")]
    assert gaps
    for line in gaps:
        rest = line[len("item --gap") :].split()
        assert rest and rest[0] == "--", line


def _rendered_discovery() -> str:
    return _render(
        DISCOVERY_TEMPLATE.read_text(encoding="utf-8"),
        {"collector_api_url": "http://192.0.2.10:5000/api/inventory"},
    )


def test_hardware_discovery_template_renders() -> None:
    """The IPA build templates this file. A bash `${#...}` is a Jinja comment."""
    rendered = _rendered_discovery()
    assert 'COLLECTOR_API_URL="http://192.0.2.10:5000/api/inventory"' in rendered
    assert "<<'SCRIPT'" in rendered
    assert "\nSCRIPT\n" in rendered


def _discovery_script() -> str:
    rendered = _rendered_discovery()
    marker = "<<'SCRIPT'\n"
    start = rendered.index(marker) + len(marker)
    end = rendered.index("\nSCRIPT\n", start)
    return rendered[start:end]


def _fake_ip(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "ip"
    script.write_text(
        "#!/bin/bash\n"
        "if [ \"$1\" = \"-j\" ]; then\n"
        "  cat <<'EOF'\n"
        f"{json.dumps(HOST_NICS)}\n"
        "EOF\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$1\" = \"-4\" ]; then\n"
        "  printf '%s\\n' '2: eth0    inet 192.0.2.15/24 scope global eth0'\n"
        "  exit 0\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)


def _nic(root: Path, name: str, mac: str, kind: str) -> None:
    iface = root / name
    iface.mkdir()
    (iface / "address").write_text(f"{mac}\n", encoding="utf-8")
    if kind == "physical":
        (iface / "device").mkdir()
    elif kind == "zero":
        (iface / "device").mkdir()
    elif kind == "bridge":
        (iface / "device").mkdir()
        (iface / "bridge").mkdir()
    elif kind == "bond":
        (iface / "device").mkdir()
        (iface / "bonding").mkdir()
    elif kind == "veth":
        (iface / "device").mkdir()
        (iface / "uevent").write_text(f"DEVTYPE=veth\nINTERFACE={name}\n", encoding="utf-8")
    elif kind == "docker":
        (iface / "device").mkdir()
    elif kind in {"lo", "virtual"}:
        return
    else:
        raise AssertionError(kind)


def _shuffled_net(tmp: Path) -> Path:
    """Create interfaces out of name order, including lo and virtual NICs.

    eth1 is created before eth0. A name sort still has to pick eth0, and
    the virtual names that sort earlier have to stay out of `mac`.
    """
    net = tmp / "sys/class/net"
    net.mkdir(parents=True)
    for name, mac, kind in (
        ("eth1", "52:54:00:00:00:22", "physical"),
        ("virbr0", "52:54:00:bb:bb:bb", "virtual"),
        ("lo", "00:00:00:00:00:00", "lo"),
        ("br0", "52:54:00:b0:00:01", "bridge"),
        ("eth0", "52:54:00:00:00:0B", "physical"),
        ("docker0", "52:54:00:d0:00:01", "docker"),
        ("aaa0", "52:54:00:aa:aa:aa", "veth"),
        ("bond0", "52:54:00:b0:00:02", "bond"),
        ("enp0", "00:00:00:00:00:00", "zero"),
    ):
        _nic(net, name, mac, kind)
    return net


def _one_physical(tmp: Path) -> Path:
    net = tmp / "sys/class/net"
    net.mkdir(parents=True)
    _nic(net, "eth0", "52:54:00:00:00:11", "physical")
    return net


def _run(tmp: Path, cmdline: str | None, net: Path) -> dict:
    script = tmp / "hardware-discovery"
    script.write_text(_discovery_script(), encoding="utf-8")
    script.chmod(0o755)
    bindir = tmp / "bin"
    _fake_ip(bindir)
    report = tmp / "hardware.json"
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["HW_DISCOVERY_SYS_NET"] = str(net)
    env["HW_DISCOVERY_REPORT_PATH"] = str(report)
    env["HW_DISCOVERY_REPORT_ONLY"] = "1"
    if cmdline is None:
        env["HW_DISCOVERY_CMDLINE"] = str(tmp / "missing-cmdline")
    else:
        path = tmp / "cmdline"
        text = cmdline if cmdline.endswith("\n") else f"{cmdline}\n"
        path.write_text(text, encoding="utf-8")
        env["HW_DISCOVERY_CMDLINE"] = str(path)
    result = subprocess.run(
        ["bash", str(script)],
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(report.read_text(encoding="utf-8"))


def test_bootif_hyphen_form(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "console=tty0 BOOTIF=01-AA-BB-CC-DD-EE-FF chain=yes",
        _one_physical(tmp_path),
    )
    assert report["boot_mac"] == "aa:bb:cc:dd:ee:ff"
    assert report["mac"] == "52-54-00-00-00-11"


def test_bootif_colon_form(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "console=tty0 BOOTIF=AA:BB:CC:DD:EE:FF",
        _one_physical(tmp_path),
    )
    assert report["boot_mac"] == "aa:bb:cc:dd:ee:ff"
    assert report["mac"] == "52-54-00-00-00-11"


def test_bootif_missing_is_null(tmp_path: Path) -> None:
    absent = _run(tmp_path, None, _one_physical(tmp_path))
    assert absent["boot_mac"] is None
    assert absent["mac"] == "52-54-00-00-00-11"

    present = tmp_path / "present"
    present.mkdir()
    without_key = _run(
        present,
        "console=tty0 console=ttyS0,115200",
        _one_physical(present),
    )
    assert without_key["boot_mac"] is None
    assert without_key["mac"] == "52-54-00-00-00-11"


def test_malformed_bootif_is_null(tmp_path: Path) -> None:
    for value in ("01-zz-bb-cc-dd-ee-ff", "aa-bb-cc-dd-ee-ff", "01-aa-bb"):
        case = tmp_path / value.replace("-", "")
        case.mkdir()
        report = _run(case, f"BOOTIF={value}", _one_physical(case))
        assert report["boot_mac"] is None, value
        assert report["mac"] == "52-54-00-00-00-11"


def test_mac_follows_sorted_physical_names_and_nics_stay_intact(tmp_path: Path) -> None:
    source = DISCOVERY_TEMPLATE.read_text(encoding="utf-8")
    assert "LC_ALL=C sort" in source
    assert 'run(["ip", "-j", "addr", "show"])' in source
    assert 'payload["nics"] = load_json(ip_raw) or []' in source

    report = _run(
        tmp_path,
        "console=tty0 BOOTIF=01-AA-BB-CC-DD-EE-FF",
        _shuffled_net(tmp_path),
    )
    assert report["mac"] == "52-54-00-00-00-0b"
    assert report["boot_mac"] == "aa:bb:cc:dd:ee:ff"
    assert report["nics"] == HOST_NICS
    assert any(item["ifname"] == "lo" for item in report["nics"])
    assert any(item["ifname"] == "virbr0" for item in report["nics"])
