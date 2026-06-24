# octopus-exporter

Prometheus exporter for [Octopus Energy](https://octopus.energy/) smart meter consumption data via the Kraken REST API.

Polls electricity and gas consumption history every 60 seconds and serves Prometheus metrics on `:9097/metrics`. Works with standard smart meters (30-minute resolution) and Octopus Home Mini (near-real-time).

## Metrics

| Metric | Description |
|--------|-------------|
| `octopus_electricity_consumption_kwh` | Electricity consumption in kWh (per interval) |
| `octopus_gas_consumption_m3` | Gas consumption in m³ (per interval) |
| `octopus_scrape_up` | 1 if the last API poll succeeded, 0 otherwise |
| `octopus_scrape_duration_seconds` | Duration of the last API scrape |

All consumption metrics carry `interval_start` and `interval_end` labels.

## Configuration

| Env var | Default | Description |
|---------|---------|-------------|
| `OCTOPUS_API_KEY` | (required) | API key from octopus.energy account dashboard |
| `OCTOPUS_ELECTRICITY_MPAN` | (required) | Electricity meter MPAN |
| `OCTOPUS_ELECTRICITY_SERIAL` | (required) | Electricity meter serial number |
| `OCTOPUS_GAS_MPRN` | (optional) | Gas meter MPRN |
| `OCTOPUS_GAS_SERIAL` | (optional) | Gas meter serial number |
| `PORT` | `9097` | HTTP port for `/metrics` |
| `SCRAPE_INTERVAL` | `60` | Seconds between API polls |
| `LOOKBACK_MINUTES` | `30` | Minutes of history to fetch per scrape |

Meter identifiers are available from the [Octopus account dashboard](https://octopus.energy/dashboard/developer/).

## Running in Kubernetes

See [`fluv/kube`](https://github.com/fluv/kube) `lifestyle/octopus-exporter.yaml` for the deployment manifest. The secret `octopus-credentials` must be present in the `lifestyle` namespace:

```
kubectl create secret generic octopus-credentials -n lifestyle \
  --from-literal=api-key=<key> \
  --from-literal=electricity-mpan=<mpan> \
  --from-literal=electricity-serial=<serial>
```
