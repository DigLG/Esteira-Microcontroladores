"""Low-level serial driver for the ArbotiX-M board (Python 3, no ROS).

Speaks the Dynamixel protocol 1.0 that the ArbotiX "ros" firmware
(arbotix_ros/arbotix_firmware) understands. Adapted from
arbotix_python/arbotix.py by Michael Ferguson (BSD license), ported to
Python 3 and trimmed to what the PhantomX arm needs.

The board must run the firmware from arbotix_ros/arbotix_firmware/src/ros.
"""

import threading
import time

import serial

# Dynamixel AX-12 register addresses
P_TORQUE_ENABLE = 24
P_LED = 25
P_GOAL_POSITION_L = 30
P_GOAL_SPEED_L = 32
P_TORQUE_LIMIT_L = 34
P_PRESENT_POSITION_L = 36
P_PRESENT_LOAD_L = 40
P_PRESENT_VOLTAGE = 42
P_PRESENT_TEMPERATURE = 43
P_MOVING = 46

# Instructions
AX_READ_DATA = 2
AX_WRITE_DATA = 3
AX_SYNC_WRITE = 131

BROADCAST_ID = 254
ARBOTIX_ID = 253     # the board itself
ANA_BASE = 18        # ArbotiX register of analog pin 0


class ArbotiXError(Exception):
    pass


class ArbotiX:
    def __init__(self, port="/dev/ttyUSB0", baud=115200, timeout=0.1, retries=3):
        self.retries = retries
        self._lock = threading.Lock()
        try:
            self._ser = serial.Serial(port, baud, timeout=timeout)
        except serial.SerialException as e:
            raise ArbotiXError(
                "could not open %s: %s\n"
                "Check the USB cable, the port name and your permission to use it "
                "(on Linux: sudo usermod -a -G dialout $USER, then log out and in)."
                % (port, e))
        self._wait_ready()

    def _wait_ready(self, timeout=6.0):
        """The ArbotiX resets when the port opens (like an Arduino): wait for it."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                self.read(ARBOTIX_ID, 3, 1)  # register 3 = ID; any answer is fine
                return
            except ArbotiXError:
                time.sleep(0.25)
        self._ser.close()
        raise ArbotiXError(
            "the ArbotiX board did not answer. Is it powered, and is it running the "
            "arbotix_ros 'ros' firmware at 115200 baud?")

    def close(self):
        self._ser.close()

    # --- packet layer -----------------------------------------------------
    def _send(self, servo_id, instruction, params):
        length = len(params) + 2
        checksum = 255 - ((servo_id + length + instruction + sum(params)) % 256)
        packet = bytes([0xFF, 0xFF, servo_id, length, instruction] + list(params) + [checksum])
        try:
            self._ser.reset_input_buffer()
            self._ser.write(packet)
        except serial.SerialException as e:
            raise ArbotiXError(e)

    def _receive(self):
        """Read one status packet. Returns the parameter list or None."""
        # find the 0xFF 0xFF header
        prev = None
        for _ in range(64):
            b = self._ser.read(1)
            if not b:
                return None
            if prev == 0xFF and b[0] == 0xFF:
                break
            prev = b[0]
        else:
            return None
        head = self._ser.read(3)  # id, length, error
        if len(head) < 3:
            return None
        servo_id, length, error = head
        rest = self._ser.read(length - 1)  # params + checksum
        if len(rest) < length - 1:
            return None
        params, checksum = list(rest[:-1]), rest[-1]
        if (servo_id + length + error + sum(params) + checksum) % 256 != 255:
            return None
        return params

    def _execute(self, servo_id, instruction, params, reply=True):
        with self._lock:
            for _ in range(self.retries):
                self._send(servo_id, instruction, params)
                if not reply:
                    return None
                values = self._receive()
                if values is not None:
                    return values
        return None

    # --- register access --------------------------------------------------
    def read(self, servo_id, start, length):
        values = self._execute(servo_id, AX_READ_DATA, [start, length])
        if values is None or len(values) < length:
            raise ArbotiXError("no answer from device %d (reading register %d)" % (servo_id, start))
        return values

    def write(self, servo_id, start, values):
        self._execute(servo_id, AX_WRITE_DATA, [start] + list(values))

    def sync_write(self, start, data):
        """data: list of [id, byte0, byte1, ...], all with the same number of bytes."""
        nbytes = len(data[0]) - 1
        params = [start, nbytes]
        for row in data:
            params += list(row)
        self._execute(BROADCAST_ID, AX_SYNC_WRITE, params, reply=False)

    def ping(self, servo_id):
        """True if the servo answers. (The firmware does not forward PING, so read its ID.)"""
        try:
            return self.read(servo_id, 3, 1)[0] == servo_id
        except ArbotiXError:
            return False

    # --- servo helpers ----------------------------------------------------
    def set_torque(self, servo_id, on):
        self.write(servo_id, P_TORQUE_ENABLE, [1 if on else 0])

    def set_position(self, servo_id, ticks):
        ticks = int(ticks)
        self.write(servo_id, P_GOAL_POSITION_L, [ticks & 0xFF, ticks >> 8])

    def set_speed(self, servo_id, speed):
        speed = int(speed)
        self.write(servo_id, P_GOAL_SPEED_L, [speed & 0xFF, speed >> 8])

    def set_positions_and_speeds(self, items):
        """items: list of (id, ticks, speed). Starts all servos at the same time."""
        data = []
        for servo_id, ticks, speed in items:
            ticks, speed = int(ticks), int(speed)
            data.append([servo_id, ticks & 0xFF, ticks >> 8, speed & 0xFF, speed >> 8])
        self.sync_write(P_GOAL_POSITION_L, data)

    def get_position(self, servo_id):
        lo, hi = self.read(servo_id, P_PRESENT_POSITION_L, 2)[:2]
        return lo + (hi << 8)

    def is_moving(self, servo_id):
        return self.read(servo_id, P_MOVING, 1)[0] != 0

    def get_voltage(self, servo_id):
        return self.read(servo_id, P_PRESENT_VOLTAGE, 1)[0] / 10.0

    def get_temperature(self, servo_id):
        return self.read(servo_id, P_PRESENT_TEMPERATURE, 1)[0]

    def get_load(self, servo_id):
        """Signed load, -1023..1023 (negative = clockwise)."""
        lo, hi = self.read(servo_id, P_PRESENT_LOAD_L, 2)[:2]
        v = lo + (hi << 8)
        return -(v & 0x3FF) if v & 0x400 else v

    # --- ArbotiX board I/O ------------------------------------------------
    def get_analog(self, pin, nbytes=1):
        """Raw analog reading of pin 0..7 (8-bit by default, like the ROS driver)."""
        vals = self.read(ARBOTIX_ID, ANA_BASE + int(pin), nbytes)
        return sum(v << (8 * i) for i, v in enumerate(vals[:nbytes]))
