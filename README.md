# USGS Water Data Alerts for Meshtastic

Polls the USGS Water Data API for recent readings at configured monitoring
locations. Readings at or above a configured threshold are formatted and
broadcast to a Meshtastic node over TCP. A local cache prevents the same
site/observation pair from being broadcast repeatedly.

These are user-configured threshold notifications, not official flood warnings
or a substitute for emergency alerts. Verify hazardous conditions with local
authorities and official sources.

## Requirements

- Python 3.9 or later.
- Network access to the USGS Water Data API.
- A Meshtastic node reachable over TCP and a configured channel.
- An API key configured as `USGS_API_KEY`.

## Install

From this directory, create and activate a virtual environment, then install
the dependencies:

### Windows PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### Linux/macOS

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` with your API key and node settings before running the script. The
script loads `.env` when `python-dotenv` is installed. Environment variables
already set by the process take precedence. Never commit `.env`.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `USGS_API_KEY` | Required | API key sent in the USGS `X-Api-Key` header. |
| `USGS_SITES` | `USGS-02307498` | Explicit site IDs to add to county discovery, including sites outside Hillsborough County. |
| `USGS_DISCOVERY_STATE_CODE` | `12` | State code used for active-site discovery. |
| `USGS_DISCOVERY_COUNTY_CODE` | `057` | Three-digit county code used for active-site discovery. |
| `USGS_DISCOVERY_DAYS` | `120` | Only discover readings observed within this many days. |
| `USGS_PARAMETER_CODE` | `00065` | Default USGS parameter; `00065` is gage height. |
| `MESHTASTIC_NODE_IP` | `192.0.2.1` | Node host name or IP address; replace the documentation-only default. |
| `MESHTASTIC_CHANNEL` | `2` | Meshtastic channel index. |
| `MESHTASTIC_CONNECTION_TIMEOUT` | `10` | Seconds to wait for the initial TCP connection to the node. |
| `INTERFACE_STABILIZATION_DELAY` | `3` | Seconds to wait after opening the node connection. |
| `RADIO_BUFFER_CLEAR_DELAY` | `6` | Seconds to wait between broadcasts. |
| `MAX_MESSAGE_LENGTH` | `200` | Maximum UTF-8 bytes in an alert message. |
| `USGS_CACHE_FILE` | `/scripts/logs/processed_usgs.txt` | Path to the processed-observation cache. |
| `MAX_CACHE_ENTRIES` | `500` | Maximum cache entries to retain. |
| `USGS_ALERT_STATE_FILE` | `/scripts/logs/usgs_alert_state.json` | Per-location last-sent alert state used for falling-update control. |
| `USGS_FALLING_UPDATE_FEET` | `0.0833` | Minimum drop within the same threshold band before another falling alert is sent; `0` disables suppression. |
| `USGS_LOG_FILE` | `/scripts/logs/usgs_alerts.log` | Log file path. |
| `USGS_LOCK_FILE` | `/scripts/logs/usgs_alerts_lock.pid` | Local run-lock path. |
| `LOCK_EXPIRY_MINUTES` | `5` | Age after which a local lock is considered stale. |
| `GLOBAL_MUTEX_LOCK` | `/tmp/meshtastic-node.lock` | Shared radio lock path on systems with `fcntl`; use the same path for every sender. |
| `USGS_RETRIES` | `5` | Maximum attempts for each USGS request. |
| `USGS_RETRY_DELAY` | `2` | Base retry delay in seconds. |
| `USGS_MAX_RETRY_DELAY` | `60` | Maximum retry delay in seconds. |
| `USGS_JITTER_PERCENT` | `0.25` | Maximum proportional random variation in retry delays. |

File paths in `.env` are resolved relative to the script's current working
directory; on Windows, set them to writable paths on that machine.

### Configured stations

Discovery queries the USGS `latest-continuous` collection for Florida
(`state_code=12`) and Hillsborough County (`county_code=057`), then keeps
configured stations with a matching parameter and a recent reading. The county
code is three digits; do not combine it with the state code as `12057`.
Configured sites outside the county, such as Lake Tarpon Canal, must be listed
in `USGS_SITES`.

Only stations with an entry in `SITE_CONFIG` are eligible to alert. Newly
discovered stations without configured labels and thresholds are logged and
skipped; add per-station values before enabling them. Thresholds below follow
the stage information supplied for these locations and have not been
independently verified. Action/Minor labels are shown where the supplied
references identified them; other values are configured alert levels, not
claims of official flood-stage status. Verify stages, units, and datums with
USGS, NWS, and local authorities before relying on alerts.

| USGS site | Broadcast label | Parameter | Warning | Severe |
| --- | --- | --- | ---: | ---: |
| `USGS-02306647` | Sweetwater Crk (Tampa) | `00065` | 15.0 ft (action) | 16.5 ft (minor) |
| `USGS-02304500` | Hillsborough R. (Tampa Dam) | `00065` | 23.0 ft | 24.0 ft |
| `USGS-02303330` | Hillsborough R. (Morris Br) | `00065` | 30.5 ft (action) | 32.0 ft (minor) |
| `USGS-02303000` | Hillsborough R. (Zephyrhills) | `00065` | 8.0 ft (action) | 10.0 ft (minor) |
| `USGS-02301500` | Alafia R. (Lithia) | `00065` | 13.0 ft (action) | 16.0 ft (minor) |
| `USGS-02300500` | Little Manatee R. (Wimauma) | `00065` | 9.5 ft (action) | 11.0 ft (minor) |
| `USGS-02301718` | Alafia R. (Riverview) | `00065` | 4.5 ft (surge) | 6.0 ft (surge) |
| `USGS-02307000` | Rocky Crk (Sulphur Springs) | `00065` | 7.5 ft | 9.0 ft |
| `USGS-02306654` | Henry St Canal (Tampa) | `00065` | 4.5 ft | 6.0 ft |
| `USGS-02301740` | N. Archie Crk (Progress Blvd) | `00065` | 5.0 ft | 6.5 ft |
| `USGS-02300554` | Little Manatee (Shell Pt) | `00065` | 3.5 ft (surge) | 5.0 ft (surge) |
| `USGS-02307498` | Lake Tarpon Canal (S-551), above and below structure | `63160` | 3.5 ft (NAVD88) | 5.0 ft (NAVD88) |

`SITE_CONFIG` in `water.py` is the source of station labels, parameter codes,
and thresholds. The Lake Tarpon Canal station uses parameter `63160` and
monitors both its “above structure” and “below structure” USGS time series.
The above-series alert is gated until the below-series reading reaches its
severe threshold. The other listed stations use `USGS_PARAMETER_CODE`
(default `00065`).

## Example payload

The script reads observations from the USGS response's `features` array. This
minimal example shows the properties it uses; a real API response can include
additional fields:

```json
{
  "features": [
    {
      "properties": {
        "monitoring_location_id": "USGS-02306647",
        "value": "16.7",
        "unit_of_measure": "ft",
        "time": "2026-12-07T20:30:00Z"
      }
    }
  ]
}
```

With the default thresholds, this reading exceeds the severe threshold and
produces an alert similar to the following (the observation time is converted
to the host's local timezone):

```text
🚨 USGS High Water Warning
📍 Sweetwater Crk (Tampa)
📅 Observed Dec 7 3:30PM
ⓘ Gage: 16.70 ft (Alert >= 16.5 ft)
🔗 [USGS](https://waterdata.usgs.gov/monitoring-location/USGS-02306647)
```

## Run

Run from the project directory so `.env` and relative paths resolve as expected:

```sh
python water.py
```

To send a manual current-level check for every discovered configured location,
pass the `--check` parameter:

```sh
python water.py --check
```

Use `--channel` to override `MESHTASTIC_CHANNEL` for one run:

```sh
python water.py --check --channel 2
```

The channel parameter also works for normal alert runs:

```sh
python water.py --channel 2
```

When `--channel` is omitted, the script uses the `MESHTASTIC_CHANNEL` value
from `.env` or the environment.

Use `--falling-update-feet` to override the configured minimum drop for one
run:

```sh
python water.py --falling-update-feet 0.0833
```

The script keeps a separate state entry for each location or configured time
series. The first alert for a location is always sent. A rise or unchanged
level continues to use the existing hourly-update behavior. A decrease within
the same advisory/warning band is sent only after the configured drop from the
last sent level. Crossing from advisory to warning, or warning back to advisory,
always sends immediately. Set `USGS_FALLING_UPDATE_FEET=0` or pass
`--falling-update-feet 0` to retain the previous send-every-observation behavior.

Check mode sends a status message even when a reading is below its warning
threshold:

```text
✅️ USGS Water Lvl Check
📍 Sweetwater Crk (Tampa)
📅 Observed Dec 7 3:30PM
ⓘ Gage: 16.70 ft (Alert >= 16.5 ft)
🔗 [USGS](https://waterdata.usgs.gov/monitoring-location/USGS-02306647)
```

Check-mode broadcasts are not added to the alert cache, so they do not affect
future alert deduplication. The normal `python water.py` invocation continues
to send only new threshold alerts.

The USGS API response does not provide a per-reading or per-event URL. The
script constructs an official USGS monitoring-location link from each
`monitoring_location_id` and adds it to the bottom of every alert and check
message.

When a message exceeds `MAX_MESSAGE_LENGTH`, the script truncates the preceding
header/location/observation details first. The complete gage reading and USGS
link remain at the bottom of the message.

Each run discovers recent continuous readings for Hillsborough County, keeps
the latest reading for each configured site/parameter (and each explicitly
configured time series), and adds explicit
`USGS_SITES` entries such as the out-of-county Lake Tarpon Canal station.
Readings below a station's warning threshold are skipped; each qualifying
site/observation timestamp is broadcast once unless falling-update suppression
applies. Discovered sites without a
`SITE_CONFIG` entry are logged and skipped. Logs and cache data are local
runtime state; back them up only if you need to preserve deduplication history.

On systems without `fcntl` (including Windows), the shared radio mutex is
skipped. Avoid running multiple senders concurrently on those systems.

## Cron scheduling

The script acquires the shared radio mutex internally. On Linux, its default is
`/tmp/meshtastic-node.lock`, matching the lock path in the crontab examples
below. Scripts that acquire this mutex internally use a non-blocking lock: if
another sender owns it, that run exits without sending. Do not wrap this script
in an external `flock` using the same path; the nested lock can prevent it from
acquiring the mutex.

Example: run every 10 minutes, starting at minute 6. Adjust the offset and
frequency to your needs:

```cron
# USGS Water Data: mutex acquired internally; do not add an external flock
6-56/10 * * * * cd /scripts/waterdata && /usr/bin/timeout 240 /scripts/waterdata/.venv/bin/python /scripts/waterdata/water.py >> /scripts/logs/usgs_water_cron.log 2>&1
```

The existing five-minute jobs use offsets that collectively start a job every
minute, so no whole-minute offset is guaranteed to be idle. The shared mutex
prevents simultaneous radio access, but internally locking jobs can skip a run
when the radio is busy. If every poll must run, use a blocking queue or change
all senders to a single consistent waiting-lock strategy; do not mix an
external lock with a script that internally locks the same file.

The schedule you supplied has these start patterns and lock behavior:

| Job | Starts | Coordination |
| --- | --- | --- |
| Weather | Hourly at `:00` | External `flock` |
| NOAA | Every 5 minutes at `:01`, `:06`, etc. | Internal non-blocking lock |
| Earthquakes | Every 5 minutes at `:02`, `:07`, etc. | External `flock` |
| Eqmatrix | Every 5 minutes at `:03`, `:08`, etc. | External `flock` |
| Volcano | Every 5 minutes at `:04`, `:09`, etc. | External `flock` |
| Space weather | Every 5 minutes at `:00`, `:05`, etc. | Internal non-blocking lock |
| Tsunami | Every 10 minutes | External `flock` |
| NASA NEO | At `00:08`, `06:08`, `12:08`, `18:08` | External `flock` |
| Announcer | At `00:09` and `12:09` | External `flock` |
| Water data | Every 10 minutes at `:06`, `:16`, etc. in the example above | Internal non-blocking lock |

Scheduling checks for the crontab shown in deployment:

- Keep all lock-aware senders on the same `/tmp/meshtastic-node.lock` path.
- Use external `flock -w 45` only for scripts that do not lock internally.
  Keep the lock outside `timeout`, so the timeout budget measures the running
  script after the lock is acquired.
- Leave enough timeout for county discovery, explicit extra-site requests, and
  broadcasts. Review retry settings if adding many manual sites.
- Check logs and exit statuses for lock timeouts and `timeout` exits (status
  124); a staggered start time alone does not prevent runtime overlap.
- The announcer comment says every six hours, but `9 */12 * * *` runs at 00:09
  and 12:09. If six-hourly is intended, use `9 */6 * * *`.
- Verify paths and capitalization against the Linux deployment; paths are
  case-sensitive.

## Publishing checklist

- Set `USGS_API_KEY` through `.env` or the deployment environment; never put it
  in source code or commit `.env`.
- Replace the example node address and verify the channel.
- Confirm thresholds match the selected parameter's units.
- Verify log, lock, and cache paths are writable.
- Review staged files carefully; this project is a subdirectory of a larger
  scripts repository.

See [SECURITY.md](SECURITY.md) for vulnerability reporting and [LICENSE](LICENSE)
for the license designation.
