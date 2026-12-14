# Ulmo – Technical Manual

> Version: draft for ulmo 1.0.0 · Audience: embedded / software engineers maintaining or extending Ulmo

## 1. Purpose and scope

Ulmo turns a stream of NMEA 0183 sentences into a web display that is usable
on very constrained clients (old e-ink Kindle browsers) and runs on a very
constrained server (Raspberry Pi Zero W: single-core ARM11 @ 1 GHz, 512 MB RAM,
SD card storage). This document describes the design, the runtime behaviour
and the interfaces needed to maintain and extend it.

### 1.1 Design goals and constraints

| Goal / constraint | Design consequence |
|---|---|
| Runs on a Pi Zero W | Pure Python, stdlib HTTP server, only two pure-Python dependencies (`pynmea2`, `pyserial`); no framework, no database |
| Minimal SD-card wear | No files written at run time; per-request logging disabled; journal limited to warnings |
| Clients are old e-ink browsers | ES5-only JavaScript, XHR polling (no WebSocket / fetch), DOM touched only when a value changes, black/white UI |
| Many independent displays | All view configuration lives in the client (URL hash + `localStorage`); the server is stateless per client |
| Never show stale data as current | Per-value freshness flag computed from the age of the source sentence |
| Robust to bad input and disconnects | Malformed sentences ignored; source reopened automatically on I/O errors |
| Testability | Source abstraction (UDP / serial / `loop://`), recorded and synthetic pcaps, 100 % line coverage enforced in CI |

## 2. Repository layout

```
py_ulmo/
├── ulmo/
│   ├── __about__.py      # title, brief, version, author (read by setup.py and the HTTP Server header)
│   ├── __main__.py       # `python -m ulmo` → ulmo.web.main()
│   ├── data.py           # acquisition: sources, listener thread, NMEA parsing, field model
│   ├── web.py            # HTTP server, JSON API, CLI, process lifecycle
│   └── www/              # client: served from memory by web.py
│       ├── index.html    #   data view page
│       ├── config.html   #   view settings page
│       ├── common.js     #   config model (hash/localStorage) + XHR helper
│       ├── view.js       #   layout, font fitting, polling, rendering
│       ├── config.js     #   settings UI
│       └── ulmo.css
├── deploy/ulmo.service   # systemd unit
├── tests/                # pytest suite, captures, replay + synthetic capture generator
├── setup.py              # package, console script `ulmo`, package_data www/*
├── tox.ini               # test / serve / replay environments
└── .github/workflows/tests.yml
```

Code size: ~570 lines of Python, ~15 kB of web assets.

## 3. System architecture

### 3.1 Block diagram

```mermaid
flowchart LR
    subgraph EXT["External"]
        GW["NMEA gateway<br/>(UDP broadcast)"]
        GPS["GPS / talker<br/>(UART, USB)"]
    end

    subgraph PROC["ulmo process (Python)"]
        direction LR
        subgraph ACQ["Acquisition – ulmo/data.py"]
            UDP["UdpSource<br/>socket, 1 s timeout"]
            SER["SerialSource<br/>pyserial, line reassembly"]
            LST["UlmoData._worker<br/>listener thread 'ulmo-&lt;src&gt;'"]
            Q[("raw deque<br/>100 chunks")]
            SPL["split_sentences()"]
            NMEA["NmeaData<br/>last sentence per type<br/>+ rx timestamp (locked)"]
            FLD["FIELDS table<br/>extract → format → freshness"]
        end
        subgraph WEB["Presentation – ulmo/web.py"]
            SRV["UlmoServer<br/>ThreadingHTTPServer"]
            H["UlmoHandler<br/>(1 thread / connection)"]
            AST[("in-memory assets<br/>body, gzip, ETag")]
        end
        MAIN["main()<br/>CLI, signals, lifecycle"]
    end

    subgraph CLI["Clients (browser)"]
        VIEW["index.html + view.js"]
        CFG["config.html + config.js"]
        LS[("localStorage<br/>+ URL hash")]
    end

    GW -->|datagram| UDP
    GPS -->|bytes| SER
    UDP -. "one of" .-> LST
    SER -. "one of" .-> LST
    LST --> Q
    LST --> SPL --> NMEA
    NMEA --> FLD
    FLD -->|getAll / fields| H
    AST --> H
    SRV --> H
    MAIN --> LST
    MAIN --> SRV
    H <-->|"HTTP/1.1 keep-alive<br/>GET /api/data, /api/fields, static"| VIEW
    H <-->|HTTP| CFG
    VIEW <--> LS
    CFG <--> LS
```

