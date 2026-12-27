"""UNTER DRUCK host. Serial is receive-only unless Sound Board pulses are explicitly enabled."""
import argparse
from contextlib import contextmanager, closing, ExitStack
import os
import sys
import time
import wave

from audio import player, route
from core.mission import Mission, NEUTRAL
from hardware.panel import PROFILE, ROLES, Profile, Stream, commission
from hardware.uno import find_uno, monitor, open_port

VERSION = "0.3.1"


@contextmanager
def keyboard():
    """Nonblocking single keys for the operator. Also runs without a TTY."""
    if not sys.stdin.isatty():
        yield lambda: ""
    elif os.name == "nt":
        import msvcrt
        yield lambda: msvcrt.getwch().lower() if msvcrt.kbhit() else ""
    else:
        import select
        import termios
        import tty
        previous = termios.tcgetattr(sys.stdin)
        try:
            tty.setcbreak(sys.stdin.fileno())
            yield lambda: os.read(sys.stdin.fileno(), 1).decode("ascii", "ignore").lower() \
                if select.select([sys.stdin], [], [], 0)[0] else ""
        finally:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, previous)


def show(game, audio, lines, mixer=None):
    for event in game.drain():
        if event in lines:
            print(f"{game.phase:12} {lines[event]}", flush=True)
        if audio:
            audio.emit(event)
        if mixer:
            mixer.events.append(event)
    if audio:
        if not audio.healthy():
            raise ConnectionError("Audio stopped. Check the speaker and restart.")
        audio.update(game.power, game.strain, game.isolated, game.trim)


