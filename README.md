# Jackery Metrics
Polls the Jackery cloud API and writes metrics to InfluxDB for visualization in Grafana.

![screenshot](docs/screenshot.png)

## Setup

```
pip install -r requirements.txt
cp config.example.json config.json
```

edit config.json with your credentials

## Usage

```
python main.py
```

## Grafana

Import `grafana-dashboard.json` via Dashboards > Import.
*Note: assumes your influxdb bucket is named "jackery" and your datasource is named "InfluxDB". Edit the dashboard JSON if you have different names.*

## Notes

- Uses the Jackery cloud API
- Device reports to cloud every ~10 minutes
- This will logout any other sessions, including the mobile app
