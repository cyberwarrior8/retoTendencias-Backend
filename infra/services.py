"""Entorno local con una entrada pública y cuatro procesos ASP.NET independientes."""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import Request, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
HTTP = build_opener(ProxyHandler({}))
SERVICES = {
    "Identity": ("oidc__userssecret",),
    "Planning": ("planes__",),
    "Purchasing": ("objetos__", "s3_"),
    "Reporting": ("avisos__", "reportes__"),
}
BASE = ("oidc__issuer", "oidc__audience", "oidc__clientid", "oidc__membershipspath",
        "connectionstrings__pacc", "pacclocalpassword", "localprobes")


def stop(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def wait_alive(url, key, process):
    headers = {"X-Pacc-Key": key} if key else {}
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError(f"Servicio detenido en {url}")
        try:
            with HTTP.open(Request(url + "/health", headers=headers), timeout=1) as response:
                if json.load(response) == {"status": "alive"}:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    raise TimeoutError(f"Sin respuesta en {url}")


class Processes(dict):
    """Permite reponer solo el proceso afectado en su puerto, sin repetir la operación HTTP."""

    def __init__(self, env):
        super().__init__()
        self.common = env
        self.settings = {}

    def launch(self, name, url, options):
        self.settings[name] = (url, options)
        project = f"Pacc.{name}"
        folder = ROOT / "src" if name == "Gateway" else ROOT / "src/Services"
        build = "Release" if os.getenv("PACC_TEST_RELEASE") == "1" else "Debug"
        dll = folder / project / f"bin/{build}/net10.0" / (project + ".dll")
        self[name] = subprocess.Popen(["dotnet", dll, "--urls", url], cwd=ROOT, env=self.common | options)
        return self[name]

    def recover(self):
        for name, process in self.items():
            if process.poll() is not None:
                print(f"Reinicio local de {name}", flush=True)
                self.launch(name, *self.settings[name])

    def close(self):
        for process in reversed(self.values()):
            stop(process)


@contextmanager
def cluster(base, config, environment="Development"):
    # Ningún destino, miembro o secreto de la aplicación procede de la sesión de la terminal.
    inherited = {"PATH", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "SYSTEMROOT",
                 "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ", "DOTNET_ROOT", "WINDIR", "SYSTEMDRIVE"}
    common = {k: v for k, v in os.environ.items() if k.upper() in inherited}
    common.update(DOTNET_ENVIRONMENT=environment, ASPNETCORE_ENVIRONMENT=environment,
                  NO_PROXY="127.0.0.1,localhost", Logging__LogLevel__Default="Warning")
    config = {k.lower(): v for k, v in config.items()}
    gateway = {"Oidc__Origin": config["oidc__origin"]} if "oidc__origin" in config else {}
    processes = Processes(common)
    with ExitStack() as stack:
        stack.callback(processes.close)
        # Reservar puertos distintos incluso al iniciar los cuatro servicios a la vez.
        public = urlsplit(base)
        listener = stack.enter_context(socket.socket())
        listener.bind((public.hostname, public.port))
        bindings = {}
        for name in SERVICES:
            sock = stack.enter_context(socket.socket())
            sock.bind(("127.0.0.1", 0))
            bindings[name] = sock
        for name, prefixes in SERVICES.items():
            options = {k: v for k, v in config.items() if k in BASE or k.startswith(prefixes)}
            url = f"http://127.0.0.1:{bindings[name].getsockname()[1]}"
            key = secrets.token_hex(32)
            gateway[f"Services__{name}__Address"] = url
            gateway[f"Services__{name}__Key"] = key
            bindings[name].close()
            processes.launch(name, url, options | {"GatewayKey": key})
        for name in SERVICES:
            wait_alive(gateway[f"Services__{name}__Address"], gateway[f"Services__{name}__Key"], processes[name])
        listener.close()
        process = processes.launch("Gateway", base, gateway)
        wait_alive(base, None, process)
        yield processes
