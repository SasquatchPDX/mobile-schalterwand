# UD1 · Arduino Uno R3 and Raspberry Pi

The [Uno sketch](../firmware/unter_druck/unter_druck.ino) uses the original A2 latch, SPI order R3 → R2 → R1 and four BL inputs. The [measured map](../simulator/static/panel-map.json) and [test record](PANEL_MAP.md) cover this particular panel. No serial command enables extra lamp channels.

## What ran on the panel

The two files in the local release are separate Uno application images. Neither contains a bootloader. They were tested temporarily and the full original flash was restored afterward.

| File | Tested behavior | SHA-256 |
|---|---|---|
| UD1-switches-tested.hex | 12 physical selectors, lamp bits zero | `4e0a89dda3456104de0c051bf746fa5d996dea9027c8b144613b0cf3c3ba2342` |
| UD1-pulses-tested.hex | One supervised 250 ms lamp pulse at a time, no scanning | `723d08d9ac1d70ae7ef8a8bcc1cf44b6c2f47763cea6a6992530e55cfa603075` |

The pulse image predates the scanner timing change. The waiting build was installed on 27 December with owner approval. The owner verified the two-lamp load on this panel. Keep the original backup, verify the USB identity and obtain owner confirmation before operating another panel. The legacy program does not implement UD1.

## Build without uploading

Use the Arduino AVR core with the Arduino CLI. The stock build only listens and reports status. It never latches outputs or scans the matrix. The second command selects scanning. The third selects supervised lamp pulses on this panel.

```sh
arduino-cli compile --fqbn arduino:avr:uno --output-dir dist/passive firmware/unter_druck
arduino-cli compile --fqbn arduino:avr:uno --build-property "compiler.cpp.extra_flags=-DUD_SCAN=1" --output-dir dist/scan firmware/unter_druck
arduino-cli compile --fqbn arduino:avr:uno --build-property "compiler.cpp.extra_flags=-DUD_CHANNELS=255" --output-dir dist/pulses firmware/unter_druck
arduino-cli compile --fqbn arduino:avr:uno --build-property "compiler.cpp.extra_flags=-DUD_SCAN=1 -DUD_CHANNELS=255 -DUD_RUN=0 -DUD_WAIT=1" --output-dir dist/wait firmware/unter_druck
arduino-cli compile --fqbn arduino:avr:uno --build-property "compiler.cpp.extra_flags=-DUD_SCAN=1 -DUD_CHANNELS=255 -DUD_RUN=0 -DUD_WAIT=1 -DUD_PAIR=1" --output-dir dist/pairs firmware/unter_druck
```

