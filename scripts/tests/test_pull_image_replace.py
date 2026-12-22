"""Audit #5: a saved image archive is replaced only by a finished save."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLE = ROOT / "collections" / "drive_builder" / "roles" / "btb"
DIGEST = "sha256:" + "b" * 64
OLD_DIGEST = "sha256:" + "c" * 64
REF = "quay.io/example/app:1.0"
SAVE = "html/pub/images/example/app.tar"


def _tar(payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("manifest.json")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def _fixture(tmp_path: Path, podman_body: str) -> tuple[Path, Path, dict[str, str], Path]:
    btb_root = tmp_path / "repo"
    (btb_root / "scripts").mkdir(parents=True)
    for name in ("check_archives.py", "image_archive_stamp.py", "image_digest.py"):
        shutil.copy2(ROOT / "scripts" / name, btb_root / "scripts" / name)
    (btb_root / "manifest").mkdir()
    (btb_root / "manifest" / "image-digests.txt").write_text(f"{REF} {DIGEST}\n", encoding="utf-8")
    stage = btb_root / "cache" / "drive"
    archive = stage / SAVE
    archive.parent.mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "podman.log"
    podman = bindir / "podman"
    podman.write_text(
        "#!/bin/bash\n"
        f'echo "$*" >> {log}\n'
        + podman_body
        + "\n",
        encoding="utf-8",
    )
    podman.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    env["ANSIBLE_ROLES_PATH"] = str(ROLE.parent)
    play = tmp_path / "play.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "vars": {
                        "btb_root": str(btb_root),
                        "cache_dir": str(btb_root / "cache"),
                        "drive_stage": str(stage),
                        "pull_secret_file": str(tmp_path / "auth.json"),
                        "image": {
                            "name": "app",
                            "pull": REF,
                            "save": SAVE,
                            "tag_as": "localhost/example/app:1.0",
                            "auth": "none",
                        },
                    },
                    "tasks": [
                        {
                            "name": "Pull one image",
                            "ansible.builtin.include_role": {"name": "btb", "tasks_from": "pull_image.yml"},
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    return play, archive, env, log


def _play(play: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
        text=True,
        capture_output=True,
        check=False,
        env=env,
        cwd=play.parent,
    )


SAVE_OK = (
    'if [ "$1" = save ]; then\n'
    '  out=""; prev=""\n'
    '  for a in "$@"; do [ "$prev" = --output ] && out=$a; prev=$a; done\n'
    f'  python3 -c "import sys; open(sys.argv[1], \'wb\').write(open(sys.argv[2], \'rb\').read())" "$out" "$NEW_TAR"\n'
    "fi\n"
    "exit 0"
)


def test_failed_pull_keeps_the_old_archive_and_stamp(tmp_path: Path) -> None:
    play, archive, env, _log = _fixture(tmp_path, '[ "$1" = pull ] && { echo "unauthorized" >&2; exit 125; }\nexit 0')
    old = _tar(b"old")
    archive.write_bytes(old)
    stamp = Path(str(archive) + ".digest")
    stamp.write_text(f"registry {OLD_DIGEST}\narchive {hashlib.sha256(old).hexdigest()}\n", encoding="utf-8")
    before = stamp.read_text(encoding="utf-8")
    result = _play(play, env)
    assert result.returncode != 0, result.stdout
    assert archive.read_bytes() == old
    assert stamp.read_text(encoding="utf-8") == before
    assert not Path(str(archive) + ".partial").exists()


def test_successful_pull_replaces_the_archive_and_stamp(tmp_path: Path) -> None:
    play, archive, env, _log = _fixture(tmp_path, SAVE_OK)
    old = _tar(b"old")
    new = _tar(b"new image")
    new_tar = tmp_path / "new.tar"
    new_tar.write_bytes(new)
    env["NEW_TAR"] = str(new_tar)
    archive.write_bytes(old)
    Path(str(archive) + ".digest").write_text(
        f"registry {OLD_DIGEST}\narchive {hashlib.sha256(old).hexdigest()}\n", encoding="utf-8"
    )
    result = _play(play, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert archive.read_bytes() == new
    stamp = Path(str(archive) + ".digest").read_text(encoding="utf-8")
    assert stamp == f"registry {DIGEST}\narchive {hashlib.sha256(new).hexdigest()}\n"
    assert not Path(str(archive) + ".partial").exists()


def test_failed_save_keeps_the_old_archive(tmp_path: Path) -> None:
    body = (
        'if [ "$1" = save ]; then\n'
        '  out=""; prev=""\n'
        '  for a in "$@"; do [ "$prev" = --output ] && out=$a; prev=$a; done\n'
        '  printf "trunc" > "$out"; exit 1\n'
        "fi\nexit 0"
    )
    play, archive, env, _log = _fixture(tmp_path, body)
    old = _tar(b"old")
    archive.write_bytes(old)
    result = _play(play, env)
    assert result.returncode != 0
    assert archive.read_bytes() == old
    # The half-written save is left as .partial and dropped by the next run.
    partial = Path(str(archive) + ".partial")
    assert partial.exists()
    env_fail = dict(env)
    rerun = _play(play, env_fail)
    assert rerun.returncode != 0
    assert archive.read_bytes() == old


def test_reusable_archive_is_not_pulled_and_a_leftover_partial_is_dropped(tmp_path: Path) -> None:
    play, archive, env, log = _fixture(tmp_path, "exit 0")
    good = _tar(b"good")
    archive.write_bytes(good)
    Path(str(archive) + ".digest").write_text(
        f"registry {DIGEST}\narchive {hashlib.sha256(good).hexdigest()}\n", encoding="utf-8"
    )
    partial = Path(str(archive) + ".partial")
    partial.write_bytes(b"leftover")
    result = _play(play, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert archive.read_bytes() == good
    assert not partial.exists()
    assert not log.exists() or "pull" not in log.read_text(encoding="utf-8")


def test_no_task_removes_the_archive_before_a_new_save() -> None:
    tasks = yaml.safe_load((ROLE / "tasks" / "pull_image.yml").read_text(encoding="utf-8"))
    names = [task["name"] for task in tasks]
    pull = next(i for i, name in enumerate(names) if name.startswith("Pull the recorded digest"))
    for task in tasks[:pull]:
        module = task.get("ansible.builtin.file")
        if module and module.get("state") == "absent":
            path = str(module.get("path", ""))
            # Only the unfinished .partial and a short (unreadable) archive.
            assert path.endswith(".partial") or "short" in task["name"].lower(), task["name"]
    save = next(t for t in tasks if t["name"].startswith("Save the image archive"))
    assert save["ansible.builtin.command"]["argv"][-2].endswith(".partial")


def test_failed_pull_error_is_not_censored(tmp_path: Path) -> None:
    """Audit #6: the podman pull task is not no_log, so its error shows."""
    play, archive, env, _log = _fixture(tmp_path, '[ "$1" = pull ] && { echo "unauthorized: example" >&2; exit 125; }\nexit 0')
    archive.write_bytes(_tar(b"old"))
    result = _play(play, env)
    assert result.returncode != 0
    assert "unauthorized: example" in result.stdout
    assert "censored" not in result.stdout


