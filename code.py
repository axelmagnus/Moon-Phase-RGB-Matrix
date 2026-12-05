import os
import time
import math
import wifi
import socketpool
import ssl
import adafruit_requests
import rtc
import displayio
from adafruit_matrixportal.matrix import Matrix

# ----------------------------------------------------------------------
# Display & Brightness Setup
# ----------------------------------------------------------------------
MAX_BRIGHTNESS = 1
GAMMA = 2.2

# ----------------------------------------------------------------------
# 4x6 Pixel Font Definition
# ----------------------------------------------------------------------
FONT_4x6 = {
    '0': [[0,1,1,0],[1,0,0,1],[1,0,0,1],[1,0,0,1],[1,0,0,1],[0,1,1,0]],
    '1': [[0,0,1,0],[0,1,1,0],[0,0,1,0],[0,0,1,0],[0,0,1,0],[0,1,1,1]],
    '2': [[0,1,1,0],[1,0,0,1],[0,0,0,1],[0,1,1,0],[1,0,0,0],[1,1,1,1]],
    '3': [[0,1,1,0],[1,0,0,1],[0,0,1,1],[0,0,0,1],[1,0,0,1],[0,1,1,0]],
    '4': [[1,0,0,1],[1,0,0,1],[1,1,1,1],[0,0,0,1],[0,0,0,1],[0,0,0,1]],
    '5': [[1,1,1,1],[1,0,0,0],[1,1,1,0],[0,0,0,1],[1,0,0,1],[0,1,1,0]],
    '6': [[0,1,1,0],[1,0,0,0],[1,1,1,0],[1,0,0,1],[1,0,0,1],[0,1,1,0]],
    '7': [[1,1,1,1],[0,0,0,1],[0,0,1,0],[0,1,0,0],[0,1,0,0],[0,1,0,0]],
    '8': [[0,1,1,0],[1,0,0,1],[0,1,1,0],[1,0,0,1],[1,0,0,1],[0,1,1,0]],
    '9': [[0,1,1,0],[1,0,0,1],[1,0,0,1],[0,1,1,1],[0,0,0,1],[0,1,1,0]],
}

# ----------------------------------------------------------------------
# Hardware Matrix Setup
# ----------------------------------------------------------------------
displayio.release_displays()

matrix = Matrix(width=32, height=32, bit_depth=6)
display = matrix.display

bitmap = displayio.Bitmap(32, 32, 256)
moon_frame = bytearray(32 * 32)
palette = displayio.Palette(256)

# Index 0: Deep Space Background
palette[0] = 0x000000

# Indices 1..253: Warm Gamma-Corrected Moon Light (Prevents green edge fringe)
for i in range(1, 254):
    norm = i / 253.0
    gamma_val = math.pow(norm, GAMMA)

    r = int(gamma_val * 255 * MAX_BRIGHTNESS)
    g = int(gamma_val * 242 * MAX_BRIGHTNESS)
    b = int(gamma_val * 224 * MAX_BRIGHTNESS)

    # Prevent color truncation near dim crescent edges
    if r > 0 and r < 2: r = 2
    if g > 0 and g < 2: g = 2
    if b > 0 and b < 2: b = 2

    palette[i] = (r << 16) | (g << 8) | b

# Index 255: Crisp Warm White for Time Digits
r_dig = int(255 * MAX_BRIGHTNESS)
g_dig = int(240 * MAX_BRIGHTNESS)
b_dig = int(220 * MAX_BRIGHTNESS)
palette[255] = (r_dig << 16) | (g_dig << 8) | b_dig

group = displayio.Group()
tile_grid = displayio.TileGrid(bitmap, pixel_shader=palette)
group.append(tile_grid)
display.root_group = group

# ----------------------------------------------------------------------
# Time Synchronization (DST Auto-Managed)
# ----------------------------------------------------------------------
MOON_LATITUDE = 55.60
MOON_LONGITUDE = 13.00
UTC_STANDARD_OFFSET_HOURS = float(os.getenv("UTC_STANDARD_OFFSET_HOURS", "1"))
utc_offset_hours = UTC_STANDARD_OFFSET_HOURS

def sync_local_time():
    global utc_offset_hours

    ssid = os.getenv("CIRCUITPY_WIFI_SSID")
    password = os.getenv("CIRCUITPY_WIFI_PASSWORD")
    tz = os.getenv("TIMEZONE", "Europe/Stockholm")

    if not ssid:
        print("WiFi SSID missing from settings.toml!")
        return False

    try:
        if not wifi.radio.connected:
            print(f"Connecting to WiFi: {ssid}...")
            wifi.radio.connect(ssid, password)
            print("WiFi Connected! IP:", wifi.radio.ipv4_address)

        pool = socketpool.SocketPool(wifi.radio)
        ssl_ctx = ssl.create_default_context()
        requests = adafruit_requests.Session(pool, ssl_ctx)

        try:
            url = f"https://timeapi.io/api/time/current/zone?timeZone={tz}"
            res = requests.get(url, timeout=5)
            data = res.json()
            res.close()

            y, m, d = data["year"], data["month"], data["day"]
            hh, mm, ss = data["hour"], data["minute"], data["seconds"]
            utc_offset_hours = UTC_STANDARD_OFFSET_HOURS + (1 if data["dstActive"] else 0)
            rtc.RTC().datetime = time.struct_time((y, m, d, hh, mm, ss, 0, -1, -1))
            print(
                f"Time Synced (TimeAPI): {hh:02d}:{mm:02d}:{ss:02d} "
                f"(UTC offset {utc_offset_hours:+.1f}h)"
            )
            return True
        except Exception as e1:
            print("TimeAPI failed, trying WorldTimeAPI...", e1)

        url = f"http://worldtimeapi.org/api/timezone/{tz}"
        res = requests.get(url, timeout=5)
        data = res.json()
        res.close()

        dt_str = data["datetime"]
        date_part, time_part = dt_str.split("T")
        y, m, d = map(int, date_part.split("-"))
        time_clean = time_part.split(".")[0].split("+")[0].split("-")[0]
        hh, mm, ss = map(int, time_clean.split(":"))

        utc_offset_hours = (data["raw_offset"] + data["dst_offset"]) / 3600
        rtc.RTC().datetime = time.struct_time((y, m, d, hh, mm, ss, 0, -1, -1))
        print(
            f"Time Synced (WorldTimeAPI): {hh:02d}:{mm:02d}:{ss:02d} "
            f"(UTC offset {utc_offset_hours:+.1f}h)"
        )
        return True

    except Exception as e:
        print("Network Time Sync Failed:", e)
        return False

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

