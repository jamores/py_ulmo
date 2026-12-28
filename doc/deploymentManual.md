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

| Situation | Topology | Wi-Fi interfaces |
|---|---|---|
| UDP gateway, and the displays can join the gateway's Wi-Fi | §2.1 | 1 (built-in) |
| Serial / USB GPS | §2.2 | 1 (built-in) |
| UDP gateway, but the displays should join a Wi-Fi network hosted by Ulmo | §2.3 | 2 (built-in + USB adapter) |

If the first row describes your boat, the built-in Wi-Fi is enough: a second
interface only adds hardware and power draw.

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

### 2.3 UDP input with Ulmo as Wi-Fi host (two interfaces)

The Pi creates its own Wi-Fi network for the displays on one interface, and
joins the NMEA gateway's network on the other. Use it when the gateway accepts
few clients, when its password should not be shared, or when the displays need
an Ulmo address that never changes (`http://10.42.0.1/`).

```mermaid
flowchart LR
    GW["Wi-Fi NMEA gateway<br/>(access point)<br/>e.g. 45.0.20.1"]
    subgraph PI["Pi Zero W"]
        W1["wlan1 (USB adapter)<br/>client, e.g. 45.0.20.50"]
        ULMO["ulmo --source udp"]
        W0["wlan0 (built-in)<br/>access point, 10.42.0.1"]
        W1 --> ULMO --> W0
    end
    GW -. "UDP broadcast<br/>dst :1433" .-> W1
    W0 -- "HTTP, Wi-Fi 'ULMO'" --> KINDLE["Kindle / phone"]
```

| Interface | Role | Address | Used for |
|---|---|---|---|
| `wlan0` | Access point (host) | `10.42.0.1/24`, serves DHCP | Displays, HTTP, SSH |
| `wlan1` | Client of the NMEA gateway | from the gateway, or fixed | NMEA datagrams (UDP) |

The NMEA source's Wi-Fi network, which `wlan1` joins:

| Setting | Value |
|---|---|
| SSID | `OCENAV60981` |
| Password | not published here: ask the system's owner, and use it in place of `<gateway password>` below |

The setup is in §4.3. The port check of §2.1 applies here too.

## 3. Hardware and software requirements

| Item | Requirement / recommendation |
|---|---|
| Board | Raspberry Pi Zero W (ARMv6, 512 MB) – also works on Zero 2 W, 3, 4, 5 |
| SD card | ≥ 8 GB, A1 class, good brand (endurance cards preferred on a boat) |
| Power | 5 V / ≥ 1 A micro-USB. On board: a quality 12 V → 5 V USB converter; Pi Zero W draws ~100–250 mA |
| Second Wi-Fi interface (§2.3 only) | USB Wi-Fi adapter with a driver included in the Raspberry Pi OS kernel, plus a micro-USB OTG adapter. It uses the Zero W's only USB data port, so a USB GPS would also need a hub. Allow for the adapter's extra current: use a ≥ 2 A supply |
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
     network for §2.1, see the table in §2.3; any network you can reach the Pi on for §2.3), Wi-Fi country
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

### 4.1 Join the gateway's Wi-Fi and fix the Pi's address (topology §2.1)

Skip this section if the Pi is the access point (§4.2, §4.3): the displays then
always use `10.42.0.1`.

1. Connect the built-in Wi-Fi to the NMEA gateway. Skip this step if you already
   entered the gateway's network in Raspberry Pi Imager (§4, step 3).

   Do it after the `apt` commands of §4, step 5: they need Internet access,
   which the gateway may not provide.

   ```bash
   pi$ sudo nmcli connection add type wifi con-name ulmo-nmea ifname wlan0 ssid 'OCENAV60981' \
           wifi.powersave 2 \
           wifi-sec.key-mgmt wpa-psk wifi-sec.psk '<gateway password>' \
           connection.autoconnect yes connection.autoconnect-priority 10 \
           connection.autoconnect-retries 0
   ```

   The options are explained in §4.3, step 3. The connection created by Imager
   remains as a fallback when the gateway is out of range at boot.

2. *(Recommended)* Give the Pi a fixed address. Kindles and many embedded
   browsers cannot resolve `ulmo.local`, so users will type an IP address. Make
   it stable either with a DHCP reservation on the gateway, or on the Pi:

   ```bash
   pi$ sudo nmcli connection modify ulmo-nmea \
           ipv4.method manual ipv4.addresses 45.0.20.50/24 \
           ipv4.gateway 45.0.20.1 ipv4.dns 45.0.20.1
   ```

   Replace the addresses with those of your network, and choose one outside the
   gateway's DHCP pool. If you skipped step 1, use the name of the existing
   connection instead of `ulmo-nmea` (`nmcli connection show` lists it, e.g.
   `preconfigured`).

3. Switch to the gateway's network. This ends an SSH session that came in
   through another network: join `OCENAV60981` on the development machine, then
   log in again.

   ```bash
   pi$  sudo nmcli connection up ulmo-nmea
   dev$ ssh pi@45.0.20.50               # or the address given by the gateway
   pi$  nmcli device status             # wlan0: connected, ulmo-nmea
   ```

### 4.2 Pi as Wi-Fi access point (serial topology without an existing network)

```bash
pi$ sudo nmcli device wifi hotspot ifname wlan0 ssid ULMO password 'choose-a-password'
pi$ sudo nmcli connection modify Hotspot connection.autoconnect yes
```

The Pi is then reachable at `10.42.0.1`. With this setup `wlan0` is dedicated
to the access point; to join another network at the same time, add a second
interface (§4.3).

