#!/usr/bin/python3
import os
import socket
import time
import logging
import atexit
import random
import argparse
import json
from datetime import datetime, timedelta, timezone

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

try:
    import requests
except ImportError:  # pragma: no cover - dependency validation
    raise SystemExit("Missing dependency: requests")

try:
    import meshtastic
    import meshtastic.tcp_interface
except ImportError:  # pragma: no cover - optional runtime dependency
    meshtastic = None

try:
    from dotenv import load_dotenv, find_dotenv
except ImportError:  # pragma: no cover - optional dependency
    def load_dotenv(*args, **kwargs):
        return False

    def find_dotenv(*args, **kwargs):
        return ""

load_dotenv(find_dotenv())

# USGS Water Data OGC API Configuration
USGS_API_KEY = os.environ.get("USGS_API_KEY")
if not USGS_API_KEY:
    raise SystemExit("Missing required configuration: USGS_API_KEY")

# Explicit sites outside the dynamic county discovery.
USGS_SITES = [
    s.strip()
    for s in os.environ.get("USGS_SITES", "USGS-02307498").split(",")
    if s.strip()
]

# Parameter 00065 is the default gage-height parameter.
USGS_PARAMETER_CODE = os.environ.get("USGS_PARAMETER_CODE", "00065")
USGS_DISCOVERY_STATE_CODE = os.environ.get("USGS_DISCOVERY_STATE_CODE", "12")
USGS_DISCOVERY_COUNTY_CODE = os.environ.get("USGS_DISCOVERY_COUNTY_CODE", "057")
USGS_DISCOVERY_DAYS = int(os.environ.get("USGS_DISCOVERY_DAYS", "120"))
USGS_DISCOVERY_PAGE_SIZE = 10000

SITE_CONFIG = {
    "USGS-02306647": {
        "label": "Sweetwater Crk (Tampa)",
        "warn": 15.0,
        "severe": 16.5,
    },
    "USGS-02304500": {
        "label": "Hillsborough R. (Tampa Dam)",
        "warn": 23.5,
        "severe": 25.0,
    },
    "USGS-02303330": {
        "label": "Hillsborough R. (Morris Br)",
        "warn": 30.5,
        "severe": 32.5,
    },
    "USGS-02303000": {
        "label": "Hillsborough R. (Zephyrhills)",
        "warn": 8.0,
        "severe": 10.0,
    },
    "USGS-02301500": {
        "label": "Alafia R. (Lithia)",
        "warn": 13.0,
        "severe": 16.0,
    },
    "USGS-02300500": {
        "label": "Little Manatee R. (Wimauma)",
        "warn": 9.5,
        "severe": 11.0,
    },
    "USGS-02301718": {
        "label": "Alafia R. (Riverview)",
        "warn": 4.5,
        "severe": 6.0,
    },
    "USGS-02307000": {
        "label": "Rocky Crk (Sulphur Springs)",
        "warn": 7.5,
        "severe": 9.5,
    },
    "USGS-02306654": {
        "label": "Henry St Canal (Tampa)",
        "warn": 4.5,
        "severe": 6.0,
    },
    "USGS-02301740": {
        "label": "N. Archie Crk (Progress Blvd)",
        "warn": 14.5,
        "severe": 16.0,
    },
    "USGS-02300554": {
        "label": "Little Manatee (Shell Pt)",
        "warn": 3.5,
        "severe": 5.0,
    },
    "USGS-02307498": {
        "label": "Lake Tarpon Canal (S-551)",
        "warn": 3.5,
        "severe": 5.0,
        "parameter_code": "63160",
        "series_labels": {
            "f38a57ccac5a426e8388b8507fa9bbce": "above structure",
            "c26ccd8dfe3c4b91918bb37662711683": "below structure",
        },
        "gate_series": {
            "target": "f38a57ccac5a426e8388b8507fa9bbce",
            "trigger": "c26ccd8dfe3c4b91918bb37662711683",
            "min_category": "warning",
        },
    },
}

