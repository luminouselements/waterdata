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
| `USGS_SITES` | `USGS-02306647,USGS-02304500` | Comma-separated USGS monitoring location IDs. |
| `USGS_PARAMETER_CODE` | `00065` | USGS parameter to query. `00065` is gage height. |
| `USGS_WARNING_THRESHOLD` | `3.5` | Minimum reading that triggers an alert. |
| `USGS_SEVERE_THRESHOLD` | `5.0` | Reading at which the message is labeled severe. |
| `MESHTASTIC_NODE_IP` | `192.0.2.1` | Node host name or IP address; replace the documentation-only default. |
| `MESHTASTIC_CHANNEL` | `2` | Meshtastic channel index. |
| `INTERFACE_STABILIZATION_DELAY` | `3` | Seconds to wait after opening the node connection. |
| `RADIO_BUFFER_CLEAR_DELAY` | `6` | Seconds to wait between broadcasts. |
| `MAX_MESSAGE_LENGTH` | `200` | Maximum UTF-8 bytes in an alert message. |
| `USGS_CACHE_FILE` | `/scripts/logs/processed_usgs.txt` | Path to the processed-observation cache. |
| `MAX_CACHE_ENTRIES` | `500` | Maximum cache entries to retain. |
| `USGS_LOG_FILE` | `/scripts/logs/usgs_alerts.log` | Log file path. |
| `USGS_LOCK_FILE` | `/scripts/logs/usgs_alerts_lock.pid` | Local run-lock path. |
| `LOCK_EXPIRY_MINUTES` | `5` | Age after which a local lock is considered stale. |
| `GLOBAL_MUTEX_LOCK` | `/tmp/meshtastic-node.lock` | Shared radio lock path on systems with `fcntl`; use the same path for every sender. |
| `USGS_RETRIES` | `5` | Maximum attempts for each USGS request. |
| `USGS_RETRY_DELAY` | `2` | Base retry delay in seconds. |
| `USGS_MAX_RETRY_DELAY` | `60` | Maximum retry delay in seconds. |
| `USGS_JITTER_PERCENT` | `0.25` | Maximum proportional random variation in retry delays. |

Set warning and severe thresholds in the units returned by the selected USGS
parameter. If changing `USGS_PARAMETER_CODE`, check the API's returned units
and configure both thresholds accordingly. File paths in `.env` are resolved
relative to the script's current working directory; on Windows, set them to
writable paths on that machine.

## Example payload

The script reads observations from the USGS response's `features` array. This
minimal example shows the properties it uses; a real API response can include
additional fields:

```json
{
  "features": [
    {
      "properties": {
        "monitoring_location_id": "USGS-02304500",
        "value": "5.26",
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
📍 Hillsborough R. (Tampa)
📅 Observed Dec 7 3:30PM
ⓘ Gage: 5.26 ft (Alert >= 5.0 ft)
```

## Run

Run from the project directory so `.env` and relative paths resolve as expected:

```sh
python water.py
```

The script fetches the latest reading for each configured site. It skips
readings below the warning threshold and broadcasts each new qualifying
site/observation timestamp once. Logs and cache data are local runtime state;
back them up only if you need to preserve deduplication history.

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
- Leave enough timeout for API retries and broadcasts. The water script can
  spend up to about 80 seconds retrying each of its two default sites.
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
