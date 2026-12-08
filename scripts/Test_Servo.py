# -*- coding: utf-8 -*-
"""Smart servo bench test -- pick any servo on M1..M6 / INDEX1..INDEX8 and
tilt it, home it, re-zero it, all from the PC keyboard or a gamepad:

    python scripts/Test_Servo.py COM6 [port] [index]

or pick it from `NovaPi: Run Script...`, which passes the configured COM port as
the first argument. The two optional arguments are the servo to start on, e.g.
`COM6 M5 INDEX2`.

    1..6        pick the port, M1..M6
    [ / ]       pick the index, INDEX1..INDEX8 (chained servos on one port)
    V           arm / disarm the servo (it starts DISARMED -- see below)
    Up/Down     move speed +/- SPEED_STEP, 1..50 rpm/min (hold to ramp)
    Left/Right  armed only: tilt -/+ ANGLE_STEP degrees
    H           armed only: send the servo home, to angle 0
    Z           armed only: make wherever the servo is right now the new zero
    ESC         quit (Ctrl-C works too)

    Gamepad: L1/R1 = port, L2/R2 = index, START = arm/disarm, D-pad Up/Down =
             speed, D-pad Left/Right = tilt, X = home, Y = set zero,
             BACK/Select = quit. Keyboard and gamepad work at the same time;
             neither one has to be present.

Speed here is the `speed` argument of the servo's own `move()` / `move_to()`,
1..50 rpm/min per the docs -- how fast it travels to the target, not an
open-loop power. Nothing in this script spins a servo continuously.

**The servo is read-only until you arm it.** Starting the script, and switching
to another servo, sends no angle at all: it stays exactly where it is, and the
script only reads the angle back and shows it. Nothing moves until V (or START)
is pressed, and **changing port or index disarms again**, so walking the 48
addresses looking for a servo can never move one on the way past. That matters
because the keys here are read from global key state, so an arrow key pressed in
the editor or the terminal counts as a tilt; leaving the servo disarmed unless
you are actually aiming it is what keeps stray keystrokes from walking an arm
out of range and into a stall (the red light on the servo).

The angle on screen is the one the **servo itself reports**, not a number this
script is keeping. Nothing here remembers a target: a tilt is sent as a relative
move, which the servo resolves from its own encoder, so the readout stays honest
after the arm is pushed by hand, after a stall, or after the servo is
back-driven.

Zero is the servo's own, set by Z and kept in the servo -- this script never
assumes where it is. H is the one control that goes to an absolute angle, so it
is only as safe as that zero: if 0 degrees is somewhere the arm cannot reach,
H drives it into the stop. Tilt does not have that problem.

`--` in the angle column means that address did not answer -- either nothing is
plugged in there, or the index is wrong. That is also how you find a servo: walk
the ports with 1..6 and the indexes with [ and ], disarmed, and watch for the
column to stop reading `--`.

**On exit the board goes back to running `/main.py`, and that program aims a
servo** -- `Guzzchan.__init__` calls `set_shooter_angle(ANGLE_HOME)`, an
absolute `move_to(0, 50)` on M5 INDEX1. So that servo can move once this script
has quit, and that move is main.py's, not this one's.

Two halves:

    board_code()   ordinary Python that runs ON THE BOARD. Sent once at
                   startup by board.define(); its imports, variables and
                   functions become board-side globals.
    main()         runs on the PC. Reads the keyboard and the gamepad and calls
                   the functions board_code() defined, one at a time, over the
                   radio.

Live mode **stops `/main.py`** while this runs and restarts it from the top on
exit, so this script owns the board. Commands run one at a time, in order, and a
snippet that raises returns nothing -- check the USB console if a command
silently does nothing.

Keys come from `kbd.py`: on Windows the key-state API (true held state, but a
key only counts once its press has reached this terminal, so typing in the
editor never moves anything); on Linux the terminal's key repeat, so only the
terminal running this script gets keys, and a key reads as held while it
keeps repeating (a tap counts as held for about half a second).

`live` and `pc_gamepad` live in the extension's `scripts/` folder, not next to
this file; `_bootstrap()` puts that folder on `sys.path`. Set `NOVAPI_SCRIPTS`
if the extension repo is not the sibling `../NovaPi`.
"""
import os
import sys
import time