USGS_BASE_URL = (
    "https://api.waterdata.usgs.gov/ogcapi/v1/collections/latest-continuous/items"
)
USGS_MONITORING_LOCATION_BASE_URL = (
    "https://waterdata.usgs.gov/monitoring-location"
)

# Meshtastic Configuration
NODE_IP = os.environ.get("MESHTASTIC_NODE_IP", "192.168.50.49")
CHANNEL_INDEX = int(os.environ.get("MESHTASTIC_CHANNEL", "5"))
MESHTASTIC_CONNECTION_TIMEOUT = float(
    os.environ.get("MESHTASTIC_CONNECTION_TIMEOUT", "10")
)

# Timing Configuration
STABILIZATION_TIME = int(os.environ.get("INTERFACE_STABILIZATION_DELAY", "3"))
BUFFER_CLEAR_TIME = int(os.environ.get("RADIO_BUFFER_CLEAR_DELAY", "6"))

# Alert Formatting (UTF-8 byte cap)
MAX_MESSAGE_BYTES = int(os.environ.get("MAX_MESSAGE_LENGTH", "200"))

# File Locations
CACHE_FILE = os.environ.get("USGS_CACHE_FILE", "/scripts/logs/processed_usgs.txt")
MAX_CACHE_ENTRIES = int(os.environ.get("MAX_CACHE_ENTRIES", "500"))
STATE_FILE = os.environ.get(
    "USGS_ALERT_STATE_FILE",
    "/scripts/logs/usgs_alert_state.json",
)
FALLING_UPDATE_FEET = float(
    os.environ.get("USGS_FALLING_UPDATE_FEET", "0.0833")
)
LOG_FILE = os.environ.get("USGS_LOG_FILE", "/scripts/logs/usgs_alerts.log")
LOCK_FILE = os.environ.get("USGS_LOCK_FILE", "/scripts/logs/usgs_alerts_lock.pid")
LOCK_EXPIRY_MINUTES = int(os.environ.get("LOCK_EXPIRY_MINUTES", "5"))

# Global Meshtastic Hardware Mutex (shared with noa_alerts.py)
GLOBAL_MUTEX_LOCK = os.environ.get("GLOBAL_MUTEX_LOCK", "/tmp/meshtastic-node.lock")

# Retry Configuration
USGS_RETRIES = int(os.environ.get("USGS_RETRIES", "5"))
USGS_RETRY_DELAY = int(os.environ.get("USGS_RETRY_DELAY", "2"))
USGS_MAX_RETRY_DELAY = int(os.environ.get("USGS_MAX_RETRY_DELAY", "60"))
USGS_JITTER_PERCENT = float(os.environ.get("USGS_JITTER_PERCENT", "0.25"))


def ensure_parent_directory(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)


ensure_parent_directory(LOG_FILE)
ensure_parent_directory(CACHE_FILE)
ensure_parent_directory(LOCK_FILE)

logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

global_mutex_handle = None


def acquire_lock():
    ensure_parent_directory(LOCK_FILE)
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE, "r") as f:
                lock_time_str = f.read().strip()
            if lock_time_str:
                lock_time = datetime.fromtimestamp(float(lock_time_str))
                if datetime.now() - lock_time < timedelta(minutes=LOCK_EXPIRY_MINUTES):
                    logging.warning("Local lock active. Aborting run.")
                    return False
            os.remove(LOCK_FILE)
        except Exception as e:
            logging.error(f"Error checking lock file: {e}")

    try:
        with open(LOCK_FILE, "w") as f:
            f.write(str(time.time()))
        return True
    except Exception as e:
        logging.error(f"Failed to create lock file: {e}")
        return False


def release_lock():
    try:
        if os.path.exists(LOCK_FILE):
            os.remove(LOCK_FILE)
    except Exception as e:
        logging.error(f"Failed to release lock: {e}")


