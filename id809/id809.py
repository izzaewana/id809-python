import struct
import time
from typing import Optional, Tuple

import serial


# ===== ID809 constants (from DFRobot_ID809.h / .cpp you uploaded) =====
CMD_PREFIX_CODE = 0xAA55        # sent as little-endian -> bytes: 55 AA
RCM_PREFIX_CODE = 0x55AA        # received as little-endian -> bytes: AA 55
CMD_DATA_PREFIX_CODE = 0xA55A   # little-endian -> 5A A5
RCM_DATA_PREFIX_CODE = 0x5AA5   # little-endian -> A5 5A


CMD_TYPE = 0xF0
RCM_TYPE = 0xF0
DATA_TYPE = 0x0F

ERR_SUCCESS = 0x00
ERR_ID809 = 0xFF

FINGERPRINT_CAPACITY = 80

# Commands we need
CMD_TEST_CONNECTION = 0x0001
CMD_SET_PARAM = 0x0002
CMD_GET_PARAM = 0x0003
CMD_GET_IMAGE = 0x0020
CMD_FINGER_DETECT = 0x0021
CMD_STORE_CHAR = 0x0040
CMD_GET_EMPTY_ID = 0x0045
CMD_GET_ENROLL_COUNT = 0x0048

CMD_GENERATE = 0x0060
CMD_MERGE = 0x0061
CMD_SEARCH = 0x0063
CMD_DEL_CHAR = 0x0044  # delete

CMD_CTRL_LED = 0x0024

# LED modes (from DFRobot_ID809.h)
LED_BREATHING    = 0x01
LED_FAST_BLINK   = 0x02
LED_KEEP_ON      = 0x03
LED_NORMAL_CLOSE = 0x04
LED_FADE_IN      = 0x05
LED_FADE_OUT     = 0x06
LED_SLOW_BLINK   = 0x07

# LED colors (from DFRobot_ID809.h)
LED_GREEN   = 0x01
LED_RED     = 0x02
LED_YELLOW  = 0x03
LED_BLUE    = 0x04
LED_CYAN    = 0x05
LED_MAGENTA = 0x06
LED_WHITE   = 0x07

