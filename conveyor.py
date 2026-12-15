from mbuild import power_expand_board, power_manage_module
from mbuild.smartservo import smartservo_class
import time

SERVO = "M5"
SERVO_SPEED = 30

# Servo protection settings (tune these on the robot if needed)
SERVO_MAX_CURRENT = 500      # Trigger protection above 500 (mA)
SERVO_SAFE_CURRENT = 30      # Back off until current drops to <= 30 (20-30 range)
SERVO_OVERCURRENT_MS = 100   # Must stay over limit for 100ms to ignore startup spikes
SERVO_BACKOFF_STEP = 5       # Degrees to step back per check
SERVO_BACKOFF_MAX_DEG = 45   # Max total backoff so gravity-loaded arms don't spin forever
SERVO_BACKOFF_SPEED = 20     # Slower speed while backing off
MAX_MOVE_DEPTH = 5           # Stack-overflow guard if buttons are spammed rapidly

DC_BALL_SHOOTER = "DC3"
DC_BALL_CONVEYOR = "DC5"
DC_BALL_FEEDER = "DC1"
DC_SIXSEVEN = "DC8"

DC_BLOCK_A = "DC2"
DC_BLOCK_B = "DC6"

DC_CONE_LIFT = "DC7"
DC_HAND = "DC4"

LOWER_HAND_INDEX = "INDEX1"
LIFT_HAND_INDEX = "INDEX2"
BLOCK_HAND_INDEX = "INDEX3"

BLOCK_HAND_OPEN_DEGREE = -46


