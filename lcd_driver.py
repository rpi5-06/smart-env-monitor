"""LCD1602 (PCF8574 I2C 轉接板) 驅動，使用 smbus2。

PCF8574 腳位對應: P0=RS, P1=RW, P2=E, P3=背光, P4~P7=D4~D7 (4-bit 模式)
"""
import threading
import time

from smbus2 import SMBus


class LCD:
    BACKLIGHT = 0x08
    ENABLE = 0x04

    def __init__(self, bus=1, addr=None):
        self.bus = SMBus(bus)
        self.addr = addr or self._find_addr()
        self._lock = threading.Lock()      # 多執行緒同時寫 LCD 會亂碼
        self._last = None                  # 畫面沒變就不重寫，減少 I2C 傳輸
        for c in (0x33, 0x32, 0x28, 0x0C, 0x06, 0x01):
            self.cmd(c)
        time.sleep(0.005)

    def _find_addr(self):
        for a in (0x27, 0x3F):
            try:
                self.bus.read_byte(a)
                return a
            except OSError:
                pass
        raise RuntimeError("找不到 LCD，請用 i2cdetect -y 1 檢查接線")

    def _write(self, b):
        self.bus.write_byte(self.addr, b | self.BACKLIGHT)

    def _pulse(self, b):
        self._write(b | self.ENABLE)
        time.sleep(0.0005)
        self._write(b & ~self.ENABLE)
        time.sleep(0.0001)

    def _send(self, val, mode):
        for nibble in (val & 0xF0, (val << 4) & 0xF0):
            self._write(nibble | mode)
            self._pulse(nibble | mode)

    def cmd(self, c):
        self._send(c, 0)

    def show(self, line1="", line2=""):
        text = (str(line1).ljust(16)[:16], str(line2).ljust(16)[:16])
        with self._lock:
            if text == self._last:
                return
            for addr, line in zip((0x80, 0xC0), text):
                self.cmd(addr)
                for ch in line:
                    self._send(ord(ch) if ord(ch) < 128 else ord("?"), 1)
            self._last = text

    def clear(self):
        with self._lock:
            self.cmd(0x01)
            time.sleep(0.002)
            self._last = None
