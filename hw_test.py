#!/usr/bin/env python3
"""
期末專題 硬體測試程式 (Raspberry Pi 5)
依序測試: LCD1602(I2C) -> LED -> 蜂鳴器 -> DHT11 -> 五向按鍵

接線 (BCM 編號):
  LCD1602 I2C : VCC->3.3V  GND->GND  SDA->GPIO2  SCL->GPIO3
  DHT11       : VCC->3.3V  GND->GND  DATA->GPIO23
  LED         : GPIO21 -> 220/330 ohm -> LED長腳, LED短腳 -> GND
  蜂鳴器模組  : VCC->3.3V  GND->GND  I/O->GPIO18  (低電平觸發)
  五向按鍵    : COM->GND  MID->GPIO26

安裝 (在 venv 裡):
  pip install -r requirements.txt
執行:
  python hw_test.py
"""
import time
from gpiozero import LED, Buzzer, Button

from lcd_driver import LCD

def main():
    # 1. LCD
    print("[1/5] LCD ...")
    lcd = LCD()
    print(f"      LCD 位址 0x{lcd.addr:02X}")
    lcd.show("Hardware Test", "LCD OK!")
    print("      看不到字的話，轉一下背面藍色可調電阻(對比)")
    time.sleep(2)

    # 2. LED
    print("[2/5] LED 閃 3 下 ...")
    lcd.show("Test LED", "blink x3")
    led = LED(21)
    for _ in range(3):
        led.on(); time.sleep(0.3)
        led.off(); time.sleep(0.3)

    # 3. 蜂鳴器 (低電平觸發 -> active_high=False)
    print("[3/5] 蜂鳴器響 2 下 ...")
    lcd.show("Test Buzzer", "beep x2")
    bz = Buzzer(18, active_high=False)
    for _ in range(2):
        bz.on(); time.sleep(0.2)
        bz.off(); time.sleep(0.3)

    # 4. DHT11
    print("[4/5] DHT11 讀 3 次 ...")
    import board
    import adafruit_dht
    dht = adafruit_dht.DHT11(board.D23)
    ok = 0
    for _ in range(6):
        try:
            t, h = dht.temperature, dht.humidity
            if t is not None and h is not None:
                print(f"      溫度 {t}°C  濕度 {h}%")
                lcd.show(f"Temp: {t} C", f"Humi: {h} %")
                ok += 1
                if ok == 3:
                    break
        except RuntimeError as e:
            print("      (重試)", e.args[0])
        time.sleep(2)
    dht.exit()
    if ok == 0:
        print("      DHT11 都讀不到，檢查 DATA 是否接 GPIO23")

    # 5. 五向按鍵
    print("[5/5] 按中間鍵 (20 秒，Ctrl+C 可提早結束) ...")
    lcd.show("Press buttons", "(20 sec)")
    pins = {"MID": 26}   # 本專題只使用五向按鍵的中間鍵
    buttons = []
    for name, pin in pins.items():
        b = Button(pin)  # 內建上拉, COM 接 GND
        b.when_pressed = (lambda n=name: (print("      按下", n),
                                          lcd.show("Pressed:", n)))
        buttons.append(b)
    try:
        time.sleep(20)
    except KeyboardInterrupt:
        pass

    lcd.show("All tests done", ":)")
    print("全部測試完成")


if __name__ == "__main__":
    main()