def acquire_global_mutex():
    global global_mutex_handle
    if fcntl is None:
        logging.info("fcntl not available; skipping global mutex acquisition.")
        return True

    try:
        mutex_dir = os.path.dirname(GLOBAL_MUTEX_LOCK)
        if mutex_dir:
            os.makedirs(mutex_dir, exist_ok=True)

        if global_mutex_handle is not None:
            try:
                global_mutex_handle.close()
            except Exception:
                pass

        global_mutex_handle = open(GLOBAL_MUTEX_LOCK, "w")
        fcntl.flock(global_mutex_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        logging.info(f"Global mutex acquired: {GLOBAL_MUTEX_LOCK}")
        return True

    except BlockingIOError:
        logging.warning("Another Meshtastic process already owns the mutex.")
        if global_mutex_handle is not None:
            try:
                global_mutex_handle.close()
            except Exception:
                pass
            global_mutex_handle = None
        return False

    except Exception as e:
        logging.error(f"Failed to acquire mutex: {e}")
        if global_mutex_handle is not None:
            try:
                global_mutex_handle.close()
            except Exception:
                pass
            global_mutex_handle = None
        return False


def release_global_mutex():
    global global_mutex_handle
    if fcntl is None:
        return

    try:
        if global_mutex_handle:
            fcntl.flock(global_mutex_handle, fcntl.LOCK_UN)
            global_mutex_handle.close()
            global_mutex_handle = None
            logging.info(f"Released mutex: {GLOBAL_MUTEX_LOCK}")
    except Exception as e:
        logging.error(f"Failed to release mutex: {e}")


def load_processed_alerts():
    if not os.path.exists(CACHE_FILE):
        return set()
    try:
        with open(CACHE_FILE, "r") as f:
            return set(line.strip() for line in f if line.strip())
    except Exception as e:
        logging.error(f"Error parsing cache: {e}")
        return set()


def save_processed_alert(alert_id):
    try:
        ensure_parent_directory(CACHE_FILE)
        entries = []
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, "r") as f:
                entries = [line.strip() for line in f if line.strip()]

        entries.append(alert_id)
        entries = entries[-MAX_CACHE_ENTRIES:]

        with open(CACHE_FILE, "w") as f:
            for entry in entries:
                f.write(f"{entry}\n")
    except Exception as e:
        logging.error(f"Error updating cache: {e}")


def load_alert_state():
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r") as f:
            state = json.load(f)
        if not isinstance(state, dict):
            raise ValueError("alert state root is not an object")
        return state
    except Exception as e:
        logging.error(f"Error parsing alert state: {e}")
        return {}


