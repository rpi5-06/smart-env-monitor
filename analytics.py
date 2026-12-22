"""邊緣運算：體感溫度、資料品質過濾、異常偵測。全部在樹莓派本地執行，不依賴網路。"""
from collections import deque


# ---------------- 體感溫度 (NWS Heat Index) ----------------
def heat_index_c(t_c, rh):
    """美國國家氣象局 (NWS) Heat Index，輸入/輸出皆為 °C。"""
    t = t_c * 9 / 5 + 32
    hi = 0.5 * (t + 61.0 + (t - 68.0) * 1.2 + rh * 0.094)      # 簡化式
    if (hi + t) / 2 >= 80:                                     # 高溫時改用 Rothfusz 迴歸式
        hi = (-42.379 + 2.04901523 * t + 10.14333127 * rh
              - 0.22475541 * t * rh - 0.00683783 * t * t
              - 0.05481717 * rh * rh + 0.00122874 * t * t * rh
              + 0.00085282 * t * rh * rh - 0.00000199 * t * t * rh * rh)
        if rh < 13 and 80 <= t <= 112:
            hi -= ((13 - rh) / 4) * ((17 - abs(t - 95)) / 17) ** 0.5
        elif rh > 85 and 80 <= t <= 87:
            hi += ((rh - 85) / 10) * ((87 - t) / 5)
    return (hi - 32) * 5 / 9


def heat_level(hi_c):
    """NWS 危險等級 -> (英文給 LCD, 中文給 LINE)"""
    if hi_c < 27:
        return "Normal", "正常"
    if hi_c < 32:
        return "Caution", "注意"
    if hi_c < 41:
        return "ExtCaution", "高度注意"
    if hi_c < 54:
        return "Danger", "危險"
    return "ExtDanger", "極度危險"


# ---------------- 資料品質 + 異常偵測 ----------------
class AnomalyDetector:
    """
    1. 突波過濾：DHT11 偶爾回傳離譜值，與上一筆相差 > spike_limit 視為雜訊並丟棄
    2. 溫度急升：window 秒內上升 >= rise_limit °C（例如起火、電器過熱），即使還沒超過固定門檻也警報
    3. 感測器故障：連續 fault_count 次讀取失敗
    """

    def __init__(self, window=60, rise_limit=2.0, spike_limit=8.0, fault_count=10):
        self.window = window
        self.rise_limit = rise_limit
        self.spike_limit = spike_limit
        self.fault_count = fault_count
        self.history = deque()      # (ts, temp)
        self.fail_streak = 0
        self.last_temp = None
        self.spikes = 0

    def read_failed(self):
        """回傳 True 表示剛好達到故障門檻（只通知一次）"""
        self.fail_streak += 1
        return self.fail_streak == self.fault_count

    @property
    def sensor_fault(self):
        return self.fail_streak >= self.fault_count

    def accept(self, ts, temp):
        """回傳 False 表示此筆是突波，應丟棄"""
        self.fail_streak = 0
        if self.last_temp is not None and abs(temp - self.last_temp) > self.spike_limit:
            self.spikes += 1
            if self.spikes < 3:          # 連續 3 筆都一樣「離譜」，代表是真的變化，接受它
                return False
        self.spikes = 0
        self.last_temp = temp
        self.history.append((ts, temp))
        while self.history and ts - self.history[0][0] > self.window:
            self.history.popleft()
        return True

    def rise(self):
        """時間窗內的溫升 (°C)"""
        if len(self.history) < 2:
            return 0.0
        oldest = min(t for _, t in self.history)
        return self.history[-1][1] - oldest

    def rapid_rise(self):
        span = self.history[-1][0] - self.history[0][0] if len(self.history) >= 2 else 0
        return span >= self.window * 0.5 and self.rise() >= self.rise_limit
