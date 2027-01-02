#!/usr/bin/env python3
"""
Combined HTTP server + Raspberry Pi hardware bridge + NullGrid GUI host.
Python 3.9+ compatible (zero external dependencies).

Run:
  python3 nullgrid_pi_server.py --port 8080
Then open:
  http://<pi-ip>:8080/
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from typing import Any, Dict, Optional

from nullgrid_pi_harness import (
    CRITICAL_BUSES,
    GPIO_PINS,
    SECTORS,
    DryRunRelayDriver,
    GridController,
    Mcp3008SectorAdc,
    RelayDriver,
    RPiGpioRelayDriver,
)

HERE = Path(__file__).resolve().parent
HTML_PATH = HERE / "nullgrid_pi_gui.html"
LOADS_CACHE_PATH = Path("/tmp/nullgrid_loads.json")


class PiBridgeRuntime:
    def __init__(self, poll_hz: float = 2.0, force_dry_run: bool = False) -> None:
        self.poll_hz = poll_hz
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.actuator_sector = 0
        self.shave_gain = 0.65
        self.force_dropout_ticks = 0

        self.relay: RelayDriver
        if not force_dry_run:
            try:
                self.relay = RPiGpioRelayDriver(active_low=True)
                self.relay_mode = "PI_GPIO"
            except Exception:
                self.relay = DryRunRelayDriver()
                self.relay_mode = "DRY_RUN"
        else:
            self.relay = DryRunRelayDriver()
            self.relay_mode = "DRY_RUN"

        self.adc = Mcp3008SectorAdc(bus=0, device=0, fallback_json=str(LOADS_CACHE_PATH))
        self.adc_mode = "SPI0_MCP3008" if getattr(self.adc, "_spi", None) is not None else "DRY_RUN"
        self.controller = GridController(relay=self.relay)

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            relays = dict(getattr(self.relay, "states", {k: False for k in GPIO_PINS}))
            return {
                "state": self.controller.state,
                "relay_mode": self.relay_mode,
                "adc_mode": self.adc_mode,
                "gpio_pins": GPIO_PINS,
                "critical_buses": sorted(CRITICAL_BUSES),
                "loads": [round(float(x), 4) for x in self.controller.loads],
                "relays": relays,
                "pressure": round(float(self.controller.pressure), 4),
                "coherence": round(float(self.controller.coherence), 4),
                "pulse_cooldown": round(float(self.controller.pulse_cooldown), 2),
                "time_since_valid_ingest": round(float(self.controller.time_since_valid_ingest), 2),
                "actuator_sector": self.actuator_sector,
                "shave_gain": self.shave_gain,
                "audit_log": self.controller.audit_log[-25:],
            }

    def command(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        action = payload.get("action")
        with self.lock:
            if action == "pulse":
                sector = int(payload.get("sector", self.actuator_sector)) % SECTORS
                self.controller.trigger_shed_pulse(sector)
            elif action == "toggle_hold":
                if self.controller.state == "HOLD":
                    self.controller.state = "NORMAL"
                    self.controller.audit_log.append("MANUAL_HOLD_OFF")
                else:
                    self.controller.state = "HOLD"
                    self.controller.audit_log.append("MANUAL_HOLD_ON")
                self.controller._sync_relays()
            elif action == "toggle_island":
                if self.controller.state == "ISLAND":
                    self.controller.coherence = 0.75
                    self.controller.state = "NORMAL"
                    self.controller.audit_log.append("MANUAL_RESYNC")
                else:
                    self.controller.state = "ISLAND"
                    self.controller.audit_log.append("MANUAL_ISLAND")
                self.controller._sync_relays()
            elif action == "dropout":
                self.force_dropout_ticks = 6
                self.controller.audit_log.append("SIM_DROPOUT_QUEUED")
            elif action == "reset":
                self.controller.loads = [0.18] * SECTORS
                self.controller.last_valid_loads = [0.18] * SECTORS
                self.controller.coherence = 1.0
                self.controller.pulse_cooldown = 0.0
                self.controller.time_since_valid_ingest = 0.0
                self.controller.state = "NORMAL"
                self.controller.audit_log.append("MANUAL_RESET")
                self.controller._sync_relays()
            elif action == "actuator":
                if "sector" in payload:
                    self.actuator_sector = int(payload["sector"]) % SECTORS
                if "shave_gain" in payload:
                    self.shave_gain = max(0.0, min(1.0, float(payload["shave_gain"])))
        return self.snapshot()

    def loop_forever(self) -> None:
        dt = 1.0 / max(0.5, self.poll_hz)
        while not self.stop_event.is_set():
            with self.lock:
                if self.force_dropout_ticks > 0:
                    self.force_dropout_ticks -= 1
                    reading = None
                else:
                    reading = self.adc.read_sector_loads()
                self.controller.ingest(reading, dt)
                self.controller.step(dt=dt, actuator_sector=self.actuator_sector, shave_gain=self.shave_gain)
            time.sleep(dt)

    def shutdown(self) -> None:
        self.stop_event.set()
        with self.lock:
            self.relay.all_safe()
            self.adc.close()


def make_handler(runtime: PiBridgeRuntime):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: Dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/api/state":
                self._send_json(200, runtime.snapshot())
                return
            if self.path in ("/", "/index.html", "/nullgrid_pi_gui.html"):
                html = HTML_PATH.read_bytes() if HTML_PATH.exists() else b"<h1>Missing nullgrid_pi_gui.html</h1>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            self.send_error(404)

        def do_POST(self) -> None:
            if self.path != "/api/command":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                self._send_json(400, {"error": "invalid json"})
                return
            self._send_json(200, runtime.command(payload))

        def log_message(self, format: str, *args: Any) -> None:
            return

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="NullGrid Pi Bridge + HTML GUI server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--poll-hz", type=float, default=2.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    runtime = PiBridgeRuntime(poll_hz=args.poll_hz, force_dry_run=args.dry_run)
    worker = threading.Thread(target=runtime.loop_forever, daemon=True)
    worker.start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(runtime))
    print(f"NullGrid Pi GUI running at http://{args.host}:{args.port}/ (relay={runtime.relay_mode}, adc={runtime.adc_mode})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        runtime.shutdown()


if __name__ == "__main__":
    main()