def _bootstrap():
    """Make the extension's scripts/ folder importable (see the docstring)."""
    here = os.path.dirname(os.path.abspath(__file__))
    scripts = os.environ.get('NOVAPI_SCRIPTS')
    if not scripts:
        # ใช้โฟลเดอร์ scripts ของ extension NovaPi Companion ที่ติดตั้งไว้ (เวอร์ชันล่าสุด)
        ext = os.path.join(os.path.expanduser('~'), '.vscode', 'extensions')
        found = sorted(d for d in os.listdir(ext)
                       if d.startswith('makeblock-community.novapi-companion-')) if os.path.isdir(ext) else []
        scripts = (os.path.join(ext, found[-1], 'scripts') if found else
                   os.path.abspath(os.path.join(here, '..', '..', 'NovaPi', 'scripts')))
    if not os.path.isfile(os.path.join(scripts, 'live.py')):
        sys.exit('Could not find the NovaPi helper scripts in %s\n'
                 'Set NOVAPI_SCRIPTS to the extension\'s scripts folder.' % scripts)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)


_bootstrap()

import pc_gamepad as gamepad                    # noqa: E402  (needs sys.path first)
from live import (Live, MODE_LIVE, MODE_RUN,    # noqa: E402
                  online_debug_respond)         # board builtin; see live.py
import kbd                                  # noqa: E402
from kbd import down                         # noqa: E402

ANGLE_STEP = 5      # degrees per tilt command
SPEED = 20          # starting move speed; the smartservo docs allow 1..50
SPEED_STEP = 1      # how much Up/Down change the move speed per tick
TILT_RATE = 0.15    # seconds between tilt commands while the key is held
POLL = 0.20         # seconds between angle reads when nothing else is asking

# Every address a smart servo can have: six motor ports, eight daisy-chained
# servos each. Keep the names literal -- the stubs check them.
PORTS = ['M%d' % n for n in range(1, 7)]
INDEXES = ['INDEX%d' % n for n in range(1, 9)]
DIGITS = tuple('%d' % n for n in range(1, 7))

# Empty reading tuple: (angle, speed, current, voltage, temperature).
EMPTY_TELEMETRY = (None, None, None, None, None)


def parse_telemetry(reply, previous):
    """Pull (angle, speed, current, voltage, temperature) out of a board reply
    formatted as 'angle,speed,current,voltage,temperature' (with '-' for any
    missing field). Keeps `previous` when the reply is missing or malformed, so
    one lost frame does not blank the readout."""
    if not reply:
        return previous
    parts = reply.split(',')
    if len(parts) != 5:
        return previous
    casts = (int, float, float, float, float)
    values = []
    for raw, cast in zip(parts, casts):
        if raw == '-':
            values.append(None)
        else:
            try:
                values.append(cast(raw))
            except ValueError:
                return previous
    return tuple(values)


def parse_zero_after(reply, previous):
    """Update only the angle from a zero() 'before,after' reply."""
    if not reply:
        return previous
    parts = reply.split(',')
    if len(parts) != 2:
        return previous
    raw = parts[1]
    if raw == '-':
        after = None
    else:
        try:
            after = int(raw)
        except ValueError:
            return previous
    return (after,) + previous[1:]


# ---------------------------------------------------------------- board side --

def board_code():
    """Runs on the BOARD, not here. Everything it defines stays available.

    Write it like any other Python file -- autocomplete and error checking work
    the same. Just keep in mind it executes on a NovaPi: no threads, and only
    the modules the firmware has.
    """
    import time
    from mbuild.smartservo import smartservo_class

    # Built as they are asked for and then kept, rather than making all 48 up
    # front: most addresses have nothing on them, and the one being tested gets
    # reused every tick.
    servos = {}

    def pick(port, index):
        key = port + index
        if key not in servos:
            servos[key] = smartservo_class(port, index)
        return servos[key]

    def read_one(servo, kind):
        """Read one telemetry value from the servo, or None when it does not
        answer. An empty address must not take the command down with it:
        walking the ports to find a servo means asking mostly empty ones."""
        try:
            return servo.get_value(kind)
        except Exception:
            return None

    def fmt(val, spec, cast):
        if val is None:
            return '-'
        try:
            return spec % cast(val)
        except Exception:
            return '-'

    def read_all(servo):
        """Read angle, speed, current, voltage, temperature as CSV. Each
        missing field is '-'. If 'angle' does not answer, skip the remaining
        reads so polling an empty address stays fast."""
        ang = read_one(servo, 'angle')
        if ang is None:
            return '-,-,-,-,-'
        return ','.join((
            fmt(ang, '%d', int),
            fmt(read_one(servo, 'speed'), '%.1f', float),
            fmt(read_one(servo, 'current'), '%.2f', float),
            fmt(read_one(servo, 'voltage'), '%.2f', float),
            fmt(read_one(servo, 'temperature'), '%.1f', float),
        ))

    def report(port, index):
        """All servo telemetry: what the PC polls between commands."""
        online_debug_respond(read_all(pick(port, index)))

    def tilt(port, index, delta, speed):
        """Relative move, so the servo works the target out from its own
        position. This is what keeps the readout true after the arm has been
        moved by hand."""
        servo = pick(port, index)
        servo.move(delta, speed)
        online_debug_respond(read_all(servo))

    def aim(port, index, position, speed):
        """Absolute move, measured from whatever zero() last set."""
        servo = pick(port, index)
        servo.move_to(position, speed)
        online_debug_respond(read_all(servo))

    def zero(port, index):
        """Make the servo's current physical position the new 0 degrees.

        Replies 'before,after': the same read taken either side of set_zero(),
        with a settle in between, because the servo answers over its own bus and
        the reading does not turn over the instant set_zero() returns.

        If 'after' does not come back near 0 the servo is not re-referencing
        get_value('angle'), i.e. the reading is raw position and only move_to()
        sees the new zero. That is worth seeing rather than guessing at.
        """
        servo = pick(port, index)
        before = fmt(read_one(servo, 'angle'), '%d', int)
        servo.set_zero()
        time.sleep(0.15)
        after = fmt(read_one(servo, 'angle'), '%d', int)
        online_debug_respond('%s,%s' % (before, after))


