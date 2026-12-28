# Moon Phase RGB Matrix

A 32x32 LED moon that shows tonight's real moon phase, tilted the way it looks from where you live. It runs CircuitPython on an Adafruit MatrixPortal S3 and is controlled from an Adafruit IO dashboard.

## Features

- **Moon:** phase and tilt are calculated on the board from the time and your location, and redrawn every minute.
- **Clock:** hours in the top corners and minutes in the bottom corners, in any color. Optional analog hands can be drawn over the moon.
- **Extra info:** temperature, days until the next full moon, and sunrise and sunset times.
- **Brightness:** set it from the dashboard or with the UP and DOWN buttons on the board (20% per press). A button press briefly shows the new value on the matrix and sends it to the dashboard.
- **Fireworks:** a dashboard button starts a show of 10 rockets, launched at random intervals with at most four in the air. Each one bursts in one of four random styles and three of 14 colors, at full brightness while the moon dims behind it.
- **Startup indicator:** a ring shows progress until the moon appears, then a single firework means the dashboard is connected and ready.
- **Automatic time:** synced over the internet every hour, with EU summer time handled for you.

## What you need

- [Adafruit MatrixPortal S3](https://www.adafruit.com/product/5778)
- A 32x32 HUB75 RGB LED matrix, and a 5 V power supply that can drive it
- A 2.4 GHz WiFi network
- A free [Adafruit IO](https://io.adafruit.com) account

The code draws everything rotated 90° counter-clockwise, so mount the panel to match. To change this, edit `rotate_coords_ccw()` and the places in `code.py` that repeat its mapping.

## Setup

1. Install [CircuitPython for the MatrixPortal S3](https://circuitpython.org/board/adafruit_matrixportal_s3/). This project is tested with 10.3.1.
2. Copy `code.py` and the `lib` folder to the `CIRCUITPY` drive.
3. Copy `settings.toml.example` to the drive, rename it `settings.toml`, and fill in your values.
4. In Adafruit IO, create a group with the key `moonphase` and add the feeds below to it.
5. Build a dashboard with a block for each feed you want to control.

The board restarts by itself when files change. During startup, the ring has one segment per step, clockwise from the top: time, Adafruit IO, weather, feed values and moon. Gray is waiting, orange is working, turquoise is done and red has failed.

If something doesn't work, open the serial console: it logs the WiFi, time, Adafruit IO and weather steps.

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

## Good to know

- Only EU summer time is automatic. Elsewhere, change `UTC_STANDARD_OFFSET_HOURS` when the clocks change.
- A fireworks show lasts about 30 seconds. The clock, brightness buttons and dashboard changes wait until it ends, and extra presses are ignored.
- To change the show, edit the `FIREWORK` settings in `code.py`, such as `FIREWORKS_PER_SHOW` and `FIREWORKS_AT_ONCE`.
- Temperature, sunrise and sunset come from [Open-Meteo](https://open-meteo.com), which receives the coordinates in your settings. They update every 30 minutes and need no API key.
- The connection to Adafruit IO uses MQTT on port 1883, which is not encrypted, so your Adafruit IO key is sent in plain text. Use a network you trust.
