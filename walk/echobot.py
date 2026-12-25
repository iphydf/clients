"""An echo bot on this machine, so that hTox has somebody to talk to. It accepts everyone and has a new Tox ID each time.

It repeats messages, sends back the sound and the pictures of a call, and keeps the files that it gets. It can also ask somebody to
be friends, and invite them to a group.
"""

import ctypes
import hashlib
import json
import os
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

NODES = "https://nodes.tox.chat/json"

Bytes = ctypes.POINTER(ctypes.c_uint8)
Samples = ctypes.POINTER(ctypes.c_int16)
OnRequest = ctypes.CFUNCTYPE(None, ctypes.c_void_p, Bytes, Bytes, ctypes.c_size_t, ctypes.c_void_p)
OnMessage = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, Bytes, ctypes.c_size_t, ctypes.c_void_p)
OnReceipt = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
OnFile = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64, Bytes,
                          ctypes.c_size_t, ctypes.c_void_p)
OnPart = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64, Bytes, ctypes.c_size_t,
                          ctypes.c_void_p)
OnWanted = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64, ctypes.c_size_t,
                            ctypes.c_void_p)
OnCall = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_bool, ctypes.c_bool, ctypes.c_void_p)
OnState = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
OnSound = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, Samples, ctypes.c_size_t, ctypes.c_uint8,
                           ctypes.c_uint32, ctypes.c_void_p)
OnTyping = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_bool, ctypes.c_void_p)
OnMember = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
OnPicture = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint16, ctypes.c_uint16, Bytes, Bytes, Bytes,
                             ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_void_p)

# From Tox_Message_Type.
NORMAL = 0
# From Tox_File_Kind, Tox_File_Control and Tox_Err_File_Send_Chunk.
DATA, AVATAR, RESUME, REFUSE, SENDQ = 0, 1, 0, 2, 7
# From Toxav_Friend_Call_State and Toxav_Call_Control.
FAILED, FINISHED = 1, 2
CANCEL = 2
# In kbit/s.
SOUND_RATE, VIDEO_RATE = 48, 1000


