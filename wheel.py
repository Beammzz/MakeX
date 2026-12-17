import time
from mbuild.encoder_motor import encoder_motor_class
import novapi

UPPER_LEFT = "M1"   # Index 0 (Front Left)
LOWER_LEFT = "M6"   # Index 1 (Back Left)
UPPER_RIGHT = "M2"  # Index 2 (Front Right)
LOWER_RIGHT = "M4"  # Index 3 (Back Right)

REVERSE = [1, 1, 1, -1]

AUTO_SPEED = 35

MAX_SPEED = 80
MIN_POWER = 28
KP_GYRO = 1.2

# Ramp rates in power units per second. Lower = less wheel slip, slower response.
RAMP_UP = 500.0
RAMP_DOWN = 900.0
RAMP_MAX_DT = 0.02  # caps dt so a long gap between calls cannot cause a jump

TRIM_FORWARD = [1.0, 1.0, 1.0, 1.0]
TRIM_BACKWARD = [1.0, 1.0, 1.0, 1.0]

# Index order: [UPPER_LEFT, LOWER_LEFT, UPPER_RIGHT, LOWER_RIGHT]
TRIM_LEFT = [1.0, 1.0, 1.0, 1.0]
TRIM_RIGHT = [1.0, 1.0, 1.0, 1.0]


