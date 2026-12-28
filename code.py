import os
import time
import math
import random
import gc
import supervisor
import traceback
import board
import alarm
import keypad
import microcontroller
import wifi
import socketpool
import ssl
import adafruit_requests
import adafruit_ntp
import rtc
import array
import bitmaptools
import displayio
from watchdog import WatchDogMode
from adafruit_matrixportal.matrix import Matrix
from adafruit_io.adafruit_io import IO_MQTT
from adafruit_minimqtt.adafruit_minimqtt import MQTT, MMQTTException

# Adafruit IO Configuration
AIO_USERNAME = os.getenv("AIO_USERNAME")
AIO_KEY = os.getenv("AIO_KEY")
AIO_GROUP = "moonphase"
MQTT_POLL_TIME = 0.1  # Seconds to wait for a message in each io.loop()
AIO_FEEDS = ["temp", "fullmoon", "aclock", "sun", "showall", "brightness",
             "color", "explode", "clear"]
MOMENTARY_FEEDS = ("explode", "clear")  # Buttons: act on a press, keep no state
CLEAR_FEEDS = ("temp", "fullmoon", "sun", "showall")  # Turned off by "clear"

# Restart the board if the program hangs for this many seconds. It must be
# longer than any single network call can block.
WATCHDOG_TIMEOUT = 90
CRASH_RESTART_DELAY = 10  # Seconds to read the error before a restart

def start_watchdog():
    # Saving a file stops the watchdog, but Ctrl-C does not; see the end.
    microcontroller.watchdog.timeout = WATCHDOG_TIMEOUT
    microcontroller.watchdog.mode = WatchDogMode.RESET

def feed_watchdog():
    if microcontroller.watchdog.mode is not None:
        microcontroller.watchdog.feed()

# ----------------------------------------------------------------------
# Crash Log
# ----------------------------------------------------------------------
# Only crashes and hangs are logged. The report is kept in nvm, which survives
# restarts and power loss, until it can be sent to Adafruit IO.
CRASH_LOG_FEED = "logfeed"
CRASH_LOG_MARK = 0xC7
CRASH_LOG_SIZE = 250
waiting_crash_report = None

# What the program is doing right now, to explain a hang. This memory survives
# a restart but not power loss, and does not wear out like nvm.
ACTIVITIES = (
    "unknown", "main loop", "WiFi", "time sync", "Adafruit IO connection",
    "Adafruit IO messages", "weather", "moon drawing", "fireworks",
)

def set_activity(name):
    """Note the current activity and return the previous one."""
    previous = alarm.sleep_memory[0]
    alarm.sleep_memory[0] = ACTIVITIES.index(name)
    return ACTIVITIES[previous] if previous < len(ACTIVITIES) else "unknown"

def during(name):
    """Decorator: note an activity while a function runs."""
    def wrap(function):
        def noted(*args, **kwargs):
            previous = set_activity(name)
            result = function(*args, **kwargs)
            # Skipped after an error, so a crash report keeps the activity.
            set_activity(previous)
            return result
        return noted
    return wrap

def save_crash_report(text):
    now = rtc.RTC().datetime
    if now.tm_year >= 2025:  # The clock is not set before the first sync
        text = (
            f"{now.tm_year:04d}-{now.tm_mon:02d}-{now.tm_mday:02d} "
            f"{now.tm_hour:02d}:{now.tm_min:02d} {text}"
        )
    data = text.encode()[:CRASH_LOG_SIZE]
    microcontroller.nvm[0:2 + len(data)] = bytes((CRASH_LOG_MARK, len(data))) + data

def read_crash_report():
    mark, length = microcontroller.nvm[0:2]
    if mark != CRASH_LOG_MARK:
        return None
    try:
        return bytes(microcontroller.nvm[2:2 + length]).decode()
    except UnicodeError:
        return "Crash (unreadable report)"

def crash_line_number(error):
    """Return the innermost code.py line of an error, or None."""
    line_number = None
    # The words around the number depend on the CircuitPython language.
    for line in "".join(traceback.format_exception(error)).split("\n"):
        if '"code.py"' in line:
            digits = ""
            for char in line.split('"code.py"', 1)[1]:
                if char.isdigit():
                    digits += char
                elif digits:
                    break
            line_number = digits or line_number
    return line_number

def send_crash_report():
    """Send a waiting report to Adafruit IO, then forget it."""
    global waiting_crash_report
    if waiting_crash_report is None:
        return
    io.publish(f"{AIO_GROUP}.{CRASH_LOG_FEED}", waiting_crash_report)
    microcontroller.nvm[0] = 0
    print("Crash report sent:", waiting_crash_report)
    waiting_crash_report = None

# Location Configuration
LOCATION_LATITUDE = float(os.getenv("LOCATION_LATITUDE", "55.60"))
LOCATION_LONGITUDE = float(os.getenv("LOCATION_LONGITUDE", "13.00"))
LOCATION_NAME = os.getenv("LOCATION_NAME", "Malmö, Sweden")

# Display & Brightness Setup
MAX_BRIGHTNESS = 1 
GAMMA = 2.2
BRIGHTNESS_STEP = 20  # Percent per UP/DOWN button press
BRIGHTNESS_PUBLISH_DELAY = 2.0  # Seconds after the last press
BRIGHTNESS_SHOW_TIME = 2.0  # Seconds the number stays after a press
MOON_MAX_INTENSITY = 220
CLOCK_DIGIT_COLOR = 221
MINUTE_HAND_SHADE_MIN = 222
MINUTE_HAND_SHADE_MAX = 236
MINUTE_HAND_CORE = 237
HOUR_HAND_SHADE_MIN = 238
HOUR_HAND_SHADE_MAX = 252
HOUR_HAND_CORE = 253

# ----------------------------------------------------------------------
# 4x6 Pixel Font Definition
# ----------------------------------------------------------------------
FONT_4x6 = {
    '0': [[0,1,1,0],[1,0,0,1],[1,0,0,1],[1,0,0,1],[1,0,0,1],[0,1,1,0]],
    '1': [[0,0,1,0],[0,1,1,0],[0,0,1,0],[0,0,1,0],[0,0,1,0],[0,1,1,1]],
    '2': [[0,1,1,0],[1,0,0,1],[0,0,0,1],[0,1,1,0],[1,0,0,0],[1,1,1,1]],
    '3': [[0,1,1,0],[1,0,0,1],[0,0,1,0],[0,0,0,1],[1,0,0,1],[0,1,1,0]],
    '4': [[1,0,0,1],[1,0,0,1],[1,1,1,1],[0,0,0,1],[0,0,0,1],[0,0,0,1]],
    '5': [[1,1,1,1],[1,0,0,0],[1,1,1,0],[0,0,0,1],[1,0,0,1],[0,1,1,0]],
    '6': [[0,1,1,0],[1,0,0,0],[1,1,1,0],[1,0,0,1],[1,0,0,1],[0,1,1,0]],
    '7': [[1,1,1,1],[0,0,0,1],[0,0,1,0],[0,1,0,0],[0,1,0,0],[0,1,0,0]],
    '8': [[0,1,1,0],[1,0,0,1],[0,1,1,0],[1,0,0,1],[1,0,0,1],[0,1,1,0]],
    '9': [[0,1,1,0],[1,0,0,1],[1,0,0,1],[0,1,1,1],[0,0,0,1],[0,1,1,0]],
    '-': [[0,0,0,0],[0,0,0,0],[0,1,1,0],[0,0,0,0],[0,0,0,0],[0,0,0,0]],
    '.': [[0,0,0,0],[0,0,0,0],[0,0,0,0],[0,0,0,0],[0,0,0,0],[0,1,0,0]],
    ':': [[0,0,0,0],[0,1,0,0],[0,0,0,0],[0,0,0,0],[0,1,0,0],[0,0,0,0]],
}

# ----------------------------------------------------------------------
# Hardware Matrix Setup
# ----------------------------------------------------------------------
# This also releases the display from an earlier run.
matrix = Matrix(width=32, height=32, bit_depth=6)
display = matrix.display
display.brightness = 1.0

bitmap = displayio.Bitmap(32, 32, 256)
moon_frame = bytearray(32 * 32)
palette = displayio.Palette(256)

# Index 0: Deep Space Background
palette[0] = 0x000000  

clock_rgb = (0, 255, 255)  # Set by the "color" feed

def apply_clock_color(brightness):
    # The color picker sends sRGB, so gamma-correct it for the linear LEDs.
    r, g, b = [
        int(math.pow(c / 255.0, GAMMA) * 255 * MAX_BRIGHTNESS * brightness)
        for c in clock_rgb
    ]
    palette[CLOCK_DIGIT_COLOR] = (r << 16) | (g << 8) | b

