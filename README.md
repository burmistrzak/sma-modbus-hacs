# SMA Modbus

Custom Home Assistant integration for **SMA** devices, utilizing the modernized Modbus stack.

The device-specific communication lives in the [`sma_modbus`](https://github.com/burmistrzak/sma-modbus) library, which is
**vendorized** under `custom_components/sma_modbus/sma_modbus/`, so this integration
is self-contained and installable through [HACS](https://hacs.xyz).

> [!WARNING]
> This is a **beta** integration, based on a partial agentic port of the core [Fronius](https://github.com/home-assistant/core/tree/dev/homeassistant/components/fronius) component.
> 
> While everything _works_ on my end, do not use it for anything else than testing
> and reporting bugs just yet.
>
> **You have been warned.**


## Supported Devices

- **Sunny Home Manager 2.0**
- **Sunny Boy Smart Energy 3.6-6.0**
- **Sunny Boy 3.0-6.0**
- **Sunny Tripower 3.0-6.0** <sup>untested</sup>

The integration checks the SMA manufacturer, device class, model and serial
number before using a new address. Discovery and polling use Modbus TCP
input register reads (function 04). No inverter web password is needed.

### Sunny Home Manager 2.0

Leave Unit ID on auto. The integration reads the label on unit 1 and grid
measurements on unit 2. Setup checks for at least one usable grid reading.
A zero reading is valid. If only the label is accessible, check your device's
Modbus configuration and firmware. [SMA's Home Manager manual, section
6.3](https://files.sma.de/downloads/HM-20-Modbus-NSD-TI-de-12.pdf#page=20)
describes Grid Guard restrictions on unit 2. This integration cannot log
in with Grid Guard or change device permissions.


## Installation (HACS)

1. Add this repository to HACS as a custom integration
   (*HACS → Integrations → ⋮ → Custom repositories*, category *Integration*).
2. Install **SMA Modbus**, then restart Home Assistant.
3. *Settings → Devices & Services → Add integration → SMA Modbus*.
4. Enter the IP/hostname and Modbus port (default 502). The device type is
   auto-detected. Optionally provide a Unit ID if auto-discovery fails.

> Modbus must be enabled on the device. Restrict access to trusted clients
> such as Home Assistant and never expose the Modbus port to the internet.
> Device identity checks can catch configuration errors but cannot authenticate
> a peer on an untrusted network. See [SMA's Modbus security guidance](https://manuals.sma.de/STP8-10-3AV-40/en-US/1129302539.html).

### What to expect

- Home Assistant retries setup after a temporary connection failure. If the
  device identity changes, verify the address and serial before reloading.
- The integration polls enabled sensors and device metadata every 30 seconds.
  To enable optional sensors, open the device's entity list in Home Assistant.
- An unsupported register makes its sensor unavailable. Reload the integration
  to probe it again, for example after a firmware update. Missing measurements
  such as unused phases on a single-phase inverter appear as unknown.

## Requirements

- Home Assistant 2026.9.0 or later
- Home Assistant installs the versions of `modbus-connection` and `tmodbus`
  pinned by its built-in Modbus integration. No Modbus YAML or hub is needed.


## Removal

1. *Settings → Devices & Services → SMA Modbus* → select the device → **Delete**.
   This removes the config entry and all entities.
2. In HACS, uninstall **SMA Modbus**, then restart Home Assistant.


## Development

Use Python 3.14 in a virtual environment. Tests run with temporary Home
Assistant storage and external sockets disabled. CI checks the minimum and
target Home Assistant versions with their respective Modbus libraries.

```bash
scripts/setup     # install dev / lint / test requirements
ruff check . && ruff format --check .
pytest
scripts/develop   # start Home Assistant with config/
```

## Disclaimer

This is an unofficial integration and in no way affiliated with SMA Solar Technology AG.
