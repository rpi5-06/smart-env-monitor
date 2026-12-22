#!/usr/bin/env python3
"""
智慧室內環境監測與異常警報系統 — 主程式 (在 Raspberry Pi 5 上執行)

功能
- DHT11 每 3 秒量測溫溼度，計算體感溫度 (NWS Heat Index)
- 邊緣運算：突波過濾、超過門檻、溫度急升、感測器故障 -> 本地警報 (LED + 蜂鳴器)
- LCD1602 四頁畫面，按鍵短按換頁、長按 2 秒靜音
- SQLite 記錄每筆量測與事件
- MQTT -> Node-RED 儀表板；可從儀表板 / LINE 遠端調整門檻、靜音
- AWS IoT Core -> IoT Rule -> Lambda -> DynamoDB 雲端保存
- LINE Messaging API 推播警報 / 恢復通知

執行: python main.py   (Ctrl+C 結束)
"""
import signal
import threading
import time
from datetime import datetime

import adafruit_dht
import board
from gpiozero import LED, Buzzer, Button

import config as C
from analytics import AnomalyDetector, heat_index_c, heat_level
from storage import Storage

PAGES = 4
REASON_TEXT = {"TEMP": "溫度過高", "HUMI": "濕度過高", "RISE": "溫度急升", "FAULT": "感測器故障"}


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.temp = self.humi = self.hi = None
        self.level = ("--", "--")
        self.rise = 0.0
        self.reasons = []
        self.muted = False
        self.page = 0
        self.temp_high = C.TEMP_HIGH
        self.humi_high = C.HUMI_HIGH

    @property
    def alarm(self):
        return bool(self.reasons)


