#!/usr/bin/env python3
"""Poll Jackery cloud API and write metrics to InfluxDB."""

import json
import logging
import sys
import time
from pathlib import Path

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

from jackery_api import JackeryAPI, JackeryAuthError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent / "config.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        log.error("config.json not found. Copy config.example.json and fill in your values.")
        sys.exit(1)
    with open(CONFIG_PATH) as f:
        return json.load(f)


def build_point(device_name: str, metrics: dict) -> Point:
    point = Point("jackery").tag("device", device_name)
    for key, value in metrics.items():
        if isinstance(value, bool):
            point = point.field(key, value)
        elif isinstance(value, (int, float)):
            point = point.field(key, float(value))
    return point


def main():
    config = load_config()

    jackery = JackeryAPI(
        account=config["jackery"]["email"],
        password=config["jackery"]["password"],
    )

    influx = InfluxDBClient(
        url=config["influxdb"]["url"],
        token=config["influxdb"]["token"],
        org=config["influxdb"]["org"],
    )
    write_api = influx.write_api(write_options=SYNCHRONOUS)
    bucket = config["influxdb"]["bucket"]

    interval = config.get("poll_interval_seconds", 60)

    log.info("Starting Jackery metrics collector (every %ds)", interval)

    # Discover devices once at startup
    devices = jackery.get_devices()
    if not devices:
        log.error("No devices found on this account")
        sys.exit(1)

    for d in devices:
        log.info("Found device: %s (id: %s)", d.get("devName", "?"), d["devId"])

    last_metrics = {}  # track per-device to skip duplicate writes

    while True:
        for device in devices:
            dev_id = device["devId"]
            dev_name = device.get("devName", dev_id)
            try:
                metrics = jackery.get_device_metrics(dev_id)
                if not metrics:
                    log.warning("No metrics returned for %s", dev_name)
                    continue

                if metrics == last_metrics.get(dev_id):
                    log.debug("%s | no change, skipping write", dev_name)
                    continue

                last_metrics[dev_id] = metrics
                point = build_point(dev_name, metrics)
                write_api.write(bucket=bucket, record=point)

                log.info(
                    "%s | battery=%s%% in=%sW out=%sW",
                    dev_name,
                    metrics.get("battery_percent", "?"),
                    metrics.get("input_watts", "?"),
                    metrics.get("output_watts", "?"),
                )
            except JackeryAuthError:
                log.error("Authentication failed - check your credentials")
                sys.exit(1)
            except Exception:
                log.exception("Error polling %s", dev_name)

        time.sleep(interval)


if __name__ == "__main__":
    main()
