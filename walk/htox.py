#!/usr/bin/env python3
"""Use hTox like a person would.

  htox.py [--system android|ios] [--port PORT] --app APP [--old APP] (--toxcore LIBRARY | --bot NAME:TOX_ID) --out DIR PART...

The parts are chat, files, move, apps, calls, family, pages, life, away, numbers, starts, night, which takes 6 hours, update, which needs
an --old version, and btox, which needs bTox as the APP.
They run one after the other on the same phone, each with a new hTox. Pictures, logs and report.txt go to DIR. The exit code is
the number of failed checks.
"""

import argparse
import re
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from echobot import EchoBot
from phone import Android, IPhone, Node, Phone

TOX_ID = r"([0-9A-F]{4}\s){18}[0-9A-F]{4}"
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
    ("group-info", ["Haskell", "About the group"], "People"),
]
# These don't scroll down to more of the page.
SHORT = ("menu", "chat", "group")


class Walk:
    def __init__(self, phone: Phone, bot: tuple[str, str], old: Path | None = None, echo: EchoBot | None = None) -> None:
        self.p = phone
        self.bot, self.bot_id = bot
        self.old = old
        # The bot itself, if it's ours.
        self.echo = echo

    # ---- What a user does often ----

    def start(self, wait: float = 90) -> bool:
        """Open hTox after ending its process."""
        self.p.stop()
        self.p.open()
        self.p.shows("Menu|Try again", wait)
        ok = self.p.check("hTox opens and shows its chats", self.p.count("Menu") > 0)
        # Go on after an error, so that we see the rest too.
        return ok or (self.p.count("Try again") > 0 and self.p.tap("Try again") and self.p.shows("Menu", wait))

    def to_chats(self) -> bool:
        for _ in range(7):
            # The chats are also there behind the open menu.
            if self.p.until(lambda: self.p.count("Menu") > 0 and self.p.count("Close menu") == 0, 1.5):
                return True
            self.p.back()
        return self.p.check("Back leads to the chats", False)

    def online(self, timeout: float = 180) -> bool:
        begin = time.monotonic()
        ok = self.p.shows("Online.*", timeout)
        return self.p.check("the profile gets online", ok, f"after {time.monotonic() - begin:.0f} s")

    def profiles(self, name: str) -> list[Node]:
        """Open the menu and find the profiles with this name. A linked device comes after its home."""
        self.p.tap("Menu")
        self.p.check("the menu opens", self.p.shows("Close menu"))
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
        return self.p.check("the echo bot accepts us", ok, f"after {time.monotonic() - begin:.0f} s")

    def new_group(self, name: str) -> bool:
        if not (self.p.tap("Add a friend or group") and self.p.type_into("Name", name)):
            return False
        self.p.hide_keyboard()
        return self.p.tap_far("Start") and self.p.check(f"the group {name} opens", self.p.shows("About the group"))

    def say(self, text: str) -> bool:
        return self.p.type_into("Message", text) and self.p.tap("Send")

    def answered(self, text: str, timeout: float = 90) -> bool:
        """Wait until the echo bot has repeated a message."""
        ok = self.p.until(lambda: self.p.count(re.escape(text)) >= 2, timeout)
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

    def make_group(self) -> None:
        """Alma founds a group and invites Berta."""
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
            if self.p.check("Berta is in the group", self.p.shows("Message", 120)):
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
        self.p.save_screen(picture)
        self.p.add_picture(picture)
        self.switch("Alma")
        if self.p.taps("Berta", "Attach", "Gallery") and self.choose("Photo taken|Media item|Photo, |sent.png"):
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
        found = self.system_shows(pattern, 25 if isinstance(self.p, IPhone) else 8)
        # It may only show recent files first.
        for place in ("Browse$", "On My iPhone$", "Show roots$", "Downloads$"):
            folder = None if found else self.system_shows(place, 1)
            if folder:
                self.p.tap_at(folder.at, 3)
                found = self.system_shows(pattern, 5)
        self.p.shot("picker")
        if not self.p.check(f"the system shows {pattern!r}", found is not None) or not found:
            return False
        self.p.tap_at(found.at, 3)
        done = self.system_shows(r"(Add|Done|Select|Add \(1\)|Open)$", 1)
        if done and not self.p.look("Remove"):
            self.p.tap_at(done.at, 3)
        return True

    def save_file(self, what: str) -> None:
        """Say yes when the system asks where to save a file."""
        save = self.system_shows("(?i)save$")
        self.p.shot("saving")
        if self.p.check(f"the system asks where to save {what}", save is not None) and save:
            self.p.tap_at(save.at, 3)
        self.p.shot("saved")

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
        self.leave_group()
        self.start()
        self.family_is_complete("after a restart")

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
        self.menu_of_a_message()
        self.long_history()
        self.p.night(True)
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
            if isinstance(self.p, Android):
                # The system shows the copied text over our message field for a while.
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

    # ---- Calls ----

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
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("see https://tox.chat/ please")
        self.answered("see https://tox.chat/ please")
        self.p.hide_keyboard()
        if self.p.hold("see https://tox.chat/ please") and self.p.tap("Open https://tox.chat/"):
            time.sleep(5)
            self.p.shot("opened-link")
            if isinstance(self.p, Android):
                self.p.check("another app opens the link", len(self.p.others()) > 0)
            self.p.open()
            self.p.check("we're back in the chat", self.p.shows("Message", 30))

        self.p.place(52.5145, 13.3501)
        if self.p.taps("Attach", "Location"):
            self.p.check("our place is above the message field", self.p.shows("Remove", 40))
            self.p.shot("place-staged")
            self.p.tap("Send")
            time.sleep(5)
            self.p.shot("place-sent")

        if self.p.taps("Attach", "Camera"):
            time.sleep(5)
            self.p.shot("camera")
            if isinstance(self.p, Android):
                self.take_photo(self.p)
            elif self.p.look("Cancel"):
                self.p.tap("Cancel")
        self.to_chats()

        picture = self.p.out / "avatar.png"
        self.p.save_screen(picture)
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
            self.p.forbid("RECORD_AUDIO")
        self.start()
        self.online()
        if not self.add_bot():
            return
        self.say("hello")
        self.answered("hello")
        self.p.hide_keyboard()
        self.we_call(self.echo)
        self.bot_calls(self.echo)
        if isinstance(self.p, Android):
            self.bot_calls_in_background(self.p, self.echo)
        self.to_chats()
        self.p.tap("Calls")
        self.p.check("the list shows all calls", self.p.count(self.bot) >= (6 if isinstance(self.p, Android) else 3))
        self.p.shot("calls")

    def talks(self, echo: EchoBot, what: str) -> None:
        """Check that the echo bot hears us. We send 50 sounds a second."""
        before = echo.sounds
        self.p.until(lambda: echo.sounds > before, 30)
        before = echo.sounds
        time.sleep(3)
        self.p.check(what, echo.sounds - before > 100, f"{echo.sounds - before} sounds in 3 s")

    def hangs_up(self, echo: EchoBot) -> None:
        self.p.tap("Hang up")
        self.p.check("the echo bot hears that we hang up", self.p.until(lambda: not echo.in_call, 20))

    def we_call(self, echo: EchoBot) -> None:
        self.p.tap("Call")
        self.p.check("the system asks for the microphone", self.p.allow())
        self.talks(echo, "the echo bot hears us")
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
            ok = self.p.until(lambda: echo.pictures > 20, 60)
            self.p.check("the echo bot sees us", ok, f"{echo.pictures} pictures of {echo.picture_size}")
            time.sleep(3)
            self.p.shot("video-call")
            self.p.tap("Switch camera")
            time.sleep(5)
            before = echo.pictures
            time.sleep(3)
            self.p.check("it sees the other camera", echo.pictures - before > 10, f"{echo.pictures - before} pictures in 3 s")
            self.p.shot("other-camera")
            self.p.tap("Turn camera off")
            time.sleep(2)
            self.p.shot("camera-off")
        self.hangs_up(echo)
        self.p.check("the chat says how long we talked", self.p.shows(r"Outgoing (voice|video) call \(\d+:\d\d\)"))
        self.p.shot("after-the-call")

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
        phone.shot("ringing-over-another-app")
        phone.notifications(True)
        phone.shot("ringing-notification")
        if phone.check("we can answer there", phone.tap_other("Answer|Video")):
            self.talks(echo, "the echo bot hears us after we answer there")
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

    def pages(self) -> None:
        self.start()
        self.p.shot("empty")
        self.online()
        self.add_bot()
        self.say("hello")
        self.answered("hello")
        self.p.hide_keyboard()
        self.to_chats()
        self.new_group("Haskell")
        self.say("Welcome")
        self.p.hide_keyboard()
        self.to_chats()
        for look in ("light", "dark"):
            self.p.night(look == "dark")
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
        self.p.night(False)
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
        self.p.turn(True)
        self.p.check("the text is still there after turning the phone", self.p.shows("half a"))
        self.p.shot("turned")
        self.p.turn(False)
        self.p.check("and after turning it back", self.p.shows("half a"))
        self.p.hide_keyboard()
        self.p.home()
        time.sleep(5)
        self.p.open()
        self.p.check("hTox comes back to the same chat", self.p.shows("half a"))
        self.to_chats()
        self.p.check("the draft is in the list", self.p.shows(".*half a.*"))
        self.p.shot("draft-in-the-list")
        if isinstance(self.p, IPhone):
            self.frozen(self.p)
        self.start()
        self.online()
        self.p.tap(self.bot)
        self.p.check("the draft is there after a restart", self.p.shows("half a"))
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

    def update(self) -> None:
        """Make chats with the old version, then install the new one over it."""
        assert self.old
        self.p.reset(self.old)
        self.make_friends()
        self.make_group()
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
        begin = time.monotonic()
        for i in range(count):
            # A new user has new keys and a new database.
            if i % 4:
                phone.stop()
            else:
                phone.reset()
            logged = phone.follow()
            phone.open()
            started = phone.until(lambda: re.search(r"Started in|failed to start", logged()) is not None, 20)
            # Tox can still fail soon after that.
            time.sleep(0.5)
            failed = re.search(r"(failed to start|Main loop stopped): .*", logged())
            if failed and "32 bytes make a key" in failed.group() and isinstance(phone, Android):
                # This only happens where the emulator translates ARM code. A real phone had 300 good starts.
                phone.note(f"       start {i}: {failed.group()} (a problem of the emulator)")
            elif failed or not started or not phone.pid():
                problems.append(f"start {i}: {failed.group() if failed else 'no sign of it'}")
                phone.note(f"       {problems[-1]}")
                phone.shot(f"start-{i}")
        phone.check(f"hTox starts {count} times", not problems, f"{time.monotonic() - begin:.0f} s, {len(problems)} failed")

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
        return total, int(said[1]) // 1024
    assert isinstance(phone, Android)
    fields = phone.emu.shell(f"cat /proc/{phone.pid()}/stat").rsplit(")", 1)[1].split()
    memory = re.findall(r"TOTAL PSS:\s+(\d+)", phone.emu.shell(f"dumpsys meminfo {phone.package}"))
    return (int(fields[11]) + int(fields[12])) / 100, int(memory[0]) // 1024 if memory else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--system", choices=("android", "ios"), default="android")
    parser.add_argument("--app", type=Path, required=True, help="the APK, or the app for the simulator")
    parser.add_argument("--old", type=Path, help="an older version, for the part update")
    bots = parser.add_mutually_exclusive_group(required=True)
    bots.add_argument("--toxcore", type=Path, help="a shared library for this machine, to run an echo bot here")
    bots.add_argument("--bot", type=lambda text: tuple(text.split(":")), help="another echo bot, as NAME:TOX_ID")
    parser.add_argument("--port", type=int, default=5554, help="of the emulator, so that several can run")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("parts", nargs="+",
                        choices=("chat", "files", "move", "apps", "calls", "family", "pages", "life", "away", "numbers", "starts", "night", "update",
                                 "btox"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    echo = EchoBot(args.toxcore) if args.toxcore else None
    bot = (echo.name, echo.tox_id) if echo else args.bot
    with tempfile.TemporaryDirectory(prefix="htox-walk-", ignore_cleanup_errors=True) as work:
        phone: Phone = (IPhone(args.out, Path(work), args.app) if args.system == "ios"
                        else Android(args.out, Path(work), args.app, args.port))
        try:
            for part in args.parts:
                phone.note(f"{part}:")
                if part != args.parts[0]:
                    phone.reset()
                steps: Callable[[], None] = getattr(Walk(phone, bot, args.old, echo), part)
                try:
                    steps()
                except Exception as e:
                    traceback.print_exc()
                    phone.check(f"{part} runs to its end", False, repr(e))
                crashes = phone.crashes()
                phone.check(f"no crash and no hang in {part}", not crashes, " | ".join(crashes[:3]))
            phone.save_log()
        finally:
            phone.note(f"{len(phone.failures)} checks failed{': ' + '; '.join(phone.failures) if phone.failures else ''}")
            phone.close()
            if echo:
                echo.close()
    return min(len(phone.failures), 100)


if __name__ == "__main__":
    sys.exit(main())
