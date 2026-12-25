#!/usr/bin/env python3
"""Use hTox like a person would.

  htox.py [--system android|ios] [--port PORT] --app APP [--old APP] (--toxcore LIBRARY | --bot NAME:TOX_ID)
          [--home TOXXI] --out DIR PART...

The parts are chat, files, move, apps, calls, texts, typing, relay, family, people, rules, options, crowd, pages, life, away, notices,
network, moves, numbers, starts, night, which takes 6 hours, update, which needs an --old version, toxxi, which needs one as --home, and btox, which
needs bTox as the APP.
They run one after the other on the same phone, each with a new hTox. Pictures, logs and report.txt go to DIR. The exit code is
the number of failed checks.
"""

import argparse
import contextlib
import base64
import os
import re
import statistics
import signal
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
import zlib
from collections.abc import Callable
from pathlib import Path

from echobot import NORMAL, EchoBot
from phone import Android, Headset, IPhone, Node, Phone
from proxy import Proxy
from toxxi import Toxxi

TOX_ID = r"([0-9A-F]{4}\s){18}[0-9A-F]{4}"
CHAT_ID = r"([0-9A-F]{4}\s){15}[0-9A-F]{4}"
# How the pickers call a picture.
PICTURE = "Photo taken|Media item|Photo, |sent.png"
# How Android calls the button that doesn't give a permission. The second one is from Android 11.
REFUSE = "Don.t allow|Deny"
LINK = r"tox:[0-9A-Fa-f]{76}\?pair=\S+"
# The size comes first.
RECEIVED = ".*Received"

# How to get to each page, and a text on it. "Echo" is the echo bot.
PAGES: list[tuple[str, list[str], str]] = [
    ("menu", ["Menu"], "Profiles"),
    ("me", ["Menu", "Profile"], "Name and status"),
    ("new-profile", ["Menu", "Add a profile"], "Create a new profile"),
    ("join-account", ["Menu", "Add a profile", "Join an account"], "Pairing link"),
    ("settings", ["Menu", "Settings"], "Text size"),
    ("backup", ["Menu", "Settings", "Back up profiles"], "Includes chats.*"),
    ("proxy", ["Menu", "Settings", "Proxy"], "Proxy for all profiles"),
    ("debug", ["Menu", "Settings", "Debug"], "Database version.*"),
    ("add", ["Add a friend or group"], "Their Tox ID"),
    ("calls", ["Calls"], "No calls yet"),
    ("chat", ["Echo"], "hello"),
    ("friend", ["Echo", "About Echo"], "Nickname"),
    ("group", ["Haskell"], "Welcome"),
    ("group-info", ["Haskell", "About the group"], "Topic"),
]
# These don't scroll down to more of the page.
SHORT = ("menu", "chat", "group")

# A GIF of two pictures, red and blue.
MOVING = base64.b64decode(
    "R0lGODlhYABgAIEAANAwMAAAAAAAAAAAACH/C05FVFNDQVBFMi4wAwEAAAAh+QQAKAAAACwAAAAAYABgAAAInAABCBxIsKDBgwgTKlzIsKHDhxAjSpxIsaLF"
    "ixgzatzIsaPHjyBDihxJsqTJkyhTqlzJsqXLlzBjypxJs6bNmzhz6tzJs6fPn0CDCh1KtKjRo0iTKl3KtKnTp1CjSp1KtarVq1izat3KtavXr2DDih1LtqzZ"
    "s2jTql3Ltq3bt3Djyp1Lt67du3jz6t3Lt6/fv4ADCx5MuLDhwyQDAgAh+QQBKAABACwAAAAAYABgAIEwUNAAAAAAAAAAAAAInAABCBxIsKDBgwgTKlzIsKHD"
    "hxAjSpxIsaLFixgzatzIsaPHjyBDihxJsqTJkyhTqlzJsqXLlzBjypxJs6bNmzhz6tzJs6fPn0CDCh1KtKjRo0iTKl3KtKnTp1CjSp1KtarVq1izat3KtavX"
    "r2DDih1LtqzZs2jTql3Ltq3bt3Djyp1Lt67du3jz6t3Lt6/fv4ADCx5MuLDhwyQDAgA7")

# What people really write.
TEXTS = [
    ("an emoji", "\U0001f44d"),
    ("emoji of several parts", "\U0001f469\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466 \U0001f3f3\ufe0f\u200d\U0001f308 \U0001f44d\U0001f3fd \U0001f1eb\U0001f1f7"),
    ("a text with emoji", "Nice work \U0001f44d\U0001f3fd see you at 8 \U0001f389"),
    ("Hebrew", "\u05e9\u05dc\u05d5\u05dd! \u05de\u05d4 \u05e9\u05dc\u05d5\u05de\u05da \u05d4\u05d9\u05d5\u05dd?"),
    ("Arabic with a number", "\u0646\u0644\u062a\u0642\u064a \u0627\u0644\u0633\u0627\u0639\u0629 8 \u063a\u062f\u064b\u0627 \u0639\u0646\u062f \u0627\u0644\u0645\u062d\u0637\u0629"),
    ("Chinese", "\u4f60\u597d\uff01\u4eca\u5929\u7684\u5929\u6c14\u600e\u4e48\u6837\uff1f\u6211\u4eec\u53bb\u516c\u56ed\u6563\u6b65\u5427\u3002"),
    ("Japanese", "\u3042\u308a\u304c\u3068\u3046\u3054\u3056\u3044\u307e\u3059\u3002\u307e\u305f\u660e\u65e5\uff01"),
    ("Thai", "\u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35\u0e04\u0e23\u0e31\u0e1a \u0e27\u0e31\u0e19\u0e19\u0e35\u0e49\u0e2d\u0e32\u0e01\u0e32\u0e28\u0e14\u0e35\u0e21\u0e32\u0e01"),
    ("Hindi", "\u0928\u092e\u0938\u094d\u0924\u0947! \u0906\u092a \u0915\u0948\u0938\u0947 \u0939\u0948\u0902?"),
    ("many accents", "Z\u0337\u0322\u031ba\u0334\u0327l\u0336\u0328g\u0335o\u0338 \u0334t\u0335e\u0338x\u0337t\u0336"),
    ("other letters", "\U0001d4d7\U0001d4ee\U0001d4f5\U0001d4f5\U0001d4f8 \U0001d568\U0001d560\U0001d563\U0001d55d\U0001d555"),
    ("an endless word", "Donaudampfschifffahrt" * 12),
    ("a long link", "https://example.org/" + "a-very-long-path/" * 12),
    ("many lines", "\n".join(f"{i}. line" for i in range(1, 26))),
    ("empty lines", "first\n\n\nlast"),
    ("a long text", " ".join(f"This is sentence {i} of a long text." for i in range(1, 36))),
    ("a zero byte", "before\0after"),
]


def readable(text: str) -> str:
    """Leave out what screen readers skip, such as the joints of an emoji. hTox shows a zero byte as \\0."""
    return "".join(c for c in text.replace("\0", "\\0") if unicodedata.category(c) != "Cf" and not c.isspace())


def paint(picture: Path, half: int = 300, turn: int = 0) -> None:
    """Make a picture of four squares, so that we can see later whether it's complete and the right way up."""
    colours = [b"\xd0\x30\x30", b"\x30\x90\x30", b"\x30\x50\xd0", b"\xf0\xc0\x20"]
    red, green, blue, yellow = colours[turn:] + colours[:turn]
    lines = (b"\0" + red * half + green * half) * half + (b"\0" + blue * half + yellow * half) * half

    picture.write_bytes(png(2 * half, 8, 2, zlib.compress(lines)))


