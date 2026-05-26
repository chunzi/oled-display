# Raspberry Pi Zero I2C OLED IP Display

Shows the current IPv4 address on a 128x64 I2C OLED.

The display script writes directly to `/dev/i2c-1`, so it does not require
`python3-smbus`. It does require Pillow (`python3-pil`) for text rendering.

Default settings:

- I2C bus: `1`
- I2C address: `0x3c`
- Driver: `ssd1306`
- Size: `128x64`

Install on the Pi:

```bash
chmod +x install_on_pi.sh
./install_on_pi.sh
```

If your display is SH1106 instead of SSD1306, edit the service override:

```bash
sudo systemctl edit oled-ip-display.service
```

Add:

```ini
[Service]
Environment=OLED_DRIVER=sh1106
```

Then run:

```bash
sudo systemctl daemon-reload
sudo systemctl restart oled-ip-display.service
```

If the OLED address is not `0x3c`, check it with:

```bash
i2cdetect -y 1
```

Set a different address with:

```ini
[Service]
Environment=OLED_I2C_ADDR=0x3d
```