class EchoBot:
    name = "Echo"

    def __init__(self, library: Path) -> None:
        self.lib = ctypes.CDLL(str(library))
        self.lib.tox_new.restype = ctypes.c_void_p
        self.lib.toxav_new.restype = ctypes.c_void_p
        self.lib.toxav_answer.restype = self.lib.toxav_call.restype = ctypes.c_bool
        self.lib.tox_iteration_interval.restype = self.lib.toxav_iteration_interval.restype = ctypes.c_uint32
        self.tox = ctypes.c_void_p(self.lib.tox_new(None, None))
        if not self.tox:
            raise RuntimeError("the echo bot can't start Tox")
        self.av = ctypes.c_void_p(self.lib.toxav_new(self.tox, None))
        address = (ctypes.c_uint8 * 38)()
        self.lib.tox_self_get_address(self.tox, address)
        self.tox_id = bytes(address).hex().upper()
        self.lib.tox_self_set_name(self.tox, self.name.encode(), ctypes.c_size_t(len(self.name)), None)
        # Python must keep the callbacks as long as Tox calls them.
        self.callbacks = (OnRequest(self.requested), OnMessage(self.told), OnReceipt(self.delivered), OnFile(self.offered),
                          OnPart(self.got), OnWanted(self.wanted), OnCall(self.called), OnState(self.changed),
                          OnSound(self.heard), OnPicture(self.saw), OnMember(self.joined), OnTyping(self.typing))
        request, message, receipt, file, part, wanted, call, state, sound, picture, member, typing = self.callbacks
        self.lib.tox_callback_friend_request(self.tox, request)
        self.lib.tox_callback_friend_message(self.tox, message)
        self.lib.tox_callback_friend_read_receipt(self.tox, receipt)
        self.lib.tox_callback_file_recv(self.tox, file)
        self.lib.tox_callback_file_recv_chunk(self.tox, part)
        self.lib.tox_callback_file_chunk_request(self.tox, wanted)
        self.lib.tox_callback_group_peer_join(self.tox, member)
        self.lib.tox_callback_friend_typing(self.tox, typing)
        self.lib.toxav_callback_call(self.av, call, None)
        self.lib.toxav_callback_call_state(self.av, state, None)
        self.lib.toxav_callback_audio_receive_frame(self.av, sound, None)
        self.lib.toxav_callback_video_receive_frame(self.av, picture, None)
        self.answers: deque[tuple[int, int, bytes]] = deque()
        # What other threads want from us.
        self.wishes: deque[Callable[[], object]] = deque()
        # How we are connected, and how many friend requests we got.
        self.connection = self.requests = 0
        # The friend who wrote last, and what they wrote.
        self.friend = 0
        self.text = ""
        # Whether they write something at the moment, and how often they began.
        self.writing = False
        self.began = 0
        # Our group, and how many people have joined it.
        self.group = self.members = 0
        # What we write to them until they get it, when we sent it, and the numbers of these messages.
        self.letter: bytes | None = None
        self.sent = 0.0
        self.copies: set[int] = set()
        # The files that we send, the parts that Tox wants from them, and the files that we get.
        self.outgoing: dict[int, bytes] = {}
        # How many files went out completely.
        self.sent_files = 0
        self.parts: deque[tuple[int, int, int, bytes]] = deque()
        self.incoming: dict[int, tuple[str, bytearray]] = {}
        self.files: dict[str, bytes] = {}
        self.in_call = False
        # While we ring: whether with pictures, and when we called last.
        self.ringing: bool | None = None
        self.rang = 0.0
        # For how many seconds we let a call ring, and the one that rings now: when we answer, whom, and whether with pictures.
        self.patience = 0.0
        self.waiting: tuple[float, int, bool] | None = None
        # When we answered last, and how long the first sound took after that.
        self.answered = 0.0
        self.first = -1.0
        self.sends_video = False
        # What we got in all calls. The loudest sample tells us if there was any sound.
        self.sounds = 0
        self.loudest = 0
        self.pictures = 0
        self.picture_size = (0, 0)
        # The longest time between two rounds of our thread. We send no sound back in that time.
        self.pause = 0.0
        self.stopped = threading.Event()
        # Only this thread uses Tox from now on.
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def connect(self) -> None:
        """Join the network through all nodes that are online. RELAY names a relay on this computer that we use instead of theirs."""
        own = os.environ.get("RELAY", "")
        if own:
            address, port, secret = own.split(":")
            self.lib.tox_add_tcp_relay(self.tox, address.encode(), ctypes.c_uint16(int(port)), bytes.fromhex(secret), None)
        said = subprocess.run(["curl", "-sSL", "--max-time", "30", NODES], capture_output=True, text=True, check=True).stdout
        for node in json.loads(said)["nodes"]:
            host, key = node["ipv4"].encode(), bytes.fromhex(node["public_key"])
            if node["status_udp"]:
                self.lib.tox_bootstrap(self.tox, host, ctypes.c_uint16(node["port"]), key, None)
            if node["status_tcp"] and not own:
                for port in node["tcp_ports"]:
                    self.lib.tox_add_tcp_relay(self.tox, host, ctypes.c_uint16(port), key, None)

    def run(self) -> None:
        tried = 0.0
        last = time.monotonic()
        while not self.stopped.is_set():
            self.pause, last = max(self.pause, time.monotonic() - last), time.monotonic()
            self.connection = self.lib.tox_self_get_connection_status(self.tox)
            if not self.connection and time.monotonic() - tried > 60:
                tried = time.monotonic()
                try:
                    self.connect()
                except (OSError, subprocess.SubprocessError, ValueError) as e:
                    print(f"    the echo bot got no nodes: {e}", flush=True)
            self.lib.tox_iterate(self.tox, None)
            self.lib.toxav_iterate(self.av)
            while self.answers and self.send(*self.answers[0]) is not None:
                self.answers.popleft()
            if self.letter and time.monotonic() - self.sent > 10:
                self.sent = time.monotonic()
                number = self.send(self.friend, NORMAL, self.letter)
                if number is not None:
                    self.copies.add(number)
            while self.parts and self.send_part(*self.parts[0]):
                self.parts.popleft()
            while self.wishes:
                self.wishes.popleft()()
            if self.waiting and time.monotonic() >= self.waiting[0]:
                _, friend, video = self.waiting
                self.waiting = None
                self.answered, self.first = time.monotonic(), -1.0
                self.begin(self.lib.toxav_answer, friend, video)
            if self.ringing is not None and not self.in_call and time.monotonic() - self.rang > 3:
                self.rang = time.monotonic()
                self.begin(self.lib.toxav_call, self.friend, self.ringing)
            time.sleep(min(self.lib.tox_iteration_interval(self.tox), self.lib.toxav_iteration_interval(self.av)) / 1000)
        self.lib.toxav_kill(self.av)
        self.lib.tox_kill(self.tox)

    def about(self) -> str:
        """Explain why nobody finds us."""
        return f", the echo bot is {('offline', 'online over TCP', 'online over UDP')[self.connection]} and got {self.requests} friend requests"

    def send(self, friend: int, kind: int, text: bytes) -> int | None:
        """Send a message and return its number. This fails while the queue is full or the friend is offline."""
        error = ctypes.c_int()
        number: int = self.lib.tox_friend_send_message(self.tox, ctypes.c_uint32(friend), kind, text, ctypes.c_size_t(len(text)),
                                                       ctypes.byref(error))
        return None if error.value else number

    def tell(self, text: str) -> None:
        """Write to the friend who wrote last. Other clients also send messages again if the friend was offline."""
        def begin() -> None:
            self.letter, self.sent = text.encode(), 0
            self.copies.clear()
        self.wishes.append(begin)

    def requested(self, _tox: int, key: "ctypes._Pointer[ctypes.c_uint8]", _text: object, _size: int, _data: object) -> None:
        self.requests += 1
        self.lib.tox_friend_add_norequest(self.tox, bytes(key[:32]), None)

    def told(self, _tox: int, friend: int, kind: int, text: "ctypes._Pointer[ctypes.c_uint8]", size: int,
             _data: object) -> None:
        self.friend = friend
        self.text = bytes(text[:size]).decode(errors="replace")
        self.answers.append((friend, kind, bytes(text[:size])))

    def delivered(self, _tox: int, _friend: int, number: int, _data: object) -> None:
        if number in self.copies:
            self.letter = None

    def call_ourselves(self, name: str, status: str) -> None:
        """Change the name and the status message that our friends see."""
        def change() -> None:
            for what, text in ((self.lib.tox_self_set_name, name.encode()), (self.lib.tox_self_set_status_message, status.encode())):
                what(self.tox, text, ctypes.c_size_t(len(text)), None)
        self.wishes.append(change)

    def write(self, on: bool) -> None:
        """Let the friend who wrote last see that we write something, or stop."""
        self.wishes.append(lambda: self.lib.tox_self_set_typing(self.tox, ctypes.c_uint32(self.friend), on, None))

    def typing(self, _tox: int, _friend: int, on: bool, _data: object) -> None:
        self.writing = on
        self.began += on

    def ask(self, tox_id: str, text: str) -> None:
        """Send a friend request."""
        def add() -> None:
            self.friend = self.lib.tox_friend_add(self.tox, bytes.fromhex(tox_id), text.encode(), ctypes.c_size_t(len(text.encode())), None)
        self.wishes.append(add)

    # ---- A group ----

    def invite(self, group: str) -> None:
        """Found a group, and invite the friend who wrote last."""
        def found() -> None:
            self.lib.tox_group_new.restype = ctypes.c_uint32
            # The 1 makes it private.
            self.group = self.lib.tox_group_new(self.tox, 1, group.encode(), ctypes.c_size_t(len(group.encode())), self.name.encode(),
                                                ctypes.c_size_t(len(self.name)), None)
            self.lib.tox_group_invite_friend(self.tox, ctypes.c_uint32(self.group), ctypes.c_uint32(self.friend), None)
        self.wishes.append(found)

    def tell_group(self, text: str) -> None:
        self.wishes.append(lambda: self.lib.tox_group_send_message(self.tox, ctypes.c_uint32(self.group), NORMAL, text.encode(),
                                                                   ctypes.c_size_t(len(text.encode())), None))

    def joined(self, _tox: int, _group: int, _member: int, _data: object) -> None:
        self.members += 1

    # ---- Files ----

    def send_file(self, name: str | bytes, content: bytes) -> None:
        """Send a file to the friend who wrote last."""
        self.wishes.append(lambda: self.offer(name.encode() if isinstance(name, str) else name, content))

    def show_avatar(self, picture: bytes) -> None:
        """Have this picture as our avatar."""
        self.wishes.append(lambda: self.offer(b"avatar.png", picture, AVATAR))

    def offer(self, name: bytes, content: bytes, kind: int = DATA) -> None:
        # Avatars have their hash as an ID.
        identity = hashlib.sha256(content).digest() if kind == AVATAR else None
        number = self.lib.tox_file_send(self.tox, ctypes.c_uint32(self.friend), kind, ctypes.c_uint64(len(content)), identity, name,
                                        ctypes.c_size_t(len(name)), None)
        self.outgoing[number] = content

    def wanted(self, _tox: int, friend: int, number: int, position: int, size: int, _data: object) -> None:
        self.parts.append((friend, number, position, self.outgoing[number][position:position + size]))
        self.sent_files += not size

    def send_part(self, friend: int, number: int, position: int, part: bytes) -> bool:
        """Send a part of a file. This fails while the queue is full. The empty part after the last one needs no answer."""
        error = ctypes.c_int()
        if part:
            self.lib.tox_file_send_chunk(self.tox, ctypes.c_uint32(friend), ctypes.c_uint32(number), ctypes.c_uint64(position),
                                         part, ctypes.c_size_t(len(part)), ctypes.byref(error))
        return error.value != SENDQ

    def offered(self, _tox: int, friend: int, number: int, kind: int, _size: int, name: "ctypes._Pointer[ctypes.c_uint8]",
                length: int, _data: object) -> None:
        # We don't want avatars.
        if kind == DATA:
            self.incoming[number] = (bytes(name[:length]).decode(), bytearray())
        self.lib.tox_file_control(self.tox, ctypes.c_uint32(friend), ctypes.c_uint32(number), RESUME if kind == DATA else REFUSE,
                                  None)

    def got(self, _tox: int, _friend: int, number: int, _position: int, part: "ctypes._Pointer[ctypes.c_uint8]", size: int,
            _data: object) -> None:
        name, content = self.incoming[number]
        content += bytes(part[:size])
        if not size:
            self.files[name] = bytes(content)

    # ---- Calls ----

    def call(self, video: bool = False) -> None:
        """Call the friend who wrote last. If that doesn't reach them, call again. This happens right after hTox has started."""
        self.rang = 0.0
        self.ringing = video

    def hang_up(self) -> None:
        self.wishes.append(self.end)

    def begin(self, start: Callable[..., bool], friend: int, video: bool) -> None:
        """Call a friend or answer their call."""
        self.in_call = start(self.av, ctypes.c_uint32(friend), SOUND_RATE, VIDEO_RATE if video else 0, None)
        self.sends_video = video

    def end(self) -> None:
        self.ringing = None
        self.lib.toxav_call_control(self.av, ctypes.c_uint32(self.friend), CANCEL, None)
        # Tox only tells us when the other side hangs up.
        self.in_call = False

    def called(self, _av: int, friend: int, _sound: bool, video: bool, _data: object) -> None:
        self.friend = friend
        self.waiting = (time.monotonic() + self.patience, friend, video)

    def changed(self, _av: int, _friend: int, state: int, _data: object) -> None:
        self.in_call = not state & (FAILED | FINISHED)
        if not self.in_call:
            self.waiting = None
        if state != FAILED:
            self.ringing = None

    def heard(self, _av: int, friend: int, samples: "ctypes._Pointer[ctypes.c_int16]", count: int, channels: int, rate: int,
              _data: object) -> None:
        self.sounds += 1
        if self.first < 0:
            self.first = time.monotonic() - self.answered
        self.loudest = max(self.loudest, *map(abs, samples[:count * channels]))
        self.lib.toxav_audio_send_frame(self.av, ctypes.c_uint32(friend), samples, ctypes.c_size_t(count),
                                        ctypes.c_uint8(channels), ctypes.c_uint32(rate), None)

    def saw(self, _av: int, friend: int, width: int, height: int, y: object, u: object, v: object, y_line: int, u_line: int,
            v_line: int, _data: object) -> None:
        self.pictures += 1
        self.picture_size = (width, height)
        if not self.sends_video:
            self.lib.toxav_video_set_bit_rate(self.av, ctypes.c_uint32(friend), VIDEO_RATE, None)
            self.sends_video = True
        # Tox wants the lines without anything between them.
        planes = [b"".join(ctypes.string_at(ctypes.addressof(plane.contents) + i * line, size) for i in range(lines))  # type: ignore[attr-defined]
                  for plane, line, size, lines in ((y, y_line, width, height), (u, u_line, width // 2, height // 2),
                                                   (v, v_line, width // 2, height // 2))]
        self.lib.toxav_video_send_frame(self.av, ctypes.c_uint32(friend), ctypes.c_uint16(width), ctypes.c_uint16(height),
                                        *planes, None)

    # ---- Another client ----

    def locked_profile(self, name: str, password: str, friends: int) -> bytes:
        """Return the encrypted .tox file of a new profile, like qTox writes it. Nobody has the keys of the friends."""
        tox = ctypes.c_void_p(self.lib.tox_new(None, None))
        self.lib.tox_self_set_name(tox, name.encode(), ctypes.c_size_t(len(name.encode())), None)
        for _ in range(friends):
            # A public key never has the last bit.
            self.lib.tox_friend_add_norequest(tox, os.urandom(31) + bytes([os.urandom(1)[0] & 127]), None)
        self.lib.tox_get_savedata_size.restype = ctypes.c_size_t
        plain = (ctypes.c_uint8 * self.lib.tox_get_savedata_size(tox))()
        # toxcore 0.3 also wants the size. Older ones don't look at it.
        get = getattr(self.lib, "tox_get_savedata_0_3", None) or self.lib.tox_get_savedata
        get(tox, plain, ctypes.c_size_t(len(plain)), None)
        self.lib.tox_kill(tox)
        locked = (ctypes.c_uint8 * (len(plain) + self.lib.tox_pass_encryption_extra_length()))()
        secret = password.encode()
        self.lib.tox_pass_encrypt.restype = ctypes.c_bool
        if not self.lib.tox_pass_encrypt(plain, ctypes.c_size_t(len(plain)), secret, ctypes.c_size_t(len(secret)), locked, None):
            raise RuntimeError("the profile can't be encrypted")
        return bytes(locked)

    def close(self) -> None:
        self.stopped.set()
        self.thread.join(5)