### 3.2 Layers

| Layer | Module | Responsibility |
|---|---|---|
| Transport | `UdpSource`, `SerialSource` | Deliver raw byte chunks; hide socket vs. serial differences; blocking reads bounded by a 1 s timeout |
| Acquisition | `UlmoData` | Own the listener thread; error recovery (reopen loop); decode and split into sentences |
| Model | `NmeaData`, `FIELDS` | Parse sentences, keep the latest sentence per type, derive display values and freshness |
| Presentation (server) | `UlmoServer`, `UlmoHandler` | Serve static assets and the JSON API |
| Presentation (client) | `www/*.js` | Layout, rendering, configuration, polling |
| Process | `main()`, `parse_args()` | CLI validation, wiring, signal handling, orderly shutdown |

## 4. Runtime view

### 4.1 Threads

| Thread | Created by | Loop | Blocking points |
|---|---|---|---|
| Main | interpreter | `server.serve_forever()` (select-based, 0.5 s poll) | `select()` |
| `ulmo-udp` / `ulmo-serial` (daemon) | `UlmoData.start()` | `_worker`: `source.read()` → `_handle_packet()` | `recvfrom` / `serial.read`, max 1 s; reopen wait 2 s |
| HTTP request threads (daemon) | `ThreadingHTTPServer` per accepted connection | handle requests on a keep-alive connection | socket read |

Shared state is limited to `NmeaData._last_msg` / `_last_msg_t`, protected by
`NmeaData._lock` (a `threading.Lock`). Writers: the listener thread
(`feed_msg`). Readers: HTTP threads (`_extract`). Parsing (`pynmea2.parse`)
happens **outside** the lock; only the dictionary update is locked. Sentence
objects are never mutated after being stored, so readers can use them after
releasing the lock.

### 4.2 Data flow: from sentence to pixel

```mermaid
sequenceDiagram
    autonumber
    participant SRC as NMEA source
    participant L as Listener thread
    participant N as NmeaData
    participant H as HTTP thread
    participant B as Browser (view.js)

    SRC->>L: UDP datagram / serial bytes
    L->>L: decode ASCII (errors='replace'), append to raw deque
    L->>L: split_sentences() → ["$GPRMC,...", "$GPGGA,...", ...]
    loop each sentence
        L->>N: feed_msg(t_rx, sentence)
        N->>N: pynmea2.parse (checksum verified if present)
        alt parse error or type not in TARGET_MSGS
            N-->>L: False (dropped, DEBUG log)
        else target type
            N->>N: lock; last_msg[type]=msg; last_msg_t[type]=t_rx
        end
    end

    B->>H: GET /api/data (every r seconds)
    H->>N: getAll(now)
    N->>N: per field: newest source sentence → extract → format → fresh?
    H-->>B: {"t":..., "v":{"speed":["6.4",true], ...}}
    B->>B: for each cell: text changed? → update text + refit font
    B->>B: fresh changed? → toggle "stale" class (grey)
```

### 4.3 Process lifecycle

```mermaid
stateDiagram-v2
    [*] --> ParseArgs
    ParseArgs --> Exit2: invalid option (argparse error)
    ParseArgs --> OpenSource: UlmoData(make_source(args)).start()
    OpenSource --> Exit1: OSError (bind / open failed)
    OpenSource --> BindHTTP: listener thread running
    BindHTTP --> StopListener: OSError (port busy)
    StopListener --> Exit1
    BindHTTP --> Serving: SIGTERM handler installed
    Serving --> Shutdown: SIGINT (KeyboardInterrupt) / SIGTERM
    Shutdown --> [*]: restore SIGTERM, server_close(), data.stop() → exit 0
```

`SIGTERM` is mapped to `KeyboardInterrupt` so that `systemctl stop` takes the
same clean path as `Ctrl+C`. A start-up failure propagates the exception
(non-zero exit) and systemd's `Restart=on-failure` retries after 5 s.

### 4.4 Listener and source recovery

