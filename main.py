import time
from mbuild import (
    gamepad,
    power_expand_board,
    power_manage_module,
)
from mbuild.smartservo import smartservo_class
from auto import auto_mode
from wheel import Wheel
from conveyor import Conveyor
from shooter import Shooter
from mbuild.smartservo import default_link

print(r"""
                           .-') _    .-') _             ('-. .-.   ('-.         .-') _  
                          (  OO) )  (  OO) )           ( OO )  /  ( OO ).-.    ( OO ) ) 
  ,----.    ,--. ,--.   ,(_)----. ,(_)----.    .-----. ,--. ,--.  / . --. /,--./ ,--,'  
 '  .-./-') |  | |  |   |       | |       |   '  .--./ |  | |  |  | \-.  \ |   \ |  |\  
 |  |_( O- )|  | | .-') '--.   /  '--.   /    |  |('-. |   .|  |.-'-'  |  ||    \|  | ) 
 |  | .--, \|  |_|( OO )(_/   /   (_/   /    /_) |OO  )|       | \| |_.'  ||  .     |/  
(|  | '. (_/|  | | `-' / /   /___  /   /___  ||  |`-'| |  .-.  |  |  .-.  ||  |\    |   
 |  '--'  |('  '-'(_.-' |        ||        |(_'  '--'\ |  | |  |  |  | |  ||  | \   |   
  `------'   `-----'    `--------'`--------'   `-----' `--' `--'  `--' `--'`--'  `--' 
""")

# หุ่นยบต์
BOARD_SLEEP_TIME = 0.01
            
class Guzzchan:
    def __init__(self) -> None:
        self.wheel = Wheel()
        self.conveyor = Conveyor(self)
        self.shooter = Shooter()
        self._prev_keys = {}
        self.current_mode = False
        self.PORT_MAP = {"M1": 7, "M2": 8, "M3": 9, "M4": 10, "M5": 11, "M6": 12}

    def _pressed(self, key):
            now = gamepad.is_key_pressed(key)
            fired = now and not self._prev_keys.get(key, False)
            self._prev_keys[key] = now
            return fired
    
    def set_servo_rgb(self, port, index, r, g, b):
        default_link.send(bytearray([
            self.PORT_MAP[port], index, 0x60, 0x17,
            r & 0x7F, (r >> 7) & 0x01,
            g & 0x7F, (g >> 7) & 0x01,
            b & 0x7F, (b >> 7) & 0x01,
        ]))
    
    def control(self):
        lx = gamepad.get_joystick("Lx")
        ly = gamepad.get_joystick("Ly")
        rx = gamepad.get_joystick("Rx")

        # Wheel controller
        self.wheel.holomix(lx, ly, rx, deadzone=True, Gyrolock=False)

        # N1 ใช้ได้ทั้งสองโหมด
        if self._pressed("N1"):
            self.conveyor.toggle_ball_conveyor()
            
        if self._pressed("Up") and not self._pressed("Left") and not self._pressed("Right"):
            self.conveyor.sweep_ball()

        if self._pressed("+"):
            self.shooter.toggle_shooter()  
            
        if self._pressed("≡"):
            self.conveyor.toggle_block_hand()
            
            
        if self._pressed("R_Thumb"):
            self.current_mode = not self.current_mode
            if not self.current_mode:
                self.set_servo_rgb("M5", 2, 50, 255, 50)
            else:
                self.set_servo_rgb("M5", 2, 255, 255, 255)
            
        if self._pressed("N4") and not self.current_mode:
            self.conveyor.toggle_river_cone()
            
        if self._pressed("L_Thumb"):
            self.conveyor.toggle_river_feeder()


        if gamepad.is_key_pressed("L2") or gamepad.is_key_pressed("R2"):
            if self.conveyor.ball_conveyor_toggle:
                self.conveyor.toggle_ball_conveyor()
        if gamepad.is_key_pressed("L2"):
            self.conveyor.shooter_convey(reverse=True)
        elif gamepad.is_key_pressed("R2"):
            self.conveyor.shooter_convey()
        elif not self.conveyor.ball_conveyor_toggle:
            self.conveyor.shooter_convey_stop()
            

        if gamepad.is_key_pressed("L1"):
            self.conveyor.block_convey()
        elif gamepad.is_key_pressed("R1"):
            self.conveyor.block_convey(reverse=True)
        else:
            self.conveyor.block_convey_stop()
        
        if gamepad.is_key_pressed("N2") and not self.current_mode:
            self.conveyor.lift_cone()
        elif gamepad.is_key_pressed("N3") and not self.current_mode:
            self.conveyor.lift_cone(reverse=True)
        else:
            self.conveyor.stop_lift()
            
        if gamepad.is_key_pressed("Left"):
            self.conveyor.hand_hold()
            
        elif gamepad.is_key_pressed("Right"):
            self.conveyor.hand_hold(reverse=True)
        else:
            self.conveyor.stop_hand()
            
        if gamepad.is_key_pressed("N2") and self.current_mode:
            self.conveyor.lift_hand(reverse=True)
        elif gamepad.is_key_pressed("N3") and self.current_mode:
            self.conveyor.lift_hand()
        else:   
            self.conveyor.stop_lift_hand()

    def auto(self):
        auto_mode(self, "R") # "L" or "R"
        
        
        

robot = Guzzchan()
            
while True:
    if power_manage_module.is_auto_mode():
        robot.auto()
        while power_manage_module.is_auto_mode():
            time.sleep(BOARD_SLEEP_TIME)
            
    else:
        robot.control()
    time.sleep(BOARD_SLEEP_TIME)
        