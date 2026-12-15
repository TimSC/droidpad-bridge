import json
import logging
import os
import ssl
import threading
import time
import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)

DEV = "thermostat/c077db7d7850"
SET_TOPIC = f"{DEV}/target/set"  # change to f"{DEV}/target" if your firmware listens there
DROIDPAD_IN = "DroidPad/feed"    # bridge -> phone
DROIDPAD_OUT = "DroidPad/cmd"    # phone  -> bridge (must match DroidPad's Topic setting)

BROKER_HOST = os.getenv("MQTT_HOST", "localhost")
BROKER_TLS = os.getenv("MQTT_TLS", "false").strip().lower() in {"1", "true", "yes", "on"}
BROKER_PORT = int(os.getenv("MQTT_PORT") or ("8883" if BROKER_TLS else "1883"))
BROKER_CA_FILE = os.getenv("MQTT_CA_FILE") or None
MQTT_CLIENT_ID = os.getenv("MQTT_DEVICE", "")
MQTT_PROTOCOL = os.getenv("MQTT_PROTOCOL", "3.1.1")
BROKER_USER = os.getenv("MQTT_USER", "thermostat")
BROKER_PASS = os.environ["MQTT_PASS"]

pending_timer = None
last_drag_ts = 0.0
timer_lock = threading.Lock()
latest_readings = {}


def publish(client, topic, payload, *, qos=0, retain=False):
    result = client.publish(topic, payload, qos=qos, retain=retain)
    if result.rc != mqtt.MQTT_ERR_SUCCESS:
        logger.error("MQTT publish to %s failed: %s", topic, mqtt.error_string(result.rc))
    return result.rc


def pub_ui(client, payload):
    publish(client, DROIDPAD_IN, json.dumps(payload), qos=1, retain=True)


def publish_gauges(client):
    for widget_id in ("hum", "temp"):
        if widget_id in latest_readings:
            payload = {
                "id": widget_id,
                "type": "GAUGE",
                "value": latest_readings[widget_id],
            }
            pub_ui(client, payload)


def publish_target(client):
    if "target" in latest_readings and time.monotonic() - last_drag_ts >= 1.5:
        pub_ui(client, {"id": "target", "type": "SLIDER", "value": latest_readings["target"]})


def refresh_target(client, stop):
    while not stop.wait(60):
        if client.is_connected():
            with timer_lock:
                publish_target(client)


def send_setpoint(client, raw_value):
    global pending_timer, last_drag_ts
    setpoint = round(float(raw_value) * 2) / 2

    with timer_lock:
        last_drag_ts = time.monotonic()
        if pending_timer:
            pending_timer.cancel()

        def _pub():
            payload = f"{setpoint:.1f}"
            if publish(client, SET_TOPIC, payload) == mqtt.MQTT_ERR_SUCCESS:
                logger.info("Published target temperature %s to %s", payload, SET_TOPIC)

        pending_timer = threading.Timer(0.35, _pub)
        pending_timer.daemon = True
        pending_timer.start()


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        logger.error("MQTT connect failed: %s", reason_code)
        return
    logger.info("Connected to MQTT broker at %s:%s (TLS %s)",
                BROKER_HOST, BROKER_PORT, "enabled" if BROKER_TLS else "disabled")
    for topic in (f"{DEV}/#", DROIDPAD_OUT):
        result, _ = client.subscribe(topic)
        if result != mqtt.MQTT_ERR_SUCCESS:
            logger.error("MQTT subscribe to %s failed: %s", topic, mqtt.error_string(result))


def on_subscribe(client, userdata, mid, reason_codes, properties):
    for reason_code in reason_codes:
        if reason_code.is_failure:
            logger.error("Broker rejected MQTT subscription (packet %s): %s", mid, reason_code)


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    if reason_code != 0:
        logger.error("MQTT disconnected: %s", reason_code)


def on_connect_fail(client, userdata):
    logger.error("MQTT reconnect to %s:%s failed", BROKER_HOST, BROKER_PORT)


def on_message(client, userdata, msg):
    topic = msg.topic
    text = msg.payload.decode("utf-8", errors="ignore").strip()

    try:
        if topic in (f"{DEV}/temperature", f"{DEV}/humidity"):
            widget_id = "temp" if topic.endswith("/temperature") else "hum"
            latest_readings[widget_id] = float(text)
            publish_gauges(client)
        elif topic == f"{DEV}/availability":
            state = "ON" if text.lower() == "online" else "OFF"
            pub_ui(client, {"id": "avail", "type": "LED", "state": state})
        elif topic == f"{DEV}/target":
            with timer_lock:
                latest_readings["target"] = float(text)
                publish_target(client)
        elif topic == DROIDPAD_OUT:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            if data.get("id") == "target" and data.get("type") == "SLIDER":
                send_setpoint(client, data["value"])
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        logger.warning("Skipping invalid MQTT message on %s: %s", topic, exc)


def main():
    protocols = {"3.1.1": mqtt.MQTTv311, "5": mqtt.MQTTv5}
    if MQTT_PROTOCOL not in protocols:
        raise ValueError("MQTT_PROTOCOL must be 3.1.1 or 5")
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=MQTT_CLIENT_ID,
        protocol=protocols[MQTT_PROTOCOL],
    )
    client.enable_logger()
    client.username_pw_set(BROKER_USER, BROKER_PASS)
    if BROKER_TLS:
        context = ssl.create_default_context()
        if BROKER_CA_FILE:
            context.load_verify_locations(cafile=BROKER_CA_FILE)
        client.tls_set_context(context)
    client.on_connect = on_connect
    client.on_connect_fail = on_connect_fail
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.on_subscribe = on_subscribe
    logger.info(
        "Connecting to MQTT broker at %s:%s (MQTT %s, TLS %s, user %r, client ID %r)",
        BROKER_HOST, BROKER_PORT, MQTT_PROTOCOL, "enabled" if BROKER_TLS else "disabled",
        BROKER_USER, MQTT_CLIENT_ID,
    )
    client.connect(BROKER_HOST, BROKER_PORT, 60)
    stop_refresh = threading.Event()
    refresh_thread = threading.Thread(target=refresh_target, args=(client, stop_refresh))
    refresh_thread.start()
    try:
        client.loop_forever()
    finally:
        stop_refresh.set()
        refresh_thread.join()
        with timer_lock:
            if pending_timer:
                pending_timer.cancel()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logger.setLevel(logging.INFO)
    main()