```mermaid
stateDiagram-v2
    [*] --> Reading: start() → source.open() OK
    Reading --> Reading: read() → chunks (or [] on timeout)
    Reading --> Closed: read() raises OSError<br/>(WARNING "input failed; reopening")
    Closed --> Waiting
    Waiting --> Opening: 2 s elapsed (Event.wait)
    Opening --> Reading: open() OK<br/>(WARNING "input reopened")
    Opening --> Waiting: OSError (DEBUG)
    Waiting --> Stopped: stop() sets event
    Reading --> Stopped: stop() — noticed within ≤ 1 s read timeout
    Stopped --> [*]: finally: source.close()
```

* `stop()` latency is bounded by the source read timeout (1 s) or the reopen
  wait (interruptible immediately via `Event.wait`).
* While the source is down nothing is fed to `NmeaData`, so all values become
  stale after 3 s, which the client shows in grey.
* `start()` itself does **not** retry: an initial `open()` failure is reported
  to the caller (and, in `main`, terminates the process).

## 5. Module design

### 5.1 Class diagram

```mermaid
classDiagram
    class Source {
        <<protocol>>
        +name: str
        +address
        +open()
        +read() list~bytes~
        +close()
    }
    class UdpSource {
        IP = "0.0.0.0"
        PORT = 2433
        BUFF_LEN = 1024
        TIMEOUT_SEC = 1.0
    }
    class SerialSource {
        DEVICE = "/dev/serial0"
        BAUDRATE = 4800
        TIMEOUT_SEC = 1.0
        MAX_LINE = 1024
        -_buffer: bytes
    }
    class UlmoData {
        QUEUE_SIZE = 100
        REOPEN_DELAY_SEC = 2.0
        -_queue: deque
        -_listener: Thread
        -_listener_event: Event
        +start()
        +stop(timeout)
        +getDataKeys()
        +getDataValue(key)
        +fields()
        +getAll(now)
    }
    class NmeaData {
        TARGET_MSGS
        DATA_KEYS
        FRESH_DATA_SECONDS = 3
        -_last_msg: dict
        -_last_msg_t: dict
        -_lock: Lock
        +feed_msg(t, sentence) bool
        +value(key)
        +isDataFresh(msg, now) bool
        +fields()$
        +getAll(now) dict
    }
    class Field {
        <<namedtuple>>
        key
        label
        unit
        default
        sources
        fmt
    }
    class UlmoServer {
        +source
        +assets: dict
    }
    class UlmoHandler {
        +do_GET()
    }
    Source <|.. UdpSource
    Source <|.. SerialSource
    UlmoData o-- Source
    UlmoData *-- NmeaData
    NmeaData ..> Field : FIELDS
    UlmoServer o-- UlmoData : source
    UlmoServer ..> UlmoHandler : handler class
```

### 5.2 Source contract

Any object with the following interface can be plugged into `UlmoData`:

| Member | Contract |
|---|---|
| `name` | Short identifier; used in the thread name and log messages |
| `open()` | Acquire the resource. Raise `OSError` (incl. `serial.SerialException`) on failure. Must be callable again after `close()` |
| `read()` | Block **at most a short timeout** (≤ ~1 s, it bounds `stop()` latency). Return a list of byte chunks, possibly empty. Each chunk may contain zero or more complete sentences. Raise `OSError` on I/O failure |
| `close()` | Release the resource; idempotent |
| `address` | Human-readable endpoint while open, `None` when closed |

**UdpSource** — one datagram = one chunk. `recvfrom(1024)`: datagrams longer
than 1024 bytes are truncated (the tail sentence is then lost/garbled and
rejected by the checksum). Binding to `0.0.0.0` is required to receive
broadcast datagrams.

**SerialSource** — the serial line is a byte stream, so it reassembles lines:
data is appended to `_buffer`, split on `\n`, the trailing partial line is kept
for the next read, blank lines are dropped, and a partial line longer than
`MAX_LINE` (1024 B; NMEA sentences are ≤ 82 chars) is discarded as noise.
`open()` uses `serial.serial_for_url`, so test URLs such as `loop://` work;
`pyserial` is imported lazily, only when a serial source is opened. The buffer
is reset on every `open()`.

### 5.3 Sentence handling

* `split_sentences(payload)`: removes CR/LF, splits on `$`, discards anything
  before the first `$`. Consequence: `!`-prefixed (AIS / encapsulated)
  sentences are not supported and are glued to the preceding sentence (which
  then fails its checksum).
* Decoding uses ASCII with `errors='replace'`; non-ASCII bytes cannot crash the
  listener.
