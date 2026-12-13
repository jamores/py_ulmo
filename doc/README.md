# py_ulmo documentation

> **Status:** first draft, generated from the source tree at `develop` (ulmo 1.0.0).

| Document | Audience | Contents |
|---|---|---|
| [UserManual.md](UserManual.md) | Skipper / crew / anyone looking at the display | What Ulmo shows, how to read it, how to configure a screen, troubleshooting |
| [deploymentManual.md](deploymentManual.md) | Whoever installs the box | Step-by-step installation on a Raspberry Pi Zero W (UDP or serial input), systemd service, verification, updates |
| [technicalManual.md](technicalManual.md) | Embedded / software engineers | Architecture, block diagrams, threading, data model, HTTP API, front-end design, test strategy, extension points, known limitations |

## Ulmo in one picture

```mermaid
flowchart LR
    GPS["NMEA 0183 source<br/>(Wi-Fi gateway or GPS receiver)"]
    PI["Raspberry Pi Zero W<br/>running <b>ulmo</b>"]
    K1["Kindle / tablet / phone<br/>web browser"]
    K2["Second display"]

    GPS -- "UDP broadcast<br/>or serial (TTL / USB)" --> PI
    PI -- "HTTP (Wi-Fi)" --> K1
    PI -- "HTTP (Wi-Fi)" --> K2
```

Ulmo receives NMEA 0183 navigation sentences, keeps the latest value of each
displayed quantity (speed, course, time, satellites, fix, altitude, latitude,
longitude) and serves a large-font, touch-configurable web page that any
browser on the same network – including old e-ink Kindle browsers – can show.

Diagrams use [Mermaid](https://mermaid.js.org/); they render on GitHub, GitLab
and in VS Code (with a Mermaid preview extension).
