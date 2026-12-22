#!/usr/bin/env python3
"""Prove the catalog URLs exist. Do not download image layers or RPM bodies."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import versions as version_rules

CATALOG = ROOT / "pins" / "catalog.yml"
UPSTREAM = ROOT / "manifest" / "upstream"
DIGESTS = ROOT / "manifest" / "image-digests.txt"
PULL_SECRET = ROOT / "secrets" / "pull-secret.json"

REQUIRED_OK = []
FAILURES = []


def redact(text: str) -> str:
    text = re.sub(
        r"(?i)(authorization|bearer|token|password|secret|auth)([=: ])\S+",
        r"\1\2<redacted>",
        text,
    )
    return text[:400]


def record(ok: bool, name: str, detail: str) -> None:
    line = f"{'OK' if ok else 'FAIL'}  {name}  {detail}"
    print(line)
    if ok:
        REQUIRED_OK.append(name)
    else:
        FAILURES.append(line)


def fetch(url: str, range_request: bool) -> tuple[int, bytes, str]:
    """Return HTTP status and a small body. CDN calls trust the entitlement CA."""
    command = [
        "curl",
        "-sS",
        "-L",
        "--max-time",
        "60",
        "-A",
        "build-the-builder-link-test",
        "-w",
        "\n%{http_code}",
    ]
    if "cdn.redhat.com" in url:
        command.extend(["--cacert", "/etc/rhsm/ca/redhat-uep.pem"])
    if range_request:
        command.extend(["-H", "Range: bytes=0-0", "-r", "0-0"])
    command.append(url)
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=70,
        )
    except subprocess.TimeoutExpired:
        return 0, b"", url
    if completed.returncode != 0 and not completed.stdout:
        return 0, redact(completed.stderr.decode(errors="replace")).encode(), url
    output = completed.stdout
    if b"\n" not in output:
        return 0, output[:500], url
    body, status_text = output.rsplit(b"\n", 1)
    try:
        status = int(status_text.strip() or b"0")
    except ValueError:
        status = 0
    return status, body[:2_000_000], url


def check_public_object(name: str, url: str) -> bool:
    status, _body, _final = fetch(url, range_request=True)
    ok = status in (200, 206)
    record(ok, name, f"HTTP {status} {url}")
    return ok


def check_release_pair(mirror: str, release: dict, client_files: list[str]) -> None:
    """Clients and the RHCOS live ISO for one release. The pair fails if either side fails."""
    version = release["version"]
    rhcos = release["rhcos"]
    missing = []
    client_base = f"{mirror}/clients/ocp/{version}"
    save_signed_checksum(f"openshift-{version}-sha256sum.txt", f"{client_base}/sha256sum.txt")
    for filename in client_files:
        dest = f"html/pub/openshift-v4/x86_64/clients/ocp/{version}/{filename}"
        if not check_public_object(dest, f"{client_base}/{filename}"):
            missing.append(filename)
    rhcos_base = f"{mirror}/{release['rhcos_path']}"
    save_signed_checksum(f"rhcos-{rhcos}-sha256sum.txt", f"{rhcos_base}/sha256sum.txt")
    if not check_public_object(release["rhcos_dest"], f"{rhcos_base}/{release['rhcos_file']}"):
        missing.append(release["rhcos_file"])
    detail = "clients and live ISO" if not missing else "missing " + ", ".join(missing)
    record(not missing, f"OpenShift {version} with RHCOS {rhcos}", detail)


def check_auth_object(name: str, url: str) -> None:
    status, _body, _final = fetch(url, range_request=True)
    # 401 and 403 mean the path exists and the CDN wants a subscription.
    record(status in (200, 206, 401, 403), name, f"HTTP {status} {url}")


def save_signed_checksum(name: str, url: str) -> None:
    """Save sha256sum.txt and verify its signed .gpg message."""
    status, body, _final = fetch(url, range_request=False)
    if status != 200:
        record(False, name, f"HTTP {status} {url}")
        return
    gpg_status, gpg_body, _final = fetch(url + ".gpg", range_request=False)
    if gpg_status != 200 or not gpg_body:
        record(False, name + ".gpg", f"HTTP {gpg_status} {url}.gpg")
        return
    UPSTREAM.mkdir(parents=True, exist_ok=True)
    dest = UPSTREAM / name
    signed = UPSTREAM / (name + ".gpg")
    dest.write_bytes(body)
    signed.write_bytes(gpg_body)
    key = ROOT / "collections/drive_builder/roles/btb/files/keys/redhat-release-2.asc"
    completed = subprocess.run(
        [str(ROOT / "scripts/verify-signed-checksum.sh"), str(key), str(signed), str(dest)],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "signature check failed").strip().splitlines()
        record(False, name, detail[-1] if detail else "signature check failed")
        return
    record(len(body) > 40, name, f"signed checksum verified ({len(body)} bytes)")


def skopeo_inspect(ref: str, auth: str) -> tuple[bool, str]:
    command = ["skopeo", "inspect", "--no-tags"]
    if auth == "redhat" and PULL_SECRET.is_file():
        command.extend(["--authfile", str(PULL_SECRET)])
    command.append(f"docker://{ref}")
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return False, "skopeo timed out"
    if completed.returncode != 0:
        err_lines = (completed.stderr or completed.stdout or "").strip().splitlines()
        detail = redact(err_lines[-1]) if err_lines else f"exit {completed.returncode}"
        return False, detail
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return False, "inspect did not return JSON"
    digest = data.get("Digest", "")
    if not digest.startswith("sha256:"):
        return False, "no digest"
    return True, digest


def confirm_redhat_tag(ref: str) -> tuple[bool, str]:
    """registry.access.redhat.com names a registry.redhat.io tag even when it refuses the pull."""
    public = "registry.access.redhat.com/" + ref.split("/", 1)[1]
    command = ["skopeo", "inspect", "--no-tags", f"docker://{public}"]
    completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    err = completed.stderr or ""
    if "only available on registry.redhat.io" in err or "requires terms acceptance" in err:
        return True, "tag exists; registry.redhat.io requires a Customer Portal login"
    if completed.returncode == 0:
        data = json.loads(completed.stdout)
        return True, data.get("Digest", "manifest read")
    last = err.strip().splitlines()[-1] if err.strip() else f"exit {completed.returncode}"
    return False, redact(last)


def check_image(name: str, ref: str, auth: str) -> str | None:
    if auth == "ironbank":
        # Reachability only. The OpenShift pull secret is not an Iron Bank login.
        host = ref.split("/")[0]
        status, _body, _final = fetch(f"https://{host}/v2/", range_request=False)
        record(status in (200, 401, 403), name, f"registry HTTP {status} (Iron Bank login still required)")
        return None
    ok, detail = skopeo_inspect(ref, auth)
    if ok:
        record(True, name, f"{ref} {detail}")
        return detail
    if auth == "redhat" and ref.startswith("registry.redhat.io/"):
        exists, why = confirm_redhat_tag(ref)
        record(exists, name, f"{ref} {why}")
        if "invalid username/password" in detail or "unauthorized" in detail:
            check_image.secret_rejected = True
        return None
    record(False, name, f"{ref} {detail}")
    return None


check_image.secret_rejected = False


def galaxy_version(item: dict) -> None:
    url = (
        "https://galaxy.ansible.com/api/v3/plugin/ansible/content/"
        f"published/collections/index/{item['namespace']}/{item['name']}/"
        f"versions/{item['version']}/"
    )
    status, body, _final = fetch(url, range_request=False)
    name = f"galaxy {item['namespace']}.{item['name']}:{item['version']}"
    if status != 200:
        record(False, name, f"HTTP {status}")
        return
    try:
        payload = json.loads(body.decode())
    except json.JSONDecodeError:
        record(False, name, "response was not JSON")
        return
    version = payload.get("version")
    record(version == item["version"], name, f"version {version}")


def main() -> int:
    catalog = yaml.safe_load(CATALOG.read_text())
    resolved = version_rules.resolve()
    mirror = catalog["openshift_mirror"]
    digests = []

    page = catalog["rhel_dvd"]["download_page"]
    status, _body, _final = fetch(page, range_request=False)
    record(status in (200, 301, 302, 401, 403), "rhel dvd download page", f"HTTP {status}")

    for repo in catalog["yum_repos"]:
        url = repo["baseurl"].rstrip("/") + "/repodata/repomd.xml"
        if repo["auth"] == "none":
            check_public_object(f"repomd {repo['id']}", url)
        else:
            check_auth_object(f"repomd {repo['id']}", url)

    check_public_object("semaphore rpm", resolved["semaphore"]["url"])

    for release in resolved["releases"]:
        check_release_pair(mirror, release, catalog["openshift_client_files"])

    status, _body, _final = fetch(catalog["quay_configuration_git"], range_request=False)
    record(status == 200, "quay_configuration git", f"HTTP {status}")

    for item in catalog["host_collections"]:
        galaxy_version(item)

    seen = set()
    for image in resolved["container_pulls"] + [
        {"name": f"base {item['pull']}", "pull": item["pull"], "auth": item["auth"]}
        for item in catalog["build_bases"]
    ]:
        ref = image["pull"]
        if ref in seen:
            continue
        seen.add(ref)
        digest = check_image(image["name"], ref, image["auth"])
        if digest:
            digests.append(f"{ref} {digest}")

    if check_image.secret_rejected:
        record(
            False,
            "registry.redhat.io credentials",
            "secrets/pull-secret.json was rejected. Quay, Clair, Redis, and PostgreSQL need a current Customer Portal login.",
        )

    if digests:
        DIGESTS.write_text("\n".join(digests) + "\n")
        print(f"Wrote {DIGESTS.relative_to(ROOT)}")

    print(f"\n{len(REQUIRED_OK)} passed, {len(FAILURES)} failed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
