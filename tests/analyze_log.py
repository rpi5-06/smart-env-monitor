#!/usr/bin/env python3
"""
從 SQLite 紀錄產生測試數據與圖表 (給報告「系統測試與驗證」用)

- 測試 2 穩定性：執行時間、應有/實際筆數、資料完整率、最大資料間隔、突波丟棄數
- 測試 3 警報：警報次數、LINE 推播成功率與耗時、遠端指令延遲
- 輸出 tests/results/trend.png (溫溼度曲線 + 警報區間)

用法: python tests/analyze_log.py              # 全部資料
      python tests/analyze_log.py --hours 24   # 最近 24 小時
"""
import argparse
import os
import sqlite3
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config as C  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--hours", type=float, default=0)
parser.add_argument("--db", default=C.DB_PATH)
args = parser.parse_args()

con = sqlite3.connect(args.db)
since = time.time() - args.hours * 3600 if args.hours else 0
rows = con.execute("SELECT ts_epoch, temp, humi, alarm FROM readings WHERE ts_epoch>=? ORDER BY ts_epoch",
                   (since,)).fetchall()
events = con.execute("SELECT ts_epoch, type, detail, value FROM events WHERE ts_epoch>=? ORDER BY ts_epoch",
                     (since,)).fetchall()
if not rows:
    sys.exit("沒有資料")

ts = [r[0] for r in rows]
duration = ts[-1] - ts[0]
expected = duration / C.READ_INTERVAL + 1
gaps = [b - a for a, b in zip(ts, ts[1:])]
starts = sum(1 for e in events if e[1] == "START")


def stat(values, unit="s", scale=1):
    if not values:
        return "無資料"
    v = sorted(x * scale for x in values)
    return (f"n={len(v)}  平均 {statistics.mean(v):.2f}{unit}  中位數 {statistics.median(v):.2f}{unit}  "
            f"最大 {v[-1]:.2f}{unit}")


print("=" * 60)
print("【穩定性】")
print(f"  期間        {duration/3600:.2f} 小時（程式啟動 {starts} 次）")
print(f"  量測筆數    實際 {len(rows)} / 應有約 {expected:.0f}  → 資料完整率 {len(rows)/expected*100:.1f}%")
print(f"  資料間隔    {stat(gaps)}")
print(f"  超過 10 秒的中斷  {sum(1 for g in gaps if g > 10)} 次")
print(f"  突波丟棄    {sum(1 for e in events if e[1] == 'SPIKE')} 次")
print(f"  感測器故障  {sum(1 for e in events if e[1] == 'SENSOR_FAULT')} 次")
print(f"  溫度 {min(r[1] for r in rows):.1f} ~ {max(r[1] for r in rows):.1f} °C，"
      f"濕度 {min(r[2] for r in rows):.0f} ~ {max(r[2] for r in rows):.0f} %")

print("【警報與通知】")
alarms = [e for e in events if e[1] == "ALARM_ON"]
print(f"  警報觸發    {len(alarms)} 次  " +
      str({k: sum(1 for e in alarms if k in e[2]) for k in ('TEMP', 'HUMI', 'RISE', 'FAULT')}))
print(f"  靜音        {sum(1 for e in events if e[1] == 'MUTE')} 次")
line_ok = [e[3] for e in events if e[1] == "LINE"]
line_fail = [e for e in events if e[1] == "LINE_FAIL"]
total = len(line_ok) + len(line_fail)
if total:
    print(f"  LINE 推播   成功 {len(line_ok)}/{total} = {len(line_ok)/total*100:.1f}%")
    print(f"  LINE API 耗時  {stat(line_ok)}")
cmd = [e[3] for e in events if e[1] == "CMD" and e[3] is not None]
print(f"  遠端指令延遲  {stat(cmd, ' ms', 1000)}")
print("=" * 60)

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from datetime import datetime

    x = [datetime.fromtimestamp(t) for t in ts]
    fig, ax1 = plt.subplots(figsize=(10, 4))
    ax1.plot(x, [r[1] for r in rows], color="#d9534f", label="Temperature (°C)")
    ax1.set_ylabel("Temperature (°C)")
    ax2 = ax1.twinx()
    ax2.plot(x, [r[2] for r in rows], color="#0275d8", label="Humidity (%)")
    ax2.set_ylabel("Humidity (%)")
    for (t0, a0), (t1, _) in zip([(r[0], r[3]) for r in rows], [(r[0], r[3]) for r in rows[1:]]):
        if a0:
            ax1.axvspan(datetime.fromtimestamp(t0), datetime.fromtimestamp(t1), color="orange", alpha=0.25, lw=0)
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d %H:%M"))
    fig.autofmt_xdate()
    lines = ax1.get_lines() + ax2.get_lines()
    ax1.legend(lines, [l.get_label() for l in lines], loc="upper left")
    ax1.set_title("Temperature / Humidity (orange = alarm)")
    out = os.path.join(os.path.dirname(__file__), "results", "trend.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    print("圖表已存到", out)
except ImportError:
    print("(沒有安裝 matplotlib，略過畫圖：pip install matplotlib)")