* `pynmea2.parse(sentence)` (non-strict): if a `*hh` checksum is present it is
  verified and a mismatch rejects the sentence; a sentence **without**
  checksum is accepted. Unknown sentence types raise `SentenceTypeError` and are
  ignored. All `ParseError`s are logged at DEBUG and dropped.
* Talker IDs are ignored: `GPRMC`, `GNRMC`, `IIRMC` all count as `RMC`.
* Sentences are stored under `sentence_key(msg)`: the sentence type, except
  `MWV`, which carries apparent (reference `R`) or true (`T`) wind and is
  stored as `MWVR` / `MWVT` so that instruments alternating both do not
  overwrite each other. An `MWV` with any other reference is dropped.
* Only `TARGET_MSGS = {RMC, VTG, ZDA, GGA, VHW, MWVR, MWVT}` are stored
  (derived from `FIELDS`). Other sentences seen in real captures (`GLL`) are
  parsed and dropped.

### 5.4 Field model

The display is driven by a single declarative table, `data.FIELDS`:

```python
Field(key, label, unit, default, sources=((sentence_type, extractor), ...), fmt)
```

| key | label | unit | sources (preference order) | extractor | format | example |
|---|---|---|---|---|---|---|
| `speed` | SPEED | kn | RMC `spd_over_grnd`, VTG `spd_over_grnd_kts` | float | `'%.1f'` | `6.4` |
| `course` | COURSE | ° | RMC `true_course`, VTG `true_track` | float | `'%03d' % (round(v) % 360)` | `087` |
| `time` | TIME | UTC | ZDA `timestamp`, RMC `timestamp` | `datetime.time` | `HH:MM:SS` | `14:32:07` |
| `sats` | SATS | | GGA `num_sats` | str→int | `'%d'` | `9` |
| `fix` | FIX | | GGA `gps_qual` | int | name table | `GPS` |
| `alt` | ALT | m | GGA `altitude` | float | `'%.1f'` | `12.5` |
| `lat` | LAT | | RMC, GGA `latitude` (None if raw `lat` empty) | float | `DD°MM.mmm'H` | `41°06.482'N` |
| `lon` | LON | | RMC, GGA `longitude` (None if raw `lon` empty) | float | `DDD°MM.mmm'H` | `002°11.350'E` |
| `stw` | STW | kn | VHW `water_speed_knots`, else `water_speed_km` / 1.852 | float | `'%.1f'` | `5.2` |
| `hdg` | HDG | °T | VHW `heading_true` | float | `'%03d' % (round(v) % 360)` | `245` |
| `hdg_m` | HDG | °M | VHW `heading_magnetic` | float | `'%03d' % (round(v) % 360)` | `244` |
| `awa` | AWA | ° | MWVR `wind_angle` (None unless status `A`) | float | `'%03d' % (round(v) % 360)` | `045` |
| `aws` | AWS | kn | MWVR `wind_speed` in knots (None unless status `A` and unit N/K/M/S) | float | `'%.1f'` | `12.5` |
| `twa` | TWA | ° | MWVT `wind_angle` (as `awa`) | float | `'%03d' % (round(v) % 360)` | `310` |
| `tws` | TWS | kn | MWVT `wind_speed` in knots (as `aws`) | float | `'%.1f'` | `9.8` |

Fix names: `0 NO FIX, 1 GPS, 2 DGPS, 4 RTK, 5 RTK F, 6 DR`; other codes are
shown as the number.

**Source selection rule.** For each field, among its source sentences that have
been received, the one with the **newest receive timestamp** wins; on equal
timestamps (e.g. RMC and VTG in the same datagram) the earlier entry in
`sources` wins. Hence VTG is a fallback for speed/course when RMC is absent,
and the most recent information is always used when both are present.

**Freshness rule.** `fresh = text is not None and (now − t_rx(source sentence)) ≤ 3 s`
(absolute difference, so small wall-clock steps backwards do not mark data
stale). Freshness is per source sentence type, not per field: if GGA stops
but RMC continues, `lat` stays fresh (from RMC) while `sats` turns stale.

**Value states** returned by `getAll()` as `[text, fresh]`:

| Situation | `text` | `fresh` | Client shows |
|---|---|---|---|
| No source sentence ever received | `null` | `false` | `---` |
| Sentence received, field empty / invalid (extractor or formatter raised `ValueError`, `TypeError`, `AttributeError`, `IndexError`, or value `None`) | `null` | `false` | `---` |
| Valid, source ≤ 3 s old | `"6.4"` | `true` | black |
| Valid, source > 3 s old | `"6.4"` | `false` | grey |

