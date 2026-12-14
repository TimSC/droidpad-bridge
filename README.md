# DroidPad MQTT bridge

Set `MQTT_DEVICE=bridge` to use `bridge` as the MQTT client ID, equivalent to `mosquitto_sub -i bridge`. The thermostat topic is `thermostat/c077db7d7850/#`. Give any subscriber running alongside the bridge a different client ID so the broker can keep both connected.

Set `MQTT_PROTOCOL=5` to use MQTT 5. The default is MQTT 3.1.1.

Set `MQTT_HOST`, `MQTT_USER`, and `MQTT_PASS` for your MQTT broker, then start the bridge with `docker compose up -d --build`. Set `MQTT_TLS=true` in your environment or `.env` to enable TLS. The bridge defaults to port 8883 with TLS enabled and port 1883 otherwise. Set `MQTT_PORT` to use a different port.

Use the broker hostname listed in its certificate as `MQTT_HOST`. The bridge uses the system trust store and verifies the broker certificate and hostname. For a private CA, add the following to `compose.override.yml` and place the CA certificate at `./broker-ca.pem`.

```yaml
services:
  bridge:
    environment:
      MQTT_CA_FILE: /etc/mqtt/broker-ca.pem
    volumes:
      - ./broker-ca.pem:/etc/mqtt/broker-ca.pem:ro
```

When running `bridge.py` directly, set `MQTT_CA_FILE` to the local path of the PEM file.