class ID809:
    """
    Minimal ID809 driver that mirrors DFRobot_ID809.cpp behavior:
    - Command packets are fixed 26 bytes: 8(header)+16(payload pad)+2(cks)
    - Prefix/fields are little-endian
    - Checksum starts at 0xFF
    """

    def __init__(self, port: str = "/dev/ttyUSB0", baud: int = 115200, timeout: float = 1.0):
        self.ser = serial.Serial(
            port=port,
            baudrate=baud,
            timeout=timeout,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
        )
        # internal like the lib
        self._number = 0   # how many samples collected for merge
        self._state = 0    # 1 means we have generated something
    

    # ---------- low-level helpers ----------

    @staticmethod
    def _cmd_cks(sid: int, did: int, cmd: int, length: int, payload: bytes) -> int:
        # matches DFRobot_ID809::getCmdCKS
        cks = 0xFF
        cks += sid & 0xFF
        cks += did & 0xFF
        cks += cmd & 0xFF
        cks += (cmd >> 8) & 0xFF
        cks += length & 0xFF
        cks += (length >> 8) & 0xFF
        if length:
            cks += sum(payload[:length])
        return cks & 0xFFFF

    @staticmethod
    def _rcm_cks(sid: int, did: int, rcm: int, length: int, ret: int, payload: bytes) -> int:
        # matches DFRobot_ID809::getRcmCKS
        cks = 0xFF
        cks += sid & 0xFF
        cks += did & 0xFF
        cks += rcm & 0xFF
        cks += (rcm >> 8) & 0xFF
        cks += length & 0xFF
        cks += (length >> 8) & 0xFF
        cks += ret & 0xFF
        cks += (ret >> 8) & 0xFF
        if length >= 2:
            cks += sum(payload[: length - 2])  # payload excludes final 2 bytes cks
        return cks & 0xFFFF

    def _pack_cmd(self, cmd: int, payload: bytes = b"") -> bytes:
        # header: PREFIX(u16) SID(u8) DID(u8) CMD(u16) LEN(u16)  => 8 bytes
        # payload area: 16 bytes padded
        sid, did = 0, 0
        length = len(payload)
        
        if length > 16:
            raise ValueError("ID809 command payload cannot exceed 16 bytes")

        payload16 = payload.ljust(16, b"\x00")[:16]
        cks = self._cmd_cks(sid, did, cmd, length, payload)
        pkt = struct.pack("<HBBHH", CMD_PREFIX_CODE, sid, did, cmd, length) + payload16 + struct.pack("<H", cks)
        # total should be 26 bytes
        return pkt

    def _read_exact(self, n: int, deadline: float) -> bytes:
        out = bytearray()
        while len(out) < n:
            if time.time() > deadline:
                raise TimeoutError("Timed out reading from sensor")
            chunk = self.ser.read(n - len(out))
            if chunk:
                out.extend(chunk)
        return bytes(out)

    def _read_prefix(self, deadline: float) -> int:
        # matches DFRobot_ID809::readPrefix state machine:
        # detect AA 55 (RCM) or A5 5A (DATA) on the wire
        state = 0
        # state 0: init
        # state 1: saw AA
        # state 2: saw A5
        while time.time() < deadline:
            b = self.ser.read(1)
            if not b:
                continue
            ch = b[0]

            if state == 0:
                if ch == 0xAA:
                    state = 1
                elif ch == 0xA5:
                    state = 2
            elif state == 1:  # saw AA
                if ch == 0x55:
                    return RCM_TYPE
                state = 1 if ch == 0xAA else (2 if ch == 0xA5 else 0)
            elif state == 2:  # saw A5
                if ch == 0x5A:
                    return DATA_TYPE
                state = 1 if ch == 0xAA else (2 if ch == 0xA5 else 0)

        raise TimeoutError("Timed out waiting for prefix")

    def _send_and_recv(self, cmd: int, payload: bytes = b"", timeout: float = 2.0) -> Tuple[int, bytes]:
        # send
        pkt = self._pack_cmd(cmd, payload)
        self.ser.write(pkt)
        self.ser.flush()

        deadline = time.time() + timeout

        # recv header
        pkt_type = self._read_prefix(deadline)

        # after prefix, the library reads:
        # SID(1), DID(1), RCM(2), LEN(2), RET(2)  => 8 bytes
        rest = self._read_exact(8, deadline)
        sid, did, rcm, length, ret = struct.unpack("<BBHHH", rest)

        # fixed response packets: usually LEN=16 and we read 16 bytes (14 data + 2 cks)
        # data packets: read LEN bytes (includes 2 bytes checksum at end)
        data_len = 16 if pkt_type == RCM_TYPE else length
        payload_with_cks = self._read_exact(data_len, deadline)

        recv_cks = struct.unpack("<H", payload_with_cks[-2:])[0]
        calc_cks = self._rcm_cks(sid, did, rcm, length, ret, payload_with_cks)

        if calc_cks != recv_cks:
            raise RuntimeError(f"Checksum mismatch (calc={calc_cks:#04x}, recv={recv_cks:#04x})")

        ret_low = ret & 0xFF
        # return ret_low and data (excluding checksum)
        return ret_low, payload_with_cks[:-2]
    
    def ctrl_led(self, mode: int, color: int, count: int = 0) -> bool:
        """
        Control the sensor LED.
        For FINGERPRINT_CAPACITY == 80, DFRobot library uses:
        data[0] = mode
        data[1] = color
        data[2] = color
        data[3] = blinkCount
        """
        payload = bytes([
            mode & 0xFF,
            color & 0xFF,
            color & 0xFF,
            count & 0xFF
        ])
        ret, _ = self._send_and_recv(CMD_CTRL_LED, payload, timeout=1.0)
        return ret == ERR_SUCCESS
    
    def set_param(self, param_type: int, value: int) -> bool:
        """
        Port of DFRobot_ID809::setParam().
        Payload is 5 bytes:
        data[0] = parameter type
        data[1] = value
        data[2:5] = 0
        """
        payload = bytes([
            param_type & 0xFF,
            value & 0xFF,
            0x00,
            0x00,
            0x00,
        ])
        ret, _ = self._send_and_recv(CMD_SET_PARAM, payload, timeout=1.5)
        return ret == ERR_SUCCESS


    def get_param(self, param_type: int) -> int:
        """
        Port of DFRobot_ID809::getParam().
        Payload is 1 byte:
        data[0] = parameter type
        On success, return first byte of response payload.
        On failure, return ERR_ID809.
        """
        payload = bytes([param_type & 0xFF])
        ret, data = self._send_and_recv(CMD_GET_PARAM, payload, timeout=1.5)
        if ret != ERR_SUCCESS:
            return ERR_ID809
        return data[0]


    def set_self_learn(self, enabled: bool = True) -> bool:
        # Arduino library uses parameter type 4 for self-learning
        return self.set_param(4, 1 if enabled else 0)


    def get_self_learn(self) -> int:
        # returns 1, 0, or ERR_ID809
        return self.get_param(4)

    # ---------- high-level commands ----------

    def is_connected(self) -> bool:
        try:
            ret, _ = self._send_and_recv(CMD_TEST_CONNECTION, b"", timeout=2.0)
            return ret == ERR_SUCCESS
        except Exception:
            return False

    def detect_finger(self) -> int:
        ret, data = self._send_and_recv(CMD_FINGER_DETECT, b"", timeout=1.0)
        if ret != ERR_SUCCESS:
            return 0
        return data[0]  # DFRobot: buf[0]

    def get_image(self) -> bool:
        ret, _ = self._send_and_recv(CMD_GET_IMAGE, b"", timeout=2.0)
        return ret == ERR_SUCCESS

    def generate(self, ram_buffer_id: int) -> bool:
        # DFRobot sends 2 bytes: [RamBufferID, 0]
        ret, _ = self._send_and_recv(CMD_GENERATE, bytes([ram_buffer_id & 0xFF, 0x00]), timeout=2.0)
        return ret == ERR_SUCCESS

    def merge(self, number: int) -> bool:
        # DFRobot sends 3 bytes, with data[2]=_number
        payload = bytes([0x00, 0x00, number & 0xFF])
        ret, _ = self._send_and_recv(CMD_MERGE, payload, timeout=2.0)
        return ret == ERR_SUCCESS

    def store_fingerprint(self, slot_id: int, number_samples: int) -> bool:
        # same logic as storeFingerprint(): merge() then CMD_STORE_CHAR with 4 bytes where data[0]=ID
        if not self.merge(number_samples):
            return False
        payload = bytes([slot_id & 0xFF, 0x00, 0x00, 0x00])
        ret, _ = self._send_and_recv(CMD_STORE_CHAR, payload, timeout=2.0)
        return ret == ERR_SUCCESS

    def get_empty_id(self) -> int:
        # DFRobot: data[0]=1, data[2]=FINGERPRINT_CAPACITY, 4 bytes total
        payload = bytes([0x01, 0x00, FINGERPRINT_CAPACITY & 0xFF, 0x00])
        ret, data = self._send_and_recv(CMD_GET_EMPTY_ID, payload, timeout=2.0)
        if ret != ERR_SUCCESS:
            return ERR_ID809
        return data[0]

    def get_enroll_count(self) -> int:
        payload = bytes([0x01, 0x00, FINGERPRINT_CAPACITY & 0xFF, 0x00])
        ret, data = self._send_and_recv(CMD_GET_ENROLL_COUNT, payload, timeout=2.0)
        if ret != ERR_SUCCESS:
            return ERR_ID809
        return data[0]

    def search(self) -> int:
        # DFRobot: data[2]=1, data[4]=CAPACITY, 6 bytes total
        payload = bytes([0x00, 0x00, 0x01, 0x00, FINGERPRINT_CAPACITY & 0xFF, 0x00])
        ret, data = self._send_and_recv(CMD_SEARCH, payload, timeout=3.0)
        if ret != ERR_SUCCESS:
            return 0
        return data[0]
    
    def delete(self, slot_id: int) -> bool:
        """
        Delete a single fingerprint ID, or all if slot_id == 0xFF.
        Based directly on DFRobot_ID809::delFingerprint().
        """
        if slot_id == 0xFF:
            # DELALL case:
            # data[0] = 1
            # data[2] = FINGERPRINT_CAPACITY
            payload = bytes([0x01, 0x00, FINGERPRINT_CAPACITY & 0xFF, 0x00])
        else:
            # single delete:
            # data[0] = data[2] = ID
            payload = bytes([slot_id & 0xFF, 0x00, slot_id & 0xFF, 0x00])

        ret, data = self._send_and_recv(CMD_DEL_CHAR, payload, timeout=2.0)
        return ret == ERR_SUCCESS

    # ---------- convenience flows ----------

    def wait_for_finger(self, timeout_sec: int) -> bool:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if self.detect_finger():
                return True
            time.sleep(0.05)
        return False

    def wait_for_release(self, timeout_sec: int = 5) -> bool:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if not self.detect_finger():
                return True
            time.sleep(0.05)
        return False

    
    def capture_one(self, timeout_sec: int, ram_buffer_id: int, log=print) -> bool:
        log(f"[capture] waiting for finger (buffer {ram_buffer_id})")
        if not self.wait_for_finger(timeout_sec):
            log("[capture] timeout waiting for finger")
            return False

        time.sleep(0.15)

        log("[capture] finger detected; getting image")
        if not self.get_image():
            log("[capture] get_image failed")
            return False

        log(f"[capture] image ok; generating buffer {ram_buffer_id}")
        if not self.generate(ram_buffer_id):
            log(f"[capture] generate failed for buffer {ram_buffer_id}")
            return False

        log("[capture] template generated; waiting for finger release")
        if not self.wait_for_release(7):
            log("[capture] finger was not removed in time")
            return False

        return True
    
    def close(self) -> None:
        """Close the serial connection to the fingerprint sensor."""
        if self.ser and self.ser.is_open:
            self.ser.close()