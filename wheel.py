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
BRAKE_TIME = 0.03 
KP_GYRO = 1.2 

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
        
        self.last_powers = [0, 0, 0, 0]
        self.is_stopped = True
        self.target_yaw = novapi.get_yaw()
        self.last_rotate_time = 0

    def _dz(self, value):
        return 0 if abs(value) < self.deadzone else value

    def holomix(self, lx, ly, rx, deadzone=True, Gyrolock=False):
        if deadzone:
            lx = self._dz(lx)
            ly = self._dz(ly)
            rx = self._dz(rx)

        if lx == 0 and ly == 0 and rx == 0:
            self.target_yaw = novapi.get_yaw()
            self.stop()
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

        ty = TRIM_FORWARD if ly >= 0 else TRIM_BACKWARD
        tx = TRIM_LEFT if lx >= 0 else TRIM_RIGHT

        powers = [
            ly * ty[i] + lx * tx[i] * self.slide[i] - rx * self.rotate[i]
            for i in range(4)
        ]

        peak = max(abs(p) for p in powers)
        if peak == 0:
            self.stop()
            return

        clamped_peak = max(float(self.deadzone), min(float(peak), 100.0))
        target_peak = self.min_power + (clamped_peak - self.deadzone) * (
            self.max_speed - self.min_power
        ) / (100.0 - self.deadzone)
        scale = target_peak / peak

        for i in range(4):
            raw_p = powers[i] * scale
            if abs(raw_p) < 5.0:
                mag = 0
            elif raw_p > 0:
                mag = max(self.min_power, int(raw_p))
            else:
                mag = -max(self.min_power, int(abs(raw_p)))

            cmd_power = mag * REVERSE[i]
            self.motors[i].set_power(cmd_power)
            self.last_powers[i] = cmd_power

        self.is_stopped = False

    def stop(self):
        if not self.is_stopped:
            for i in range(4):
                self.motors[i].set_power(-self.last_powers[i])
            time.sleep(BRAKE_TIME)
            self.is_stopped = True

        for i in range(4):
            self.motors[i].set_power(0)
            self.last_powers[i] = 0

    # --- AUTONOMOUS STAGE FUNCTIONS ---

    def _auto_step(self, vx, vy, vr, speed, gyrolock):
        """Calculates and applies exact motor power for autonomous moves."""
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

        ty = TRIM_FORWARD if ly >= 0 else TRIM_BACKWARD
        tx = TRIM_LEFT if lx >= 0 else TRIM_RIGHT

        powers = [
            ly * ty[i] + lx * tx[i] * self.slide[i] - rx * self.rotate[i]
            for i in range(4)
        ]

        peak = max(abs(p) for p in powers)
        if peak == 0:
            self.stop()
            return

        scale = target_speed / peak

        for i in range(4):
            raw_p = powers[i] * scale
            if abs(raw_p) < 5.0:
                mag = 0
            elif raw_p > 0:
                mag = max(self.min_power, int(raw_p))
            else:
                mag = -max(self.min_power, int(abs(raw_p)))

            cmd_power = mag * REVERSE[i]
            self.motors[i].set_power(cmd_power)
            self.last_powers[i] = cmd_power

        self.is_stopped = False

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