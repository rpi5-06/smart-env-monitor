"""網路通訊模組：MQTT (本地儀表板/遠端控制)、AWS IoT Core (雲端)、LINE Messaging API (通知)。

每個模組都設計成「失敗不影響主程式」：網路斷線時感測、警報、SQLite 照常運作。
"""
import json
import os
import threading
import time

import requests


# ======================================================================
# MQTT：與 Node-RED 儀表板、LINE bot 溝通
# ======================================================================
class MqttLink:
    """
    發布:  {prefix}/telemetry  每筆量測 (retain，儀表板一打開就有最新值)
           {prefix}/event      警報事件
           {prefix}/status     online / offline (LWT)
           {prefix}/pong       回應 ping，用於延遲測試
    訂閱:  {prefix}/cmd/#      temp_high, humi_high, mute, ping
    """

    def __init__(self, broker, port, prefix, client_id, on_command):
        import paho.mqtt.client as mqtt
        self.mqtt = mqtt
        self.prefix = prefix
        self.on_command = on_command
        self.connected = False
        self.client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=client_id, protocol=mqtt.MQTTv5)
        self.client.will_set(f"{prefix}/status", "offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.connect_async(broker, port, keepalive=30)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"[MQTT] 連線失敗: {reason_code}", flush=True)
            return
        self.connected = True
        client.subscribe(f"{self.prefix}/cmd/#", qos=1)
        client.publish(f"{self.prefix}/status", "online", qos=1, retain=True)
        print("[MQTT] 已連線", flush=True)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected = False
        print(f"[MQTT] 斷線: {reason_code}，自動重連中", flush=True)

    def _on_message(self, client, userdata, msg):
        name = msg.topic.rsplit("/", 1)[-1]
        text = msg.payload.decode(errors="ignore").strip()
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError:
            data = {"value": text}
        if not isinstance(data, dict):           # Node-RED slider 直接送數字
            data = {"value": data}
        self.on_command(name, data)

    def publish(self, sub_topic, payload, retain=False, qos=0):
        if not self.connected:
            return False
        info = self.client.publish(f"{self.prefix}/{sub_topic}",
                                   json.dumps(payload, ensure_ascii=False), qos=qos, retain=retain)
        return info.rc == self.mqtt.MQTT_ERR_SUCCESS

    def close(self):
        if self.connected:
            self.client.publish(f"{self.prefix}/status", "offline", qos=1, retain=True).wait_for_publish(2)
        self.client.loop_stop()
        self.client.disconnect()


# ======================================================================
# AWS IoT Core：以 X.509 憑證 (mTLS) 連線，IoT Rule -> Lambda -> DynamoDB
# ======================================================================
class AwsLink:
    def __init__(self, endpoint, cert, key, ca, client_id):
        from awsiot import mqtt5_client_builder
        from awscrt import mqtt5
        self.mqtt5 = mqtt5
        self.connected = False
        kwargs = dict(
            endpoint=endpoint, cert_filepath=cert, pri_key_filepath=key, client_id=client_id,
            on_lifecycle_connection_success=self._ok,
            on_lifecycle_connection_failure=self._fail,
            on_lifecycle_disconnection=self._lost,
        )
        if ca and os.path.exists(ca):
            kwargs["ca_filepath"] = ca
        self.client = mqtt5_client_builder.mtls_from_path(**kwargs)
        self.client.start()

    def _ok(self, data):
        self.connected = True
        print("[AWS] 已連線 AWS IoT Core", flush=True)

    def _fail(self, data):
        self.connected = False
        print(f"[AWS] 連線失敗: {data.exception}", flush=True)

    def _lost(self, data):
        self.connected = False
        print("[AWS] 斷線，自動重連中", flush=True)

    def publish(self, topic, payload):
        if not self.connected:
            return False
        self.client.publish(self.mqtt5.PublishPacket(
            topic=topic, payload=json.dumps(payload), qos=self.mqtt5.QoS.AT_LEAST_ONCE))
        return True

    def close(self):
        self.client.stop()


# ======================================================================
# LINE Messaging API：Push message
# ======================================================================
class LineNotifier:
    API = "https://api.line.me/v2/bot/message/push"

    def __init__(self, token, user_id, cooldown=300, on_result=None):
        self.token = token
        self.user_id = user_id
        self.cooldown = cooldown
        self.on_result = on_result          # callback(ok, detail, seconds)
        self._last = {}

    def send(self, text, key=None, force=False):
        """key 相同的通知在 cooldown 秒內只送一次，避免警報來回跳動時洗版"""
        now = time.time()
        if key and not force and now - self._last.get(key, 0) < self.cooldown:
            return False
        if key:
            self._last[key] = now
        threading.Thread(target=self._push, args=(text, key), daemon=True).start()
        return True

    def _push(self, text, key):
        t0 = time.time()
        try:
            r = requests.post(
                self.API,
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                json={"to": self.user_id, "messages": [{"type": "text", "text": text[:4900]}]},
                timeout=10)
            ok, detail = r.status_code == 200, f"{key} HTTP {r.status_code}"
        except requests.RequestException as e:
            ok, detail = False, f"{key} {e.__class__.__name__}"
        elapsed = time.time() - t0
        print(f"[LINE] {'成功' if ok else '失敗'} {detail} ({elapsed:.2f}s)", flush=True)
        if self.on_result:
            self.on_result(ok, detail, elapsed)
