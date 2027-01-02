#!/usr/bin/env python3
"""
Realistic Raspberry Pi hardware hookup + deterministic harness for NullGrid.
Python 3.9+ compatible (uses Optional/List).

Hardware assumptions (safe low-voltage control interface):
- CT clamps / shunt sensors via MCP3008 (SPI0 CE0) OR simulated/JSON telemetry feed.
- Relay / contactor driver board (ULN2803 / opto-isolated relays) on BCM GPIO pins:
    * SHAVE_RELAY_PIN (GPIO 17): engages HVAC/EV duty-cycle shave contactor
    * SHED_RELAY_PIN  (GPIO 27): engages deferrable-load shed contactor
    * ISLAND_RELAY_PIN(GPIO 22): opens grid-tie / closes microgrid island transfer switch
    * FAULT_LED_PIN   (GPIO 23): status/fault indicator
- Failsafe:
    * If RPi.GPIO / spidev are unavailable (e.g., macOS dev box), automatically runs in
      DRY_RUN simulation mode so unit tests and bench checks still work.
    * On sensor dropout or exception, holds last-valid loads with conservative decay
      and de-energizes aggressive shed relays after watchdog timeout.
"""

from dataclasses import dataclass, field
import json
import time
from typing import Dict, List, Optional, Protocol

SECTORS = 16
CRITICAL_BUSES = {9, 13, 15}
SECTOR_NAMES = [
    "EV-1", "HVAC-N", "HEAT-P", "POOL",
    "KITCH", "LAUNDRY", "SOLAR-E", "BATT-1",
    "LIGHT-A", "SERVER", "WELL", "GARAGE",
    "HVAC-S", "FRIDGE", "SOLAR-W", "CRIT-BUS",
]

# BCM GPIO pin assignments (optocoupler / relay board inputs)
GPIO_PINS: Dict[str, int] = {
    "shave": 17,
    "shed": 27,
    "island": 22,
    "fault_led": 23,
}


class RelayDriver(Protocol):
    def write(self, channel: str, active: bool) -> None: ...
    def all_safe(self) -> None: ...


class AdcReader(Protocol):
    def read_sector_loads(self) -> Optional[List[float]]: ...


class DryRunRelayDriver:
    """Logs relay transitions instead of touching BCM pins (for macOS/CI)."""

    def __init__(self) -> None:
        self.states: Dict[str, bool] = {k: False for k in GPIO_PINS}
        self.history: List[str] = []

    def write(self, channel: str, active: bool) -> None:
        prev = self.states.get(channel, False)
        if prev != active:
            self.states[channel] = active
            self.history.append(f"RELAY:{channel}={'ON' if active else 'OFF'}")

    def all_safe(self) -> None:
        # Fail-safe: drop SHED & SHAVE, assert ISLAND/FAULT indicator if needed
        self.write("shed", False)
        self.write("shave", False)
        self.write("fault_led", True)


class RPiGpioRelayDriver:
    """Real Raspberry Pi BCM GPIO relay driver with active-low optocoupler support."""

    def __init__(self, active_low: bool = True) -> None:
        import RPi.GPIO as GPIO  # type: ignore

        self._gpio = GPIO
        self.active_low = active_low
        self.states: Dict[str, bool] = {k: False for k in GPIO_PINS}
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in GPIO_PINS.values():
            initial = GPIO.HIGH if active_low else GPIO.LOW
            GPIO.setup(pin, GPIO.OUT, initial=initial)

    def write(self, channel: str, active: bool) -> None:
        pin = GPIO_PINS[channel]
        level = (not active) if self.active_low else active
        self._gpio.output(pin, self._gpio.HIGH if level else self._gpio.LOW)
        self.states[channel] = active

    def all_safe(self) -> None:
        self.write("shed", False)
        self.write("shave", False)
        self.write("fault_led", True)

    def cleanup(self) -> None:
        self.all_safe()
        self._gpio.cleanup()