def demo(reduced, fail, wav=None):
    """Accelerated, no devices or sleeping. Optionally render to an offline WAV."""
    game = Mission(reduced)
    mixer = None
    if wav:
        rate = 22050
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        mixer = player.build_mixer(rate, reduced, gain=.20)
    script = {11: ("start", True)}
    if not fail:
        script.update({38: ("reserve_bus", True), 48: ("drive_isolate", True)})
        if not reduced:
            script[56] = ("thermal_trim", 60)
    lines = player.lines(reduced)
    result = None
    verify_at = reset_at = finish_at = None
    for second in range(250):
        if second in script:
            game.action(*script[second])
        if game.phase == "VERIFY" and verify_at is None:
            verify_at = second + 8
        if second == verify_at:
            game.action("verify", True)
        if game.phase in ("WIN", "FAIL") and result is None:
            result = game.phase
            print(f"T+{second}s | {result} | strain {game.strain:.1f}, capacity {game.capacity:.1f}")
        if game.phase == "RESET" and reset_at is None:
            reset_at = second + 12
        if second == reset_at:
            game.snapshot(NEUTRAL)
            finish_at = second + 5
        show(game, None, lines, mixer)
        if wav:
            mixer.update(game.power, game.strain, game.isolated, game.trim)
            for _ in range(50):
                wav.writeframesraw((mixer.mix(rate // 50) * 32767).astype("<i2").tobytes())
        if second == finish_at and game.phase == "IDLE":
            if result != ("FAIL" if fail else "WIN"):
                raise RuntimeError("Unexpected demo outcome")
            return
        game.advance(1)
    raise RuntimeError("Demo did not reset")


def run(reduced, audio, stream=None, profile=None):
    lines = player.lines(reduced)
    if stream:
        print("Waiting for two matching reports. Hold switches still.", flush=True)
        positions = profile.map(stream.stable())
        print(f"Report period ~{stream.period:.3f}s | {positions}", flush=True)
    else:
        positions = NEUTRAL.copy()
        print("S start, R reserve, I isolate" + ("" if reduced else ", 1/2/3 trim low/band/high, V verify"))
    game = Mission(reduced=reduced, snapshot=positions)
    muted = False
    last = time.monotonic()
    if sys.stdin.isatty():
        print("M mute/unmute, Q stop, Ctrl+C exit", flush=True)
    with keyboard() as key:
        while True:
            command = key()
            if command == "q":
                return
            if command == "m" and audio:
                muted = not muted
                audio.mute(muted)
                print("Muted" if muted else "Sound on")
            frame = stream.poll() if stream else None
            current = profile.map(frame) if frame else None
            now = time.monotonic()
            game.advance(now - last)
            last = now
            if current is not None:
                if current != positions:
                    print("Panel", current, flush=True)
                    game.snapshot(current)
                    positions = current
            elif not stream and command:
                role = {"s": "start", "r": "reserve_bus", "i": "drive_isolate",
                        "v": "verify"}.get(command)
                if role and role in ROLES[:3 if reduced else 5]:
                    positions[role] = not positions[role]
                    game.action(role, positions[role])
                elif not reduced and command in "123":
                    game.action("thermal_trim", {"1": 20, "2": 60, "3": 90}[command])
            show(game, audio, lines)
            time.sleep(.005)


def sound_board(args):
    if args.mock and not sys.stdin.isatty():
        raise ValueError("Use an interactive terminal for Sound Board keyboard input.")
    from audio import stereo, soundboard
    from core.soundboard import Clicks, HourlyClock, SoundBoard
    from core.usage import Usage
    from hardware.soundboard_lamps import ClickLamps

    hours, ids = {}, []
    files = soundboard.library(hours=hours, ids=ids)
    board = SoundBoard(len(files))
    clock = HourlyClock()
    announcements = {h: soundboard.load(path) for h, path in hours.items()}
    clicks = Clicks()
    if args.device is None and args.pi_jack:
        mixer, output = stereo.pi_jack(files, .06 if args.gain is None else args.gain, args.swap)
    else:
        device, gain = route.resolve() if args.device is None else (args.device, .06)
        mixer, output = stereo.stream(files, device, args.gain if args.gain is not None else gain, args.swap)
    keys = "1234asdfzxcv"
    lamps = None
    settings = None
    if args.device is None and args.pi_jack and args.live_audio:
        settings = stereo.LiveSettings(args.live_audio, .06 if args.gain is None else args.gain, args.swap)
    usage = Usage("keyboard" if args.mock else "panel")
    with ExitStack() as stack:
        stack.enter_context(output)
        key = stack.enter_context(keyboard())
        if args.mock:
            print("Virtual dials by row: 1 2 3 4 / A S D F / Z X C V")
        else:
            device = find_uno(args.port, args.lamp_serial)
            link = stack.enter_context(open_port(device))
            if args.lamp_serial:
                lamps = ClickLamps(link, random_lamps=args.random_lamps, lamp_pairs=args.lamp_pairs,
                                   lamp_chase=args.lamp_chase, lamp_burst=args.lamp_burst,
                                   lamp_quads=args.lamp_quads)
            panel = Stream(link, lamps.receive if lamps else None)
            print(f"Waiting for SW1–SW12 reports on {device.device}.")
        print(f"Sound Board · {len(files)} dial sounds · {len(hours)} scheduled announcements · M mute, Q stop", flush=True)
        while output.active:
            if settings:
                settings.poll(mixer)
            command = key()
            if command == "q":
                return
            if command == "m":
                mixer.muted = not mixer.muted
                print("Muted" if mixer.muted else "Sound on", flush=True)
            cue = clock.due()
            if cue in announcements and not mixer.muted:
                mixer.announcements.append(announcements[cue])
                print(f"Scheduled announcement {cue:02}.mp3 at {time.strftime('%Y-%m-%d %H:%M:%S %Z')}", flush=True)
            if args.mock:
                changes = [f"R{keys.index(command)+1:02}"] if command and command in keys else []
            else:
                frame = panel.poll()
                if lamps:
                    lamps.check()
                changes = clicks.feed(frame) if frame else []
            for dial in changes:
                hit = None if mixer.muted else board.click(dial)
                if hit:
                    mixer.events.append(hit)
                if lamps:
                    lamps.click(dial)
                usage.record(dial, dict(hit, clip=ids[hit["clip"]]) if hit and ids else hit)
            if lamps and frame and clicks.stable:
                lamps.tick()
            time.sleep(.005)
        raise ConnectionError("Stereo output stopped.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    simulator = modes.add_parser("simulator", help="Interactive board, virtual by default")
    simulator.add_argument("--port", type=int, default=0, help="Local web port, automatically chosen by default")
    simulator.add_argument("--no-browser", action="store_true", help="Serve until Ctrl+C without opening a browser")
    simulator.add_argument("--allow-panel", action="store_true",
                           help="Offer commissioned Uno input in the simulator. Opening USB can reset the Uno.")
    simulator.add_argument("--confirm-isolated", action="store_true",
                           help="Confirm the secured low-voltage panel is isolated from machinery.")
    demo_args = modes.add_parser("demo", help="Fast scripted mission, no hardware")
    demo_args.add_argument("--fail", action="store_true")
    demo_args.add_argument("--wav", help="Render a new WAV file without speaker playback")
    mock = modes.add_parser("mock", help="Interactive keyboard game")
    board = modes.add_parser("soundboard", help="One panned sound per dial change")
    source = board.add_mutually_exclusive_group(required=True)
    source.add_argument("--mock", action="store_true", help="Use the keyboard instead of USB")
    source.add_argument("--confirm-isolated", action="store_true",
                        help="Listen to the isolated panel. Opening USB can reset the Uno.")
    board.add_argument("--swap", action="store_true", help="Reverse speaker channels")
    board.add_argument("--lamp-serial", help="Exact USB serial of the approved combined UD1 controller")
    board.add_argument("--random-lamps", action="store_true",
                       help="Shuffle through enabled lamps about every 1.6 seconds between clicks")
    board.add_argument("--lamp-pairs", action="store_true",
                       help="Panel verified for two simultaneous 250 ms pulses during scanning")
    board.add_argument("--lamp-chase", action="store_true",
                       help="Alternate staggered sweeps and paired accents on STEP-capable firmware")
    board.add_argument("--lamp-burst", action="store_true",
                       help="Short moving pairs on TAP/DUO firmware")
    board.add_argument("--lamp-quads", action="store_true",
                       help="Owner verified four simultaneous short pulses while scanning")
    board.add_argument("--live-audio", help="Optional Pi gain and swap JSON file")
    board.add_argument("--confirm-lamp-pulses", action="store_true",
                       help="Owner has verified and approved lamp pulses while scanning on this panel")
    live = modes.add_parser("play", help="Commissioned controller and speakers")
    modes.add_parser("check", help="Check saved audio and USB identities without playback or serial I/O")
    listen = modes.add_parser("monitor", help="Passively display recognized switch reports")
    listen.add_argument("--seconds", type=float, default=30)
    bind = modes.add_parser("commission", help="Learn labeled latching switches one at a time")
    bind.add_argument("--confirm-isolated", required=True, action="store_true")
    modes.add_parser("devices", help="List audio outputs and Uno ports")
    test = modes.add_parser("soundcheck", help="Short low-level spoken test")
    test.add_argument("--remember", action="store_true", help="Save an audibly confirmed output for boot")
    prep = modes.add_parser("prepare", help="Pre-render speech without playback")
    for mode in [demo_args, mock, bind, prep]:
        mode.add_argument("--reduced", action="store_true")
    for mode in [listen, bind, live, board]:
        mode.add_argument("--port", help="Default: auto-detect a single matching Uno")
    outputs = board.add_mutually_exclusive_group()
    outputs.add_argument("--pi-jack", action="store_true",
                         help="Use aplay on the Pi's 3.5 mm stereo jack without PortAudio")
    for mode in [mock, test, live, board]:
        target = outputs if mode is board else mode
        target.add_argument("--device", type=int, required=mode is test,
                            help="Audio output index from devices")
        default_gain = .06 if mode is test else (.12 if mode is mock else None)
        mode.add_argument("--gain", type=float, default=default_gain)
    args = parser.parse_args()
    title = "02 Sound Board" if args.mode == "soundboard" else "01 Blackout"
    print(f"UNTER DRUCK {VERSION} | KSS Kassandra | {title}")
    if args.mode == "simulator":
        from simulator.server import launch
        if args.allow_panel and not args.confirm_isolated:
            simulator.error("--allow-panel also requires --confirm-isolated")
        launch(args.port, not args.no_browser, allow_panel=args.allow_panel)
    elif args.mode == "soundboard":
        if args.lamp_quads and not args.lamp_burst:
            board.error("Four lamps require --lamp-burst and the commissioned four-channel build")
        if (args.lamp_chase or args.lamp_burst) and not args.lamp_pairs:
            board.error("Moving patterns require --lamp-pairs")
        if args.lamp_chase and args.lamp_burst:
            board.error("Select only the pattern supported by the installed firmware")
        if args.lamp_pairs and not args.random_lamps:
            board.error("--lamp-pairs requires --random-lamps and an approved paired-lamp controller")
        if args.lamp_serial is not None or args.confirm_lamp_pulses or args.random_lamps:
            if args.mock or not (args.lamp_serial and args.lamp_serial.strip() and args.confirm_lamp_pulses):
                board.error("Lamp pulses require --confirm-isolated, --lamp-serial and --confirm-lamp-pulses")
        sound_board(args)
    elif args.mode == "devices":
        from serial.tools.list_ports import comports
        from hardware.uno import USB_ID
        print("Uno ports:", [p.device for p in comports() if (p.vid, p.pid) == USB_ID])
        print(player.devices())
    elif args.mode == "prepare":
        print(f"Ready: {len(player.prepare(args.reduced))} speech clips.")
    elif args.mode == "demo":
        if args.wav:
            with open(args.wav, "xb") as file, wave.open(file, "wb") as wav:
                demo(args.reduced, args.fail, wav)
        else:
            demo(args.reduced, args.fail)
    elif args.mode == "monitor":
        monitor(args.port, args.seconds)
    elif args.mode == "commission":
        commission(args.port, args.reduced)
    elif args.mode in ("play", "check"):
        if not PROFILE.exists():
            parser.error("No verified panel profile. Run commission first.")
        profile = Profile.load()
        device = find_uno(getattr(args, "port", None), profile.serial)
        if args.mode == "check" or args.device is None:
            output, gain = route.resolve()
        else:
            output, gain = args.device, .12
        if args.mode == "check":
            print(f"Matched {device.device} and output {output} at gain {gain}.")
            return
        if args.gain is not None:
            gain = args.gain
        with closing(player.Player(output, profile.reduced, gain)) as audio:
            with open_port(device) as link:
                run(profile.reduced, audio, Stream(link), profile)
    elif args.mode == "soundcheck":
        with closing(player.Player(args.device, gain=args.gain)) as audio:
            audio.emit("audio_test")
            until = time.monotonic() + 8
            while audio.busy() and audio.healthy() and time.monotonic() < until:
                time.sleep(.03)
            if not audio.healthy() or audio.busy():
                raise RuntimeError("Speaker stream failed or timed out")
            time.sleep(.2)
        if args.remember:
            if input("Heard the test clearly through the panel speakers? Type SAVE to remember: ") == "SAVE":
                route.remember(args.device, args.gain)
                print("Saved the output name and tested gain on this host.")
    elif args.mode == "mock":
        if not sys.stdin.isatty():
            parser.error("Use an interactive terminal for mock or run demo.")
        if args.device is None:
            run(args.reduced, None)
        else:
            with closing(player.Player(args.device, args.reduced, args.gain)) as audio:
                run(args.reduced, audio)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
    except (OSError, EOFError, ValueError, RuntimeError, KeyError, TypeError, ImportError) as exc:
        sys.exit(f"Stopped: {exc}")
