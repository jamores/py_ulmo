# Ulmo – User Manual

> Version: draft for ulmo 1.0.0

## 1. What Ulmo is

Ulmo is a **large-digit navigation display**. A small computer on board
(typically a Raspberry Pi Zero W) listens to the boat's NMEA 0183 navigation
data and publishes it as a web page. Any device with a web browser on the same
Wi-Fi network – an e-ink Kindle, a tablet, a phone, a laptop – can open that
page and becomes a repeater display.

```mermaid
flowchart LR
    NMEA["GPS / NMEA gateway"] --> ULMO["Ulmo box"]
    ULMO -->|Wi-Fi| D1["Kindle at the helm"]
    ULMO -->|Wi-Fi| D2["Phone in the cockpit"]
    ULMO -->|Wi-Fi| D3["Tablet at the chart table"]
```

Key properties:

* **No app to install** – only a web browser is needed.
* **Each display is configured independently** – the helm Kindle can show
  SPEED and COURSE while the chart-table tablet shows LAT / LON.
* **Designed for e-ink** – black on white, huge digits, the screen is only
  redrawn when a value actually changes.
* **Honest about data quality** – old or missing data is shown greyed out or
  as `---`, never as if it were current.

## 2. Opening the display

1. Connect your device to the same Wi-Fi network as the Ulmo box.
2. Open the browser and enter the Ulmo address given by whoever installed it,
   for example:

   ```
   http://192.168.1.50/          (box installed on port 80)
   http://192.168.1.50:8080/     (box installed on the default port 8080)
   ```

   On networks that support it, the host name also works, e.g. `http://ulmo.local/`.
3. Bookmark the page (see §5 – the bookmark also stores the screen layout).

> **Kindle:** use *Menu → Experimental Browser*, type the address, then
> *Menu → Bookmark this page*. Disable the screen saver while sailing if your
> Kindle allows it.

## 3. Reading the display

The screen is divided into 1 to 4 **cells**. Each cell shows one value:

```
┌───────────────────────┬───────────────────────┐
│ SPEED kn              │ COURSE °              │
│                       │                       │
│        6.4            │        087            │
│                       │                       │
├───────────────────────┼───────────────────────┤
│ SATS                  │ TIME UTC              │
│                       │                       │
│         9             │     14:32:07          │
│                       │                    ┌──┴──────┐
│                       │                    │ NO LINK │
└───────────────────────┴────────────────────┴─────────┘
```

* **Top-left label** – the name of the value and its unit.
* **Big number** – the value, automatically sized to fill the cell.
* **Black digits** – the value is current (received within the last 3 seconds).
* **Grey digits** – the value is *stale*: it is the last value known, but no
  fresh data has arrived for more than 3 seconds.
* **`---`** – no valid value is available (never received, empty in the NMEA
  data, or the connection to the Ulmo box is lost).
* **`NO LINK` box (bottom right)** – your device cannot reach the Ulmo box.
  The display keeps retrying automatically and the box disappears as soon as
  the link is back.

### 3.1 Available values

| Value | Label | Unit | Format / example | Notes |
|---|---|---|---|---|
| Speed over ground | `SPEED` | kn | `6.4` | One decimal. |
| Course over ground | `COURSE` | ° (true) | `087` | Three digits, 000–359. |
| Time | `TIME` | UTC | `14:32:07` | Satellite time, always UTC (not local time). |
| Satellites | `SATS` | – | `9` | Number of satellites used in the fix. |
| Fix quality | `FIX` | – | `GPS` | See table below. |
| Altitude | `ALT` | m | `12.5` | Antenna height above mean sea level. |
| Latitude | `LAT` | – | `41°06.482'N` | Degrees and decimal minutes. |
| Longitude | `LON` | – | `002°11.350'E` | Degrees and decimal minutes. |
| Speed through water | `STW` | kn | `5.2` | Boat speed log (`VHW`). One decimal. |
| Heading (true) | `HDG` | °T | `245` | Compass heading, true (`VHW`). |
| Heading (magnetic) | `HDG` | °M | `244` | Compass heading, magnetic (`VHW`). |
| Apparent wind angle | `AWA` | ° | `045` | Relative to the bow, 000–359 clockwise (`MWV`, reference R). |
| Apparent wind speed | `AWS` | kn | `12.5` | (`MWV`, reference R), converted to knots. |
| True wind angle | `TWA` | ° | `310` | Relative to the bow, 000–359 clockwise (`MWV`, reference T). |
| True wind speed | `TWS` | kn | `9.8` | (`MWV`, reference T), converted to knots. |

Fix quality values:

| Shown | Meaning |
|---|---|
| `NO FIX` | Receiver has no position |
| `GPS` | Normal GPS fix |
| `DGPS` | Differential GPS fix (more accurate) |
| `RTK` / `RTK F` | RTK fixed / float (survey-grade receivers) |
| `DR` | Dead reckoning (estimated, no satellites) |
| a number | Any other code reported by the receiver |

