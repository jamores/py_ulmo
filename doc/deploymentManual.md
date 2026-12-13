# Ulmo – Deployment Manual (Raspberry Pi Zero W)

> Version: draft for ulmo 1.0.0 · Target: Raspberry Pi Zero W / Zero 2 W running Raspberry Pi OS Lite

This manual takes a blank SD card to a Pi that starts Ulmo at boot. Commands
prefixed with `dev$` run on your development machine, `pi$` on the Raspberry Pi.

## 1. Overview

```mermaid
flowchart TB
    subgraph DEV["Development machine"]
        SRC["py_ulmo source"] --> WHL["ulmo-1.0.0-py3-none-any.whl<br/>+ dependency wheels"]
    end
    subgraph PI["Raspberry Pi Zero W"]
        VENV["/opt/ulmo (Python venv)"]
        SVC["systemd: ulmo.service"]
        VENV --> SVC
    end
    WHL -- "scp" --> VENV
    NMEA["NMEA source"] -- "UDP :1433/2433<br/>or UART / USB" --> SVC
    SVC -- "HTTP :80" --> CLIENTS["Browsers / Kindles"]
```

Deployment steps:

1. Choose the input topology (§2) and gather hardware (§3).
2. Prepare the SD card (§4).
3. Configure the serial port, if used (§5).
4. Install Ulmo into a virtual environment (§6).
5. Install and enable the systemd service (§7).
6. Verify (§8), and optionally harden (§9).

## 2. Choose the topology

### 2.1 UDP input (Wi-Fi NMEA gateway)

The Pi joins the Wi-Fi network created by the boat's NMEA-to-Wi-Fi gateway,
which broadcasts NMEA sentences as UDP datagrams. Display devices join the same
network.

```mermaid
flowchart LR
    INST["Instruments / GPS"] -->|NMEA 0183 / 2000| GW["Wi-Fi NMEA gateway<br/>(Access point, DHCP)<br/>e.g. 45.0.20.1"]
    GW -. "UDP broadcast<br/>src :2433 → dst :1433<br/>to 45.0.20.255" .-> PI["Pi Zero W<br/>ulmo --source udp"]
    PI -- "HTTP" --> KINDLE["Kindle"]
    GW <-->|Wi-Fi| KINDLE
```

> ⚠️ **Port check (important).** Ulmo listens on UDP port **2433** by default
> and the shipped `deploy/ulmo.service` passes `--nmea-port 2433`. The gateway
> recorded in `tests/test_in/capture_0*.pcapng` sends *from* port 2433 *to*
> port **1433**. Ulmo must listen on the **destination** port, so with that
> gateway use `--nmea-port 1433`. Check your gateway's settings (or capture with
> `tcpdump`, §8.3) before installing.

### 2.2 Serial input (GPS wired to the Pi)

A GPS receiver or NMEA talker is wired to the Pi's UART (3.3 V TTL) or plugged
in via USB. The Pi provides the Wi-Fi network itself (access point mode) or
joins an existing one.

```mermaid
flowchart LR
    GPS["GPS module<br/>(3.3 V TTL)"] -->|"TX → GPIO15 / RXD (pin 10)<br/>GND → pin 6"| PI["Pi Zero W<br/>ulmo --source serial"]
    USB["USB GPS dongle"] -->|/dev/ttyUSB0 or /dev/ttyACM0| PI
    PI -- "Wi-Fi (AP or client)" --> KINDLE["Kindle / phone"]
```

## 3. Hardware and software requirements

| Item | Requirement / recommendation |
|---|---|
| Board | Raspberry Pi Zero W (ARMv6, 512 MB) – also works on Zero 2 W, 3, 4, 5 |
| SD card | ≥ 8 GB, A1 class, good brand (endurance cards preferred on a boat) |
| Power | 5 V / ≥ 1 A micro-USB. On board: a quality 12 V → 5 V USB converter; Pi Zero W draws ~100–250 mA |
| OS | Raspberry Pi OS **Lite 32-bit** (Bookworm or newer). The Zero W only runs 32-bit (armhf) images |
| Python | ≥ 3.8 on the target (Bookworm ships 3.11). CI tests on 3.14 |
| Python deps | `pynmea2`, `pyserial` – both pure Python, no compiler needed |
| Serial wiring (optional) | NMEA TX → GPIO 15 (RXD, header pin 10), GND → any GND pin (e.g. pin 6). **3.3 V logic only.** |
| Level converter (optional) | Required for 5 V TTL, RS-232 or RS-422 / NMEA 0183 differential outputs (e.g. MAX3232 for RS-232, an RS-422 receiver/opto-isolator for NMEA 0183) |