`Field.default` (`0.0` for speed and course) is only returned by the raw
accessors `value()` / `getDataValue()` / `.speed` / `.course` when nothing was
received; it is never displayed.

### 5.5 Raw chunk queue

`UlmoData._queue` is a `deque(maxlen=100)` of `(timestamp, decoded payload)`.
It is filled but not consumed by the current code: it acts as a bounded
diagnostic history (useful from a debugger or a future `/api/raw` endpoint).
Memory is bounded (≤ 100 × ~1 kB).

## 6. HTTP server

### 6.1 Implementation

* `http.server.ThreadingHTTPServer` with `daemon_threads = True`.
* `protocol_version = 'HTTP/1.1'`: keep-alive, so a polling client reuses one
  TCP connection (important on a Zero W: avoids a TCP handshake and a new
  thread per poll). Every response therefore carries `Content-Length`.
* `log_message` is overridden to a no-op: no per-request logging (CPU and
  SD-card writes).
* Only `GET` is implemented; other methods get the stdlib `501`.

### 6.2 Static assets

At start-up `load_assets()` reads every file in the `ROUTES` whitelist once
into memory and precomputes, per asset: raw body, gzip body (level 9,
`mtime=0` for deterministic output), ETag (`"` + first 16 hex chars of SHA-1 + `"`)
and Content-Type. No filesystem access happens per request, which also rules
out path traversal.

| URL | File | Content-Type |
|---|---|---|
| `/` | `index.html` | `text/html; charset=utf-8` |
| `/config` | `config.html` | `text/html; charset=utf-8` |
| `/static/ulmo.css` | `ulmo.css` | `text/css; charset=utf-8` |
| `/static/common.js` | `common.js` | `application/javascript; charset=utf-8` |
| `/static/view.js` | `view.js` | `application/javascript; charset=utf-8` |
| `/static/config.js` | `config.js` | `application/javascript; charset=utf-8` |
| `/api/fields` | generated once from `fields()` | `application/json` |

Caching behaviour for assets:

```mermaid
flowchart TD
    R["GET path (query string stripped)"] --> D{"path == /api/data?"}
    D -- yes --> J["200 JSON, Cache-Control: no-store"]
    D -- no --> A{"path in assets?"}
    A -- no --> N["404 text/plain, no-store"]
    A -- yes --> E{"If-None-Match == ETag?"}
    E -- yes --> NM["304 + ETag, Content-Length: 0"]
    E -- no --> G{"Accept-Encoding contains gzip?"}
    G -- yes --> GZ["200 gzip body<br/>Content-Encoding: gzip"]
    G -- no --> PL["200 plain body"]
    GZ --> H["Cache-Control: no-cache, ETag, Vary: Accept-Encoding"]
    PL --> H
```

`no-cache` + ETag means browsers always revalidate (cheap 304), so a software
update is picked up on the next page load.

### 6.3 JSON API

#### `GET /api/fields`

Static description of the displayable fields, in display-menu order.

```json
[{"key":"speed","label":"SPEED","unit":"kn"},
 {"key":"course","label":"COURSE","unit":"°"},
 {"key":"time","label":"TIME","unit":"UTC"},
 {"key":"sats","label":"SATS","unit":""},
 {"key":"fix","label":"FIX","unit":""},
 {"key":"alt","label":"ALT","unit":"m"},
 {"key":"lat","label":"LAT","unit":""},
 {"key":"lon","label":"LON","unit":""}]
```

Served like a static asset (gzip, ETag).

#### `GET /api/data`

Current display state. `Cache-Control: no-store`, compact JSON (~250 bytes).

```json
{"t":1765631527.3,
 "v":{"speed":["6.4",true],"course":["087",true],"time":["14:32:07",true],
      "sats":["9",true],"fix":["GPS",true],"alt":["12.5",true],
      "lat":["41°06.482'N",true],"lon":["002°11.350'E",true]}}
```

| Member | Type | Meaning |
|---|---|---|
| `t` | number | Server wall-clock time (Unix s, 0.1 s resolution) |
| `v.<key>` | `[string \| null, bool]` | Formatted text (or `null`) and freshness – see §5.4 |