> The available values depend on what your NMEA source sends. For instance a
> source that sends only `RMC` sentences will show SPEED, COURSE, TIME, LAT and
> LON, while SATS, FIX and ALT stay at `---` (they need `GGA`). Water speed and
> heading need `VHW` (speed log / compass), wind needs `MWV` (wind instrument);
> apparent and true wind are shown only if the instrument sends that reference.

## 4. Configuring a display

**Tap anywhere on the data screen** to open the *View settings* page.

```
 View settings
 ─────────────
 Orientation   [ AUTO ][PORTRAIT][LANDSCAPE]
 Divisions     [ 1 ][ 2 ][ 3 ][ 2×2 ]
 Data          TOP / LEFT   [ SPEED (kn)      ▼]
               SECOND       [ COURSE (°)      ▼]
 Refresh (s)   [ 1 ][ 2 ][ 3 ][ 5 ]

               [ CANCEL ]   [ SAVE ]
```

| Setting | Options | Effect |
|---|---|---|
| **Orientation** | AUTO, PORTRAIT, LANDSCAPE | AUTO follows the device. PORTRAIT/LANDSCAPE rotate the drawing by 90° when the device is held the other way – useful for a Kindle mounted sideways whose browser does not rotate. |
| **Divisions** | 1, 2, 3, 2×2 | Number of cells. With 2 or 3 cells they are placed side by side on a wide screen and stacked on a tall one. |
| **Data** | one selector per cell | Which value each cell shows. The same value may be used twice. |
| **Refresh** | 1, 2, 3, 5 seconds | How often the display asks for new data. Use a longer period to save battery or reduce e-ink flashing. |

Press **SAVE** to store the settings on this device and go back to the
display, or **CANCEL** to discard the changes.

Settings are stored **in the browser of each device**, not on the Ulmo box.
Clearing the browser data resets the display to its defaults
(2 cells: SPEED + COURSE, AUTO orientation, 1 s refresh).

## 5. Bookmarks and shareable layouts

The current layout is always visible at the end of the address, e.g.:

```
http://192.168.1.50/#o=a&l=2&c=speed,course,sats,time&r=1
```

| Key | Meaning | Values |
|---|---|---|
| `o` | orientation | `a` auto, `p` portrait, `l` landscape |
| `l` | layout (divisions) | `1`, `2`, `3`, `4` (= 2×2) |
| `c` | cell contents, in order | comma-separated keys: `speed`, `course`, `time`, `sats`, `fix`, `alt`, `lat`, `lon`, `stw`, `hdg`, `hdg_m`, `awa`, `aws`, `twa`, `tws` |
| `r` | refresh period (s) | `1`–`5` |

Opening such an address applies (and stores) that layout on the device. This
lets you:

* prepare one bookmark per preferred screen (e.g. *"Helm"*: `#o=l&l=2&c=speed,course&r=1`,
  *"Position"*: `#o=a&l=2&c=lat,lon&r=2`);
* copy a configured layout to another device by sending it the address.

Ready-made examples:

| Purpose | Address suffix |
|---|---|
| Speed only, giant digits | `#o=a&l=1&c=speed&r=1` |
| Helm: speed + course, landscape | `#o=l&l=2&c=speed,course&r=1` |
| Position | `#o=a&l=2&c=lat,lon&r=2` |
| GPS health | `#o=a&l=4&c=fix,sats,alt,time&r=3` |
| Wind | `#o=a&l=4&c=awa,aws,twa,tws&r=1` |

## 6. Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Page does not load at all | Device not on the right Wi-Fi, wrong address, or Ulmo box off | Check Wi-Fi, address and port; power-cycle the box. |
| `NO LINK` shown | Wi-Fi dropped or box rebooting | Wait – the display retries on its own (at most every 10 s). |
| All values `---` or grey | The box runs but receives no NMEA data | Check the GPS / NMEA gateway is on and connected; see the deployment manual. |
| Only some values `---` | The NMEA source does not send the sentence needed (e.g. no `GGA` → no SATS/FIX/ALT) or the field is empty (e.g. no fix yet) | Normal; wait for a fix or configure the source to send the sentence. |
| Values grey after a few seconds | Data arrives irregularly or has stopped | Check the NMEA source; values are grey if older than 3 s. |
| Settings lost | Browser data cleared or private browsing | Re-open your bookmark with the layout in the address. |
| Page shows "Ulmo needs JavaScript enabled" | JavaScript disabled in the browser | Enable JavaScript. |

## 7. Safety note

Ulmo is a **repeater display** for convenience. It is not a certified
navigation instrument; always cross-check with the primary instruments and
paper charts. Grey values and the `NO LINK` indicator exist to warn you that
the displayed information may be out of date – do not ignore them.
