"""PXE filenames follow firmware, and the staged TFTP root keeps the pinned binaries."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path
from urllib.parse import urlparse

import pytest
import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

ROOT = Path(__file__).resolve().parents[2]
EDGE = ROOT / "collections" / "edge_host"
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
IPXE_BRANCH = re.compile(
    r'if exists user-class and option user-class = "iPXE" \{\s*'
    r'filename "([^"]+)";\s*'
    r"\} elsif option architecture-type = 00:07 or option architecture-type = 00:09 \{\s*"
    r'filename "([^"]+)";\s*'
    r'\} else \{\s*filename "([^"]+)";',
    re.S,
)
def _render(template: str, variables: dict) -> str:
    loader = DataLoader()
    return Templar(loader=loader, variables=variables).template(template)


def _stage(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    )


def _load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _dhcp_vars(**overrides) -> dict:
    base = {
        "isc_dhcpd_subnet": "192.0.2.0",
        "isc_dhcpd_netmask": "255.255.255.0",
        "isc_dhcpd_start_ip": "192.0.2.100",
        "isc_dhcpd_end_ip": "192.0.2.200",
        "isc_dhcpd_network_gateway": "192.0.2.1",
        "isc_dhcpd_domain_name": "example.com",
        "isc_dhcpd_dns1": "192.0.2.10",
        "isc_dhcpd_ntp": "192.0.2.10",
        "isc_dhcpd_pxe_next_server": "192.0.2.10",
        "isc_dhcpd_hosts": [
            {
                "fqdn": "edge.example.com",
                "mac": "00:11:22:33:44:55",
                "ipv4_ip": "192.0.2.10",
            }
        ],
    }
    base.update(overrides)
    return base


def _walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def _tasks(path: Path):
    for play in _load(path):
        for key in ("pre_tasks", "tasks", "post_tasks"):
            for task in play.get(key) or []:
                yield from _walk(task)


def _run(playbook: Path, roles: Path, inventory: Path, extra: list[str] | None = None):
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(roles)
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    command = [
        "ansible-playbook",
        "-i",
        str(inventory),
        "-c",
        "local",
        str(playbook),
    ]
    if extra:
        command.extend(extra)
    return subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _inventory(tmp: Path, versions: Path) -> Path:
    inv = tmp / "inv"
    (inv / "group_vars" / "all").mkdir(parents=True, exist_ok=True)
    shutil.copy(versions, inv / "group_vars" / "all" / "versions.yml")
    hosts = inv / "hosts.yml"
    hosts.write_text(
        "all:\n  hosts:\n    localhost:\n      ansible_connection: local\n",
        encoding="utf-8",
    )
    return hosts


def _stage_play(
    path: Path,
    payload: Path,
    tftp_root: Path,
    http_dir: Path,
    *,
    follow_tftp_root: bool = False,
    menu: bool = True,
) -> None:
    # follow_tftp_root omits tftp_ipxe_root so the role default,
    # "{{ tftp_root }}", is what places ipxe.efi.
    root_key = "tftp_root" if follow_tftp_root else "tftp_ipxe_root"
    menu_path = http_dir / "boot.ipxe"
    menu_tasks = ""
    if menu:
        menu_body = textwrap.dedent(
            f"""
            - name: Deploy the iPXE boot menu
              ansible.builtin.include_role:
                name: hw_discovery
                tasks_from: deploy_ipxe_menu.yml
              vars:
                bastion_ip: 192.0.2.10
                pxe_ipxe_http_dir: {http_dir}
                pxe_ipxe_menu_path: {menu_path}
            """
        ).strip("\n")
        menu_tasks = "\n" + textwrap.indent(menu_body, "    ")
    path.write_text(
        textwrap.dedent(
            f"""
            - name: Stage iPXE on the edge layout
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - name: Stage iPXE binaries
                  ansible.builtin.include_role:
                    name: ocp_infra_tftp
                    tasks_from: stage-ipxe.yaml
                  vars:
                    tftp_ipxe_payload_dir: {payload}
                    {root_key}: {tftp_root}
                    tftp_ipxe_http_dir: {http_dir}
            """
        ).rstrip()
        + menu_tasks
        + "\n",
        encoding="utf-8",
    )


def _assert_play(path: Path) -> None:
    path.write_text(
        textwrap.dedent(
            """
            - name: Check the PXE loader
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - name: Include the loader asserts
                  ansible.builtin.include_role:
                    name: ocp_infra_isc_dhcpd
                    tasks_from: assert-pxe-loader.yaml
            """
        ).lstrip(),
        encoding="utf-8",
    )


@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    dest = tmp_path_factory.mktemp("drive") / "oem"
    _stage(dest)
    versions = dest / "ansible/group_vars/all/versions.yml"
    assert versions.is_file()
    assert not versions.is_symlink()
    pins = _load(versions)
    checkout = _load(ROOT / "pins" / "versions.yml")
    assert pins["ipxe_pxe_sha256"] == checkout["ipxe_pxe_sha256"]
    assert pins["ipxe_efi_full_sha256"] == checkout["ipxe_efi_full_sha256"]
    assert pins["ipxe_efi_snponly_sha256"] == checkout["ipxe_efi_snponly_sha256"]
    assert pins["ipxe_efi_full_member"] == "ipxeboot/x86_64/ipxe.efi"
    assert pins["ipxe_efi_snponly_member"] == "ipxeboot/x86_64/snponly.efi"
    template = dest / "ansible/roles/ocp_infra_isc_dhcpd/templates/isc-dhcpd.conf.j2"
    defaults = _load(dest / "ansible/roles/ocp_infra_isc_dhcpd/defaults/main.yaml")
    return {
        "dest": dest,
        "roles": dest / "ansible/roles",
        "versions": versions,
        "pins": pins,
        "template": template.read_text(encoding="utf-8"),
        "defaults": defaults,
    }


def _default_url(staged_role: dict) -> str:
    defaults = staged_role["defaults"]
    return _render(
        defaults["isc_dhcpd_ipxe_boot_url"],
        {
            "isc_dhcpd_pxe_next_server": "192.0.2.10",
            "isc_dhcpd_ipxe_http_port": defaults["isc_dhcpd_ipxe_http_port"],
        },
    )


def test_default_ipxe_url_uses_the_next_server(staged) -> None:
    assert staged["defaults"]["isc_dhcpd_ipxe_http_port"] == 8080
    assert "isc_dhcpd_pxe_loader" not in staged["defaults"]
    assert _default_url(staged) == "http://192.0.2.10:8080/ipxe/boot.ipxe"


def test_ipxe_mode_selects_a_filename_per_client(staged) -> None:
    # user-class iPXE, then UEFI 00:07 and 00:09, then BIOS 00:00 in else.
    rendered = _render(
        staged["template"],
        _dhcp_vars(isc_dhcpd_ipxe_boot_url=_default_url(staged)),
    )
    match = IPXE_BRANCH.search(rendered)
    assert match is not None, rendered
    assert match.groups() == (
        "http://192.0.2.10:8080/ipxe/boot.ipxe",
        "ipxe.efi",
        "ipxe.pxe",
    )
    assert "pxelinux.0" not in rendered
    assert "core.efi" not in rendered


def test_ipxe_mode_uses_the_url_variable(staged) -> None:
    custom = "http://192.0.2.24:8080/ipxe/boot.ipxe"
    rendered = _render(
        staged["template"],
        _dhcp_vars(isc_dhcpd_ipxe_boot_url=custom),
    )
    match = IPXE_BRANCH.search(rendered)
    assert match is not None, rendered
    assert match.group(1) == custom
    assert "192.0.2.10" not in match.group(1)


def test_loader_assert_fails_closed(staged, tmp_path: Path) -> None:
    play = tmp_path / "assert.yml"
    _assert_play(play)
    inventory = _inventory(tmp_path, staged["versions"])
    roles = staged["roles"]

    bad_url = _run(
        play,
        roles,
        inventory,
        [
            "-e",
            "isc_dhcpd_pxe_next_server=192.0.2.10",
            "-e",
            "isc_dhcpd_ipxe_boot_url=http://192.0.2.10/menu.ipxe",
        ],
    )
    bad_url_out = bad_url.stdout + bad_url.stderr
    assert bad_url.returncode != 0, bad_url_out
    assert "/ipxe/boot.ipxe" in bad_url_out

    good = _run(
        play,
        roles,
        inventory,
        ["-e", "isc_dhcpd_pxe_next_server=192.0.2.10"],
    )
    good_out = good.stdout + good.stderr
    assert good.returncode == 0, good_out


def _fixture_payload(path: Path) -> dict[str, bytes]:
    # Distinct bytes so a swapped filename fails the pin check.
    # The edge copies ipxeboot/x86_64/snponly.efi to ipxe.efi unless
    # ipxe_efi_build selects the full member. BIOS stays ipxe.pxe.
    bodies = {
        "ipxe.pxe": b"btb-ipxe-pxe-fixture\n",
        "ipxe.efi": b"btb-ipxe-efi-fixture\n",
    }
    path.mkdir(parents=True)
    (path / "ipxe.pxe").write_bytes(bodies["ipxe.pxe"])
    member = path / "ipxeboot" / "x86_64" / "snponly.efi"
    member.parent.mkdir(parents=True)
    member.write_bytes(bodies["ipxe.efi"])
    return bodies


def _versions_for_payload(
    staged_versions: Path,
    bodies: dict[str, bytes],
    dest: Path,
    efi_key: str = "ipxe_efi_snponly_sha256",
) -> Path:
    text = staged_versions.read_text(encoding="utf-8")
    pins = _load(staged_versions)
    pairs = (("ipxe.pxe", "ipxe_pxe_sha256"), ("ipxe.efi", efi_key))
    for name, key in pairs:
        digest = hashlib.sha256(bodies[name]).hexdigest()
        text = text.replace(pins[key], digest, 1)
    dest.write_text(text, encoding="utf-8")
    loaded = _load(dest)
    for name, key in pairs:
        assert loaded[key] == hashlib.sha256(bodies[name]).hexdigest()
        assert loaded["openshift_pin_checksums"]["4.20.36"][key] == loaded[key]
    return dest


def test_staged_tftp_root_matches_pins_and_boot_url(staged, tmp_path: Path) -> None:
    """The edge layout's versions.yml is what the play checks.

    The fixture digests replace the two iPXE pins in a copy of that
    file. The role is the copy the stager wrote. The TFTP root and
    the HTTP directory then match those pins, and the DHCP script URL
    lands on boot.ipxe in the HTTP tree.
    """
    edge = tmp_path / "edge"
    docroot = edge / "var/www/html"
    http_dir = docroot / "ipxe"
    tftp_root = edge / "var/lib/tftpboot"
    bodies = _fixture_payload(tmp_path / "payload")
    versions = _versions_for_payload(staged["versions"], bodies, tmp_path / "versions.yml")
    play = tmp_path / "stage.yml"
    _stage_play(play, tmp_path / "payload", tftp_root, http_dir)
    inventory = _inventory(tmp_path, versions)
    first = _run(play, staged["roles"], inventory)
    first_out = first.stdout + first.stderr
    assert first.returncode == 0, first_out

    loaded = _load(versions)
    for name, key in (("ipxe.pxe", "ipxe_pxe_sha256"), ("ipxe.efi", "ipxe_efi_snponly_sha256")):
        for directory in (tftp_root, http_dir):
            body = (directory / name).read_bytes()
            assert body == bodies[name]
            assert hashlib.sha256(body).hexdigest() == loaded[key]

    rendered = _render(
        staged["template"],
        _dhcp_vars(isc_dhcpd_ipxe_boot_url=_default_url(staged)),
    )
    url = IPXE_BRANCH.search(rendered).group(1)
    parsed = urlparse(url)
    assert parsed.path == "/ipxe/boot.ipxe"
    resolved = docroot / parsed.path.lstrip("/")
    assert resolved.is_file()
    menu = resolved.read_text(encoding="utf-8")
    assert menu.startswith("#!ipxe")
    assert "http://192.0.2.10:8080/discovery/vmlinuz" in menu
    assert "console=tty0 console=ttyS0,115200" in menu
    assert 'item --gap "' not in menu

    second = _run(play, staged["roles"], inventory)
    second_out = second.stdout + second.stderr
    assert second.returncode == 0, second_out
    assert "changed=0" in second_out


def test_check_mode_does_not_write_the_tftp_root(staged, tmp_path: Path) -> None:
    edge = tmp_path / "edge"
    http_dir = edge / "var/www/html/ipxe"
    tftp_root = edge / "var/lib/tftpboot"
    bodies = _fixture_payload(tmp_path / "payload")
    versions = _versions_for_payload(staged["versions"], bodies, tmp_path / "versions.yml")
    play = tmp_path / "stage.yml"
    _stage_play(play, tmp_path / "payload", tftp_root, http_dir)
    inventory = _inventory(tmp_path, versions)
    result = _run(play, staged["roles"], inventory, ["--check"])
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not (tftp_root / "ipxe.pxe").exists()
    assert not (tftp_root / "ipxe.efi").exists()
    assert not (http_dir / "boot.ipxe").exists()


def test_checksum_mismatch_stages_nothing(staged, tmp_path: Path) -> None:
    # The unmodified drive pins reject bytes that are not those digests.
    payload = tmp_path / "payload"
    _fixture_payload(payload)
    tftp_root = tmp_path / "tftp"
    http_dir = tmp_path / "http"
    play = tmp_path / "stage.yml"
    _stage_play(play, payload, tftp_root, http_dir)
    inventory = _inventory(tmp_path, staged["versions"])
    result = _run(play, staged["roles"], inventory)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "pinned sha256" in output
    assert not tftp_root.exists()
    assert not (http_dir / "ipxe.pxe").exists()


def test_dead_dhcp_templates_are_gone() -> None:
    role = EDGE / "roles/hw_discovery"
    assert not (role / "templates/dhcpd.conf.j2").exists()
    assert not (role / "templates/dnsmasq.conf.j2").exists()
    blob = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in role.rglob("*")
        if path.is_file()
    )
    assert "dnsmasq" not in blob.lower()
    for path in role.rglob("*"):
        if not path.is_file():
            continue
        if path.name in {"README.md", "OPERATIONS_GUIDE.md"}:
            continue
        assert "undionly.kpxe" not in path.read_text(encoding="utf-8", errors="replace")
    guide = (role / "OPERATIONS_GUIDE.md").read_text(encoding="utf-8")
    assert "undionly.kpxe" in guide
    assert "does not ship" in guide


# Split so the source does not contain the removed names.
LEGACY_PXE_MARKERS = (
    "tftp_" + "pxeboot_entries",
    "pxeboot-" + "pxe-menu",
    "grub2-" + "pxe-menu",
    # Legacy pxelinux file names, not the word: BOOTIF uses the pxelinux MAC form.
    "pxelinux.0",
    "pxelinux.cfg",
    "pxelinux/",
    "vesamenu.c32",
    "core.efi",
    "grub2-mknetdir",
    "syslinux-tftpboot",
    "boot/grub2/",
)
LEGACY_SCAN_SKIP = (
    "roles/extra_roles/",
    "roles/ocp_infra_service_component/templates/",
    "CHANGELOG.md",
)


def test_legacy_pxe_menus_are_gone() -> None:
    """The edge collection no longer ships the BIOS or GRUB netboot menus."""
    templates = EDGE / "roles/ocp_infra_tftp/templates"
    assert not (templates / ("pxeboot-" + "pxe-menu.j2")).exists()
    assert not (templates / ("grub2-" + "pxe-menu.j2")).exists()
    assert not (EDGE / "roles/hw_discovery/templates/pxelinux.cfg/default.j2").exists()
    hits = []
    for path in EDGE.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(EDGE).as_posix()
        if any(part in rel for part in LEGACY_SCAN_SKIP):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for marker in LEGACY_PXE_MARKERS:
            if marker in text:
                hits.append(f"{rel}: {marker}")
    assert hits == []
    entrypoint = (ROOT / "build/services/tftp/entrypoint.sh").read_text(encoding="utf-8")
    container = (ROOT / "build/services/tftp/Containerfile").read_text(encoding="utf-8")
    assert "populate" not in entrypoint
    assert "pxelinux" not in entrypoint
    assert "grub2-mknetdir" not in entrypoint
    assert "syslinux-tftpboot" not in container
    assert "grub2-efi" not in container
    assert "grub2-tools" not in container


def _recap_changed(output: str) -> int:
    found = re.findall(r"changed=(\d+)", output)
    assert found, output
    return int(found[-1])


def test_tftp_role_second_run_changes_nothing(staged, tmp_path: Path) -> None:
    """The staged TFTP role converges, and a second run reports changed=0.

    Podman, systemd, and firewalld are not started. The role writes the
    TFTP root and the unit file under tmp_path.
    """
    root = tmp_path / "tftpboot"
    unit = tmp_path / "tftp.service"
    play = tmp_path / "tftp.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Apply the TFTP role
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - name: Apply ocp_infra_tftp role
                  ansible.builtin.include_role:
                    name: ocp_infra_tftp
            """
        ).lstrip(),
        encoding="utf-8",
    )
    inventory = _inventory(tmp_path, staged["versions"])
    extra = [
        "-e",
        "tftp_apply_runtime=false",
        "-e",
        f"tftp_root={root}",
        "-e",
        f"tftp_unit_path={unit}",
    ]
    checked = _run(play, staged["roles"], inventory, ["--check", *extra])
    checked_out = checked.stdout + checked.stderr
    assert checked.returncode == 0, checked_out
    assert not root.exists()
    assert not unit.exists()

    first = _run(play, staged["roles"], inventory, extra)
    first_out = first.stdout + first.stderr
    assert first.returncode == 0, first_out
    assert _recap_changed(first_out) > 0, first_out
    assert root.is_dir()
    assert not (root / "pxelinux").exists()
    assert not (root / "boot").exists()
    rendered = unit.read_text(encoding="utf-8")
    assert f"--volume {root}:{root}:ro" in rendered
    assert "populate" not in rendered
    assert "pxelinux" not in rendered

    second = _run(play, staged["roles"], inventory, extra)
    second_out = second.stdout + second.stderr
    assert second.returncode == 0, second_out
    assert _recap_changed(second_out) == 0, second_out

    before = unit.read_bytes()
    again = _run(play, staged["roles"], inventory, ["--check", *extra])
    again_out = again.stdout + again.stderr
    assert again.returncode == 0, again_out
    assert _recap_changed(again_out) == 0, again_out
    assert unit.read_bytes() == before
    assert not (root / "pxelinux").exists()
    assert not (root / "boot").exists()