class Mcp3008SectorAdc:
    """
    Reads 8 analog channels over SPI0 (MCP3008) and maps/interpolates them
    across 16 logical feeders (or reads a JSON/MQTT cache file written by a
    multi-ADC collector daemon).
    """

    def __init__(
        self,
        bus: int = 0,
        device: int = 0,
        max_amps_per_ch: float = 100.0,
        fallback_json: Optional[str] = None,
    ) -> None:
        self.bus = bus
        self.device = device
        self.max_amps_per_ch = max_amps_per_ch
        self.fallback_json = fallback_json
        self._spi = None
        try:
            import spidev  # type: ignore

            spi = spidev.SpiDev()
            spi.open(bus, device)
            spi.max_speed_hz = 1_350_000
            self._spi = spi
        except Exception:
            self._spi = None

    def _read_channel_raw(self, ch: int) -> int:
        assert self._spi is not None
        cmd = [1, (8 + ch) << 4, 0]
        resp = self._spi.xfer2(cmd)
        return ((resp[1] & 3) << 8) + resp[2]

    def read_sector_loads(self) -> Optional[List[float]]:
        if self._spi is not None:
            ch_loads = [min(1.0, max(0.0, self._read_channel_raw(c) / 1023.0)) for c in range(8)]
            # Expand 8 CT channels to 16 sectors (paired A/B feeders)
            loads: List[float] = []
            for v in ch_loads:
                loads.append(v)
                loads.append(min(1.0, max(0.0, v * 0.92)))
            return loads

        if self.fallback_json:
            try:
                with open(self.fallback_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                vals = data.get("loads")
                if isinstance(vals, list) and len(vals) == SECTORS:
                    return [max(0.0, min(1.0, float(x))) for x in vals]
            except Exception:
                return None
        return None

    def close(self) -> None:
        if self._spi is not None:
            self._spi.close()


@dataclass
class GridController:
    relay: RelayDriver = field(default_factory=DryRunRelayDriver)
    state: str = "NORMAL"  # NORMAL | SHAVE | SHED | HOLD | ISLAND
    loads: List[float] = field(default_factory=lambda: [0.2] * SECTORS)
    last_valid_loads: List[float] = field(default_factory=lambda: [0.2] * SECTORS)
    coherence: float = 1.0
    pressure: float = 0.0
    pulse_cooldown: float = 0.0
    pulse_max_cooldown: float = 6.0
    stale_ticks_remaining: int = 0
    watchdog_sec: float = 2.5
    time_since_valid_ingest: float = 0.0
    audit_log: List[str] = field(default_factory=list)

    def ingest(self, reading: Optional[List[float]], dt: float) -> None:
        if reading is None or len(reading) != SECTORS:
            self.stale_ticks_remaining = max(self.stale_ticks_remaining, 5)
            self.time_since_valid_ingest += dt
            self.loads = [max(0.0, v * 0.995) for v in self.last_valid_loads]
            self.audit_log.append("SENSOR_DROP_HOLD")
            if self.time_since_valid_ingest >= self.watchdog_sec:
                self.relay.all_safe()
                self.audit_log.append("WATCHDOG_SAFE_RELAYS")
            return

        self.stale_ticks_remaining = 0
        self.time_since_valid_ingest = 0.0
        self.loads = [max(0.0, min(1.0, float(v))) for v in reading]
        self.last_valid_loads = list(self.loads)

    def trigger_shed_pulse(self, center_sector: int) -> bool:
        if self.pulse_cooldown > 0.0:
            self.audit_log.append("PULSE_REJECTED_COOLDOWN")
            return False
        if self.state in ("HOLD", "ISLAND"):
            self.audit_log.append(f"PULSE_REJECTED_{self.state}")
            return False

        self.pulse_cooldown = self.pulse_max_cooldown
        self.state = "SHED"
        for d in range(-2, 3):
            idx = (center_sector + d) % SECTORS
            if idx in CRITICAL_BUSES:
                continue
            self.loads[idx] = max(0.0, self.loads[idx] - 0.34 * (1.0 - abs(d) * 0.22))
        self._sync_relays()
        self.audit_log.append(f"PULSE_EXECUTED@{center_sector}")
        return True

    def _sync_relays(self) -> None:
        if self.state == "ISLAND":
            self.relay.write("island", True)
            self.relay.write("shed", False)
            self.relay.write("shave", False)
            self.relay.write("fault_led", True)
        elif self.state == "HOLD":
            self.relay.write("shed", False)
            self.relay.write("shave", False)
            self.relay.write("fault_led", False)
        elif self.state == "SHED":
            self.relay.write("island", False)
            self.relay.write("shed", True)
            self.relay.write("shave", True)
            self.relay.write("fault_led", False)
        elif self.state == "SHAVE":
            self.relay.write("island", False)
            self.relay.write("shed", False)
            self.relay.write("shave", True)
            self.relay.write("fault_led", False)
        else:
            self.relay.write("island", False)
            self.relay.write("shed", False)
            self.relay.write("shave", False)
            self.relay.write("fault_led", False)

    def step(self, dt: float, actuator_sector: int = 0, shave_gain: float = 0.65) -> None:
        self.pulse_cooldown = max(0.0, self.pulse_cooldown - dt)
        if self.state not in ("HOLD", "ISLAND"):
            for d in (-1, 0, 1):
                idx = (actuator_sector + d) % SECTORS
                if idx in CRITICAL_BUSES and self.loads[idx] < 0.85:
                    continue
                weight = 1.0 if d == 0 else 0.5
                self.loads[idx] = max(0.0, self.loads[idx] - shave_gain * 0.22 * weight * dt)

        crit_count = sum(1 for v in self.loads if v > 0.75)
        self.pressure = min(1.0, (sum(self.loads) / SECTORS) * 1.35 + crit_count * 0.04)

        if self.state != "ISLAND":
            erosion = max(0.0, self.pressure - 0.55) * 0.07 * dt
            recovery = 0.03 * dt if self.pressure < 0.35 else 0.0
            self.coherence = max(0.0, min(1.0, self.coherence - erosion + recovery))
            if self.coherence <= 0.12:
                self.state = "ISLAND"
                self.audit_log.append("AUTO_ISLAND")
            elif self.state == "SHED" and self.pulse_cooldown < (self.pulse_max_cooldown - 1.2):
                self.state = "SHAVE" if self.pressure > 0.38 else "NORMAL"
            elif self.state == "NORMAL" and self.pressure > 0.38:
                self.state = "SHAVE"
            elif self.state == "SHAVE" and self.pressure < 0.28:
                self.state = "NORMAL"

        self._sync_relays()


def run_hardware_loop(poll_hz: float = 2.0, duration_sec: Optional[float] = None) -> None:
    relay: RelayDriver
    try:
        relay = RPiGpioRelayDriver(active_low=True)
        print("Using real RPi.GPIO relay driver (BCM pins:", GPIO_PINS, ")")
    except Exception:
        relay = DryRunRelayDriver()
        print("RPi.GPIO unavailable; running in DRY_RUN relay mode.")

    adc = Mcp3008SectorAdc(bus=0, device=0, fallback_json="/tmp/nullgrid_loads.json")
    ctrl = GridController(relay=relay)
    dt = 1.0 / poll_hz
    start = time.monotonic()

    try:
        while True:
            reading = adc.read_sector_loads()
            ctrl.ingest(reading, dt)
            hottest = max(range(SECTORS), key=lambda i: ctrl.loads[i])
            if ctrl.pressure > 0.82 and ctrl.pulse_cooldown <= 0.0:
                ctrl.trigger_shed_pulse(hottest)
            ctrl.step(dt=dt, actuator_sector=hottest, shave_gain=0.65)

            if duration_sec is not None and (time.monotonic() - start) >= duration_sec:
                break
            time.sleep(dt)
    finally:
        relay.all_safe()
        adc.close()


def test_cooldown_and_relay_transitions() -> None:
    relays = DryRunRelayDriver()
    ctrl = GridController(relay=relays)
    assert ctrl.trigger_shed_pulse(0) is True
    assert relays.states["shed"] is True
    assert ctrl.trigger_shed_pulse(0) is False
    ctrl.step(dt=6.1)
    assert ctrl.trigger_shed_pulse(0) is True


def test_watchdog_fail_safe_on_dropout() -> None:
    relays = DryRunRelayDriver()
    ctrl = GridController(relay=relays, watchdog_sec=1.0)
    ctrl.trigger_shed_pulse(2)
    assert relays.states["shed"] is True
    ctrl.ingest(None, dt=0.6)
    ctrl.ingest(None, dt=0.6)
    assert "WATCHDOG_SAFE_RELAYS" in ctrl.audit_log
    assert relays.states["shed"] is False
    assert relays.states["fault_led"] is True


def test_critical_bus_protection() -> None:
    ctrl = GridController(loads=[0.95] * SECTORS, last_valid_loads=[0.95] * SECTORS)
    before = ctrl.loads[15]
    ctrl.trigger_shed_pulse(15)
    assert ctrl.loads[15] == before


if __name__ == "__main__":
    test_cooldown_and_relay_transitions()
    test_watchdog_fail_safe_on_dropout()
    test_critical_bus_protection()
    print("All NullGrid Pi harness tests passed.")
