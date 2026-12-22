# 智慧室內環境監測與異常警報系統 (Smart Env Monitor)

元智大學 115-1 EEB611A「智慧物聯網高階實務」期末專題

以 Raspberry Pi 5 + DHT11 監測室內溫溼度，在**樹莓派本地**完成資料過濾、體感溫度計算與異常判斷（超過門檻、溫度急升、感測器故障），即使斷網也能用 LED、蜂鳴器與 LCD 立即警示；資料同時寫入 SQLite、透過 MQTT 送到 Node-RED 儀表板、上傳 AWS IoT Core 存進 DynamoDB，並以 LINE 推播警報。使用者可從儀表板或 LINE 遠端查詢狀態、調整門檻與靜音。

![系統架構](docs/architecture.png)

## 功能

| 類別 | 功能 |
|---|---|
| 感測與致動 | DHT11 每 3 秒量測；LED 閃爍 + 蜂鳴器警報；LCD 4 頁顯示；按鍵短按換頁、長按 2 秒靜音 |
| 邊緣運算 | 突波過濾、NWS 體感溫度 (Heat Index)、門檻判斷含遲滯、60 秒內溫升 ≥2°C 急升偵測、連續讀取失敗故障偵測 |
| 網路通訊 | MQTT (paho-mqtt, MQTTv5, LWT 上下線狀態)；AWS IoT MQTT5 + X.509 憑證；LINE Messaging API |
| 雲端運算 | AWS IoT Rule → Lambda → DynamoDB |
| 資料管理 | SQLite `readings`、`events` 兩張表；`tests/analyze_log.py` 產生統計與趨勢圖 |
| 人機互動與視覺化 | LCD、Node-RED (FlowFuse Dashboard) 量表/趨勢圖/門檻滑桿/靜音鍵、LINE 雙向互動 |

### LCD 頁面（短按換頁）
| 頁 | 第 1 行 | 第 2 行 |
|---|---|---|
| 1 | `T 25.5C H 52% !` (! = 警報中) | `Feel 25.1C Normal` 體感溫度與等級 |
| 2 | `Limit T>30.0C` | `Limit H> 80%` |
| 3 | `Status: OK` 或 `ALARM:TEMP,RISE` | `Rise 0.3C/60s` 或 `MUTED` |
| 4 | `MQTT:OK AWS:OK` | 日期時間 |

### LINE 指令（line_bot.py）
`狀態`、`今日`、`靜音`、`門檻 28`、`濕度門檻 75`、`說明`。控制類指令只接受 `.env` 中 `LINE_USER_ID` 本人。

## 硬體需求

| 零件 | 數量 | 接線 (BCM) |
|---|---|---|
| Raspberry Pi 5 | 1 | |
| DHT11 溫濕度模組 | 1 | VCC→3.3V、GND→GND、DATA→**GPIO23** (實體 16) |
| LCD1602 3.3V + I2C 轉接板 (PCF8574) | 1 | VCC→**3.3V**、GND、SDA→GPIO2 (實體 3)、SCL→GPIO3 (實體 5) |
| 有源蜂鳴器模組（低電平觸發） | 1 | VCC→**3.3V**、GND、I/O→**GPIO18** (實體 12) |
| 5mm 紅色 LED + 220Ω 電阻 | 1 | **GPIO21** (實體 40) → 電阻 → LED 長腳，短腳→GND |
| 五向導航按鍵模組（只用中間鍵） | 1 | COM→GND、MID→**GPIO26** (實體 37) |
| 麵包板、公對母杜邦線 | | |

> ⚠️ 所有模組 VCC 接 **3.3V**：蜂鳴器模組是 PNP 低電平觸發，接 5V 時 GPIO 的 3.3V 高電位關不掉它；5V 版 LCD 的 I2C 上拉會把 5V 帶到 GPIO。
> ⚠️ 830 孔麵包板的電源軌在中間是斷開的，左右兩半要各自接電或跳線。

## 軟體需求

- Raspberry Pi OS (Bookworm 以上)、Python 3.11+，已啟用 I2C (`sudo raspi-config` → Interface Options → I2C)
- Node-RED + `@flowfuse/node-red-dashboard`
- AWS Academy Learner Lab（AWS IoT Core、Lambda、DynamoDB）
- LINE Official Account + Messaging API channel、ngrok（line_bot.py 用）