# ------------------------------------------------------------------- PC side --

def main():
    if len(sys.argv) < 2:
        sys.exit('Usage: %s <port> [M1..M6] [INDEX1..INDEX8]   (e.g. COM6 M5 INDEX2)'
                 % os.path.basename(sys.argv[0]))

    port = 0
    index = 0
    if len(sys.argv) > 2:
        wanted = sys.argv[2].upper()
        if wanted not in PORTS:
            sys.exit('Unknown port %r -- pick one of %s'
                     % (sys.argv[2], ', '.join(PORTS)))
        port = PORTS.index(wanted)
    if len(sys.argv) > 3:
        wanted = sys.argv[3].upper()
        if wanted not in INDEXES:
            sys.exit('Unknown index %r -- pick one of %s'
                     % (sys.argv[3], ', '.join(INDEXES)))
        index = INDEXES.index(wanted)

    board = Live(sys.argv[1])
    board.mode(MODE_LIVE)                   # stops /main.py
    try:
        board.define(board_code)            # ships the function above
    except IOError as exc:
        board.mode(MODE_RUN)
        board.close()
        sys.exit(str(exc))

    print('servo test on %s (starting at %s %s)'
          % (sys.argv[1], PORTS[port], INDEXES[index]))
    print('1-6 = port M1..M6, [ ] = index INDEX1..INDEX8,')
    print('V = arm/disarm, Up/Down = move speed 1..50,')
    print('armed: Left/Right = tilt, H = home to 0, Z = set zero here')
    print('ESC or Ctrl-C = quit')
    print('gamepad: L1/R1 = port, L2/R2 = index, START = arm/disarm,')
    print('         D-pad Up/Down = speed, D-pad Left/Right = tilt,')
    print('         X = home, Y = set zero, BACK/Select = quit')
    print('no servo is commanded at startup, and changing port or index disarms:')
    print('this only reads the servo telemetry (angle, speed, current, voltage, temp) until you arm it.')
    if not kbd.available():
        print('no terminal for keys: keyboard control is off, gamepad only')
    elif not gamepad.is_connected():
        print('no controller found; the keyboard drives this (plug one in any time)')

    speed = SPEED
    telemetry = EMPTY_TELEMETRY             # (angle, speed, current, voltage, temp)
    armed = False                           # servo moves are opt-in; see below
    tilted_at = 0.0                         # rate limits held tilt keys
    polled_at = 0.0                         # rate limits idle telemetry reads
    got = 'nothing yet'                     # last reply, kept between commands
    was = None
    try:
        while True:
            if down('ESC') or gamepad.is_key_pressed('Select'):
                break

            # Edge-triggered: these change state, so only act on the press. The
            # two input sources are OR'd first, so either one works and holding
            # a key or a button down does not retrigger.
            now = {'arm': down('V') or gamepad.is_key_pressed('Start'),
                   'home': down('H') or gamepad.is_key_pressed('N3'),        # X
                   'zero': down('Z') or gamepad.is_key_pressed('N4'),        # Y
                   'index-': down('[') or gamepad.is_key_pressed('L2'),
                   'index+': down(']') or gamepad.is_key_pressed('R2'),
                   'port-': gamepad.is_key_pressed('L1'),
                   'port+': gamepad.is_key_pressed('R1')}
            now.update((d, down(d)) for d in DIGITS)
            if was is None:
                # First pass: anything held right now was already held before
                # this script started -- the keystroke that launched it, or a
                # key being used in another window. Not a press.
                was = now
            edge = dict((k, v and not was[k]) for k, v in now.items())
            was = now

            # --- which servo ----------------------------------------------
            switched = False
            for n, digit in enumerate(DIGITS):
                if edge[digit] and n != port:
                    port = n
                    switched = True
                    break
            if edge['port-'] or edge['port+']:
                port = (port + (1 if edge['port+'] else -1)) % len(PORTS)
                switched = True
            if edge['index-'] or edge['index+']:
                index = (index + (1 if edge['index+'] else -1)) % len(INDEXES)
                switched = True
            if switched:
                # Disarm, because the address just changed under the arrow keys
                # and the next tilt would go somewhere the last one did not.
                # Blank the telemetry too: the old values belong to the old
                # servo, and the poll below refills them within one tick.
                armed = False
                telemetry = EMPTY_TELEMETRY
                polled_at = 0.0

            # --- speed ------------------------------------------------------
            # Not a servo command on its own: it is the argument the next move
            # carries, so it can be set while disarmed.
            if down('UP') or gamepad.is_key_pressed('Up'):
                speed = min(50, speed + SPEED_STEP)
            elif down('DOWN') or gamepad.is_key_pressed('Down'):
                speed = max(1, speed - SPEED_STEP)

            # --- servo ------------------------------------------------------
            # Disarmed is the resting state, including at startup: no move
            # command of any kind is built, so the servo holds whatever position
            # it is already in and the angle below is purely a read.
            if edge['arm']:
                armed = not armed

            where = '%r,%r' % (PORTS[port], INDEXES[index])

            # One command at most per tick, and every one of them answers with
            # the measured angle, so the same round trip that moves the servo
            # refreshes the readout.
            tilt = 0
            if down('LEFT') or gamepad.is_key_pressed('Left'):
                tilt = -ANGLE_STEP
            elif down('RIGHT') or gamepad.is_key_pressed('Right'):
                tilt = ANGLE_STEP
            # Read the servo controls even while disarmed, so asking for one can
            # be answered with "it is disarmed" instead of with silence.
            asked = bool(tilt) or edge['home'] or edge['zero']

            cmd = None
            if armed:
                if edge['zero']:
                    cmd = 'zero(%s)' % where
                elif edge['home']:
                    cmd = 'aim(%s,0,%d)' % (where, speed)
                elif tilt and time.time() - tilted_at >= TILT_RATE:
                    tilted_at = time.time()
                    cmd = 'tilt(%s,%d,%d)' % (where, tilt, speed)
            if cmd is None and time.time() - polled_at >= POLL:
                # Nothing is moving, so nothing else is asking the servo where
                # it is. Poll it, or the angle would sit frozen on screen while
                # somebody moves the arm by hand.
                polled_at = time.time()
                cmd = 'report(%s)' % where

            # Most ticks send nothing at all -- the poll is slower than the
            # loop -- so `got` is left showing the last reply rather than
            # blinking between a number and an idle marker.
            if cmd:
                reply = board.run(cmd, timeout=2.0, retries=0)
                got = reply if reply else 'no reply'
                if cmd.startswith('zero('):
                    telemetry = parse_zero_after(reply, telemetry)
                    # A whole line, not the \r status line: set_zero happens
                    # once and its before/after is the thing you came to read.
                    print('\nset_zero %s %s -> before,after = %s'
                          % (PORTS[port], INDEXES[index],
                             reply if reply else 'no reply from the servo'))
                else:
                    telemetry = parse_telemetry(reply, telemetry)
            else:
                time.sleep(0.02)

            if armed:
                state = 'ARMED'
            elif asked:
                state = 'press V to arm'    # a control was used; say why nothing moved
            else:
                state = '(read-only)'
            angle, meas_speed, current, voltage, temp = telemetry
            line = (
                '%s %-6s  %s deg  %s rpm  %s A  %s V  %s C  | set %2d  %-15s %-5s%s' % (
                    PORTS[port], INDEXES[index],
                    '  --' if angle is None else '%4d' % angle,
                    '   --' if meas_speed is None else '%5.1f' % meas_speed,
                    '   --' if current is None else '%5.2f' % current,
                    '   --' if voltage is None else '%5.2f' % voltage,
                    '   --' if temp is None else '%5.1f' % temp,
                    speed, state,
                    'pad' if gamepad.is_connected() else 'nopad',
                    '  no reply' if got == 'no reply' else '',
                )
            )
            print('\r' + line.ljust(110)[:110], end='', flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        # Hand the board back and release the port. There is nothing to stop:
        # this script never leaves a servo running, and the one it was testing
        # is left where it is on purpose -- a blind move home on the way out
        # could drive an arm into something.
        board.mode(MODE_RUN)                # restarts /main.py
        board.close()
        print('\nstopped; board back in run mode.')


if __name__ == '__main__':
    main()