class Conveyor:
    def __init__(self, robot=None) -> None:
        # Ball convey
        self.robot = robot
        self._move_gen = 0
        self._move_depth = 0
        self.ball_shooter = DC_BALL_SHOOTER
        self.ball_conveyor = DC_BALL_CONVEYOR
        self.ball_feeder = DC_BALL_FEEDER
        self.sixseven = DC_SIXSEVEN

        # Servo
        self.lower_hand_servo = smartservo_class(SERVO, LOWER_HAND_INDEX)
        self.lift_hand_servo = smartservo_class(SERVO, LIFT_HAND_INDEX)
        self.block_hand = smartservo_class(SERVO, BLOCK_HAND_INDEX)

        # State
        self.ball_conveyor_toggle = False
        self.toggle_block = False
        self.toggle_updown = False
        self.lift_hand_manual = False
        self.sweep_cone_toggle = False
        self.sweep_block_toggle = False
        self.sweep_ball_toggle = False

        # Block convey
        self.block_a = DC_BLOCK_A
        self.block_b = DC_BLOCK_B

        self.cone_lift = DC_CONE_LIFT
        self.hand = DC_HAND

    def _backoff_servo(self, servo, back_dir, my_gen, can_control):
        curr_angle = servo.get_value("angle")
        if curr_angle is None:
            servo.set_power(0)
            return

        target_angle = curr_angle
        backed_off = 0

        while backed_off < SERVO_BACKOFF_MAX_DEG:
            if my_gen != self._move_gen:
                return

            target_angle += back_dir * SERVO_BACKOFF_STEP
            backed_off += SERVO_BACKOFF_STEP
            servo.move_to(target_angle, SERVO_BACKOFF_SPEED)

            # Give the servo ~80ms to move back and settle while keeping drive control responsive
            for _ in range(2):
                if can_control and self.robot is not None:
                    self.robot.control()
                    if my_gen != self._move_gen:
                        return
                time.sleep(0.04)

            current = servo.get_value("current")
            if current is not None and abs(current) <= SERVO_SAFE_CURRENT:
                relieved_angle = servo.get_value("angle")
                if relieved_angle is not None:
                    servo.move_to(relieved_angle, SERVO_BACKOFF_SPEED)
                return

        # Reached max backoff; hold current angle so it stops pushing into the obstacle
        relieved_angle = servo.get_value("angle")
        if relieved_angle is not None:
            servo.move_to(relieved_angle, SERVO_BACKOFF_SPEED)

    # conveyor.py
    def move_to(self, servo, position, speed=SERVO_SPEED, timeout=3):
        # New command gets a higher generation ID, canceling any older move_to
        self._move_gen += 1
        my_gen = self._move_gen

        start_angle = servo.get_value("angle")
        if start_angle is None:
            start_angle = position
        back_dir = -1 if position >= start_angle else 1

        servo.move_to(position, speed)

        # Prevent MicroPython stack overflow if buttons are spammed rapidly
        if self._move_depth >= MAX_MOVE_DEPTH:
            return False

        self._move_depth += 1
        try:
            end = time.ticks_add(time.ticks_ms(), int(timeout * 1000))
            read_sensor = True
            overcurrent_start = None
            can_control = self.robot is not None and not power_manage_module.is_auto_mode()

            while time.ticks_diff(end, time.ticks_ms()) > 0:
                if my_gen != self._move_gen:
                    return False

                if read_sensor or not can_control or self.robot is None:
                    # 1. Servo overcurrent protection
                    current = servo.get_value("current")
                    if current is not None and abs(current) > SERVO_MAX_CURRENT:
                        now = time.ticks_ms()
                        if overcurrent_start is None:
                            overcurrent_start = now
                        elif time.ticks_diff(now, overcurrent_start) >= SERVO_OVERCURRENT_MS:
                            self._backoff_servo(servo, back_dir, my_gen, can_control)
                            return False
                    else:
                        overcurrent_start = None

                    # 2. Target position check
                    angle = servo.get_value("angle")
                    if angle is not None and abs(angle - position) <= 5:
                        return True
                else:
                    self.robot.control()
                    if my_gen != self._move_gen:
                        return False

                read_sensor = not read_sensor
                time.sleep(0.02)
        finally:
            self._move_depth -= 1

        return my_gen == self._move_gen

    def toggle_ball_conveyor(self):
        if not self.ball_conveyor_toggle:
            power_expand_board.set_power(self.ball_feeder, 100)
            power_expand_board.set_power(self.ball_conveyor, 100)
            power_expand_board.set_power(self.sixseven, -100)
            self.ball_conveyor_toggle = True
        else:
            power_expand_board.set_power(self.ball_feeder, 0)
            power_expand_board.set_power(self.ball_conveyor, 0)
            power_expand_board.set_power(self.sixseven, 0)
            self.ball_conveyor_toggle = False

    def sweep_ball(self):
        if not self.sweep_ball_toggle:
            self.sweep_ball_toggle = True
            return self.move_to(self.lower_hand_servo, 111, SERVO_SPEED)
        else:
            self.sweep_ball_toggle = False
            return self.move_to(self.lower_hand_servo, 0, SERVO_SPEED)

    def shooter_convey(self, reverse=False):
        if reverse:
            power_expand_board.set_power(self.ball_shooter, -100)
            power_expand_board.set_power(self.ball_conveyor, -100)
            power_expand_board.set_power(self.sixseven, -30)
        else:
            power_expand_board.set_power(self.ball_shooter, 100)
            power_expand_board.set_power(self.ball_conveyor, 100)
            power_expand_board.set_power(self.sixseven, 100)

    def shooter_convey_stop(self):
        power_expand_board.set_power(self.ball_shooter, 0)
        power_expand_board.set_power(self.ball_conveyor, 100 if self.toggle_updown else 0)
        power_expand_board.set_power(
            self.sixseven,
            -100 if self.toggle_updown or self.sweep_cone_toggle or self.sweep_block_toggle else 0,
        )

    def block_convey(self, reverse=False):
        if reverse:
            power_expand_board.set_power(self.block_a, 100)
            power_expand_board.set_power(self.block_b, 100)
        else:
            power_expand_board.set_power(self.block_a, -100)
            power_expand_board.set_power(self.block_b, -100)

    def block_convey_stop(self):
        power_expand_board.set_power(self.block_a, 0)
        power_expand_board.set_power(self.block_b, 0)

    def lift_cone(self, reverse=False):
        if reverse:
            power_expand_board.set_power(self.cone_lift, 85)
        else:
            power_expand_board.set_power(self.cone_lift, -85)

    def stop_lift(self):
        power_expand_board.set_power(self.cone_lift, -5)

    def hand_hold(self, reverse=False):
        if reverse:
            power_expand_board.set_power(self.hand, 80)
        else:
            power_expand_board.set_power(self.hand, -80)

    def stop_hand(self):
        power_expand_board.set_power(self.hand, 0)

    def toggle_block_hand(self):
        if not self.toggle_block:
            self.toggle_block = True
            return self.move_to(self.block_hand, BLOCK_HAND_OPEN_DEGREE)
        else:
            self.toggle_block = False
            return self.move_to(self.block_hand, 0)

    def lift_hand(self, reverse=False):
        self.lift_hand_manual = True
        if reverse:
            self.lift_hand_servo.set_power(-40)
        else:
            self.lift_hand_servo.set_power(40)

    def stop_lift_hand(self):
        if self.lift_hand_manual:
            self.lift_hand_servo.set_power(0)
            self.lift_hand_manual = False

    def toggle_river_feeder(self):
        if self.sweep_cone_toggle:
            self.toggle_river_cone()
        if not self.toggle_updown:
            self.toggle_updown = True
            if not self.move_to(self.lift_hand_servo, 0):
                return
            if not self.move_to(self.lower_hand_servo, 96):
                return
            if not self.move_to(self.lift_hand_servo, 425):
                return
            self.lift_cone()
            time.sleep(0.66)
            self.stop_lift()
            power_expand_board.set_power(self.sixseven, -80)
            power_expand_board.set_power(self.ball_conveyor, 100)
            power_expand_board.set_power(self.ball_feeder, 80)
        else:
            self.toggle_updown = False
            power_expand_board.set_power(self.sixseven, 0)
            power_expand_board.set_power(self.ball_conveyor, 0)
            power_expand_board.set_power(self.ball_feeder, 0)
            if not self.move_to(self.lower_hand_servo, 0):
                return
            self.move_to(self.lift_hand_servo, 0)

    def toggle_river_cone(self):
        if self.sweep_ball_toggle:
            if not self.sweep_ball():
                return
        if self.sweep_block_toggle:
            self.toggle_basket_block()
        if not self.sweep_cone_toggle:
            self.lift_cone()
            time.sleep(0.63)
            self.stop_lift()
            self.sweep_cone_toggle = True
            self.move_to(self.lift_hand_servo, 0)
            # power_expand_board.set_power(self.sixseven, -60)
        else:
            # power_expand_board.set_power(self.sixseven, 0)
            self.sweep_cone_toggle = False

    def toggle_basket_block(self):
        if self.sweep_ball_toggle:
            if not self.sweep_ball():
                return
        if self.sweep_cone_toggle:
            self.toggle_river_cone()
        if not self.sweep_block_toggle:
            self.sweep_block_toggle = True
            self.move_to(self.lift_hand_servo, 665)
            # power_expand_board.set_power(self.sixseven, -60)
        else:
            # power_expand_board.set_power(self.sixseven, 0)
            self.sweep_block_toggle = False