def get_moon_geometry(t):
    """Return local illuminated percent and the Sun direction in the display frame."""
    year, month, day = t.tm_year, t.tm_mon, t.tm_mday
    hour = t.tm_hour + t.tm_min / 60.0 + t.tm_sec / 3600.0 - utc_offset_hours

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

def draw_digit(char, start_x, start_y, color_index=255):
    if char not in FONT_4x6:
        return
    grid = FONT_4x6[char]
    for row in range(6):
        for col in range(4):
            if grid[row][col] == 1:
                rx, ry = rotate_coords_ccw(start_x + col, start_y + row)
                bitmap[rx, ry] = color_index
            else:
                rx, ry = rotate_coords_ccw(start_x + col, start_y + row)
                bitmap[rx, ry] = 0

CRESCENT_WIDTH_SCALE = 1.16

def render_scene(lx, ly, lz, t):
    if lz < 0:
        horizontal_length = math.sqrt(lx * lx + ly * ly)
        elongation = math.acos(max(-1.0, min(1.0, -lz)))
        visual_elongation = min(math.pi / 2, elongation * CRESCENT_WIDTH_SCALE)
        if horizontal_length > 1e-8:
            scale = math.sin(visual_elongation) / horizontal_length
            lx *= scale
            ly *= scale
        lz = -math.cos(visual_elongation)

    radius = 15.3
    radius_squared = radius * radius
    cx, cy = 15.5, 15.5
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
                moon_frame[y * 32 + x] = max(1, min(253, lit_samples * 253 // sample_count))
            else:
                moon_frame[y * 32 + x] = 0

    for y in range(32):
        for x in range(32):
            rx, ry = rotate_coords_ccw(x, y)
            color = moon_frame[y * 32 + x]
            if bitmap[rx, ry] != color:
                bitmap[rx, ry] = color

    # 2. Time Display: Hours on Top Row, Minutes on Bottom Row
    hh_str = f"{t.tm_hour:02d}"
    mm_str = f"{t.tm_min:02d}"

    draw_digit(hh_str[0], 0, 0)     # Top-Left: Hour Tens
    draw_digit(hh_str[1], 28, 0)    # Top-Right: Hour Units
    draw_digit(mm_str[0], 0, 26)    # Bottom-Left: Minute Tens
    draw_digit(mm_str[1], 28, 26)   # Bottom-Right: Minute Units

# Main Loop
# TEST_DAYS_OFFSET: Set to 14 to test full moon (or any number of days to test different phases)
TEST_DAYS_OFFSET = 0

print("Initializing System...")
sync_local_time()

last_sync = time.monotonic()
sync_interval = 3600
last_reported_illumination = None
last_rendered_minute = None

while True:
    now = time.monotonic()
    if now - last_sync > sync_interval:
        if sync_local_time():
            last_sync = now

    current_time = time.struct_time(rtc.RTC().datetime)

    # Apply test offset if set (for testing different moon phases)
    if TEST_DAYS_OFFSET != 0:
        timestamp = time.mktime(current_time)
        timestamp += TEST_DAYS_OFFSET * 86400  # 86400 seconds per day
        current_time = time.localtime(timestamp)

    minute_key = (
        current_time.tm_year, current_time.tm_mon, current_time.tm_mday,
        current_time.tm_hour, current_time.tm_min,
    )
    if minute_key != last_rendered_minute:
        illumination_percent, lx, ly, lz, days_since_epoch, sun_lon, moon_lon = (
            get_moon_geometry(current_time)
        )
        if illumination_percent != last_reported_illumination:
            print(
                f"Moon illumination: {illumination_percent:.1f}% "
                f"at {current_time.tm_year:04d}-{current_time.tm_mon:02d}-"
                f"{current_time.tm_mday:02d} {current_time.tm_hour:02d}:"
                f"{current_time.tm_min:02d} local "
                f"(UTC offset {utc_offset_hours:+.1f}h, days since epoch {days_since_epoch:.5f}, "
                f"Sun/Moon longitude {sun_lon:.2f}/{moon_lon:.2f})"
            )
            last_reported_illumination = illumination_percent

        render_scene(lx, ly, lz, current_time)
        last_rendered_minute = minute_key

    time.sleep(10)