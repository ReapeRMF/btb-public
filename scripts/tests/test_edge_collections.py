"""Edge-used collections: one pin list, edge-compatible, and installed where used.

host_collections in pins/catalog.yml is the only collection pin list. The
kickstart edge installs every tarball the drive copies from it. The legacy
connected seed downloads the same list, and deploy_airgap_bastion.yml
installs it on genesis.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
# packaging is listed in scripts/tests/requirements.txt. CI does not
# install that file yet, so the pin is documentation only.
from packaging.specifiers import SpecifierSet
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
EDGE = ROOT / "collections" / "edge_host"
CATALOG = ROOT / "pins" / "catalog.yml"
REQUIREMENTS = EDGE / "requirements.yml"
SEED = EDGE / "playbooks" / "seed_airgap_bundle.yml"
DEPLOY = EDGE / "playbooks" / "deploy_airgap_bastion.yml"

# The RHEL 9.8 DVD ships ansible-core 2.14.18 (see the top-level README).
EDGE_ANSIBLE_CORE = Version("2.14.18")

# Staged for the drive, but no play or role in the repo calls it and no
# release supports ansible-core 2.14. Remove it from host_collections or
# the exception here when that changes. The tests below keep it honest.
KNOWN_UNUSED_INCOMPATIBLE = {"vmware.vmware"}

FQCN_KEY = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
# lookup('ns.name.plugin') and "| ns.name.filter" inside Jinja.
FQCN_JINJA = re.compile(
    r"""(?:lookup|query|q)\(\s*['"]([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)\.[a-z][a-z0-9_]*['"]"""
    r"""|\|\s*([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)\.[a-z][a-z0-9_]*"""
)
CORE = {"ansible.builtin", "ansible.legacy"}
DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _catalog() -> dict:
    return yaml.safe_load(CATALOG.read_text(encoding="utf-8"))


def _pins() -> dict[str, dict]:
    return {f"{i['namespace']}.{i['name']}": i for i in _catalog()["host_collections"]}


def _collect_keys(node, found: set[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and FQCN_KEY.match(key):
                found.add(".".join(key.split(".")[:2]))
            if key == "collections" and isinstance(value, list):
                for entry in value:
                    if isinstance(entry, str) and entry.count(".") == 1:
                        found.add(entry)
            _collect_keys(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_keys(item, found)


def _edge_used_collections() -> set[str]:
    """Every namespace.name an edge play or role calls, any namespace."""
    found: set[str] = set()
    for base in (EDGE / "playbooks", EDGE / "roles"):
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in {".yml", ".yaml", ".j2"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in FQCN_JINJA.finditer(text):
                found.add(match.group(1) or match.group(2))
            if path.suffix == ".j2" or "templates" in path.parts:
                continue
            for doc in yaml.safe_load_all(text):
                _collect_keys(doc, found)
    return found - CORE


def test_scan_finds_the_known_edge_collections() -> None:
    # Guards the scan itself: it must see a module key and a collection
    # outside the ansible/community/containers namespaces.
    used = _edge_used_collections()
    assert {"community.general", "ansible.posix", "kubernetes.core"} <= used
    assert "infra.quay_configuration" in used


def test_edge_used_collections_are_in_host_collections() -> None:
    pins = _pins()
    missing = _edge_used_collections() - set(pins)
    assert not missing, (
        "Edge-used collections missing from host_collections in "
        f"pins/catalog.yml (the kickstart and the seed would not stage them): "
        f"{sorted(missing)}"
    )


def test_there_is_one_collection_pin_list() -> None:
    assert "edge_collections" not in _catalog()


def test_host_collections_pins_are_complete() -> None:
    for fqcn, item in _pins().items():
        assert str(item["version"]), f"{fqcn} has no version"
        assert DIGEST.fullmatch(str(item["sha256"])), (
            f"{fqcn} sha256 is not a 64-character lower-case hex digest"
        )
        SpecifierSet(str(item["requires_ansible"]))


def test_pins_allow_the_edge_ansible_core() -> None:
    pins = _pins()
    used = _edge_used_collections()
    for fqcn, item in pins.items():
        allowed = EDGE_ANSIBLE_CORE in SpecifierSet(str(item["requires_ansible"]))
        if fqcn in KNOWN_UNUSED_INCOMPATIBLE:
            assert fqcn not in used, f"{fqcn} is now edge-used; pin a release that loads"
            assert not allowed, f"{fqcn} now allows {EDGE_ANSIBLE_CORE}; drop the exception"
            continue
        assert allowed, (
            f"{fqcn} {item['version']} requires Ansible {item['requires_ansible']}, "
            f"which excludes the edge ansible-core {EDGE_ANSIBLE_CORE}"
        )


def _collection_search_dirs() -> list[Path]:
    dirs = [Path.home() / ".ansible" / "collections", Path("/usr/share/ansible/collections")]
    for key in ("ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
        dirs += [Path(p) for p in os.environ.get(key, "").split(os.pathsep) if p]
    return dirs


def test_recorded_requires_ansible_matches_the_real_collection() -> None:
    # A recorded range could drift from the collection. Where the pinned
    # version is installed (CI installs requirements.yml), compare it
    # with the real meta/runtime.yml.
    checked = 0
    for fqcn, item in _pins().items():
        ns, name = fqcn.split(".")
        for base in _collection_search_dirs():
            root = base / "ansible_collections" / ns / name
            manifest = root / "MANIFEST.json"
            if not manifest.is_file():
                continue
            info = json.loads(manifest.read_text(encoding="utf-8"))["collection_info"]
            if str(info["version"]) != str(item["version"]):
                continue
            runtime = yaml.safe_load((root / "meta" / "runtime.yml").read_text(encoding="utf-8"))
            assert SpecifierSet(str(runtime["requires_ansible"])) == SpecifierSet(
                str(item["requires_ansible"])
            ), f"{fqcn} recorded requires_ansible differs from the collection"
            checked += 1
            break
    if not checked:
        pytest.skip("no pinned collection is installed here")


def test_requirements_yml_matches_host_collections() -> None:
    pins = _pins()
    requirements = yaml.safe_load(REQUIREMENTS.read_text(encoding="utf-8"))
    for item in requirements["collections"]:
        assert item["name"] in pins, f"{item['name']} is in requirements.yml but not host_collections"
        assert str(item["version"]) == str(pins[item["name"]]["version"]), (
            f"{item['name']} requirements.yml {item['version']} does not match "
            f"host_collections {pins[item['name']]['version']}"
        )


def test_the_kickstart_named_tarballs_stay_pinned() -> None:
    # payload/ks.cfg names these two files. Changing the pin without the
    # kickstart would stop the install.
    pins = _pins()
    assert pins["ansible.mysql"]["version"] == "4.2.1"
    assert pins["ansible.posix"]["version"] == "1.5.4"


def test_the_seed_reads_host_collections_and_checks_the_digest() -> None:
    seed = SEED.read_text(encoding="utf-8")
    assert "_seed_catalog.host_collections" in seed
    assert 'checksum: "sha256:{{ item.sha256 }}"' in seed
    assert "edge_collections" not in seed
    # The old unpinned download list must stay gone.
    assert "ansible-galaxy collection download" not in seed


def _tasks(path: Path) -> tuple[dict, dict[str, dict]]:
    play = yaml.safe_load(path.read_text(encoding="utf-8"))[0]
    return play, {t["name"]: t for t in play["tasks"]}


def _ansible(command: str) -> str:
    found = shutil.which(command)
    return found or str(Path(sys.executable).with_name(command))


def _run_play(tmp: Path, play: dict, extra: list[str], env_update: dict[str, str]):
    playbook = tmp / "play.yml"
    playbook.write_text(yaml.safe_dump([play]), encoding="utf-8")
    env = os.environ.copy()
    for key in ("ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
        env.pop(key, None)
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_PYTHON_INTERPRETER"] = sys.executable
    env.update(env_update)
    return subprocess.run(
        [_ansible("ansible-playbook"), "-i", "localhost,", "-c", "local", str(playbook), *extra],
        cwd=str(tmp),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _seed_play(tmp: Path, task_names: list[str], pins: list[dict]) -> dict:
    seed, tasks = _tasks(SEED)
    return {
        "hosts": "localhost",
        "gather_facts": False,
        "vars": {
            "_seed_catalog": {"host_collections": pins},
            "airgap_payload_dir": str(tmp / "payload"),
            "seed_galaxy_download_url": seed["vars"]["seed_galaxy_download_url"],
        },
        "tasks": [tasks[name] for name in task_names],
    }


ASSERT_TASK = "seed_Require pinned collection artifacts"
DOWNLOAD_TASK = "seed_Download the pinned collection tarballs"


def test_a_pin_without_a_digest_fails_with_the_friendly_message(tmp_path: Path) -> None:
    pin = {"namespace": "ns", "name": "col", "version": "1.0.0"}
    play = _seed_play(tmp_path, [ASSERT_TASK], [pin])
    result = _run_play(tmp_path, play, [], {})
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "missing a version or a 64-character sha256" in output
    assert "has no attribute" not in output


def _fake_galaxy(tmp: Path, content: bytes) -> tuple[Path, str]:
    galaxy = tmp / "galaxy"
    galaxy.mkdir()
    (galaxy / "ns-col-1.0.0.tar.gz").write_bytes(content)
    return galaxy, hashlib.sha256(content).hexdigest()


def _download(tmp: Path, galaxy: Path, sha256: str):
    pin = {"namespace": "ns", "name": "col", "version": "1.0.0", "sha256": sha256}
    play = _seed_play(tmp, [DOWNLOAD_TASK], [pin])
    play["vars"]["seed_galaxy_download_url"] = galaxy.as_uri()
    (tmp / "payload" / "ansible_collections").mkdir(parents=True)
    return _run_play(tmp, play, [], {})


def test_the_seed_downloads_a_tarball_with_the_pinned_digest(tmp_path: Path) -> None:
    galaxy, digest = _fake_galaxy(tmp_path, b"pinned tarball bytes")
    result = _download(tmp_path, galaxy, digest)
    assert result.returncode == 0, result.stdout + result.stderr
    staged = tmp_path / "payload" / "ansible_collections" / "ns-col-1.0.0.tar.gz"
    assert staged.read_bytes() == b"pinned tarball bytes"


def test_the_seed_fails_closed_on_a_digest_mismatch(tmp_path: Path) -> None:
    galaxy, _ = _fake_galaxy(tmp_path, b"tampered tarball bytes")
    result = _download(tmp_path, galaxy, "0" * 64)
    assert result.returncode != 0, result.stdout + result.stderr
    staged = tmp_path / "payload" / "ansible_collections" / "ns-col-1.0.0.tar.gz"
    assert not staged.exists()


def _mini_collection_tarball(tmp: Path) -> Path:
    src = tmp / "src" / "btbtest" / "mini"
    (src / "plugins" / "modules").mkdir(parents=True)
    (src / "galaxy.yml").write_text(
        "namespace: btbtest\nname: mini\nversion: 1.0.0\nreadme: README.md\n"
        "authors:\n  - example\n",
        encoding="utf-8",
    )
    (src / "README.md").write_text("Test collection.\n", encoding="utf-8")
    (src / "plugins" / "modules" / "hello.py").write_text(
        "DOCUMENTATION = '''\nmodule: hello\nshort_description: Test\n"
        "description: Test.\nauthor: example\noptions: {}\n'''\n",
        encoding="utf-8",
    )
    out = tmp / "payload" / "ansible_collections"
    out.mkdir(parents=True)
    built = subprocess.run(
        [_ansible("ansible-galaxy"), "collection", "build", str(src), "--output-path", str(out)],
        text=True,
        capture_output=True,
        check=False,
        env={**os.environ, "ANSIBLE_CONFIG": ""},
    )
    assert built.returncode == 0, built.stdout + built.stderr
    return out / "btbtest-mini-1.0.0.tar.gz"


DEPLOY_TASKS = [
    "Create the user collection directory before privilege escalation",
    "Find collection tarballs in the payload",
    "Install the payload collections with ansible-galaxy --offline",
]


def _deploy_install(tmp: Path, home: Path, extra: list[str], env_update: dict[str, str]):
    deploy, tasks = _tasks(DEPLOY)
    play = {
        "hosts": "localhost",
        "gather_facts": False,
        "vars": {
            "real_user_home": str(home),
            "airgap_payload_dir": str(tmp / "payload"),
            "airgap_collections_path": deploy["vars"]["airgap_collections_path"],
        },
        "tasks": [tasks[name] for name in DEPLOY_TASKS],
    }
    return _run_play(tmp, play, extra, {"HOME": str(home), **env_update})


def _doc_resolves(env_update: dict[str, str], cwd: Path) -> bool:
    env = os.environ.copy()
    for key in ("ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
        env.pop(key, None)
    env.update(env_update)
    found = subprocess.run(
        [_ansible("ansible-doc"), "-t", "module", "btbtest.mini.hello"],
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    return found.returncode == 0 and "btbtest.mini.hello" in found.stdout.lower()


def test_the_deploy_install_names_a_collections_path() -> None:
    _, tasks = _tasks(DEPLOY)
    argv = tasks["Install the payload collections with ansible-galaxy --offline"][
        "ansible.builtin.command"
    ]["argv"]
    assert "'-p', airgap_collections_path" in " ".join(argv.split())
    create = tasks["Create the user collection directory before privilege escalation"]
    assert create["ansible.builtin.file"]["path"] == "{{ airgap_collections_path }}"


def test_deploy_installs_where_the_default_config_looks(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _mini_collection_tarball(tmp_path)
    result = _deploy_install(tmp_path, home, [], {})
    assert result.returncode == 0, result.stdout + result.stderr
    assert (home / ".ansible" / "collections" / "ansible_collections" / "btbtest" / "mini").is_dir()
    assert _doc_resolves({"HOME": str(home)}, tmp_path)


def test_deploy_installs_where_the_edge_ansible_cfg_looks(tmp_path: Path) -> None:
    # The edge ansible.cfg sets collections_path = collections. Use a copy
    # of that file's setting and install with the documented override.
    cfg_text = (EDGE / "ansible.cfg").read_text(encoding="utf-8")
    assert re.search(r"^collections_path\s*=\s*collections\s*$", cfg_text, re.M)
    edge = tmp_path / "edge"
    edge.mkdir()
    (edge / "ansible.cfg").write_text("[defaults]\ncollections_path = collections\n", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    _mini_collection_tarball(tmp_path)
    result = _deploy_install(
        tmp_path, home, ["-e", f"airgap_collections_path={edge / 'collections'}"], {}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    cfg = {"ANSIBLE_CONFIG": str(edge / "ansible.cfg"), "HOME": str(home)}
    assert _doc_resolves(cfg, edge)
