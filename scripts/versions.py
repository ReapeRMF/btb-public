#!/usr/bin/env python3
"""Resolve versions.yml into the OpenShift/RHCOS pairs and image refs."""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ROOT / "pins" / "versions.yml"
CATALOG = ROOT / "pins" / "catalog.yml"
LIVE_ISO = re.compile(r"rhcos-(\d+\.\d+\.\d+)-x86_64-live(?:-iso)?\.x86_64\.iso$")
RELEASE_NAME = re.compile(r"^\d+\.\d+\.\d+$")


class NotFound(Exception):
    pass


def load_yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict):
        raise SystemExit(f"{path} must be a mapping")
    return data


def is_latest(value: str) -> bool:
    return value.strip().lower() == "latest"


def version_tuple(version: str) -> tuple[int, ...]:
    parts = version.split(".")
    if len(parts) < 2 or not all(part.isdigit() for part in parts[:3]):
        raise SystemExit(f"version must be x.y.z: {version}")
    return tuple(int(part) for part in parts[:3])


def minor(version: str) -> str:
    return ".".join(str(part) for part in version_tuple(version)[:2])


def fetch_text(url: str, limit: int = 1_000_000, accept: str | None = None) -> str:
    """Read a small published text file. Callers use this for version lookups."""
    headers = {"User-Agent": "build-the-builder"}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotFound(url) from None
        raise SystemExit(f"{url} returned HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise SystemExit(f"{url} could not be read: {exc.reason}") from None
    if len(body) > limit:
        raise SystemExit(f"{url} is too large for a version lookup")
    return body.decode()


def parse_openshift_release(text: str) -> str:
    for line in text.splitlines():
        if not line.strip().lower().startswith("name:"):
            continue
        value = line.split(":", 1)[1].strip()
        if RELEASE_NAME.fullmatch(value):
            return value
    raise SystemExit("release.txt has no Name: x.y.z line")


def openshift_channel_head(mirror: str, channel: str) -> str:
    url = f"{mirror}/clients/ocp/{channel}/release.txt"
    return parse_openshift_release(fetch_text(url))


def rhcos_filename(rhcos: str) -> str:
    if version_tuple(rhcos)[:2] >= (4, 20):
        return f"rhcos-{rhcos}-x86_64-live-iso.x86_64.iso"
    return f"rhcos-{rhcos}-x86_64-live.x86_64.iso"


def live_iso_versions(text: str) -> list[str]:
    found = []
    for line in text.splitlines():
        name = line.strip().split()[-1] if line.strip() else ""
        match = LIVE_ISO.search(name)
        if match:
            found.append(match.group(1))
    return found


def iso_listed(text: str, rhcos: str) -> bool:
    filename = rhcos_filename(rhcos)
    return any(line.strip().endswith(filename) for line in text.splitlines())


def choose_rhcos(ocp_version: str, listed: list[str]) -> str:
    ceiling = version_tuple(ocp_version)
    want = minor(ocp_version)
    eligible = [item for item in listed if minor(item) == want and version_tuple(item) <= ceiling]
    if not eligible:
        raise SystemExit(
            f"no RHCOS live ISO at or below OpenShift {ocp_version} in {listed or 'the checksum'}"
        )
    return max(eligible, key=version_tuple)


def rhcos_for(mirror: str, ocp_version: str) -> str:
    """The live ISO published for this OpenShift release."""
    minor_ver = minor(ocp_version)
    exact_url = f"{mirror}/dependencies/rhcos/{minor_ver}/{ocp_version}/sha256sum.txt"
    try:
        exact = fetch_text(exact_url)
    except NotFound:
        exact = ""
    if exact and iso_listed(exact, ocp_version):
        return ocp_version
    latest_url = f"{mirror}/dependencies/rhcos/{minor_ver}/latest/sha256sum.txt"
    try:
        listed = live_iso_versions(fetch_text(latest_url))
    except NotFound:
        raise SystemExit(f"no RHCOS checksum for {minor_ver}") from None
    return choose_rhcos(ocp_version, listed)


def check_imageset(path: Path, version: str, channel: str) -> None:
    if not path.is_file():
        raise SystemExit(f"missing imageset config {path}")
    data = load_yaml(path)
    channels = data["mirror"]["platform"]["channels"]
    if len(channels) != 1:
        raise SystemExit(f"{path} must name one channel")
    found = channels[0]
    if found["name"] != channel:
        raise SystemExit(f"{path} channel is {found['name']}, versions.yml says {channel}")
    if str(found["minVersion"]) != version or str(found["maxVersion"]) != version:
        raise SystemExit(f"{path} must set minVersion and maxVersion to {version}")
    token = f"v{minor(version)}"
    catalogs = [item["catalog"] for item in data["mirror"]["operators"]]
    tags = [catalog.rsplit(":", 1)[-1] for catalog in catalogs]
    if not tags or not all(tag == token for tag in tags):
        raise SystemExit(f"{path} operator catalogs must be tagged {token}")


def find_imageset_template(channel: str, want_minor: str) -> Path:
    matches = []
    for path in sorted((ROOT / "collections" / "drive_builder" / "roles" / "btb" / "files").glob("*/ocp-isc.yaml")):
        data = load_yaml(path)
        try:
            found = data["mirror"]["platform"]["channels"][0]
            tags = [item["catalog"].rsplit(":", 1)[-1] for item in data["mirror"]["operators"]]
        except (KeyError, IndexError, TypeError):
            continue
        if found.get("name") != channel or not tags or any(tag != f"v{want_minor}" for tag in tags):
            continue
        matches.append(path)
    if not matches:
        raise SystemExit(
            f"no imageset config for channel {channel}. Add collections/drive_builder/roles/btb/files/<version>/ocp-isc.yaml."
        )

    def sort_key(path: Path) -> tuple[int, ...]:
        name = path.parent.name
        if RELEASE_NAME.fullmatch(name):
            return version_tuple(name)
        return (0,)

    return max(matches, key=sort_key)


def imageset_for(version: str, channel: str, render: bool) -> str:
    exact = ROOT / "collections" / "drive_builder" / "roles" / "btb" / "files" / version / "ocp-isc.yaml"
    if exact.is_file():
        check_imageset(exact, version, channel)
        return f"collections/drive_builder/roles/btb/files/{version}/ocp-isc.yaml"
    if not render:
        raise SystemExit(f"missing imageset config {exact}")
    data = load_yaml(find_imageset_template(channel, minor(version)))
    row = data["mirror"]["platform"]["channels"][0]
    row["minVersion"] = version
    row["maxVersion"] = version
    dest = ROOT / "cache" / "imageset" / version / "ocp-isc.yaml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(yaml.safe_dump(data, sort_keys=False))
    check_imageset(dest, version, channel)
    return dest.relative_to(ROOT).as_posix()


def release_pair(version: str, rhcos: str, channel: str, imageset: str) -> dict:
    if minor(version) != minor(rhcos):
        raise SystemExit(
            f"OpenShift {version} must be paired with RHCOS from {minor(version)}, not {rhcos}"
        )
    filename = rhcos_filename(rhcos)
    path = f"dependencies/rhcos/{minor(version)}/{rhcos}"
    return {
        "version": version,
        "channel": channel,
        "rhcos": rhcos,
        "rhcos_path": path,
        "rhcos_file": filename,
        "rhcos_dest": f"html/pub/openshift-v4/x86_64/{path}/{filename}",
        "imageset": imageset,
    }


def concrete_release(release: dict, mirror: str) -> dict:
    version = str(release["version"]).strip()
    rhcos = str(release["rhcos"]).strip()
    channel = str(release["channel"]).strip()
    version_was_latest = is_latest(version)
    if version_was_latest:
        version = openshift_channel_head(mirror, channel)
        print(f"OpenShift {channel} latest is {version}", file=sys.stderr)
    if is_latest(rhcos):
        rhcos = rhcos_for(mirror, version)
        print(f"RHCOS for OpenShift {version} is {rhcos}", file=sys.stderr)
    imageset = imageset_for(version, channel, render=version_was_latest)
    return release_pair(version, rhcos, channel, imageset)


def image_ref(image: dict, versions: dict) -> dict:
    resolved = dict(image)
    if "version_key" not in image:
        return resolved
    version = str(versions[image["version_key"]]).strip()
    repository = image["repository"]
    resolved["pull"] = f"{repository}:{version}"
    if image.get("tag_as") == "latest":
        resolved["tag_as"] = f"{repository}:latest"
    else:
        resolved["tag_as"] = resolved["pull"]
    return resolved


def semaphore_sha256(version: str, filename: str) -> str:
    """GitHub publishes an asset digest. There is no sha256sum.txt for this RPM."""
    url = f"https://api.github.com/repos/semaphoreui/semaphore/releases/tags/{version}"
    payload = json.loads(fetch_text(url, accept="application/vnd.github+json"))
    for asset in payload.get("assets", []):
        if asset.get("name") != filename:
            continue
        digest = str(asset.get("digest") or "")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise SystemExit(f"{filename} has no sha256 digest in the GitHub release {version}")
        return digest.split(":", 1)[1]
    raise SystemExit(f"{filename} is not in the GitHub release {version}")


def semaphore(version: str) -> dict:
    plain = version[1:] if version.startswith("v") else version
    filename = f"semaphore_community_{plain}_linux_amd64.rpm"
    rel = f"semaphore/releases/download/{version}/{filename}"
    return {
        "url": f"https://github.com/semaphoreui/semaphore/releases/download/{version}/{filename}",
        "dest": f"html/pub/semaphoreui/{rel}",
        "sha256": semaphore_sha256(version, filename),
    }


def semaphore_latest() -> str:
    url = "https://api.github.com/repos/semaphoreui/semaphore/releases/latest"
    payload = json.loads(fetch_text(url, accept="application/vnd.github+json"))
    tag = str(payload.get("tag_name", "")).strip()
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        raise SystemExit(f"Semaphore latest release tag is {tag or 'empty'}")
    return tag


def check_rhel(value: str, catalog: dict) -> None:
    filename = catalog["rhel_dvd"]["filename"]
    value = value.strip()
    if is_latest(value):
        match = re.fullmatch(r"rhel-(.+)-x86_64-dvd\.iso", filename)
        if not match:
            raise SystemExit("rhel_version latest needs a catalog filename rhel-<version>-x86_64-dvd.iso")
        value = match.group(1)
    page = catalog["rhel_dvd"]["download_page"]
    if filename != f"rhel-{value}-x86_64-dvd.iso" or value not in page:
        raise SystemExit(f"rhel_dvd in catalog.yml must match rhel_version {value}")


def resolve(root: Path | None = None) -> dict:
    versions = load_yaml(VERSIONS)
    catalog = load_yaml(CATALOG)
    mirror = catalog["openshift_mirror"]
    releases = [concrete_release(item, mirror) for item in versions["openshift_releases"]]
    if not releases:
        raise SystemExit("versions.yml needs at least one OpenShift release")
    check_rhel(str(versions["rhel_version"]), catalog)
    semaphore_version = str(versions["semaphore_version"]).strip()
    if is_latest(semaphore_version):
        semaphore_version = semaphore_latest()
        versions["semaphore_version"] = semaphore_version
        print(f"Semaphore latest is {semaphore_version}", file=sys.stderr)
    return {
        "releases": releases,
        "container_pulls": [
            image_ref(item, versions) for item in catalog["container_pulls"]
        ],
        "semaphore": semaphore(semaphore_version),
    }


def pinned_releases() -> list[str]:
    """Pinned OpenShift versions from versions.yml, without the network.

    Assemble runs offline, so it cannot resolve "latest". A latest pin is
    refused here with a message.
    """
    versions = load_yaml(VERSIONS)
    found = []
    for item in versions.get("openshift_releases") or []:
        version = str(item.get("version", "")).strip()
        if not version or is_latest(version):
            raise SystemExit(
                "versions.yml pins an OpenShift release as latest. Assemble runs "
                "offline and needs the concrete version that fetch staged."
            )
        found.append(version)
    if not found:
        raise SystemExit("versions.yml needs at least one OpenShift release")
    return found


def main() -> int:
    if sys.argv[1:] == ["--pinned-releases"]:
        json.dump(pinned_releases(), sys.stdout)
        sys.stdout.write("\n")
        return 0
    if sys.argv[1:]:
        raise SystemExit("usage: versions.py [--pinned-releases]")
    json.dump(resolve(), sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