def test_assemble_stage_copy_leaves_unfinished_saves_off_the_drive(tmp_path: Path) -> None:
    """A leftover <archive>.partial from an interrupted save stays on the builder."""
    import shlex
    import shutil

    if shutil.which("rsync") is None:
        pytest.skip("rsync is not installed")
    text = (ROOT / "scripts" / "assemble-drive.sh").read_text(encoding="utf-8")
    start = text.index('progress "Copying the stage onto $device. This is the long step."')
    block = text[text.index("rsync ", start):]
    block = block[:block.index('"$stage"/ "$mnt"/') + len('"$stage"/ "$mnt"/')]
    args = shlex.split(block.replace("\\\n", " "))
    stage = tmp_path / "stage"
    images = stage / "html" / "pub" / "images" / "ui"
    images.mkdir(parents=True)
    (images / "ui.tar").write_bytes(b"tar")
    (images / "ui.tar.partial").write_bytes(b"half a tar")
    dest = tmp_path / "mnt"
    dest.mkdir()
    args = [a.replace("$stage/", f"{stage}/").replace("$mnt/", f"{dest}/") for a in args]
    result = subprocess.run(args, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    copied = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert "html/pub/images/ui/ui.tar" in copied
    assert "html/pub/images/ui/ui.tar.partial" not in copied
