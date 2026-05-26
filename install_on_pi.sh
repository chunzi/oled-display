#!/usr/bin/env bash
set -euo pipefail

if ! python3 -c 'import PIL' >/dev/null 2>&1; then
  sudo apt-get update --allow-releaseinfo-change
  sudo apt-get install -y python3-pil
fi

if ! grep -q '^dtparam=i2c_arm=on' /boot/config.txt; then
  echo 'dtparam=i2c_arm=on' | sudo tee -a /boot/config.txt >/dev/null
fi

sudo install -d /opt/oled-ip-display
sudo install -m 0755 oled_ip_display.py /opt/oled-ip-display/oled_ip_display.py
sudo install -m 0644 oled-ip-display.service /etc/systemd/system/oled-ip-display.service
sudo systemctl daemon-reload
sudo systemctl enable oled-ip-display.service
sudo systemctl restart oled-ip-display.service

echo "Installed. If I2C was just enabled for the first time, reboot the Pi:"
echo "  sudo reboot"
echo "Check service status with:"
echo "  systemctl status oled-ip-display.service"