The fourth and fifth builds wait for an explicit scan request after reset. They report `UD1 STATE ???????? 0 0000` with the last four bits varying by input. Sound Board sends `UD1 SCAN` only after observing that waiting state on the exact `--lamp-serial` device with `--confirm-isolated` and `--confirm-lamp-pulses`. Only the fifth build enables `PAIR`. The Pi service requires [both startup approvals plus a matching lamp-pairs-approved file](INSTALL.md#pi-4-usb-c-and-standalone-startup) for paired operation.

UD_CHANNELS is an eight-bit allowlist in controller order. Bit 0 enables channel 1, the far right lamp. UD_SCAN drives one matrix line at a time. It holds each drive for 20 ms after 50 ms at rest. The BL inputs stay high impedance. The software accepts only a high sustained across the sample window. The full cycle is about 420 ms. Do not equate repeated USB frames with independent scans. UD_TIMING is a service-only diagnostic that replaces reporting with timing traces.

UD_RUN enables steady and slow blinking commands on allowed channels. It requires separate verification of power, driver ratings and simultaneous loads before use. The normal pulse build rejects ON and BLINK. No hardware brightness or instrument output is implemented.

## Pi console

Use Python 3 and pyserial from the project root on the Pi. Close other serial monitors first. The client matches the exact USB serial and waits for a UD1 status before transmitting anything. Opening the port can reset the Uno.

```sh
python3 -m hardware.lamps --serial USB_SERIAL
python3 -m hardware.lamps --serial USB_SERIAL --bench
```

The first command reads status. The bench console accepts FRONT 1 through FRONT 8, SWEEP for the camera-verified left-to-right sequence, PULSE 1 through PULSE 8 for raw channels, STATUS, STOP and QUIT. Ctrl+C interrupts a sweep. After an output request the console sends STOP before closing where possible. If communication fails, verify idle visually. Loss of power or a reset can leave unknown register states.

Use Watch board separately for receive-only diagnostics. Only one program should own the port. Blackout and Watch board never send lamp commands.

[Sound Board](INSTALL.md#sound-board) defaults to receive-only. After scanning starts, the host waits for idle outputs and skips disabled channels. With `--random-lamps --lamp-pairs`, the host pulses two lamps together every 1.6 seconds, combining two patterns of eight and six beats. Each lamp repeats every 2, 3, 4, 6 or 8 beats. A click takes priority when the cooldown allows, pairing the dial’s mapped lamp with a random second lamp. The host checks acknowledgement, pulse status and return to idle. Missing or unexpected replies stop the session.

The earlier pair build supports `--lamp-chase`. It accepts either a pair or two staggered steps in a cycle. Each lamp must rest until at least 1.6 seconds after its previous start. A recent turn can select the next eligible step.

The current short-pulse firmware uses the fifth build command with `-DUD_BURST=1` added to the extra flags. Pair it with `--lamp-burst`. It accepts TAP and DUO and rejects PULSE, STEP, NEXT and PAIR. Each lamp must wait 1.6 seconds between starts. The global minimum gap is 400 ms. Each slot permits 120 ms of total illumination across at most two lamps. Acknowledgements and status use the same format as PULSE and PAIR.

## Wire protocol

The optional four-lamp build adds `-DUD_QUAD=1` to the short-pulse flags. It accepts `UD1 QUAD 8 7 6 5` with four distinct channel digits and replies `UD1 OK 8 7 6 5 P`. All four lamps share one latch update and a 30 ms deadline. Global and per-channel cooldowns are unchanged. The additional peak current requires separate owner verification. The emulator measured 29.02 ms and rejected repeated channels and early commands.

115200 baud, 8N1, ASCII. Commands end in LF only. Replies use CRLF. Wait for a complete status before sending a request. Send one command at a time and wait for its acknowledgement and status. No blind retries.

| Host command | Interpretation |
|---|---|
| `UD1 SCAN` | Waiting build only. Send exactly `UD1 SCAN` followed by LF. The Uno replies `UD1 OK SCAN` and starts normal scanning. |
| `UD1 STATUS` | Read commanded lamp states, scanner flag and raw BL inputs |
| `UD1 STOP` | Clear lamps, initializing the bus if enabled. Scanning continues when configured |
| `UD1 PULSE 8` | Pulse front lamp L01 for 250 ms. Start spacing is at least 1.5 s |
| `UD1 PAIR 8 7` | Requires `UD_PAIR=1` and two distinct enabled channels. Send LF only. Front lamps L01 and L02 pulse together for 250 ms. The reply is `UD1 OK 8 7 P` then `UD1 STATE 000000PP 1 xxxx`, where each x is a BL input bit. |
| `UD1 STEP 8` | Starts a 1.6 second cycle with one 250 ms pulse. The reply is `UD1 OK 8 P` followed by status. |
| `UD1 NEXT 7` | One different channel may pulse 750–950 ms after STEP. The reply is `UD1 OK 7 P` followed by status. STOP cancels eligibility. No second pulse without a fresh command. |
| `UD1 TAP 8` | Short-pulse firmware only, channel 8 for 120 ms |
| `UD1 DUO 8 7` | Short-pulse firmware only, channels 8 and 7 for 60 ms each |
| `UD1 OFF 8` | Cancel one channel |
| `UD1 ON 8`, `UD1 BLINK 8` | Run mode only. Refresh within 2.5 s or the channel expires. Blink alternates every 800 ms |

The controller sends `UD1 OK STATUS`, `UD1 OK STOP`, or a channel and mode such as `UD1 OK 8 P`. Errors are SYNTAX, RATE, BUSY or LOCKED. A status such as `UD1 STATE 0000000P 0 0000` lists channels 1 through 8 in order, followed by scanning enabled (0 or 1) and instantaneous BL1–BL4 levels. The symbols are disabled (-), uninitialized (?), off (0), on (1), pulse (P) and blink (B). This is command state. Only the camera or a person can confirm illumination.

The scanner sends SW1 through SW12 as complete snapshots compatible with the legacy reader. Preserve the raw contact names in game profiles. The simulator translates them to clock positions using the map. A conflict remains Invalid. Two clock positions sharing a reading cannot safely be treated as different game inputs.