def _play_tasks(path: Path) -> dict:
    return {
        task.get("name"): task
        for task in _tasks(path)
        if isinstance(task.get("name"), str)
    }


def _when_holds(when, variables: dict) -> bool:
    clauses = [when] if isinstance(when, str) else list(when)
    for clause in clauses:
        if _render("{{ " + clause + " }}", variables) is not True:
            return False
    return True


ROLE_NAMES = {
    "edge-mirror-registry.yaml": (
        "Apply ocp_infra_isc_dhcpd role",
        "Apply ocp_infra_tftp role",
        "Enable and start the TFTP service",
    ),
    "deploy_airgap_bastion.yml": (
        "Stage iPXE binaries into the TFTP root and the HTTP directory",
        "Deploy the iPXE boot menu",
    ),
    "hw_process_discovered.yml": (
        "Apply the DHCP container config",
        "Install the TFTP container",
        "Enable and start the TFTP container",
    ),
}
DISCOVERY_ON = {
    "hw_collector_enabled": True,
    "services": {"dhcp": {"subnets": [{"pxe_next_server": "192.0.2.10"}]}},
}


def test_discovery_flag_gates_dhcp_and_tftp() -> None:
    """Flag on applies DHCP and TFTP. Flag off skips them and stops units."""
    stop = _load(EDGE / "playbooks/tasks/stop-pxe-services.yaml")
    stop_names = [task["name"] for task in stop]
    assert "Stop and disable a PXE service left from an earlier run" in stop_names
    disable = next(task for task in stop if task["name"].startswith("Stop and disable"))
    assert disable["ansible.builtin.systemd_service"]["state"] == "stopped"
    assert disable["ansible.builtin.systemd_service"]["enabled"] is False
    assert "item.stat.exists" in str(disable["when"])

    for play_name, role_tasks in ROLE_NAMES.items():
        tasks = _play_tasks(EDGE / "playbooks" / play_name)
        stopped = tasks["Stop and disable DHCP and TFTP when hardware discovery is off"]
        assert "not (hw_collector_enabled | bool)" in str(stopped["when"])
        assert "stop-pxe-services.yaml" in str(stopped["ansible.builtin.include_tasks"])
        for name in role_tasks:
            when = tasks[name]["when"]
            assert "hw_collector_enabled | bool" in str(when)
            assert _when_holds(when, DISCOVERY_ON) is True
            assert _when_holds(when, {**DISCOVERY_ON, "hw_collector_enabled": False}) is False
        assert _when_holds(stopped["when"], {"hw_collector_enabled": False}) is True
        assert _when_holds(stopped["when"], DISCOVERY_ON) is False


