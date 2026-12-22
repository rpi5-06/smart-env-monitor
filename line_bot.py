#!/usr/bin/env python3
"""
LINE 雙向互動 (Webhook)：在 LINE 對機器人傳文字即可查詢與控制。

  狀態 / 溫度     -> 回覆最新量測 (讀 SQLite)
  今日            -> 今天的最高/最低/平均
  靜音            -> 關閉蜂鳴器 (經 MQTT 送 cmd/mute 給 main.py)
  門檻 28         -> 溫度門檻改為 28°C
  濕度門檻 75     -> 濕度門檻改為 75%
  說明            -> 指令列表

控制類指令只接受 .env 裡 LINE_USER_ID 本人，避免陌生人亂改。
執行: python line_bot.py   再用 ngrok http 5000，把 https://xxxx/callback 設為 Webhook URL
"""
import json
import os
import re
import time
from datetime import datetime

import paho.mqtt.publish as mqtt_publish
from flask import Flask, abort, request
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (ApiClient, Configuration, MessagingApi,
                                  ReplyMessageRequest, TextMessage)
from linebot.v3.webhooks import MessageEvent, TextMessageContent

import config as C
from storage import Storage

app = Flask(__name__)
handler = WebhookHandler(C.LINE_CHANNEL_SECRET)
configuration = Configuration(access_token=C.LINE_CHANNEL_ACCESS_TOKEN)
db = Storage(C.DB_PATH)

REASON_TEXT = {"TEMP": "溫度過高", "HUMI": "濕度過高", "RISE": "溫度急升", "FAULT": "感測器故障"}

HELP = ("可用指令：\n狀態　查看目前溫溼度\n今日　今日最高/最低/平均\n靜音　關閉蜂鳴器\n"
        "門檻 28　設定溫度門檻\n濕度門檻 75　設定濕度門檻")


def send_cmd(name, value=None):
    payload = {"source": "LINE", "sent_ts": time.time()}
    if value is not None:
        payload["value"] = value
    mqtt_publish.single(f"{C.MQTT_PREFIX}/cmd/{name}", json.dumps(payload),
                        qos=1, hostname=C.MQTT_BROKER, port=C.MQTT_PORT)


def status_text():
    row = db.latest()
    if not row:
        return "目前還沒有資料，請確認 main.py 是否在執行。"
    ts, t, h, hi, alarm, reason = row
    age = (datetime.now() - datetime.fromisoformat(ts)).total_seconds()
    text = (f"📍{C.DEVICE_ID}\n溫度 {t:.1f}°C\n濕度 {h:.0f}%\n體感 {hi:.1f}°C\n"
            f"狀態 {'⚠️ ' + '、'.join(REASON_TEXT.get(r, r) for r in reason.split(',')) if alarm else '✅ 正常'}\n更新於 {ts[11:]}")
    if age > 60:
        text += f"\n（注意：資料已 {age:.0f} 秒未更新）"
    return text


def today_text():
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    n, tmin, tmax, tavg, hmin, hmax, havg = db.stats_since(midnight)
    if not n:
        return "今天還沒有資料。"
    return (f"📊 今日統計（{n} 筆）\n溫度 最低 {tmin:.1f} / 最高 {tmax:.1f} / 平均 {tavg:.1f} °C\n"
            f"濕度 最低 {hmin:.0f} / 最高 {hmax:.0f} / 平均 {havg:.0f} %")


def handle_text(text, user_id):
    text = text.strip()
    if text in ("狀態", "溫度", "濕度", "status"):
        return status_text()
    if text in ("今日", "統計"):
        return today_text()
    if text in ("說明", "help", "?"):
        return HELP

    is_owner = (user_id == C.LINE_USER_ID)
    if text == "靜音":
        if not is_owner:
            return "抱歉，只有管理者可以控制裝置。"
        send_cmd("mute")
        return "🔕 已送出靜音指令"
    m = re.fullmatch(r"(濕度)?門檻\s*(\d+(\.\d+)?)", text)
    if m:
        if not is_owner:
            return "抱歉，只有管理者可以控制裝置。"
        value = float(m.group(2))
        if m.group(1):
            if not 0 < value <= 100:
                return "濕度門檻要在 1~100 之間"
            send_cmd("humi_high", value)
            return f"✅ 濕度門檻已設為 {value:.0f}%"
        if not 0 < value < 60:
            return "溫度門檻要在 1~59 之間"
        send_cmd("temp_high", value)
        return f"✅ 溫度門檻已設為 {value:.1f}°C"
    return "看不懂這個指令 🙏\n" + HELP


@app.route("/callback", methods=["POST"])
def callback():
    signature = request.headers.get("X-Line-Signature", "")
    body = request.get_data(as_text=True)
    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)
    return "OK"


@handler.add(MessageEvent, message=TextMessageContent)
def on_text(event):
    user_id = getattr(event.source, "user_id", None)
    try:
        reply = handle_text(event.message.text, user_id)
    except Exception as e:                       # MQTT 連不上等狀況，也要回覆使用者
        reply = f"處理失敗：{e.__class__.__name__}"
    with ApiClient(configuration) as api_client:
        MessagingApi(api_client).reply_message(ReplyMessageRequest(
            reply_token=event.reply_token, messages=[TextMessage(text=reply)]))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)))
