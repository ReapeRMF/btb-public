#!/usr/bin/env python3
"""A fake `oc` for the ocp_cluster_admin_user tests.

It keeps a tiny cluster in the JSON file named by OC_STUB_STATE and appends one
line per call to OC_STUB_LOG. It implements only the calls the role makes. It
checks passwords with the same bcrypt routine as htpasswd_stub.py, so a login
succeeds only when the stored hash, the identity provider and the password agree.
"""
import base64
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocp_bcrypt_compat as bcrypt_compat  # noqa: E402
import json
import os
import sys

STATE = os.environ["OC_STUB_STATE"]
LOG = os.environ["OC_STUB_LOG"]
CONFIG_PATH_FLAGS = ("--kubeconfig",)


def load():
    with open(STATE, encoding="utf-8") as handle:
        return json.load(handle)


def save(state):
    with open(STATE, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def fail(message, code=1):
    sys.stderr.write(message + "\n")
    sys.exit(code)


MISSING = object()


def decode(token):
    return token.replace("~1", "/").replace("~0", "~")


def resolve(doc, parts):
    """(container, key) of a JSON pointer, or None when the path does not exist."""
    node = doc
    for part in parts[:-1]:
        if isinstance(node, list):
            if not part.isdigit() or int(part) >= len(node):
                return None
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    if not parts:
        return None
    return node, parts[-1]


def read_at(container, key):
    if isinstance(container, list):
        if key.isdigit() and int(key) < len(container):
            return container[int(key)]
        return MISSING
    return container.get(key, MISSING) if isinstance(container, dict) else MISSING


def apply_patch(doc, ops):
    """RFC 6902 subset the role uses: test, add, replace. Works on a copy of doc.

    Every op is validated before anything is written, so a failed test leaves
    the document unchanged, as on the API server.
    """
    work = copy.deepcopy(doc)
    for op in ops:
        parts = [decode(p) for p in op["path"].split("/")[1:]] if op["path"] else []
        found = resolve(work, parts)
        if found is None:
            fail("the server rejected the patch: path %s not found" % op["path"], 1)
        container, last = found
        kind = op["op"]
        if kind == "test":
            if read_at(container, last) != op["value"]:
                fail("the server rejected the patch: test failed at " + op["path"], 1)
        elif kind == "add":
            if isinstance(container, list):
                if last == "-":
                    container.append(op["value"])
                elif last.isdigit() and int(last) <= len(container):
                    container.insert(int(last), op["value"])
                else:
                    fail("the server rejected the patch: bad index", 1)
            elif isinstance(container, dict):
                container[last] = op["value"]
            else:
                fail("the server rejected the patch: cannot add", 1)
        elif kind == "replace":
            if read_at(container, last) is MISSING:
                fail("the server rejected the patch: no such path " + op["path"], 1)
            if isinstance(container, list):
                container[int(last)] = op["value"]
            else:
                container[last] = op["value"]
        else:
            fail("unsupported op " + kind)
    return work


def bump(state, obj):
    """Give the stored object a new resourceVersion after a write."""
    counter = state.get("rv_counter", 100) + 1
    state["rv_counter"] = counter
    obj.setdefault("metadata", {})["resourceVersion"] = str(counter)


def flag(args, name):
    if name in args:
        return args[args.index(name) + 1]
    return None


def secret_line(state):
    secret = state["secrets"].get("htpass-secret-ocpadmin")
    if not secret:
        return ""
    return base64.b64decode(secret["data"]["htpasswd"]).decode()


def touch_auth(state):
    # The operator rolls oauth-openshift after a secret or provider change.
    state["operator"]["progressing_polls"] = state["operator"].get("rollout_polls", 2)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--request-timeout")]
    stdin = "" if sys.stdin.isatty() else sys.stdin.read()
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\n")
    state = load()
    cmd = args[0]

    if cmd == "get" and args[1] == "clusteroperator":
        op = state["operator"]
        if op.get("unavailable_polls", 0) > 0:
            op["unavailable_polls"] -= 1
            save(state)
            print("Available=False\nProgressing=False\nDegraded=False")
            return
        progressing = op.get("progressing_polls", 0) > 0
        if progressing:
            op["progressing_polls"] -= 1
        save(state)
        print("Available=True")
        print("Progressing=%s" % ("True" if progressing else "False"))
        print("Degraded=False")
        return

    if cmd == "get" and args[1] == "secret":
        secret = state["secrets"].get(args[2])
        if secret:
            if "resourceVersion" not in secret.setdefault("metadata", {}):
                bump(state, secret)
                save(state)
            print(json.dumps(secret))
        return

    if cmd == "get" and args[1] == "oauth":
        print(json.dumps(state["oauth"]))
        return

    if cmd == "get" and args[1] == "clusterrolebinding":
        crb = state["crbs"].get(args[2])
        if crb:
            print(json.dumps(crb))
        return

    if cmd == "get" and args[1] == "configmap":
        print(state["ingress_ca"], end="")
        return

    if cmd in ("create", "replace") and args[1:3] == ["-f", "-"]:
        obj = json.loads(stdin)
        table = "secrets" if obj["kind"] == "Secret" else "crbs"
        name = obj["metadata"]["name"]
        if cmd == "create" and name in state[table]:
            fail('Error from server (AlreadyExists): "%s" already exists' % name)
        if cmd == "replace" and name not in state[table]:
            fail('Error from server (NotFound): "%s" not found' % name)
        if cmd == "replace":
            # A real API server refuses an update without metadata.resourceVersion,
            # and refuses a stale one.
            sent = (obj.get("metadata") or {}).get("resourceVersion")
            stored = (state[table][name].get("metadata") or {}).get("resourceVersion")
            if not sent:
                fail(
                    'Error from server (Conflict): Operation cannot be fulfilled on %s "%s": '
                    "metadata.resourceVersion: Invalid value: 0x0: must be specified for an update" % (obj["kind"].lower(), name),
                    1,
                )
            if sent != stored:
                fail(
                    'Error from server (Conflict): Operation cannot be fulfilled on %s "%s": '
                    "the object has been modified" % (obj["kind"].lower(), name),
                    1,
                )
        state[table][name] = obj
        bump(state, state[table][name])
        state["mutations"] += 1
        if obj["kind"] == "Secret":
            touch_auth(state)
        save(state)
        print("%s/%s %sd" % (obj["kind"].lower(), name, cmd))
        return

    if cmd == "patch":
        kind, name = args[1], args[2]
        ops = json.loads(flag(args, "-p"))
        if kind == "oauth":
            state["oauth"] = apply_patch(state["oauth"], ops)
            bump(state, state["oauth"])
            touch_auth(state)
        elif kind == "clusterrolebinding":
            state["crbs"][name] = apply_patch(state["crbs"][name], ops)
            bump(state, state["crbs"][name])
        else:
            fail("unsupported patch target " + kind)
        state["mutations"] += 1
        save(state)
        print("%s/%s patched" % (kind, name))
        return

    if cmd == "whoami" and "--show-server" in args:
        print(state["server"])
        return

    if cmd == "whoami" and "--show-console" in args:
        if state.get("console"):
            print(state["console"])
            return
        fail("no console", 1)

    if cmd == "config" and args[1] == "view":
        print(state["api_ca_b64"], end="")
        return

    if cmd == "login":
        server = args[1]
        user = flag(args, "-u")
        kubeconfig = flag(args, "--kubeconfig")
        if "-p" in args or "--password" in args:
            fail("password must not be on the command line", 2)
        if state.get("login_failures", 0) > 0:
            state["login_failures"] -= 1
            save(state)
            fail("error: the server is currently unable to handle the request", 1)
        if "--certificate-authority" in args:
            ca = flag(args, "--certificate-authority")
            with open(ca, encoding="utf-8") as handle:
                bundle = handle.read()
            if state["ingress_ca"].strip() not in bundle or state["api_ca_text"].strip() not in bundle:
                fail("x509: certificate signed by unknown authority", 1)
        elif "--insecure-skip-tls-verify=true" not in args:
            fail("x509: no CA given", 1)
        password = stdin.split("\n", 1)[0]
        providers = state["oauth"].get("spec", {}).get("identityProviders", []) or []
        wired = any(
            p.get("type") == "HTPasswd" and p["htpasswd"]["fileData"]["name"] == "htpass-secret-ocpadmin"
            for p in providers
        )
        line = secret_line(state)
        name, _, hashed = line.strip().partition(":")
        if not (wired and name == user and hashed and bcrypt_compat.verify_password(password, hashed)):
            fail("Login failed (401 Unauthorized)", 1)
        with open(kubeconfig, "w", encoding="utf-8") as handle:
            handle.write("user=%s server=%s\n" % (user, server))
        print("Login successful.")
        return

    if cmd == "auth" and args[1] == "can-i":
        kubeconfig = flag(args, "--kubeconfig")
        with open(kubeconfig, encoding="utf-8") as handle:
            user = handle.read().split()[0].split("=")[1]
        crb = state["crbs"].get("ocpadmin-cluster-admin") or {}
        granted = crb.get("roleRef", {}).get("name") == "cluster-admin" and any(
            s.get("kind") == "User" and s.get("name") == user for s in crb.get("subjects") or []
        )
        print("yes" if granted else "no")
        return

    fail("oc stub: unsupported call " + " ".join(args), 99)


if __name__ == "__main__":
    main()
