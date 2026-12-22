"""Small iLO-shaped Redfish service for ocp_cluster_node_boot tests.

Models what the role touches: the service root (vendor), the manager's
VirtualMedia (one Floppy, one CD/DVD slot), InsertMedia/EjectMedia, the
system boot override and ComputerSystem.Reset. HTTPS with a self-signed
certificate and basic auth, like the ilo_pxe_prep stub.
"""

from __future__ import annotations

import base64
import copy
import json
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit



class _TlsServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, context):
        self.ssl_context = context
        super().__init__(address, handler)

    def get_request(self):
        sock, addr = super().get_request()
        try:
            return self.ssl_context.wrap_socket(sock, server_side=True), addr
        except ssl.SSLError:
            sock.close()
            raise


class VmediaStub:
    def __init__(self, username, password, vendor="HPE", power_state="On", image=None,
                 member_id="1", fail_reset=False):
        # member_id: the Systems and Managers member name (1 on iLO 5/6).
        # fail_reset: ComputerSystem.Reset returns 500 (a node that fails).
        self.vm = f"/redfish/v1/Managers/{member_id}/VirtualMedia"
        self.system = f"/redfish/v1/Systems/{member_id}"
        self.fail_reset = fail_reset
        self.username = username
        self.password = password
        self.vendor = vendor
        self.power_state = power_state
        self.cd = {"Inserted": image is not None, "Image": image}
        self.boot = {
            "BootSourceOverrideEnabled": "Disabled",
            "BootSourceOverrideTarget": "None",
            "BootSourceOverrideTarget@Redfish.AllowableValues": ["None", "Cd", "Hdd", "Pxe"],
        }
        self.writes = []
        self.reset_types = []
        self._lock = threading.Lock()
        self._httpd = None
        self._thread = None
        self._cert_dir = None

    def start(self):
        self._cert_dir = tempfile.TemporaryDirectory(prefix="vmedia-stub-")
        cert = f"{self._cert_dir.name}/cert.pem"
        self.cert_path = cert
        key = f"{self._cert_dir.name}/key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", key, "-out", cert,
             "-days", "1", "-nodes", "-subj", "/CN=localhost",
             "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
            check=True, capture_output=True,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=cert, keyfile=key)
        self._httpd = _TlsServer(("127.0.0.1", 0), self._handler_class(), context)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="vmedia-stub", daemon=True)
        self._thread.start()
        return self.port

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        if self._cert_dir is not None:
            self._cert_dir.cleanup()

    def state(self):
        with self._lock:
            return {
                "cd": copy.deepcopy(self.cd),
                "boot": {k: v for k, v in self.boot.items() if "@" not in k},
                "power_state": self.power_state,
                "reset_types": list(self.reset_types),
                "writes": copy.deepcopy(self.writes),
            }

    def _handler_class(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                stub._serve(self, "GET")

            def do_PATCH(self):
                stub._serve(self, "PATCH")

            def do_POST(self):
                stub._serve(self, "POST")

            def log_message(self, fmt, *args):
                return

        return Handler

    def _serve(self, request, method):
        length = int(request.headers.get("Content-Length", "0") or "0")
        raw = request.rfile.read(length) if length else b""
        path = urlsplit(request.path).path.rstrip("/") or "/"
        body = json.loads(raw.decode("utf-8")) if raw else None
        if path != "/redfish/v1" and not self._authorized(request):
            self._respond(request, 401, {"error": {"message": "unauthorized"}},
                          {"WWW-Authenticate": 'Basic realm="iLO"'})
            return
        with self._lock:
            status, payload = self._dispatch(method, path, body)
        self._respond(request, status, payload)

    def _authorized(self, request):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return user == self.username and password == self.password

    def _respond(self, request, status, payload, extra=None):
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        request.send_response(status)
        request.send_header("Content-Type", "application/json")
        request.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            request.send_header(key, value)
        request.end_headers()
        request.wfile.write(body)

    def _dispatch(self, method, path, body):
        VM, SYSTEM = self.vm, self.system
        if method == "GET" and path == "/redfish/v1/Systems":
            return 200, {"Members": [{"@odata.id": SYSTEM}]}
        if method == "GET" and path == "/redfish/v1/Managers":
            return 200, {"Members": [{"@odata.id": VM.rsplit("/", 1)[0]}]}
        if method == "GET" and path == "/redfish/v1":
            root = {"@odata.id": "/redfish/v1", "Vendor": self.vendor,
                    "Managers": {"@odata.id": "/redfish/v1/Managers"},
                    "Systems": {"@odata.id": "/redfish/v1/Systems"}}
            if self.vendor == "HPE":
                root["Oem"] = {"Hpe": {"Manager": [{"ManagerType": "iLO 5"}]}}
            return 200, root
        if method == "GET" and path == VM:
            return 200, {"Members": [{"@odata.id": f"{VM}/1"}, {"@odata.id": f"{VM}/2"}]}
        if method == "GET" and path == f"{VM}/1":
            return 200, {"@odata.id": f"{VM}/1", "MediaTypes": ["Floppy", "USBStick"],
                         "Inserted": False, "Image": None}
        if method == "GET" and path == f"{VM}/2":
            return 200, {
                "@odata.id": f"{VM}/2", "MediaTypes": ["CD", "DVD"], **self.cd,
                "Actions": {
                    "#VirtualMedia.InsertMedia": {"target": f"{VM}/2/Actions/VirtualMedia.InsertMedia"},
                    "#VirtualMedia.EjectMedia": {"target": f"{VM}/2/Actions/VirtualMedia.EjectMedia"},
                },
            }
        if method == "POST" and path == f"{VM}/2/Actions/VirtualMedia.InsertMedia":
            self.writes.append({"method": method, "path": path, "body": body})
            if self.cd["Inserted"]:
                return 400, {"error": {"message": "media already inserted"}}
            self.cd = {"Inserted": True, "Image": body["Image"]}
            return 200, {}
        if method == "POST" and path == f"{VM}/2/Actions/VirtualMedia.EjectMedia":
            self.writes.append({"method": method, "path": path, "body": body})
            self.cd = {"Inserted": False, "Image": None}
            return 200, {}
        if method == "GET" and path == SYSTEM:
            return 200, {"@odata.id": SYSTEM, "PowerState": self.power_state, "Boot": dict(self.boot)}
        if method == "PATCH" and path == SYSTEM:
            self.writes.append({"method": method, "path": path, "body": body})
            self.boot.update(body.get("Boot", {}))
            return 200, {}
        if method == "POST" and path == f"{SYSTEM}/Actions/ComputerSystem.Reset":
            self.writes.append({"method": method, "path": path, "body": body})
            if self.fail_reset:
                return 500, {"error": {"message": "reset failed"}}
            self.reset_types.append(body["ResetType"])
            self.power_state = "On"
            return 200, {}
        return 404, {"error": {"message": f"no {method} {path}"}}
