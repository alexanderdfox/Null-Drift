# NullGrid Pi — Radial Microgrid & Smart-Home Load Balancer

NullGrid adapts the **NullDrift 1P** circular control loop into a 16-sector feeder load balancer with a deterministic Python 3.9+ controller, optional Raspberry Pi hardware I/O (MCP3008 SPI0 ADC + BCM GPIO relays), an HTTP bridge server, and a radial web GUI.

## File Layout

Keep these files together in the same working directory (for example, `~/Downloads` or `/opt/nullgrid`):

* `nullgrid_pi_harness.py` — Deterministic `GridController`, unit tests, `Mcp3008SectorAdc` reader, `RPiGpioRelayDriver`, and `DryRunRelayDriver` fallbacks.
* `nullgrid_pi_server.py` — Zero-dependency `ThreadingHTTPServer` bridge running a background control loop, exposing `GET /`, `GET /api/state`, and `POST /api/command`.
* `nullgrid_pi_gui.html` — Radial load-balancer console with live GPIO relay indicators, watchdog timer, WebAudio sonification, and automatic local-simulation fallback when opened outside the server.
* `nullgrid_harness.py` — Standalone reference test harness (note: update `List[float] | None` to `Optional[List[float]]` if running on Python 3.9).

## Hardware Hookup (Raspberry Pi)

### SPI0 Telemetry (`Mcp3008SectorAdc`)

* Reads 8 analog channels (CT clamps / shunts / conditioning stages) on **SPI0 CE0** (`bus=0, device=0`) and expands them into 16 logical sectors (`EV-1`, `HVAC-N`, ..., `CRIT-BUS`, with `9`, `13`, and `15` treated as protected critical buses).
* If SPI is unavailable, falls back to `/tmp/nullgrid_loads.json` (expects `{"loads": [0.0..1.0 x 16]}`) or returns `None` to trigger hold-last-valid + watchdog logic.

### BCM GPIO Relays (`RPiGpioRelayDriver`, active-low optocoupler default)

| Role | BCM GPIO | Intended Function |
| :--- | :---: | :--- |
| `shave` | `17` | Duty-cycle load-shaving contactor / pilot |
| `shed` | `27` | Deferrable-load shed contactor |
| `island` | `22` | Grid-tie / island transfer control |
| `fault_led` | `23` | Watchdog / fault status indicator |

Safety note: Use opto-isolated relay boards and low-voltage pilot coils/contactors. Do not switch mains loads directly with Pi GPIO pins, and do not wire GPIO pins into thermostat terminal blocks.

## Running & Verification

### 1. Run Harness Unit Tests (Mac or Pi)

```bash
cd ~/Downloads
python3 nullgrid_pi_harness.py
```

### 2. Start the Server & GUI

```bash
cd ~/Downloads
python3 nullgrid_pi_server.py --port 8080 --dry-run
```

Open `http://<pi-ip>:8080/` (or `http://localhost:8080/`). On a Pi with hardware enabled (`pip install RPi.GPIO spidev` and SPI enabled via `raspi-config`), omit `--dry-run`.

### Common Startup Fixes

* **`ModuleNotFoundError: No module named 'nullgrid_pi_harness'`**: `cd` into the directory containing all three files before launching `nullgrid_pi_server.py`, or set `PYTHONPATH=/path/to/dir`.
* **`TypeError: unsupported operand type(s) for |` in `nullgrid_harness.py`**: Use `nullgrid_pi_harness.py` (Python 3.9+ `Optional[List[float]]`) or run with Python 3.10+.

## Using NullGrid With a Google Nest Thermostat

NullGrid is **not** a drop-in thermostat replacement—it has no room temperature sensor, humidity control, or `R/Y/G/W/O/B` relay staging. Instead, use a hub (such as Home Assistant) as a soft-setback coordinator so Nest handles comfort while NullGrid handles panel/feeder telemetry.

### Recommended Architecture

1. **Poll NullGrid telemetry:** Read `GET http://<pi-ip>:8080/api/state` every few seconds to track `state` (`NORMAL`, `SHAVE`, `SHED`, `HOLD`, `ISLAND`), `pressure`, `coherence`, and `time_since_valid_ingest`.
2. **Soft setback before hard cut:**
   * `NORMAL`: Keep normal Nest schedules/setpoints.
   * `SHAVE`: Nudge Nest cooling up (or heating down) by \~2–3°F first before relying on hard contactor shaving.
   * `SHED`: Apply a temporary deeper setback and shed non-critical deferrable loads while respecting the cooldown window.
   * `HOLD`: Pause automated setpoint nudges during maintenance.
   * `ISLAND`: Keep HVAC in a conservative/safe profile until bus coherence and resync stabilize.
3. **Avoid oscillation & pin conflicts:**
   * Add hysteresis/cooldowns in your hub automations so `pressure` bouncing around `0.38` does not chatter Nest setpoints.
   * Keep cloud OAuth/token handling and Nest API calls in the hub or a sidecar script rather than inside `nullgrid_pi_server.py`.

### Example Home Assistant REST Sensor

```yaml
rest:
  - resource: http://<pi-ip>:8080/api/state
    scan_interval: 5
    sensor:
      - name: "NullGrid State"
        value_template: "{{ value_json.state }}"
      - name: "NullGrid Pressure"
        value_template: "{{ value_json.pressure }}"
        unit_of_measurement: ""
      - name: "NullGrid Coherence"
        value_template: "{{ (value_json.coherence | float * 100) | round(1) }}"
        unit_of_measurement: "%"
```