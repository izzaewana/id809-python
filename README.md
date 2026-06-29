# ID809 Python Driver

A native Python driver for the DFRobot ID809 fingerprint sensor using serial communication.

The manufacturer provides Arduino support for the ID809 sensor, but my capstone project required direct integration with a Python-based system. This repository implements the sensor communication protocol in Python using `pyserial`, allowing the fingerprint sensor to be used directly from Python applications without relying on an Arduino bridge.

## Background

This project was developed during my senior capstone project at The Ohio State University in collaboration with Nationwide Children's Hospital. Our team built a driver identification system that used fingerprint recognition to identify a driver before associating them with driving-related data.

My contribution focused on creating a Python interface for the fingerprint sensor. Since the available reference code was written for Arduino, I implemented the ID809 communication protocol in Python by translating the packet structure, command codes, checksum logic, LED control, enrollment flow, and identification process into a reusable Python driver.

## Features

* Direct serial communication with the DFRobot ID809 fingerprint sensor
* Sensor connection testing
* Finger detection
* Fingerprint image capture
* Fingerprint template generation
* Multi-sample enrollment
* Fingerprint identification/search
* Fingerprint deletion
* LED feedback control
* Self-learning support
* User-to-fingerprint slot mapping using JSON

## Project Structure

```txt
id809-python/
├── id809/
│   ├── __init__.py
│   ├── id809.py
│   └── fingerprint_driver_id809.py
├── README.md
├── requirements.txt
├── .gitignore
└── LICENSE
```

## Installation

Clone the repository:

```bash
git clone https://github.com/izzaewana/id809-python.git
cd id809-python
```

Install the required dependency:

```bash
pip install -r requirements.txt
```

## Usage

Example Python usage:

```python
from id809 import FingerprintDriverID809

sensor = FingerprintDriverID809(port="/dev/ttyUSB0", baud=115200)

user_id = sensor.identify(timeout_sec=10)

if user_id:
    print(f"Matched user: {user_id}")
else:
    print("No matching fingerprint found.")
```

Example enrollment:

```python
from id809 import FingerprintDriverID809

sensor = FingerprintDriverID809(port="/dev/ttyUSB0", baud=115200)

slot = sensor.enroll_user("driver_001")
print(f"User enrolled at fingerprint slot {slot}")
```

Example deletion:

```python
from id809 import FingerprintDriverID809

sensor = FingerprintDriverID809(port="/dev/ttyUSB0", baud=115200)

sensor.delete_user("driver_001")
```

## Notes

This project requires the physical DFRobot ID809 fingerprint sensor to run (https://wiki.dfrobot.com/sen0348/). The repository is shared as a reference implementation of the Python driver and communication protocol.

This repository does not include the original Arduino reference sketch. The Python implementation was created based on the sensor behavior and available Arduino reference code used during development.

## Technologies Used

* Python
* pyserial
* UART serial communication
* JSON
* Arduino reference code
* DFRobot ID809 fingerprint sensor

## License

This project is licensed under the MIT License.

## Author

Izza Ewana Ayob

Electrical and Computer Engineering graduate from The Ohio State University.