DEPLOY = EDGE / "playbooks/deploy_airgap_bastion.yml"
PORT_TASKS = (
    "Require one iPXE HTTP port",
    "Record the one iPXE HTTP port for this play",
)


def _named_tasks(names: tuple[str, ...]) -> list:
    found = {
        task.get("name"): task
        for task in _tasks(DEPLOY)
        if isinstance(task.get("name"), str)
    }
    return [found[name] for name in names]


def _decision_play(tmp: Path, names: tuple[str, ...]) -> tuple[Path, Path]:
    tasks = _named_tasks(names)
    tasks.append(
        {
            "name": "Show the PXE decision",
            "ansible.builtin.debug": {
                "msg": (
                    "port={{ _airgap_pxe_http_port | default('unset') }}"
                )
            },
        }
    )
    play = tmp / "decision.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Exercise the airgap PXE decision",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "become": False,
                    "tasks": tasks,
                }
            ],
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    inventory = tmp / "hosts.yml"
    inventory.write_text(
        "all:\n  hosts:\n    localhost:\n      ansible_connection: local\n",
        encoding="utf-8",
    )
    return play, inventory


def _decision(tmp: Path, names: tuple[str, ...], extra: list[str]):
    tmp.mkdir(parents=True, exist_ok=True)
    play, inventory = _decision_play(tmp, names)
    return _run(play, EDGE / "roles", inventory, extra)


