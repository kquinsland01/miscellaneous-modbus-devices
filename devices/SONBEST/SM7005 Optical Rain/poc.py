#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.13"
# dependencies = [
#   "pyserial>=3.5",
# ]
# ///
"""Read and configure a SONBEST SM7005 optical rain sensor over RS-485."""

import argparse
import sys
import time
from struct import pack

import serial

# Zero-based Modbus wire addresses from SM7005.pdf, pp. 3 and 10–12.
RAIN = 0x0000
DEVICE_ADDRESS = 0x0066
BAUD_RATE = 0x0067
CORRECTION = 0x006B
DISCOVERY_ADDRESS = 0xFA
BAUD_CODES = {2400: 1, 4800: 2, 9600: 3, 19200: 4, 38400: 5, 115200: 6}


def crc16(data):
    """Return the Modbus RTU CRC in low-byte-first wire order."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc.to_bytes(2, "little")


class SM7005:
    def __init__(self, port, address, debug):
        self.port = port
        self.address = address
        self.debug = debug

    def exchange(self, address, function, register, value, reply_addresses):
        request = pack(">BBHH", address, function, register, value)
        frame = request + crc16(request)

        # Leave at least 3.5 character times between frames (8N1).
        time.sleep(max(0.002, 35 / self.port.baudrate))
        self.port.reset_input_buffer()
        if self.debug:
            print(f"TX {frame.hex(' ')}", file=sys.stderr)
        self.port.write(frame)
        self.port.flush()

        # Read the header first so a five-byte Modbus exception is handled too.
        header = self.port.read(3)
        if len(header) != 3:
            if not header:
                raise TimeoutError(
                    f"No reply from address {address} at {self.port.baudrate} baud"
                )
            raise ValueError(f"Incomplete Modbus reply: {header.hex(' ')}")
        exception = header[1] == (function | 0x80)
        frame_size = 5 if exception else {3: 7, 6: 8}[function]
        frame = header + self.port.read(frame_size - len(header))
        if self.debug:
            print(f"RX {frame.hex(' ')}", file=sys.stderr)
        if len(frame) != frame_size or crc16(frame[:-2]) != frame[-2:]:
            raise ValueError(f"Incomplete reply or bad CRC: {frame.hex(' ')}")
        if frame[0] not in reply_addresses:
            raise ValueError(f"Unexpected reply address {frame[0]}")
        if exception:
            raise RuntimeError(
                f"Modbus exception 0x{frame[2]:02X} for register 0x{register:04X}"
            )
        if frame[1] != function:
            raise ValueError(f"Unexpected reply function 0x{frame[1]:02X}")
        return frame[:-2]

    def read_register(self, register, *, discover=False):
        address = DISCOVERY_ADDRESS if discover else self.address
        reply_addresses = range(1, 250) if discover else (address,)
        reply = self.exchange(address, 3, register, 1, reply_addresses)
        if reply[2] != 2:
            raise ValueError(f"Unexpected register byte count {reply[2]}")
        value = int.from_bytes(reply[3:5], "big")
        if discover and value != reply[0]:
            raise ValueError(
                f"Discovery reply address {reply[0]} disagrees with register value {value}"
            )
        return value

    def write_register(self, register, value):
        reply_addresses = (self.address,)
        if register == DEVICE_ADDRESS:
            # The manual shows the address change ACK coming from the new ID.
            reply_addresses += (value,)
        reply = self.exchange(self.address, 6, register, value, reply_addresses)
        if reply[2:] != pack(">HH", register, value):
            raise ValueError(f"Unexpected write acknowledgment: {reply.hex(' ')}")

    def change_setting(self, register, value, *, new_baud=None):
        try:
            self.write_register(register, value)
        except (TimeoutError, ValueError) as error:
            # Serial settings can change before the ACK arrives. Verify by reading
            # at the new settings without sending the write again.
            print(f"{error}. Checking the new settings.", file=sys.stderr)
        if register == DEVICE_ADDRESS:
            self.address = value
        if new_baud is not None:
            self.port.baudrate = new_baud
        actual = self.read_register(register)
        if actual != value:
            raise ValueError(
                f"Read back {actual} from register 0x{register:04X}, expected {value}"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", default="/dev/ttyUSB0", help="serial port (default: %(default)s)"
    )
    parser.add_argument(
        "--address",
        type=int,
        default=1,
        help="current device address (default: %(default)s)",
    )
    parser.add_argument(
        "--baud",
        type=int,
        choices=BAUD_CODES,
        default=9600,
        help="current baud rate (default: %(default)s)",
    )
    parser.add_argument("--debug", action="store_true", help="show Modbus RTU frames")
    commands = parser.add_subparsers(dest="command", required=True)

    read = commands.add_parser("read", help="read accumulated rainfall")
    read.add_argument(
        "--watch", action="store_true", help="read once per second until Ctrl+C"
    )
    commands.add_parser(
        "discover", help="find the address with exactly one sensor on the bus"
    )
    commands.add_parser("config", help="read the configuration registers")
    address = commands.add_parser("set-address", help="change the device address")
    address.add_argument("new_address", type=int, help="new device address (1–249)")
    baud = commands.add_parser("set-baud", help="change the device baud rate")
    baud.add_argument("new_baud", type=int, choices=BAUD_CODES)
    correction = commands.add_parser(
        "correction", help="read or write the correction register"
    )
    correction.add_argument(
        "counts", type=int, nargs="?", help="signed raw correction (−1000 to 1000)"
    )
    args = parser.parse_args()

    if not 1 <= args.address <= 249:
        parser.error("--address must be between 1 and 249")
    if args.command == "set-address" and not 1 <= args.new_address <= 249:
        parser.error("new address must be between 1 and 249")
    if (
        args.command == "correction"
        and args.counts is not None
        and not -1000 <= args.counts <= 1000
    ):
        parser.error("correction must be between -1000 and 1000")

    try:
        with serial.Serial(
            args.port,
            args.baud,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=1,
            write_timeout=1,
        ) as port:
            sensor = SM7005(port, args.address, args.debug)
            match args.command:
                case "read":
                    while True:
                        raw = sensor.read_register(RAIN)
                        print(f"Rainfall {raw / 10:.1f} mm (raw {raw})", flush=True)
                        if not args.watch:
                            break
                        time.sleep(1)
                case "discover":
                    print(
                        f"Device address {sensor.read_register(DEVICE_ADDRESS, discover=True)}"
                    )
                case "config":
                    for register, name in (
                        (0x0064, "Model code"),
                        (0x0065, "Measuring points"),
                        (DEVICE_ADDRESS, "Device address"),
                        (BAUD_RATE, "Baud rate code"),
                        (0x0068, "Communication mode"),
                        (0x0069, "Protocol type"),
                    ):
                        print(
                            f"{name} (0x{register:04X}) = {sensor.read_register(register)}"
                        )
                case "set-address":
                    sensor.change_setting(DEVICE_ADDRESS, args.new_address)
                    print(f"Device address {sensor.address} verified")
                case "set-baud":
                    sensor.change_setting(
                        BAUD_RATE, BAUD_CODES[args.new_baud], new_baud=args.new_baud
                    )
                    print(f"Baud rate {port.baudrate} verified")
                case "correction":
                    if args.counts is not None:
                        sensor.write_register(CORRECTION, args.counts & 0xFFFF)
                    raw = sensor.read_register(CORRECTION)
                    counts = int.from_bytes(raw.to_bytes(2, "big"), "big", signed=True)
                    if args.counts is not None and counts != args.counts:
                        raise ValueError(
                            f"Read back correction {counts}, expected {args.counts}"
                        )
                    print(f"Correction {counts} raw counts (0x{raw:04X})")
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError) as error:
        print(f"SM7005: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
