# py_ulmo

Touch web display for NMEA 0183 navigation data (speed, course, position, ...).

## Running

```
ulmo [--host 0.0.0.0] [--http-port 8080] [--source {udp,serial}] ...
```

NMEA data is read from one of two sources, selected with `--source`:

| source | options | defaults |
|---|---|---|
| `udp` (default) | `--nmea-ip`, `--nmea-port` | `0.0.0.0`, `2433` |
| `serial` | `--serial-dev`, `--baud` | `/dev/serial0`, `4800` |

Options of the other source are rejected. For example:

```
ulmo --http-port 8080 --nmea-port 2433                                # UDP
ulmo --http-port 8080 --source serial --serial-dev /dev/ttyUSB0 --baud 9600   # USB GPS
```

If the serial device disappears (e.g. a USB receiver is unplugged) the display
keeps running, shows the data as stale and reopens the device every 2 seconds.

## Serial (TTL UART) on a Raspberry Pi

* Wire the NMEA device's TX to the Pi's RX (GPIO 15, pin 10) and connect GND.
  The Pi's UART is **3.3 V**: a 5 V or RS-232 / RS-422 NMEA output needs a level
  converter.
* With `raspi-config` → Interface Options → Serial Port, disable the login shell
  over serial and enable the serial hardware. The UART is then `/dev/serial0`.
* The user running `ulmo` must be in the `dialout` group (the systemd unit in
  `deploy/ulmo.service` already adds it).