def save_alert_state(state):
    temporary_file = f"{STATE_FILE}.tmp"
    try:
        ensure_parent_directory(STATE_FILE)
        with open(temporary_file, "w") as f:
            json.dump(state, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(temporary_file, STATE_FILE)
    except Exception as e:
        logging.error(f"Error updating alert state: {e}")


def alert_state_key(site_id, properties):
    series_id = properties.get("time_series_id")
    series_labels = SITE_CONFIG[site_id].get("series_labels", {})
    if series_id in series_labels:
        return f"{site_id}:{series_id}"
    return site_id


def alert_category(value, config):
    if value >= config["severe"]:
        return "warning"
    return "advisory"


def nonnegative_float(value):
    try:
        parsed = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError("must be a number") from e
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def should_send_falling_update(
    state,
    state_key,
    value,
    category,
    falling_update_feet,
):
    if falling_update_feet <= 0:
        return True

    previous = state.get(state_key)
    if not isinstance(previous, dict):
        return True

    try:
        previous_value = float(previous["value"])
    except (KeyError, TypeError, ValueError):
        return True

    if value >= previous_value:
        return True
    if category != previous.get("category"):
        return True
    return previous_value - value >= falling_update_feet - 1e-9


def fetch_usgs_data(params, request_name):
    headers = {
        "Accept": "application/geo+json",
        "X-Api-Key": USGS_API_KEY,
        "User-Agent": "MeshtasticAlertBot/1.1",
    }

    for attempt in range(1, USGS_RETRIES + 1):
        try:
            response = requests.get(
                USGS_BASE_URL,
                params=params,
                headers=headers,
                timeout=10,
            )
            response.raise_for_status()
            logging.info(f"Fetched {request_name} on attempt {attempt}")
            return response.json()

        except Exception as e:
            logging.warning(
                f"USGS fetch for {request_name} attempt "
                f"{attempt}/{USGS_RETRIES} failed: {e}"
            )
            if attempt < USGS_RETRIES:
                base_delay = min(
                    USGS_RETRY_DELAY * (2 ** (attempt - 1)),
                    USGS_MAX_RETRY_DELAY,
                )
                jitter = random.uniform(
                    -base_delay * USGS_JITTER_PERCENT,
                    base_delay * USGS_JITTER_PERCENT,
                )
                time.sleep(max(1, base_delay + jitter))

    logging.error(f"USGS fetch for {request_name} failed after all retries.")
    return None


def discovery_time_window():
    start = (
        datetime.now(timezone.utc) - timedelta(days=USGS_DISCOVERY_DAYS)
    ).replace(microsecond=0)
    return f"{start.isoformat().replace('+00:00', 'Z')}/.."


def observation_time_key(properties):
    time_value = properties.get("time")
    if not time_value:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        timestamp = datetime.fromisoformat(time_value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


def keep_latest_reading(readings, site_id, properties):
    series_labels = SITE_CONFIG.get(site_id, {}).get("series_labels", {})
    time_series_id = properties.get("time_series_id")
    reading_key = (
        f"{site_id}:{time_series_id}"
        if time_series_id in series_labels
        else site_id
    )
    current = readings.get(reading_key)
    if current is None or (
        observation_time_key(properties) > observation_time_key(current)
    ):
        readings[reading_key] = properties


def is_configured_time_series(site_id, properties):
    config = SITE_CONFIG.get(site_id, {})
    selected_series_id = config.get("selected_series_id")
    if selected_series_id:
        return properties.get("time_series_id") == selected_series_id

    series_labels = config.get("series_labels", {})
    return not series_labels or properties.get("time_series_id") in series_labels


def fetch_site_reading(site_id, parameter_code):
    params = {
        "monitoring_location_id": site_id,
        "parameter_code": parameter_code,
        "time": discovery_time_window(),
        "limit": USGS_DISCOVERY_PAGE_SIZE,
        "f": "json",
    }
    return fetch_usgs_data(params, site_id)


def discover_active_site_readings():
    params = {
        "state_code": USGS_DISCOVERY_STATE_CODE,
        "county_code": USGS_DISCOVERY_COUNTY_CODE,
        "time": discovery_time_window(),
        "limit": USGS_DISCOVERY_PAGE_SIZE,
        "offset": 0,
        "properties": (
            "time_series_id,monitoring_location_id,parameter_code,"
            "time,value,unit_of_measure"
        ),
        "f": "json",
    }
    readings = {}
    unconfigured_sites = set()

    while True:
        page = fetch_usgs_data(
            params,
            f"active sites in county {USGS_DISCOVERY_COUNTY_CODE}",
        )
        if page is None:
            return None

        features = page.get("features")
        if not isinstance(features, list):
            logging.error("USGS discovery response is missing its features array.")
            return None

        for feature in features:
            properties = feature.get("properties") or {}
            site_id = properties.get("monitoring_location_id")
            if not site_id:
                continue

            config = SITE_CONFIG.get(site_id)
            parameter_code = str(properties.get("parameter_code", ""))
            if config is None:
                if parameter_code == USGS_PARAMETER_CODE:
                    unconfigured_sites.add(site_id)
                continue

            expected_parameter = str(
                config.get("parameter_code", USGS_PARAMETER_CODE)
            )
            if (
                parameter_code == expected_parameter
                and is_configured_time_series(site_id, properties)
            ):
                keep_latest_reading(readings, site_id, properties)

        if len(features) < USGS_DISCOVERY_PAGE_SIZE:
            break
        params["offset"] += len(features)

    if unconfigured_sites:
        logging.warning(
            "Discovered active sites without configured alert thresholds; "
            "skipping them: %s",
            ", ".join(sorted(unconfigured_sites)),
        )

    for site_id in USGS_SITES:
        config = SITE_CONFIG.get(site_id)
        if config is None:
            logging.warning(
                "Skipping explicitly configured site %s because SITE_CONFIG "
                "has no label and thresholds.",
                site_id,
            )
            continue
        if any(
            key == site_id or key.startswith(f"{site_id}:")
            for key in readings
        ):
            continue

        parameter_code = str(config.get("parameter_code", USGS_PARAMETER_CODE))
        data = fetch_site_reading(site_id, parameter_code)
        if not data or not isinstance(data.get("features"), list):
            continue
        for feature in data["features"]:
            properties = feature.get("properties") or {}
            if (
                str(properties.get("parameter_code", "")) == parameter_code
                and is_configured_time_series(site_id, properties)
            ):
                keep_latest_reading(readings, site_id, properties)

    logging.info(
        "Selected %d configured active site(s) with readings from the last %d days.",
        len(readings),
        USGS_DISCOVERY_DAYS,
    )
    return readings


def parse_to_short_date(iso_str):
    if not iso_str:
        return "Now"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        return (
            f"{dt.strftime('%b')} "
            f"{dt.day} "
            f"{dt.strftime('%I:%M%p').lstrip('0').replace(':00', '')}"
        )
    except Exception:
        return iso_str[:16]


def truncate_utf8_bytes(text, max_bytes):
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    # Reserve 3 bytes for "..."
    trimmed = encoded[: max(0, max_bytes - 3)].decode("utf-8", errors="ignore")
    return trimmed + "..."


def _format_level_message(properties, header=None):
    site_id = properties.get("monitoring_location_id", "USGS")
    raw_val = properties.get("value")
    unit = properties.get("unit_of_measure", "ft")
    time_str = properties.get("time", "")
    config = SITE_CONFIG.get(site_id)
    if config is None:
        raise ValueError(f"No alert configuration for USGS site {site_id}")
    warning_threshold = config["warn"]
    severe_threshold = config["severe"]

    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        val = 0.0

    is_severe = val >= severe_threshold
    if header is None:
        sev_emoji = "🚨" if is_severe else "⚠️"
        level_label = (
            "High Water Warning" if is_severe else "Elevated Water Advisory"
        )
        header = f"{sev_emoji} USGS {level_label}"

    short_area = config["label"]
    if len(short_area) > 30:
        short_area = short_area[:27] + "..."
    series_label = config.get("series_labels", {}).get(
        properties.get("time_series_id")
    )
    series_message = f"↕ {series_label}\n" if series_label else ""

    threshold_used = severe_threshold if is_severe else warning_threshold
    usgs_url = f"{USGS_MONITORING_LOCATION_BASE_URL}/{site_id}"

    prefix_message = (
        f"{header}\n"
        f"📍 {short_area}\n"
        f"{series_message}"
        f"📅 Observed {parse_to_short_date(time_str)}\n"
    )
    gage_message = (
        f"ⓘ Gage: {val:.2f} {unit} "
        f"(Alert >= {threshold_used:.1f} {unit})"
    )
    link_message = f"\n🔗 [USGS]({usgs_url})"
    available_bytes = (
        MAX_MESSAGE_BYTES
        - len(gage_message.encode("utf-8"))
        - len(link_message.encode("utf-8"))
        - 1
    )
    full_message = (
        truncate_utf8_bytes(prefix_message, available_bytes).rstrip("\n")
        + "\n"
        + gage_message
        + link_message
    )

    return full_message


def format_alert_message(properties):
    return _format_level_message(properties)


def format_check_message(properties):
    return _format_level_message(properties, "✅️ USGS Water Lvl Check")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Send USGS water alerts or a manual current-level check."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="send current levels for all discovered configured locations",
    )
    parser.add_argument(
        "--channel",
        type=int,
        help="Meshtastic channel index for this run (overrides MESHTASTIC_CHANNEL)",
    )
    parser.add_argument(
        "--falling-update-feet",
        type=nonnegative_float,
        help="minimum drop within a threshold band before sending another alert",
    )
    return parser.parse_args(argv)


def create_meshtastic_interface():
    class TimeoutTCPInterface(meshtastic.tcp_interface.TCPInterface):
        def myConnect(self):
            self.socket = socket.create_connection(
                (self.hostname, self.portNumber),
                timeout=MESHTASTIC_CONNECTION_TIMEOUT,
            )

    logging.info(
        "Connecting to Meshtastic node %s:%d (timeout %.1fs).",
        NODE_IP,
        4403,
        MESHTASTIC_CONNECTION_TIMEOUT,
    )
    return TimeoutTCPInterface(hostname=NODE_IP)


def main(argv=None):
    args = parse_args(argv)
    channel_index = args.channel if args.channel is not None else CHANNEL_INDEX
    falling_update_feet = (
        args.falling_update_feet
        if args.falling_update_feet is not None
        else FALLING_UPDATE_FEET
    )

    if not acquire_lock():
        return

    atexit.register(release_lock)

    try:
        if meshtastic is None:
            logging.error("Meshtastic library is not available; cannot broadcast alerts.")
            return

        processed = set() if args.check else load_processed_alerts()
        alert_state = {} if args.check else load_alert_state()
        messages = []
        readings = discover_active_site_readings()
        if readings is None:
            logging.error("County site discovery failed; skipping this run.")
            return

        for props in readings.values():
            site_id = props.get("monitoring_location_id")
            if site_id not in SITE_CONFIG:
                continue
            config = SITE_CONFIG[site_id]
            warning_threshold = config["warn"]
            obs_time = props.get("time", "")
            raw_val = props.get("value")

            try:
                val = float(raw_val)
            except (TypeError, ValueError):
                continue

            if not args.check and val < warning_threshold:
                logging.info(
                    f"{site_id} at {val} ft is below threshold ({warning_threshold} ft)."
                )
                continue

            if args.check:
                messages.append((None, props, None, None))
                continue

            gate = config.get("gate_series")
            series_id = props.get("time_series_id")
            if gate and series_id == gate["target"]:
                trigger_key = f"{site_id}:{gate['trigger']}"
                trigger_props = readings.get(trigger_key)
                try:
                    trigger_val = (
                        float(trigger_props["value"]) if trigger_props else None
                    )
                except (KeyError, TypeError, ValueError):
                    trigger_val = None

                if (
                    trigger_val is None
                    or alert_category(trigger_val, config)
                    != gate["min_category"]
                ):
                    logging.info(
                        f"Suppressing {site_id}:{series_id} ({val} ft); "
                        f"waiting for {trigger_key} to reach severe "
                        f"({config['severe']} ft)."
                    )
                    continue

            # Keep separately configured time series independently deduplicated.
            state_key = alert_state_key(site_id, props)
            alert_id = f"{state_key}:{obs_time}"
            category = alert_category(val, config)
            if alert_id in processed:
                continue
            if not should_send_falling_update(
                alert_state,
                state_key,
                val,
                category,
                falling_update_feet,
            ):
                logging.info(
                    f"Suppressing falling update for {state_key}: "
                    f"{val} ft; requires a {falling_update_feet:.4f} ft drop."
                )
                continue
            messages.append((alert_id, props, state_key, category))

        if not messages:
            return

        if not acquire_global_mutex():
            return

        atexit.register(release_global_mutex)

        interface = create_meshtastic_interface()

        try:
            time.sleep(STABILIZATION_TIME)

            for alert_id, props, state_key, category in messages:
                if args.check:
                    msg = format_check_message(props)
                    logging.info(f"Broadcasting level check: {msg!r}")
                else:
                    msg = format_alert_message(props)
                    logging.info(f"Broadcasting {alert_id}: {msg!r}")

                interface.sendText(
                    text=msg,
                    channelIndex=channel_index,
                )

                if not args.check:
                    save_processed_alert(alert_id)
                    alert_state[state_key] = {
                        "category": category,
                        "time": props.get("time", ""),
                        "value": float(props["value"]),
                    }
                    save_alert_state(alert_state)
                time.sleep(BUFFER_CLEAR_TIME)

        finally:
            interface.close()

    except Exception as e:
        logging.error(f"Fatal error: {e}")

    finally:
        release_global_mutex()
        release_lock()


if __name__ == "__main__":
    main()