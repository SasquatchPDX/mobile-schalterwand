# UNTER DRUCK · Raspberry Pi operator guide

Run the Python game on the Raspberry Pi 4. Connect the Uno to the Pi over USB serial. The speakers use USB-A for power and a separate 3.5 mm cable for sound. Plug that cable into the Pi 4's stereo audio jack. The Pi needs no GPIO connection, cloud account, monitor or network during play. Setup uses a terminal and package downloads. No installer step flashes the Uno.

## First run

For a screenless Pi 4, use Raspberry Pi Imager to install Raspberry Pi OS Lite (64-bit) on a spare microSD. Imaging erases the selected card. Set a username, hostname, SSH access and network connection in Imager. The [headless setup guide](https://www.raspberrypi.com/documentation/computers/getting-started.html) covers first boot.

Extract the release ZIP into your home directory on Raspberry Pi OS. For the optional boot service, use the resulting path `/home/USERNAME/unter-druck`. From the extracted directory, as your normal operator user, run

```sh
sudo apt update
sudo apt install python3-venv python3-numpy python3-cffi python3-serial libportaudio2 espeak-ng
sh deploy/setup-pi.sh
. .venv/bin/activate
```

Setup creates a [Python virtual environment](https://www.raspberrypi.com/documentation/computers/os.html#use-python-on-a-raspberry-pi), renders both English voice sets, runs tests and lists devices. It opens no serial port and plays no audio. On subsequent boots just activate the environment. If USB serial access is denied, check that the operator has access to the device's group, normally `dialout`. Avoid running the game as root.

For Windows development use `py -m venv .venv`, then `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`. Put eSpeak NG on PATH for audio. Substitute `.\.venv\Scripts\python.exe` for `python` below.

## Try it without the panel

- `python app.py demo` runs an accelerated scripted rescue. Add `--fail` for containment loss or `--reduced` for three switches. No audio device is opened. Add `--wav round.wav` to render a new file.
- `python app.py mock` uses latching keys. Toggle S for START, R for RESERVE BUS, I for DRIVE ISOLATE, V for VERIFY. Use 1, 2 and 3 for LOW, BAND and HIGH. The mission only accepts a fresh VERIFY when ERIKA asks. At the end toggle the controls back off and set trim to 1.
- `python -m unittest discover -v` runs offline checks. The audio tests need NumPy and eSpeak NG for full coverage.

## Pi 4 USB-C and standalone startup

On the configured Windows PC, open **Connect WiFi Pi.cmd** for the wireless terminal. The Pi automatically joins the venue's **40C3** network with EAP-TTLS and validates the server name and certificate authority from the [venue setup guide](https://events.ccc.de/congress/2026/infos/network_dot1x_settings/). Its onboard driver rejected Enhanced Open. The PC may stay on 40C3-open. The Pi's Wi-Fi firewall limits incoming connections. SSH requires the operator key followed by a generated password over Wi-Fi. USB-C retains the key login.

The Wi-Fi shortcut uses the pinned Pi host key and the encrypted password under the signed-in operator's Windows account. Keep the local files under `%USERPROFILE%\.ssh` private. If the address changes, run `ip -4 -br addr show wlan0` via **Connect USB Pi.cmd** and update HostName in `%USERPROFILE%\.ssh\unter-druck-test.wifi.conf`. Use `sudo poweroff` and wait for shutdown before moving the Pi's only power cable to a standalone supply.

The prepared Trixie card uses a one-time systemd setup on its next boot. It restores the original boot arguments first, runs the installed Raspberry Pi USB gadget tool, enables the existing SSH service and installs the Sound Board unit. Expect one reboot. Check `/boot/firmware/ud-setup.log` afterwards. This does not install firmware on the Uno.

Use a data-capable USB-C cable and a host port that can supply the Pi. Leave Internet Connection Sharing off for the default address. On the project PC, install the signed Raspberry Pi USB Ethernet driver for gadget version 1.0.6, then open **Connect USB Pi.cmd**. It checks the existing SSH host key for the project card. See [Raspberry Pi’s USB networking guide](https://www.raspberrypi.com/news/usb-gadget-mode-in-raspberry-pi-os-ssh-over-usb/). The Pi does not need this connection during play.

After login, check `sudo rpi-usb-gadget status` and `systemctl status unter-druck-soundboard.service`. The service runs as alien and uses the Pi headphone jack via ALSA. A missing `panel-approved` file prevents it from opening the Uno. **Only after the owner confirms the panel is secured, isolated and safe to reset on boot**, enable receive-only startup with

```sh
cd /boot/firmware/unter-druck-soundboard
sudo touch panel-approved
sudo systemctl restart unter-druck-soundboard.service
```

For random lamp feedback the service needs **both** `panel-approved` and `random-lamps-approved` in that directory. The second file must contain only the exact Uno USB serial number. Both files are already installed on the project Pi. For a replacement card, only after confirming that scanning and single lamp pulses are safe together, replace USB_SERIAL below and run

```sh
printf '%s\n' 'USB_SERIAL' | sudo tee random-lamps-approved
sudo systemctl restart unter-druck-soundboard.service
```

The [waiting firmware](UNO.md#build-without-uploading) needs both files for automatic scanning. Receive-only startup cannot wake it.

The standalone service uses `--pi-jack --gain 1.00 --swap`. The operator selected 98% in PipeWire for the Pi headphone jack. The Pi signal ramps up over the first second of audio. At full gain, the stereo mixer adds 4 dB before limiting peaks to 0.60, leaving headroom for the headphone mixer’s 4 dB boost. Start lower on another speaker system.

For live changes, edit `~/.config/unter-druck/soundboard.json` as the Pi operator. The installed settings are `{"gain":1.0,"swap":true}`. Set gain above 0 and at most 1, and set swap to true or false. The service checks twice a second. Changes take effect during playback. Invalid settings leave the last valid mix in place. Removing the file restores the launch settings. No reboot or service restart is needed.

 To troubleshoot silence, turn a dial and look for the first non-silent block in the service journal. Check the speaker USB power, the volume knob and the stereo plug in the Pi headphone jack.

For **paired pulses**, keep both files and add `lamp-pairs-approved` in the same directory. It must contain the same exact Uno USB serial as `random-lamps-approved`. The owner verified two simultaneous 250 ms pulses on this panel. On a replacement, verify that load and the [pair-enabled firmware](UNO.md#build-without-uploading) first. Then run

```sh
printf '%s\n' 'USB_SERIAL' | sudo tee lamp-pairs-approved
sudo systemctl restart unter-druck-soundboard.service
```

The service waits for the Uno and audio device before opening the serial port once. Missing or stale switch reports stop the game. Use `sudo journalctl -u unter-druck-soundboard.service -n 40` for diagnostics. To stop and disable it use `sudo systemctl disable --now unter-druck-soundboard.service`. To test the stereo jack from a terminal with the service stopped use `sh run.sh --mock --pi-jack`.

To turn off USB networking, run `sudo rpi-usb-gadget off` from a local Pi terminal and reboot. If setup never reaches normal boot, power down and restore `cmdline.txt` from `cmdline.before-ud-usb` on the boot partition. The original boot settings are also backed up privately on the project PC.

## Sound Board

Each turn is logged locally in `~/.local/state/unter-druck/usage.csv` with UTC time, elapsed milliseconds since launch, input mode, dial, clip number and stereo position. The simulator logs requested clips even when browser audio is muted. Muted native turns leave clip and pan blank. At 5 MB the log rotates to `usage.previous.csv`. No player identifiers or microphone recordings are stored.

On the prepared microSD, open a Pi terminal and run

```sh
cd /boot/firmware/unter-druck-soundboard
sh run.sh verify
sh run.sh simulator
```

Select **Sound Board** in the browser. Version 0.3.1 pulses one nearby virtual lamp for 250 ms. Each pulse starts at least 1.6 seconds after the previous one. Faster changes still play audio. For native playback, use `sh run.sh devices`, then `sh run.sh --mock --device N` to test the keyboard. Use `sh run.sh --confirm-isolated --device N` only with the panel conditions below. The launcher installs no software.

**Scenario 02** is free play. The 34 dial clips play in shuffled order without repeating until the deck runs out. The same dial replaces its previous clip. Up to four different dials can play together, with the oldest fading out on the fifth.

The entire `sounds/uhrzeitATthe right timr/` folder is reserved. At the top of each local hour, Sound Board plays the matching `00.mp3` through `23.mp3` from both speakers. The Pi and simulator also play `2342.mp3` once daily at 23:42 Berlin time, including daylight saving time. The Pi lowers dial audio during announcements. Muted or missed announcements are skipped. The file `bvg.mp3` stays on disk but does not play. Usage logs keep the original clip numbers and exclude scheduled announcements.

The Pi uses Europe/Berlin time and synchronizes via network time on Wi-Fi. Check `timedatectl status` after a cold start. No battery-backed clock was detected. If network time is unavailable after a power loss, connect USB-C and run **Sync Pi Clock.cmd** on the project PC. This checks the pinned SSH host key and sets the Pi clock from Windows when network time is unsynchronized and the clocks differ by more than three seconds. No reboot is needed.

Open **Board Simulator.cmd** and click **Sound Board** beside the mission number. Click any of the twelve dials or press **1234 / ASDF / ZXCV** for the three rows, left to right. **M** mutes and clears playback. **Reset** silences all clips. The stereo marker shows the latest dial’s position. The outer knobs play from one speaker and the inner knobs blend both channels using the faceplate coordinates. R10 and R11 pan farther out than R02 and R03.

The private Pi ZIP already includes the prepared audio. Extract it alongside any existing installation. From inside the new folder, run `sha256sum -c --quiet SHA256SUMS`. Use the existing game Python environment or follow **First run** above. No FFmpeg or speech engine is needed for Sound Board playback. Confirm the speaker routing at low volume before operating the panel.

```sh
python app.py devices
python app.py soundboard --mock --device N
python app.py soundboard --confirm-isolated --device N
```

Replace N with the confirmed stereo output index. Omit `--device N` to use a soundcheck route saved in this installation. The keyboard test uses the same keys as the simulator. Test **1** on the left and **4** on the right. Add `--swap` if the cables are reversed. **M** mutes and **Q** or **Ctrl+C** stops. The explicit device starts at 0.06 gain. The maximum for `--device` is 0.20. The Pi jack supports gain up to 1.00 before limiting.

Use the last command only on the secured, isolated panel with the [measured mapping](../Control_Mapping.md). Opening the serial port can reset the Uno. By default the command is receive-only and needs a controller already reporting SW1–SW12. The legacy sketch is silent. The host exits if reports stop. The first stable readings establish the positions silently. Two matching valid reports confirm a change. The scanner can miss quick turns and cannot distinguish electrically identical detents, including 12 and 3 o’clock on the middle row.

**Optional physical pulses** require a [combined UD1 controller](UNO.md) with the intended lamp channels enabled. Only after the owner verifies and approves single lamp pulses during scanning, append `--lamp-serial USB_SERIAL --confirm-lamp-pulses` to the physical `--confirm-isolated` command. Replace USB_SERIAL with the exact Uno USB serial number. These options also let the host start a matching controller waiting for `UD1 SCAN`. Muting audio leaves lamp feedback active. **Q** or **Ctrl+C** stops the session.

Add `--random-lamps` for single pulses between turns. On the approved paired setup, use `--random-lamps --lamp-pairs` for two distinct lamps together for 250 ms every 1.6 seconds. The eight lamps receive random assignments on startup and recur every 2, 3, 4, 6 or 8 beats. When the cooldown allows, a dial click takes priority with its assigned lamp and a random second lamp. Faster clicks still trigger audio without queuing flashes.

The project Pi runs `--lamp-burst` with the short-pulse firmware. Every beat lights two lamps together for 60 ms. Crossing pairs, zigzags, inward and outward patterns alternate with random pairs. A slightly longer interval every fourth beat lets the next pattern change partners while respecting the 1.6 second per-lamp cooldown. A turn can select the next eligible lamp. The earlier `--lamp-chase` mode requires the STEP firmware.

The installed `--lamp-quads` setting uses 30 ms four-lamp flashes on beats one and four of each seven-beat pattern, with 60 ms pairs on the remaining beats. It requires the [four-lamp firmware](UNO.md#wire-protocol) and owner verification of the simultaneous load while scanning. For startup it also requires `lamp-quads-approved` containing the same serial as the existing pair approval. Without this file the service uses only pairs.

Playback copies are normalized to −16 LUFS integrated, with a −2 dBTP true peak target. The stereo mixer also limits its output after panning. Source files stay untouched.

To replace the library, put MP3 and WAV files under `sounds/` on the development PC and run `python -m audio.soundboard` with NumPy and FFmpeg available. Restart the simulator afterwards. Keep the originals and generated `audio/.cache/soundboard/` private. The index records relative source names and the prepared mono WAVs used for stereo positioning.

## Watch board

Use one Arduino Uno R3 (USB 2341:0043) connected to the computer hosting the simulator. Opening the serial port may reset the Uno. Confirm isolation and stop any other game or serial monitor first. The portable Windows executable includes pySerial. From source, run the simulator with the project environment or install `pyserial==3.5`.

For an Uno attached to the Pi, use **Watch Pi Board.cmd** on the development PC. The shortcut uses the original card's saved host key and last known address if available. On a different machine or after an address change, run the following from the source directory with a verified SSH destination.

```sh
python -m simulator.pi alien@unter-druck.local
```

The launcher uses SSH with local port forwarding. It copies only the simulator and required resources into a temporary directory on the Pi and uses the installed game environment or system Python 3.10+ with pySerial. The game installation stays unchanged. Keep the terminal open and use one browser tab. Closing the tab stops input after three seconds and the temporary server exits after two minutes without polling.

The Pi launcher checks USB enumeration and opens the board confirmation in a new tab. Keep the SSH window open. On the local simulator, select **Watch board**. Confirm to listen at 115200 baud. Each valid SW1–SW12 line updates one selector. The initial reading establishes its position. Subsequent changes highlight for 1.4 seconds. **Open** means neither contact is closed. Both possible clock positions are displayed. An open contact can give the same reading. **Invalid** indicates conflicting contacts. Unseen channels and those silent for seven seconds show a dash.

The monitor keeps listening during silence as long as the browser polls. **USB open** means the serial port opened. If the byte count stays at zero while you turn a selector, the host has received nothing from the Uno. If bytes increase but records stay at zero, check the firmware's protocol and baud rate. **Offline** indicates a connection problem. Check the message, then retry after fixing the cause. The mission still requires complete, fresh reports.

**Watch board** is silent until you click a speaker grille. Use **Browser audio** to test the computer displaying the simulator. The Pi launcher also offers **Pi 3.5 mm jack** for a short left or right tone using the Pi's ALSA Headphones device. Turn the speakers down first. Both tests use the current master setting at the start of playback. A completed command does not establish that the sound reached the speakers. Neither test requires incoming switch reports.

The default placement uses the measured panel order. Open **Panel map** from Watch board or the offline I/O monitor. **Rear** mirrors each row while preserving front IDs. **Use panel order** applies the [verified layout](PANEL_MAP.md#rear-inspection-and-display-map). Move one physical selector at a time when the panel has been cleared for testing. Reassigning a channel swaps locations. Record the mechanical stop count separately. **Seen** lists distinct valid readings for this session. **Export map** saves selector assignments and stop counts. **Import map** reloads them into this tab without changing the mission profile. **Stop watching** returns to the virtual panel.

Watch board recognizes legacy loop counters and switch records. An optional receive-only extension accepts front-position reports such as `L01: On`, `L02: Off` or `L08: Blink` terminated by LF or CRLF. Each report expires after seven seconds. A question mark means no fresh report. [UD1](UNO.md) sends channel states in a single status line. The installed legacy sketch and the optional switch reader do not send lamp records. Reporting a commanded state would not prove the lamp physically lit. No channel number is inferred from a firmware LED name.

## Supervised simulator input

To play the mission with physical switches, use the source edition, install the normal project dependencies and commission the controls first. Only use this option on a secured, isolated low-voltage panel disconnected from machinery. Stop any running game or service using the serial port. Run this command on the PC connected directly to the Uno, with the confirmed profile present.

```sh
python app.py simulator --allow-panel --confirm-isolated
```

In **I/O monitor**, choose **Physical Uno** and confirm the serial connection. Opening USB can reset the controller. The simulator waits for two matching reports from the commissioned serial number. Report numbers identify logical channels. Their positions on the replica are provisional. The real panel provides inputs only. The lamps, instrument displays and stereo sound are still rendered on the computer running the browser.

Switch back to **Virtual Uno** to release USB and restart the virtual round. A missing profile, stale data or interrupted browser polling stops live input. Use **Retry** after checking the cause. The simulator uses the same Blackout mission in both modes. Keep one browser tab open.

## Check the audio

If the built-in jack is silent, a USB Audio Class adapter with a stereo 3.5 mm output provides an independent audio device. Connect the adapter to the Pi, leave the speakers' USB power connected, and move only the speakers' audio plug to the adapter. Run `python app.py devices` again and use the adapter's output number in the soundcheck below. The game accepts a named USB output without code changes. Confirm playback before saving the route.

Turn the speaker volume down and run `python app.py devices`. Look for the Pi's analogue output, often labeled **Headphones**. The speakers themselves won't appear as a USB audio device. Replace N below with the analogue output number shown on this boot. With owner consent, run the soundcheck and listen for “Kassandra. Engineering audio check.” Confirm that it comes from the panel speakers before starting the keyboard game.

```sh
python app.py soundcheck --device N --remember
python app.py mock --device N --gain 0.06
```

Type SAVE only after hearing the correct speaker. This records the device name, audio API and tested gain in `config/audio_output.json` on this Pi. If an output is missing, renamed or ambiguous, repeat the soundcheck. Choose a specific hardware output for unattended play. Keep this file local to the Pi.

Confirm intelligibility and volume in the room. The software ceiling is 0.20 of full scale. A software setting cannot establish room volume. Gain defaults to 0.06 for the check. Play with a saved output reuses that level. Explicit `--device N` without `--gain` uses 0.12. No system volume changes are made. In a terminal, M toggles mute, Q or Ctrl+C stops. No physical stop button is mapped.

## Commission the live switches

Only proceed with an owner-confirmed isolated low-voltage panel, secure on its casters, disconnected from any machinery. Opening an Uno serial port may restart its existing firmware. The host requests DTR and RTS off, and sends no application bytes.

1. Run `python app.py monitor --seconds 30`. A single matching Uno is selected automatically. If necessary add `--port /dev/ttyACM0` or `--port COM5` to select the correct enumerated port. The monitor prints changes and occasional SW1 reports. If there are no reports, see [the hardware notes](PANEL_MAP.md). A change-only protocol cannot supply the fresh snapshots required here.
2. Select latching controls. Use `python app.py commission --confirm-isolated` for five roles, or add `--reduced` for three. Leave all switches still until prompted. Start at OFF and LOW. Type a physical label/location for each role, move one control, hold it for two reports, then return it as prompted. The trim control needs three **distinct** raw positions. Left and right share one code. Choose two-position latches for binary roles.
3. Review the observed map, type SAVE and fill in the [removable labels](crew.html). The private `config/panel_profile.json` stores the Uno serial number, physical locations and ordered positions. If commissioning on the laptop, copy that file separately to the Pi. It is intentionally excluded from Git and the generic release. Preserve the old file before remapping.
4. Run `python app.py check` to match both saved device identities without opening the serial port or playing audio. Then run `python app.py play`. Wait for two matching reports and ERIKA's ready message. Only labeled switches matter. Follow START, RESERVE BUS, DRIVE ISOLATE, THERMAL TRIM and VERIFY. In reduced mode trim and verification are automatic. Use START alone at the beginning. Keep other switches still when engaging VERIFY.
5. The briefing lasts 20 seconds. The 180-second clock then starts. Hold the controls until ERIKA announces success or containment loss. After the debrief return the switches to OFF and trim to LOW. A held START cannot start the next round.

Unplugging the controller, stale or queued reports, or an unrecognized mapped position stop play. Reconnect, inspect the controls, recheck audio device numbers and deliberately relaunch. The game requires a fresh snapshot even after a crash. It cannot stop any independent Arduino lamp routine. Run under operator supervision until the hardware acceptance checks pass.

## Optional startup on power-up

After confirming a physical round, stop the foreground game with Q. From the project directory on the Pi, use the same operator account that saved the profiles. The following commands install and enable a systemd service. Keep the system running under the operator's regular username.

```sh
sudo install -m 0644 deploy/unter-druck@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now "unter-druck@$USER.service"
sudo systemctl status "unter-druck@$USER.service"
```

The service waits up to 15 checks for the Uno and audio device to appear. Players must still switch START on. If the panel disconnects later, the service stays stopped until the operator restarts it. To inspect, stop, deliberately restart or disable startup, use the corresponding command below.

```sh
sudo journalctl -u "unter-druck@$USER.service" -n 40
sudo systemctl stop "unter-druck@$USER.service"
sudo systemctl restart "unter-druck@$USER.service"
sudo systemctl disable --now "unter-druck@$USER.service"
```
