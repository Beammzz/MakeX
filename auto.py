import time
from mbuild import power_expand_board

def auto_mode(robot, side="L"):
    con = robot.conveyor
    wheel = robot.wheel
    if side == "R":
        con.lift_cone()
        time.sleep(0.3)
        con.stop_lift()  
        con.move_to(con.lift_hand_servo, 0)
        con.move_to(con.lower_hand_servo, 0)
        
        wheel.move_backward(duration=0.6, speed=30)
        wheel.move_left(duration=1.25, speed=50)
        wheel.move_right(duration=0.25, speed=50)
        wheel.move_backward(duration=0.7, speed=35)
        power_expand_board.set_power(con.sixseven, -80)
        wheel.move_forward(duration=3, speed=40)
        # Slow down to hit the wall
        wheel.move_forward(duration=1, speed=20)
        con.move_to(con.lift_hand_servo, 12)
        wheel.move_backward(duration=1, speed=30)
        con.move_to(con.lift_hand_servo, 0)
        wheel.move_left(duration=0.7, speed=50)
        wheel.move_forward(duration=2.3, speed=20)
        con.move_to(con.lift_hand_servo, 12)
        wheel.move_backward(duration=0.8, speed=20)
        power_expand_board.set_power(con.sixseven, 0)
    else:
        con.move_to(con.lift_hand_servo, 0)
        wheel.turn_right(duration=0.2, speed=30)
        wheel.move_forward(duration=3, speed=20)
        