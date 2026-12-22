"""scripts/site-dir.sh: BTB_SITE_DIR, legacy in-repo site files, then site-example."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESOLVER = ROOT / "scripts" / "site-dir.sh"
SITE_ENV = ROOT / "scripts" / "site-env-path.sh"
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
MANIFEST = ROOT / "scripts" / "oemdrv-manifest.sh"
IGNORE = shutil.ignore_patterns(".git", "cache", "artifacts", "reference", "__pycache__")


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(ROOT, repo, ignore=IGNORE, symlinks=True)
    return repo


def _env(**updates: str) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("BTB_SITE_DIR", "BTB_SITE_WARNED", "BTB_INVENTORY"):
        env.pop(name, None)
    env.update(updates)
    return env


def _run(args: list[str], cwd: Path, **updates: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, cwd=cwd, env=_env(**updates), text=True, capture_output=True, check=False
    )


def _resolve(repo: Path, field: str = "source", **updates: str) -> subprocess.CompletedProcess[str]:
    return _run(["bash", str(repo / "scripts/site-dir.sh"), str(repo), field], repo, **updates)


def _overlay(tmp_path: Path, *, site_env: bool = True, inventory: bool = True) -> Path:
    site = tmp_path / "site"
    site.mkdir()
    if site_env:
        (site / "site.env").write_text(
            "NET_ADDRESS=198.51.100\nHOST_OCTET=10\nGATEWAY_OCTET=1\n"
            "DNS_OCTET=10\nVLAN_ID=1\nNETMASK=255.255.255.0\n"
            "HOSTNAME=edge.overlay.example\nDOMAIN=overlay.example\n",
            encoding="utf-8",
        )
    if inventory:
        shutil.copytree(ROOT / "site-example" / "inventory", site / "inventory")
    return site


def _legacy(repo: Path) -> None:
    (repo / "payload" / "site.env").write_text(
        "NET_ADDRESS=203.0.113\nHOST_OCTET=10\nGATEWAY_OCTET=1\n"
        "DNS_OCTET=10\nVLAN_ID=1\nNETMASK=255.255.255.0\n"
        "HOSTNAME=edge.legacy.example\nDOMAIN=legacy.example\n",
        encoding="utf-8",
    )


def _stage(repo: Path, dest: Path, **updates: str) -> subprocess.CompletedProcess[str]:
    return _run(["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(dest)], repo, **updates)


def _manifest(dest: Path) -> str:
    result = subprocess.run(
        ["bash", str(MANIFEST), str(dest)], text=True, capture_output=True, check=True
    )
    return result.stdout


# --- resolver order -------------------------------------------------------


def test_default_is_site_example_with_loud_warning(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    result = _resolve(repo)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "example"
    assert "example site, not a real site" in result.stderr
    assert str(repo / "site-example") in result.stderr
    assert _resolve(repo, "dir").stdout.strip() == str(repo / "site-example")


def test_legacy_site_env_wins_and_warns_deprecated_once(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _legacy(repo)
    result = _resolve(repo)
    assert result.stdout.strip() == "legacy"
    assert "deprecated" in result.stderr
    assert result.stderr.count("WARNING") == 1
    assert "example site" not in result.stderr
    site_env = _run(["bash", str(repo / "scripts/site-env-path.sh"), str(repo)], repo)
    assert site_env.stdout.strip() == str(repo / "payload" / "site.env")


def test_legacy_secrets_count_but_tracked_examples_do_not(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert _resolve(repo).stdout.strip() == "example"
    (repo / "secrets" / "pull-secret.json").write_text("{}", encoding="utf-8")
    assert _resolve(repo).stdout.strip() == "legacy"


def test_overlay_wins_over_legacy_and_example(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _legacy(repo)
    site = _overlay(tmp_path)
    result = _resolve(repo, BTB_SITE_DIR=str(site))
    assert result.stdout.strip() == "env"
    assert "deprecated" not in result.stderr
    assert "example site" not in result.stderr
    site_env = _run(
        ["bash", str(repo / "scripts/site-env-path.sh"), str(repo)], repo, BTB_SITE_DIR=str(site)
    )
    assert site_env.stdout.strip() == str(site / "site.env")
    assert _resolve(repo, "secrets", BTB_SITE_DIR=str(site)).stdout.strip() == str(site / "secrets")


def test_overlay_without_site_env_keeps_legacy_site_env(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _legacy(repo)
    site = _overlay(tmp_path, site_env=False)
    site_env = _run(
        ["bash", str(repo / "scripts/site-env-path.sh"), str(repo)], repo, BTB_SITE_DIR=str(site)
    )
    assert site_env.returncode == 0, site_env.stderr
    assert site_env.stdout.strip() == str(repo / "payload" / "site.env")


def test_invalid_site_dir_fails_with_plain_message(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    missing = str(tmp_path / "does-not-exist")
    for args in (
        ["bash", str(repo / "scripts/site-dir.sh"), str(repo)],
        ["bash", str(repo / "scripts/site-env-path.sh"), str(repo)],
        [str(repo / "btb"), "--syntax-check", "site.yml"],
        ["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(tmp_path / "out")],
    ):
        result = _run(args, repo, BTB_SITE_DIR=missing)
        assert result.returncode != 0, args
        assert f"BTB_SITE_DIR is set to '{missing}', which is not an existing directory." in result.stderr
    assert not (tmp_path / "out").exists()
    as_file = tmp_path / "a-file"
    as_file.write_text("x", encoding="utf-8")
    result = _resolve(repo, BTB_SITE_DIR=str(as_file))
    assert result.returncode != 0
    assert "is not an existing directory" in result.stderr


# --- btb --------------------------------------------------------------------


def test_btb_defaults_to_overlay_inventory(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    result = _run([str(repo / "btb"), "--syntax-check", "site.yml"], repo, BTB_SITE_DIR=str(site))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "not a real site" not in result.stderr


def test_btb_overlay_without_inventory_is_a_plain_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path, inventory=False)
    result = _run([str(repo / "btb"), "--syntax-check", "site.yml"], repo, BTB_SITE_DIR=str(site))
    assert result.returncode != 0
    assert "no inventory/hosts.yml" in result.stderr


def test_btb_explicit_inventory_still_wins_over_overlay(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path, inventory=False)
    result = _run(
        [str(repo / "btb"), "--syntax-check", "site.yml", "-i", "site-example/inventory/hosts.yml"],
        repo,
        BTB_SITE_DIR=str(site),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "fake example inventory" in result.stderr


def test_btb_passes_site_dir_to_plays(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    play = tmp_path / "show.yml"
    play.write_text(
        "---\n- hosts: localhost\n  gather_facts: false\n  tasks:\n"
        "    - ansible.builtin.debug:\n"
        "        msg: \"{{ btb_site_dir }}|{{ btb_site_source }}|{{ btb_site_secrets_dir }}|{{ pull_secret_file }}\"\n",
        encoding="utf-8",
    )
    result = _run([str(repo / "btb"), str(play)], repo, BTB_SITE_DIR=str(site))
    text = result.stdout + result.stderr
    assert result.returncode == 0, text
    assert f"{site}|env|{site}/secrets|{site}/secrets/pull-secret.json" in text


# --- staging ----------------------------------------------------------------


def test_staging_legacy_site_env_lands_on_the_payload(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _legacy(repo)
    dest = tmp_path / "staged"
    result = _stage(repo, dest)
    assert result.returncode == 0, result.stderr
    assert (dest / "site.env").read_bytes() == (repo / "payload" / "site.env").read_bytes()


def test_staging_example_warns_and_uses_site_example(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    dest = tmp_path / "staged"
    result = _stage(repo, dest)
    assert result.returncode == 0, result.stderr
    assert "example site, not a real site" in result.stderr
    assert (dest / "site.env").read_bytes() == (repo / "site-example" / "site.env").read_bytes()


def _overlay_cluster(site: Path) -> None:
    gv = site / "edge" / "group_vars" / "all"
    gv.mkdir(parents=True, exist_ok=True)
    (gv / "cluster.yml").write_text(
        "boot_drive_device: nvme0n1\n"
        "connections: []\n"
        "site_cluster:\n"
        "  api_ip: 221\n"
        "  apps_ip: 222\n"
        "  nodes: []\n"
        "site_dhcp_hosts: []\n",
        encoding="utf-8",
    )


def test_staging_overlay_edge_files_win_and_roles_are_copied(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    _overlay_cluster(site)
    (site / "edge" / "host_vars").mkdir(parents=True)
    (site / "edge" / "host_vars" / "edge.yaml").write_text("overlay_marker: true\n", encoding="utf-8")
    (site / "roles" / "overlay_role").mkdir(parents=True)
    (site / "roles" / "overlay_role" / "marker").write_text("x\n", encoding="utf-8")
    dest = tmp_path / "staged"
    result = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert result.returncode == 0, result.stderr
    assert (dest / "site.env").read_bytes() == (site / "site.env").read_bytes()
    assert (dest / "ansible" / "host_vars" / "edge.yaml").read_text(encoding="utf-8") == "overlay_marker: true\n"
    # Files the overlay does not ship stay as copied from the repo.
    assert (dest / "ansible" / "hosts.yml").read_bytes() == (
        repo / "collections" / "edge_host" / "hosts.yml"
    ).read_bytes()
    assert (dest / "ansible" / "roles" / "overlay_role" / "marker").is_file()


def test_staging_is_idempotent(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    _overlay_cluster(site)
    (site / "edge" / "hosts.yml").write_text("all:\n  hosts: {}\n", encoding="utf-8")
    for updates in ({}, {"BTB_SITE_DIR": str(site)}):
        dest = tmp_path / ("staged-" + ("overlay" if updates else "example"))
        first = _stage(repo, dest, **updates)
        assert first.returncode == 0, first.stderr
        before = _manifest(dest)
        second = _stage(repo, dest, **updates)
        assert second.returncode == 0, second.stderr
        assert _manifest(dest) == before


def test_staging_overlay_fails_when_cluster_yml_still_has_example_marker(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    dest = tmp_path / "staged"
    result = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert result.returncode != 0
    assert "btb_site_example_marker" in result.stderr


def test_staging_overlay_fails_when_overlay_copies_example_marker_verbatim(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    gv = site / "edge" / "group_vars" / "all"
    gv.mkdir(parents=True)
    shutil.copy2(repo / "site-example" / "edge" / "group_vars" / "all" / "cluster.yml", gv / "cluster.yml")
    dest = tmp_path / "staged"
    result = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert result.returncode != 0
    assert "btb_site_example_marker" in result.stderr


def test_staging_overlay_refresh_enforces_example_marker_check(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    dest = tmp_path / "staged"
    bad = _run(
        ["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(dest), "--refresh"],
        repo,
        BTB_SITE_DIR=str(site),
    )
    assert bad.returncode != 0
    assert "btb_site_example_marker" in bad.stderr
    _overlay_cluster(site)
    good = _run(
        ["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(dest), "--refresh"],
        repo,
        BTB_SITE_DIR=str(site),
    )
    assert good.returncode == 0, good.stderr


def test_staging_example_mode_allows_example_marker(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    dest = tmp_path / "staged"
    result = _stage(repo, dest)
    assert result.returncode == 0, result.stderr
    assert "example site, not a real site" in result.stderr
    staged_cluster = dest / "ansible" / "group_vars" / "all" / "cluster.yml"
    assert staged_cluster.is_file()
    assert "btb_site_example_marker: true" in staged_cluster.read_text(encoding="utf-8")


# --- review round 1 follow-ups (PR #60) -------------------------------------

LINK = "scripts/link-artifacts.sh"
AS_ROOT = ROOT / "scripts" / "as-root.sh"


def _artifacts_secret(repo: Path) -> None:
    (repo / "artifacts" / "secrets").mkdir(parents=True)
    (repo / "artifacts" / "secrets" / "pull-secret.json").write_text("{}", encoding="utf-8")


def test_link_artifacts_default_links_repo_secrets(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _artifacts_secret(repo)
    result = _run(["bash", str(repo / LINK)], repo)
    assert result.returncode == 0, result.stderr
    link = repo / "secrets" / "pull-secret.json"
    assert link.is_symlink()
    assert os.readlink(link) == "../artifacts/secrets/pull-secret.json"


def test_link_artifacts_uses_overlay_secrets_when_site_dir_set(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _artifacts_secret(repo)
    site = _overlay(tmp_path)
    result = _run(["bash", str(repo / LINK)], repo, BTB_SITE_DIR=str(site))
    assert result.returncode == 0, result.stderr
    link = site / "secrets" / "pull-secret.json"
    assert link.is_symlink()
    assert link.resolve() == (repo / "artifacts" / "secrets" / "pull-secret.json").resolve()
    assert not (repo / "secrets" / "pull-secret.json").exists()
    # The repo checkout is not turned into a legacy site by the fetch link.
    assert _resolve(repo).stdout.strip() == "example"
    # Idempotent: a second run leaves the same link.
    before = os.readlink(link)
    again = _run(["bash", str(repo / LINK)], repo, BTB_SITE_DIR=str(site))
    assert again.returncode == 0, again.stderr
    assert os.readlink(link) == before


def test_link_artifacts_moves_overlay_secret_into_artifacts(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    (site / "secrets").mkdir()
    (site / "secrets" / "pull-secret.json").write_text('{"overlay": true}', encoding="utf-8")
    result = _run(["bash", str(repo / LINK)], repo, BTB_SITE_DIR=str(site))
    assert result.returncode == 0, result.stderr
    assert (repo / "artifacts" / "secrets" / "pull-secret.json").read_text(encoding="utf-8") == '{"overlay": true}'
    assert (site / "secrets" / "pull-secret.json").is_symlink()
    assert not (repo / "secrets" / "pull-secret.json").exists()


def test_link_artifacts_invalid_site_dir_fails_plainly(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _artifacts_secret(repo)
    missing = str(tmp_path / "nope")
    result = _run(["bash", str(repo / LINK)], repo, BTB_SITE_DIR=missing)
    assert result.returncode != 0
    assert f"BTB_SITE_DIR is set to '{missing}', which is not an existing directory." in result.stderr
    assert not (repo / "secrets" / "pull-secret.json").exists()


def test_refresh_stages_overlay(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    (site / "edge" / "host_vars").mkdir(parents=True)
    (site / "edge" / "host_vars" / "edge.yaml").write_text("overlay_marker: true\n", encoding="utf-8")
    (site / "roles" / "overlay_role").mkdir(parents=True)
    (site / "roles" / "overlay_role" / "marker").write_text("x\n", encoding="utf-8")
    _overlay_cluster(site)
    dest = tmp_path / "staged"
    first = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert first.returncode == 0, first.stderr
    # Drop the overlay output, then refresh: the overlay is laid down again.
    (dest / "ansible" / "host_vars" / "edge.yaml").unlink()
    shutil.rmtree(dest / "ansible" / "roles" / "overlay_role")
    refreshed = _run(
        ["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(dest), "--refresh"],
        repo,
        BTB_SITE_DIR=str(site),
    )
    assert refreshed.returncode == 0, refreshed.stderr
    assert (dest / "ansible" / "host_vars" / "edge.yaml").read_text(encoding="utf-8") == "overlay_marker: true\n"
    assert (dest / "ansible" / "roles" / "overlay_role" / "marker").is_file()
    before = _manifest(dest)
    again = _run(
        ["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(dest), "--refresh"],
        repo,
        BTB_SITE_DIR=str(site),
    )
    assert again.returncode == 0, again.stderr
    assert _manifest(dest) == before


def test_as_root_forwards_site_dir_and_warned(tmp_path: Path) -> None:
    if os.getuid() == 0:
        import pytest

        pytest.skip("as-root.sh execs directly as root")
    # Fake sudo: accepts the -n true probe, clears the environment like
    # sudo/pkexec do, then runs the env(1) command as-root.sh passes.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    sudo = bin_dir / "sudo"
    sudo.write_text(
        "#!/bin/bash\n"
        '[ "$1" = -n ] && shift\n'
        'if [ "$1" = true ]; then exit 0; fi\n'
        'exec /usr/bin/env -i PATH="$PATH" "$@"\n',
        encoding="utf-8",
    )
    sudo.chmod(0o755)
    site = _overlay(tmp_path)
    env = _env(BTB_SITE_DIR=str(site), BTB_SITE_WARNED="1")
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    result = subprocess.run(
        ["bash", str(AS_ROOT), "/usr/bin/env"], env=env, text=True, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert f"BTB_SITE_DIR={site}" in result.stdout.splitlines()
    assert "BTB_SITE_WARNED=1" in result.stdout.splitlines()


def test_site_dir_with_spaces_and_relative_path(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    site = _overlay(tmp_path)
    _overlay_cluster(site)
    spaced = tmp_path / "my site dir"
    site.rename(spaced)
    for value in (str(spaced), os.path.relpath(spaced, repo)):
        result = _resolve(repo, "secrets", BTB_SITE_DIR=value)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == str(spaced / "secrets")
        btb = _run([str(repo / "btb"), "--syntax-check", "site.yml"], repo, BTB_SITE_DIR=value)
        assert btb.returncode == 0, btb.stdout + btb.stderr
        assert "not a real site" not in btb.stderr
        dest = tmp_path / ("staged-" + str(abs(hash(value))))
        staged = _stage(repo, dest, BTB_SITE_DIR=value)
        assert staged.returncode == 0, staged.stderr
        assert (dest / "site.env").read_bytes() == (spaced / "site.env").read_bytes()
        if not (repo / "artifacts").exists():
            _artifacts_secret(repo)
        linked = _run(["bash", str(repo / LINK)], repo, BTB_SITE_DIR=value)
        assert linked.returncode == 0, linked.stderr
        assert (spaced / "secrets" / "pull-secret.json").is_symlink()
        assert not (repo / "secrets" / "pull-secret.json").exists()