Formatting is done server-side so the ES5 client needs no number/coordinate
formatting logic and all clients show identical text.

## 7. Web client

### 7.1 Structure

| File | Role |
|---|---|
| `common.js` | `Ulmo` namespace: default config, hash/`localStorage` (de)serialisation, `getJSON()` XHR helper with a manual 4 s timeout (old WebKit lacks `xhr.timeout`) |
| `view.js` | Data view: fetches `/api/fields` once, computes cell geometry, fits fonts, polls `/api/data`, renders |
| `config.js` | Settings page: segmented controls, per-cell `<select>`s populated from `/api/fields`, SAVE / CANCEL |

All scripts are **ES5** (no `let`/`const`, arrow functions, `fetch`, Promises,
template strings) and use vendor-prefixed CSS (`-webkit-transform`,
`-webkit-box`) so that Kindle "Experimental Browser" (old WebKit) works.

### 7.2 View configuration model

```
cfg = { o: 'a'|'p'|'l',            // orientation: auto / portrait / landscape
        l: 1|2|3|4,                // layout: 1, 2, 3 cells or 4 = 2×2 grid
        c: [key, key, key, key],   // cell → field key (always padded to 4)
        r: 1..5 }                  // poll period in seconds
DEFAULT = {o:'a', l:2, c:['speed','course','sats','time'], r:1}
```

Serialised as `o=a&l=2&c=speed,course,sats,time&r=1`. Effective configuration
= `DEFAULT` ← `localStorage['ulmo_cfg']` ← `location.hash` (each later source
overrides per key; invalid items are ignored by regex validation). On start
the view saves the effective config to `localStorage` and rewrites the hash,
so a bookmark fully reproduces a screen and opening a URL with a hash
"provisions" a device.

```mermaid
flowchart LR
    DEF["DEFAULT"] --> M1["merge"]
    LS[("localStorage<br/>ulmo_cfg")] --> M1
    M1 --> M2["merge"]
    HASH["URL #hash"] --> M2
    M2 --> CFG["effective cfg"]
    CFG -->|"save()"| LS
    CFG -->|"location.replace('#'+serialize)"| HASH
```

### 7.3 Layout and rendering

* **Orientation:** if the requested orientation disagrees with the window
  aspect ratio, the `#view` box is sized with swapped width/height, centred and
  rotated by 90° via CSS transform.
* **Geometry:** `l=4` → fixed 2×2 grid; otherwise `n` equal columns when the
  box is wider than tall, else `n` equal rows. Cells are absolutely positioned
  with 2 px separators.
* **Font fitting (`fitFont`)**: estimate `size = min(0.9·h, 0.94·w / (0.6·len))`,
  apply, measure the rendered span width once, rescale proportionally, floor.
  At most two style writes and one forced reflow per change.
* **Minimal redraw:** `show()` writes the DOM only if the text or the
  fresh/stale class changed. On a steady display, a poll causes **zero** DOM
  mutations – essential on e-ink, where every repaint flashes and costs battery.
* **Re-layout** happens only on `resize` (debounced 200 ms) – e.g. device rotation.
* A tap anywhere navigates to `/config#<current cfg>`.

### 7.4 Polling and link supervision

```mermaid
stateDiagram-v2
    [*] --> Poll
    Poll --> Ok: 200 + valid JSON
    Poll --> Fail: error / non-200 / bad JSON / 4 s timeout
    Ok --> Poll: after r s<br/>(hide NO LINK, render)
    Fail --> Poll: after min(r·2^fails, 10) s<br/>(show NO LINK; on 1st failure blank all cells)
```

Exponential back-off avoids flooding a rebooting server; the 10 s cap bounds
recovery time once the link is back.

## 8. Resource budget (Pi Zero W)

Indicative figures (not yet measured on target — to be confirmed):

| Resource | Estimate / reasoning |
|---|---|
| RAM | Python interpreter + pynmea2 + http.server: ~20–30 MB RSS; assets ~15 kB (+gzip copies); queue ≤ 100 kB |
| CPU (input) | Typical gateway: ~1 datagram/s with 4–6 sentences → a few `pynmea2.parse` calls per second |
| CPU (output) | Per client: 1 request/s × ~250 B JSON, 8 field extractions + formats; no asset traffic after the first load (304 / cached) |
| Threads | 1 main + 1 listener + 1 per connected client (keep-alive) |
| Storage writes | None at run time (logs: warnings only, via journald) |
| Network | ~0.5 kB/s per client at r = 1 s, including headers |