> ⚠️ Feeding 5 V or RS-232 (±12 V) into a GPIO pin will destroy the Pi.

## 4. Prepare the SD card

1. Install **Raspberry Pi Imager** on the development machine.
2. Choose *Raspberry Pi Zero W* → *Raspberry Pi OS (other)* → *Raspberry Pi OS Lite (32-bit)*.
3. In *OS customisation* (Edit settings):
   * Hostname: `ulmo`
   * Username / password: e.g. `pi` / *a strong password*
   * Wi-Fi: SSID and password of the network the Pi will join (the NMEA gateway's
     network for §2.1), Wi-Fi country
   * Locale / timezone
   * *Services*: enable SSH (preferably with public-key authentication)
4. Write the card, insert it in the Pi, power on. First boot takes a few minutes on a Zero W.
5. Log in:

   ```bash
   dev$ ssh pi@ulmo.local          # or the IP shown in the gateway / router DHCP list
   pi$  sudo apt update && sudo apt full-upgrade -y
   pi$  sudo apt install -y python3-venv
   pi$  python3 --version         # must be >= 3.8
   ```

### 4.1 Give the Pi a fixed address (recommended)

Kindles and many embedded browsers cannot resolve `ulmo.local`, so users will
type an IP address. Make it stable either with a DHCP reservation on the
gateway / router, or statically on the Pi (NetworkManager, Bookworm):

```bash
pi$ nmcli connection show                        # find the Wi-Fi connection name
pi$ sudo nmcli connection modify "preconfigured" \
        ipv4.method manual ipv4.addresses 45.0.20.50/24 \
        ipv4.gateway 45.0.20.1 ipv4.dns 45.0.20.1
pi$ sudo nmcli connection up "preconfigured"
```

