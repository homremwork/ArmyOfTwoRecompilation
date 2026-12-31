"""A synthetic login through the real loopback router and server."""
from contextlib import ExitStack
import base64
import socket
import struct
import subprocess
import sys


def send(sock, tag, body):
    payload = body.encode("ascii") + b"\n\x00"
    flags = 0xC0000001 if tag.islower() else 0x40000000
    packet = struct.pack(">4sII", tag.encode("ascii"), flags, len(payload) + 12) + payload
    sock.sendall(packet[:7])
    sock.sendall(packet[7:])


def receive(reader, expected):
    tag, status, length = struct.unpack(">4sII", reader.read(12))
    if tag != expected or (tag.isupper() and status != 0) or not 12 < length <= 65536:
        raise ValueError((tag, length))
    body = reader.read(length - 12)
    if len(body) != length - 12 or body[-1:] != b"\x00":
        raise ValueError("invalid length or terminator")
    return dict(line.split("=", 1) for line in body[:-1].decode("ascii").splitlines())


class Client:
    def __init__(self, resources, ip, server, uid):
        self.ip, self.uid = ip, str(uid)

        def connect(port):
            conn = socket.create_connection((server, port), timeout=4, source_address=(ip, 0))
            resources.enter_context(conn)
            return conn, resources.enter_context(conn.makefile("rb"))

        fesl, reader = connect(18480)
        send(fesl, "fsys", "TXN=Hello")
        reply = receive(reader, b"fsys")
        if reply["theaterIp"] != server or reply["messengerIp"] != server:
            raise ValueError("wrong address advertised")
        if receive(reader, b"fsys")["TXN"] != "MemCheck":
            raise ValueError("missing MemCheck")
        send(fesl, "acct", f"TXN=XBL360Login\ngamertag=test-{uid}\nxuid={uid}")
        key = receive(reader, b"acct")["lkey"]
        self.sock, self.stream = connect(18485)
        self.call("CONN", "TID=1\nPROT=2")
        if self.call("USER", f"TID=2\nLKEY={key}")["NAME"] != f"test-{uid}":
            raise ValueError("login lost between FESL and Theater")

    def call(self, kind, body):
        send(self.sock, kind, body)
        return receive(self.stream, kind.encode("ascii"))


def session():
    with ExitStack() as resources:
        host = Client(resources, "127.0.0.1", "127.0.0.3", 3535)  # through router
        peer = Client(resources, "127.0.0.4", "127.0.0.2", 4646)  # LAN listener
        game = host.call("CGAM", "PORT=1000\nXB360SESS=55\nTYPE=G\nB-U-Mode=0\nB-U-Private=0\nMAX-PLAYERS=2")
        gid = game["GID"]
        for player in (host, peer):
            if player is peer:
                listing = peer.call("GLST", "TYPE=G\nFILTER-NOT-PRIVATE=1\nFILTER-ATTR-U-Mode=0")
                if listing["NUM-GAMES"] != "1" or receive(peer.stream, b"GDAT")["GID"] != gid:
                    raise ValueError("game was not discoverable")
            addr = socket.inet_aton(player.ip)
            xnaddr = struct.pack(">4s4sH6s4s4xQ4x", addr, addr, 3074, b"\x02" + addr, addr, int(player.uid))
            token = base64.b64encode(xnaddr).decode("ascii")
            player.call("EGAM", f"GID={gid}\nPORT=1000\nR-XNADDR={token}")
            request = receive(host.stream, b"EGRQ")
            if request["XUID"] != player.uid or request["UID"] != player.uid:
                raise ValueError("wrong joining identity")
            host.call("EGRS", f"GID={gid}\nPID={request['PID']}\nALLOWED=1\nREASON=0")
            if receive(player.stream, b"EGEG")["PID"] != request["PID"]:
                raise ValueError("wrong joined player")


for mode in ("direct", "own"):
    with subprocess.Popen([sys.argv[1], mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as fixture:
        try:
            if fixture.stdout.readline() != b"ready\n":
                raise RuntimeError("Unable to start listeners on 127.0.0.2 and 127.0.0.3")
            session()
            print(f"{mode} loopback FESL -> Theater -> two-player create/list/join passed")
        finally:
            fixture.terminate()