### 4.3 Access point on `wlan0`, NMEA gateway on `wlan1` (topology §2.3)

1. While the Pi still has Internet access, install the tools used below, then
   plug in the USB adapter and identify both interfaces:

   ```bash
   pi$ sudo apt install -y dnsmasq-base ethtool
   pi$ nmcli device status                               # two devices of type "wifi"
   pi$ readlink /sys/class/net/wlan*/device/driver       # the built-in one ends in "brcmfmac"
   pi$ sudo ethtool -P wlan0                             # permanent MAC address
   pi$ sudo ethtool -P wlan1
   ```

   The names can be swapped from one boot to the next. The profiles below are
   therefore tied to the MAC addresses, so each radio keeps its role. If the
   built-in interface is not `wlan0` on your Pi, use its actual name in the
   commands of this manual.

2. Create the access point on the built-in interface:

   ```bash
   pi$ AP_MAC=<MAC of the built-in interface>
   pi$ sudo nmcli connection add type wifi con-name ulmo-ap ifname '*' ssid ULMO \
           wifi.mode ap wifi.band bg wifi.channel 6 wifi.mac-address "$AP_MAC" \
           wifi-sec.key-mgmt wpa-psk wifi-sec.psk 'choose-a-password' \
           ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled \
           connection.autoconnect yes connection.autoconnect-priority 10
   ```

   The password needs at least 8 characters. Prefer a channel (1, 6 or 11) that
   the gateway does not use. `ipv4.method shared` makes the Pi hand out
   addresses to the displays.

3. Create the client connection to the gateway on the USB adapter:

   ```bash
   pi$ NMEA_MAC=<MAC of the USB adapter>
   pi$ sudo nmcli connection add type wifi con-name ulmo-nmea ifname '*' ssid 'OCENAV60981' \
           wifi.mac-address "$NMEA_MAC" wifi.powersave 2 \
           wifi-sec.key-mgmt wpa-psk wifi-sec.psk '<gateway password>' \
           connection.autoconnect yes connection.autoconnect-priority 10 \
           connection.autoconnect-retries 0
   ```

   For another gateway, replace the SSID and password; if its network is open,
   leave out the `wifi-sec` line.
   `wifi.powersave 2` turns power saving off, which helps to receive broadcasts
   reliably. `autoconnect-retries 0` keeps trying for as long as the gateway is
   switched off.

   Gateways that broadcast need nothing more. If yours sends to one specific
   address, give `ulmo-nmea` a fixed address as in §4.1, step 2, and enter that address
   in the gateway.

4. Reboot. This ends an SSH session that came in through `wlan0`: join the
   `ULMO` Wi-Fi network and log in again at its address.

   ```bash
   pi$  sudo reboot
   dev$ ssh pi@10.42.0.1
   pi$  nmcli device status             # wlan0: ulmo-ap, wlan1: ulmo-nmea
   pi$  ip -4 -brief address            # wlan0: 10.42.0.1/24, wlan1: gateway's network
   ```

   The Wi-Fi connection created by Raspberry Pi Imager remains as a fallback
   with a lower priority.

The two networks must use different subnets. If the gateway also uses
`10.42.0.x`, change `ipv4.addresses` of `ulmo-ap`, e.g. to `10.43.0.1/24`.

**Ulmo options.** Neither interface is named on the Ulmo command line; the
defaults already cover both:

| Option | Value | Why |
|---|---|---|
| `--nmea-ip` | leave at `0.0.0.0` | This is a *local* address to listen on, **not the gateway's address**: with the gateway's IP, Ulmo fails to start. With the Pi's own `wlan1` address, Linux does not deliver broadcasts to it |
| `--nmea-port` | the gateway's destination port, e.g. `1433` | See §2.1 |
| `--host` | leave at `0.0.0.0` | Serves the page on the access point (and on `wlan1`) |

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
| `--nmea-ip` | `0.0.0.0` | udp | Local address to bind the UDP socket to, not the address of the NMEA source. Keep `0.0.0.0` to receive broadcasts |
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

Example for the UDP gateway topologies §2.1 and §2.3 (port per §2.1):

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

With two interfaces (§2.3), the gateway is on `wlan1`: use `-i wlan1`. If nothing
arrives, check with `nmcli device status` that `wlan1` is connected to `ulmo-nmea`.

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
| Firewall | Allow only HTTP and the NMEA UDP port (e.g. `nftables`/`ufw`) | Ulmo has no authentication. With two interfaces (§2.3), accept the NMEA port on `wlan1` only, otherwise any device on the `ULMO` network can send it data. Keep DHCP and DNS open on `wlan0` for the displays, and SSH if you use it |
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
- [ ] Pi connected to the gateway's Wi-Fi (UDP only)
- [ ] Fixed IP or DHCP reservation for the Pi (not needed when the Pi is the access point)
- [ ] Two interfaces (§2.3 only): after a reboot, `wlan0` runs `ulmo-ap`, `wlan1` runs `ulmo-nmea`, and a display opens `http://10.42.0.1/`
- [ ] UART enabled / console disabled (serial only)
- [ ] `/opt/ulmo/bin/ulmo --help` works
- [ ] `/etc/systemd/system/ulmo.service` `ExecStart` points to `/opt/ulmo/bin/ulmo` with the right options
- [ ] `systemctl is-active ulmo` → `active`, survives a reboot
- [ ] `/api/data` shows `fresh: true` values with the real NMEA source
- [ ] Display devices bookmarked with their layouts (see the User Manual)