def set_palette_brightness(brightness, moon_level=1.0):
    moon_brightness = brightness * moon_level
    for i in range(1, MOON_MAX_INTENSITY + 1):
        norm = i / float(MOON_MAX_INTENSITY)
        gamma_val = math.pow(norm, GAMMA)
        r = int(gamma_val * 255 * MAX_BRIGHTNESS * moon_brightness)
        g = int(gamma_val * 242 * MAX_BRIGHTNESS * moon_brightness)
        b = int(gamma_val * 224 * MAX_BRIGHTNESS * moon_brightness)

        if moon_brightness > 0:
            if 0 < r < 2: r = 2
            if 0 < g < 2: g = 2
            if 0 < b < 2: b = 2
        palette[i] = (r << 16) | (g << 8) | b

    for i in range(MINUTE_HAND_SHADE_MIN, MINUTE_HAND_SHADE_MAX + 1):
        norm = (i - MINUTE_HAND_SHADE_MIN + 1) / float(
            MINUTE_HAND_SHADE_MAX - MINUTE_HAND_SHADE_MIN + 1
        )
        gamma_val = math.pow(norm, GAMMA)
        red = int(gamma_val * 255 * MAX_BRIGHTNESS * brightness)
        if brightness > 0:
            red = max(2, red)
        palette[i] = red << 16
    palette[MINUTE_HAND_CORE] = int(255 * MAX_BRIGHTNESS * brightness) << 16

    for i in range(HOUR_HAND_SHADE_MIN, HOUR_HAND_SHADE_MAX + 1):
        norm = (i - HOUR_HAND_SHADE_MIN + 1) / float(
            HOUR_HAND_SHADE_MAX - HOUR_HAND_SHADE_MIN + 1
        )
        gamma_val = math.pow(norm, GAMMA)
        cyan = int(gamma_val * 255 * MAX_BRIGHTNESS * brightness)
        if brightness > 0:
            cyan = max(2, cyan)
        palette[i] = (cyan << 8) | cyan
    palette[HOUR_HAND_CORE] = (
        int(255 * MAX_BRIGHTNESS * brightness) << 8
    ) | int(255 * MAX_BRIGHTNESS * brightness)

    palette[254] = int(255 * MAX_BRIGHTNESS * brightness) << 16
    palette[255] = int(100 * MAX_BRIGHTNESS * brightness) << 8
    apply_clock_color(brightness)

set_palette_brightness(1.0)

group = displayio.Group()
tile_grid = displayio.TileGrid(bitmap, pixel_shader=palette)
group.append(tile_grid)
display.root_group = group

# ----------------------------------------------------------------------
# Time Synchronization (DST Auto-Managed)
# ----------------------------------------------------------------------
MOON_LATITUDE = LOCATION_LATITUDE
MOON_LONGITUDE = LOCATION_LONGITUDE
UTC_STANDARD_OFFSET_HOURS = float(os.getenv("UTC_STANDARD_OFFSET_HOURS", "1"))
utc_offset_hours = UTC_STANDARD_OFFSET_HOURS
next_full_moon_utc = None

