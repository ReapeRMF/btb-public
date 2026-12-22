"""Small iLO-shaped Redfish service for ilo_pxe_prep tests.

community.general 8.3.0 always uses https:// and basic auth. Pending BIOS
attributes, SecureBootEnable, and PersistentBootConfigOrder stay pending
until ComputerSystem.Reset. Standard BootOrder and the one-time boot
override change on PATCH. A Once override is cleared by that reset.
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


class RedfishStub:
    def __init__(self, fixture, username, password, refuse_reset=False):
        self.username = username
        self.password = password
        self.model = fixture["model"]
        self.serial = fixture["serial"]
        self.manager_model = fixture["manager_model"]
        self.firmware_version = fixture["firmware_version"]
        self.bios = copy.deepcopy(fixture["bios"])
        self.secure_boot_enable = bool(fixture["secure_boot_enable"])
        self.persistent_order = list(fixture["persistent_boot_config_order"])
        self.boot_sources = copy.deepcopy(fixture["boot_sources"])
        self.boot_override = copy.deepcopy(fixture["boot_override"])
        self.boot_options = []
        for index, source in enumerate(self.boot_sources):
            name = source["StructuredBootString"]
            ref = f"Boot{index:04d}"
            self.boot_options.append(
                {
                    "Id": ref,
                    "Name": name,
                    "BootOptionReference": ref,
                    "DisplayName": name,
                    "Alias": name,
                    "BootOptionEnabled": True,
                }
            )
        by_name = {item["DisplayName"]: item["BootOptionReference"] for item in self.boot_options}
        missing = [name for name in self.persistent_order if name not in by_name]
        if missing:
            raise ValueError(f"persistent boot order is not in boot sources: {missing}")
        self.boot_order = [by_name[name] for name in self.persistent_order]
        self.power_state = fixture.get("power_state", "On")
        self.pending_bios = {}
        self.pending_secure = None
        self.pending_order = None
        self.refuse_reset = refuse_reset
        self.reset_count = 0
        self.writes = []
        self._etag_value = 1
        self._lock = threading.Lock()
        self._httpd = None
        self._thread = None
        self._cert_dir = None
        self.cert_path = None
        self.port = None

    def start(self):
        self._cert_dir = tempfile.TemporaryDirectory(prefix="ilo-pxe-prep-")
        cert = f"{self._cert_dir.name}/cert.pem"
        key = f"{self._cert_dir.name}/key.pem"
        self.cert_path = cert
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-keyout",
                key,
                "-out",
                cert,
                "-days",
                "1",
                "-nodes",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1",
            ],
            check=True,
            capture_output=True,
        )
        handler = self._handler_class()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=cert, keyfile=key)
        self._httpd = _TlsServer(("127.0.0.1", 0), handler, context)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="ilo-redfish-stub",
            daemon=True,
        )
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

    def snapshot_state(self):
        with self._lock:
            return {
                "bios": copy.deepcopy(self.bios),
                "secure_boot_enable": self.secure_boot_enable,
                "persistent_boot_config_order": list(self.persistent_order),
                "standard_boot_order": list(self.boot_order),
                "boot_options": copy.deepcopy(self.boot_options),
                "boot_override": copy.deepcopy(self.boot_override),
                "power_state": self.power_state,
                "pending_bios": copy.deepcopy(self.pending_bios),
                "pending_secure": self.pending_secure,
                "pending_order": None if self.pending_order is None else list(self.pending_order),
                "reset_count": self.reset_count,
                "writes": copy.deepcopy(self.writes),
            }

    def clear_writes(self):
        with self._lock:
            self.writes = []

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
        path = urlsplit(request.path).path
        if path != "/" and path.endswith("/"):
            path = path[:-1]
        body = None
        if raw:
            try:
                body = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._respond(request, 400, {"error": {"message": "body was not JSON"}})
                return
        if path != "/redfish/v1" and not self._authorized(request):
            self._respond(
                request,
                401,
                {
                    "error": {
                        "message": "unauthorized",
                        "@Message.ExtendedInfo": [{"Message": "iLO login failed"}],
                    }
                },
                extra_headers={"WWW-Authenticate": 'Basic realm="iLO"'},
            )
            return
        status, payload = self._dispatch(method, path, body, request.headers.get("If-Match"))
        self._respond(request, status, payload)

    def _authorized(self, request):
        header = request.headers.get("Authorization", "")
        prefix = "Basic "
        if not header.startswith(prefix):
            return False
        try:
            decoded = base64.b64decode(header[len(prefix):], validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        username, separator, password = decoded.partition(":")
        if not separator:
            return False
        return username == self.username and password == self.password

    def _respond(self, request, status, payload, extra_headers=None):
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        request.send_response(status)
        request.send_header("Content-Type", "application/json")
        request.send_header("OData-Version", "4.0")
        request.send_header("Content-Length", str(len(body)))
        if isinstance(payload, dict) and "@odata.etag" in payload:
            request.send_header("ETag", payload["@odata.etag"])
        for key, value in (extra_headers or {}).items():
            request.send_header(key, value)
        request.end_headers()
        request.wfile.write(body)

    def _etag(self):
        return f"W/{self._etag_value}"

    def _bump(self):
        self._etag_value += 1

    def _match(self, presented):
        if presented in {None, "", "*"}:
            return True
        cleaned = presented.strip().strip('"')
        return cleaned == self._etag() or presented == self._etag()

    def _dispatch(self, method, path, body, if_match):
        with self._lock:
            if method == "PATCH" and not self._match(if_match):
                return 412, {"error": {"message": f"etag mismatch for {if_match!r}"}}
            handler = {
                ("GET", "/redfish/v1"): self._service_root,
                ("GET", "/redfish/v1/Systems"): self._systems,
                ("GET", "/redfish/v1/Systems/1"): self._system,
                ("PATCH", "/redfish/v1/Systems/1"): self._patch_system,
                ("GET", "/redfish/v1/Systems/1/Bios"): self._bios,
                ("GET", "/redfish/v1/Systems/1/Bios/Settings"): self._bios_settings,
                ("PATCH", "/redfish/v1/Systems/1/Bios/Settings"): self._patch_bios_settings,
                ("GET", "/redfish/v1/Systems/1/Bios/Boot"): self._boot,
                ("GET", "/redfish/v1/Systems/1/Bios/Boot/Settings"): self._boot_settings,
                ("PATCH", "/redfish/v1/Systems/1/Bios/Boot/Settings"): self._patch_boot_settings,
                ("GET", "/redfish/v1/Systems/1/SecureBoot"): self._secure_boot,
                ("GET", "/redfish/v1/Systems/1/SecureBoot/Settings"): self._secure_boot_settings,
                ("PATCH", "/redfish/v1/Systems/1/SecureBoot"): self._patch_secure_boot,
                ("GET", "/redfish/v1/Systems/1/BootOptions"): self._boot_options,
                ("POST", "/redfish/v1/Systems/1/Actions/ComputerSystem.Reset"): self._reset,
                ("GET", "/redfish/v1/Managers"): self._managers,
                ("GET", "/redfish/v1/Managers/1"): self._manager,
            }.get((method, path))
            if handler is None and method == "GET" and path.startswith("/redfish/v1/Systems/1/BootOptions/"):
                return self._boot_option(path.rsplit("/", 1)[-1])
            if handler is None:
                return 404, {"error": {"message": f"{method} {path} is not on this stub"}}
            if method == "PATCH":
                status, payload = handler(body or {})
            elif method == "POST":
                status, payload = handler(body or {})
            else:
                return handler()
            if 200 <= status < 300:
                self.writes.append({"method": method, "path": path, "body": body})
            return status, payload

    def _resource(self, payload):
        payload["@odata.etag"] = self._etag()
        return 200, payload

    def _service_root(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1",
                "Id": "RootService",
                "Name": "HPE RESTful Root Service",
                "RedfishVersion": "1.6.0",
                "Vendor": "HPE",
                "Oem": {"Hpe": {}},
                "Systems": {"@odata.id": "/redfish/v1/Systems"},
                "Managers": {"@odata.id": "/redfish/v1/Managers"},
            }
        )

    def _systems(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems",
                "Members": [{"@odata.id": "/redfish/v1/Systems/1"}],
                "Members@odata.count": 1,
            }
        )

    def _system(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1",
                "Id": "1",
                "Name": "System",
                "Manufacturer": "HPE",
                "Model": self.model,
                "SerialNumber": self.serial,
                "PowerState": self.power_state,
                "SystemType": "Physical",
                "Bios": {"@odata.id": "/redfish/v1/Systems/1/Bios"},
                "SecureBoot": {"@odata.id": "/redfish/v1/Systems/1/SecureBoot"},
                "Boot": self._boot_object(),
                "Actions": {
                    "#ComputerSystem.Reset": {
                        "target": "/redfish/v1/Systems/1/Actions/ComputerSystem.Reset",
                        "ResetType@Redfish.AllowableValues": [
                            "On",
                            "ForceOff",
                            "GracefulShutdown",
                            "GracefulRestart",
                            "ForceRestart",
                            "PowerCycle",
                        ],
                    }
                },
            }
        )

    def _boot_object(self):
        return {
            "BootSourceOverrideEnabled": self.boot_override["BootSourceOverrideEnabled"],
            "BootSourceOverrideTarget": self.boot_override["BootSourceOverrideTarget"],
            "BootSourceOverrideMode": self.boot_override["BootSourceOverrideMode"],
            "BootSourceOverrideTarget@Redfish.AllowableValues": [
                "None",
                "Pxe",
                "Cd",
                "Usb",
                "Hdd",
                "BiosSetup",
            ],
            "BootOrder": list(self.boot_order),
            "BootOptions": {"@odata.id": "/redfish/v1/Systems/1/BootOptions"},
        }

    def _patch_system(self, body):
        boot = body.get("Boot")
        if not isinstance(boot, dict):
            return 400, {"error": {"message": "expected a Boot object"}}
        if "BootOrder" in boot:
            unknown = [ref for ref in boot["BootOrder"] if ref not in {item["BootOptionReference"] for item in self.boot_options}]
            if unknown:
                return 400, {"error": {"message": f"unknown boot options {unknown}"}}
            self.boot_order = list(boot["BootOrder"])
        for key in (
            "BootSourceOverrideEnabled",
            "BootSourceOverrideTarget",
            "BootSourceOverrideMode",
        ):
            if key in boot:
                self.boot_override[key] = boot[key]
        self._bump()
        return self._system()

    def _bios(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/Bios",
                "Id": "Bios",
                "Attributes": copy.deepcopy(self.bios),
                "@Redfish.Settings": {
                    "SettingsObject": {"@odata.id": "/redfish/v1/Systems/1/Bios/Settings"}
                },
            }
        )

    def _bios_settings(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/Bios/Settings",
                "Attributes": copy.deepcopy(self.pending_bios),
            }
        )

    def _patch_bios_settings(self, body):
        attributes = body.get("Attributes")
        if not isinstance(attributes, dict):
            return 400, {"error": {"message": "expected Attributes"}}
        self.pending_bios.update(attributes)
        self._bump()
        return self._bios_settings()

    def _boot(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/Bios/Boot",
                "Id": "Boot",
                "PersistentBootConfigOrder": list(self.persistent_order),
                "BootSources": copy.deepcopy(self.boot_sources),
                "@Redfish.Settings": {
                    "SettingsObject": {
                        "@odata.id": "/redfish/v1/Systems/1/Bios/Boot/Settings"
                    }
                },
            }
        )

    def _boot_settings(self):
        pending = self.pending_order if self.pending_order is not None else list(self.persistent_order)
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/Bios/Boot/Settings",
                "PersistentBootConfigOrder": list(pending),
            }
        )

    def _patch_boot_settings(self, body):
        order = body.get("PersistentBootConfigOrder")
        if not isinstance(order, list) or not order:
            return 400, {"error": {"message": "expected PersistentBootConfigOrder"}}
        self.pending_order = list(order)
        self._bump()
        return self._boot_settings()

    def _secure_boot(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/SecureBoot",
                "Id": "SecureBoot",
                "SecureBootEnable": self.secure_boot_enable,
                "@Redfish.Settings": {
                    "SettingsObject": {
                        "@odata.id": "/redfish/v1/Systems/1/SecureBoot/Settings"
                    }
                },
            }
        )

    def _secure_boot_settings(self):
        value = self.secure_boot_enable if self.pending_secure is None else self.pending_secure
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/SecureBoot/Settings",
                "SecureBootEnable": value,
            }
        )

    def _patch_secure_boot(self, body):
        if "SecureBootEnable" not in body:
            return 400, {"error": {"message": "expected SecureBootEnable"}}
        value = body["SecureBootEnable"]
        if isinstance(value, str):
            self.pending_secure = value.strip().lower() in {"true", "1", "yes"}
        else:
            self.pending_secure = bool(value)
        self._bump()
        # The current value stays until reset. Report the pending value in the
        # PATCH response only. GET keeps returning the active value.
        payload = {
            "@odata.id": "/redfish/v1/Systems/1/SecureBoot",
            "Id": "SecureBoot",
            "SecureBootEnable": self.pending_secure,
            "@odata.etag": self._etag(),
        }
        return 200, payload

    def _boot_options(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Systems/1/BootOptions",
                "Members": [
                    {"@odata.id": f"/redfish/v1/Systems/1/BootOptions/{item['BootOptionReference']}"}
                    for item in self.boot_options
                ],
                "Members@odata.count": len(self.boot_options),
            }
        )

    def _boot_option(self, ref):
        for item in self.boot_options:
            if item["BootOptionReference"] == ref:
                payload = {"@odata.id": f"/redfish/v1/Systems/1/BootOptions/{ref}"}
                payload.update(item)
                return self._resource(payload)
        return 404, {"error": {"message": f"boot option {ref} was not found"}}

    def _reset(self, body):
        if not body.get("ResetType"):
            return 400, {"error": {"message": "ResetType is required"}}
        if self.refuse_reset:
            return 403, {"error": {"message": "reset refused"}}
        if self.pending_bios:
            self.bios.update(self.pending_bios)
            self.pending_bios = {}
        if self.pending_secure is not None:
            self.secure_boot_enable = self.pending_secure
            self.pending_secure = None
        if self.pending_order is not None:
            self.persistent_order = list(self.pending_order)
            self.pending_order = None
        if self.boot_override.get("BootSourceOverrideEnabled") == "Once":
            self.boot_override["BootSourceOverrideEnabled"] = "Disabled"
            self.boot_override["BootSourceOverrideTarget"] = "None"
        self.reset_count += 1
        self._bump()
        return 200, {"ResetType": body["ResetType"]}

    def _managers(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Managers",
                "Members": [{"@odata.id": "/redfish/v1/Managers/1"}],
                "Members@odata.count": 1,
            }
        )

    def _manager(self):
        return self._resource(
            {
                "@odata.id": "/redfish/v1/Managers/1",
                "Id": "1",
                "ManagerType": "BMC",
                "Manufacturer": "HPE",
                "Model": self.manager_model,
                "FirmwareVersion": self.firmware_version,
            }
        )