## 9. Configuration constants

| Constant | Location | Value | Effect |
|---|---|---|---|
| `NmeaData.FRESH_DATA_SECONDS` | `data.py` | 3 s | Age after which a value is shown stale |
| `UdpSource.PORT` / `IP` | `data.py` | 2433 / 0.0.0.0 | Default UDP endpoint |
| `UdpSource.BUFF_LEN` | `data.py` | 1024 B | Max datagram size read |
| `*Source.TIMEOUT_SEC` | `data.py` | 1.0 s | Read timeout → `stop()` latency |
| `SerialSource.DEVICE` / `BAUDRATE` | `data.py` | /dev/serial0 / 4800 | Default serial endpoint |
| `SerialSource.MAX_LINE` | `data.py` | 1024 B | Unterminated-line discard threshold |
| `UlmoData.QUEUE_SIZE` | `data.py` | 100 | Raw chunk history length |
| `UlmoData.REOPEN_DELAY_SEC` | `data.py` | 2.0 s | Delay between reopen attempts |
| `--http-port` default | `web.py` | 8080 | HTTP port |
| `STORE_KEY` | `common.js` | `ulmo_cfg` | `localStorage` key |
| XHR timeout | `common.js` | 4 s | Request considered failed |
| Back-off cap | `view.js` | 10 s | Max retry interval |

## 10. Build, test and CI

### 10.1 Packaging

`setup.py` reads metadata from `ulmo/__about__.py`, packages `ulmo` with
`package_data={'ulmo': ['www/*']}`, declares `install_requires=['pynmea2', 'pyserial']`
and the console script `ulmo = ulmo.web:main`. Minimum Python: 3.8
(`gzip.compress(..., mtime=)`, `ThreadingHTTPServer`).

### 10.2 tox environments

| Command | Purpose |
|---|---|
| `tox` (`clean`, `py314`) | Full pytest suite with coverage; **fails below 100 %**; HTML report in `tests/reports/htmlcov` |
| `tox -e serve -- <ulmo args>` | Run Ulmo from the working tree |
| `tox -e replay -- <capture> [--host H --port P --speed S --loop]` | Stream a capture's NMEA UDP payloads to a running Ulmo (packets with source port 2433) |

### 10.3 Test assets

| File | Content |
|---|---|
| `tests/test_in/capture_00..02.pcapng` | Real recordings of a Wi-Fi NMEA gateway (`45.0.20.1:2433 → 45.0.20.255:1433` broadcast; RMC, VTG, GGA, ZDA, GLL, VHW) |
| `tests/test_in/capture_synthetic.pcapng` | 720 s generated by `tests/synthetic_pcap.py`: every value changes every second and every wrap / sign crossing occurs (speed 0–99, course 0–359, midnight + new-year rollover, sats 0–12, fix 0–8, altitude −100…999, lat ±89, lon ±179, STW 0–29.9, headings and wind angles 0–359, AWS 0–59 kn, TWS 0–49 kn sent in km/h). A test checks the file is up to date with the generator |

### 10.4 Test modules

| Module | Covers |
|---|---|
| `test_nmea.py` | `NmeaData` basics, malformed input, freshness window, `split_sentences` |
| `test_fields.py` | Field table, source preference / most-recent-wins, per-source freshness, hemispheres, empty/invalid fields, fix names |
| `test_udp.py` | Real UDP sockets on localhost: receive, multi-sentence datagrams, bad packets, queue bound, start/stop/restart, bind failure |
| `test_serial.py` | `SerialSource` line reassembly via `loop://`, partial/blank/overlong lines, a real pty with disconnect |
| `test_reopen.py` | Reopen loop after read errors, stop while reopening |
| `test_pcap.py`, `test_synthetic.py` | End-to-end replays of real and synthetic captures through the model |
| `test_web.py` | Routes, gzip, ETag/304, query strings, API payloads, 404, keep-alive, CLI parsing/validation, `main()` until SIGTERM, busy port, `python -m ulmo` |
| `test_about.py` | Metadata |

### 10.5 CI

`.github/workflows/tests.yml` runs `tox -e clean,py314` on Ubuntu / Python 3.14
for every pull request and every push to `develop`. The job name `tests` is
the required status check for merging into protected branches.

