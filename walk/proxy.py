"""A proxy on this machine, to see whether an app really uses the one that its user chose."""

import socket
import threading


class Proxy:
    """Understands SOCKS5 and HTTP. The first byte of a client says which one it wants."""

    def __init__(self, port: int = 0) -> None:
        # Where clients went through us, how each of them asked, and how many bytes came and went.
        self.targets: list[tuple[str, int]] = []
        self.kinds: set[str] = set()
        self.bytes = 0
        self.sockets: set[socket.socket] = set()
        self.closed = False
        # Emulators and simulators reach this address too, but nobody else does.
        self.server = socket.create_server(("127.0.0.1", port))
        self.port: int = self.server.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            # Our thread still takes one client after we close the server.
            if self.closed:
                client.close()
                return
            threading.Thread(target=self.serve, args=(client,), daemon=True).start()

    def serve(self, client: socket.socket) -> None:
        self.sockets.add(client)
        try:
            with client:
                client.settimeout(30)
                kind = "SOCKS5" if client.recv(1, socket.MSG_PEEK) == b"\x05" else "HTTP"
                target, answer = self.socks(client) if kind == "SOCKS5" else self.http(client)
                with socket.create_connection(target, 10) as relay:
                    self.sockets.add(relay)
                    client.sendall(answer)
                    self.targets.append(target)
                    self.kinds.add(kind)
                    for one in (client, relay):
                        one.settimeout(None)
                    back = threading.Thread(target=self.carry, args=(relay, client), daemon=True)
                    back.start()
                    self.carry(client, relay)
                    back.join(5)
        except (OSError, ValueError, IndexError):
            # The client is gone, or it wants a relay that is.
            pass

    def carry(self, start: socket.socket, end: socket.socket) -> None:
        try:
            while part := start.recv(65536):
                end.sendall(part)
                self.bytes += len(part)
            end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    @staticmethod
    def exactly(client: socket.socket, count: int) -> bytes:
        got = b""
        while len(got) < count:
            part = client.recv(count - len(got))
            if not part:
                raise ValueError("the client left")
            got += part
        return got

    def socks(self, client: socket.socket) -> tuple[tuple[str, int], bytes]:
        self.exactly(client, self.exactly(client, 2)[1])
        # We don't ask for a password.
        client.sendall(b"\x05\x00")
        kind = self.exactly(client, 4)[3]
        if kind == 3:
            host = self.exactly(client, self.exactly(client, 1)[0]).decode()
        else:
            family, size = (socket.AF_INET, 4) if kind == 1 else (socket.AF_INET6, 16)
            host = socket.inet_ntop(family, self.exactly(client, size))
        return (host, int.from_bytes(self.exactly(client, 2), "big")), b"\x05\x00\x00\x01" + bytes(6)

    def http(self, client: socket.socket) -> tuple[tuple[str, int], bytes]:
        head = b""
        while not head.replace(b"\r", b"").endswith(b"\n\n"):
            head += self.exactly(client, 1)
        method, target = head.split()[:2]
        if method != b"CONNECT":
            raise ValueError("we only connect to relays")
        host, port = target.decode().rsplit(":", 1)
        return (host.strip("[]"), int(port)), b"HTTP/1.1 200 Connection established\r\n\r\n"

    def close(self) -> None:
        """End all connections, as if the proxy's machine went away."""
        self.closed = True
        for one in (self.server, *self.sockets):
            try:
                one.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.server.close()
