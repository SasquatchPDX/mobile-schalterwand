#!/bin/sh
# First boot of the already provisioned Trixie card, via systemd.run.
# Restore the exact previous boot command line before requesting any reboot.
set -eu
cd /boot/firmware
test "$(id -u)" = 0
test -s cmdline.before-ud-usb
grep -q 'systemd.run=/boot/firmware/unter-druck-soundboard/deploy/usb-once.sh' cmdline.txt
if grep -q 'systemd.run=' cmdline.before-ud-usb; then exit 1; fi
cp cmdline.before-ud-usb cmdline.ud-new
cmp cmdline.before-ud-usb cmdline.ud-new
mv -f cmdline.ud-new cmdline.txt
sync

# After disarming, leave a diagnosis and return to normal boot even on failure.
exec >>ud-setup.log 2>&1
echo "Starting one-time USB and Sound Board setup"
if timeout 30 systemctl start NetworkManager.service &&
   timeout 60 /usr/bin/rpi-usb-gadget on &&
   grep -qx 'dtoverlay=dwc2,dr_mode=peripheral' config.txt &&
   test -s /etc/modules-load.d/usb-gadget.conf &&
   nmcli -g NAME connection show | grep -Fxq 'USB Gadget (shared)'; then
    echo "USB networking configured"
else
    echo "Check sudo rpi-usb-gadget on from a normal Pi terminal"
fi

# Existing SSH key and server settings are retained.
if ! systemctl enable ssh.service; then echo "Check SSH service"; fi
unit=unter-druck-soundboard.service
if test -e "/etc/systemd/system/$unit" || test -L "/etc/systemd/system/$unit"; then
    echo "Existing $unit left unchanged"
elif id alien >/dev/null 2>&1 &&
     install -m 0644 "unter-druck-soundboard/deploy/$unit" "/etc/systemd/system/$unit" &&
     systemctl enable "$unit"; then
    echo "Sound Board service enabled"
else
    echo "Check Sound Board service installation"
fi
echo "Finished. Rebooting into normal Pi OS."
sync