## 安裝

```bash
cd ~/workspace
git clone https://github.com/<你的帳號>/smart-env-monitor.git final_project
cd final_project
python -m venv venv
source venv/bin/activate
sudo apt install -y swig liblgpio-dev i2c-tools
pip install -r requirements.txt
cp .env.example .env        # 填入自己的設定
nano .env
```

### 1. 硬體測試
```bash
i2cdetect -y 1        # 要看到 27 或 3f
python hw_test.py     # 依序測 LCD、LED、蜂鳴器、DHT11、按鍵
```
> 出現 `lgpio.error: 'GPIO busy'`：用 `pgrep -af python` 找出占用 GPIO 的程式（常見是 Node-RED 的 rpi-gpio 節點），刪除該節點或 `node-red-stop`。

### 2. MQTT + Node-RED 儀表板
1. `.env` 的 `MQTT_PREFIX` 改成自己的組別（例如 `yzu/aiot/final22`）
2. Node-RED → Manage palette 安裝 `@flowfuse/node-red-dashboard`
3. Menu → Import → 選 `nodered/flow.json`，**用取代把所有 `final00` 換成自己的組別**，Deploy
4. 打開 `http://<樹莓派>:1880/dashboard`

### 3. AWS IoT Core → Lambda → DynamoDB
1. AWS IoT Core 建立 Policy（允許 `iot:Connect`、`iot:Publish`）與 Thing，下載憑證放到 `certs/`（見 `certs/README.md`）
2. DynamoDB 建立資料表 `EnvMonitorData`：Partition key `device_id` (String)、Sort key `timestamp` (Number)
3. Lambda 建立函式（Python 3.12，執行角色 `LabRole`），貼上 `lambda/lambda_function.py`，環境變數 `TABLE_NAME=EnvMonitorData`
4. IoT Core → Message routing → Rules：SQL `SELECT * FROM 'yzu/aiot/final00/telemetry'`，Action 選 Lambda
5. `.env` 設 `AWS_ENABLED=true` 並填入 `AWS_ENDPOINT`
6. 可在 IoT Core 的 MQTT test client 訂閱同一個 topic 確認有收到

### 4. LINE
1. LINE Developers 建立 Messaging API channel，把 Channel access token、Channel secret、自己的 userId 填入 `.env`，`LINE_ENABLED=true`
2. 推播通知由 `main.py` 自動送出
3. 雙向互動：
```bash
python line_bot.py          # 另開一個終端機
ngrok http 5000             # 把 https://xxxx.ngrok-free.app/callback 填到 Webhook URL
```

## 執行

```bash
python main.py
```
開機自動執行（可選）：修改 `env-monitor.service` 的路徑與使用者後
```bash
sudo cp env-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now env-monitor
journalctl -u env-monitor -f
```

## 測試

```bash
python -m unittest tests/test_analytics.py -v          # 邊緣運算邏輯單元測試（不需硬體）
python tests/test_mqtt_latency.py --count 100          # MQTT 成功率與往返延遲（main.py 執行中）
python tests/analyze_log.py --hours 24                 # 穩定性、警報、LINE 推播統計 + 趨勢圖
```

## 檔案結構

```
main.py            主程式（感測、邊緣運算、警報、LCD、MQTT、AWS、LINE）
analytics.py       體感溫度、突波過濾、急升與故障偵測
storage.py         SQLite
links.py           MQTT / AWS IoT / LINE 推播
lcd_driver.py      LCD1602 I2C 驅動
line_bot.py        LINE Webhook（查詢、遠端控制）
config.py          讀取 .env
hw_test.py         硬體測試
lambda/            AWS Lambda 程式
nodered/flow.json  Node-RED 儀表板
tests/             測試與分析程式
docs/              架構圖
```

## 安全性
- `.env`、`certs/` 已列入 `.gitignore`，**Token 與私鑰不會上傳**
- LINE 控制指令驗證 userId；Webhook 驗證 `X-Line-Signature`
- 限制：課堂使用公用 broker `test.mosquitto.org`，任何人都能訂閱或發布同名 topic；實際部署應改用自架 broker 並啟用帳密與 TLS

## 成果展示
- 展示影片：〔YouTube 連結〕
- 報告：〔連結或說明〕