def last_sunday_of_month(year, month):
    month_days = (31, 29 if year % 4 == 0 and
                  (year % 100 != 0 or year % 400 == 0) else 28,
                  31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    last_day = month_days[month - 1]
    weekday = time.localtime(time.mktime(
        (year, month, last_day, 12, 0, 0, 0, 0, -1)
    )).tm_wday
    return last_day - ((weekday + 1) % 7)

def european_dst_active(standard_time, timezone):
    if not timezone.startswith("Europe/"):
        return False

    march_sunday = last_sunday_of_month(standard_time.tm_year, 3)
    october_sunday = last_sunday_of_month(standard_time.tm_year, 10)
    after_dst_start = (
        standard_time.tm_mon > 3 or
        (standard_time.tm_mon == 3 and (
            standard_time.tm_mday > march_sunday or
            (standard_time.tm_mday == march_sunday and standard_time.tm_hour >= 2)
        ))
    )
    before_dst_end = (
        standard_time.tm_mon < 10 or
        (standard_time.tm_mon == 10 and (
            standard_time.tm_mday < october_sunday or
            (standard_time.tm_mday == october_sunday and standard_time.tm_hour < 2)
        ))
    )
    return after_dst_start and before_dst_end

@during("WiFi")
def connect_wifi(attempts=1):
    """Connect to WiFi unless already connected; return True when online."""
    if wifi.radio.connected:
        return True

    # With the CIRCUITPY_ names, CircuitPython connects before code.py starts,
    # which leaves the display dark for several seconds.
    ssid = os.getenv("WIFI_SSID") or os.getenv("CIRCUITPY_WIFI_SSID")
    password = os.getenv("WIFI_PASSWORD") or os.getenv("CIRCUITPY_WIFI_PASSWORD")
    if not ssid:
        print("WiFi SSID missing from settings.toml!")
        return False

    for attempt in range(1, attempts + 1):
        feed_watchdog()
        try:
            print(f"Connecting to WiFi: {ssid}...")
            wifi.radio.connect(ssid, password or "")
            print("WiFi Connected! IP:", wifi.radio.ipv4_address)
            return True
        except (OSError, ValueError, RuntimeError) as e:
            print(f"WiFi attempt {attempt} failed:", e)
    return False

@during("time sync")
def sync_local_time():
    global utc_offset_hours

    tz = os.getenv("TIMEZONE", "Europe/Stockholm")

    if not connect_wifi(attempts=3):
        return False

    try:
        gc.collect()
        pool = socketpool.SocketPool(wifi.radio)
        ntp = adafruit_ntp.NTP(pool, tz_offset=UTC_STANDARD_OFFSET_HOURS)
        standard_time = ntp.datetime
        dst_active = european_dst_active(standard_time, tz)
        utc_offset_hours = UTC_STANDARD_OFFSET_HOURS + (1 if dst_active else 0)
        local_timestamp = time.mktime(standard_time) + (
            3600 if dst_active else 0
        )
        local_time = time.localtime(local_timestamp)
        rtc.RTC().datetime = local_time
        print(
            f"Time Synced (NTP): {local_time.tm_hour:02d}:"
            f"{local_time.tm_min:02d}:{local_time.tm_sec:02d} "
            f"(UTC offset {utc_offset_hours:+.1f}h)"
        )
        return True

    except MemoryError:
        raise
    except Exception as e:
        gc.collect()
        print(
            "Network Time Sync Failed:", e,
            "| free heap:", gc.mem_free(), "bytes"
        )
        return False

# ----------------------------------------------------------------------
# Adafruit IO MQTT Setup
# ----------------------------------------------------------------------
aio_feeds = {}
io = None
feed_overlay_dirty = []
analog_hand_pixels = bytearray(32 * 32)
rendered_aclock_enabled = False
overlays_visible = False  # Feed text and hands stay hidden during fireworks
cached_days_until_full_moon = 0.0
last_rendered_clock_time = None

# Onboard buttons are active low; keypad queues presses in the background.
buttons = keypad.Keys(
    (board.BUTTON_UP, board.BUTTON_DOWN),
    value_when_pressed=False,
    pull=True,
)
current_brightness = 100.0
brightness_publish_pending = False
last_brightness_press = 0.0

def mark_feed_overlay_dirty(feed_name):
    if feed_name not in feed_overlay_dirty:
        feed_overlay_dirty.append(feed_name)

def set_display_brightness(payload):
    global current_brightness

    try:
        brightness_percent = float(payload)
    except (TypeError, ValueError, OverflowError):
        print(
            "Invalid brightness feed value:", payload,
            "| expected a number from 0 to 100"
        )
        return False

    if (
        brightness_percent != brightness_percent or
        brightness_percent < 0.0 or
        brightness_percent > 100.0
    ):
        print(
            "Invalid brightness feed value:", payload,
            "| expected a number from 0 to 100"
        )
        return False

    set_palette_brightness(brightness_percent / 100.0)
    current_brightness = brightness_percent
    print(f"Display brightness: {brightness_percent:g}%")
    return True

def handle_brightness_buttons():
    """Apply queued UP/DOWN presses to the display brightness."""
    global brightness_publish_pending, last_brightness_press

    brightness = current_brightness
    pressed = False
    while True:
        event = buttons.events.get()
        if event is None:
            break
        if event.pressed:
            step = BRIGHTNESS_STEP if event.key_number == 0 else -BRIGHTNESS_STEP
            brightness = max(0.0, min(100.0, brightness + step))
            pressed = True

    if pressed:
        last_brightness_press = time.monotonic()
        if brightness != current_brightness:
            set_display_brightness(brightness)
            brightness_publish_pending = True
        show_brightness_readout()
    elif time.monotonic() - last_brightness_press >= BRIGHTNESS_SHOW_TIME:
        hide_brightness_readout()

def publish_brightness():
    """Send the button-selected brightness to its Adafruit IO feed."""
    global brightness_publish_pending

    payload = f"{current_brightness:g}"
    io.publish(f"{AIO_GROUP}.brightness", payload)
    aio_feeds["brightness"] = payload
    brightness_publish_pending = False

def set_clock_color(payload):
    """Set the clock digit color from a "#RRGGBB" feed value."""
    global clock_rgb

    try:
        value = payload.strip().lstrip("#")
        if len(value) != 6:
            raise ValueError
        rgb = int(value, 16)
    except ValueError:
        print("Invalid color feed value:", payload, "| expected #RRGGBB")
        return False

    clock_rgb = (rgb >> 16, (rgb >> 8) & 0xFF, rgb & 0xFF)
    apply_clock_color(current_brightness / 100.0)
    return True

def clear_data_feeds():
    """Turn off all data on the matrix and its toggles on the dashboard."""
    active = [feed for feed in CLEAR_FEEDS if aio_feeds.get(feed) == "ON"]
    for feed_name in active:
        aio_feeds[feed_name] = "OFF"
        mark_feed_overlay_dirty(feed_name)
    for feed_name in active:
        io.publish(f"{AIO_GROUP}.{feed_name}", "OFF")
    print("Cleared:", ", ".join(active) or "nothing was on")

def on_message(client, feed_id, payload):
    """Callback when a feed message arrives."""
    global aio_feeds
    # feed_id is like "moonphase.temp", extract the feed name
    if "." in feed_id:
        feed_name = feed_id.rsplit(".", 1)[1]
        if feed_name == "brightness" and brightness_publish_pending:
            # A newer button setting is waiting to replace this value.
            return
        previous_value = aio_feeds.get(feed_name)
        aio_feeds[feed_name] = payload
        print(f"AIO {feed_id}: {payload}")

        if feed_name == "brightness" and previous_value != payload:
            set_display_brightness(payload)
        elif feed_name == "color":
            if previous_value != payload:
                set_clock_color(payload)
        elif feed_name in MOMENTARY_FEEDS:
            # A momentary button also sends a release value; ignore that.
            if payload.strip().upper() not in ("", "0", "OFF", "FALSE"):
                if feed_name == "explode":
                    # Skip presses that queued up during the previous show.
                    if time.monotonic() - last_firework_end >= 0.5:
                        launch_fireworks()
                else:
                    clear_data_feeds()
        elif feed_name in AIO_FEEDS and previous_value != payload:
            mark_feed_overlay_dirty(feed_name)
            if feed_name == "aclock":
                if payload == "ON":
                    show_analog_clock()
                else:
                    clear_analog_clock()

@during("Adafruit IO connection")
def connect_mqtt():
    """Connect to Adafruit IO MQTT broker and subscribe to feeds."""
    global io

    if not AIO_USERNAME or not AIO_KEY:
        print("Adafruit IO credentials missing!")
        return False

    try:
        gc.collect()
        if not connect_wifi():
            print("WiFi not connected, cannot connect to MQTT")
            return False

        pool = socketpool.SocketPool(wifi.radio)
        # Create raw MQTT client
        mqtt_client = MQTT(
            broker="io.adafruit.com",
            port=1883,
            username=AIO_USERNAME,
            password=AIO_KEY,
            socket_pool=pool,
            connect_retries=1,  # The main loop retries every minute
        )

        # Wrap with IO_MQTT for Adafruit IO convenience methods
        io = IO_MQTT(mqtt_client)
        io.on_message = on_message
        io.connect()

        print("Connected to Adafruit IO MQTT")

        # Subscribe to all feeds
        for feed_name in AIO_FEEDS:
            feed_watchdog()
            feed_id = f"{AIO_GROUP}.{feed_name}"
            io.subscribe(feed_id)
            # Do not replay the last button press on every (re)connect.
            if feed_name not in MOMENTARY_FEEDS:
                mqtt_client.publish(
                    f"{AIO_USERNAME}/f/{feed_id}/get",
                    "",
                )
            print(f"Subscribed to {feed_id}")

        # Connecting needs the library's default one second socket timeout, but
        # with it every io.loop() blocks for up to two seconds. There is no
        # public way to shorten it once connected.
        mqtt_client._sock.settimeout(MQTT_POLL_TIME)
        mqtt_client._socket_timeout = MQTT_POLL_TIME
        return True

    except MemoryError:
        raise
    except Exception as e:
        gc.collect()
        print("MQTT connection failed:", e, "| free heap:", gc.mem_free(), "bytes")
        io = None
        return False

# ----------------------------------------------------------------------
# Adafruit IO Feed Reading (deprecated, kept for fallback)
# ----------------------------------------------------------------------
def read_aio_feeds():
    """Deprecated: Use MQTT for real-time feed updates instead."""
    pass

# ----------------------------------------------------------------------
# Weather & Astronomy Data Fetching
# ----------------------------------------------------------------------
current_weather = {
    "temp": None,
    "sunrise": None,
    "sunset": None,
}

@during("weather")
def fetch_weather():
    """Fetch current weather and sunrise/sunset from Open-Meteo API."""
    global current_weather
    response = None
    try:
        if not wifi.radio.connected:
            print("WiFi not connected, skipping weather fetch")
            return False

        gc.collect()
        pool = socketpool.SocketPool(wifi.radio)
        ssl_ctx = ssl.create_default_context()
        requests = adafruit_requests.Session(pool, ssl_ctx)

        # Open-Meteo API (free, no key required)
        url = f"https://api.open-meteo.com/v1/forecast?latitude={LOCATION_LATITUDE}&longitude={LOCATION_LONGITUDE}&current=temperature_2m&daily=sunrise,sunset&timezone=auto&forecast_days=1"
        response = requests.get(url, timeout=5)
        data = response.json()

        current_weather["temp"] = data["current"]["temperature_2m"]
        current_weather["sunrise"] = data["daily"]["sunrise"][0]
        current_weather["sunset"] = data["daily"]["sunset"][0]

        print(f"Weather: {current_weather['temp']}°C")
        return True

    except MemoryError:
        raise
    except Exception as e:
        gc.collect()
        print("Weather fetch failed:", e, "| free heap:", gc.mem_free(), "bytes")
        return False
    finally:
        if response is not None:
            try:
                response.close()
            except OSError as e:
                print("Weather response close failed:", e)
        gc.collect()

def days_to_full_moon(current_time, sun_longitude, moon_longitude):
    """Return days until the next modeled full moon, cached as a UTC timestamp."""
    global next_full_moon_utc

    now_utc = int(time.mktime(current_time)) - int(round(utc_offset_hours * 3600))
    if next_full_moon_utc is None or next_full_moon_utc <= now_utc:
        elongation = (moon_longitude - sun_longitude) % 360.0
        degrees_until_full = (180.0 - elongation) % 360.0
        current_error = elongation - 180.0

        if abs(current_error) < 1e-6:
            next_full_moon_utc = now_utc
        else:
            estimate_seconds = int(round(
                degrees_until_full * 29.530588853 / 360.0 * 86400.0
            ))
            span = 86400
            for _ in range(3):
                low_seconds = max(0, estimate_seconds - span)
                high_seconds = estimate_seconds + span
                low_error = phase_error_at_utc(now_utc + low_seconds)
                high_error = phase_error_at_utc(now_utc + high_seconds)
                if low_error <= 0.0 <= high_error:
                    break
                span *= 2
            else:
                raise RuntimeError("Could not bracket the next full moon")

            while high_seconds - low_seconds > 30:
                midpoint_seconds = (low_seconds + high_seconds) // 2
                if phase_error_at_utc(now_utc + midpoint_seconds) < 0.0:
                    low_seconds = midpoint_seconds
                else:
                    high_seconds = midpoint_seconds
            next_full_moon_utc = now_utc + (
                low_seconds + high_seconds
            ) // 2

    return max(0.0, (next_full_moon_utc - now_utc) / 86400.0)

def phase_error_at_utc(timestamp):
    """Return signed ecliptic elongation error at a UTC timestamp."""
    utc_time = time.localtime(int(timestamp))
    _, _, _, _, _, sun_longitude, moon_longitude = get_moon_geometry(
        utc_time, utc_offset=0.0
    )
    elongation = (moon_longitude - sun_longitude) % 360.0
    error = elongation - 180.0
    gc.collect()
    return error

# ----------------------------------------------------------------------
# Astronomical Moon Calculation
# ----------------------------------------------------------------------
def normalize_degrees(angle):
    return angle % 360.0

def sin_degrees(angle):
    return math.sin(math.radians(angle))

def cos_degrees(angle):
    return math.cos(math.radians(angle))

def vector_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

def vector_length(vector):
    return math.sqrt(vector_dot(vector, vector))

def vector_scale(vector, scale):
    return (vector[0] * scale, vector[1] * scale, vector[2] * scale)

def vector_subtract(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

def vector_unit(vector):
    return vector_scale(vector, 1.0 / vector_length(vector))

def cross_product(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )

def ecliptic_to_equatorial(longitude, latitude, distance, obliquity):
    lon = math.radians(longitude)
    lat = math.radians(latitude)
    eps = math.radians(obliquity)
    x = distance * math.cos(lat) * math.cos(lon)
    y = distance * math.cos(lat) * math.sin(lon)
    z = distance * math.sin(lat)
    return (
        x,
        y * math.cos(eps) - z * math.sin(eps),
        y * math.sin(eps) + z * math.cos(eps),
    )

def get_moon_geometry(t, utc_offset=None):
    """Return local illuminated percent and the Sun direction in the display frame."""
    year, month, day = t.tm_year, t.tm_mon, t.tm_mday
    if utc_offset is None:
        utc_offset = utc_offset_hours
    hour = t.tm_hour + t.tm_min / 60.0 + t.tm_sec / 3600.0 - utc_offset

    if month <= 2:
        year -= 1
        month += 12

    a = math.floor(year / 100)
    b = 2 - a + math.floor(a / 4)
    days_since_epoch = (
        math.floor(365.25 * (year + 4716)) +
        math.floor(30.6001 * (month + 1)) +
        day + b - 2453068
    ) + hour / 24.0

    sun_perihelion = normalize_degrees(282.9404 + 4.70935e-5 * days_since_epoch)
    sun_eccentricity = 0.016709 - 1.151e-9 * days_since_epoch
    sun_mean_anomaly = normalize_degrees(356.0470 + 0.9856002585 * days_since_epoch)
    sun_eccentric_anomaly = sun_mean_anomaly + math.degrees(
        sun_eccentricity * sin_degrees(sun_mean_anomaly) *
        (1.0 + sun_eccentricity * cos_degrees(sun_mean_anomaly))
    )
    sun_true_anomaly = math.degrees(math.atan2(
        math.sqrt(1.0 - sun_eccentricity * sun_eccentricity) *
        sin_degrees(sun_eccentric_anomaly),
        cos_degrees(sun_eccentric_anomaly) - sun_eccentricity,
    ))
    sun_longitude = normalize_degrees(sun_perihelion + sun_true_anomaly)
    sun_distance_au = (
        1.000001018 * (1.0 - sun_eccentricity * sun_eccentricity) /
        (1.0 + sun_eccentricity * cos_degrees(sun_true_anomaly))
    )

    moon_node = normalize_degrees(125.1228 - 0.0529538083 * days_since_epoch)
    moon_inclination = 5.1454
    moon_perihelion = normalize_degrees(318.0634 + 0.1643573223 * days_since_epoch)
    moon_eccentricity = 0.054900
    moon_mean_anomaly = normalize_degrees(115.3654 + 13.0649929509 * days_since_epoch)
    moon_eccentric_anomaly = moon_mean_anomaly + math.degrees(
        moon_eccentricity * sin_degrees(moon_mean_anomaly) *
        (1.0 + moon_eccentricity * cos_degrees(moon_mean_anomaly))
    )
    moon_x = 60.2666 * (cos_degrees(moon_eccentric_anomaly) - moon_eccentricity)
    moon_y = (
        60.2666 * math.sqrt(1.0 - moon_eccentricity * moon_eccentricity) *
        sin_degrees(moon_eccentric_anomaly)
    )
    moon_true_anomaly = math.degrees(math.atan2(moon_y, moon_x))
    moon_distance = math.sqrt(moon_x * moon_x + moon_y * moon_y)
    argument = moon_true_anomaly + moon_perihelion
    x = moon_distance * (
        cos_degrees(moon_node) * cos_degrees(argument) -
        sin_degrees(moon_node) * sin_degrees(argument) * cos_degrees(moon_inclination)
    )
    y = moon_distance * (
        sin_degrees(moon_node) * cos_degrees(argument) +
        cos_degrees(moon_node) * sin_degrees(argument) * cos_degrees(moon_inclination)
    )
    z = moon_distance * sin_degrees(argument) * sin_degrees(moon_inclination)
    moon_longitude = math.degrees(math.atan2(y, x))
    moon_latitude = math.degrees(math.atan2(z, math.sqrt(x * x + y * y)))

    sun_mean_longitude = sun_perihelion + sun_mean_anomaly
    moon_mean_longitude = moon_node + moon_perihelion + moon_mean_anomaly
    elongation_mean = moon_mean_longitude - sun_mean_longitude
    moon_argument_latitude = moon_mean_longitude - moon_node
    moon_longitude += (
        -1.274 * sin_degrees(moon_mean_anomaly - 2.0 * elongation_mean)
        + 0.658 * sin_degrees(2.0 * elongation_mean)
        - 0.186 * sin_degrees(sun_mean_anomaly)
        - 0.059 * sin_degrees(2.0 * moon_mean_anomaly - 2.0 * elongation_mean)
        - 0.057 * sin_degrees(moon_mean_anomaly - 2.0 * elongation_mean + sun_mean_anomaly)
        + 0.053 * sin_degrees(moon_mean_anomaly + 2.0 * elongation_mean)
        + 0.046 * sin_degrees(2.0 * elongation_mean - sun_mean_anomaly)
        + 0.041 * sin_degrees(moon_mean_anomaly - sun_mean_anomaly)
        - 0.035 * sin_degrees(elongation_mean)
        - 0.031 * sin_degrees(moon_mean_anomaly + sun_mean_anomaly)
        - 0.015 * sin_degrees(2.0 * moon_argument_latitude - 2.0 * elongation_mean)
        + 0.011 * sin_degrees(moon_mean_anomaly - 4.0 * elongation_mean)
    )
    moon_latitude += (
        -0.173 * sin_degrees(moon_argument_latitude - 2.0 * elongation_mean)
        - 0.055 * sin_degrees(moon_mean_anomaly - moon_argument_latitude - 2.0 * elongation_mean)
        - 0.046 * sin_degrees(moon_mean_anomaly + moon_argument_latitude - 2.0 * elongation_mean)
        + 0.033 * sin_degrees(moon_argument_latitude + 2.0 * elongation_mean)
        + 0.017 * sin_degrees(2.0 * moon_mean_anomaly + moon_argument_latitude)
    )
    moon_distance += (
        -0.58 * cos_degrees(moon_mean_anomaly - 2.0 * elongation_mean)
        - 0.46 * cos_degrees(2.0 * elongation_mean)
    )
    moon_longitude = normalize_degrees(moon_longitude)

    obliquity = 23.4393 - 3.563e-7 * days_since_epoch
    moon_position = ecliptic_to_equatorial(
        moon_longitude, moon_latitude, moon_distance, obliquity
    )
    sun_position = ecliptic_to_equatorial(
        sun_longitude, 0.0, sun_distance_au * 23454.791, obliquity
    )

    days_since_j2000 = days_since_epoch - 1.5
    whole_days_since_j2000 = math.floor(days_since_j2000)
    fractional_day = days_since_j2000 - whole_days_since_j2000
    centuries = days_since_j2000 / 36525.0
    sidereal_angle = normalize_degrees(
        280.46061837 +
        0.98564736629 * whole_days_since_j2000 +
        360.98564736629 * fractional_day +
        0.000387933 * centuries * centuries -
        centuries * centuries * centuries / 38710000.0 +
        MOON_LONGITUDE
    )
    latitude = math.radians(MOON_LATITUDE)
    observer_position = (
        math.cos(latitude) * cos_degrees(sidereal_angle),
        math.cos(latitude) * sin_degrees(sidereal_angle),
        math.sin(latitude),
    )

    moon_to_observer = vector_subtract(observer_position, moon_position)
    moon_to_sun = vector_subtract(sun_position, moon_position)
    observer_direction = vector_unit(moon_to_observer)
    sun_direction = vector_unit(moon_to_sun)
    geocentric_observer_direction = vector_unit(vector_scale(moon_position, -1.0))
    illumination = max(0.0, min(
        100.0,
        50.0 * (1.0 + vector_dot(geocentric_observer_direction, sun_direction)),
    ))

    zenith = vector_unit(observer_position)
    up = vector_subtract(zenith, vector_scale(
        observer_direction, vector_dot(zenith, observer_direction)
    ))
    if vector_length(up) < 1e-8:
        north = (0.0, 0.0, 1.0)
        up = vector_subtract(north, vector_scale(
            observer_direction, vector_dot(north, observer_direction)
        ))
        if vector_length(up) < 1e-8:
            east = (0.0, 1.0, 0.0)
            up = vector_subtract(east, vector_scale(
                observer_direction, vector_dot(east, observer_direction)
            ))
    up = vector_unit(up)
    right = vector_unit(cross_product(up, observer_direction))

    # Rotate the local sky frame 90 degrees counter-clockwise to match the matrix.
    light_x = vector_dot(sun_direction, right)
    light_y = -vector_dot(sun_direction, up)
    light_z = vector_dot(sun_direction, observer_direction)
    return (
        illumination, light_x, light_y, light_z, days_since_epoch,
        sun_longitude, moon_longitude,
    )

# ----------------------------------------------------------------------
# Rendering Engine
# ----------------------------------------------------------------------
def rotate_coords_ccw(x, y, size=32):
    """Rotate coordinates 90° counter-clockwise."""
    return y, (size - 1) - x

def draw_digit(char, start_x, start_y, color_index=254, transparent=False):
    if char not in FONT_4x6:
        return
    grid = FONT_4x6[char]
    for row in range(6):
        for col in range(4):
            if grid[row][col] == 1 or not transparent:
                rx, ry = rotate_coords_ccw(start_x + col, start_y + row)
                if grid[row][col] == 1:
                    bitmap[rx, ry] = color_index
                else:
                    bitmap[rx, ry] = 0

CRESCENT_WIDTH_SCALE = 1.16

def feature_enabled(feed_name):
    return overlays_visible and (
        aio_feeds.get(feed_name) == "ON" or aio_feeds.get("showall") == "ON"
    )

def aclock_active():
    return overlays_visible and aio_feeds.get("aclock") == "ON"

def draw_text(text, start_y, color_index=254):
    start_x = (33 - len(text) * 5) // 2
    for i, char in enumerate(text):
        draw_digit(
            char,
            start_x + i * 5,
            start_y,
            color_index=color_index,
            transparent=True,
        )

def restore_feed_overlay_row(start_y):
    for y in range(start_y, start_y + 6):
        for x in range(4, 28):
            rx, ry = rotate_coords_ccw(x, y)
            bitmap[rx, ry] = moon_frame[y * 32 + x]

def render_feed_overlays(days_until_full_moon, feed_names=None, aclock_enabled=False):
    if feed_names is None or "showall" in feed_names:
        draw_temp = True
        draw_fullmoon = True
        draw_sun = True
    else:
        draw_temp = "temp" in feed_names
        draw_fullmoon = "fullmoon" in feed_names
        draw_sun = "sun" in feed_names

    if draw_temp:
        restore_feed_overlay_row(1)
    if draw_fullmoon:
        restore_feed_overlay_row(8)
    if draw_sun:
        restore_feed_overlay_row(15)
        restore_feed_overlay_row(22)

    if aclock_enabled:
        return

    if draw_temp and feature_enabled("temp") and current_weather["temp"] is not None:
        draw_text(
            f"{int(round(current_weather['temp']))}",
            1,
            color_index=HOUR_HAND_CORE,
        )

    if draw_fullmoon and feature_enabled("fullmoon"):
        draw_text(f"{days_until_full_moon:.2f}", 8)

    if draw_sun and feature_enabled("sun"):
        sunrise = format_weather_time(current_weather["sunrise"])
        sunset = format_weather_time(current_weather["sunset"])
        if sunrise is not None:
            draw_text(sunrise, 15, color_index=255)
        if sunset is not None:
            draw_text(sunset, 22, color_index=255)

def format_weather_time(value):
    if value is None:
        return None
    if "T" in value:
        value = value.split("T", 1)[1]
    if len(value) < 5 or value[2] != ":":
        return None
    formatted = value[:5]
    return formatted[1:] if formatted[0] == "0" else formatted

def is_digital_clock_pixel(x, y):
    source_x = 31 - y
    source_y = x
    return (
        (source_x < 4 or source_x >= 28) and
        (source_y < 6 or source_y >= 26)
    )

# Two layers above the scene: the plain moon and clock digits, which hide all
# other text and the analog hands, and the brightness number on top.
readout_group = None

def show_brightness_readout():
    """Show the current brightness as a large number over the moon."""
    global readout_group

    hide_brightness_readout()
    cover = displayio.Bitmap(32, 32, 256)
    for y in range(32):
        for x in range(32):
            rx, ry = rotate_coords_ccw(x, y)
            if is_digital_clock_pixel(rx, ry):
                cover[rx, ry] = bitmap[rx, ry]
            else:
                cover[rx, ry] = moon_frame[y * 32 + x]

    # Keep the number readable even when the display is dimmed to 0%.
    level = max(0.15, current_brightness / 100.0)
    colors = displayio.Palette(3)
    colors.make_transparent(0)
    colors[1] = 0x000000  # Outline, for contrast against the moon
    colors[2] = (int(255 * level) << 16) | (int(90 * level) << 8)

    number = displayio.Bitmap(32, 32, 3)
    text = f"{current_brightness:.0f}"
    left = (34 - len(text) * 10) // 2
    pixels = []
    for i, char in enumerate(text):
        for row in range(12):
            for col in range(8):
                if FONT_4x6[char][row // 2][col // 2]:
                    pixels.append((left + i * 10 + col, 10 + row))
    for x, y in pixels:
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                if 0 <= x + ox < 32:
                    rx, ry = rotate_coords_ccw(x + ox, y + oy)
                    number[rx, ry] = 1
    for x, y in pixels:
        rx, ry = rotate_coords_ccw(x, y)
        number[rx, ry] = 2

    readout_group = displayio.Group()
    readout_group.append(displayio.TileGrid(cover, pixel_shader=palette))
    readout_group.append(displayio.TileGrid(number, pixel_shader=colors))
    group.append(readout_group)

def hide_brightness_readout():
    global readout_group
    if readout_group is not None:
        group.remove(readout_group)
        readout_group = None

def draw_aa_clock_hand(
    start_x,
    start_y,
    end_x,
    end_y,
    shade_min,
    shade_max,
    core_color,
    width=1.25,
):
    dx = end_x - start_x
    dy = end_y - start_y
    length_squared = dx * dx + dy * dy
    radius = width / 2.0
    radius_squared = radius * radius
    sample_offsets = (0.125, 0.375, 0.625, 0.875)
    sample_count = len(sample_offsets) * len(sample_offsets)

    min_x = max(0, int(math.floor(min(start_x, end_x) - radius - 1)))
    max_x = min(31, int(math.ceil(max(start_x, end_x) + radius + 1)))
    min_y = max(0, int(math.floor(min(start_y, end_y) - radius - 1)))
    max_y = min(31, int(math.ceil(max(start_y, end_y) + radius + 1)))

    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            covered_samples = 0
            for sample_y in sample_offsets:
                py = y + sample_y
                for sample_x in sample_offsets:
                    px = x + sample_x
                    projection = (
                        (px - start_x) * dx + (py - start_y) * dy
                    ) / length_squared
                    projection = max(0.0, min(1.0, projection))
                    nearest_x = start_x + projection * dx
                    nearest_y = start_y + projection * dy
                    distance_x = px - nearest_x
                    distance_y = py - nearest_y
                    if distance_x * distance_x + distance_y * distance_y <= radius_squared:
                        covered_samples += 1

            if covered_samples:
                if covered_samples == sample_count:
                    color_index = core_color
                else:
                    coverage = covered_samples / float(sample_count)
                    shade = int(round(
                        (shade_max - shade_min + 1) *
                        math.pow(coverage, 1.0 / GAMMA)
                    ))
                    shade = max(1, min(shade_max - shade_min + 1, shade))
                    color_index = shade_min + shade - 1
                rx, ry = rotate_coords_ccw(x, y)
                if is_digital_clock_pixel(rx, ry):
                    continue
                bitmap[rx, ry] = color_index
                analog_hand_pixels[rx * 32 + ry] = 1

def draw_analog_clock(t):
    center_x, center_y = 16, 16
    minute_angle = 2.0 * math.pi * t.tm_min / 60.0 - math.pi / 2.0
    hour_angle = (
        2.0 * math.pi * ((t.tm_hour % 12) + t.tm_min / 60.0) / 12.0
        - math.pi / 2.0
    )

    draw_aa_clock_hand(
        center_x,
        center_y,
        center_x + 13.0 * math.cos(minute_angle),
        center_y + 13.0 * math.sin(minute_angle),
        MINUTE_HAND_SHADE_MIN,
        MINUTE_HAND_SHADE_MAX,
        MINUTE_HAND_CORE,
    )
    draw_aa_clock_hand(
        center_x,
        center_y,
        center_x + 8.5 * math.cos(hour_angle),
        center_y + 8.5 * math.sin(hour_angle),
        HOUR_HAND_SHADE_MIN,
        HOUR_HAND_SHADE_MAX,
        HOUR_HAND_CORE,
    )

def clear_analog_clock():
    global rendered_aclock_enabled
    if not rendered_aclock_enabled:
        return

    for rx in range(32):
        for ry in range(32):
            pixel_index = rx * 32 + ry
            if analog_hand_pixels[pixel_index]:
                source_x = 31 - ry
                source_y = rx
                if not is_digital_clock_pixel(rx, ry):
                    bitmap[rx, ry] = moon_frame[source_y * 32 + source_x]
                analog_hand_pixels[pixel_index] = 0

    rendered_aclock_enabled = False
    render_feed_overlays(
        cached_days_until_full_moon,
        aclock_enabled=False,
    )

def show_analog_clock():
    global rendered_aclock_enabled
    if (
        rendered_aclock_enabled or not overlays_visible or
        last_rendered_clock_time is None
    ):
        return

    render_feed_overlays(
        cached_days_until_full_moon,
        aclock_enabled=True,
    )
    draw_analog_clock(last_rendered_clock_time)
    rendered_aclock_enabled = True

def hide_overlays():
    """Leave only the moon and the corner clock."""
    global overlays_visible
    overlays_visible = False
    clear_analog_clock()
    render_feed_overlays(cached_days_until_full_moon)

def reveal_overlays():
    """Show the chosen feed text or analog hands again."""
    global overlays_visible
    overlays_visible = True
    if aclock_active():
        show_analog_clock()
    else:
        render_feed_overlays(cached_days_until_full_moon)

@during("moon drawing")
def render_scene(lx, ly, lz, t, days_until_full_moon):
    if lz < 0:
        horizontal_length = math.sqrt(lx * lx + ly * ly)
        elongation = math.acos(max(-1.0, min(1.0, -lz)))
        visual_elongation = min(math.pi / 2, elongation * CRESCENT_WIDTH_SCALE)
        if horizontal_length > 1e-8:
            scale = math.sin(visual_elongation) / horizontal_length
            lx *= scale
            ly *= scale
        lz = -math.cos(visual_elongation)

    radius = 15.8
    radius_squared = radius * radius
    cx, cy = 16, 16
    sample_offsets = (0.125, 0.375, 0.625, 0.875)
    sample_count = len(sample_offsets) * len(sample_offsets)

    # Subpixel samples smooth both the circular limb and the light/dark boundary.
    for y in range(32):
        for x in range(32):
            lit_samples = 0
            for sample_y in sample_offsets:
                dy = y + sample_y - cy
                for sample_x in sample_offsets:
                    dx = x + sample_x - cx
                    distance_squared = dx * dx + dy * dy
                    if distance_squared <= radius_squared:
                        dz = math.sqrt(radius_squared - distance_squared)
                        dot = (dx * lx + dy * ly + dz * lz) / radius
                        if dot > 0:
                            lit_samples += 1

            if lit_samples:
                moon_frame[y * 32 + x] = max(
                    1,
                    min(
                        MOON_MAX_INTENSITY,
                        lit_samples * MOON_MAX_INTENSITY // sample_count,
                    ),
                )
            else:
                moon_frame[y * 32 + x] = 0

    for y in range(32):
        for x in range(32):
            rx, ry = rotate_coords_ccw(x, y)
            color = moon_frame[y * 32 + x]
            if bitmap[rx, ry] != color:
                bitmap[rx, ry] = color

    aclock_enabled = aclock_active()
    for i in range(len(analog_hand_pixels)):
        analog_hand_pixels[i] = 0
    render_feed_overlays(
        days_until_full_moon,
        aclock_enabled=aclock_enabled,
    )
    if aclock_enabled:
        draw_analog_clock(t)

    # Keep the digital clock visible in both analog and digital modes.
    hh_str = f"{t.tm_hour:02d}"
    mm_str = f"{t.tm_min:02d}"
    draw_digit(hh_str[0], 0, 0, color_index=CLOCK_DIGIT_COLOR)
    draw_digit(hh_str[1], 28, 0, color_index=CLOCK_DIGIT_COLOR)
    draw_digit(mm_str[0], 0, 26, color_index=CLOCK_DIGIT_COLOR)
    draw_digit(mm_str[1], 28, 26, color_index=CLOCK_DIGIT_COLOR)

# ----------------------------------------------------------------------
# Fireworks
# ----------------------------------------------------------------------
# Drawn on a transparent layer above the scene, so nothing needs redrawing.
FIREWORK_LAUNCH_TIME = 1.5
FIREWORKS_PER_SHOW = 10
FIREWORKS_AT_ONCE = 4  # At most 4; the shade table has no room for more
FIREWORK_MIN_INTERVAL = 0.5  # Random seconds between launches; a launch also
FIREWORK_MAX_INTERVAL = 4.0  # waits until fewer than FIREWORKS_AT_ONCE fly
HOURLY_FIREWORKS = 24  # Bigger show at every whole hour; 0 = no hourly show
HOURLY_MIN_INTERVAL = 0.2
HOURLY_MAX_INTERVAL = 1.2
FIREWORK_MOON_LEVEL = 0.3  # Moon dimming during fireworks; 1.0 = no dimming
FIREWORK_LEVELS = 15  # Shades per color; a pixel is ramp * 16 + shade
FIREWORK_COLORS = (
    (255, 20, 10),    # Red
    (255, 60, 0),     # Orange
    (255, 120, 0),    # Amber
    (255, 190, 10),   # Gold
    (190, 255, 0),    # Lime
    (30, 255, 30),    # Green
    (0, 255, 110),    # Mint
    (0, 255, 220),    # Turquoise
    (0, 150, 255),    # Sky blue
    (20, 50, 255),    # Blue
    (110, 30, 255),   # Violet
    (200, 20, 255),   # Purple
    (255, 20, 170),   # Magenta
    (255, 90, 120),   # Pink
)
last_firework_end = -10.0

class FireworkShades:
    """Firework colors blended with the scene, so sparks fade into it."""

    def __init__(self):
        self.shades = [None] * (16 * (2 + 3 * FIREWORKS_AT_ONCE))
        self.blended = {}

    def set_ramp(self, ramp, color):
        """Fill one color ramp, from nearly transparent to glowing hot."""
        for level in range(1, FIREWORK_LEVELS + 1):
            opacity = math.pow(level / FIREWORK_LEVELS, GAMMA)
            # The hottest shades glow towards white.
            white = max(0, level - 12) / 6.0
            r, g, b = [
                (c + (255 - c) * white) * opacity * MAX_BRIGHTNESS
                for c in color
            ]
            self.shades[ramp * 16 + level] = (r, g, b, 1.0 - opacity)
        self.blended.clear()

    def blend(self, key):
        """Return and cache the RGB565 color for scene color * 256 + shade."""
        r, g, b, see_through = self.shades[key & 0xFF]
        behind = palette[key >> 8]
        r = int(r + (behind >> 16) * see_through)
        g = int(g + ((behind >> 8) & 0xFF) * see_through)
        b = int(b + (behind & 0xFF) * see_through)
        color = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        self.blended[key] = color
        return color

def make_firework_sparks(style, first_ramp):
    """Return sparks as (vx, vy, lifetime, ramp, twinkles)."""
    sparks = []
    count = 28 if style == "ring" else 48
    speed = random.uniform(27.0, 33.0)
    tilt = random.uniform(0.45, 1.0)
    spin = random.uniform(0.0, math.pi)
    for i in range(count):
        ramp = first_ramp
        if style == "ring":
            angle = 2.0 * math.pi * i / count
            rx = math.cos(angle)
            ry = math.sin(angle) * tilt
            vx = rx * math.cos(spin) - ry * math.sin(spin)
            vy = rx * math.sin(spin) + ry * math.cos(spin)
            life = random.uniform(2.2, 2.9)
        else:
            # Evenly spread directions on a sphere, seen from the side.
            z = 1.0 - (2.0 * i + 1.0) / count
            flat = math.sqrt(1.0 - z * z) * random.uniform(0.9, 1.05)
            angle = i * 2.39996 + spin
            vx = math.cos(angle) * flat
            vy = math.sin(angle) * flat
            life = random.uniform(2.0, 3.3)
            if style == "willow":
                ramp = 0
            elif style == "double":
                if i % 2:
                    vx *= 0.5
                    vy *= 0.5
                    ramp = first_ramp + 1
            else:
                ramp = first_ramp + i % 3
        sparks.append((vx * speed, vy * speed, life, ramp, random.random() < 0.4))
    if style == "ring":
        # A small core in a second color.
        for i in range(14):
            angle = random.uniform(0.0, 2.0 * math.pi)
            core = speed * random.uniform(0.1, 0.4)
            sparks.append((
                math.cos(angle) * core, math.sin(angle) * core,
                random.uniform(1.6, 2.6), first_ramp + 1, True,
            ))
    return sparks

class Firework:
    """One rocket and its burst. Slots keep the colors of each one apart."""

    def __init__(self, slot, start, shades):
        self.slot = slot
        self.start = start
        self.style = random.choice(("peony", "double", "ring", "willow"))
        self.end_x = 16.0 + random.uniform(-2.0, 2.0)
        self.end_y = random.uniform(10.0, 13.5)
        # Launch within 15 degrees of straight below the display center.
        self.start_x = 16.0 + 16.0 * math.tan(
            math.radians(random.uniform(-15.0, 15.0))
        )
        self.gravity = 5.0 if self.style == "willow" else 2.5
        self.embers = []

        first_ramp = 2 + slot * 3  # Ramps 0 and 1 are shared
        first = random.randint(0, len(FIREWORK_COLORS) - 1)
        step = random.randint(2, 6)  # Keeps the three colors distinct
        for i in range(3):
            shades.set_ramp(
                first_ramp + i,
                FIREWORK_COLORS[(first + i * step) % len(FIREWORK_COLORS)],
            )
        self.sparks = make_firework_sparks(self.style, first_ramp)
        self.end = start + FIREWORK_LAUNCH_TIME + max(
            [spark[2] for spark in self.sparks]
        )

    def draw(self, now, plot):
        t = now - self.start
        if t < FIREWORK_LAUNCH_TIME:
            u = t / FIREWORK_LAUNCH_TIME
            rise = u * (2.0 - u)  # Slows down towards the top
            x = (
                self.start_x + (self.end_x - self.start_x) * rise +
                0.3 * math.sin(t * 17.0)
            )
            y = 32.0 + (self.end_y - 32.0) * rise
            for _ in range(2):
                self.embers.append((
                    x, y + 1.0, random.uniform(-3.5, 3.5),
                    random.uniform(5.0, 13.0), t, random.uniform(0.15, 0.45),
                ))
            plot(x, y + 1.0, 0, random.randint(10, 14))
            plot(x, y, 1, 15)
        else:
            burst = t - FIREWORK_LAUNCH_TIME
            end_x = self.end_x
            end_y = self.end_y
            if burst < 0.12:
                for dy in range(-3, 4):
                    for dx in range(-3, 4):
                        if dx * dx + dy * dy <= 10:
                            plot(end_x + dx, end_y + dy, 1, 15)
            travel = (1.0 - math.exp(-2.2 * burst)) / 2.2  # Air drag
            fall = 0.5 * self.gravity * burst * burst
            for vx, vy, life, ramp, twinkles in self.sparks:
                if burst >= life:
                    continue
                age = burst / life
                level = int(15.9 * (1.0 - age * age))
                if twinkles and age > 0.5:
                    if random.random() < 0.5:
                        level //= 3
                    elif random.random() < 0.15:
                        ramp = 1
                        level = 15
                plot(end_x + vx * travel, end_y + vy * travel + fall, ramp, level)

        if self.embers:
            alive = []
            for ember in self.embers:
                x, y, vx, vy, born, life = ember
                age = t - born
                if age < life:
                    plot(x + vx * age, y + vy * age, 0,
                         int(random.uniform(5.0, 13.0) * (1.0 - age / life)) + 1)
                    alive.append(ember)
            self.embers = alive

def animate_fireworks(layer, shades, count, min_interval, max_interval):
    levels = bytearray(32 * 32)  # Same pixel order as the layer
    colors = array.array("H", [0] * (32 * 32))  # 0 is transparent
    # The scene stands still during a show, so read it once.
    scene = [bitmap[i % 32, i // 32] * 256 for i in range(32 * 32)]
    blended = shades.blended

    def plot(x, y, ramp, level):
        x = int(x)
        y = int(y)
        if 0 <= x < 32 and 0 <= y < 32 and level > 0:
            index = (31 - x) * 32 + y  # Same mapping as rotate_coords_ccw()
            if level >= levels[index] & 15:
                levels[index] = ramp * 16 + level

    active = []
    launched = 0
    next_launch = 0.0
    fade_debt = 0.0
    frames = 0
    start = time.monotonic_ns()
    previous = 0.0

    while True:
        feed_watchdog()
        now = (time.monotonic_ns() - start) / 1e9
        dt = now - previous
        previous = now

        active = [firework for firework in active if now < firework.end]
        if launched >= count:
            if not active:
                break
        elif now >= next_launch and len(active) < FIREWORKS_AT_ONCE:
            used = [firework.slot for firework in active]
            slot = 0
            while slot in used:
                slot += 1
            firework = Firework(slot, now, shades)
            active.append(firework)
            launched += 1
            next_launch = now + random.uniform(min_interval, max_interval)
            print(
                f"Firework {launched}: {firework.style} "
                f"at {now:.1f}s, {len(active)} flying"
            )

        # Fade every lit pixel, which leaves glowing trails behind sparks.
        slow = any([firework.style == "willow" for firework in active])
        fade_debt += dt * (22.0 if slow else 32.0)
        fade = int(fade_debt)
        fade_debt -= fade
        if fade:
            for index, value in enumerate(levels):
                if value:
                    levels[index] = value - fade if value & 15 > fade else 0

        for firework in active:
            firework.draw(now, plot)

        for index, value in enumerate(levels):
            if value:
                key = scene[index] + value
                color = blended.get(key)
                colors[index] = shades.blend(key) if color is None else color
            elif colors[index]:
                colors[index] = 0
        bitmaptools.arrayblit(layer, colors)
        display.refresh()
        frames += 1

    print(f"Fireworks done: {now:.0f}s, {frames / now:.0f} fps")

@during("fireworks")
def launch_fireworks(
    count=FIREWORKS_PER_SHOW,
    min_interval=FIREWORK_MIN_INTERVAL,
    max_interval=FIREWORK_MAX_INTERVAL,
):
    """Play one show; blocks until the last firework has burned out.

    Fireworks always use full brightness over a dimmed moon. Feed text and
    analog hands are hidden meanwhile.
    """
    global last_firework_end

    hide_brightness_readout()
    reveal_afterwards = overlays_visible  # Still hidden during startup
    hide_overlays()
    brightness = current_brightness / 100.0
    layer_added = False
    try:
        gc.collect()
        shades = FireworkShades()
        shades.set_ramp(0, (255, 130, 25))  # Embers
        shades.set_ramp(1, (255, 235, 200))  # White sparkle
        layer = displayio.Bitmap(32, 32, 65535)
        converter = displayio.ColorConverter(
            input_colorspace=displayio.Colorspace.RGB565
        )
        converter.make_transparent(0)
        firework_grid = displayio.TileGrid(layer, pixel_shader=converter)
        display.auto_refresh = False
        set_palette_brightness(brightness, FIREWORK_MOON_LEVEL)
        group.append(firework_grid)
        layer_added = True
        animate_fireworks(layer, shades, count, min_interval, max_interval)
    except Exception as e:
        print("Fireworks failed:", e)
        traceback.print_exception(e)
    finally:
        if layer_added:
            group.pop()
        set_palette_brightness(brightness)
        if reveal_afterwards:
            reveal_overlays()
        display.auto_refresh = True
        last_firework_end = time.monotonic()

# ----------------------------------------------------------------------
# Startup Indicator
# ----------------------------------------------------------------------
# A ring with one segment per startup step, shown until the moon appears.
STARTUP_STEPS = 5  # Time, Adafruit IO, weather, feed values, moon
STARTUP_WAITING = 1
STARTUP_WORKING = 2
STARTUP_DONE = 3
STARTUP_FAILED = 4
startup_grid = None

def show_startup_ring():
    global startup_grid
    if startup_grid is not None:
        return
    colors = displayio.Palette(5)
    colors.make_transparent(0)
    colors[STARTUP_WAITING] = 0x101010
    colors[STARTUP_WORKING] = 0xFF7000
    colors[STARTUP_DONE] = 0x00A0A0
    colors[STARTUP_FAILED] = 0xC00000
    startup_grid = displayio.TileGrid(
        displayio.Bitmap(32, 32, 5), pixel_shader=colors
    )
    group.append(startup_grid)
    for step in range(STARTUP_STEPS):
        set_startup_step(step, STARTUP_WAITING)

def set_startup_step(step, state):
    """Color one ring segment, clockwise from the top."""
    if startup_grid is None:
        return
    for y in range(32):
        for x in range(32):
            dx = x - 15.5
            dy = y - 15.5
            if not 100.0 <= dx * dx + dy * dy <= 156.0:
                continue
            turn = (math.atan2(dx, -dy) / (2.0 * math.pi)) % 1.0 * STARTUP_STEPS
            # Leave a small gap between the segments.
            if int(turn) == step and 0.08 < turn - step < 0.92:
                rx, ry = rotate_coords_ccw(x, y)
                startup_grid.bitmap[rx, ry] = state

def run_startup_step(step, action):
    """Run a blocking startup action while its segment shows progress."""
    set_startup_step(step, STARTUP_WORKING)
    feed_watchdog()
    result = action()
    set_startup_step(step, STARTUP_DONE if result else STARTUP_FAILED)
    return result

def hide_startup_ring():
    global startup_grid
    if startup_grid is not None:
        group.remove(startup_grid)
        startup_grid = None

@during("Adafruit IO messages")
def read_initial_feeds():
    """Wait briefly until every feed has sent its current value."""
    global io

    expected = [feed for feed in AIO_FEEDS if feed not in MOMENTARY_FEEDS]
    deadline = time.monotonic() + 5.0
    while io and time.monotonic() < deadline:
        try:
            io.loop(timeout=MQTT_POLL_TIME)
        except (MMQTTException, OSError, ValueError, RuntimeError) as e:
            print("MQTT startup loop error:", e)
            io = None
            break
        if all([feed in aio_feeds for feed in expected]):
            return True
    print("Not all feed values arrived; continuing")
    return False

# Main Loop
# TEST_DAYS_OFFSET: Set to 14 to test full moon (or any number of days to test different phases)
TEST_DAYS_OFFSET = 0

def run_main():
    global io, rendered_aclock_enabled, cached_days_until_full_moon
    global last_rendered_clock_time, waiting_crash_report

    if (
        supervisor.runtime.run_reason == supervisor.RunReason.STARTUP and
        microcontroller.cpu.reset_reason == microcontroller.ResetReason.WATCHDOG
    ):
        print("Restarted by the watchdog after a hang")
        save_crash_report(f"Hang during: {set_activity('main loop')}")
    set_activity("main loop")
    # Read nvm only once: it is flash memory, and reading it all the time in
    # the main loop can disturb the matrix.
    waiting_crash_report = read_crash_report()
    start_watchdog()
    show_startup_ring()
    print("Initializing System...")
    time_synced = run_startup_step(0, sync_local_time)
    print("Connecting to Adafruit IO MQTT...")
    run_startup_step(1, connect_mqtt)
    last_mqtt_connect_attempt = time.monotonic()
    mqtt_retry_interval = 60
    print("Fetching initial weather...")
    run_startup_step(2, fetch_weather)
    print("Processing initial feed values...")
    run_startup_step(3, read_initial_feeds)
    print("Calculating the moon...")
    set_startup_step(4, STARTUP_WORKING)
    ready_firework_pending = True

    sync_interval = 3600
    sync_retry_interval = 60
    next_sync = time.monotonic() + (
        sync_interval if time_synced else sync_retry_interval
    )
    last_weather_fetch = time.monotonic()
    weather_fetch_interval = 1800  # Fetch weather every 30 minutes
    last_rendered_minute = None
    last_show_hour = None
    while True:
        feed_watchdog()
        handle_brightness_buttons()
        now = time.monotonic()
        if now >= next_sync:
            next_sync = now + (
                sync_interval if sync_local_time() else sync_retry_interval
            )
            feed_watchdog()

        if now - last_weather_fetch > weather_fetch_interval:
            if fetch_weather():
                mark_feed_overlay_dirty("temp")
                mark_feed_overlay_dirty("sun")
            last_weather_fetch = now
            feed_watchdog()

        # io.loop() blocks for a moment, so pause it while the buttons are in
        # use to keep repeated presses responsive.
        if now - last_brightness_press < BRIGHTNESS_PUBLISH_DELAY:
            time.sleep(0.02)
        elif io:
            # Keep MQTT connection alive and process incoming messages
            try:
                set_activity("Adafruit IO messages")
                if brightness_publish_pending:
                    publish_brightness()
                send_crash_report()
                io.loop(timeout=MQTT_POLL_TIME)
            except (MMQTTException, OSError, ValueError, RuntimeError) as e:
                print("MQTT loop error:", e)
                io = None
            set_activity("main loop")

        if io is None and now - last_mqtt_connect_attempt >= mqtt_retry_interval:
            print("Retrying Adafruit IO MQTT connection...")
            if connect_mqtt():
                read_initial_feeds()
            last_mqtt_connect_attempt = time.monotonic()

        current_time = time.struct_time(rtc.RTC().datetime)

        # Apply test offset if set
        if TEST_DAYS_OFFSET != 0:
            timestamp = time.mktime(current_time)
            timestamp += TEST_DAYS_OFFSET * 86400
            current_time = time.localtime(timestamp)

        minute_key = (
            current_time.tm_year, current_time.tm_mon, current_time.tm_mday,
            current_time.tm_hour, current_time.tm_min,
        )
        if minute_key != last_rendered_minute:
            illumination_percent, lx, ly, lz, days_since_epoch, sun_lon, moon_lon = (
                get_moon_geometry(current_time)
            )
            print(
                f"Moon illumination: {illumination_percent:.1f}% "
                f"at {current_time.tm_year:04d}-{current_time.tm_mon:02d}-"
                f"{current_time.tm_mday:02d} {current_time.tm_hour:02d}:"
                f"{current_time.tm_min:02d} local "
                f"(UTC offset {utc_offset_hours:+.1f}h, days since epoch {days_since_epoch:.5f}, "
                f"Sun/Moon longitude {sun_lon:.2f}/{moon_lon:.2f})"
            )

            cached_days_until_full_moon = days_to_full_moon(
                current_time, sun_lon, moon_lon
            )
            render_scene(
                lx,
                ly,
                lz,
                current_time,
                cached_days_until_full_moon,
            )
            rendered_aclock_enabled = aclock_active()
            last_rendered_clock_time = current_time
            last_rendered_minute = minute_key
            feed_overlay_dirty.clear()
            hide_startup_ring()
        elif feed_overlay_dirty:
            requested_aclock_enabled = aclock_active()
            if requested_aclock_enabled == rendered_aclock_enabled:
                if not rendered_aclock_enabled:
                    render_feed_overlays(
                        cached_days_until_full_moon,
                        feed_overlay_dirty,
                    )
                feed_overlay_dirty.clear()

        if ready_firework_pending and io:
            # One firework over the plain moon means the feeds are live.
            ready_firework_pending = False
            print("Ready")
            launch_fireworks(1)
            reveal_overlays()

        # The hour the program starts in gets no show of its own. A clock
        # correction in the middle of an hour does not start one either.
        if last_show_hour is None:
            last_show_hour = current_time.tm_hour
        elif current_time.tm_hour != last_show_hour and current_time.tm_min < 2:
            last_show_hour = current_time.tm_hour
            if HOURLY_FIREWORKS:
                print("Hourly fireworks")
                launch_fireworks(
                    HOURLY_FIREWORKS, HOURLY_MIN_INTERVAL, HOURLY_MAX_INTERVAL
                )

def restart_after_crash(error):
    print("Program crashed:", repr(error))
    traceback.print_exception(error)
    save_crash_report(
        f"Crash: {type(error).__name__}: {error} "
        f"(line {crash_line_number(error)}, during {set_activity('main loop')})"
    )
    gc.collect()
    print("Free heap:", gc.mem_free(), "bytes")
    print(f"Restarting in {CRASH_RESTART_DELAY} seconds")
    time.sleep(CRASH_RESTART_DELAY)
    microcontroller.reset()

try:
    try:
        run_main()
    except Exception as e:
        restart_after_crash(e)
except KeyboardInterrupt:
    # Ctrl-C opens the console; do not let the watchdog restart the board.
    microcontroller.watchdog.mode = None
    raise
