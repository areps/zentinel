"""A small WebSocket client (RFC 6455), only what the Discord Gateway needs.

The standard library has none. TLS and certificate checks come from the SSL
context that the caller passes in.
"""

import base64
import hashlib
import os
import socket
import struct
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # fixed by RFC 6455
MAX_MESSAGE = 4 * 1024 * 1024
TEXT, CLOSE, PING, PONG, CONTINUATION = 0x1, 0x8, 0x9, 0xA, 0x0


class Closed(ConnectionError):
    def __init__(self, code=None):
        super().__init__(f"connection closed, code {code}")
        self.code = code


def frame(opcode, payload, mask=None):
    """One final, masked frame, as a client must send it."""
    mask = os.urandom(4) if mask is None else mask
    head = bytearray([0x80 | opcode])
    size = len(payload)
    if size < 126:
        head.append(0x80 | size)
    elif size < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", size)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", size)
    return bytes(head) + mask + bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))


class WebSocket:
    def __init__(self, sock, buffered=b""):
        self.sock = sock
        self.buffer = bytearray(buffered)
        self.parts = bytearray()

    def send(self, opcode, payload):
        self.sock.sendall(frame(opcode, payload))

    def send_text(self, text):
        self.send(TEXT, text.encode("utf-8"))

    def _next_frame(self):
        """(final, opcode, payload) if a whole frame is buffered, else None."""
        data = self.buffer
        if len(data) < 2:
            return None
        size, at = data[1] & 0x7F, 2
        if size == 126:
            if len(data) < 4:
                return None
            size, at = struct.unpack(">H", data[2:4])[0], 4
        elif size == 127:
            if len(data) < 10:
                return None
            size, at = struct.unpack(">Q", data[2:10])[0], 10
        if size > MAX_MESSAGE:
            raise Closed(1009)
        masked = data[1] & 0x80
        end = at + (4 if masked else 0) + size
        if len(data) < end:
            return None
        payload = bytes(data[end - size : end])
        if masked:
            mask = data[at : at + 4]
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        head = data[0]
        del data[:end]
        return bool(head & 0x80), head & 0x0F, payload

    def receive(self, timeout):
        """The next text message, or None if none is complete within timeout."""
        self.sock.settimeout(timeout)
        deadline = time.monotonic() + timeout
        # The deadline holds even if pings keep arriving, so that heartbeats still go out.
        while time.monotonic() < deadline:
            found = self._next_frame()
            if found is None:
                try:
                    chunk = self.sock.recv(65536)
                except (socket.timeout, TimeoutError):
                    return None
                if not chunk:
                    raise Closed()
                self.buffer += chunk
                continue
            final, opcode, payload = found
            if opcode == PING:
                self.send(PONG, payload)
            elif opcode == CLOSE:
                code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else None
                raise Closed(code)
            elif opcode in (TEXT, CONTINUATION):
                self.parts += payload
                if len(self.parts) > MAX_MESSAGE:
                    raise Closed(1009)
                if final:
                    text, self.parts = self.parts.decode("utf-8", "replace"), bytearray()
                    return text
        return None

    def close(self, code=1000):
        try:
            self.send(CLOSE, struct.pack(">H", code))
        except OSError:
            pass
        finally:
            self.sock.close()


def connect(host, path, context, timeout=30):
    """Open wss://host/path and return a WebSocket."""
    sock = context.wrap_socket(socket.create_connection((host, 443), timeout=timeout), server_hostname=host)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: DiscordBot (zentinel)\r\n\r\n"
        )
        sock.sendall(request.encode("ascii"))
        answer = b""
        while b"\r\n\r\n" not in answer:
            chunk = sock.recv(4096)
            if not chunk or len(answer) > 65536:
                raise Closed()
            answer += chunk
        head, rest = answer.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
        expected = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
        if " 101 " not in f"{lines[0]} " or headers.get("sec-websocket-accept") != expected:
            raise ConnectionError(f"not a WebSocket answer: {lines[0][:60]}")
    except BaseException:
        sock.close()
        raise
    return WebSocket(sock, rest)
