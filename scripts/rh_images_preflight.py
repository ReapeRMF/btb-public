#!/usr/bin/env python3
"""Say whether every registry.redhat.io item is already staged and verified.

./btb calls this only when the pull secret has no registry.redhat.io entry
and the play needs fetch. It reads the same facts the btb role reads, so a
"verified" answer means the role would pull nothing from registry.redhat.io:

* each ``auth: redhat`` image in pins/catalog.yml: the archive exists, reads
  through to the end (check_archives.py), has a recorded digest in
  manifest/image-digests.txt (image_digest.py), and its ``.digest`` stamp
  matches that digest and the archive (image_archive_stamp.py);
* the oc-mirror imageset of each release: ``mirror_000001.tar`` exists in
  ``<drive_stage>/imageset/<version>`` and every ``mirror_*.tar`` there reads
  through to the end. The imageset reads the Red Hat operator index.

Anything else is named and counts as needing the login. An image with no
digest line is never trusted. Nothing here pulls or contacts a network. It
writes only the archive-check stamps under
``<cache_dir>/archive-checks/`` that the role's own check_archives writes (a
skip run writes up to nine). They are keyed by size and mtime and change no
result. Exit 0: all verified. Exit 1: a login is needed, or the answer
could not be worked out (the message says which). The message is one line.

Subcommands::

    rh_images_preflight.py probe-args ROOT
        Print the JSON for ``ansible localhost -m ansible.builtin.debug -a``.
        It asks the inventory for drive_stage and cache_dir only.
    rh_images_preflight.py check ROOT PROBE_OUTPUT_FILE
        Read what ansible printed for that probe and check the images.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_archives  # noqa: E402
import image_archive_stamp  # noqa: E402
import image_digest  # noqa: E402
import versions  # noqa: E402

REGISTRY = "registry.redhat.io"
IMAGESET_FIRST = "mirror_000001.tar"
IMAGESET_GLOB = "mirror_*.tar"


def load_pins(root: Path) -> tuple[dict, dict]:
    return (
        versions.load_yaml(root / "pins" / "versions.yml"),
        versions.load_yaml(root / "pins" / "catalog.yml"),
    )


def probe_args(root: Path) -> str:
    # Only the two paths come from the inventory. The releases and the image
    # versions come from pins/, exactly as the role gets them (versions.py).
    msg = {
        "drive_stage": "{{ drive_stage }}",
        "cache_dir": "{{ cache_dir }}",
    }
    return json.dumps({"msg": msg})


def parse_probe(text: str) -> dict:
    """ansible prints ``host | SUCCESS => {json}``. Return the msg object."""
    marker = text.find("=>")
    body = text[marker + 2 :] if marker != -1 else text
    msg = json.loads(body)["msg"]
    if not isinstance(msg, dict) or not msg.get("drive_stage") or not msg.get("cache_dir"):
        raise ValueError("drive_stage and cache_dir were not resolved")
    return msg


def quiet(call, *args):
    """Run a script function that prints and may SystemExit. Return (ok, why)."""
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            result = call(*args)
    except SystemExit as error:
        return False, str(error.code), None
    return True, out.getvalue().strip(), result


def archive_problem(archive: Path, stamp_dir: Path) -> str:
    """Same checks as pull_image.yml steps 1 and 2. Empty string is good."""
    if not archive.is_file() or archive.stat().st_size == 0:
        return "archive is missing"
    ok, text, _ = quiet(check_archives.check_one, archive, stamp_dir)
    if not ok or text.startswith("FAIL"):
        return "archive is short or unreadable"
    return ""


def image_problem(image: dict, drive_stage: Path, stamp_dir: Path, digests: Path) -> str:
    archive = drive_stage / image["save"]
    problem = archive_problem(archive, stamp_dir)
    if problem:
        return problem
    ok, text, digest = quiet(image_digest.lookup, digests, image["pull"])
    if not ok:
        return "no recorded digest, so it cannot be verified"
    ok, text, _ = quiet(image_archive_stamp.check, archive, digest)
    if not ok:
        return text
    return ""


def imageset_problem(version: str, drive_stage: Path, stamp_dir: Path) -> str:
    if not version or versions.is_latest(version):
        return "version is latest, so the staged archive cannot be found offline"
    folder = drive_stage / "imageset" / version
    first = folder / IMAGESET_FIRST
    if not first.is_file() or first.stat().st_size == 0:
        return f"{IMAGESET_FIRST} is missing"
    for archive in sorted(folder.glob(IMAGESET_GLOB)):
        problem = archive_problem(archive, stamp_dir)
        if problem:
            return f"{archive.name}: {problem}"
    return ""


def pinned_releases(root: Path) -> list[dict]:
    """The releases the role uses: pins/versions.yml, with latest resolved.

    This is the same resolution as versions.py, which the role runs. A
    ``latest`` release needs the network, and raises, so the caller treats it
    as "login needed".
    """
    pins = versions.load_yaml(root / "pins" / "versions.yml")
    catalog = versions.load_yaml(root / "pins" / "catalog.yml")
    releases = []
    for item in pins["openshift_releases"]:
        version = str(item["version"]).strip()
        rhcos = str(item["rhcos"]).strip()
        channel = str(item["channel"]).strip()
        if versions.is_latest(version) or versions.is_latest(rhcos):
            # Resolving latest contacts the mirror and can write a rendered
            # imageset file. Leave the version as it is: imageset_problem
            # names it, and it forces the login.
            releases.append({"version": "latest"})
            continue
        imageset = versions.imageset_for(version, channel, render=False)
        releases.append(versions.release_pair(version, rhcos, channel, imageset))
    return releases


def review(root: Path, probe: dict) -> tuple[int, list[tuple[str, str]]]:
    """Return (items checked, [(name, reason)] for each one that is not verified).

    Releases and image versions are read from pins/ (pins/versions.yml and
    pins/catalog.yml), the same files and code as the role, never from the
    inventory or from -e. Only drive_stage and cache_dir come from the probe.
    """
    pins, catalog = load_pins(root)
    drive_stage = Path(probe["drive_stage"])
    stamp_dir = Path(probe["cache_dir"]) / "archive-checks"
    digests = root / "manifest" / "image-digests.txt"
    needed: list[tuple[str, str]] = []
    checked = 0
    for item in catalog.get("container_pulls", []):
        if item.get("auth") != "redhat":
            continue
        image = versions.image_ref(item, pins)
        checked += 1
        problem = image_problem(image, drive_stage, stamp_dir, digests)
        if problem:
            needed.append((f"{image['name']} ({image['pull']})", problem))
    try:
        releases = pinned_releases(root)
    except (SystemExit, OSError) as error:
        checked += 1
        needed.append(
            (
                "oc-mirror imageset",
                "the pinned releases could not be resolved offline "
                f"({error.code if isinstance(error, SystemExit) else error})",
            )
        )
        return checked, needed
    for release in releases:
        checked += 1
        version = str(release.get("version", "")).strip()
        problem = imageset_problem(version, drive_stage, stamp_dir)
        if problem:
            needed.append((f"oc-mirror imageset {version or '(unset)'}", problem))
    return checked, needed


def message(checked: int, needed: list[tuple[str, str]]) -> str:
    if needed:
        listed = "; ".join(f"{name}: {why}" for name, why in needed)
        return f"registry.redhat.io login needed for: {listed}"
    return (
        f"registry.redhat.io login skipped: all {checked} Red Hat images "
        "are staged and verified"
    )


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "probe-args":
        print(probe_args(Path(argv[2])))
        return 0
    if len(argv) == 4 and argv[1] == "check":
        root = Path(argv[2])
        try:
            probe = parse_probe(Path(argv[3]).read_text())
            checked, needed = review(root, probe)
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"registry.redhat.io login needed: the images could not be checked ({error})")
            return 1
        print(message(checked, needed))
        return 1 if needed else 0
    print(__doc__.split("Subcommands::")[1].strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
