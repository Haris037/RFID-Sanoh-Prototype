# -*- coding: utf-8 -*-
"""
RFID Hardware Helper - TCP/IP Socket Communication
Ported from legacy rfid.py script.
Handles CRC-16 checksum, bitwise encode/decode, and RFID Reader protocol.
"""
from abc import ABC, abstractmethod
from socket import socket, AF_INET, SOCK_STREAM
from typing import Iterator

# ---------------------------------------------------------------------------
# CRC & Encoding Utilities
# ---------------------------------------------------------------------------

def calculate_checksum(data: bytes) -> bytearray:
    """CRC-16 dengan polinomial 0x8408 (X-Modem style)."""
    value = 0xFFFF
    for d in data:
        value ^= d
        for _ in range(8):
            value = (value >> 1) ^ 0x8408 if value & 0x0001 else (value >> 1)
    return bytearray([value & 0xFF, value >> 8])


def hex_readable(data) -> str:
    if isinstance(data, int):
        return f"{data:02X}"
    return "".join(f"{x:02X}" for x in data)


def encode(productid: str, serial_number: str) -> tuple:
    """Encode ERP Part No + serial number menjadi hex string untuk ditulis ke tag."""
    pr_str = f"{int.from_bytes(productid.encode('ascii'), 'big'):014X}" if productid else '0' * 14
    sn_int = f"{int(serial_number):010X}"
    return pr_str, pr_str + sn_int, sn_int


def decode(combined_hex: str) -> dict:
    """Decode hex string dari tag RFID menjadi productid dan serial_number."""
    if not combined_hex or len(combined_hex) < 24:
        return {"productid": "", "serial_number": "", "pr_str": "", "sn_int": ""}
    pr_str = combined_hex[:14]
    sn_int = combined_hex[14:24]
    try:
        productid = bytes.fromhex(pr_str).replace(b"\x00", b"").decode("ascii", errors="ignore").strip()
        serial_number = str(int(sn_int, 16)).strip()
    except Exception:
        productid, serial_number = "", ""
    return {"productid": productid, "serial_number": serial_number, "pr_str": pr_str, "sn_int": sn_int}


# ---------------------------------------------------------------------------
# RFID Hardware Commands
# ---------------------------------------------------------------------------

CMD_INVENTORY = 0x01
CMD_READ_MEMORY = 0x02
CMD_WRITE_MEMORY = 0x03
CMD_GET_WORK_MODE = 0x36
CMD_SET_WORK_MODE = 0x35


class Transport(ABC):
    @abstractmethod
    def read_bytes(self, length: int) -> bytes: pass
    @abstractmethod
    def write_bytes(self, buffer: bytes) -> None: pass
    @abstractmethod
    def close(self) -> None: pass

    def read_frame(self):
        len_byte = self.read_bytes(1)
        if not len_byte:
            return None
        return bytearray(len_byte + self.read_bytes(len_byte[0]))


class TcpTransport(Transport):
    def __init__(self, ip_address: str, port: int, timeout: int = 3):
        self.socket = socket(AF_INET, SOCK_STREAM)
        self.socket.settimeout(timeout)
        self.socket.connect((ip_address, port))

    def read_bytes(self, length: int) -> bytes: return self.socket.recv(length)
    def write_bytes(self, buffer: bytes) -> None: self.socket.sendall(buffer)
    def close(self) -> None: self.socket.close()


class Command:
    def __init__(self, command: int, reader_address: int = 0xFF, data=None):
        self.command = command
        self.reader_address = reader_address
        self.data = bytearray([data]) if isinstance(data, int) else bytearray(data or [])
        self.base_data = bytearray([4 + len(self.data), self.reader_address, self.command]) + self.data

    def serialize(self) -> bytes:
        return bytes(self.base_data + calculate_checksum(self.base_data))


class Response:
    def __init__(self, response_bytes):
        if not response_bytes or len(response_bytes) < 6:
            raise ValueError("Response data too short.")
        self.response_bytes = response_bytes
        self.length = response_bytes[0]
        self.reader_address = response_bytes[1]
        self.command = response_bytes[2]
        self.status = response_bytes[3]
        self.data = response_bytes[4: self.length - 1]
        crc = calculate_checksum(response_bytes[0:4] + self.data)
        if response_bytes[self.length - 1: self.length + 1] != crc:
            raise ValueError("CRC Checksum mismatch.")


class Reader:
    """High-level RFID Reader API. Wraps Transport untuk komunikasi hardware."""
    def __init__(self, transport: Transport):
        self.transport = transport

    def close(self) -> None:
        self.transport.close()

    def _execute(self, cmd: Command) -> bytes:
        self.transport.write_bytes(cmd.serialize())
        return self.transport.read_frame()

    def inventory_answer_mode(self) -> Iterator[bytes]:
        res = Response(self._execute(Command(CMD_INVENTORY)))
        if not res.data:
            return
        tag_count = res.data[0]
        pointer = 1
        for _ in range(tag_count):
            tag_len = int(res.data[pointer])
            yield res.data[pointer + 1: pointer + 1 + tag_len]
            pointer += 1 + tag_len

    def write_memory(self, epc: bytes, memory_bank: int, start_address: int,
                     data_to_write: bytes, access_password: bytes = bytes(4)) -> Response:
        req = (bytearray([int(len(data_to_write) / 2), int(len(epc) / 2)])
               + epc + bytearray([memory_bank, start_address])
               + data_to_write + access_password)
        return Response(self._execute(Command(CMD_WRITE_MEMORY, data=req)))

    def read_memory(self, epc: bytes, memory_bank: int, start_address: int,
                    length: int, access_password: bytes = bytes(4)) -> Response:
        req = (bytearray([int(len(epc) / 2)]) + epc
               + bytearray([memory_bank, start_address, length]) + access_password)
        return Response(self._execute(Command(CMD_READ_MEMORY, data=req)))