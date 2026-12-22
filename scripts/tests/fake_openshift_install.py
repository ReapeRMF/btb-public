"""Fake openshift-install-fips for the ocp_cluster_* install role tests.

install() writes an executable copy into a directory. The fake reads
control.json beside itself and appends each call to calls.log there.

control.json keys (all optional):
  wait_rc        list of exit codes, one per "agent wait-for" call, in order
                 (default 0 once the list is empty)
  wait_sleep     seconds each "agent wait-for" call sleeps before exiting
  reject         text; cluster-manifests fails when install-config.yaml
                 contains it
  image_fail     true; agent create image exits 1 before writing anything
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

SCRIPT = r'''
import hashlib, json, sys, time
from pathlib import Path

here = Path(__file__).resolve().parent
control_file = here / "control.json"
control = json.loads(control_file.read_text()) if control_file.exists() else {}
args = sys.argv[1:]
with (here / "calls.log").open("a") as log:
    log.write(" ".join(args) + "\n")

def opt(name):
    return args[args.index(name) + 1]

if args[:3] == ["agent", "create", "image"] or args[:3] == ["agent", "create", "cluster-manifests"]:
    d = Path(opt("--dir"))
    ic, ac = d / "install-config.yaml", d / "agent-config.yaml"
    if not (ic.exists() and ac.exists()):
        print("FATAL failed to fetch install-config/agent-config", file=sys.stderr)
        sys.exit(1)
    if args[2] == "image" and control.get("image_fail"):
        print("FATAL fake image build failure", file=sys.stderr)
        sys.exit(1)
    text = ic.read_text() + ac.read_text()
    if control.get("reject") and control["reject"] in ic.read_text():
        print("FATAL invalid install-config: " + control["reject"], file=sys.stderr)
        sys.exit(1)
    ic.unlink(); ac.unlink()
    (d / ".openshift_install_state.json").write_text("{}")
    if args[2] == "cluster-manifests":
        (d / "cluster-manifests").mkdir(exist_ok=True)
        (d / "cluster-manifests" / "agent-cluster-install.yaml").write_text("kind: AgentClusterInstall\n")
        sys.exit(0)
    (d / "agent.x86_64.iso").write_text("ISO " + hashlib.sha256(text.encode()).hexdigest() + "\n")
    auth = d / "auth"
    auth.mkdir(exist_ok=True)
    (auth / "kubeconfig").write_text(
        "apiVersion: v1\nclusters:\n- cluster:\n    server: https://api.ocp.example.test:6443\n"
        "  name: ocp\nkind: Config\n"
    )
    (auth / "kubeadmin-password").write_text("not-a-real-kubeadmin-password")
    (auth / "kubeconfig").chmod(0o640)
    (auth / "kubeadmin-password").chmod(0o640)
    sys.exit(0)

if args[:2] == ["agent", "wait-for"]:
    codes = control.get("wait_rc", [])
    rc = codes.pop(0) if codes else 0
    control["wait_rc"] = codes
    control_file.write_text(json.dumps(control))
    time.sleep(float(control.get("wait_sleep", 0)))
    print("INFO fake " + args[2] + " rc=" + str(rc), file=sys.stderr)
    sys.exit(rc)

print("fake openshift-install: unsupported " + " ".join(args), file=sys.stderr)
sys.exit(2)
'''


def install(directory: Path, name: str = "openshift-install-fips", control: dict | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!{sys.executable}\n" + SCRIPT, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if control is not None:
        (directory / "control.json").write_text(json.dumps(control), encoding="utf-8")
    return path


def calls(directory: Path) -> list[str]:
    log = directory / "calls.log"
    if not log.exists():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line]


if __name__ == "__main__":  # pragma: no cover
    install(Path(os.environ.get("FAKE_DIR", ".")))