(Replace the connection name and addresses with those of your network; choose
an address outside the gateway's DHCP pool.)

### 4.2 Pi as Wi-Fi access point (serial topology without an existing network)

```bash
pi$ sudo nmcli device wifi hotspot ifname wlan0 ssid ULMO password 'choose-a-password'
pi$ sudo nmcli connection modify Hotspot connection.autoconnect yes
```

The Pi is then reachable at `10.42.0.1`. Note that a Zero W has a single Wi-Fi
radio: in AP mode it cannot simultaneously join another network.

## 5. Serial port configuration (serial topology only)

Skip this section for UDP input or a USB GPS.

1. Enable the UART hardware and disable the serial login console:

   ```bash
   pi$ sudo raspi-config
   #   Interface Options → Serial Port
   #     "login shell accessible over serial?"  → No
   #     "serial port hardware enabled?"        → Yes
   ```

   Non-interactive equivalent:

   ```bash
   pi$ sudo raspi-config nonint do_serial_cons 1   # 1 = disable console
   pi$ sudo raspi-config nonint do_serial_hw 0     # 0 = enable UART
   ```

2. *(Recommended on Zero W)* On the Zero W the full PL011 UART is used by
   Bluetooth and `/dev/serial0` points to the **mini UART**, whose baud rate
   depends on the core clock. `enable_uart=1` (set by raspi-config) pins the
   clock, which is enough for 4800/9600 baud. If Bluetooth is not needed, give
   the PL011 to the GPIO header instead – add to `/boot/firmware/config.txt`
   (`/boot/config.txt` on older releases):

   ```ini
   dtoverlay=disable-bt
   ```

   then:

   ```bash
   pi$ sudo systemctl disable hciuart
   ```

3. Reboot and check:

   ```bash
   pi$ sudo reboot
   pi$ ls -l /dev/serial0                 # -> ttyAMA0 (PL011) or ttyS0 (mini UART)
   pi$ stty -F /dev/serial0 4800 raw && timeout 5 cat /dev/serial0
   # expect lines such as $GPRMC,...  (use your device's baud rate)
   ```

   USB receivers appear as `/dev/ttyUSB0` or `/dev/ttyACM0`; prefer the stable
   `/dev/serial/by-id/...` path in the service definition.

## 6. Install Ulmo

Debian-based systems (Bookworm and newer) forbid `pip install` into the system
Python (PEP 668), so Ulmo is installed in a dedicated virtual environment
under `/opt/ulmo`.

### 6.1 Build the wheel (development machine)

```bash
dev$ cd py_ulmo
dev$ tox -e py314,release                                 # run the tests, then build dist/ulmo-<version>-py3-none-any.whl
dev$ python -m pip download -d dist --only-binary=:all: pynmea2 pyserial   # for offline install
dev$ scp dist/ulmo-1.0.0-py3-none-any.whl dist/pynmea2-*.whl dist/pyserial-*.whl pi@ulmo.local:/tmp/
```

`tox -e release` builds the wheel through `setup.py`. The package name,
version, author and description come from `ulmo/__about__.py`, and the web
assets `ulmo/www/*` are included through `package_data`. It first clears the
old setuptools `build/` folder and finally lists the wheel's contents, so check
that list before copying. `dist/` keeps the wheels of earlier versions, so
copy the version you mean to deploy. Bump `__version__` in
`ulmo/__about__.py` before building a new release.

### 6.2 Install on the Pi

```bash
pi$ sudo python3 -m venv /opt/ulmo
pi$ sudo /opt/ulmo/bin/pip install --no-index --find-links /tmp /tmp/ulmo-1.0.0-py3-none-any.whl
#   (with Internet access on the Pi, drop "--no-index --find-links /tmp")
pi$ /opt/ulmo/bin/ulmo --help
```

Alternative (Pi with Internet access, from source):

```bash
pi$ sudo apt install -y git
pi$ git clone <repository-url> ~/py_ulmo
pi$ sudo /opt/ulmo/bin/pip install ~/py_ulmo
```

### 6.3 First manual run

```bash
pi$ /opt/ulmo/bin/ulmo --http-port 8080 --nmea-port 1433             # UDP (adjust port, §2.1)
pi$ /opt/ulmo/bin/ulmo --http-port 8080 --source serial \
        --serial-dev /dev/serial0 --baud 4800                         # serial
pi$ /opt/ulmo/bin/ulmo --http-port 8080 --source emulation       # demo: replay bundled capture
```

Open `http://<pi-address>:8080/` in a browser; stop with `Ctrl+C`.
(Running a serial source by hand requires your user to be in the `dialout`
group – it is by default for the first user on Raspberry Pi OS.)

### 6.4 Command-line reference

| Option | Default | Applies to | Description |
|---|---|---|---|
| `--host` | `0.0.0.0` | all | HTTP listen address (`0.0.0.0` = all interfaces) |
| `--http-port` | `8080` | all | HTTP port |
| `--source` | `udp` | all | `udp`, `serial` or `emulation` |
| `--nmea-ip` | `0.0.0.0` | udp | Local address to bind the UDP socket to. Keep `0.0.0.0` to receive broadcasts |
| `--nmea-port` | `2433` | udp | UDP port NMEA datagrams are **sent to** |
| `--serial-dev` | `/dev/serial0` | serial | Serial device path or pyserial URL |
| `--baud` | `4800` | serial | Line speed (4800 is the NMEA 0183 standard; many GPS modules use 9600) |
| `--pcap-file` | bundled `capture_synthetic.pcapng` | emulation | pcapng capture whose UDP NMEA packets (source port 2433) are replayed in a loop, with their original timing |

Using an option of the non-selected source is an error
(e.g. `--baud` with `--source udp`).

## 7. Run as a systemd service

The repository ships [`deploy/ulmo.service`](../deploy/ulmo.service). Copy it and
adapt `ExecStart` to the venv path and the chosen source:

```bash
pi$ sudo cp ~/py_ulmo/deploy/ulmo.service /etc/systemd/system/ulmo.service   # or scp it
pi$ sudo nano /etc/systemd/system/ulmo.service
```

Example for the UDP gateway topology (port per §2.1):

```ini
[Unit]
Description=Ulmo NMEA web display
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/opt/ulmo/bin/ulmo --http-port 80 --nmea-port 1433
#ExecStart=/opt/ulmo/bin/ulmo --http-port 80 --source serial --serial-dev /dev/serial0 --baud 4800
DynamicUser=yes
SupplementaryGroups=dialout
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=on-failure
RestartSec=5
LogLevelMax=warning

[Install]
WantedBy=multi-user.target
```

What the unit does:

| Directive | Purpose |
|---|---|
| `DynamicUser=yes` | Runs as a throw-away unprivileged user – no account to manage, no write access to the system |
| `SupplementaryGroups=dialout` | Grants access to serial devices |
| `AmbientCapabilities=CAP_NET_BIND_SERVICE` | Allows binding port 80 without root |
| `Restart=on-failure`, `RestartSec=5` | Restarts the process 5 s after a crash or a start-up failure (e.g. port in use) |
| `LogLevelMax=warning` | Only warnings and errors reach the journal (fewer SD-card writes) |

Enable and start:

```bash
pi$ sudo systemctl daemon-reload
pi$ sudo systemctl enable --now ulmo
pi$ systemctl status ulmo
pi$ journalctl -u ulmo -f
```

> A missing serial device does **not** stop the service: Ulmo keeps running,
> shows data as stale and retries the device every 2 s. Only a failure to open
> it at start-up, or a busy HTTP port, makes the process exit (and systemd
> restart it).

## 8. Verification

### 8.1 Service and ports

```bash
pi$ systemctl is-active ulmo                      # active
pi$ sudo ss -ulpn | grep ulmo                     # UDP socket on the NMEA port
pi$ sudo ss -tlpn | grep ulmo                     # TCP :80
```

### 8.2 HTTP API

```bash
dev$ curl -s http://<pi-address>/api/fields
dev$ curl -s http://<pi-address>/api/data
{"t":1765631527.3,"v":{"speed":["6.4",true],"course":["087",true],"time":["14:32:07",true],...}}
```

Each value is `[text, fresh]`; `[null,false]` means no data. Finally open
`http://<pi-address>/` on a display device.

### 8.3 No data? Check the NMEA input

```bash
pi$ sudo apt install -y tcpdump
pi$ sudo tcpdump -n -i wlan0 -A udp                # which ports does the gateway use?
```

Look at the **destination** port of the gateway's packets and match `--nmea-port`.

### 8.4 Test without a boat

From the development machine, replay a recorded capture to the Pi
(the replay sends unicast to the given host/port):

```bash
dev$ tox -e replay -- tests/test_in/capture_synthetic.pcapng --host <pi-address> --port <nmea-port> --loop
```

The synthetic capture changes every value every second, which makes it easy
to see that all cells update.

## 9. Hardening for on-board use (optional)

| Measure | How | Why |
|---|---|---|
| Volatile journal | `/etc/systemd/journald.conf`: `Storage=volatile`, then `sudo systemctl restart systemd-journald` | Keeps logs in RAM, reduces SD-card wear |
| Read-only root (overlay FS) | `sudo raspi-config` → Performance Options → Overlay File System → enable | Survives abrupt power loss; disable it again before updating |
| Disable unneeded services | e.g. `sudo systemctl disable --now bluetooth hciuart` (if unused) | Less CPU, less power |
| Firewall | Allow only HTTP and the NMEA UDP port (e.g. `nftables`/`ufw`) | Ulmo has no authentication |
| Clock | No RTC on the Pi; displayed TIME comes from GPS, not from the Pi clock | Nothing to do, but expect log timestamps to be wrong without network time |

## 10. Updating and removal

Update:

```bash
dev$ tox -e py314,release && scp dist/ulmo-<version>-py3-none-any.whl pi@ulmo.local:/tmp/
pi$  sudo /opt/ulmo/bin/pip install --upgrade --no-deps /tmp/ulmo-<version>-py3-none-any.whl
pi$  sudo systemctl restart ulmo
```

Display devices pick up the new pages automatically (assets are served with
`Cache-Control: no-cache` and an ETag).

Remove:

```bash
pi$ sudo systemctl disable --now ulmo
pi$ sudo rm /etc/systemd/system/ulmo.service && sudo systemctl daemon-reload
pi$ sudo rm -rf /opt/ulmo
```

## 11. Deployment checklist

- [ ] Topology chosen; NMEA destination port (UDP) or device + baud (serial) known
- [ ] Serial levels are 3.3 V TTL (or a converter is fitted)
- [ ] Raspberry Pi OS Lite 32-bit installed, SSH works, system updated
- [ ] Fixed IP or DHCP reservation for the Pi
- [ ] UART enabled / console disabled (serial only)
- [ ] `/opt/ulmo/bin/ulmo --help` works
- [ ] `/etc/systemd/system/ulmo.service` `ExecStart` points to `/opt/ulmo/bin/ulmo` with the right options
- [ ] `systemctl is-active ulmo` → `active`, survives a reboot
- [ ] `/api/data` shows `fresh: true` values with the real NMEA source
- [ ] Display devices bookmarked with their layouts (see the User Manual)
