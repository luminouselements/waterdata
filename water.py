#!/usr/bin/python3
import os
import time
import logging
import atexit
import random
from datetime import datetime, timedelta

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

# Comma-separated monitoring location IDs (e.g., Old Tampa Bay, Hillsborough River)
USGS_SITES = [
    s.strip()
    for s in os.environ.get("USGS_SITES", "USGS-02306647,USGS-02304500").split(",")
    if s.strip()
]

# Parameter 00065 = Gage height (ft), 00060 = Discharge (cfs)
USGS_PARAMETER_CODE = os.environ.get("USGS_PARAMETER_CODE", "00065")

# Alert Thresholds (triggers alert only when value >= WARNING_THRESHOLD)
WARNING_THRESHOLD = float(os.environ.get("USGS_WARNING_THRESHOLD", "3.5"))
SEVERE_THRESHOLD = float(os.environ.get("USGS_SEVERE_THRESHOLD", "5.0"))

USGS_BASE_URL = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/continuous/items"

# Friendly site names for compact Meshtastic display
SITE_LABELS = {
    "USGS-02306647": "Old Tampa Bay (Safety Harbor)",
    "USGS-02304500": "Hillsborough R. (Tampa)",
}

# Meshtastic Configuration
NODE_IP = os.environ.get("MESHTASTIC_NODE_IP", "192.168.50.49")
CHANNEL_INDEX = int(os.environ.get("MESHTASTIC_CHANNEL", "5"))

# Timing Configuration
STABILIZATION_TIME = int(os.environ.get("INTERFACE_STABILIZATION_DELAY", "3"))
BUFFER_CLEAR_TIME = int(os.environ.get("RADIO_BUFFER_CLEAR_DELAY", "6"))

# Alert Formatting (UTF-8 byte cap)
MAX_MESSAGE_BYTES = int(os.environ.get("MAX_MESSAGE_LENGTH", "200"))

# File Locations
CACHE_FILE = os.environ.get("USGS_CACHE_FILE", "/scripts/logs/processed_usgs.txt")
MAX_CACHE_ENTRIES = int(os.environ.get("MAX_CACHE_ENTRIES", "500"))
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


def fetch_site_reading(site_id):
    headers = {
        "Accept": "application/geo+json",
        "X-Api-Key": USGS_API_KEY,
        "User-Agent": "MeshtasticAlertBot/1.1",
    }
    params = {
        "monitoring_location_id": site_id,
        "parameter_code": USGS_PARAMETER_CODE,
        "limit": 1,
        "sortby": "-time",
        "f": "json",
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
            logging.info(f"Fetched {site_id} on attempt {attempt}")
            return response.json()

        except Exception as e:
            logging.warning(
                f"USGS fetch for {site_id} attempt {attempt}/{USGS_RETRIES} failed: {e}"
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

    logging.error(f"USGS fetch for {site_id} failed after all retries.")
    return None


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


def format_alert_message(properties):
    site_id = properties.get("monitoring_location_id", "USGS")
    raw_val = properties.get("value")
    unit = properties.get("unit_of_measure", "ft")
    time_str = properties.get("time", "")

    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        val = 0.0

    is_severe = val >= SEVERE_THRESHOLD
    sev_emoji = "🚨" if is_severe else "⚠️"
    level_label = "High Water Warning" if is_severe else "Elevated Water Advisory"

    short_area = SITE_LABELS.get(site_id, site_id)
    if len(short_area) > 30:
        short_area = short_area[:27] + "..."

    threshold_used = SEVERE_THRESHOLD if is_severe else WARNING_THRESHOLD

    full_message = (
        f"{sev_emoji} USGS {level_label}\n"
        f"📍 {short_area}\n"
        f"📅 Observed {parse_to_short_date(time_str)}\n"
        f"ⓘ Gage: {val:.2f} {unit} (Alert >= {threshold_used:.1f} {unit})"
    )

    return truncate_utf8_bytes(full_message, MAX_MESSAGE_BYTES)


def main():
    if not acquire_lock():
        return

    atexit.register(release_lock)

    try:
        if not acquire_global_mutex():
            return

        atexit.register(release_global_mutex)

        if meshtastic is None:
            logging.error("Meshtastic library is not available; cannot broadcast alerts.")
            return

        processed = load_processed_alerts()
        new_alerts = []

        for site_id in USGS_SITES:
            data = fetch_site_reading(site_id)
            if not data or "features" not in data:
                continue

            for feature in data.get("features", []):
                props = feature.get("properties") or {}
                obs_time = props.get("time", "")
                raw_val = props.get("value")

                try:
                    val = float(raw_val)
                except (TypeError, ValueError):
                    continue

                if val < WARNING_THRESHOLD:
                    logging.info(
                        f"{site_id} at {val} ft is below threshold ({WARNING_THRESHOLD} ft)."
                    )
                    continue

                # Deduplicate by site + observation timestamp
                alert_id = f"{site_id}:{obs_time}"
                if alert_id not in processed:
                    new_alerts.append((alert_id, props))

        if not new_alerts:
            return

        interface = meshtastic.tcp_interface.TCPInterface(hostname=NODE_IP)

        try:
            time.sleep(STABILIZATION_TIME)

            for alert_id, props in new_alerts:
                msg = format_alert_message(props)
                logging.info(f"Broadcasting {alert_id}: {msg!r}")

                interface.sendText(
                    text=msg,
                    channelIndex=CHANNEL_INDEX,
                )

                save_processed_alert(alert_id)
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