class Wheel:
    def __init__(self):
        self.motors = [
            encoder_motor_class(UPPER_LEFT, 'INDEX1'),
            encoder_motor_class(LOWER_LEFT, 'INDEX1'),
            encoder_motor_class(UPPER_RIGHT, 'INDEX1'),
            encoder_motor_class(LOWER_RIGHT, 'INDEX1')
        ]

        self.max_speed = MAX_SPEED
        self.min_power = MIN_POWER
        self.slide = [-1, 1, 1, -1]
        self.rotate = [1, 1, -1, -1]
        self.deadzone = 10

        self.cur = [0.0, 0.0, 0.0, 0.0]
        self.last_ramp_ms = time.ticks_ms()
        self.is_stopped = True
        self.target_yaw = novapi.get_yaw()
        self.last_rotate_time = 0

    def _dz(self, value):
        return 0 if abs(value) < self.deadzone else value

    def _mix(self, lx, ly, rx):
        ty = TRIM_FORWARD if ly >= 0 else TRIM_BACKWARD
        tx = TRIM_LEFT if lx >= 0 else TRIM_RIGHT
        return [
            ly * ty[i] + lx * tx[i] * self.slide[i] - rx * self.rotate[i]
            for i in range(4)
        ]

    def _targets(self, powers, target_peak):
        peak = max(abs(p) for p in powers)
        if peak == 0:
            return [0, 0, 0, 0]
        scale = target_peak / peak
        out = []
        for p in powers:
            raw_p = p * scale
            if abs(raw_p) < 5.0:
                out.append(0)
            elif raw_p > 0:
                out.append(max(self.min_power, int(raw_p)))
            else:
                out.append(-max(self.min_power, int(abs(raw_p))))
        return out

    def _slew(self, targets):
        now = time.ticks_ms()
        dt = time.ticks_diff(now, self.last_ramp_ms) / 1000.0
        self.last_ramp_ms = now
        dt = max(0.0, min(dt, RAMP_MAX_DT))

        for i in range(4):
            cur = self.cur[i]
            tgt = targets[i]

            if cur == 0 and tgt != 0:
                cur = self.min_power if tgt > 0 else -self.min_power
            else:
                speeding_up = (cur * tgt > 0) and abs(tgt) > abs(cur)
                step = (RAMP_UP if speeding_up else RAMP_DOWN) * dt
                if tgt > cur:
                    cur = min(tgt, cur + step)
                else:
                    cur = max(tgt, cur - step)
                if tgt == 0 and abs(cur) < self.min_power:
                    cur = 0

            self.cur[i] = cur
            self.motors[i].set_power(int(cur) * REVERSE[i])

        self.is_stopped = all(c == 0 for c in self.cur)

    def holomix(self, lx, ly, rx, deadzone=True, Gyrolock=False):
        if deadzone:
            lx = self._dz(lx)
            ly = self._dz(ly)
            rx = self._dz(rx)

        if lx == 0 and ly == 0 and rx == 0:
            self.target_yaw = novapi.get_yaw()
            self._slew([0, 0, 0, 0])
            return

        now = time.ticks_ms()
        if rx != 0:
            self.target_yaw = novapi.get_yaw()
            self.last_rotate_time = now
        elif Gyrolock:
            if time.ticks_diff(now, self.last_rotate_time) < 150:
                self.target_yaw = novapi.get_yaw()
            else:
                yaw_error = (novapi.get_yaw() - self.target_yaw + 180) % 360 - 180
                max_corr = max(abs(lx), abs(ly)) * 0.25
                rx = max(-max_corr, min(max_corr, yaw_error * KP_GYRO))

        powers = self._mix(lx, ly, rx)
        peak = max(abs(p) for p in powers)
        if peak == 0:
            self._slew([0, 0, 0, 0])
            return

        clamped_peak = max(float(self.deadzone), min(float(peak), 100.0))
        target_peak = self.min_power + (clamped_peak - self.deadzone) * (
            self.max_speed - self.min_power
        ) / (100.0 - self.deadzone)

        self._slew(self._targets(powers, target_peak))

    def stop(self):
        while not self.is_stopped:
            self._slew([0, 0, 0, 0])
            time.sleep(0.01)
        for m in self.motors:
            m.set_power(0)

    def hard_stop(self):
        for i in range(4):
            self.motors[i].set_power(0)
            self.cur[i] = 0.0
        self.is_stopped = True

    # --- AUTONOMOUS STAGE FUNCTIONS ---

    def _auto_step(self, vx, vy, vr, speed, gyrolock):
        target_speed = max(self.min_power, min(self.max_speed, abs(speed)))
        lx = vx * target_speed
        ly = vy * target_speed
        rx = vr * target_speed

        if rx != 0:
            self.target_yaw = novapi.get_yaw()
        elif gyrolock:
            yaw_error = (novapi.get_yaw() - self.target_yaw + 180) % 360 - 180
            max_corr = target_speed * 0.25
            rx = max(-max_corr, min(max_corr, yaw_error * KP_GYRO))

        powers = self._mix(lx, ly, rx)
        self._slew(self._targets(powers, target_speed))

    def _auto_drive(self, vx, vy, vr, duration=None, speed=AUTO_SPEED, gyrolock=True):
        if duration is None:
            self._auto_step(vx, vy, vr, speed, gyrolock)
        else:
            self.target_yaw = novapi.get_yaw()
            start_ms = time.ticks_ms()
            duration_ms = int(duration * 1000)
            while time.ticks_diff(time.ticks_ms(), start_ms) < duration_ms:
                self._auto_step(vx, vy, vr, speed, gyrolock)
                time.sleep(0.01)
            self.stop()

    # Cardinal movements (Left = +1, Right = -1 to match self.slide)
    def move_forward(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(0, 1, 0, duration, speed, gyrolock)

    def move_backward(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(0, -1, 0, duration, speed, gyrolock)

    def move_left(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(1, 0, 0, duration, speed, gyrolock)

    def move_right(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(-1, 0, 0, duration, speed, gyrolock)

    # Diagonal movements (Left = +1, Right = -1)
    def move_upper_left(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(1, 1, 0, duration, speed, gyrolock)

    def move_upper_right(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(-1, 1, 0, duration, speed, gyrolock)

    def move_lower_left(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(1, -1, 0, duration, speed, gyrolock)

    def move_lower_right(self, duration=None, speed=AUTO_SPEED, gyrolock=False):
        self._auto_drive(-1, -1, 0, duration, speed, gyrolock)

    # Rotational movements
    def turn_left(self, duration=None, speed=AUTO_SPEED):
        self._auto_drive(0, 0, 1, duration, speed, gyrolock=False)

    def turn_right(self, duration=None, speed=AUTO_SPEED):
        self._auto_drive(0, 0, -1, duration, speed, gyrolock=False)