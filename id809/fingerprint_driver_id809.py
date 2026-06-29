import json
import os
import time
from typing import Dict, Optional

from .id809 import (
    ID809, ERR_ID809,
    LED_BREATHING, LED_BLUE,
    LED_FAST_BLINK, LED_YELLOW,
    LED_KEEP_ON, LED_GREEN, LED_RED,
    LED_NORMAL_CLOSE
)

DEFAULT_MAP_PATH = os.path.join("instance", "fingerprint_map.json")


class FingerprintDriverID809:
    def __init__(self, port: str = "/dev/ttyUSB0", baud: int = 115200, map_path: str = DEFAULT_MAP_PATH):
        self.port = port
        self.baud = baud
        self.map_path = map_path
        map_dir = os.path.dirname(self.map_path)
        if map_dir:
            os.makedirs(map_dir, exist_ok=True)


        self.mapping: Dict[str, int] = self._load_map()
        self.fp = ID809(port=self.port, baud=self.baud, timeout=1.0)
        if not self.fp.is_connected():
            raise RuntimeError("ID809 not responding. Check wiring/baud/port.")

        # Turn on self-learning so successful matches can improve future matching
        ok = self.fp.set_self_learn(True)
        if not ok:
            print("[ID809] Warning: failed to enable self-learning")

        status = self.fp.get_self_learn()
        print(f"[ID809] self-learning status = {status}")
    

    def _load_map(self) -> Dict[str, int]:
        if not os.path.exists(self.map_path):
            return {}
        try:
            with open(self.map_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {str(k): int(v) for k, v in data.items()}
        except Exception:
            return {}

    def _save_map(self) -> None:
        tmp = self.map_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.mapping, f, indent=2, sort_keys=True)
        os.replace(tmp, self.map_path)
    
    def enroll_user(self, user_id: str, samples: int = 3, timeout_each: int = 10, log=print) -> int:
        user_id = str(user_id).strip()
        if not user_id:
            raise ValueError("empty user_id")
        if user_id in self.mapping:
            raise RuntimeError(f"user_id '{user_id}' already enrolled at slot {self.mapping[user_id]}")

        slot = self.fp.get_empty_id()
        if slot == ERR_ID809 or slot == 0:
            raise RuntimeError("No empty ID available (or sensor error)")

        log(f"[ID809] Enrolling '{user_id}' into slot {slot} with {samples} samples")

        sample_prompts = [
                "place finger normally",
                "place same finger slightly rotated left",
                "place same finger slightly rotated right",
            ]
         
        try:
    
            for i in range(samples):
                # blue every time it is waiting
                self.fp.ctrl_led(LED_BREATHING, LED_BLUE, 0)
                # log(f"[ID809] Sample {i+1}/{samples}: place finger...")
                prompt = sample_prompts[i] if i < len(sample_prompts) else f"place finger for sample {i+1}"
                log(f"[ID809] Sample {i+1}/{samples}: {prompt}")

                ok = self.fp.capture_one(timeout_each, ram_buffer_id=i, log=log)
                if not ok:
                    self.fp.ctrl_led(LED_BREATHING, LED_RED, 0)
                    time.sleep(2.0)
                    raise RuntimeError(f"Failed capturing sample {i+1}/{samples}")

                # longer yellow flash
                self.fp.ctrl_led(LED_FAST_BLINK, LED_YELLOW, 8)
                log(f"[ID809] Captured sample {i+1}/{samples}. Remove finger...")
                time.sleep(0.8)

            log("[ID809] Storing template...")
            if not self.fp.store_fingerprint(slot, number_samples=samples):
                self.fp.ctrl_led(LED_BREATHING, LED_RED, 0)
                time.sleep(2.0)
                raise RuntimeError("storeFingerprint failed")

            self.fp.ctrl_led(LED_BREATHING, LED_GREEN, 0)
            time.sleep(2.0)

            self.mapping[user_id] = int(slot)
            self._save_map()
            log(f"[ID809] SUCCESS: '{user_id}' -> slot {slot}")
            return int(slot)

        finally:
            self.fp.ctrl_led(LED_NORMAL_CLOSE, LED_BLUE, 0)

    
    def identify(self, timeout_sec: int = 10, log=print) -> Optional[str]:
        self.fp.ctrl_led(LED_BREATHING, LED_BLUE, 0)

        try:
            log("[ID809] Place finger to match...")
            ok = self.fp.capture_one(timeout_sec, ram_buffer_id=0, log=log)

            if not ok:
                self.fp.ctrl_led(LED_BREATHING, LED_RED, 2)
                time.sleep(2.0)
                return None

            self.fp.ctrl_led(LED_FAST_BLINK, LED_YELLOW, 3)
            time.sleep(0.5)

            slot = self.fp.search()
            if slot == 0:
                self.fp.ctrl_led(LED_BREATHING, LED_RED, 2)
                log("[ID809] No match.")
                time.sleep(2.0)
                return None

            self.fp.ctrl_led(LED_BREATHING, LED_GREEN, 2)
            time.sleep(2.0)

            for uid, s in self.mapping.items():
                if int(s) == int(slot):
                    log(f"[ID809] Match: slot {slot} -> user '{uid}'")
                    return uid

            log(f"[ID809] Match at slot {slot}, but not in JSON map.")
            return None

        finally:
            self.fp.ctrl_led(LED_NORMAL_CLOSE, LED_BLUE, 0)


    def delete_user(self, user_id: str, log=print) -> bool:
        user_id = str(user_id).strip()
        if user_id not in self.mapping:
            log(f"[ID809 delete] user '{user_id}' not found in mapping")
            return False

        slot = int(self.mapping[user_id])

        try:
            ok = self.fp.delete(slot)
            log(f"[ID809 delete] user='{user_id}', slot={slot}, ok={ok}")

            del self.mapping[user_id]
            self._save_map()
            return True

        except Exception as e:
            log(f"[ID809 delete] exception for user='{user_id}', slot={slot}: {e}")
            return False
    
    def reconnect(self):
        import glob
        import time

        try:
            self.fp.ser.close()
        except Exception:
            pass

        time.sleep(0.5)

        ports = sorted(
            glob.glob("/dev/ttyUSB*") +
            glob.glob("/dev/ttyACM*") +
            glob.glob("/dev/ttyS*") +
            glob.glob("/dev/ttyAMA*")
        )

        if not ports:
            raise RuntimeError("No serial fingerprint device found during reconnect")

        self.port = ports[0]
        self.fp = ID809(port=self.port, baud=self.baud, timeout=1.0)

        if not self.fp.is_connected():
            raise RuntimeError(f"ID809 not responding after reconnect on {self.port}")
    
    def close(self) -> None:
        """Close the underlying fingerprint sensor connection."""
        self.fp.close()