def test_stop_pxe_services_is_a_noop_without_units(tmp_path: Path) -> None:
    play = tmp_path / "stop.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Stop PXE services
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - name: Stop and disable DHCP and TFTP when hardware discovery is off
                  ansible.builtin.include_tasks: tasks/stop-pxe-services.yaml
            """
        ).lstrip(),
        encoding="utf-8",
    )
    # include_tasks is relative to the playbook. Point it at the real file.
    play.write_text(
        play.read_text(encoding="utf-8").replace(
            "tasks/stop-pxe-services.yaml",
            str(EDGE / "playbooks/tasks/stop-pxe-services.yaml"),
        ),
        encoding="utf-8",
    )
    inventory = tmp_path / "hosts.yml"
    inventory.write_text(
        "all:\n  hosts:\n    localhost:\n      ansible_connection: local\n",
        encoding="utf-8",
    )
    first = _run(play, EDGE / "roles", inventory)
    first_out = first.stdout + first.stderr
    assert first.returncode == 0, first_out
    assert "Stop and disable a PXE service left from an earlier run" in first_out
    second = _run(play, EDGE / "roles", inventory)
    second_out = second.stdout + second.stderr
    assert second.returncode == 0, second_out
    assert "changed=0" in second_out


def test_split_http_ports_fail_and_one_port_is_passed(tmp_path: Path) -> None:
    split = _decision(
        tmp_path / "split",
        PORT_TASKS,
        [
            "-e",
            "hw_collector_enabled=true",
            "-e",
            "pxe_http_port=9090",
            "-e",
            "isc_dhcpd_ipxe_http_port=8080",
        ],
    )
    split_out = split.stdout + split.stderr
    assert split.returncode != 0, split_out
    assert "pxe_http_port is 9090" in split_out
    assert "isc_dhcpd_ipxe_http_port is 8080" in split_out
    agreed = _decision(
        tmp_path / "agreed",
        PORT_TASKS,
        [
            "-e",
            "hw_collector_enabled=true",
            "-e",
            "pxe_http_port=9090",
            "-e",
            "isc_dhcpd_ipxe_http_port=9090",
        ],
    )
    agreed_out = agreed.stdout + agreed.stderr
    assert agreed.returncode == 0, agreed_out
    assert "port=9090" in agreed_out


def test_ipxe_gap_text_cannot_be_read_as_an_option() -> None:
    """iPXE parses options after ``item --gap``, so text starting with
    ``-`` aborts the menu. Every gap must end options with ``--``."""
    menu = (
        ROOT
        / "collections/edge_host/roles/hw_discovery/templates/ipxe/boot.ipxe.j2"
    ).read_text()
    gaps = [line for line in menu.splitlines() if line.startswith("item --gap")]
    assert gaps
    for line in gaps:
        rest = line[len("item --gap"):].split()
        assert rest and rest[0] == "--", line


def _pin_play(path: Path) -> None:
    path.write_text(
        textwrap.dedent(
            """
            ---
            - name: Check the iPXE pins
              hosts: localhost
              gather_facts: false
              tasks:
                - name: Load repo pins and assert the checksum
                  ansible.builtin.include_role:
                    name: btb
                    tasks_from: pins.yml
            """
        ).lstrip(),
        encoding="utf-8",
    )


def _run_pin_check(play: Path, extra: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("BTB_INVENTORY", None)
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    return subprocess.run(
        [
            "ansible-playbook",
            "-i",
            str(ROOT / "inventory" / "example" / "hosts.yml"),
            "-e",
            f"btb_root={ROOT}",
            *extra,
            str(play),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_ipxe_pin_check_rejects_a_bad_url_and_parent_member(tmp_path: Path) -> None:
    """The drive-builder pin check fails closed on the iPXE source."""
    play = tmp_path / "pins.yml"
    _pin_play(play)

    wrong_url = _run_pin_check(
        play,
        ["-e", "ipxe_archive_url=https://example.invalid/not-the-release.tar.gz"],
    )
    wrong_url_text = wrong_url.stdout + wrong_url.stderr
    assert wrong_url.returncode != 0, wrong_url_text
    assert "Any other URL is refused" in wrong_url_text

    parent_member = _run_pin_check(
        play,
        ["-e", "ipxe_pxe_archive_member=ipxeboot/../ipxe.pxe"],
    )
    parent_text = parent_member.stdout + parent_member.stderr
    assert parent_member.returncode != 0, parent_text
    assert "parent segment" in parent_text

    parent_full = _run_pin_check(
        play,
        ["-e", "ipxe_efi_full_member=ipxeboot/../ipxe.efi"],
    )
    parent_full_text = parent_full.stdout + parent_full.stderr
    assert parent_full.returncode != 0, parent_full_text
    assert "parent segment" in parent_full_text

    bad_build = _run_pin_check(play, ["-e", "ipxe_efi_build=undionly"])
    bad_build_text = bad_build.stdout + bad_build.stderr
    assert bad_build.returncode != 0, bad_build_text
    assert "must be full or snponly" in bad_build_text

    retired = _run_pin_check(play, ["-e", "ipxe_efi_sha256=" + ("ab" * 32)])
    retired_text = retired.stdout + retired.stderr
    assert retired.returncode != 0, retired_text
    assert "ipxe_efi_full_sha256" in retired_text
    assert "ipxe_efi_snponly_member" in retired_text


_SEED_IPXE_BLOCK = (
    "Require ipxe_efi_build to be full or snponly",
    "Require the pinned iPXE version, URL, and SHA256 digests",
    "seed_Stat the iPXE payload directory",
    "seed_Download the iPXE release archive",
    "seed_Extract the pinned iPXE BIOS and UEFI members",
    "seed_Checksum the iPXE members before staging",
    "seed_Refuse an iPXE member whose sha256 does not match the pin",
    "seed_Stage ipxe.pxe from the release archive",
)


def _offline_seed_play(path: Path, payload: Path) -> None:
    seed = _load(EDGE / "playbooks" / "seed_airgap_bundle.yml")
    by_name = {task.get("name"): task for task in seed[0]["tasks"]}
    missing = [name for name in _SEED_IPXE_BLOCK if name not in by_name]
    assert not missing, missing
    play = [
        {
            "name": "Run the seed iPXE block offline",
            "hosts": "localhost",
            "gather_facts": False,
            "vars": {
                "hw_collector_enabled": True,
                "airgap_payload_dir": str(payload),
            },
            "tasks": [by_name[name] for name in _SEED_IPXE_BLOCK],
        }
    ]
    path.write_text(
        yaml.safe_dump(play, sort_keys=False),
        encoding="utf-8",
    )


def _fixture_archive(payload: Path, version: str) -> dict[str, str]:
    import io
    import tarfile

    bodies = {
        "ipxeboot/i386/ipxe.pxe": b"btb-ipxe-pxe-fixture\n",
        "ipxeboot/x86_64/ipxe.efi": b"btb-ipxe-efi-full\n",
        "ipxeboot/x86_64/snponly.efi": b"btb-ipxe-efi-snponly\n",
    }
    archive = payload / "ipxe_binaries" / f"ipxeboot-{version}.tar.gz"
    archive.parent.mkdir(parents=True)
    with tarfile.open(archive, "w:gz") as tar:
        for name, body in bodies.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.mode = 0o644
            info.mtime = 0
            tar.addfile(info, io.BytesIO(body))
    archive.chmod(0o644)
    return {
        "archive": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "ipxe.pxe": hashlib.sha256(bodies["ipxeboot/i386/ipxe.pxe"]).hexdigest(),
        "full": hashlib.sha256(bodies["ipxeboot/x86_64/ipxe.efi"]).hexdigest(),
        "snponly": hashlib.sha256(bodies["ipxeboot/x86_64/snponly.efi"]).hexdigest(),
    }


def _run_offline_seed(
    play: Path,
    inventory: Path,
    payload: Path,
    checksums: dict[str, str],
    extra: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    env["ANSIBLE_ROLES_PATH"] = str(EDGE / "roles")
    # Nothing in this block may reach the network. A pre-staged archive
    # whose sha256 matches the pin must satisfy get_url locally.
    env["http_proxy"] = "http://127.0.0.1:9"
    env["https_proxy"] = "http://127.0.0.1:9"
    env["HTTP_PROXY"] = "http://127.0.0.1:9"
    env["HTTPS_PROXY"] = "http://127.0.0.1:9"
    env["no_proxy"] = ""
    env["NO_PROXY"] = ""
    command = [
        "ansible-playbook",
        "-i",
        str(inventory),
        "-c",
        "local",
        "-e",
        f"airgap_payload_dir={payload}",
        "-e",
        f"ipxe_archive_sha256={checksums['archive']}",
        "-e",
        f"ipxe_pxe_sha256={checksums['ipxe.pxe']}",
        "-e",
        f"ipxe_efi_full_sha256={checksums['full']}",
        "-e",
        f"ipxe_efi_snponly_sha256={checksums['snponly']}",
    ]
    if extra:
        command.extend(extra)
    command.append(str(play))
    return subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_seed_ipxe_block_is_offline_and_fails_closed(tmp_path: Path) -> None:
    """A pre-staged archive is reused, and a bad member pin stages nothing."""
    pins = _load(ROOT / "pins" / "versions.yml")
    payload = tmp_path / "payload"
    checksums = _fixture_archive(payload, pins["ipxe_version"])
    play = tmp_path / "seed-ipxe.yml"
    _offline_seed_play(play, payload)
    inventory = _inventory(tmp_path, ROOT / "pins" / "versions.yml")

    first = _run_offline_seed(play, inventory, payload, checksums)
    first_text = first.stdout + first.stderr
    assert first.returncode == 0, first_text
    staged_pxe = payload / "ipxe_binaries" / "ipxe.pxe"
    assert staged_pxe.read_bytes() == b"btb-ipxe-pxe-fixture\n"
    assert not (payload / "ipxe_binaries" / "ipxe.efi").exists()
    extracted = payload / "ipxe_binaries" / "ipxeboot"
    assert (extracted / "i386" / "ipxe.pxe").is_file()
    assert (extracted / "x86_64" / "ipxe.efi").read_bytes() == b"btb-ipxe-efi-full\n"
    assert (extracted / "x86_64" / "snponly.efi").read_bytes() == b"btb-ipxe-efi-snponly\n"

    second = _run_offline_seed(play, inventory, payload, checksums)
    second_text = second.stdout + second.stderr
    assert second.returncode == 0, second_text
    assert _recap_changed(second.stdout) == 0, second_text

    bad_payload = tmp_path / "bad-payload"
    bad_checksums = _fixture_archive(bad_payload, pins["ipxe_version"])
    bad_checksums["ipxe.pxe"] = "0" * 64
    bad = _run_offline_seed(play, inventory, bad_payload, bad_checksums)
    bad_text = bad.stdout + bad.stderr
    assert bad.returncode != 0, bad_text
    assert "sha256 does not match" in bad_text
    assert not (bad_payload / "ipxe_binaries" / "ipxe.pxe").exists()
    assert not (bad_payload / "ipxe_binaries" / "ipxe.efi").exists()


def test_edge_full_stages_the_member_from_a_default_seed(tmp_path: Path) -> None:
    """A default seed leaves both members. The edge full build copies full bytes.

    The seed does not set ipxe_efi_build. The edge inventory does.
    """
    pins = _load(ROOT / "pins" / "versions.yml")
    payload = tmp_path / "payload"
    checksums = _fixture_archive(payload, pins["ipxe_version"])
    versions = tmp_path / "versions.yml"
    text = (ROOT / "pins" / "versions.yml").read_text(encoding="utf-8")
    for key, digest in (
        ("ipxe_archive_sha256", checksums["archive"]),
        ("ipxe_pxe_sha256", checksums["ipxe.pxe"]),
        ("ipxe_efi_full_sha256", checksums["full"]),
        ("ipxe_efi_snponly_sha256", checksums["snponly"]),
    ):
        text = text.replace(pins[key], digest, 1)
    versions.write_text(text, encoding="utf-8")
    play = tmp_path / "seed-ipxe.yml"
    _offline_seed_play(play, payload)
    inventory = _inventory(tmp_path, versions)

    seeded = _run_offline_seed(play, inventory, payload, checksums)
    seeded_text = seeded.stdout + seeded.stderr
    assert seeded.returncode == 0, seeded_text
    binaries = payload / "ipxe_binaries"
    assert not (binaries / "ipxe.efi").exists()
    assert (binaries / "ipxeboot" / "x86_64" / "ipxe.efi").read_bytes() == b"btb-ipxe-efi-full\n"
    assert (binaries / "ipxeboot" / "x86_64" / "snponly.efi").read_bytes() == b"btb-ipxe-efi-snponly\n"

    tftp_root = tmp_path / "tftp"
    http_dir = tmp_path / "http"
    stage = tmp_path / "stage.yml"
    _stage_play(stage, binaries, tftp_root, http_dir, menu=False)
    staged = _run(
        stage,
        EDGE / "roles",
        inventory,
        ["-e", "ipxe_efi_build=full"],
    )
    staged_text = staged.stdout + staged.stderr
    assert staged.returncode == 0, staged_text
    assert (tftp_root / "ipxe.efi").read_bytes() == b"btb-ipxe-efi-full\n"
    assert hashlib.sha256((tftp_root / "ipxe.efi").read_bytes()).hexdigest() == checksums["full"]

    refused = tmp_path / "refused"
    _fixture_archive(refused, pins["ipxe_version"])
    bad = _run_offline_seed(
        play,
        inventory,
        refused,
        checksums,
        ["-e", "ipxe_efi_build=undionly"],
    )
    bad_text = bad.stdout + bad.stderr
    assert bad.returncode != 0, bad_text
    assert "must be full or snponly" in bad_text
    assert "undionly" in bad_text
    assert not (refused / "ipxe_binaries" / "ipxe.pxe").exists()


def _versions_for_builds(
    staged_versions: Path,
    pxe: bytes,
    full: bytes,
    snponly: bytes,
    dest: Path,
) -> Path:
    text = staged_versions.read_text(encoding="utf-8")
    pins = _load(staged_versions)
    replacements = {
        "ipxe_pxe_sha256": hashlib.sha256(pxe).hexdigest(),
        "ipxe_efi_full_sha256": hashlib.sha256(full).hexdigest(),
        "ipxe_efi_snponly_sha256": hashlib.sha256(snponly).hexdigest(),
    }
    for key, digest in replacements.items():
        assert pins[key] in text
        text = text.replace(pins[key], digest, 1)
    dest.write_text(text, encoding="utf-8")
    loaded = _load(dest)
    for key, digest in replacements.items():
        assert loaded[key] == digest
        assert loaded["openshift_pin_checksums"]["4.20.36"][key] == digest
    return dest


def test_ipxe_efi_build_stages_the_selected_bytes(staged, tmp_path: Path) -> None:
    """Each UEFI build copies its own bytes, and the default is snponly.

    tftp_ipxe_root is left unset so the files land in tftp_root.
    An unknown build and a pin mismatch create no ipxe.efi.
    A second run of each accepted build reports changed=0.
    """
    role_defaults = _load(staged["roles"] / "ocp_infra_tftp/defaults/main.yaml")
    spec = _load(staged["roles"] / "ocp_infra_tftp/meta/argument_specs.yaml")
    option = spec["argument_specs"]["main"]["options"]["ipxe_efi_build"]
    assert role_defaults["ipxe_efi_build"] == "snponly"
    assert role_defaults["tftp_ipxe_root"] == "{{ tftp_root }}"
    assert option["default"] == "snponly"
    assert option["choices"] == ["full", "snponly"]

    pxe = b"btb-ipxe-pxe-fixture\n"
    full = b"btb-ipxe-efi-full\n"
    snponly = b"btb-ipxe-efi-snponly\n"
    versions = _versions_for_builds(
        staged["versions"], pxe, full, snponly, tmp_path / "versions.yml"
    )
    loaded = _load(versions)

    def place(payload: Path, snp_body: bytes, full_body: bytes) -> None:
        payload.mkdir(parents=True, exist_ok=True)
        (payload / "ipxe.pxe").write_bytes(pxe)
        tree = payload / "ipxeboot" / "x86_64"
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "snponly.efi").write_bytes(snp_body)
        (tree / "ipxe.efi").write_bytes(full_body)

    def run(
        name: str,
        build: str | None,
        *,
        snp_body: bytes = snponly,
        full_body: bytes = full,
    ):
        work = tmp_path / name
        payload = work / "payload"
        place(payload, snp_body, full_body)
        tftp_root = work / "tftp"
        http_dir = work / "http"
        play = work / "stage.yml"
        _stage_play(play, payload, tftp_root, http_dir, follow_tftp_root=True)
        inventory = _inventory(work, versions)
        extra = ["-e", f"ipxe_efi_build={build}"] if build else None
        return _run(play, staged["roles"], inventory, extra), tftp_root, http_dir

    default = run("default-snponly", None)
    default_text = default[0].stdout + default[0].stderr
    assert default[0].returncode == 0, default_text
    assert (default[1] / "ipxe.efi").read_bytes() == snponly
    assert (default[2] / "ipxe.efi").read_bytes() == snponly
    assert hashlib.sha256((default[1] / "ipxe.efi").read_bytes()).hexdigest() == loaded["ipxe_efi_snponly_sha256"]
    again = run("default-snponly", None)
    again_text = again[0].stdout + again[0].stderr
    assert again[0].returncode == 0, again_text
    assert _recap_changed(again_text) == 0, again_text

    explicit = run("explicit-snponly", "snponly")
    explicit_text = explicit[0].stdout + explicit[0].stderr
    assert explicit[0].returncode == 0, explicit_text
    assert (explicit[1] / "ipxe.efi").read_bytes() == snponly
    assert hashlib.sha256((explicit[1] / "ipxe.efi").read_bytes()).hexdigest() == loaded["ipxe_efi_snponly_sha256"]

    selected = run("full", "full")
    selected_text = selected[0].stdout + selected[0].stderr
    assert selected[0].returncode == 0, selected_text
    assert (selected[1] / "ipxe.efi").read_bytes() == full
    assert hashlib.sha256((selected[1] / "ipxe.efi").read_bytes()).hexdigest() == loaded["ipxe_efi_full_sha256"]
    selected_again = run("full", "full")
    selected_again_text = selected_again[0].stdout + selected_again[0].stderr
    assert selected_again[0].returncode == 0, selected_again_text
    assert _recap_changed(selected_again_text) == 0, selected_again_text

    mismatched = run("default-rejects-full", None, snp_body=full)
    mismatched_text = mismatched[0].stdout + mismatched[0].stderr
    assert mismatched[0].returncode != 0, mismatched_text
    assert "pinned sha256" in mismatched_text
    assert not (mismatched[1] / "ipxe.efi").exists()

    refused = run("invalid", "undionly")
    refused_text = refused[0].stdout + refused[0].stderr
    assert refused[0].returncode != 0, refused_text
    assert "must be full or snponly" in refused_text
    assert not (refused[1] / "ipxe.efi").exists()


def test_ipxe_efi_build_switches_in_one_tree(staged, tmp_path: Path) -> None:
    """snponly, full, then snponly again share one TFTP root and HTTP dir."""
    pxe = b"btb-ipxe-pxe-fixture\n"
    full = b"btb-ipxe-efi-full\n"
    snponly = b"btb-ipxe-efi-snponly\n"
    versions = _versions_for_builds(
        staged["versions"], pxe, full, snponly, tmp_path / "versions.yml"
    )
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "ipxe.pxe").write_bytes(pxe)
    tree = payload / "ipxeboot" / "x86_64"
    tree.mkdir(parents=True)
    (tree / "snponly.efi").write_bytes(snponly)
    (tree / "ipxe.efi").write_bytes(full)
    tftp_root = tmp_path / "tftp"
    http_dir = tmp_path / "http"
    play = tmp_path / "stage.yml"
    _stage_play(play, payload, tftp_root, http_dir, menu=False)
    inventory = _inventory(tmp_path, versions)

    def once(build: str | None):
        extra = ["-e", f"ipxe_efi_build={build}"] if build else None
        result = _run(play, staged["roles"], inventory, extra)
        text = result.stdout + result.stderr
        assert result.returncode == 0, text
        return text

    def names(directory: Path) -> list[str]:
        return sorted(path.name for path in directory.iterdir())

    def expect(body: bytes) -> None:
        assert (tftp_root / "ipxe.efi").read_bytes() == body
        assert (http_dir / "ipxe.efi").read_bytes() == body
        assert (tftp_root / "ipxe.pxe").read_bytes() == pxe
        assert (http_dir / "ipxe.pxe").read_bytes() == pxe
        assert names(tftp_root) == ["ipxe.efi", "ipxe.pxe"]
        assert names(http_dir) == ["ipxe.efi", "ipxe.pxe"]

    first = once(None)
    expect(snponly)
    assert _recap_changed(first) > 0
    again = once(None)
    expect(snponly)
    assert _recap_changed(again) == 0, again
    switched = once("full")
    expect(full)
    assert _recap_changed(switched) > 0, switched
    held = once("full")
    expect(full)
    assert _recap_changed(held) == 0, held
    back = once("snponly")
    expect(snponly)
    assert _recap_changed(back) > 0, back


def test_secure_boot_is_a_firm_prerequisite() -> None:
    files = [
        EDGE / "roles/hw_discovery/README.md",
        EDGE / "roles/hw_discovery/OPERATIONS_GUIDE.md",
        ROOT / "SERVICES.md",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "Secure Boot must be off" in text
        assert "iPXE is unsigned and there is no shim" in text
        assert "Option: signed shim" not in text
        assert "open decision" not in text.lower()
