# Moon Phase RGB Matrix

A 32x32 LED moon that shows tonight's real moon phase, tilted the way it looks from where you live. It runs CircuitPython on an Adafruit MatrixPortal S3 and is controlled from an Adafruit IO dashboard.

**Current CircuitPython version:** 11.0.1

## Features

- **Moon:** phase and tilt are calculated on the board from the time and your location, and redrawn every minute.
- **Clock:** hours in the top corners and minutes in the bottom corners, in any color. Optional analog hands can be drawn over the moon.
- **Extra info:** temperature, days until the next full moon, and sunrise and sunset times.
- **Brightness:** set it from the dashboard or with the UP and DOWN buttons on the board (20% per press). A button press briefly shows the new value on the matrix and sends it to the dashboard.
- **Fireworks:** a dashboard button starts a show of 10 rockets, launched at random intervals with at most four in the air. Each one bursts in one of four random styles and three of 14 colors, at full brightness over a dimmed moon. Extra info and analog hands are hidden during the show and come back afterwards.
- **Hourly show:** a bigger show of 24 rockets at every whole hour, day and night, also without a connection to Adafruit IO.
- **Startup indicator:** a ring shows progress until the moon appears, then a single firework means the dashboard is connected and ready.
- **Automatic restart:** a watchdog restarts the board if the program hangs for 90 seconds, and a crash restarts it after 10 seconds.
- **Crash log:** each crash or hang is sent to an Adafruit IO feed with the time and the reason. Nothing else is logged there.
- **Automatic time:** synced over the internet every hour, with EU summer time handled for you.

## What you need

- [Adafruit MatrixPortal S3](https://www.adafruit.com/product/5778)
- A 32x32 HUB75 RGB LED matrix, and a 5 V power supply that can drive it
- A 2.4 GHz WiFi network
- A free [Adafruit IO](https://io.adafruit.com) account

The code draws everything rotated 90° counter-clockwise, so mount the panel to match. To change this, edit `rotate_coords_ccw()` and the places in `code.py` that repeat its mapping.

## 3D model and lithophane

The [`cad`](cad) folder is for the Fusion model and the lithophane STL, which will be added later.

If I printed the lithophane again, I would make the dark parts about 1 mm thicker for more contrast.

## Setup

1. Install [CircuitPython for the MatrixPortal S3](https://circuitpython.org/board/adafruit_matrixportal_s3/). This project runs on 11.0.1, and the libraries in `lib` are from the matching 11.x bundle.
2. Copy `code.py` and the `lib` folder to the `CIRCUITPY` drive.
3. Copy `settings.toml.example` to the drive, rename it `settings.toml`, and fill in your values.
4. In Adafruit IO, create a group with the key `moonphase` and add the feeds below to it.
5. Build a dashboard with a block for each feed you want to control.

The board restarts by itself when files change. If something doesn't work, open the serial console: it logs the WiFi, time, Adafruit IO and weather steps.

## Startup ring

About three seconds after power-on or reset, a ring with five segments appears. They fill in clockwise from the top:

| Segment | Stage | If it turns red |
| --- | --- | --- |
| 1 | Connects to WiFi and sets the clock. Usually the longest stage, about 7 seconds. | Check the WiFi name and password. It retries every minute. |
| 2 | Connects to Adafruit IO and subscribes to the feeds | Check your Adafruit IO username and key. It retries every minute. |
| 3 | Fetches temperature, sunrise and sunset | It tries again after 30 minutes. |
| 4 | Reads the current value of each feed | Check that every feed below, except the buttons and `logfeed`, exists and has a value. |
| 5 | Calculates and draws the moon | |

| Color | Meaning |
| --- | --- |
| Gray | Waiting |
| Orange | Working |
| Turquoise | Done |
| Red | Failed; startup continues without it |

The ring disappears when the moon is drawn. A single firework then means that Adafruit IO is connected and the dashboard is ready to use, normally about 17 seconds after a reset. If Adafruit IO connects later, the firework comes as soon as the feed values have arrived. Extra info and analog hands stay hidden until it has burned out.

## Adafruit IO feeds

| Feed key | Suggested block | Values | What it does |
| --- | --- | --- | --- |
| `temp` | Toggle | `ON` / `OFF` | Shows the temperature in °C (cyan) |
| `fullmoon` | Toggle | `ON` / `OFF` | Shows days until the next full moon (red) |
| `sun` | Toggle | `ON` / `OFF` | Shows sunrise and sunset times (green) |
| `showall` | Toggle | `ON` / `OFF` | Shows all three of the above |
| `aclock` | Toggle | `ON` / `OFF` | Shows analog clock hands and hides the extra info |
| `brightness` | Slider | `0` to `100` | Sets the brightness in percent; `0` is off |
| `color` | Color picker | `#RRGGBB` | Sets the color of the clock digits; black hides them |
| `explode` | Momentary button | `1` pressed, `0` released | Starts a fireworks show |
| `clear` | Momentary button | `1` pressed, `0` released | Turns off `temp`, `fullmoon`, `sun` and `showall`, on the matrix and on the dashboard |
| `logfeed` | Stream | Text, sent by the board | Lists crashes and hangs; see below |

An example dashboard, as it looks on a phone-sized screen:

<img src="images/dashboard.png" width="220" alt="Adafruit IO dashboard with toggles for temperature, days to full moon, sunrise and sunset, show all and analog clock, buttons for clearing data and fireworks, a brightness slider and a clock color picker">

## Crash log

The board sends one line to `logfeed` for each crash or hang, for example:

```
2026-12-28 15:25 Crash: ValueError: invalid number (line 1657, during main loop)
2026-12-28 15:26 Hang during: weather
```

- A crash shows the error, the line in `code.py` and what the program was doing.
- A hang shows only what the program was doing. The time is when the board restarted, about 90 seconds after it froze.
- The report is stored on the board, even without power, until it can be sent. Only the latest one is kept.
- Normal starts, resets, file changes and lost connections are not logged. Power cuts and errors that stop the program before it gets going, such as a typing mistake in `code.py`, can't be logged.

## Good to know

- Use the names `WIFI_SSID` and `WIFI_PASSWORD` in `settings.toml`. The CircuitPython names `CIRCUITPY_WIFI_SSID` and `CIRCUITPY_WIFI_PASSWORD` also work, but then the board connects before the program starts and the display stays dark for about 10 seconds.
- Only EU summer time is automatic. Elsewhere, change `UTC_STANDARD_OFFSET_HOURS` when the clocks change.
- A fireworks show lasts about 30 seconds, and so does the hourly one, where the rockets are launched closer together. The clock, brightness buttons and dashboard changes wait until it ends, and extra presses are ignored.
- To change the show, edit the `FIREWORK` settings in `code.py`, such as `FIREWORKS_PER_SHOW` and `FIREWORKS_AT_ONCE`. `HOURLY_FIREWORKS` sets the size of the hourly show; 0 turns it off.
- After a hang, the serial console says "Restarted by the watchdog after a hang". After a crash, it shows the error before the restart. Pressing Ctrl-C stops the program without a restart.
- Temperature, sunrise and sunset come from [Open-Meteo](https://open-meteo.com), which receives the coordinates in your settings. They update every 30 minutes and need no API key.
- The connection to Adafruit IO uses MQTT on port 1883, which is not encrypted, so your Adafruit IO key is sent in plain text. Use a network you trust.
