"""讀取 .env 設定。所有機密資訊（LINE token、AWS 憑證路徑）都放在 .env，不進 GitHub。"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _float(name, default):
    return float(os.getenv(name, default))


def _path(name, default):
    """相對路徑一律以專案資料夾為基準，從哪裡執行都找得到檔案"""
    p = Path(os.getenv(name, default))
    return str(p if p.is_absolute() else BASE_DIR / p)


# ---- 裝置 ----
DEVICE_ID = os.getenv("DEVICE_ID", "rpi5-06")

# ---- 感測與警報 ----
TEMP_HIGH = _float("TEMP_HIGH", 30.0)          # 溫度門檻 (°C)
HUMI_HIGH = _float("HUMI_HIGH", 80.0)          # 濕度門檻 (%)
READ_INTERVAL = _float("READ_INTERVAL", 3)     # DHT11 讀取間隔 (秒)，至少 2
RISE_WINDOW = _float("RISE_WINDOW", 60)        # 急升偵測時間窗 (秒)
RISE_LIMIT = _float("RISE_LIMIT", 2.0)         # 時間窗內上升超過幾度視為異常
SPIKE_LIMIT = _float("SPIKE_LIMIT", 8.0)       # 兩次讀值相差超過幾度視為雜訊丟棄
FAULT_COUNT = int(os.getenv("FAULT_COUNT", 10))  # 連續讀取失敗幾次視為感測器故障

# ---- GPIO (BCM) ----
PIN_DHT = int(os.getenv("PIN_DHT", 23))
PIN_LED = int(os.getenv("PIN_LED", 21))
PIN_BUZZER = int(os.getenv("PIN_BUZZER", 18))
PIN_BUTTON = int(os.getenv("PIN_BUTTON", 26))

# ---- SQLite ----
DB_PATH = _path("DB_PATH", "data/env_monitor.db")

# ---- MQTT (Node-RED 儀表板 / 遠端控制) ----
MQTT_ENABLED = _bool("MQTT_ENABLED", True)
MQTT_BROKER = os.getenv("MQTT_BROKER", "test.mosquitto.org")
MQTT_PORT = int(os.getenv("MQTT_PORT", 1883))
MQTT_PREFIX = os.getenv("MQTT_PREFIX", "yzu/aiot/final00")   # 改成自己的組別

# ---- AWS IoT Core ----
AWS_ENABLED = _bool("AWS_ENABLED", False)
AWS_ENDPOINT = os.getenv("AWS_ENDPOINT", "")
AWS_CERT = _path("AWS_CERT", "certs/device.pem.crt")
AWS_KEY = _path("AWS_KEY", "certs/private.pem.key")
AWS_CA = _path("AWS_CA", "certs/AmazonRootCA1.pem")
AWS_TOPIC = os.getenv("AWS_TOPIC", "yzu/aiot/final00/telemetry")
AWS_INTERVAL = _float("AWS_INTERVAL", 30)      # 上傳雲端間隔 (秒)

# ---- LINE Messaging API ----
LINE_ENABLED = _bool("LINE_ENABLED", False)
LINE_CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "")
LINE_CHANNEL_SECRET = os.getenv("LINE_CHANNEL_SECRET", "")
LINE_USER_ID = os.getenv("LINE_USER_ID", "")
LINE_COOLDOWN = _float("LINE_COOLDOWN", 300)   # 同類通知最短間隔 (秒)，避免洗版