class Monitor:
    def __init__(self):
        self.s = State()
        self.stop_event = threading.Event()
        self.refresh = threading.Event()
        self.db = Storage(C.DB_PATH)
        self.detector = AnomalyDetector(C.RISE_WINDOW, C.RISE_LIMIT, C.SPIKE_LIMIT, C.FAULT_COUNT)

        # ---- 硬體 ----
        self.led = LED(C.PIN_LED)
        self.buzzer = Buzzer(C.PIN_BUZZER, active_high=False)     # 低電平觸發模組
        self.button = Button(C.PIN_BUTTON, hold_time=2)           # 內建上拉，COM 接 GND
        self.button.when_held = self._on_held
        self.button.when_released = self._on_released
        self._held = False
        self._mode = None
        self.dht = adafruit_dht.DHT11(getattr(board, f"D{C.PIN_DHT}"))
        try:
            from lcd_driver import LCD
            self.lcd = LCD()
        except Exception as e:                                    # LCD 壞了系統仍要能跑
            print(f"[LCD] 無法使用: {e}", flush=True)
            self.lcd = None

        # ---- 網路 (任何一個失敗都不影響本地功能) ----
        self.mqtt = self.aws = self.line = None
        if C.MQTT_ENABLED:
            try:
                from links import MqttLink
                self.mqtt = MqttLink(C.MQTT_BROKER, C.MQTT_PORT, C.MQTT_PREFIX,
                                     f"{C.DEVICE_ID}-main", self.on_command)
            except Exception as e:
                print(f"[MQTT] 停用: {e}", flush=True)
        if C.AWS_ENABLED:
            try:
                from links import AwsLink
                self.aws = AwsLink(C.AWS_ENDPOINT, C.AWS_CERT, C.AWS_KEY, C.AWS_CA, C.DEVICE_ID)
            except Exception as e:
                print(f"[AWS] 停用: {e}", flush=True)
        if C.LINE_ENABLED and C.LINE_CHANNEL_ACCESS_TOKEN and C.LINE_USER_ID:
            from links import LineNotifier
            self.line = LineNotifier(C.LINE_CHANNEL_ACCESS_TOKEN, C.LINE_USER_ID,
                                     C.LINE_COOLDOWN, on_result=self._line_result)
        self.last_aws = 0

    # ------------------------------------------------------------------
    # 按鍵
    # ------------------------------------------------------------------
    def _on_held(self):
        self._held = True
        self.mute("button")

    def _on_released(self):
        if self._held:
            self._held = False
            return
        with self.s.lock:
            self.s.page = (self.s.page + 1) % PAGES
        self.refresh.set()

    # ------------------------------------------------------------------
    # 遠端指令 (來自 Node-RED 或 LINE bot，經 MQTT)
    # ------------------------------------------------------------------
    def on_command(self, name, data):
        now = time.time()
        value = data.get("value")
        delay = now - float(data["sent_ts"]) if "sent_ts" in data else None
        try:
            if name == "temp_high" and value is not None and 0 < float(value) < 60:
                with self.s.lock:
                    self.s.temp_high = float(value)
                detail = f"temp_high={float(value):.1f}"
            elif name == "humi_high" and value is not None and 0 < float(value) <= 100:
                with self.s.lock:
                    self.s.humi_high = float(value)
                detail = f"humi_high={float(value):.0f}"
            elif name == "mute":
                self.mute(data.get("source", "remote"))
                return
            elif name == "ping":                        # 延遲測試用
                if self.mqtt:
                    self.mqtt.publish("pong", {"id": data.get("id"), "sent_ts": data.get("sent_ts"),
                                               "pi_ts": now})
                return
            else:
                print(f"[CMD] 忽略未知或不合理的指令: {name} {data}", flush=True)
                return
        except (TypeError, ValueError):
            print(f"[CMD] 格式錯誤: {name} {data}", flush=True)
            return
        print(f"[CMD] {detail}" + (f" (延遲 {delay:.3f}s)" if delay is not None else ""), flush=True)
        self.db.add_event(now, "CMD", f"{detail} from {data.get('source', 'remote')}", delay)
        self.refresh.set()

    def mute(self, source):
        with self.s.lock:
            if not self.s.alarm or self.s.muted:
                return
            self.s.muted = True
        print(f"[ALARM] 已靜音 ({source})", flush=True)
        self.db.add_event(time.time(), "MUTE", source)
        if self.mqtt:
            self.mqtt.publish("event", {"type": "MUTE", "source": source, "ts": time.time()})
        self.refresh.set()

    def _line_result(self, ok, detail, seconds):
        self.db.add_event(time.time(), "LINE" if ok else "LINE_FAIL", detail, seconds)

    # ------------------------------------------------------------------
    # 感測 + 邊緣運算
    # ------------------------------------------------------------------
    def read_sensor(self):
        now = time.time()
        try:
            t, h = self.dht.temperature, self.dht.humidity
        except RuntimeError:                 # DHT11 時序錯誤很常見，下一輪再讀
            t = h = None
        if t is not None and h is not None and not (0 < h <= 100 and -20 < t < 80):
            print(f"[DATA] 不合理的讀值 {t}°C {h}%，丟棄", flush=True)
            self.db.add_event(now, "INVALID", f"temp={t} humi={h}")
            t = h = None                     # 濕度 0% 等明顯錯誤，當作讀取失敗
        if t is None or h is None:
            if self.detector.read_failed():
                self.db.add_event(now, "SENSOR_FAULT", f"連續 {C.FAULT_COUNT} 次讀取失敗")
            self.evaluate(now)
            return
        if not self.detector.accept(now, t):
            print(f"[DATA] 丟棄突波 {t}°C", flush=True)
            self.db.add_event(now, "SPIKE", f"temp={t}")
            return

        hi = heat_index_c(t, h)
        with self.s.lock:
            self.s.temp, self.s.humi, self.s.hi = t, h, hi
            self.s.level = heat_level(hi)
            self.s.rise = self.detector.rise()
        self.evaluate(now)

        with self.s.lock:
            reasons, muted = list(self.s.reasons), self.s.muted
            th, hh, rise, level = self.s.temp_high, self.s.humi_high, self.s.rise, self.s.level
        self.db.add_reading(now, t, h, round(hi, 1), bool(reasons), ",".join(reasons))
        print(f"{datetime.now():%H:%M:%S}  {t:.1f}°C  {h:.0f}%  體感 {hi:.1f}°C({level[1]})  "
              f"{'⚠ ' + ','.join(reasons) if reasons else ''}{' (靜音)' if muted else ''}", flush=True)

        payload = {"device_id": C.DEVICE_ID, "ts": round(now, 3), "temp": t, "humi": h,
                   "heat_index": round(hi, 1), "level": level[0], "alarm": int(bool(reasons)),
                   "reasons": reasons, "muted": muted, "temp_high": th, "humi_high": hh,
                   "rise": round(rise, 2)}
        if self.mqtt:
            self.mqtt.publish("telemetry", payload, retain=True)
        if self.aws and now - self.last_aws >= C.AWS_INTERVAL:
            if self.aws.publish(C.AWS_TOPIC, self._aws_payload(payload)):
                self.last_aws = now

    @staticmethod
    def _aws_payload(p):
        return {"device_id": p["device_id"], "timestamp": int(p["ts"] * 1000), "temp": p["temp"],
                "humi": p["humi"], "heat_index": p["heat_index"], "alarm": p["alarm"],
                "reasons": ",".join(p["reasons"])}

    def evaluate(self, now):
        """判斷警報。解除時加上遲滯 (hysteresis)，避免數值在門檻附近來回跳動造成反覆通知。"""
        with self.s.lock:
            s = self.s
            old = set(s.reasons)
            new = set()
            if s.temp is not None:
                if s.temp > s.temp_high or ("TEMP" in old and s.temp > s.temp_high - 0.5):
                    new.add("TEMP")
                if s.humi > s.humi_high or ("HUMI" in old and s.humi > s.humi_high - 2):
                    new.add("HUMI")
                if self.detector.rapid_rise():
                    new.add("RISE")
            if self.detector.sensor_fault:
                new.add("FAULT")
            s.reasons = sorted(new)
            if not new:
                s.muted = False
            snap = (s.temp, s.humi, s.hi, s.temp_high, s.humi_high, s.rise)

        added, cleared = new - old, (old and not new)
        if added:
            self.on_alarm(now, sorted(new), sorted(added), snap)
        elif cleared:
            self.on_clear(now, snap)

    def on_alarm(self, now, reasons, added, snap):
        t, h, hi, th, hh, rise = snap
        why = "、".join(REASON_TEXT[r] for r in added)
        print(f"[ALARM] 觸發: {why}", flush=True)
        self.db.add_event(now, "ALARM_ON", ",".join(reasons))
        if self.mqtt:
            self.mqtt.publish("event", {"type": "ALARM_ON", "reasons": reasons, "ts": now})
        if self.aws:
            self.aws.publish(C.AWS_TOPIC, {"device_id": C.DEVICE_ID, "timestamp": int(now * 1000),
                                           "temp": t, "humi": h, "heat_index": hi and round(hi, 1),
                                           "alarm": 1, "reasons": ",".join(reasons)})
        if self.line:
            if "FAULT" in added:
                msg = f"⚠️【{C.DEVICE_ID}】感測器故障\nDHT11 連續 {C.FAULT_COUNT} 次讀不到資料，請檢查接線。"
            else:
                msg = (f"⚠️【{C.DEVICE_ID}】{why}\n"
                       f"溫度 {t:.1f}°C（門檻 {th:.1f}）\n濕度 {h:.0f}%（門檻 {hh:.0f}）\n"
                       f"體感 {hi:.1f}°C　60 秒內溫升 {rise:.1f}°C\n"
                       f"時間 {datetime.fromtimestamp(now):%H:%M:%S}\n回覆「靜音」可關閉蜂鳴器")
            self.line.send(msg, key="alarm:" + ",".join(added))

    def on_clear(self, now, snap):
        t, h, *_ = snap
        print("[ALARM] 解除", flush=True)
        self.db.add_event(now, "ALARM_OFF", "")
        if self.mqtt:
            self.mqtt.publish("event", {"type": "ALARM_OFF", "ts": now})
        if self.line:
            temp = f"{t:.1f}°C" if t is not None else "--"
            humi = f"{h:.0f}%" if h is not None else "--"
            self.line.send(f"✅【{C.DEVICE_ID}】已恢復正常\n溫度 {temp}　濕度 {humi}", key="clear")

    # ------------------------------------------------------------------
    # 輸出：LED / 蜂鳴器 / LCD
    # ------------------------------------------------------------------
    def update_output(self):
        with self.s.lock:
            mode = "muted" if self.s.muted else ("alarm" if self.s.alarm else "off")
        if mode == self._mode:
            return
        self._mode = mode
        if mode == "alarm":
            self.led.blink(on_time=0.3, off_time=0.3)
            self.buzzer.beep(on_time=0.2, off_time=0.8)
        elif mode == "muted":
            self.led.on()
            self.buzzer.off()
        else:
            self.led.off()
            self.buzzer.off()

    def render(self):
        if not self.lcd:
            return
        with self.s.lock:
            s = self.s
            t, h, hi, level, page = s.temp, s.humi, s.hi, s.level, s.page
            reasons, muted, th, hh, rise = list(s.reasons), s.muted, s.temp_high, s.humi_high, s.rise
        mark = "!" if reasons else ""
        if page == 0:
            l1 = f"T{t:5.1f}C H{h:3.0f}% {mark}" if t is not None else "T  --   H --"
            l2 = f"Feel{hi:5.1f}C {level[0]}" if hi is not None else "Reading..."
        elif page == 1:
            l1 = f"Limit T>{th:4.1f}C"
            l2 = f"Limit H>{hh:3.0f}%"
        elif page == 2:
            l1 = ("ALARM:" + ",".join(reasons)) if reasons else "Status: OK"
            l2 = "MUTED" if muted else f"Rise{rise:4.1f}C/{C.RISE_WINDOW:.0f}s"
        else:
            m = "OK" if self.mqtt and self.mqtt.connected else "--"
            a = "OK" if self.aws and self.aws.connected else "--"
            l1 = f"MQTT:{m} AWS:{a}"
            l2 = datetime.now().strftime("%m/%d %H:%M:%S")
        try:
            self.lcd.show(l1, l2)
        except OSError as e:
            print(f"[LCD] 寫入失敗: {e}", flush=True)

    # ------------------------------------------------------------------
    def run(self):
        if self.lcd:
            self.lcd.show("Env Monitor", "Starting...")
        self.db.add_event(time.time(), "START", C.DEVICE_ID)
        if self.line:
            self.line.send(f"🟢【{C.DEVICE_ID}】監測系統啟動\n門檻：溫度 {C.TEMP_HIGH}°C、濕度 {C.HUMI_HIGH}%",
                           key="start")
        print("開始監測，Ctrl+C 結束", flush=True)
        next_read = time.time()
        while not self.stop_event.is_set():
            now = time.time()
            if now >= next_read:                       # 固定節拍，讀取間隔不會越拖越長
                next_read += C.READ_INTERVAL
                if next_read < now:
                    next_read = now + C.READ_INTERVAL
                self.read_sensor()
            self.update_output()
            self.render()
            self.refresh.wait(max(0.05, min(0.5, next_read - time.time())))
            self.refresh.clear()

    def close(self):
        self.stop_event.set()
        self.db.add_event(time.time(), "STOP", "")
        self.led.off()
        self.buzzer.off()
        try:
            self.dht.exit()
        except Exception:
            pass
        if self.lcd:
            self.lcd.show("Stopped", "")
        if self.mqtt:
            self.mqtt.close()
        if self.aws:
            self.aws.close()


def main():
    m = Monitor()
    signal.signal(signal.SIGTERM, lambda *_: m.stop_event.set())   # systemd stop
    try:
        m.run()
    except KeyboardInterrupt:
        print("\n結束程式", flush=True)
    finally:
        m.close()


if __name__ == "__main__":
    main()