def png(side: int, bits: int, kind: int, data: bytes) -> bytes:
    """Return a square PNG with these compressed lines. The kind is 0 for grey and 2 for red, green and blue."""
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    size = struct.pack(">IIBBBBB", side, side, bits, kind, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", size) + chunk(b"IDAT", data) + chunk(b"IEND", b"")


def bomb(side: int = 40000) -> bytes:
    """Return a white picture that is small as a file, but takes gigabytes as pixels."""
    packer = zlib.compressobj(9)
    row = b"\0" + b"\xff" * (side // 8)
    data = b"".join(packer.compress(row) for _ in range(side)) + packer.flush()
    return png(side, 1, 0, data)


def odd_files(picture: bytes) -> list[tuple[str | bytes, bytes, str | None]]:
    """Return files that any friend could send to annoy us, or by accident, and the name that the chat must show for them.
    Without a name, it must show a picture."""
    return [
        ("half.png", picture[:len(picture) // 2], None),
        ("noise.jpg", os.urandom(3000), "noise.jpg"),
        ("bomb.png", bomb(), "bomb.png"),
        ("empty.txt", b"", "empty.txt"),
        ("empty.png", b"", "empty.png"),
        ("moving.gif", MOVING, None),
        ("small.webp", base64.b64decode("UklGRiQAAABXRUJQVlA4TBcAAAAvX8AXAAdQyMIUpv9hABLC//1SRP9TPwA="), None),
        ("../../../../../../outside.txt", b"outside", ".*outside.txt"),
        ("a-very-long-name-" * 14 + ".txt", b"long", "a-very-long-name-.*"),
        ("two\nlines.txt", b"lines", "two lines.txt"),
        # This shows as "exe.png" if we don't look at it.
        ("\u202egnp.exe", b"MZ", "gnp.exe"),
        ("\U0001f389 party \U0001f389.txt", b"party", ".* party .*.txt"),
        (b"\xff\xfe\x80.bin", b"no text", ".*.bin"),
        (b"", b"no name", "file"),
    ]


class Walk:
    def __init__(self, phone: Phone, bot: tuple[str, str], old: Path | None = None, echo: EchoBot | None = None,
                 home: Path | None = None) -> None:
        self.p = phone
        self.bot, self.bot_id = bot
        self.old = old
        # The bot itself, if it's ours.
        self.echo = echo
        # A toxxi to link hTox to.
        self.home = home

    # ---- What a user does often ----

    def start(self, wait: float = 90) -> None:
        """Open hTox after ending its process."""
        self.p.stop()
        self.p.open()
        seen = self.p.find("Menu|Try again", wait)
        ok = self.p.check("hTox opens and shows its chats", seen is not None and seen.text == "Menu")
        # Go on after an error, so that we see the rest too.
        if not ok and not (self.p.count("Try again") > 0 and self.p.tap("Try again") and self.p.shows("Menu", wait)):
            # Without hTox, everything else would fail as well. The log still says why now.
            raise RuntimeError("hTox isn't open")

    def to_chats(self) -> bool:
        for _ in range(7):
            # The chats are also there behind the open menu.
            if self.p.until(lambda: self.p.count("Menu") > 0 and self.p.count("Close menu") == 0, 1.5):
                return True
            if self.p.texts():
                self.p.back()
            else:
                # hTox showed the chats right before our last Back, so we left it.
                self.p.open()
        # After changing the network, hTox starts again. On a busy Mac, reading the key takes long.
        return self.p.check("Back leads to the chats", self.p.shows("Menu", 40))

    def online(self, timeout: float = 180) -> bool:
        begin = time.monotonic()
        ok = self.p.shows("Online.*", timeout)
        return self.p.check("the profile gets online", ok, f"after {time.monotonic() - begin:.0f} s")

    def profiles(self, name: str) -> list[Node]:
        """Open the menu and find the profiles with this name. A linked device comes after its home."""
        self.p.tap("Menu")
        self.p.check("the menu opens", self.p.wait_for("Close menu", "Menu"))
        nodes = self.p.nodes()
        texts = [node.text for node in nodes]
        if "Profiles" not in texts or "Add a profile" not in texts:
            return []
        # The chats behind the menu are in the list as well, before or after it.
        return [node for node in nodes[texts.index("Profiles"):texts.index("Add a profile")] if node.text == name]

    def switch(self, name: str, device: bool = False) -> bool:
        rows = self.profiles(name)
        if not self.p.check(f"the menu shows {name}", bool(rows)):
            return False
        self.p.tap_at(rows[-1 if device else 0].at, 4)
        return True

    def rename(self, before: str, after: str) -> None:
        if self.p.taps("Menu", "Profile") and self.p.type_into(re.escape(before), after, clear=len(before)):
            self.p.hide_keyboard()
            self.p.tap_far("Save")
            self.to_chats()
            self.p.check(f"the profile is called {after}", self.p.shows(after))
        self.to_chats()

    def own_id(self) -> str:
        """Read our Tox ID on the page of the profile."""
        node = self.p.seek(TOX_ID) if self.p.taps("Menu", "Profile") else None
        self.p.check("the profile shows its Tox ID", node is not None)
        self.to_chats()
        return re.sub(r"\s", "", node.text) if node else ""

    def add_friend(self, tox_id: str) -> bool:
        if not (self.p.tap("Add a friend or group") and self.p.type_into("Tox ID", tox_id)):
            return False
        self.p.hide_keyboard()
        return self.p.tap_far("Send friend request")

    def add_bot(self) -> bool:
        if not self.add_friend(self.bot_id):
            return False
        begin = time.monotonic()
        ok = self.p.shows(self.bot, 300)
        return self.p.check("the echo bot accepts us", ok, f"after {time.monotonic() - begin:.0f} s" + (self.echo.about() if self.echo and not ok else ""))

    def new_group(self, name: str) -> bool:
        if not (self.p.tap("Add a friend or group") and self.p.type_into("Name", name)):
            return False
        self.p.hide_keyboard()
        return self.p.tap_far("Start") and self.p.check(f"the group {name} opens", self.p.shows("About the group"))

    def say(self, text: str) -> bool:
        return self.p.type_into("Message", text) and self.p.tap("Send")

    def answered(self, text: str, timeout: float = 90) -> bool:
        """Wait until the echo bot has repeated a message."""
        # Some keyboards start our texts with a capital letter.
        ok = self.p.until(lambda: self.p.count("(?i)" + re.escape(text)) >= 2, timeout)
        return self.p.check(f"the echo bot answers {text!r}", ok)

    # ---- Two profiles, a linked device and a group, all on this phone ----

    def make_friends(self) -> None:
        self.start()
        self.online()
        self.rename("Tox User", "Alma")
        alma = self.own_id()
        self.p.taps("Menu", "Add a profile", "Create a new profile")
        self.to_chats()
        self.rename("Tox User", "Berta")
        self.online()
        self.add_friend(alma)
        self.p.shot("request-sent")
        self.to_chats()
        self.switch("Alma")
        if self.p.check("the friend request arrives", self.p.shows("Friend request", 180)):
            self.p.shot("request")
            self.p.tap("Accept")
            self.p.check("the new friend is in the list", self.p.shows("Berta", 120))
            self.p.tap("Berta")
            self.say("Hi Berta")
            self.p.hide_keyboard()
        self.to_chats()
        self.switch("Berta")
        self.p.check("Berta sees the message in the list", self.p.shows("Hi Berta", 120))
        self.p.shot("message-in-the-list")
        self.p.tap("Alma")
        self.p.check("Berta sees the message in the chat", self.p.shows("Hi Berta"))
        self.say("Hello Alma")
        self.p.hide_keyboard()
        self.to_chats()
        self.switch("Alma")
        self.p.check("Alma gets the answer", self.p.shows("Hello Alma", 120))

    def make_group(self, patient: bool = False) -> None:
        """Alma founds a group and invites Berta, who writes at once, or waits until she's in it."""
        if not self.new_group("Haskell"):
            return
        self.say("Welcome")
        self.p.hide_keyboard()
        if self.p.tap("About the group"):
            self.p.type_into("Topic", "All about types")
            self.p.hide_keyboard()
            self.p.tap_far("Set the topic")
            if self.p.tap_far("Invite friends"):
                self.p.shot("invite-friends")
                self.p.tap("Berta")
        self.to_chats()
        self.switch("Berta")
        if self.p.check("the invite arrives", self.p.shows("Join", 120)):
            self.p.shot("invite")
            self.p.taps("Join", "Join")
            if self.p.check("Berta is in the group", self.p.shows("2 people" if patient else "Message", 120)):
                self.say("Thanks for the invite")
                self.p.hide_keyboard()
        self.to_chats()
        self.switch("Alma")
        self.p.tap("Haskell")
        self.p.check("Alma sees Berta's message in the group", self.p.shows("Thanks for the invite", 120))
        self.p.check("the group says who set the topic", self.p.count("You set the topic.*") > 0)
        self.p.shot("group")
        self.to_chats()

    def make_device(self) -> None:
        """Link a new profile to Alma's."""
        self.p.taps("Menu", "Profile")
        self.p.tap_far("Add a device")
        link = self.p.seek(LINK)
        self.p.shot("pairing")
        self.to_chats()
        if not self.p.check("the page shows a pairing link", link is not None) or link is None:
            return
        if self.p.taps("Menu", "Add a profile", "Join an account") and self.p.type_into("Link", link.text):
            self.p.hide_keyboard()
            self.p.shot("join-account")
            self.p.tap("Join")
            begin = time.monotonic()
            ok = self.p.shows("Berta", 240)
            self.p.check("the linked device gets the chats", ok, f"after {time.monotonic() - begin:.0f} s")
            self.p.check("the linked device has the group", self.p.shows("Haskell", 60))
            self.p.shot("linked-device")
            if ok and self.p.tap("Berta"):
                self.p.check("the linked device has the old messages",
                             self.p.shows("Hello Alma", 60) and self.p.shows("Hi Berta", 5))
                self.say("From the linked device")
                self.p.hide_keyboard()
                self.p.shot("linked-chat")
        self.to_chats()
        self.switch("Berta")
        self.p.check("Berta gets the message of the linked device", self.p.shows("From the linked device", 120))

    def remove_device(self) -> None:
        """Alma's home stops sharing with the linked device."""
        self.switch("Alma")
        self.p.taps("Menu", "Profile")
        if self.p.tap_far("Remove device"):
            self.p.shot("remove-device")
            self.p.tap("Remove")
            self.p.check("the home has no other device then", self.p.until(lambda: self.p.count("Remove device") == 0, 20))
        self.to_chats()
        self.switch("Alma", device=True)
        self.p.check("the device waits for its home then", self.p.shows("Connecting to hTox on .*", 60))
        self.p.check("but still has its chats", self.p.shows("Berta") and self.p.shows("Haskell"))
        self.p.shot("removed-device")
        self.to_chats()

    def family_is_complete(self, when: str) -> None:
        """Check that everything from the functions above is there and still works."""
        self.switch("Berta")
        for name in ("Alma", "Haskell"):
            self.p.check(f"Berta still has {name} {when}", self.p.shows(name, 30))
        self.p.tap("Alma")
        for text in ("Hi Berta", "Hello Alma", "From the linked device"):
            self.p.check(f"Berta still has {text!r} {when}", self.p.shows(text))
        self.p.shot("berta-alma")
        self.to_chats()
        self.p.tap("Haskell")
        self.p.check(f"Berta still has the messages of the group {when}", self.p.shows("Thanks for the invite"))
        self.p.check(f"Berta can write in the group {when}", self.p.shows("Message", 120))
        self.say("Still here")
        self.p.hide_keyboard()
        self.p.shot("berta-group")
        self.to_chats()
        for who, device in (("the home", False), ("the linked device", True)):
            self.switch("Alma", device)
            self.p.tap("Haskell")
            self.p.check(f"{who} gets a new message in the group {when}", self.p.shows("Still here", 180))
            self.p.shot("group-" + who.replace(" ", "-"))
            self.to_chats()
            self.p.tap("Berta")
            self.p.check(f"{who} still has the messages {when}", self.p.shows("Hello Alma", 30))
            self.say(f"New from {who}")
            self.p.hide_keyboard()
            self.to_chats()
        self.switch("Berta")
        self.p.tap("Alma")
        for who in ("the home", "the linked device"):
            self.p.check(f"Berta gets a new message from {who} {when}", self.p.shows(f"New from {who}", 180))
        self.p.shot("berta-end")
        self.to_chats()

    def send_picture(self) -> None:
        """Alma sends a picture to Berta."""
        picture = self.p.out / "sent.png"
        paint(picture)
        self.p.add_picture(picture)
        self.switch("Alma")
        if self.p.taps("Berta", "Attach", "Gallery") and self.choose(PICTURE):
            self.p.check("the picture is above the message field", self.p.shows("Remove", 30))
            self.p.shot("picture-staged")
            self.p.tap("Send")
            time.sleep(10)
            self.p.shot("picture-sent")
        self.to_chats()
        self.switch("Berta")
        self.p.shot("picture-in-the-list")
        self.p.tap("Alma")
        if self.p.shows("Accept", 10):
            self.p.tap("Accept")
        ok = self.p.until(lambda: self.p.count(r".*(Waiting|Offered|%).*") == 0, 60)
        self.p.check("the picture arrives", ok)
        self.p.shot("picture-received")
        self.to_chats()

    def share_in_group(self) -> None:
        """Alma shares the picture with the group. Berta gets it on request."""
        self.switch("Alma")
        if self.p.taps("Haskell", "Attach", "Gallery") and self.choose(PICTURE):
            self.p.check("the picture is above the message field of the group", self.p.shows("Remove", 30))
            self.p.shot("group-picture-staged")
            self.p.tap("Send")
            self.p.check("it's gone from there after sending", self.p.until(lambda: self.p.count("Remove") == 0, 20))
            self.p.shot("group-picture-sent")
        self.to_chats()
        self.switch("Berta")
        self.p.tap("Haskell")
        if self.p.check("Berta can download the picture", self.p.shows("Download", 120)):
            self.p.tap("Download")
            ok = self.p.until(lambda: self.p.count(r"Download|.*(Offered|%).*") == 0, 120)
            self.p.check("the picture of the group arrives", ok)
            self.p.shot("group-picture-received")
        self.to_chats()

    def whisper(self) -> None:
        """Alma writes to Berta in the group, so that only Berta sees it. Files would go to everyone."""
        self.switch("Alma")
        if self.p.taps("Haskell", "About the group") and self.p.tap_far("Berta") and self.p.tap("Message privately"):
            self.p.check("the bar says who gets the message", self.p.shows("Only to Berta"))
            self.p.check("we can't attach anything to a private message", self.p.count("Attach") == 0)
            self.say("psst")
            self.p.hide_keyboard()
            self.p.shot("private-message-sent")
            self.p.tap("Write to everyone")
            self.p.check("we can attach something for everyone", self.p.shows("Attach"))
        self.to_chats()
        self.switch("Berta")
        self.p.tap("Haskell")
        self.p.check("Berta gets the private message", self.p.shows("psst", 60) and self.p.count("Privately from Alma") > 0)
        self.p.shot("private-message")
        self.to_chats()

    def system_shows(self, pattern: str, timeout: float = 20) -> Node | None:
        """Wait for a text in a dialog of the system. That's another app on Android, but a part of ours on iPhones."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            node = next((node for node in self.p.others() + self.p.nodes() if re.match(pattern, node.text)), None)
            if node:
                return node
            time.sleep(1)
        return None

    def choose(self, pattern: str) -> bool:
        """Choose a file or a picture in the system's dialog."""
        found = self.system_shows(pattern, 25 if isinstance(self.p, IPhone) or pattern == PICTURE else 8)
        # It may only show recent files first.
        for place in ("Browse$", "On My iPhone$", "Show roots$", "Downloads$"):
            folder = None if found else self.system_shows(place, 1)
            if folder:
                self.p.tap_at(folder.at, 3)
                found = self.system_shows(pattern, 5)
        self.p.shot("picker")
        if not self.p.check(f"the system shows {pattern!r}", found is not None) or not found:
            return False
        if isinstance(self.p, Android):
            self.p.touch(found.at)
            time.sleep(3)
        for _ in range(4):
            if not isinstance(self.p, Android):
                self.p.tap_at(found.at, 3)
            done = self.system_shows(r"(Add|Done|Select|Add \(1\)|Open)$", 1)
            if done and not self.p.look("Remove"):
                self.p.tap_at(done.at, 3)
            # GitHub's simulators sometimes lose a tap. This is a part of the picker for photos.
            if not self.p.look("Collections"):
                break
        return True

    def save_file(self, what: str) -> None:
        """Say yes when the system asks where to save a file."""
        save = self.system_shows("(?i)save$")
        self.p.shot("saving")
        if self.p.check(f"the system asks where to save {what}", save is not None) and save:
            self.p.tap_at(save.at, 0)
            if isinstance(self.p, Android):
                self.p.check(f"hTox says that it saved {what}", self.p.shows("Saved", 60))
            else:
                # GitHub's simulators sometimes lose a tap. And there may be a file with this name from another part.
                for _ in range(3):
                    if not self.p.tap_other("Replace|Save", 4):
                        break
        self.p.shot("saved")
        time.sleep(3)

    def open_file(self, text: str, name: str) -> None:
        self.p.tap(text)
        self.p.shot("opening-file")
        if isinstance(self.p, Android):
            self.p.check("another app opens the file", self.p.until(lambda: len(self.p.others()) > 0, 20))
            self.p.shot("opened-file")
            for _ in range(3):
                if self.p.others():
                    self.p.back()
        else:
            # iOS leaves out the ending.
            self.p.check("iOS shows the file under its name", self.p.shows(name, 20))
            self.p.shot("opened-file")
            self.p.tap("(?i)done|close")
        self.p.check("we're back in the chat", self.p.shows("Message"))

    def leave_group(self) -> None:
        """Berta founds a second group, leaves it and deletes it."""
        if self.new_group("Short"):
            self.say("soon gone")
            self.p.hide_keyboard()
        self.to_chats()
        if self.p.hold("Short"):
            self.p.shot("group-menu")
            self.p.tap("Leave group")
            self.p.shot("leave-question")
            self.p.tap("Leave")
            self.p.check("the chat of the left group stays", self.p.shows("Short"))
        if self.p.hold("Short") and self.p.tap("Delete chat"):
            self.p.tap("Delete")
            self.p.check("the deleted chat is gone", self.p.until(lambda: self.p.count("Short") == 0, 15))

    # ---- The parts ----

    def family(self) -> None:
        self.make_friends()
        self.make_group()
        self.make_device()
        self.send_picture()
        self.share_in_group()
        self.whisper()
        self.leave_group()
        self.start()
        self.family_is_complete("after a restart")
        self.remove_device()

    def people(self) -> None:
        """A friendship from the first request, which Alma declines, until she removes Berta and changes her mind."""
        phone = self.p
        self.start()
        self.online()
        self.rename("Tox User", "Alma")
        alma = self.own_id()
        phone.taps("Menu", "Add a profile", "Create a new profile")
        self.to_chats()
        self.rename("Tox User", "Berta")
        berta = self.own_id()
        if phone.taps("Menu", "Profile"):
            phone.type_into("Toxing on Haskell", "On a hike", clear=len("Toxing on Haskell"))
            phone.hide_keyboard()
            phone.tap_far("Save")
            phone.tap_far("Away")
            phone.shot("away")
        self.to_chats()
        self.online()
        self.add_friend(alma)
        self.to_chats()
        phone.check("the list says that we asked", phone.shows("Friend request sent"))
        self.switch("Alma")
        if not phone.check("the friend request arrives", phone.shows("Friend request", 180)):
            return
        phone.tap("Decline")
        phone.check("the declined request is gone", phone.until(lambda: phone.count("Friend request") == 0, 15))
        # Tox gives us one request of each person until it starts again.
        self.start()
        self.switch("Alma")
        self.online()
        phone.check("it doesn't come back", not phone.shows("Friend request", 40))
        self.switch("Berta")
        if phone.hold("Friend request sent") and phone.taps("Remove friend", "Delete chat"):
            phone.check("the list is empty again", phone.shows("No chats yet"))
        phone.tap("Add a friend or group")
        phone.type_into("Tox ID", alma)
        phone.hide_keyboard()
        phone.type_into(r"Message \(optional\)", "We met at the chess club")
        phone.hide_keyboard()
        phone.tap_far("Send friend request")
        self.to_chats()
        self.start()
        self.switch("Alma")
        phone.check("a request with other words arrives", phone.shows("We met at the chess club", 180))
        phone.shot("second-request")
        phone.tap("Accept")
        phone.check("the new friend is in the list", phone.shows("Berta", 120))

        phone.tap("Berta")
        phone.check("the chat shows what Berta says about herself", phone.shows("On a hike", 60))
        phone.tap("About Berta")
        phone.check("the friend's page says that Berta is away", phone.shows("Away", 30))
        phone.type_into("Only you see it", "Bee")
        phone.hide_keyboard()
        phone.tap_far("Save")
        phone.check("the page still has Berta's own name", phone.seek("Calls themselves Berta") is not None)
        phone.shot("nickname")
        self.to_chats()
        phone.check("the list shows the name that we chose", phone.shows("Bee") and phone.count("Berta") == 0)
        phone.taps("Bee", "About Bee")
        # The last one is in the field.
        field = phone.seek("Bee")
        if field:
            phone.tap_at(field.at)
            phone.until(phone.keyboard_shown, 20)
            phone.delete(3)
            phone.hide_keyboard()
            phone.tap_far("Use their name")
        self.to_chats()
        phone.check("the list shows Berta's own name again", phone.shows("Berta"))

        self.switch("Berta")
        phone.tap("Alma")
        self.say("the recipe")
        phone.hide_keyboard()
        self.to_chats()
        self.no_files_without_asking()
        self.switch("Alma")
        self.add_bot()
        self.to_chats()
        phone.tap("Berta")
        # The keyboard may start it with a capital letter.
        if phone.hold("(?i)the recipe") and phone.tap("Forward"):
            phone.check("we choose who gets it", phone.shows("Forward to"))
            phone.shot("forward")
            phone.tap(self.bot)
            self.answered("the recipe")
            phone.shot("forwarded")
        self.to_chats()
        self.refused_file()
        self.other_format()
        self.apart(berta)

    def no_files_without_asking(self) -> None:
        phone = self.p
        phone.taps("Menu", "Settings")
        phone.tap_far("Accept files without asking")
        phone.shot("accept-files")
        phone.tap("Never")
        phone.check("the page says that no file comes without asking", phone.seek("Never") is not None)
        self.to_chats()

    def refused_file(self) -> None:
        """Berta declines Alma's picture, and takes it when Alma sends it again."""
        phone = self.p
        picture = phone.out / "sent.png"
        paint(picture)
        phone.add_picture(picture)
        if not (phone.taps("Berta", "Attach", "Gallery") and self.choose(PICTURE) and phone.shows("Remove", 30) and phone.tap("Send")):
            return
        phone.check("our picture waits", phone.shows(".*Waiting", 30))
        self.to_chats()
        self.switch("Berta")
        phone.tap("Alma")
        if phone.check("Berta is asked about the picture", phone.shows("Decline", 60)):
            phone.shot("asked")
            phone.tap("Decline")
            phone.check("then it says that it wasn't received", phone.shows(".*Not received", 30))
        self.to_chats()
        self.switch("Alma")
        phone.tap("Berta")
        phone.check("Alma sees that it wasn't sent", phone.shows(".*Not sent", 60))
        phone.shot("not-sent")
        phone.tap("Send again")
        self.to_chats()
        self.switch("Berta")
        phone.tap("Alma")
        if phone.check("Berta is asked again", phone.shows("Accept", 60)):
            phone.tap("Accept")
            phone.check("now the picture arrives", phone.until(lambda: phone.count(r".*(Offered|%).*") == 0, 60))
            phone.shot("taken")
        self.to_chats()

    def other_format(self) -> None:
        """Alma sends a picture as QOI, which hTox decodes by itself."""
        phone = self.p
        self.switch("Alma")
        phone.taps("Berta", "About Berta")
        phone.tap_far("Send pictures")
        phone.tap("As QOI")
        phone.check("the page says how pictures go out", phone.seek("As QOI") is not None)
        self.to_chats()
        if phone.taps("Berta", "Attach", "Gallery") and self.choose(PICTURE) and phone.shows("Remove", 30):
            phone.shot("qoi-staged")
            phone.tap("Send")
        self.to_chats()
        self.switch("Berta")
        phone.tap("Alma")
        if phone.check("Berta is asked about the other picture", phone.shows("Accept", 60)):
            phone.tap("Accept")
            phone.check("the other picture arrives", phone.until(lambda: phone.count(r".*(Offered|%).*") == 0, 60))
            time.sleep(3)
            phone.shot("qoi-taken")
        self.to_chats()

    def apart(self, berta: str) -> None:
        """Alma removes Berta, but keeps the chat, and adds her again."""
        phone = self.p
        self.switch("Alma")
        if phone.hold("Berta") and phone.tap("Remove friend"):
            phone.shot("remove-question")
            phone.tap("Keep chat")
            phone.check("the removed friend isn't in the list", phone.until(lambda: phone.count("Berta") == 0, 15))
        self.add_friend(berta)
        phone.check("the old chat is back", phone.seek("(?i)the recipe") is not None)
        # We can only call friends who are online.
        phone.check("they are friends again", phone.shows("Call", 180))
        self.say("Welcome back")
        phone.hide_keyboard()
        phone.shot("friends-again")
        self.to_chats()
        self.switch("Berta")
        phone.check("Berta gets a message from Alma", phone.shows("Welcome back", 120))
        self.to_chats()

    def rules(self) -> None:
        """Alma founds a public group, which Berta joins with its ID, and decides who may do what there."""
        self.make_friends()
        phone = self.p
        phone.tap("Add a friend or group")
        phone.type_into("Name", "Open house")
        phone.hide_keyboard()
        phone.tap_far("Public group")
        phone.shot("public-group")
        phone.tap_far("Start")
        if not phone.check("the public group opens", phone.shows("About the group")):
            return
        self.say("Come in")
        phone.hide_keyboard()
        phone.tap("About the group")
        phone.check("its page says that it's public", phone.shows("Public group"))
        shown = phone.seek(CHAT_ID)
        phone.shot("chat-id")
        self.to_chats()
        if not phone.check("its page shows the chat ID", shown is not None) or not shown:
            return
        chat_id = re.sub(r"\s", "", shown.text)
        self.switch("Berta")
        self.join_with(chat_id)
        phone.check("Berta joins with the chat ID", phone.shows("2 people", 240))
        self.say("What a nice place")
        phone.hide_keyboard()
        self.to_chats()
        self.switch("Alma")
        phone.tap("Open house")
        phone.check("Alma sees Berta's message", phone.shows("What a nice place", 60))

        phone.tap("About the group")
        phone.tap_far("Who can speak")
        phone.shot("who-can-speak")
        phone.tap("Moderators")
        phone.check("the page says that only moderators can speak", phone.seek("Moderators") is not None)
        self.berta_may_write("Only moderators can write in this group.")
        self.about_berta("Make moderator", "Moderator")
        self.berta_may_write(None)
        self.about_berta("Make observer", "Can only read")
        self.berta_may_write("You can only read in this group.")
        phone.tap("About the group")
        phone.tap_far("Who can speak")
        phone.tap("Everyone except observers")
        self.about_berta("Make member", None)
        self.berta_may_write(None)
        self.paused_download()

        phone.tap("About the group")
        phone.tap_far("Lock the topic")
        self.to_chats()
        self.switch("Berta")
        phone.taps("Open house", "About the group")
        if phone.check("Berta can set the topic without a lock", phone.shows("Set the topic", 30)):
            phone.type_into("Topic", "Tea at five")
            phone.hide_keyboard()
            phone.tap_far("Set the topic")
        self.to_chats()
        self.switch("Alma")
        phone.tap("Open house")
        phone.check("Alma sees who set the topic", phone.shows("Berta set the topic.*", 60))

        # Berta leaves, and needs the password to come back.
        phone.tap("About the group")
        phone.type_into(r"Password \(empty for none\)", "sesame")
        phone.hide_keyboard()
        phone.shot("group-settings")
        phone.tap_far("Save")
        self.to_chats()
        phone.tap("Open house")
        self.share_noise("rain")
        self.to_chats()
        self.switch("Berta")
        phone.tap("Open house")
        if phone.check("Berta can download another file", phone.shows("Download", 180)):
            phone.tap("Download")
        self.to_chats()
        if phone.hold("Open house") and phone.tap("Leave group"):
            phone.check("the question says how to come back", phone.shows(".*the chat ID.*"))
            phone.shot("leave-public-group")
            phone.tap("Leave")
        phone.tap("Open house")
        phone.check("a download stops when Berta leaves", phone.shows(".*rain.*", 15) and not phone.look("Pause") and not phone.look("Download"))
        phone.shot("left-group")
        self.to_chats()
        self.join_with(chat_id, "wrong")
        phone.check("a wrong password is refused", phone.shows("Couldn't join: wrong password", 120))
        phone.shot("wrong-password")
        phone.type_into("Password", "sesame")
        phone.hide_keyboard()
        phone.tap_far("Join")
        phone.check("the right one leads back into the group", phone.shows("2 people", 120))
        # A few seconds later, hTox asks Alma for the history. That has Berta's own messages as well.
        time.sleep(15)
        phone.check("no message is there twice", phone.count("What a nice place") <= 1 and phone.count("After .* pictures") <= 2)
        phone.shot("joined-again")
        if isinstance(phone, Android):
            phone.autofill()
        self.to_chats()
        self.about_berta("Remove from group", None)
        self.switch("Berta")
        phone.tap("Open house")
        phone.check("the group says that Berta was removed", phone.shows("You were removed from this group", 60))
        phone.shot("removed")
        self.to_chats()

        self.switch("Alma")
        phone.taps("Open house", "About the group")
        phone.tap_far("Private")
        phone.check("the group is private now", phone.seek("Private group") is not None)
        phone.check("then its page doesn't show the chat ID", phone.seek(CHAT_ID) is None)
        self.to_chats()
        self.conference()

    def share_noise(self, name: str) -> None:
        """Share a file that takes a while in the open chat. In groups, equal parts of a file only arrive once."""
        phone = self.p
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / f"{name}.bin"
            file.write_bytes(os.urandom(40 << 20))
            phone.add_file(file)
        if phone.taps("Attach", "File") and self.choose(rf"{name}(\.bin)?$"):
            phone.check("the file is above the message field", phone.shows("Remove", 60))
            phone.tap("Send")

    def paused_download(self) -> None:
        """Berta pauses a download from Alma and goes on with it. Alma has the group open before and after that."""
        phone = self.p
        self.share_noise("noise")
        self.to_chats()
        self.switch("Berta")
        phone.tap("Open house")
        if phone.check("Berta can download the file", phone.shows("Download", 180)):
            phone.tap("Download")
            # It may be too fast for us.
            if phone.look("Pause"):
                phone.tap("Pause")
                phone.check("the download is paused", phone.shows(".*Paused", 30))
                phone.shot("paused-download")
                phone.tap("Download")
            phone.shot("download")
            begin = time.monotonic()
            # This can take ten minutes if they only reach each other through relays.
            phone.check("the download gets to its end", phone.shows(RECEIVED, 900), f"after {time.monotonic() - begin:.0f} s")
        self.to_chats()
        self.switch("Alma")
        phone.tap("Open house")

    def border(self, name: str) -> None:
        """Type in a field, and check that the keyboard doesn't cover its lower border."""
        phone = self.p
        if not isinstance(phone, IPhone) or not phone.tap_far(name):
            return
        phone.check(f"{name!r} gets the keyboard", phone.until(phone.keyboard_shown, 20))
        time.sleep(2)
        fields = [node for node in phone.ask("read")["nodes"] if node["field"] and re.fullmatch(name, node["text"])]
        top = phone.ask("keyboard").get("size", [0, 0])[1]
        phone.shot("keyboard")
        if phone.check(f"there is a field {name!r}", bool(fields)):
            # The border is 8 points below the text. In iOS 26, the keyboard's round corners start 16 points above it.
            bottom = fields[0]["at"][1] + fields[0]["size"][1] / 2 + 8
            phone.check(f"the keyboard doesn't cover {name!r}", bottom <= top - 15, f"ends at {bottom:.0f}, the keyboard starts at {top:.0f}")
        phone.hide_keyboard()

    def full(self) -> None:
        """Chat while the storage of the phone is full. hTox can't save anything then."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or echo is None:
            phone.check("this needs Android and our own echo bot", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        warning = "The storage is full.*"
        try:
            phone.note(f"       {phone.fill(True)}")
            # The first messages may still fit into the files of the database.
            for i in range(120):
                echo.tell(f"{i}: " + "a long message " * 85)
                if i % 10 == 9 and phone.count(warning):
                    break
            phone.check("hTox says that the storage is full", phone.shows(warning, 30), f"after {i + 1} messages")
            phone.shot("full")
            self.say("still here")
            self.answered("still here")
            phone.hide_keyboard()
            # hTox only finds out at the end of a small file, but in the middle of a large one. A tiny file would still fit.
            phone.fill(True)
            echo.send_file("small-on-full-storage.txt", b"From the echo bot\n" * 2000)
            lost = phone.until(lambda: phone.count(".*Not received") == 1, 60)
            phone.fill(True)
            echo.send_file("large-on-full-storage.bin", bytes(1 << 20))
            phone.check("hTox says that two files didn't arrive", lost and phone.until(lambda: phone.count(".*Not received") == 2, 60))
            phone.shot("full-files")
            phone.home()
            phone.open()
            # The warning may be gone. Android deletes the caches of other apps when it needs space.
            phone.check("hTox also works after a break", phone.shows("still here", 30))
            phone.shot("full-after-a-break")
        finally:
            phone.note(f"       {phone.fill(False)}")
        phone.check("the warning goes away with some space", phone.until(lambda: phone.count(warning) == 0, 30))
        phone.shot("space-again")
        time.sleep(3)
        phone.kill()
        phone.open()
        phone.check("the chat is there after a restart", phone.shows(re.escape(self.bot), 60))
        phone.tap(self.bot)
        phone.check("hTox has saved the messages", phone.shows("still here", 30))
        phone.shot("space-again-after-a-restart")
        echo.send_file("small-with-space.txt", b"From the echo bot\n" * 10)
        phone.check("a small file arrives again", phone.shows("small-with-space.txt", 60) and phone.shows(RECEIVED, 60))

    def join_with(self, chat_id: str, password: str = "") -> None:
        phone = self.p
        phone.tap("Add a friend or group")
        phone.type_into("Chat ID", chat_id)
        # The keyboard may cover what's below.
        phone.hide_keyboard()
        if password:
            self.border(r"Password \(optional\)")
            phone.type_into(r"Password \(optional\)", password)
            phone.shot("password-with-keyboard")
            phone.hide_keyboard()
        phone.shot("join-public-group")
        phone.tap_far("Join")

    def about_berta(self, action: str, role: str | None) -> None:
        """Alma does something with Berta in the group. Then the list of people shows another role, or none."""
        phone = self.p
        self.to_chats()
        self.switch("Alma")
        phone.taps("Open house", "About the group")
        phone.tap_far("Berta")
        phone.shot("member-menu")
        phone.tap(action)
        phone.check(f"the page shows the result of {action!r}", phone.shows(role, 30) if role else phone.until(
            lambda: phone.count("Moderator|Can only read") == 0, 30))
        self.to_chats()

    def berta_may_write(self, refusal: str | None) -> None:
        """Check whether Berta can write in the group, or sees why not. Afterwards, Alma has the group open."""
        phone = self.p
        self.to_chats()
        self.switch("Berta")
        phone.tap("Open house")
        if refusal:
            phone.check(f"Berta sees {refusal!r}", phone.shows(refusal, 60))
            phone.check("and has no field for a message", phone.count("Message") == 0)
        elif phone.check("Berta can write", phone.shows("Message", 60)):
            text = f"After {phone.shots} pictures"
            self.say(text)
            phone.hide_keyboard()
            self.to_chats()
            self.switch("Alma")
            phone.tap("Open house")
            phone.check("Alma gets Berta's message", phone.shows(text, 60))
        phone.shot("may-write" if refusal is None else "may-not-write")
        if refusal:
            self.to_chats()
            self.switch("Alma")
            phone.tap("Open house")

    def conference(self) -> None:
        """Alma and Berta talk in a conference, which is for apps without groups."""
        phone = self.p
        phone.tap("Add a friend or group")
        phone.type_into("Name", "Old style")
        phone.hide_keyboard()
        phone.tap_far("Conference")
        phone.tap_far("Start")
        if not phone.check("the conference opens", phone.shows("About the group")):
            return
        phone.tap("About the group")
        if phone.tap_far("Invite friends"):
            phone.tap("Berta")
            phone.check("the page says that the invite went out", phone.shows("Invite sent"))
        self.to_chats()
        self.switch("Berta")
        if phone.check("the invite to the conference arrives", phone.shows("Conference invite from Alma", 120)):
            phone.taps("Join", "Join")
            phone.check("Berta is in the conference", phone.shows("2 people", 120))
            self.say("Like in the old days")
            phone.hide_keyboard()
            phone.shot("conference")
        self.to_chats()
        self.switch("Alma")
        phone.tap("Old style")
        phone.check("Alma gets the message in the conference", phone.shows("Like in the old days", 60))
        self.to_chats()

    def options(self) -> None:
        """Change settings that few people need, and check that they do what they say."""
        if self.echo is None:
            self.p.check("this needs our own echo bot", False)
            return
        phone, echo = self.p, self.echo
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        self.to_chats()
        self.rename("Tox User", "Alma")
        tox_id = self.own_id()

        phone.taps("Menu", "Profile")
        phone.tap_far("Copy")
        self.to_chats()
        self.wait_for_the_clipboard()
        phone.tap(self.bot)
        phone.tap("Message")
        phone.until(phone.keyboard_shown, 20)
        phone.paste()
        phone.check("we can paste the copied Tox ID", phone.shows(tox_id))
        phone.delete(len(tox_id))
        phone.hide_keyboard()
        self.to_chats()

        phone.taps("Menu", "Settings")
        phone.tap_far("Accept files without asking")
        phone.tap("16 MB")
        self.to_chats()
        echo.send_file("large.bin", bytes(5 << 20))
        phone.tap(self.bot)
        phone.check("a large file arrives by itself", phone.shows(RECEIVED, 300))
        self.to_chats()

        self.through_proxies()
        self.without_udp()
        self.own_nodes()
        self.from_backup()
        self.from_another_app(echo, 3)

    def through_proxies(self) -> None:
        phone = self.p
        proxy = Proxy()
        for kind in ("SOCKS5", "HTTP"):
            phone.taps("Menu", "Settings")
            phone.tap_far("Proxy")
            phone.tap(kind)
            if kind == "SOCKS5":
                phone.type_into("Host", phone.here)
                phone.hide_keyboard()
                phone.type_into("Port", str(proxy.port))
                phone.hide_keyboard()
            phone.shot(f"{kind}-proxy")
            phone.tap_far("Apply")
            self.to_chats()
            phone.check(f"hTox gets online through a {kind} proxy",
                        phone.until(lambda: kind in proxy.kinds and phone.count("Online via TCP relay") > 0, 180), f"{len(proxy.targets)} relays")
            phone.shot(f"online-through-{kind}")
            before = proxy.bytes
            phone.tap(self.bot)
            self.say(f"through {kind}")
            self.answered(f"through {kind}", 180)
            phone.check("the message went through the proxy", proxy.bytes > before, f"{proxy.bytes - before} bytes")
            phone.hide_keyboard()
            self.to_chats()
        proxy.close()
        phone.check("hTox notices when its proxy is gone", phone.shows("Connecting\u2026", 120))
        phone.check("then it doesn't connect without one", not phone.shows("Online.*", 60))
        phone.shot("proxy-gone")
        proxy = Proxy(proxy.port)
        begin = time.monotonic()
        back = phone.shows("Online via TCP relay", 120)
        phone.check("hTox comes back with its proxy", back, f"after {time.monotonic() - begin:.0f} s")
        phone.tap(self.bot)
        self.say("the proxy is back")
        self.answered("the proxy is back", 180)
        phone.hide_keyboard()
        self.to_chats()
        proxy.close()
        phone.taps("Menu", "Settings")
        phone.tap_far("Proxy")
        phone.taps("None", "Apply")
        self.to_chats()
        self.online()

    def without_udp(self) -> None:
        phone = self.p
        for on in (False, True):
            phone.taps("Menu", "Settings")
            phone.tap_far("UDP")
            self.to_chats()
            way = "with UDP" if on else "without UDP"
            phone.check(f"hTox gets online {way}", phone.shows("Online" if on else "Online via TCP relay", 180))
            phone.tap(self.bot)
            self.say(way)
            self.answered(way, 180)
            phone.hide_keyboard()
            self.to_chats()

    def own_nodes(self) -> None:
        phone = self.p
        phone.taps("Menu", "Settings")
        phone.type_into("Own bootstrap nodes", "nonsense")
        phone.hide_keyboard()
        phone.check("hTox says that a line isn't a node", phone.seek(r"Line 1 isn't host, port and key\.") is not None)
        phone.shot("wrong-node")
        phone.type_into("nonsense", "127.0.0.1 33445 " + "AB" * 32, clear=len("nonsense"))
        phone.hide_keyboard()
        phone.check("another line is fine", phone.count(".*isn't host, port and key.*") == 0)
        phone.shot("own-node")
        phone.tap_far("Save")
        self.to_chats()
        # This node doesn't exist, but there are others.
        self.online()

    def from_backup(self) -> None:
        """Back up the profile, delete it, and restore it."""
        phone = self.p
        phone.taps("Menu", "Settings")
        phone.tap_far("Back up profiles")
        phone.tap("Back up")
        self.save_file("the backup")
        self.to_chats()
        # The last profile can't go.
        phone.taps("Menu", "Add a profile", "Create a new profile")
        self.to_chats()
        self.switch("Alma")
        phone.taps("Menu", "Profile")
        if phone.tap_far("Delete this profile"):
            phone.shot("delete-question")
            phone.tap("Delete")
        time.sleep(3)
        self.to_chats()
        phone.check("the deleted profile is gone", not self.profiles("Alma"))
        self.to_chats()
        phone.taps("Menu", "Settings")
        phone.tap_far("Restore profiles")
        if self.choose("htox-.*"):
            phone.check("hTox restores the profile", phone.shows("Restored a profile", 60))
            phone.shot("restored")
        self.to_chats()
        self.switch("Alma")
        phone.tap(self.bot)
        # The keyboard may have made the first letter a capital.
        phone.check("its messages are back", phone.shows("(?i)with UDP", 30))
        self.say("back again")
        self.answered("back again", 180)
        phone.hide_keyboard()
        self.to_chats()

    def from_another_app(self, echo: EchoBot, friends: int) -> None:
        """Import a profile that another app has encrypted."""
        phone = self.p
        file = phone.out / "Dora.tox"
        file.write_bytes(echo.locked_profile("Dora", "sesame", friends))
        phone.add_file(file)
        phone.taps("Menu", "Add a profile", "Import a .tox file")
        if not self.choose(r"Dora(\.tox)?$"):
            return
        phone.check("hTox asks for the password", phone.shows("This profile is password-protected.*", 30))
        phone.type_into("Password", "wrong")
        phone.hide_keyboard()
        phone.tap_far("Import")
        phone.check("a wrong password is refused", phone.shows("Wrong password", 60))
        phone.shot("wrong-password")
        # Android tells us what's in the field, but iOS only shows the dots.
        phone.type_into("\u2022+|wrong", "sesame", clear=5)
        phone.hide_keyboard()
        phone.tap_far("Import")
        self.to_chats()
        phone.check("the profile from the other app is there", phone.shows("Dora", 60))
        self.online()
        phone.shot("from-another-app")

    def chat(self) -> None:
        self.start()
        self.online()
        self.p.shot("empty")
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        self.p.shot("with-keyboard")
        self.p.hide_keyboard()
        self.p.shot("first-answer")
        self.say("/me waves")
        self.p.check("an action has our name, and comes back as one",
                     self.p.shows(r"\* Tox User waves", 30) and self.p.shows(rf"\* {self.bot} waves", 60))
        self.p.hide_keyboard()
        self.p.shot("actions")
        self.menu_of_a_message()
        self.long_history()
        self.call_while_reading()
        self.p.night(True)
        if isinstance(self.p, Android):
            # Android makes new views then. They start at the end.
            self.p.check("hTox knows that the new list shows its end",
                         self.p.shows("line80") and self.p.until(lambda: self.p.count("Latest messages") == 0, 10))
        self.p.shot("history-dark")
        self.p.night(False)
        self.to_chats()
        self.p.shot("list")
        if self.p.hold(self.bot):
            self.p.shot("friend-menu")
            self.p.taps("Mute notifications", "For 1 hour")
            if self.p.taps(self.bot, f"About {self.bot}"):
                self.p.check("the friend's page says that it's muted", self.p.seek("Muted until.*") is not None)
                self.p.shot("muted")
        self.to_chats()
        if self.p.hold(self.bot) and self.p.tap("Remove friend"):
            self.p.shot("remove-question")
            self.p.tap("Delete chat")
            self.p.check("the removed friend is gone", self.p.shows("No chats yet"))

    def menu_of_a_message(self) -> None:
        if self.p.hold("hello"):
            names = ("Reply", "Forward", "Copy", "Select", "Info")
            self.p.check("a long press opens the menu", all(self.p.count(name) for name in names))
            self.p.shot("menu")
            self.p.tap("Reply")
            self.p.check("the bar shows what we reply to", self.p.shows("Reply to .*"))
            self.p.check("the keyboard opens for it", self.p.until(self.p.keyboard_shown, 10))
            self.p.shot("replying")
            self.say("yes")
            self.answered("yes")
            self.p.hide_keyboard()
            self.p.shot("quotes")
        if self.p.hold("yes") and self.p.tap("Info"):
            self.p.check("the page about a message opens", self.p.shows("(Received|Delivered)"))
            self.p.shot("info")
            self.p.back()
        if self.p.hold("yes") and self.p.tap("Select"):
            self.p.check("one message is selected", self.p.shows("1 selected"))
            # The last one is the quote in the same message.
            self.p.tap_at(next(node.at for node in self.p.nodes() if node.text == "hello"))
            self.p.check("two messages are selected", self.p.shows("2 selected"))
            self.p.shot("selected")
            self.p.tap("Copy")
            gone = self.p.until(lambda: self.p.count("2 selected") == 0, 10)
            self.p.check("the selection ends after copying", gone)
            self.wait_for_the_clipboard()

    def wait_for_the_clipboard(self) -> None:
        """Android shows the copied text over our message field for a while."""
        if isinstance(self.p, Android):
            time.sleep(8)

    def long_history(self) -> None:
        """Send 80 messages, which come back as 80 more. Then read them again from the database."""
        if not self.say("line0"):
            return
        self.p.write("line1")
        send = self.p.find("Send")
        if send is None:
            self.p.check("there is a button to send", False)
            return
        for i in range(1, 81):
            if i > 1:
                self.p.write(f"line{i}")
            time.sleep(0.2)
            self.p.tap_at(send.at, 0.2)
        arrived = self.p.until(lambda: self.p.count("line80") >= 2, 180)
        self.p.check("80 quick messages arrive and come back", arrived)
        self.p.hide_keyboard()
        self.start()
        begin = time.monotonic()
        self.p.tap(self.bot)
        self.p.check("the newest message is there after a restart", self.p.shows("line80"),
                     f"{time.monotonic() - begin:.1f} s")
        self.p.shot("after-restart")
        flings = 0
        while self.p.count("hello") == 0 and flings < 80:
            self.p.drag(0.3, 0.8, 0.08)
            flings += 1
        self.p.check("flinging up leads to the first message", self.p.count("hello") > 0, f"{flings} flings")
        self.p.shot("oldest")
        if self.p.tap("Latest messages"):
            self.p.check("the button jumps to the newest message", self.p.shows("line80"))

    def call_while_reading(self) -> None:
        """A call comes while we read old messages. After it, they are still there."""
        phone, echo = self.p, self.echo
        if echo is None:
            return
        for _ in range(3):
            phone.fling(False)
        phone.check("the chat is scrolled up", phone.shows("Latest messages"))
        lines: Callable[[], list[str]] = lambda: [text for text in phone.texts() if re.fullmatch(r"line\d+", text)]
        before = lines()
        echo.call()
        if phone.check("a call comes meanwhile", phone.shows("Incoming voice call", 30)):
            self.hangs_up(echo)
        phone.check("the same messages show after the call", phone.until(lambda: lines() == before, 15), f"{before} before, {lines()} after")
        phone.shot("after-a-call")

    # ---- Calls ----

    def texts(self) -> None:
        """Look at messages with more than plain English in them, and at a friend with a very long name."""
        if self.echo is None:
            self.p.check("this needs our own echo bot", False)
            return
        phone, echo = self.p, self.echo
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        echo.write(True)
        phone.check("we see that the echo bot writes something", phone.shows("Typing\u2026", 20))
        phone.shot("typing")
        echo.write(False)
        phone.check("and that it stops", phone.until(lambda: phone.count("Typing\u2026") == 0, 20))
        began = echo.began
        phone.type_into("Message", "well")
        phone.check("the echo bot sees that we write something", phone.until(lambda: echo.began > began, 10))
        phone.delete(len("well"))
        phone.hide_keyboard()
        phone.check("and that we stop", phone.until(lambda: not echo.writing, 30))
        for name, text in TEXTS:
            echo.tell(text)
            ok = phone.until(lambda: any(readable(text) in readable(node.text) for node in phone.nodes()), 60)
            phone.check(f"the chat shows {name}", ok)
            time.sleep(1)
            phone.shot("text-" + name.replace(" ", "-"))
        phone.night(True)
        for part in range(1, 7):
            phone.shot(f"texts-dark-{part}")
            phone.drag(0.35, 0.8, 0.4)
            time.sleep(1)
        phone.night(False)
        self.to_chats()
        for name, text in TEXTS:
            if name in ("a text with emoji", "Arabic with a number", "an endless word", "many lines"):
                echo.tell(text)
                time.sleep(6)
                phone.shot("in-the-list-" + name.replace(" ", "-"))
        if isinstance(phone, IPhone):
            # iOS asks us at the first message. We only answer after the last one.
            phone.check("the system asks about notifications", phone.answer_system())
            newest = phone.until(lambda: any("1. line" in node.text for node in phone.others()), 5)
            phone.check("then a notification shows the newest message", newest)
            phone.shot("newest-notification")

        # The longest name has 128 bytes, and the longest status message has 1007.
        name = "\U0001f389 Maximilian-Alexander Konstantin von und zu Hohenstein-Wolkenburg an der Oberen Donau the Third, Esquire \U0001f389"
        echo.call_ourselves(name, "Gone fishing, back when the fish are gone. " * 23)
        self.bot = re.escape(name)
        shown = r"(?s).*Maximilian-Alexander.*"
        phone.check("the list shows a very long name", phone.shows(shown, 60))
        phone.shot("long-name-in-the-list")
        phone.tap(shown)
        phone.shot("long-name-in-the-chat")
        phone.tap("(?s)About .*")
        time.sleep(2)
        phone.shot("long-name-of-a-friend")
        self.to_chats()
        echo.call()
        phone.check("the call comes", phone.shows("Incoming voice call", 30))
        phone.shot("long-name-calls")
        echo.hang_up()
        phone.until(lambda: phone.count("Hang up") == 0, 20)
        self.to_chats()
        # The next parts look for the short name.
        echo.call_ourselves(echo.name, "")
        time.sleep(3)

    def typing(self) -> None:
        """Write while the keyboard corrects us, and send before it has finished."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, IPhone) or not echo:
            phone.check("this needs an iPhone and our own echo bot", False)
            return
        phone.correct(True)
        self.start()
        self.online()
        if not self.add_bot():
            return
        for text in ("I will recieve teh", "tomorow", "hello wrold"):
            phone.tap("Message")
            phone.until(phone.keyboard_shown, 20)
            phone.press(text)
            time.sleep(1)
            phone.shot("correcting")
            before = echo.text
            phone.tap("Send")
            sent = phone.until(lambda: echo.text != before, 60)
            time.sleep(2)
            phone.check(f"something like {text!r} is sent", sent, echo.text)
            # The field shows this while it's empty.
            phone.check("then the field is empty", phone.count("Message") > 0)
            phone.shot("corrected")
        phone.hide_keyboard()
        self.to_chats()
        phone.correct(False)

    def album(self, echo: EchoBot, count: int) -> None:
        """Get photos while the chat is open. Each has 12 megapixels, like those of most phones. The first square tells them
        apart."""
        phone, done = self.p, echo.sent_files
        for i in range(count):
            photo = phone.out / f"photo-{i % 4}.png"
            if not photo.exists():
                paint(photo, 1700, i % 4)
            echo.send_file(f"photo-{i + 1}.png", photo.read_bytes())
        begin = time.monotonic()
        came = phone.until(lambda: echo.sent_files - done >= count, 300)
        phone.check(f"{count} photos arrive", came, f"{echo.sent_files - done} in {time.monotonic() - begin:.0f} s")
        time.sleep(10)
        phone.shot(f"after-{count}-photos")
        if not phone.check("the chat still shows its end", phone.count("Latest messages") == 0):
            phone.tap("Latest messages")

    def photos(self, count: int = 40) -> None:
        """Scroll through a chat with many photos."""
        phone, echo = self.p, self.echo
        if echo is None:
            phone.check("this needs our own echo bot", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("send me the photos")
        self.answered("send me the photos")
        phone.hide_keyboard()
        _, before = usage(phone)
        for album in (1, 3, count):
            self.album(echo, album)
        for way, start, end in (("up", 0.3, 0.75), ("down", 0.75, 0.3)):
            for i in range(count):
                # On a slow emulator, a shorter one is only "down" and "up", which is a tap.
                phone.drag(start, end, 0.25)
                if i % 13 == 5:
                    phone.shot(f"scrolling-{way}")
        time.sleep(3)
        phone.shot("last-photos-again")
        _, after = usage(phone)
        phone.home()
        time.sleep(5)
        _, behind = usage(phone)
        # The ones on the screen need 15 MB, and hTox keeps some more for scrolling.
        phone.check("the photos don't fill the memory", 0 < after < 300,
                    f"{before} MB before, {after} MB after {count} photos, and {behind} MB in the background")
        phone.open()
        time.sleep(3)
        phone.shot("photos-after-a-break")
        phone.check("the keyboard is still closed after a break", not phone.keyboard_shown())
        self.to_chats()

    def odd(self) -> None:
        """Get broken and huge pictures, empty files and strange names. Any friend can send them."""
        phone, echo = self.p, self.echo
        if echo is None:
            phone.check("this needs our own echo bot", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("send me something odd")
        self.answered("send me something odd")
        phone.hide_keyboard()
        good, photo = phone.out / "good.png", phone.out / "photo.heic"
        paint(good)
        files = odd_files(good.read_bytes())
        if isinstance(phone, IPhone):
            # iPhones take their photos like this. Only Macs have a tool for it.
            subprocess.run(["sips", "-s", "format", "heic", str(good), "--out", str(photo)], check=True, capture_output=True)
            files.append((photo.name, photo.read_bytes(), None))
        for name, content, shown in files:
            done = echo.sent_files
            echo.send_file(name, content)
            phone.check(f"hTox gets the file {name[:40]!r}", phone.until(lambda: echo.sent_files > done, 60))
            time.sleep(3)
            if shown:
                phone.check(f"the chat shows {shown!r}", phone.shows(shown, 10))
            else:
                phone.check(f"{name!r} shows as a picture", phone.count(str(name)) == 0)
            phone.shot("odd-file")
            before = peak(phone)
            phone.note(f"       hTox has used up to {before} MB")
        done = echo.sent_files
        # The largest avatar that Tox allows has 64 KiB.
        echo.show_avatar(bomb(18000))
        phone.check("hTox gets the avatar", phone.until(lambda: echo.sent_files > done, 60))
        time.sleep(5)
        phone.shot("odd-avatar")
        most = peak(phone)
        phone.check("odd pictures don't fill the memory", 0 < most < 1200, f"at most {most} MB, {before} MB before the avatar")
        self.start()
        self.online()
        phone.tap(self.bot)
        phone.shot("odd-files-after-a-restart")
        for _ in range(4):
            phone.drag(0.3, 0.75, 0.5)
            phone.shot("odd-files-above")
        self.say("I am fine")
        self.answered("I am fine")
        self.to_chats()

    def use_our_relay(self) -> None:
        """Let hTox use the relay on this computer, if there is one."""
        phone = self.p
        if not isinstance(phone, Android) or not os.environ.get("RELAY"):
            return
        host, port, key = os.environ["RELAY"].split(":")
        phone.emu.adb("reverse", f"tcp:{port}", f"tcp:{port}")
        phone.taps("Menu", "Settings")
        phone.type_into("Own bootstrap nodes", f"{host} {port} {key}")
        phone.hide_keyboard()
        phone.tap_far("Save")
        self.to_chats()
        self.online()

    def heavy(self, size: int = int(os.environ.get("FILM", "60"))) -> None:
        """Send and get a file as large as a video. It may go through a relay of a volunteer, so it isn't larger."""
        phone, echo = self.p, self.echo
        if echo is None:
            phone.check("this needs our own echo bot", False)
            return
        self.start()
        self.online()
        self.use_our_relay()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        film = os.urandom(size << 20)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "film.bin"
            file.write_bytes(film)
            phone.add_file(file)
        _, before = usage(phone)
        if not (phone.taps("Attach", "File") and self.choose(r"film(\.bin)?$")):
            return
        begin = time.monotonic()
        phone.check("the large file is above the message field", phone.shows("Remove", 120), f"after {time.monotonic() - begin:.0f} s")
        phone.tap("Send")
        begin = time.monotonic()
        phone.shot("film-goes")
        # The chat must go on meanwhile.
        self.say("while the film goes")
        asked = time.monotonic()
        self.answered("while the film goes", 120)
        phone.note(f"       the answer took {time.monotonic() - asked:.0f} s")
        phone.hide_keyboard()
        _, during = usage(phone)
        phone.shot("film-goes-on")
        arrived = phone.until(lambda: "film.bin" in echo.files, 900)
        phone.check("the echo bot gets the film", arrived and echo.files["film.bin"] == film,
                    f"{size / (time.monotonic() - begin):.1f} MB/s")
        echo.send_file("back.bin", film)
        phone.check("hTox asks before it gets the film", phone.shows("Accept", 60))
        phone.tap("Accept")
        begin = time.monotonic()
        time.sleep(5)
        phone.shot("film-comes")
        arrived = phone.shows(RECEIVED, 900)
        phone.check("the film comes back", arrived, f"{size / (time.monotonic() - begin):.1f} MB/s")
        phone.shot("film-came")
        _, after = usage(phone)
        time.sleep(20)
        _, later = usage(phone)
        phone.check("the film doesn't fill the memory", 0 < max(during, after) < before + size,
                    f"{before} MB before, {during} while it went, {after} when it came back, {later} later")
        self.to_chats()
        phone.taps("Menu", "Settings")
        phone.tap_far("Debug")
        phone.note(f"       hTox says {[text for text in phone.texts() if 'Heap' in text or 'GCs' in text]}")
        phone.shot("film-memory")
        self.to_chats()

    def crowd(self, friends: int = 200) -> None:
        """Use hTox with many friends. Another app has made the profile."""
        if self.echo is None:
            self.p.check("this needs our own echo bot", False)
            return
        phone, echo = self.p, self.echo
        self.start()
        self.online()
        self.from_another_app(echo, friends)
        self.add_bot()
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        phone.stop()
        begin = time.monotonic()
        phone.open()
        phone.check(f"hTox opens with {friends} friends", phone.shows(self.bot, 90), f"after {time.monotonic() - begin:.0f} s")
        self.online()
        phone.shot("many-friends")
        for down in (True, False):
            before: list[str] = []
            flings = 0
            while phone.texts() != before and flings < 60:
                before = phone.texts()
                phone.fling(down)
                flings += 1
            phone.check(f"the list scrolls to its {'end' if down else 'start'}", flings < 60, f"{flings} flings")
            phone.shot("last-friends" if down else "first-friends")
            if down:
                phone.taps("Menu", "Settings")
                phone.check("Settings open over the list", phone.shows("Text size"))
                phone.back()
                begin = time.monotonic()
                same = phone.until(lambda: phone.texts() == before, 15)
                phone.check("the list is still at its end after Settings", same, f"after {time.monotonic() - begin:.1f} s")
                phone.shot("last-friends-again")
        phone.tap(self.bot)
        begin = time.monotonic()
        self.say("with many friends")
        self.answered("with many friends")
        phone.note(f"       writing and the answer took {time.monotonic() - begin:.0f} s")
        phone.hide_keyboard()
        self.to_chats()
        time.sleep(30)
        seconds, memory = usage(phone)
        time.sleep(60)
        later, memory = usage(phone)
        phone.check("hTox hardly uses the CPU with many friends", later - seconds < 12, f"{later - seconds:.1f} s in 60 s, {memory} MB")

    def notices(self) -> None:
        """Get a friend request, an invite and messages of a group while nobody looks at hTox."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or not echo:
            phone.check("this needs Android and our own echo bot", False)
            return
        self.without_permissions(phone)
        self.online()
        tox_id = self.own_id()

        def opened(what: str, text: str, wait: float = 120) -> bool:
            """Wait for a notification with this text and tap it."""
            begin = time.monotonic()
            told = phone.until(lambda: phone.notified(text), wait)
            phone.check(f"a notification shows {what}", told, f"after {time.monotonic() - begin:.0f} s")
            phone.notifications(True)
            phone.shot("notification-of-" + what.replace(" ", "-"))
            tapped = told and phone.tap_other("(?s).*" + re.escape(text) + ".*")
            if not tapped:
                phone.notifications(False)
                phone.open()
            time.sleep(3)
            phone.shot("opened-" + what.replace(" ", "-"))
            return tapped

        phone.home()
        echo.ask(tox_id, "It's me, the echo bot")
        if opened("the friend request", "It's me, the echo bot", 300):
            phone.check("a tap on it leads to the request", phone.shows("Friend request"))
            phone.tap("Accept")
        phone.check("the echo bot is our friend", phone.shows(self.bot, 180))
        phone.tap(self.bot)
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()

        phone.home()
        echo.invite("Night shift")
        if opened("the invite", "Night shift"):
            phone.check("a tap on it leads to the invite", phone.shows("Group invite"))
            phone.tap("Join")
            phone.check("we are in the group", phone.shows("2 people", 120))

        phone.home()
        echo.tell_group("Is anybody awake?")
        if opened("a message in the group", "Is anybody awake?"):
            phone.check("a tap on it opens the group", phone.shows(r"Is anybody awake\?") and phone.shows("2 people"))
        for n in range(1, 31):
            echo.tell_group(f"Line {n} of a long story")
        phone.check("a long story arrives", phone.shows("Line 30 of a long story", 60))
        for _ in range(3):
            phone.fling(False)
        phone.check("the chat is scrolled up", phone.shows("Latest messages"))
        phone.home()
        echo.tell_group("That was the story")
        if opened("a message in a chat that is scrolled up", "That was the story"):
            phone.check("a tap on it goes to the message", phone.shows("That was the story") and phone.count("Latest messages") == 0)
        self.to_chats()
        phone.hold("Night shift")
        phone.taps("Mute notifications", "For 1 hour")
        phone.home()
        echo.tell_group("Not that important")
        phone.check("a muted group is quiet", not phone.until(lambda: phone.notified("Not that important"), 30))
        echo.tell_group("Tox User, the coffee is ready")
        opened("a message with our name in a muted group", "the coffee is ready")
        self.to_chats()
        phone.check("the list counts what we missed", phone.shows("Night shift"))
        phone.shot("muted-group")
        self.first_call_while_locked(phone, echo)

    def first_call_while_locked(self, phone: Android, echo: EchoBot) -> None:
        """Answer a call when hTox never had to ask for the microphone before, and the phone is locked."""
        phone.forbid("RECORD_AUDIO")
        self.start()
        self.online()
        phone.home()
        phone.lock()
        echo.call()
        phone.check("the first call turns on the screen", phone.until(phone.awake, 60))
        time.sleep(4)
        if phone.check("the phone is locked, and hTox rings", phone.shows("Incoming voice call")):
            phone.tap("Answer")
            time.sleep(3)
            phone.shot("answered-while-locked")
            phone.unlock()
            phone.shot("answered-and-unlocked")
            phone.check("the system asks for the microphone", phone.allow())
            self.talks(echo, "the echo bot hears us in our first call")
            phone.shot("first-call")
        echo.hang_up()
        time.sleep(3)
        phone.unlock()

    def without_permissions(self, phone: Android) -> None:
        """Say no when hTox starts for the first time, and change our mind later."""
        if phone.api < 34:
            # These questions came with Android 13 and 14.
            phone.open()
            phone.check("hTox opens", phone.shows("Menu", 60))
            return
        phone.forbid("POST_NOTIFICATIONS")
        phone.open()
        phone.check("the system asks about notifications, and we say no", phone.answer(REFUSE, 90))
        phone.check("hTox opens without them", phone.shows("Menu", 60))
        phone.shot("first-start")
        phone.taps("Menu", "Settings")
        phone.check("the settings say what's wrong", phone.seek("hTox isn't allowed to show notifications") is not None)
        phone.shot("no-notifications")
        phone.tap("Allow")
        phone.check("the system shows its setting for notifications", phone.tap_other("All hTox notifications", 15))
        phone.shot("notification-setting")
        phone.back()
        phone.check("then the settings are fine", phone.shows("Settings") and phone.until(lambda: phone.count(".*isn't allowed.*") == 0, 15))
        self.to_chats()
        phone.full_screen(False)
        phone.home()
        phone.open()
        phone.tap("Calls")
        phone.check("the list of calls says that they can't ring", phone.shows("Calls can't ring over the lock screen", 30))
        phone.shot("silent-calls")
        phone.tap("Allow")
        phone.check("the system shows its setting", phone.until(lambda: len(phone.others()) > 0 and not phone.nodes(), 15))
        phone.shot("full-screen-setting")
        phone.full_screen(True)
        phone.back()
        phone.open()
        phone.check("then the calls are fine", phone.until(lambda: phone.count("Calls can't ring.*") == 0, 30))
        phone.tap("Chats")

    def relay(self) -> None:
        """Read a group with a bot that carries messages from another network."""
        if self.echo is None:
            self.p.check("this needs our own echo bot", False)
            return
        phone, echo = self.p, self.echo
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        self.to_chats()
        echo.invite("Bridge")
        if not phone.check("the invite arrives", phone.shows(f"Group invite from {self.bot}", 120)):
            return
        phone.taps("Join", "Join")
        phone.check("we are in the group", phone.shows("2 people", 120))
        for text in ("<Zed> Good evening", "<Yuri> Hi Zed", "<Zed> Is this the right room?"):
            echo.tell_group(text)
            time.sleep(1)
        phone.check("the messages have the names in their texts", phone.shows("<Yuri> Hi Zed", 30))
        phone.shot("relayed")
        phone.tap("About the group")
        phone.tap_far("Show names from a relay bot")
        phone.shot("choose-the-relay-bot")
        phone.tap(rf"{self.bot}: 3 of 3 messages relayed")
        phone.check("the page lists who wrote", phone.seek("Yuri") is not None)
        phone.shot("relay-bot")
        self.to_chats()
        phone.tap("Bridge")
        phone.check("the messages show these names", phone.shows("Hi Zed") and phone.count(f"Zed via {self.bot}") == 2
                    and phone.count(f"Yuri via {self.bot}") == 1)
        phone.shot("relayed-names")
        if phone.hold("Hi Zed") and phone.tap("Reply"):
            phone.check("we reply to the person", phone.shows(f"Reply to Yuri via {self.bot}"))
        phone.hide_keyboard()
        self.to_chats()

    def files(self) -> None:
        """Get files from the echo bot. Save a backup, restore it, and send it to the bot."""
        if self.echo is None:
            self.p.check("files need our own echo bot", False)
            return
        echo = self.echo
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        self.p.hide_keyboard()
        echo.send_file("notes.txt", b"From the echo bot\n" * 100)
        self.p.check("a small file arrives by itself", self.p.shows("notes.txt", 60) and self.p.shows(RECEIVED, 60))
        self.p.shot("small-file")
        self.open_file("notes.txt", "notes")
        # This is more than hTox accepts without asking.
        echo.send_file("large.bin", bytes(5 << 20))
        self.p.check("hTox asks before it gets a large file", self.p.shows("Accept", 60))
        self.p.shot("large-file")
        self.p.tap("Accept")
        self.p.shot("large-file-moves")
        self.p.check("the large file arrives", self.p.until(lambda: self.p.count(RECEIVED) >= 2, 300))
        self.p.shot("large-file-received")
        self.to_chats()

        self.p.taps("Menu", "Settings")
        self.p.tap_far("Back up profiles")
        self.p.tap("Back up")
        self.save_file("the backup")
        self.to_chats()
        self.p.taps("Menu", "Settings")
        self.p.tap_far("Restore profiles")
        if self.choose("htox-.*"):
            self.p.check("hTox knows the profile in the backup", self.p.shows("Those profiles already exist", 20))
        self.to_chats()

        if self.p.taps(self.bot, "Attach", "File") and self.choose("htox-.*"):
            self.p.check("the file is above the message field", self.p.shows("Remove", 30))
            self.p.shot("file-staged")
            self.p.tap("Send")
            arrived = self.p.until(lambda: any(name.startswith("htox-") for name in echo.files), 120)
            self.p.check("the echo bot gets the backup", arrived and all(
                content.startswith(b"SQLite format 3") for name, content in echo.files.items()),
                str({name: len(content) for name, content in echo.files.items()}))
            self.p.shot("file-sent")

    def move(self) -> None:
        """Take a profile to another phone with a .tox file."""
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.to_chats()
        self.rename("Tox User", "Alma")
        tox_id = self.own_id()
        self.p.taps("Menu", "Profile")
        self.p.tap_far("Export as .tox")
        self.save_file("the .tox file")
        self.to_chats()
        # hTox starts as on a new phone.
        self.p.reset()
        self.start()
        self.online()
        self.p.taps("Menu", "Add a profile", "Import a .tox file")
        if self.choose(r"Alma\.tox"):
            self.p.check("the profile is there", self.p.shows("Alma", 60))
            self.p.check("its friend is there", self.p.shows(self.bot, 30))
            self.p.shot("imported")
            self.p.check("it has the same Tox ID", self.own_id() == tox_id)
            self.p.tap(self.bot)
            self.say("hello again")
            self.answered("hello again")
        self.to_chats()

    def apps(self) -> None:
        """Do what needs another app: open a link, send our place and a photo, and choose a picture for the profile."""
        if isinstance(self.p, Android):
            self.p.forbid("ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION", "CAMERA")
        elif isinstance(self.p, IPhone):
            self.p.forbid("location")
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("See https://tox.chat/ please")
        self.answered("See https://tox.chat/ please")
        self.p.hide_keyboard()
        ways: list[tuple[str, Callable[[], bool]]] = [
            ("a tap", lambda: self.p.tap("See https://tox.chat/ please")),
            ("the menu", lambda: self.p.hold("See https://tox.chat/ please") and self.p.tap("Open https://tox.chat/")),
        ]
        for how, opened in ways:
            if opened():
                time.sleep(5)
                self.p.shot(f"opened-link-with-{how.replace(' ', '-')}")
                if isinstance(self.p, Android):
                    self.p.check(f"{how} opens the link in another app", len(self.p.others()) > 0)
                self.p.open()
                self.p.check("we're back in the chat", self.p.shows("Message", 30))

        self.p.place(52.5145, 13.3501)
        if self.p.taps("Attach", "Location"):
            self.p.check("the system asks for our place", self.p.allow("location"))
            self.p.check("our place is above the message field", self.p.shows("Remove", 40))
            self.p.shot("place-staged")
            self.p.tap("Send")
            time.sleep(5)
            self.p.shot("place-sent")

        if self.p.taps("Attach", "Camera"):
            if isinstance(self.p, Android):
                self.p.check("the system asks for the camera", self.p.allow())
            time.sleep(5)
            self.p.shot("camera")
            if isinstance(self.p, Android):
                self.take_photo(self.p)
            elif self.p.look("Cancel"):
                self.p.tap("Cancel")
        self.to_chats()

        picture = self.p.out / "avatar.png"
        paint(picture)
        self.p.add_picture(picture)
        if self.p.taps("Menu", "Profile", "Add a picture") and self.choose("Photo taken|Media item|Photo, |avatar.png"):
            self.p.check("the profile has the picture", self.p.shows("Change picture", 30))
            self.p.shot("avatar")
        self.to_chats()

    def take_photo(self, phone: Android) -> None:
        """Use the camera app. The emulator shows it a virtual room."""
        for _ in range(8):
            names = [node.text for node in phone.others()]
            phone.note(f"       the camera app says {names}")
            found = next((name for pattern in ("Done|OK", "Shutter.*|Take photo", "While using the app|Allow|Next|NEXT|No thanks|NO THANKS")
                          for name in names if re.fullmatch(pattern, name)), None)
            if not names or not found:
                break
            phone.tap_other(re.escape(found))
            phone.shot("camera-" + re.sub(r"\W+", "-", found))
        if phone.check("the photo is above the message field", phone.shows("Remove", 30)):
            phone.shot("photo-staged")
            phone.tap("Send")
            time.sleep(8)
            phone.shot("photo-sent")

    def picks(self) -> None:
        """Choose things while something else happens: several photos at once, a file while Android ends hTox, and a place that comes late."""
        phone, echo = self.p, self.echo
        if echo is None or not isinstance(phone, Android):
            phone.check("this needs Android and our own echo bot", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.to_chats()
        self.new_group("Notes")
        self.to_chats()
        phone.tap(self.bot)
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        self.several_photos(phone, echo)
        self.file_after_the_end(phone, echo)
        # Older ones have no commands for this.
        if phone.api >= 31:
            self.late_place(phone)
        self.to_chats()

    def several_photos(self, phone: Android, echo: EchoBot) -> None:
        for i in range(2):
            photo = phone.out / f"sent.png-{i}.png"
            paint(photo, 300, i)
            phone.add_picture(photo)
        before = len(echo.files)
        if not phone.taps("Attach", "Gallery") or not phone.check("the system shows the photos", self.system_shows(PICTURE, 25) is not None):
            return
        time.sleep(3)
        photos = [node for node in phone.others() if re.match(PICTURE, node.text)][:2]
        phone.check("there are two of them", len(photos) == 2, str([node.text for node in photos]))
        for node in photos:
            # The older dialog opens a photo with a tap, unless another one is chosen already.
            phone.touch(node.at, 1.5 if phone.api < 31 and node == photos[0] else 0.1)
            time.sleep(2)
        phone.shot("two-photos-chosen")
        if not phone.check("the dialog has a button for them", phone.tap_other(r"(?i)(Add|Done|Select|Open)( \(2\))?", 10)):
            return
        phone.check("both photos are above the message field", phone.until(lambda: phone.count("Remove") == 2, 40), f"{phone.count('Remove')}")
        phone.shot("two-photos-staged")
        phone.tap("Send")
        phone.check("the echo bot gets both", phone.until(lambda: len(echo.files) == before + 2, 90), str(sorted(echo.files)))
        phone.shot("two-photos-sent")

    def file_after_the_end(self, phone: Android, echo: EchoBot) -> None:
        """Android ends hTox while the user looks for a file, and starts it again with the answer."""
        note = phone.out / "kept.txt"
        note.write_bytes(b"From a phone without much memory\n")
        phone.add_file(note)
        if not phone.taps("Attach", "File") or not phone.check("the system shows files", self.system_shows(r"Browse|Recent|Downloads|kept", 25) is not None):
            return
        time.sleep(3)
        phone.kill()
        if not self.choose(r"kept(\.txt)?$"):
            return
        phone.check("hTox comes back", phone.until(lambda: bool(phone.texts()), 60))
        time.sleep(3)
        phone.shot("back-with-a-file")
        if not phone.look("Message"):
            phone.tap(self.bot)
        if phone.check("the file waits in its chat", phone.shows("Remove", 30)):
            phone.shot("file-after-the-end")
            phone.tap("Send")
            phone.check("the echo bot gets the file", phone.until(lambda: "kept.txt" in echo.files, 90))

    def late_place(self, phone: Android) -> None:
        """We ask for our place in one chat, and open another one before the phone finds it."""
        ours = ("network", "gps")
        shell = phone.emu.shell
        shell("appops set com.android.shell android:mock_location allow; appops set shell android:mock_location allow")
        # These know no place until we tell them one.
        for name in ours:
            shell(f"cmd location providers add-test-provider {name}; cmd location providers set-test-provider-enabled {name} true")
        phone.grant("ACCESS_FINE_LOCATION")
        phone.grant("ACCESS_COARSE_LOCATION")
        # Android ends an app that loses a permission, but not one that gets it.
        if phone.taps("Attach", "Location"):
            time.sleep(3)
            phone.check("nobody knows our place yet", phone.count("Remove") == 0)
            self.to_chats()
            phone.tap("Notes")
            phone.shows("Message")
            for name in ours:
                shell(f"cmd location providers set-test-provider-location {name} --location 52.5145,13.3501")
            time.sleep(5)
            phone.check("the place isn't in the chat that we opened meanwhile", phone.count("Remove") == 0)
            phone.shot("late-place-elsewhere")
            self.to_chats()
            phone.tap(self.bot)
            phone.check("it waits in the chat where we asked for it", phone.shows("Remove", 30))
            phone.shot("late-place")
        for name in ours:
            shell(f"cmd location providers remove-test-provider {name}")

    def btox(self) -> None:
        """Use bTox instead of hTox: get a file from the echo bot and open it. Most texts are the same."""
        if self.echo is None:
            self.p.check("files need our own echo bot", False)
            return
        self.p.open()
        self.p.check("bTox asks for a name", self.p.shows("New profile", 90))
        self.p.shot("empty")
        for _ in range(3):
            # GitHub's simulators sometimes lose a tap while they are slow, in any app.
            self.p.tap_far("Create")
            if self.p.shows("Add a friend or group", 40):
                break
        if not self.p.check("bTox shows its chats", self.p.shows("Add a friend or group", 5)):
            return
        self.p.tap("Add a friend or group")
        self.p.type_into("Tox ID", self.bot_id)
        self.p.hide_keyboard()
        # On iPhones, the Return that closes the keyboard already sends the request.
        if self.p.look("Send friend request"):
            self.p.tap("Send friend request")
        # Flutter reads a row as one text.
        row = f".*{re.escape(self.bot)}.*"
        if not self.p.check("the echo bot accepts us", self.p.shows(row, 300)):
            return
        self.p.shot("friend")
        for _ in range(4):
            self.p.tap(row)
            if self.p.shows("Message", 10):
                break
            # The debug build for simulators is slow, so it can take a tap for a long press. Close the menu.
            self.p.tap_at((195, 300))
        self.say("hello")
        # Flutter reads the day, a message and its time as one text.
        self.p.check("the echo bot answers", self.p.until(lambda: self.p.count("(Today\n)?hello.*") >= 2, 90))
        self.echo.send_file("notes.txt", b"From the echo bot\n" * 100)
        if self.p.check("bTox shows the file", self.p.shows("notes.txt.*", 60)) and self.p.shows("Accept", 5):
            self.p.tap("Accept")
            time.sleep(10)
        self.p.shot("file")
        self.open_file("notes.txt.*", "notes")
        self.p.shot("chat")

    def calls(self) -> None:
        """Call the echo bot, which sends back what it hears and sees. Then it calls us."""
        if self.echo is None:
            self.p.check("calls need our own echo bot", False)
            return
        if isinstance(self.p, Android):
            self.p.forbid("RECORD_AUDIO", "CAMERA")
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        self.p.hide_keyboard()
        if isinstance(self.p, Android):
            self.p.tap("Call")
            self.p.check("the system asks for the microphone, and we say no", self.p.answer(REFUSE))
            self.p.check("hTox says that it needs it", self.p.shows("Microphone permission is required for calls"))
            self.p.shot("no-microphone")
        self.we_call(self.echo)
        self.answers_late(self.echo)
        self.bot_calls(self.echo)
        if isinstance(self.p, Android):
            self.bot_calls_in_background(self.p, self.echo)
        self.to_chats()
        self.p.tap("Calls")
        self.p.check("the list shows all calls", self.p.count(self.bot) >= (6 if isinstance(self.p, Android) else 3))
        self.p.shot("calls")
        if isinstance(self.p, Android):
            # This ends hTox.
            self.p.forbid("RECORD_AUDIO")
            self.start()
            self.online()
            self.p.tap("Calls")
            begin = time.monotonic()
            self.p.check("the friend is online again", self.p.shows("Call back", 120), f"after {time.monotonic() - begin:.0f} s")
            self.p.tap("Call back")
            self.p.check("the system asks for the microphone again, and we say no", self.p.answer(REFUSE))
            self.p.check("the list of calls says that hTox needs it", self.p.shows("Microphone permission is required for calls"))
            self.p.shot("calls-without-microphone")
            # Android 11 doesn't ask again after we refused twice.
            self.p.grant("RECORD_AUDIO")
        if self.p.tap("Call back"):
            self.talks(self.echo, "the echo bot hears us when we call back")
            self.hangs_up(self.echo)

    def talks(self, echo: EchoBot, what: str, least: int = 100) -> None:
        """Check that the echo bot hears us. We send 50 sounds a second. An emulator needs a while for new code."""
        before = echo.sounds
        self.p.until(lambda: echo.sounds > before, 30)
        counts: list[int] = []
        while len(counts) < 3 and not (counts and counts[-1] > least):
            before = echo.sounds
            time.sleep(3)
            counts.append(echo.sounds - before)
        self.p.check(what, counts[-1] > least, ", then ".join(map(str, counts)) + " sounds in 3 s")

    def sound(self) -> None:
        """Talk without the camera, with it, on a busy phone, and right after we accept a video call. Count how much of our sound arrives."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or not echo:
            phone.check("this needs Android and our own echo bot", False)
            return
        phone.grant("RECORD_AUDIO")
        phone.grant("CAMERA")
        self.start()
        self.online()
        if not self.add_bot():
            return
        phone.hide_keyboard()
        phone.tap("Call")
        self.talks(echo, "the echo bot hears us")
        self.listen(phone, echo, "without the camera", 20)
        phone.busy(True)
        self.listen(phone, echo, "without the camera on a very busy phone", 40, 0)
        phone.busy(False)
        phone.tap("Turn camera on")
        phone.check("the echo bot sees us", phone.until(lambda: echo.pictures > 5, 60))
        self.listen(phone, echo, "with the camera", 40)
        phone.busy(True, 10)
        self.listen(phone, echo, "with the camera on a busy phone", 40)
        phone.busy(False)
        phone.busy(True)
        self.listen(phone, echo, "with the camera on a very busy phone", 60, 0)
        phone.busy(False)
        self.hangs_up(echo)
        phone.heads_up(True)
        phone.home()
        echo.call(video=True)
        phone.check("a notification rings", phone.until(lambda: phone.notified("Incoming video call"), 30))
        phone.notifications(True)
        before = echo.sounds
        if phone.check("we can answer there", phone.tap_other("(?i)answer|video")):
            phone.until(lambda: echo.sounds > before, 30)
            self.listen(phone, echo, "right after we accept a video call", 20)
            self.hangs_up(echo)
        phone.notifications(False)

    def listen(self, phone: Android, echo: EchoBot, when: str, seconds: int, least: float = 0.98) -> None:
        """Count the sounds of each second. We send 50. The echo bot sends them back."""
        counts: list[float] = []
        used, pictures, silent, begin = phone.used(), echo.pictures, phone.silence(), time.monotonic()
        echo.pause = 0
        for _ in range(seconds):
            before, then = echo.sounds, time.monotonic()
            time.sleep(1)
            counts.append((echo.sounds - before) / (time.monotonic() - then))
        took = time.monotonic() - begin
        gaps, share = (phone.silence() - silent) / took, sum(counts) / len(counts) / 50
        busiest = (phone.used() - used).most_common(8)
        phone.note(f"       processors {when}: " + ", ".join(f"{name} {ticks / took:.1f}%" for name, ticks in busiest))
        part = "all" if least else "some"
        phone.check(f"{part} of our sound arrives {when}", share > least,
                    f"{share:.1%}, {sum(count < 25 for count in counts)} of {seconds} seconds with less than half of it, "
                    f"{(echo.pictures - pictures) / took:.1f} pictures a second")
        phone.check(f"we hear {part} of the other side {when}", silent >= 0 and 0 <= gaps < 1 - least,
                    f"{gaps:.2%} of the time is silent, the echo bot paused for at most {echo.pause * 1000:.0f} ms")

    def routes(self) -> None:
        """Talk over the earpiece, the loudspeaker and several headsets, which come and go during calls."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or not echo:
            self.p.check("this needs Android and our own echo bot", False)
            return
        phone.outputs()
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()

        def heard(where: str, output: str) -> None:
            phone.check(f"we hear the friend {where}", phone.until(lambda: phone.output() == output, 8), phone.output())

        # While it rings, we already hold the phone to the ear, or choose the loudspeaker.
        echo.patience = 25
        phone.tap("Call")
        phone.allow()
        phone.check("hTox calls the friend", phone.shows("Calling.*"))
        phone.check("the screen goes dark at the ear while it rings", not phone.ear(True))
        phone.ear(False)
        phone.tap("Speaker")
        heard("ring over the loudspeaker", "SPEAKER")
        phone.shot("ringing-at-the-friend")
        phone.tap("Speaker")
        phone.check("the echo bot answers late", phone.until(lambda: echo.in_call, 40))
        self.talks(echo, "the echo bot hears us")
        phone.note(f"       the first sound took {1000 * echo.first:.0f} ms")
        echo.patience = 0
        heard("at the ear", "EARPIECE")
        phone.shot("earpiece")
        phone.check("the screen goes dark at the ear", not phone.ear(True))
        phone.check("the screen comes back", phone.ear(False))
        phone.tap("Speaker")
        heard("over the loudspeaker", "SPEAKER")
        phone.shot("loudspeaker")
        phone.check("the loudspeaker keeps the screen on", phone.ear(True))
        phone.ear(False)
        phone.tap("Speaker")
        heard("at the ear again", "EARPIECE")
        for name, output, what in (("wired", "WIRED_HEADSET", "a headset"), ("headphones", "WIRED_HEADPHONE", "headphones"),
                                   ("usb-headset", "USB_HEADSET", "a USB headset"), ("usb", "USB_DEVICE", "USB headphones without a microphone")):
            phone.plug(name, True)
            heard(f"in {what} that we plug in", output)
            microphone = output if output.endswith("HEADSET") else "BUILTIN_MIC"
            phone.check("we talk into the right microphone", phone.until(lambda: phone.microphone() == microphone, 8), phone.microphone())
            self.talks(echo, f"the echo bot hears us with {what}")
            phone.shot(name)
            phone.plug(name, False)
            heard("at the ear without it", "EARPIECE")
        self.talks(echo, "the echo bot hears us without a headset")
        phone.plug("wired", True)
        # Android 11 can't use the earpiece while a headset is plugged in. So there are only two outputs, and no list.
        if phone.api >= 31:
            phone.tap("Headset")
            phone.check("a list shows all outputs", phone.shows("Phone") and phone.count("Speaker") > 0 and phone.count("Headset") > 0)
            phone.shot("outputs")
        phone.tap("Speaker")
        heard("over the loudspeaker, although a headset is there", "SPEAKER")
        phone.plug("wired", False)
        heard("over the loudspeaker without the headset", "SPEAKER")
        phone.tap("Speaker")
        heard("at the ear after that", "EARPIECE")
        # Android starts its sound service again if that crashes.
        phone.emu.shell("setprop ctl.restart audioserver")
        time.sleep(5)
        heard("at the ear after Android's sound service started again", "EARPIECE")
        self.talks(echo, "the echo bot still hears us")
        self.hangs_up(echo)
        self.to_chats()
        # A headset can be there before a call, and video calls start with the loudspeaker.
        phone.plug("wired", True)
        phone.tap(self.bot)
        phone.tap("Call")
        self.talks(echo, "the echo bot hears us in the second call")
        heard("in the headset from the start", "WIRED_HEADSET")
        self.hangs_up(echo)
        phone.plug("wired", False)
        phone.tap("Video call")
        phone.allow()
        phone.until(lambda: echo.pictures > 5, 60)
        heard("over the loudspeaker in a video call", "SPEAKER")
        phone.shot("video-call")
        self.hangs_up(echo)

    def bluetooth(self) -> None:
        """Talk over a Bluetooth headset. HEADSET is the command that plays one: Python with Bumble, and headset.py."""
        phone, echo, program = self.p, self.echo, os.environ.get("HEADSET", "").split()
        if not isinstance(phone, Android) or not echo or not program:
            self.p.check("this needs Android, our own echo bot and HEADSET", False)
            return
        phone.outputs()
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()

        def heard(where: str, output: str, button: str) -> None:
            """Check where the sound goes, and that the button on the page of the call says the same."""
            phone.check(f"we hear the friend {where}", phone.until(lambda: phone.output() == output, 15), phone.output())
            phone.check(f"the button says {button}", phone.shows(button, 8))

        def sound(headset: Headset, on: bool, what: str) -> None:
            phone.check(what, phone.until(lambda: headset.said()[-1] == f"sound {'on' if on else 'off'}", 10), " | ".join(headset.said()[-4:]))

        def choose(output: str) -> None:
            phone.tap("Phone|Speaker|Headset|Bluetooth")
            phone.shows("Audio")
            phone.tap(output)

        with phone.headset(program) as headset:
            phone.until(lambda: any("ready" in line for line in headset.said()), 20)
            phone.emu.shell("svc bluetooth enable; am start -a android.settings.BLUETOOTH_PAIRING_SETTINGS")
            phone.tap_other("Walk headset", 60)
            phone.shot("pairing")
            phone.answer("Pair")
            phone.check("the headset connects", phone.until(lambda: "connected" in headset.said(), 40), " | ".join(headset.said()[-4:]))
            phone.shot("paired")
            phone.open()
            phone.tap("Call")
            phone.allow()
            self.talks(echo, "the echo bot hears us")
            heard("in the Bluetooth headset", "BLUETOOTH_SCO_HEADSET", "Bluetooth")
            sound(headset, True, "the headset gets the sound")
            phone.check("we talk into its microphone", phone.microphone() == "BLUETOOTH_SCO_HEADSET", phone.microphone())
            phone.shot("bluetooth-call")
            choose("Speaker")
            heard("over the loudspeaker, although the headset is there", "SPEAKER", "Speaker")
            sound(headset, False, "the headset has no sound then")
            choose("Bluetooth")
            heard("in the headset again", "BLUETOOTH_SCO_HEADSET", "Bluetooth")
            sound(headset, True, "the headset gets the sound again")
            headset.button()
            phone.check("a press on the headset's button gives the sound back",
                        phone.until(lambda: re.search("giving the sound back.*sound off", " ".join(headset.said())) is not None, 10), " | ".join(headset.said()[-4:]))
            # Android 16 mostly starts it again by itself, as long as an app wants it.
            if phone.api < 36 or not phone.until(lambda: phone.output() == "BLUETOOTH_SCO_HEADSET", 10):
                heard("at the ear then", "EARPIECE", "Phone")
                choose("Bluetooth")
            heard("in the headset after that", "BLUETOOTH_SCO_HEADSET", "Bluetooth")
            self.talks(echo, "the echo bot hears us after all that")
        # With two outputs, the button only switches the loudspeaker on and off.
        heard("at the ear when the headset is switched off", "EARPIECE", "Speaker")
        phone.shot("headset-off")
        with phone.headset(program) as headset:
            phone.check("the headset comes back during the call", phone.until(lambda: "sound on" in headset.said(), 60), " | ".join(headset.said()[-4:]))
            heard("in the headset that came back", "BLUETOOTH_SCO_HEADSET", "Bluetooth")
            self.talks(echo, "the echo bot still hears us")
            phone.plug("wired", True)
            heard("in another headset that we plug in", "WIRED_HEADSET", "Headset")
            sound(headset, False, "the Bluetooth headset has no sound then")
            phone.plug("wired", False)
            # When another headset is plugged in, Android sometimes lets go of the Bluetooth one, and somebody has to choose it again there.
            time.sleep(5)
            output = phone.output()
            button = "Bluetooth" if output == "BLUETOOTH_SCO_HEADSET" else "Speaker"
            phone.check("without that one, the button says where the sound goes", phone.shows(button, 8) and output != "nowhere", output)
            self.talks(echo, "the echo bot hears us without that one")
            self.hangs_up(echo)
            sound(headset, False, "the headset has no sound after the call")
        # Such as one that is busy with another phone.
        with phone.headset(program, "refuse") as headset:
            phone.check("a headset that refuses calls connects", phone.until(lambda: "connected" in headset.said(), 60), " | ".join(headset.said()[-4:]))
            phone.tap("Call")
            self.talks(echo, "the echo bot hears us with that one")
            phone.check("Android asked that headset", any("wants to send" in line for line in headset.said()), " | ".join(headset.said()[-4:]))
            heard("at the ear if the headset refuses", "EARPIECE", "Phone")
            phone.check("the screen goes dark at the ear", not phone.ear(True))
            phone.ear(False)
            phone.shot("headset-that-refuses")
            self.hangs_up(echo)

    def normal_call(self, phone: Android, echo: EchoBot) -> None:
        """Somebody calls the number of the phone during our call. We answer, and they hang up after a while."""
        number = "5550123"
        states: list[str] = []
        for _ in range(4):
            phone.emu.adb("emu", "gsm", "call", number)
            time.sleep(6)
            phone.shot("normal-call-rings")
            phone.emu.shell("input keyevent KEYCODE_CALL")
            time.sleep(4)
            # 1 is ringing, and 2 is talking.
            states = re.findall(r"mCallState=(\d)", phone.emu.shell("dumpsys telephony.registry"))
            if "2" in states:
                break
            phone.note("       the emulator dropped the call when we answered, so it calls again")
        phone.check("we answer a normal call during our call", "2" in states, " ".join(states))
        phone.shot("normal-call")
        # hTox sends silence then.
        usual, echo.loudest = echo.loudest, 0
        time.sleep(3)
        phone.check("the echo bot doesn't hear that call", echo.loudest < 100, f"at most {echo.loudest}, before {usual}")
        phone.emu.adb("emu", "gsm", "cancel", number)
        time.sleep(3)
        self.talks(echo, "it hears us again after the normal call")
        phone.open()
        phone.check("our call is still there", phone.shows("Hang up"))

    def hangs_up(self, echo: EchoBot) -> None:
        self.p.tap("Hang up")
        self.p.check("the echo bot hears that we hang up", self.p.until(lambda: not echo.in_call, 20))

    def we_call(self, echo: EchoBot) -> None:
        self.p.tap("Call")
        self.p.check("the system asks for the microphone", self.p.allow())
        self.talks(echo, "the echo bot hears us")
        self.p.check("hTox doesn't say any more that it needs it", self.p.count("Microphone permission.*") == 0)
        self.p.check("the page shows how long we talk", self.p.shows(r"\d+:\d\d"))
        self.p.shot("voice-call")
        self.p.tap("Mute")
        time.sleep(1)
        before = echo.sounds
        time.sleep(3)
        self.p.check("the echo bot hears nothing while we're muted", echo.sounds - before < 5, f"{echo.sounds - before} sounds")
        self.p.shot("muted-call")
        self.p.tap("Unmute")
        self.talks(echo, "it hears us again after that")
        if self.p.count("Speaker"):
            self.p.tap("Speaker")
            self.p.shot("speaker")
        self.p.tap("Hide call")
        self.p.check("a bar leads back to the call", self.p.shows("Return to call"))
        self.say("in a call")
        self.answered("in a call")
        self.p.hide_keyboard()
        self.p.shot("chat-in-a-call")
        self.p.home()
        time.sleep(3)
        self.talks(echo, "the call goes on while we're in another app")
        if isinstance(self.p, Android):
            self.p.notifications(True)
            self.p.shot("notification-of-the-call")
            self.p.notifications(False)
        self.p.open()
        self.p.tap("Return to call")
        # The simulator doesn't have a camera.
        if isinstance(self.p, Android):
            self.p.tap("Turn camera on")
            self.p.check("the system asks for the camera, and we say no", self.p.answer(REFUSE))
            self.p.check("hTox says that it needs it", self.p.shows("Camera permission denied"))
            self.p.shot("no-camera")
            self.p.tap("Turn camera on")
            self.p.check("the system asks for the camera", self.p.allow())
            ok = self.p.until(lambda: echo.pictures > 20, 60)
            self.p.check("the echo bot sees us", ok, f"{echo.pictures} pictures of {echo.picture_size}")
            self.p.check("hTox doesn't say any more that it needs the camera", self.p.count("Camera permission.*") == 0)
            time.sleep(3)
            self.p.shot("video-call")
            self.p.tap("Switch camera")
            time.sleep(5)
            before, begin = echo.pictures, time.monotonic()
            ok = self.p.until(lambda: echo.pictures - before > 10, 20)
            self.p.check("it sees the other camera", ok, f"{echo.pictures - before} pictures in {time.monotonic() - begin:.0f} s")
            self.p.shot("other-camera")
            self.p.tap("Turn camera off")
            time.sleep(2)
            self.normal_call(self.p, echo)
            self.p.shot("camera-off")
        self.hangs_up(echo)
        self.p.check("the chat says how long we talked", self.p.shows(r"Outgoing (voice|video) call \(\d+:\d\d\)"))
        self.p.shot("after-the-call")

    def answers_late(self, echo: EchoBot) -> None:
        """Call a friend who only answers after a while, when we are in another app."""
        echo.patience = 10
        self.p.tap("Call")
        self.p.check("hTox calls the friend", self.p.shows("Calling.*"))
        time.sleep(2)
        self.p.shot("calling")
        self.p.home()
        self.p.check("the echo bot answers late", self.p.until(lambda: echo.in_call, 30))
        self.talks(echo, "it hears us, although we were in another app when it answered")
        self.p.note(f"       the first sound took {1000 * echo.first:.0f} ms")
        self.p.open()
        self.p.check("the page shows how long we talk when we come back", self.p.shows(r"\d+:\d\d"))
        # While the app opens, Android shows a picture of how it looked when we left.
        time.sleep(1)
        self.p.shot("answered-late")
        echo.patience = 0
        self.hangs_up(echo)

    def bot_calls(self, echo: EchoBot) -> None:
        for answer in (True, False):
            echo.call()
            if not self.p.check("hTox rings", self.p.shows("Incoming voice call", 30)):
                echo.hang_up()
                continue
            if answer:
                self.p.shot("ringing")
                self.p.tap("Answer")
                self.talks(echo, "the echo bot hears us after we answer")
                echo.hang_up()
                gone = self.p.until(lambda: self.p.count("Hang up") == 0, 20)
                self.p.check("hTox hears that the echo bot hangs up", gone)
            else:
                self.hangs_up(echo)

    def bot_calls_in_background(self, phone: Android, echo: EchoBot) -> None:
        phone.heads_up(True)
        phone.home()
        echo.call(video=True)
        phone.check("a notification rings", phone.until(lambda: phone.notified("Incoming video call"), 30))
        time.sleep(2)
        phone.shot("ringing-over-another-app")
        phone.notifications(True)
        phone.shot("ringing-notification")
        if phone.check("we can answer there", phone.tap_other("(?i)answer|video")):
            # The emulator of Android 11 translates our code. It isn't quick enough for the camera and all of the sound.
            self.talks(echo, "the echo bot hears us after we answer there", 40 if phone.api < 31 else 100)
            time.sleep(3)
            phone.shot("video-call-from-the-notification")
            self.hangs_up(echo)
        phone.notifications(False)

        phone.home()
        phone.lock()
        echo.call()
        phone.check("a call turns on the screen", phone.until(phone.awake, 30))
        time.sleep(4)
        phone.shot("ringing-while-locked")
        if phone.check("we can answer without unlocking", phone.shows("Incoming voice call")):
            phone.tap("Answer")
            self.talks(echo, "the echo bot hears us while the phone is locked")
            phone.shot("call-while-locked")
        echo.hang_up()
        time.sleep(3)
        phone.unlock()

        phone.home()
        echo.call()
        time.sleep(8)
        echo.hang_up()
        phone.check("a notification says that we missed a call", phone.until(lambda: phone.notified("Missed call"), 30))
        phone.notifications(True)
        phone.shot("missed-call")
        phone.check("a tap on it opens the chat", phone.tap_other("Missed call") and phone.shows("Missed voice call"))
        phone.shot("missed-call-in-the-chat")
        phone.notifications(False)
        phone.heads_up(False)

    def furnish(self) -> None:
        """Get a friend, a file and a group, so that the pages show something."""
        self.start()
        self.p.shot("empty")
        self.online()
        self.add_bot()
        self.say("hello")
        self.answered("hello")
        self.p.hide_keyboard()
        if self.echo:
            self.echo.send_file("page.html", b"<p>Hello</p>")
            self.p.check("the file arrives", self.p.shows("page.html", 60))
        self.to_chats()
        self.new_group("Haskell")
        self.say("Welcome")
        self.p.hide_keyboard()
        self.to_chats()

    def look_around(self, look: str) -> None:
        """Take pictures of all pages."""
        self.start()
        self.p.shot(f"{look}-chats")
        for name, way, sign in PAGES:
            for step in way:
                if not self.p.tap_far(step.replace("Echo", self.bot)):
                    break
            self.p.check(f"{name} opens in {look}", self.p.shows(sign))
            self.p.shot(f"{look}-{name}")
            for part in range(2, 6):
                before = self.p.texts()
                self.p.drag(0.73, 0.31, 0.5)
                time.sleep(1)
                if name in SHORT or self.p.texts() == before:
                    break
                self.p.shot(f"{look}-{name}-{part}")
            self.to_chats()
            self.p.tap("Chats")

    def looks(self) -> None:
        """Look at all pages on a small phone, and with the largest text of the system."""
        self.furnish()
        if self.p.small(True):
            self.look_around("small")
            self.p.tap(self.bot)
            self.p.type_into("Message", "A few words on a small phone")
            self.p.shot("small-writing")
            self.p.hide_keyboard()
            self.to_chats()
            self.p.hold(self.bot)
            self.p.tap("Remove friend")
            self.p.shot("small-question")
            self.p.tap("Cancel")
            self.p.small(False)
        self.p.large_text(True)
        self.look_around("large")
        self.p.hold(self.bot)
        self.p.shot("large-menu")
        self.p.tap("Remove friend")
        self.p.shot("large-question")
        self.p.tap("Cancel")
        self.p.large_text(False)

    def pages(self) -> None:
        self.furnish()
        for look in ("light", "dark"):
            self.p.night(look == "dark")
            self.look_around(look)
        self.p.night(False)
        if isinstance(self.p, Android):
            self.p.three_buttons(True)
            # On Android 16, the buttons change when we open the app again.
            self.p.home()
            self.p.open()
            self.p.shot("buttons-chats")
            self.p.tap(self.bot)
            self.p.shot("buttons-chat")
            self.p.tap("Attach")
            self.p.check("the buttons at the bottom are dark on a light menu", self.p.bars() == [True, True], str(self.p.bars()))
            self.p.shot("buttons-menu")
            self.p.back()
            self.to_chats()
            self.p.three_buttons(False)
        self.p.turn(True)
        self.p.shot("wide-chats")
        self.p.tap(self.bot)
        self.p.shot("wide-chat")
        self.p.turn(False)
        self.to_chats()
        self.p.taps("Menu", "Settings", "150%")
        self.p.shot("large-settings")
        self.to_chats()
        self.p.shot("large-chats")
        self.p.tap(self.bot)
        self.p.shot("large-chat")
        self.to_chats()

    def life(self) -> None:
        """What happens to an app all day: turning the phone, going away and coming back."""
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        self.p.type_into("Message", "half a")
        # Some keyboards begin a sentence with a capital letter.
        self.p.turn(True)
        self.p.check("the text is still there after turning the phone", self.p.shows("[Hh]alf a"))
        self.p.shot("turned")
        self.p.turn(False)
        self.p.check("and after turning it back", self.p.shows("[Hh]alf a"))
        self.p.hide_keyboard()
        self.p.home()
        time.sleep(5)
        self.p.open()
        self.p.check("hTox comes back to the same chat", self.p.shows("[Hh]alf a"))
        self.to_chats()
        self.p.check("the draft is in the list", self.p.shows(".*[Hh]alf a.*"))
        self.p.shot("draft-in-the-list")
        if isinstance(self.p, IPhone):
            self.frozen(self.p)
        self.start()
        self.online()
        self.p.tap(self.bot)
        self.p.check("the draft is there after a restart", self.p.shows("[Hh]alf a"))
        self.p.check("the messages are there after a restart", self.p.count("hello") >= 2)
        self.to_chats()

    def frozen(self, phone: IPhone) -> None:
        """iOS stops the process soon after the user leaves the app."""
        for seconds in (30, 120):
            phone.home()
            # Let hTox finish what it does when it goes away. iOS gives it 5 seconds.
            time.sleep(6)
            phone.freeze(seconds)
            phone.open()
            phone.tap(self.bot)
            text = f"after {seconds} seconds"
            begin = time.monotonic()
            phone.type_into("(Message|half a|after.*)", text, clear=30)
            phone.tap("Send")
            ok = phone.until(lambda: phone.count(re.escape(text)) >= 2, 180)
            phone.check(f"the echo bot answers {text} without running", ok, f"{time.monotonic() - begin:.0f} s")
            phone.hide_keyboard()
            self.to_chats()
        phone.tap(self.bot)
        phone.type_into("Message", "half a")
        phone.hide_keyboard()

    def away(self) -> None:
        """Get messages while nobody looks at hTox. An iPhone doesn't run it then."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or not echo:
            phone.check("this needs Android and our own echo bot", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        echo.tell("while we look")
        phone.check("the open chat shows a new message", phone.shows("while we look", 60))
        time.sleep(3)
        phone.check("no notification tells us what we see", not phone.notified("while we look"))
        phone.home()
        done = echo.sent_files
        echo.show_avatar(png(64, 8, 2, zlib.compress((b"\0" + b"\xd0\x30\x30" * 64) * 64)))
        phone.check("hTox gets a new avatar in the background", phone.until(lambda: echo.sent_files > done, 60))
        time.sleep(3)
        phone.open()
        phone.check("the open chat shows the new avatar", phone.until(lambda: phone.count_pixels(0xd0, 0x30, 0x30) > 1000, 15))
        phone.shot("new-avatar")
        ways: list[tuple[str, Callable[[], None]]] = [
            ("in the background", lambda: None),
            ("while the phone sleeps", lambda: phone.sleep(True)),
            ("after a swipe in the recent apps", phone.swipe_away),
            ("after Android ended it", phone.kill),
            ("after an update", lambda: phone.install(phone.apk)),
            ("after the phone restarted", phone.restart),
        ]
        for when, leave in ways:
            phone.home()
            leave()
            begin = time.monotonic()
            text = f"message {when}"
            echo.tell(text)
            told = phone.until(lambda: phone.notified(text), 240)
            phone.check(f"a notification shows a message {when}", told, f"after {time.monotonic() - begin:.0f} s")
            if when == "while the phone sleeps":
                phone.sleep(False)
            if told:
                phone.notifications(True)
                phone.shot("notification-" + when.replace(" ", "-"))
                phone.check("a tap on it opens the chat", phone.tap_other("(?s).*" + re.escape(text)) and phone.shows("Message", 90)
                            and phone.shows(re.escape(text)))
                phone.check("then it's gone", phone.until(lambda: not phone.notified(text), 15))
                phone.notifications(False)
            phone.shot("chat-" + when.replace(" ", "-"))
            phone.open()
            phone.shows("Menu|Message", 90)

    def network(self) -> None:
        """Lose the network and get another one, as phones do many times a day."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or not echo:
            phone.check("this needs Android and our own echo bot", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        # How long the phone has no network, and what it gets after that.
        for name, seconds, wifi, data in (("a minute offline", 60, True, True), ("Wi-Fi went away", 0, False, True),
                                          ("Wi-Fi came back", 0, True, False), ("ten minutes offline", 600, True, True)):
            if seconds:
                phone.network(False, False)
                time.sleep(3)
                self.say(f"written for {name}")
                echo.tell(f"sent for {name}")
                phone.shot(name.replace(" ", "-"))
                time.sleep(seconds)
            phone.network(wifi, data)
            begin = time.monotonic()
            if not seconds:
                self.say(f"written when {name}")
                echo.tell(f"sent when {name}")
            word = "for" if seconds else "when"
            for what, shown in (("our message gets through", lambda: phone.count(f"written {word} {name}") >= 2),
                                ("we get a message", lambda: phone.count(f"sent {word} {name}") >= 1)):
                ok = phone.until(shown, 240)
                phone.check(f"{what} after {name}", ok, f"{time.monotonic() - begin:.0f} s")
        phone.hide_keyboard()
        self.to_chats()

    def moves(self, times: int = 15) -> None:
        """Change between Wi-Fi and mobile data many times, and measure how long a message and its answer take after that."""
        phone = self.p
        if not isinstance(phone, Android):
            phone.check("this needs Android", False)
            return
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        took: dict[str, list[float]] = {"mobile data": [], "Wi-Fi": []}
        for i in range(times):
            for name, waits in took.items():
                # Tox may find a better way to the friend meanwhile, or not.
                time.sleep((3, 15, 40)[i % 3])
                phone.network(name == "Wi-Fi", name != "Wi-Fi")
                begin = time.monotonic()
                text = f"{name} {i + 1}"
                self.say(text)
                phone.until(lambda: phone.count(re.escape(text)) >= 2, 120)
                waits.append(time.monotonic() - begin)
        for name, waits in took.items():
            phone.check(f"messages get through soon after a change to {name}", max(waits) < 30,
                        f"half of them within {statistics.median(waits):.0f} s, all: " + " ".join(f"{wait:.0f}" for wait in waits))
        phone.hide_keyboard()
        self.to_chats()

    def toxxi(self) -> None:
        """Link hTox to a toxxi that has the account, its friend and a long history."""
        if self.echo is None or self.home is None:
            self.p.check("this needs a toxxi and our own echo bot", False)
            return
        with tempfile.TemporaryDirectory(prefix="htox-walk-toxxi-") as folder:
            home = Toxxi(self.home, Path(folder))
            try:
                self.linked_to(home, self.echo)
            finally:
                (self.p.out / "toxxi.txt").write_text(home.screen())
                home.close()
            self.p.check("hTox says that it waits for toxxi", self.p.shows("Connecting to toxxi on .*", 90))
            self.p.shot("without-toxxi")

    def linked_to(self, home: Toxxi, echo: EchoBot, history: int = 1000) -> None:
        phone = self.p
        home.type("/nick Alma")
        home.type(f"/friend add {self.bot_id} hello")
        if not phone.check("toxxi finds the echo bot", home.shows(f"● {self.bot}", 120) is not None):
            return
        # toxxi only shows the name with the first of several messages.
        home.type(f"/query {self.bot}")
        home.type("hello")
        phone.check("the echo bot answers toxxi", home.shows(rf"{self.bot} \| hello", 60) is not None)
        echo.answers.extend((echo.friend, NORMAL, f"old {i}".encode()) for i in range(1, history + 1))
        phone.check(f"toxxi gets {history} messages", home.shows(rf"\| old {history}\b", 300) is not None)
        home.type("/group create Haskell")
        phone.check("toxxi makes a group", home.shows(r"\[\d:Haskell\]") is not None)
        home.type("/device pair")
        link = home.shows(LINK, 20)
        # Close the QR code.
        home.tmux("send-keys", "-t", "toxxi", "Escape")

        self.start()
        if not (link and phone.taps("Menu", "Add a profile", "Join an account") and phone.type_into("Link", link)):
            phone.check("hTox takes the link", False)
            return
        phone.hide_keyboard()
        phone.tap("Join")
        begin = time.monotonic()
        ok = phone.shows(self.bot, 240)
        phone.check("hTox gets the chats of toxxi", ok, f"after {time.monotonic() - begin:.0f} s")
        phone.check("hTox has the group of toxxi", phone.shows("Haskell", 60))
        phone.shot("linked")
        phone.tap(self.bot)
        phone.check("the newest message is there", phone.shows(f"old {history}", 120), f"after {time.monotonic() - begin:.0f} s")
        phone.shot("linked-chat")
        flings = 0
        while phone.count("old 1") == 0 and flings < 150:
            phone.drag(0.3, 0.8, 0.08)
            flings += 1
        phone.check("the first messages come from toxxi while we read", phone.count("old 1") > 0, f"{flings} flings")
        phone.shot("linked-oldest")
        phone.tap("Latest messages")

        home.type("/win 1")
        self.say("from the phone")
        phone.check("toxxi gets our message", home.shows(r"Alma \| from the phone", 60) is not None)
        self.answered("from the phone")
        phone.hide_keyboard()
        home.type("from the computer")
        phone.check("we see what toxxi writes, and the answer", phone.until(lambda: phone.count("from the computer") >= 2, 60))
        phone.shot("linked-both-ways")
        echo.send_file("notes.txt", b"From the echo bot\n" * 100)
        phone.check("a small file arrives by itself", phone.shows("notes.txt", 60) and phone.shows(RECEIVED, 60))
        phone.shot("linked-file")
        picture = phone.out / "linked.png"
        paint(picture, 1700)
        phone.add_picture(picture)
        before = len(echo.files)
        if phone.taps("Attach", "Gallery") and self.choose(f"{PICTURE}|linked.png") and phone.tap("Send"):
            begin = time.monotonic()
            came = phone.until(lambda: len(echo.files) > before, 180)
            phone.check("the echo bot gets our photo through toxxi", came, f"after {time.monotonic() - begin:.0f} s")
            echo.send_file("photo.png", picture.read_bytes())
            time.sleep(15)
            phone.check("the chat still shows its end", phone.count("Latest messages") == 0)
            phone.shot("linked-photos")

        if isinstance(phone, Android):
            # As if we left home and came back.
            for name, wifi in (("leaving the Wi-Fi", False), ("coming back to it", True)):
                phone.network(wifi, not wifi)
                begin = time.monotonic()
                home.type(f"toxxi, {name}")
                phone.check(f"we see what toxxi writes after {name}", phone.shows(f"toxxi, {name}", 120), f"after {time.monotonic() - begin:.0f} s")
                begin = time.monotonic()
                self.say(f"phone, {name}")
                phone.check(f"toxxi gets our message after {name}", home.shows(rf"phone, {name}", 60) is not None,
                            f"after {time.monotonic() - begin:.0f} s")
            phone.hide_keyboard()

        # The echo bot writes while hTox is closed.
        phone.stop()
        if isinstance(phone, Android):
            phone.forbid("RECORD_AUDIO", "CAMERA")
        echo.answers.extend((echo.friend, NORMAL, f"missed {i}".encode()) for i in range(1, 31))
        phone.check("toxxi gets messages while hTox is closed", home.shows(r"\| missed 30\b", 60) is not None)
        self.start()
        begin = time.monotonic()
        phone.check("the list shows the newest one after the start", phone.shows("missed 30", 120), f"after {time.monotonic() - begin:.0f} s")
        phone.check("the badge counts all of them", phone.shows("30", 60), f"after {time.monotonic() - begin:.0f} s")
        phone.shot("linked-missed")
        phone.tap(self.bot)
        phone.check("the chat has the messages from that time", phone.shows("missed 30", 30))
        phone.shot("linked-missed-chat")
        if isinstance(phone, Android):
            self.to_chats()
            phone.stop()
            phone.network(False, False)
            self.start()
            phone.check("the chats are there without a network", phone.shows(self.bot, 60))
            time.sleep(5)
            numbers = [text for text in phone.texts() if text.isdigit()]
            phone.check("what we have read is still read", not numbers, " ".join(numbers))
            phone.shot("linked-read-without-a-network")
            phone.network(True, False)
            phone.tap(self.bot)

        self.we_call(echo)
        self.bot_calls(echo)
        self.to_chats()

        phone.tap("Haskell")
        self.say("hello group")
        phone.hide_keyboard()
        home.type("/win 2")
        phone.check("toxxi has our message in the group", home.shows(r"Alma \| hello group", 60) is not None)
        phone.shot("linked-group")
        self.to_chats()

        phone.taps("Menu", "Profile")
        # The field has the name of the phone.
        if phone.type_into(r".+ \(hTox\)", "Kitchen tablet", clear=40):
            phone.hide_keyboard()
            phone.tap_far("Save")
            time.sleep(5)
        phone.shot("linked-profile")
        home.type("/device list")
        phone.check("toxxi knows the new name", home.shows("Kitchen tablet", 30) is not None)
        self.to_chats()

    def update(self) -> None:
        """Make chats with the old version, then install the new one over it."""
        assert self.old
        self.p.reset(self.old)
        self.make_friends()
        # An old version closed the keyboard when we were in.
        self.make_group(patient=True)
        self.make_device()
        self.send_picture()
        self.switch("Berta")
        if self.add_bot():
            self.say("hello")
            self.answered("hello")
            self.p.type_into("Message", "not sent yet")
            self.p.hide_keyboard()
        self.to_chats()
        self.p.taps("Menu", "Settings", "130%")
        self.p.tap_far("Typing indicators")
        self.p.shot("old-settings")
        typing = self.typing_indicators()
        self.to_chats()
        self.p.shot("old-chats")
        self.p.home()

        self.p.update()
        begin = time.monotonic()
        self.p.open()
        ok = self.p.shows("Menu", 120)
        self.p.check("the new version opens", ok, f"after {time.monotonic() - begin:.0f} s")
        self.p.shot("new-chats")
        self.online()
        self.p.check("the draft is in the list", self.p.shows(".*not sent yet.*"))
        self.p.tap(self.bot)
        self.p.check("the draft is in the message field", self.p.shows("not sent yet"))
        self.p.check("the messages with the echo bot are there", self.p.count("hello") >= 2)
        self.p.tap("Send")
        self.answered("not sent yet")
        self.to_chats()
        self.p.taps("Menu", "Settings")
        self.p.seek("Typing indicators")
        self.p.check("the settings are as before", self.typing_indicators() == typing, f"typing indicators: {typing}")
        self.p.shot("new-settings")
        self.to_chats()
        self.family_is_complete("after the update")

    def starts(self, count: int = 200) -> None:
        """Start hTox many times, sometimes as a new user, and count how often that fails."""
        phone = self.p
        problems = []
        shown: list[int] = []
        begin = time.monotonic()
        for i in range(count):
            # A new user has new keys and a new database. GHC once broke 1 of 150 such starts.
            if i % 2:
                phone.stop()
            else:
                phone.forget()
            logged = phone.follow()
            phone.open()
            opened = time.monotonic()
            started = phone.until(lambda: re.search(r"Started in|failed to start", logged()) is not None, 60)
            if time.monotonic() - opened > 10:
                phone.note(f"       start {i} took {time.monotonic() - opened:.0f} s")
            # Tox can still fail soon after that.
            time.sleep(0.5)
            failed = re.search(r"(failed to start|Main loop stopped): .*", logged())
            page = re.search(r"Displayed \S*Activity.*\+(?:(\d+)s)?(\d+)ms", logged())
            if page:
                shown.append(1000 * int(page[1] or 0) + int(page[2]))
            if failed or not started or not phone.pid():
                problems.append(f"start {i}: {failed.group() if failed else 'no sign of it'}")
                phone.note(f"       {problems[-1]}")
                phone.shot(f"start-{i}")
        phone.check(f"hTox starts {count} times", not problems, f"{time.monotonic() - begin:.0f} s, {len(problems)} failed")
        if shown:
            phone.note(f"       the first page shows after {statistics.median(shown):.0f} ms (median of {len(shown)})")

    def night(self, hours: float = 6) -> None:
        """Run hTox for hours with a message every minute, mostly in the background, and see whether it still works like at first."""
        phone, echo = self.p, self.echo
        if not isinstance(phone, Android) or not echo:
            phone.check("this needs Android and our own echo bot", False)
            return
        phone.keep_log()
        self.make_friends()
        self.make_group()
        self.make_device()
        self.switch("Berta")
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        phone.hide_keyboard()
        self.to_chats()
        phone.home()
        # The first hour fills caches and routing tables.
        used: list[tuple[float, float, int]] = []
        begin = time.monotonic()
        late = 0
        minutes = int(60 * hours)
        for minute in range(1, minutes + 1):
            echo.tell(f"minute {minute}")
            if not phone.until(lambda: echo.letter is None, 50):
                late += 1
                phone.note(f"       minute {minute} didn't arrive in 50 s")
            if minute % 30 == 0:
                used.append((time.monotonic() - begin, *usage(phone)))
                phone.note(f"       after {used[-1][0] / 3600:.1f} h: {used[-1][1]:.0f} s of CPU time, {used[-1][2]} MB")
                # Look at the chat for a moment, as a user does now and then.
                phone.open()
                phone.shows("Menu|Message", 60)
                phone.tap(self.bot)
                phone.check(f"minute {minute} is in the chat", phone.shows(f"minute {minute}", 30))
                for _ in range(5):
                    phone.drag(0.35, 0.75, 0.1)
                phone.shot(f"minute-{minute}")
                self.to_chats()
                phone.home()
            time.sleep(max(0, begin + 60 * minute - time.monotonic()))
        phone.check("messages arrive all the time", late <= minutes // 100, f"{late} of {minutes} came late")
        first, last = used[1], used[-1]
        phone.check("the memory doesn't grow", last[2] < 1.25 * first[2] + 10, f"{first[2]} MB, then {last[2]} MB")
        rates = [60 * (b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(used, used[1:])]
        phone.check("the CPU use doesn't grow", rates[-1] < 1.5 * rates[0] + 1, " ".join(f"{rate:.1f}" for rate in rates) + " s per minute")
        phone.open()
        phone.shows("Menu|Message", 60)
        self.to_chats()
        self.family_is_complete("after the night")

    def typing_indicators(self) -> bool | None:
        """Return whether the switch next to this text is on."""
        nodes = self.p.switches()
        text = self.p.look("Typing indicators")
        return min(nodes, key=lambda node: abs(node.at[1] - text.at[1])).on if text and nodes else None

    def taps(self) -> None:
        """A finger stays on the screen for longer than in our other taps, or the phone is busy while it's there."""
        phone = self.p
        self.start()
        # Only the first one is a button.
        names = ("Add a friend", "Add a friend or group")

        def works(name: str, seconds: float, busy: contextlib.AbstractContextManager[None] = contextlib.nullcontext()) -> bool:
            node = phone.find(name, 30)
            if node:
                with busy:
                    phone.hold_at(node.at, seconds)
            worked = node is not None and phone.shows("Send friend request", 8)
            self.to_chats()
            return worked

        for name in names:
            node = phone.find(name, 30)
            if node:
                (phone.out / f"listeners-{name.replace(' ', '-')}.txt").write_text(phone.listeners(node.at))
        # That took a while, and iOS ignores the first touch after two quiet minutes.
        works(names[0], 0.2)
        for name in names:
            for seconds in (0.06, 0.2, 0.45):
                worked = sum(works(name, seconds) for _ in range(3))
                phone.check(f"{name!r} reacts to taps of {seconds} s", worked == 3, f"{worked} of 3")
        if not isinstance(phone, IPhone):
            return
        for who, processes in (("hTox", [phone.process]), ("iOS", phone.system())):
            for stop in (0.15, 0.4):
                for name in names:
                    worked = sum(works(name, 0.06, phone.stutter(processes, stop)) for _ in range(10))
                    phone.check(f"{name!r} reacts while {who} stops for {stop} s at a time", worked == 10,
                                f"{worked} of 10, {len(processes)} processes")

    def pauses(self) -> None:
        """Tap on the screen after nobody touched it for two minutes."""
        phone = self.p
        if not isinstance(phone, IPhone):
            phone.check("this part is for iPhones", False)
            return
        phone.log_touches()
        said = phone.follow()
        self.start()
        if not phone.check("the log shows every touch", phone.until(lambda: "touches: watching" in said(), 20)):
            return
        lost = {"Add a friend": 0, "Add a friend or group": 0}
        rounds = 22
        for _ in range(rounds):
            # Only the first one is a button.
            for name in lost:
                node = phone.find(name, 30)
                time.sleep(130)
                if node:
                    phone.hold_at(node.at, 0.06)
                if not phone.shows("Send friend request", 6):
                    lost[name] += 1
                    phone.note(f"       lost a tap on {name!r} at {time.strftime('%H:%M:%S')}")
                self.to_chats()
        for name, count in lost.items():
            phone.check(f"{name!r} reacts after two minutes without a touch", count == 0, f"{count} of {rounds} lost")

    def numbers(self) -> None:
        self.start()
        self.online()
        self.add_bot()
        self.say("hello")
        self.answered("hello")
        self.p.hide_keyboard()
        self.to_chats()
        time.sleep(30)
        seconds, memory = usage(self.p)
        time.sleep(60)
        later, memory = usage(self.p)
        self.p.check("hTox hardly uses the CPU while nobody touches it", later - seconds < 6,
                     f"{later - seconds:.1f} s in 60 s, {memory} MB")


def usage(phone: Phone) -> tuple[float, int]:
    """Return the CPU time in seconds and the memory in MB."""
    if isinstance(phone, IPhone):
        # The simulator runs apps as normal processes.
        said = subprocess.run(["ps", "-o", "time=,rss=", "-p", phone.pid()], capture_output=True, text=True).stdout.split()
        if len(said) != 2:
            return 0, 0
        total = 0.0
        for part in said[0].split(":"):
            total = 60 * total + float(part)
        # iOS ends apps by their footprint. The other number leaves out decoded pictures.
        summary = subprocess.run(["vmmap", "-summary", phone.pid()], capture_output=True, text=True).stdout
        found = re.search(r"Physical footprint:\s+([\d.]+)([KMG])", summary)
        if not found:
            phone.note("       vmmap doesn't say the footprint")
            return total, int(said[1]) // 1024
        return total, int(float(found[1]) * {"K": 1 / 1024, "M": 1, "G": 1024}[found[2]])
    assert isinstance(phone, Android)
    fields = phone.emu.shell(f"cat /proc/{phone.pid()}/stat").rsplit(")", 1)[1].split()
    # This measures first and collects the garbage afterwards.
    phone.emu.shell(f"dumpsys meminfo {phone.package} > /dev/null; sleep 1")
    said = phone.emu.shell(f"dumpsys meminfo {phone.package}")
    with (phone.out / "meminfo.txt").open("a") as all_of_them:
        all_of_them.write(f"after {phone.shots} pictures\n{said}\n\n")
    # Android 11 has another name for it.
    memory = re.findall(r"TOTAL(?: PSS)?:\s+(\d+)", said)
    return (int(fields[11]) + int(fields[12])) / 100, int(memory[0]) // 1024 if memory else 0


def peak(phone: Phone) -> int:
    """Return the most memory in MB that hTox has needed since it started."""
    if isinstance(phone, IPhone):
        summary = subprocess.run(["vmmap", "-summary", phone.pid()], capture_output=True, text=True).stdout
        found = re.search(r"Physical footprint \(peak\):\s+([\d.]+)([KMG])", summary)
        return int(float(found[1]) * {"K": 1 / 1024, "M": 1, "G": 1024}[found[2]]) if found else 0
    assert isinstance(phone, Android)
    said = re.search(r"VmHWM:\s+(\d+)", phone.emu.shell(f"cat /proc/{phone.pid()}/status"))
    return int(said[1]) // 1024 if said else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--system", choices=("android", "ios"), default="android")
    parser.add_argument("--app", type=Path, required=True, help="the APK, or the app for the simulator")
    parser.add_argument("--old", type=Path, help="an older version, for the part update")
    bots = parser.add_mutually_exclusive_group(required=True)
    bots.add_argument("--toxcore", type=Path, help="a shared library for this machine, to run an echo bot here")
    bots.add_argument("--bot", type=lambda text: tuple(text.split(":")), help="another echo bot, as NAME:TOX_ID")
    parser.add_argument("--home", type=Path, help="a toxxi for this machine, for the part toxxi")
    parser.add_argument("--port", type=int, default=5554, help="of the emulator, so that several can run")
    parser.add_argument("--api", type=int, default=35, help="the Android in the emulator: 30 is Android 11, and 36 is Android 16")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("parts", nargs="+",
                        choices=("chat", "files", "move", "apps", "calls", "texts", "typing", "relay", "family", "people", "rules", "full", "options",
                                 "crowd", "photos", "odd", "heavy", "pages", "looks", "life", "away", "notices", "network", "moves", "numbers",
                                 "starts", "night", "pauses", "sound", "routes", "bluetooth", "toxxi", "update", "taps", "picks", "btox"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    # Also close the phone and delete its files when somebody stops us.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    echo = EchoBot(args.toxcore) if args.toxcore else None
    bot = (echo.name, echo.tox_id) if echo else args.bot
    with tempfile.TemporaryDirectory(prefix="htox-walk-", ignore_cleanup_errors=True) as work:
        phone: Phone = (IPhone(args.out, Path(work), args.app) if args.system == "ios"
                        else Android(args.out, Path(work), args.app, args.port, args.api))
        # Android keeps them, and each one should only count once.
        seen: set[str] = set()
        try:
            for part in args.parts:
                phone.note(f"{part}:")
                if part != args.parts[0]:
                    phone.reset()
                steps: Callable[[], None] = getattr(Walk(phone, bot, args.old, echo, args.home), part)
                try:
                    steps()
                except Exception as e:
                    traceback.print_exc()
                    phone.check(f"{part} runs to its end", False, repr(e))
                crashes = [line for line in phone.crashes() if line not in seen]
                seen.update(crashes)
                phone.check(f"no crash and no hang in {part}", not crashes, " | ".join(crashes[:3]))
                phone.save_log(f"log-{part}.txt")
        finally:
            phone.note(f"{len(phone.failures)} checks failed{': ' + '; '.join(phone.failures) if phone.failures else ''}")
            phone.close()
            if echo:
                echo.close()
    return min(len(phone.failures), 100)


if __name__ == "__main__":
    sys.exit(main())
