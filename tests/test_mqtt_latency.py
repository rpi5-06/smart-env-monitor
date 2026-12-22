#!/usr/bin/env python3
"""
測試 1：MQTT 通訊成功率與往返延遲 (RTT)

main.py 執行中時，從電腦或樹莓派送 N 個 ping 到 {prefix}/cmd/ping，
main.py 收到後回 {prefix}/pong，本程式統計：成功率、平均/中位數/P95/最大延遲。
路徑: 測試端 -> broker -> 樹莓派 main.py -> broker -> 測試端

用法: python tests/test_mqtt_latency.py --count 100 --interval 0.5
結果存成 tests/results/mqtt_latency_YYYYmmdd_HHMMSS.csv
"""
import argparse
import csv
import json
import os
import statistics
import sys
import threading
import time
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config as C  # noqa: E402
import paho.mqtt.client as mqtt  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--count", type=int, default=100)
parser.add_argument("--interval", type=float, default=0.5)
parser.add_argument("--timeout", type=float, default=5.0)
args = parser.parse_args()

sent, rtts, lock = {}, {}, threading.Lock()
connected = threading.Event()


def on_connect(client, userdata, flags, rc, props):
    client.subscribe(f"{C.MQTT_PREFIX}/pong", qos=1)
    connected.set()


def on_message(client, userdata, msg):
    now = time.time()
    data = json.loads(msg.payload)
    with lock:
        i = data.get("id")
        if i in sent and i not in rtts:
            rtts[i] = now - sent[i]


client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                     client_id=f"latency-test-{os.getpid()}", protocol=mqtt.MQTTv5)
client.on_connect = on_connect
client.on_message = on_message
client.connect(C.MQTT_BROKER, C.MQTT_PORT)
client.loop_start()
if not connected.wait(10):
    sys.exit("連不上 MQTT broker")
time.sleep(1)

print(f"送出 {args.count} 個 ping 到 {C.MQTT_PREFIX}/cmd/ping ...")
for i in range(args.count):
    ts = time.time()
    with lock:
        sent[i] = ts
    client.publish(f"{C.MQTT_PREFIX}/cmd/ping", json.dumps({"id": i, "sent_ts": ts}), qos=1)
    time.sleep(args.interval)
time.sleep(args.timeout)
client.loop_stop()

ok = sorted(rtts.values())
rate = len(ok) / args.count * 100
print(f"\n成功 {len(ok)}/{args.count} = {rate:.1f}%")
if ok:
    p95 = ok[min(len(ok) - 1, int(len(ok) * 0.95))]
    print(f"RTT 平均 {statistics.mean(ok)*1000:.0f} ms | 中位數 {statistics.median(ok)*1000:.0f} ms | "
          f"P95 {p95*1000:.0f} ms | 最小 {ok[0]*1000:.0f} ms | 最大 {ok[-1]*1000:.0f} ms")

os.makedirs(os.path.join(os.path.dirname(__file__), "results"), exist_ok=True)
path = os.path.join(os.path.dirname(__file__), "results",
                    f"mqtt_latency_{datetime.now():%Y%m%d_%H%M%S}.csv")
with open(path, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["id", "sent_ts", "rtt_ms", "received"])
    for i in range(args.count):
        r = rtts.get(i)
        w.writerow([i, f"{sent[i]:.3f}", f"{r*1000:.1f}" if r else "", int(r is not None)])
print("結果已存到", path)