> The target (Pi OS Bookworm) runs Python 3.11 while CI only runs 3.14. Adding
> the target's Python version to the CI matrix is recommended.

## 11. Extending Ulmo

### 11.1 Adding a displayed value

Example: depth below transducer from `DBT`.

1. Add an entry to `FIELDS` in `ulmo/data.py`:

   ```python
   Field('depth', 'DEPTH', 'm', None,
         (('DBT', _float('depth_meters')),),
         lambda v: '%.1f' % v),
   ```

   If one sentence type carries different quantities depending on a field
   (as `MWV` does with its reference), extend `sentence_key()` so each kind is
   stored under its own key.

2. Nothing else is required: `TARGET_MSGS`, `DATA_KEYS`, `/api/fields`,
   `/api/data` and the settings menu are all derived from `FIELDS`.
   The client accepts any key matching `[a-z0-9_]+`.
3. Add tests in `tests/test_fields.py` (coverage must stay at 100 %).

### 11.2 Adding an input source

Implement the source contract (§5.2) – e.g. a TCP client for gateways that
offer NMEA over TCP – then add an entry to `_SOURCE_OPTS` and a branch in
`make_source()` in `ulmo/web.py`. Reconnection is handled by `UlmoData`
provided `read()`/`open()` raise `OSError` on failure.

### 11.3 Adding a static file

Add the file to `ulmo/www/`, add its route to `ROUTES` in `web.py` (and its
extension to `_CTYPES` if new). `test_pages_reference_only_routed_files`
checks pages do not reference unrouted files.

## 12. Security considerations

* No authentication, no TLS: anyone on the network can read the data (it is
  not sensitive) and nobody can change anything (the API is read-only; view
  configuration is client-side).
* No filesystem access per request (whitelisted in-memory assets) → no path
  traversal.
* Input parsing is defensive: invalid sentences and non-ASCII bytes are
  dropped; UDP read size and serial line length are bounded.
* Any host that can send UDP to the listening port can inject false data.
  Mitigate at network level (isolated boat network, firewall).
* Under systemd the process runs as a dynamic unprivileged user with only
  `CAP_NET_BIND_SERVICE`.

## 13. Known limitations and open points

| # | Topic | Description | Suggestion |
|---|---|---|---|
| 1 | **UDP port default** | Default `--nmea-port 2433` (and `deploy/ulmo.service`) is the gateway's *source* port in the recorded captures; the gateway broadcasts *to* port 1433 | Verify with the real gateway; change default / unit to 1433 or document per installation |
| 2 | Metadata placeholders | `__about__.__brief__ = "description"`, `__author__ = "John Doe"`; `--help` shows "description" | Fill in real values |
| 3 | Checksum not mandatory | Sentences without `*hh` are accepted | Consider `pynmea2.parse(s, check=True)` |
| 4 | `!` sentences | `split_sentences` only splits on `$` | Fine while AIS is out of scope |
| 5 | Lock-free freshness read | `isDataFresh` reads `_last_msg_t` without the lock | Safe in CPython (atomic dict get); document or lock for clarity |
| 6 | Wall-clock based freshness | `time.time()` is used; a large clock step (NTP sync on a Pi without RTC) can briefly mark data stale | Use `time.monotonic()` for receive timestamps |
| 7 | Unused raw queue | `_queue` is never read | Expose (debug endpoint) or remove |
| 8 | Single source | Only one source at a time (UDP *or* serial) | Multiple `UlmoData` sources feeding one `NmeaData` |
| 9 | CI Python version | Only 3.14 tested; target runs 3.11 | Add a matrix |
| 10 | Resource figures | §8 estimates not measured on target | Measure RSS / CPU on a Zero W with N clients |

## 14. Glossary

| Term | Meaning |
|---|---|
| NMEA 0183 | ASCII serial protocol for marine electronics: `$TTSSS,f1,f2,...*hh\r\n` (TT talker, SSS sentence type, hh XOR checksum), ≤ 82 chars, 4800 baud standard |
| RMC | Recommended Minimum: time, status, position, SOG, COG, date |
| VTG | Track made good and ground speed |
| GGA | GPS fix data: time, position, fix quality, satellites, HDOP, altitude |
| ZDA | Time and date |
| SOG / COG | Speed / course over ground |
| Fresh / stale | Value whose source sentence is ≤ / > 3 s old |
| Source | Transport adapter delivering raw NMEA bytes (UDP, serial) |
