"""A phone with an app on it, and what a user does with them. The phone is an Android emulator or an iPhone simulator."""

import contextlib
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The clients repository, for ./test and the driver.
ROOT = Path(os.environ.get("CLIENTS", Path(__file__).resolve().parent.parent))
# Reads Android's screen. Without it, we use uiautomator, which can't read a page that changes all the time.
DUMP = Path(__file__).resolve().parent / "dump.jar"
# It connects headsets to the phone.
OUTPUT = Path(__file__).resolve().parent / "output.jar"
# Of the emulator.
SCREEN = (1080, 2400)


@dataclass(frozen=True)
class Node:
    """A text on the screen, where to tap for it, and whether it's a switch that's on."""

    text: str
    at: tuple[int, int]
    on: bool | None = None


class Phone(ABC):
    # The address of this machine for an app on the phone.
    here = "127.0.0.1"

    def __init__(self, out: Path) -> None:
        self.out = out
        self.report: list[str] = []
        self.failures: list[str] = []
        self.shots = 0
        self.started = time.monotonic()

    # ---- Results ----

    def note(self, line: str) -> None:
        print(f"    [{time.monotonic() - self.started:4.0f} s] {line}", flush=True)
        self.report.append(line)
        (self.out / "report.txt").write_text("\n".join(self.report) + "\n")

    def check(self, what: str, ok: bool, more: str = "") -> bool:
        self.note(f"{'ok    ' if ok else 'FAILED'} {what}{f' ({more})' if more else ''}")
        if not ok:
            self.failures.append(what)
            self.shot("failed-" + re.sub(r"\W+", "-", what)[:50])
            self.note(f"       the screen says {self.texts()}")
            # The log itself only comes when the phone is done, which can take hours.
            if crashes := self.crashes():
                self.note(f"       crashes so far: {' | '.join(crashes[-4:])[:800]}")
        return ok

    def shot(self, name: str) -> None:
        self.shots += 1
        self.save_screen(self.out / f"{self.shots:03d}-{name}.png")

    # ---- What each system does in its own way ----

    @abstractmethod
    def nodes(self) -> list[Node]:
        """Return the texts of the app on the screen. What's on top comes last."""

    @abstractmethod
    def switches(self) -> list[Node]:
        """Return all switches."""

    @abstractmethod
    def others(self) -> list[Node]:
        """Return the texts of the system, e.g. its questions and notifications."""

    @abstractmethod
    def save_screen(self, path: Path) -> None: ...

    @abstractmethod
    def tap_at(self, at: tuple[int, int], wait: float = 1.5) -> None: ...

    @abstractmethod
    def hold_at(self, at: tuple[int, int], seconds: float = 1) -> None: ...

    def listeners(self, at: tuple[int, int]) -> str:
        """Return what waits for touches at a place, from there up to the window."""
        return ""

    @abstractmethod
    def screen_size(self) -> tuple[int, int]: ...

    @abstractmethod
    def drag(self, start: float, end: float, seconds: float) -> None:
        """Drag in the middle of the screen, between two heights from 0 (top) to 1. A short drag is a fling."""

    @abstractmethod
    def write(self, text: str) -> None:
        """Type into the field with the cursor."""

    @abstractmethod
    def delete(self, count: int) -> None:
        """Delete characters from the end of the field with the cursor."""

    @abstractmethod
    def keyboard_shown(self) -> bool: ...

    @abstractmethod
    def hide_keyboard(self) -> None: ...

    @abstractmethod
    def back(self) -> None: ...

    @abstractmethod
    def home(self) -> None: ...

    @abstractmethod
    def open(self) -> None:
        """Start the app or bring it to the front."""

    @abstractmethod
    def stop(self) -> None:
        """End the process of the app."""

    @abstractmethod
    def install(self, app: Path) -> None: ...

    @abstractmethod
    def reset(self, app: Path | None = None) -> None:
        """Make the app forget everything. This can also install another version of it."""

    def forget(self) -> None:
        """Delete what the app has saved, as if it was new."""
        self.reset()

    @abstractmethod
    def update(self) -> None:
        """Install the app over an older version of it."""

    @abstractmethod
    def pid(self) -> str: ...

    @abstractmethod
    def follow(self) -> Callable[[], str]:
        """Return a function that gives us what the app logs from now on."""

    @abstractmethod
    def allow(self, what: str = "microphone") -> bool:
        """Wait until the system asks whether the app may use something, and say yes."""

    @abstractmethod
    def night(self, on: bool) -> None: ...

    @abstractmethod
    def small(self, on: bool) -> bool:
        """Be a phone with the smallest screen that people still use, 320 x 568. Return whether this phone can do that."""

    @abstractmethod
    def large_text(self, on: bool) -> None:
        """Choose the largest text in the settings of the system."""

    @abstractmethod
    def turn(self, wide: bool) -> None: ...

    @abstractmethod
    def place(self, latitude: float, longitude: float) -> None:
        """Tell the phone where it is."""

    @abstractmethod
    def add_picture(self, picture: Path) -> None:
        """Put a picture into the gallery."""

    @abstractmethod
    def add_file(self, file: Path) -> None:
        """Put a file where the system's dialog finds it."""

    @abstractmethod
    def paste(self) -> None:
        """Paste what was copied into the field with the cursor."""

    def fling(self, down: bool) -> None:
        """Scroll as far as one quick movement goes. On a slow phone, Android makes a tap of a shorter one."""
        self.drag(*((0.75, 0.25) if down else (0.25, 0.75)), 0.25)

    @abstractmethod
    def crashes(self) -> list[str]: ...

    @abstractmethod
    def save_log(self, name: str) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    # ---- Reading the screen ----

    def texts(self) -> list[str]:
        return [node.text for node in self.nodes()]

    def look(self, pattern: str) -> Node | None:
        """Return the last text that matches, which is on top of the others."""
        return next((node for node in reversed(self.nodes()) if re.fullmatch(pattern, node.text, re.DOTALL)), None)

    def find(self, pattern: str, timeout: float = 15) -> Node | None:
        end = time.monotonic() + timeout
        while True:
            node = self.look(pattern)
            if node or time.monotonic() > end:
                return node
            time.sleep(0.5)

    def shows(self, pattern: str, timeout: float = 15) -> bool:
        return self.find(pattern, timeout) is not None

    def count(self, pattern: str) -> int:
        return sum(bool(re.fullmatch(pattern, text, re.DOTALL)) for text in self.texts())

    def until(self, condition: Callable[[], bool], timeout: float) -> bool:
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > end:
                return False
            time.sleep(1)
        return True

    def tap_other(self, pattern: str, timeout: float = 15, wait: float = 0) -> bool:
        """Tap something that isn't part of the app, e.g. on a notification or a question of the system. `wait` gives it
        time to slide in."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            node = next((node for node in self.others() if re.fullmatch(pattern, node.text)), None)
            if node:
                time.sleep(wait)
                self.tap_at(node.at, 3)
                return True
            time.sleep(0.5)
        return False

    def seek(self, pattern: str, pages: int = 8) -> Node | None:
        """Find a text on the page, and scroll for it if needed, first down and then up."""
        for start, end in ((0.7, 0.35), (0.35, 0.7)):
            for _ in range(pages):
                node = self.find(pattern, 1)
                # The home bar at the bottom takes our taps.
                if node and node.at[1] < 0.94 * self.screen_size()[1]:
                    return node
                before = self.texts()
                self.drag(start, end, 0.4)
                time.sleep(1)
                if self.texts() == before:
                    if node:
                        # The page can move a little, although the texts are the same.
                        return self.find(pattern, 1)
                    break
        return self.find(pattern, 1)

    # ---- Touching it ----

    def tap(self, pattern: str, timeout: float = 30) -> bool:
        node = self.find(pattern, timeout)
        if node is None:
            return self.check(f"there is {pattern!r} to tap", False)
        self.tap_at(node.at)
        return True

    def tap_far(self, pattern: str) -> bool:
        """Tap something that may be further down the page."""
        node = self.seek(pattern)
        if node is None:
            return self.check(f"there is {pattern!r} on the page", False)
        self.tap_at(node.at)
        return True

    def wait_for(self, pattern: str, tapped: str) -> bool:
        """Wait for a text after we tapped another one. If it doesn't come up, we repeat the tap.

        Simulators can lose the first tap after a few quiet minutes."""
        if not self.shows(pattern, 20) and self.look(tapped):
            self.note(f"       {pattern!r} didn't come up, so we tap {tapped!r} again")
            self.tap(tapped)
        return self.shows(pattern)

    def taps(self, *patterns: str) -> bool:
        """Tap one thing after the other."""
        last = ""
        for pattern in patterns:
            if last:
                self.wait_for(pattern, last)
            if not self.tap(pattern):
                return False
            last = pattern
        return True

    def hold(self, pattern: str) -> bool:
        node = self.find(pattern, 30)
        if node is None:
            return self.check(f"there is {pattern!r} to hold", False)
        self.hold_at(node.at)
        time.sleep(1.5)
        return True

    def type_into(self, pattern: str, text: str, clear: int = 0) -> bool:
        """Tap a field and type. `clear` is the most characters that are in it already."""
        node = self.seek(pattern)
        if node is None:
            return self.check(f"there is a field {pattern!r}", False)
        self.tap_at(node.at)
        if not self.until(self.keyboard_shown, 20):
            return self.check(f"the keyboard opens for {pattern!r}", False)
        if clear:
            self.delete(clear)
        self.write(text)
        # The text can come late if the phone is slow, or the keyboard deletes some of it. We
        # can't see that for passwords. It may also begin with a capital letter.
        if not re.search("assword|\u2022", pattern) and not self.until(lambda: self.count("(?i)" + re.escape(text)) > 0, 15):
            self.note(f"       {text!r} isn't in the field, so we type it again")
            self.delete(len(text))
            self.write(text)
        time.sleep(1)
        return True


class Headset:
    """A Bluetooth headset next to the phone (headset.py)."""

    def __init__(self, command: list[str], said: Path) -> None:
        self.file = said
        with said.open("w") as output:
            self.running = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)

    def __enter__(self) -> "Headset":
        return self

    def __exit__(self, *_: object) -> None:
        self.running.terminate()
        self.running.wait()

    def said(self) -> list[str]:
        # Python and Bumble also write there, such as warnings.
        return re.findall("^headset: (.*)", self.file.read_text(), re.M)

    def button(self) -> None:
        """Give the sound of a call back to the phone."""
        self.running.send_signal(signal.SIGUSR1)


class Android(Phone):
    """An emulator from ./test."""

    here = "10.0.2.2"

    def __init__(self, out: Path, work: Path, apk: Path, port: int = 5554, api: int = 35) -> None:
        super().__init__(out)
        self.api = api
        self.screen = SCREEN
        self.t = script(port, work, api)
        self.emu = self.t.Emulator(work)
        self.package = ""
        self.calm_down()
        if DUMP.exists():
            self.emu.adb("push", str(DUMP), "/data/local/tmp/dump.jar")
        self.check("the phone has Wi-Fi", self.join_wifi())
        self.apk = apk
        # The crashes before the phone restarted.
        self.lost: list[str] = []
        self.logging: subprocess.Popen[bytes] | None = None
        self.heads_up(False)
        self.install(apk)

    def calm_down(self) -> None:
        """Turn off the accessibility service that ./test needs for some toolkits. Each time we read the screen, Android stops
        and starts it. Then it cancels the touch that's going on, and a new window may never get the keyboard. Also hide
        "System UI isn't responding", which covers the app after a restart on a slow machine, and keep more of the log."""
        self.emu.shell("settings delete secure enabled_accessibility_services; settings put secure accessibility_enabled 0;"
                       " settings put global hide_error_dialogs 1; logcat -G 16M;"
                       # Google's own apps download 250 MB on a Wi-Fi without a data limit, and disturb our calls.
                       " cmd netpolicy set metered-network AndroidWifi true")
        # It's still busy with its own start. Android closes an app that doesn't react for 5 seconds then.
        self.until(lambda: self.idle() > 0.3, 120)

    def idle(self) -> float:
        """Return in which part of the last 3 seconds the processors had nothing to do."""
        before = self.ticks()
        time.sleep(3)
        after = self.ticks()
        return (after[3] - before[3]) / max(1, sum(after) - sum(before))

    def ticks(self) -> list[int]:
        """Return for how long the processors did what. The fourth number is the time without work."""
        return [int(n) for n in str(self.emu.shell("head -1 /proc/stat")).split()[1:]]

    def join_wifi(self) -> bool:
        """Wait for the emulator's Wi-Fi. Android doesn't always join it again by itself, and turns Wi-Fi off if it breaks."""
        for _ in range(3):
            if self.until(lambda: self.transport() == "WIFI", 20):
                return True
            self.emu.shell("svc wifi enable; cmd wifi connect-network AndroidWifi open")
        return self.until(lambda: self.transport() == "WIFI", 20)

    def install(self, app: Path) -> None:
        self.package = self.t.run_out([self.emu.aapt2, "dump", "packagename", str(app)])
        said = self.emu.adb("install", "-r", "-g", str(app), timeout=600).strip()
        self.check(f"{app.name} installs", "Success" in said, said.splitlines()[-1] if said else "no answer")

    def dump(self) -> str | None:
        """Return the window that the user is in, as XML."""
        if DUMP.exists():
            said = str(self.emu.shell("CLASSPATH=/data/local/tmp/dump.jar:/system/framework/uiautomator.jar"
                                      " app_process /system/bin Dump"))
            start, end = said.find("<?xml"), said.rfind("</hierarchy>")
            if 0 <= start < end:
                return said[start:end] + "</hierarchy>"
            print(f"    dump.jar doesn't work: {said[:300]}", flush=True)
        window: str | None = self.emu.window()
        return window

    def window(self) -> list[tuple[str, Node]]:
        """Return everything on the screen with its package."""
        window = self.dump()
        found = []
        for node in ET.fromstring(window).iter("node") if window else []:
            left, top, right, bottom = map(int, re.findall(r"\d+", node.get("bounds", "0,0,0,0")))
            on = node.get("checked") == "true" if node.get("checkable") == "true" else None
            for text in {node.get("text", ""), node.get("content-desc", "")} - {""}:
                found.append((node.get("package", ""), Node(text, ((left + right) // 2, (top + bottom) // 2), on)))
        return found

    def nodes(self) -> list[Node]:
        window = self.dump()
        return [Node(text, at) for text, at in self.t.screen_nodes(window, self.package)] if window else []

    def switches(self) -> list[Node]:
        # They don't have a text of their own.
        window = self.dump()
        found = []
        for node in ET.fromstring(window).iter("node") if window else []:
            if node.get("checkable") == "true":
                left, top, right, bottom = map(int, re.findall(r"\d+", node.get("bounds", "0,0,0,0")))
                found.append(Node("", ((left + right) // 2, (top + bottom) // 2), node.get("checked") == "true"))
        return found

    def others(self) -> list[Node]:
        return [node for package, node in self.window() if package != self.package]

    def answer(self, pattern: str, timeout: float = 15) -> bool:
        """Answer a question of the system. While it still slides in, it ignores taps, or the app behind it gets them."""
        tries = 0
        while tries < 5 and self.tap_other(pattern, 3 if tries else timeout, 1):
            tries += 1
        return tries > 0

    def allow(self, what: str = "microphone") -> bool:
        return self.answer("While using the app|Allow")

    def busy(self, on: bool, nice: int = 0) -> None:
        """Keep the processors busy with other programs, or stop them again. New Androids count all threads of an app as one
        program. So with nice = 0, each of ours gets as much time as the whole app, and with 10, all together do."""
        file = "/data/local/tmp/walk-busy.sh"
        if on:
            self.emu.shell(f"echo 'while :; do :; done' > {file};"
                           f" for i in $(seq 8); do nohup nice -n {nice} sh {file} < /dev/null > /dev/null 2>&1 & done")
        else:
            # The brackets keep pkill from finding its own shell.
            self.emu.shell("pkill -f walk-bus[y].sh")

    def used(self) -> Counter[str]:
        """Return how much processor time the threads of the app have used so far, by name, in hundredths of a second."""
        used: Counter[str] = Counter()
        said = self.emu.shell(f"run-as {self.package} sh -c 'cat /proc/{self.pid()}/task/*/stat' 2> /dev/null")
        for name, fields in re.findall(r"^\d+ \((.*)\) (.*)$", said, re.M):
            ticks = fields.split()
            used[name] += int(ticks[11]) + int(ticks[12])
        return used

    def silence(self) -> float:
        """Return how many seconds of silence Android put into our call, because the next sound came too late."""
        tracks = self.emu.shell("dumpsys media.audio_flinger")
        # If a track is late, it isn't active for a moment. Android 16 also shows the user of the process.
        found = re.search(rf"^ +[A-Z]* +\d+ +(?:yes|no) +{self.pid()}(?:/ *\d+)? .* 48000 +\w +2 .* [0-9A-F]{{8}} +\d+\S? +\d+ +[A-Za-z] +(\d+)", tracks, re.M)
        return int(found[1]) / 48000 if found else -1

    def outputs(self) -> bool:
        """Give the phone an earpiece, and room for headsets. An emulator only has a loudspeaker and a microphone. Its driver doesn't
        know any other device and goes on with these, but Android and the app switch between them as on a real phone. The driver
        refuses to record from others, so the microphones of headsets belong to the one that records the screen, and are silent."""
        self.emu.adb("root")
        self.emu.adb("wait-for-device")
        self.emu.adb("push", str(OUTPUT), "/data/local/tmp/output.jar")

        def change(file: str, *changes: tuple[str, str]) -> None:
            """Show Android another version of one of its files, which can't be written."""
            text = self.emu.shell(f"cat /vendor/etc/{file}")
            for before, after in changes:
                text = text.replace(before, after)
            (self.out / file).write_text(text + "\n")
            self.emu.adb("push", str(self.out / file), f"/data/local/tmp/{file}")
            self.emu.shell(f"cd /data/local/tmp; chmod 644 {file}; chcon u:object_r:vendor_configs_file:s0 {file};"
                           f" mount --bind /data/local/tmp/{file} /vendor/etc/{file}")

        outputs = ("EARPIECE", "WIRED_HEADSET", "WIRED_HEADPHONE", "USB_HEADSET", "USB_DEVICE", "BLUETOOTH_SCO_HEADSET")
        change("primary_audio_policy_configuration.xml",
               ("<item>Speaker</item>", "<item>Speaker</item><item>EARPIECE</item>"),
               ("</devicePorts>", "".join(f'<devicePort tagName="{name}" type="AUDIO_DEVICE_OUT_{name}" role="sink"/>\n' for name in outputs)
                + "</devicePorts>"),
               ("</routes>", "".join(f'<route type="mix" sink="{name}" sources="primary output"/>\n' for name in outputs) + "</routes>"))
        microphones = ("WIRED_HEADSET", "USB_HEADSET", "BLUETOOTH_SCO_HEADSET")
        change("r_submix_audio_policy_configuration.xml",
               ("</mixPorts>", """<mixPort name="headset" role="sink">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="48000" channelMasks="AUDIO_CHANNEL_IN_STEREO"/>
                    </mixPort></mixPorts>"""),
               ("</devicePorts>", "".join(f'<devicePort tagName="{name}" type="AUDIO_DEVICE_IN_{name}" role="source"/>\n' for name in microphones)
                + "</devicePorts>"),
               ("</routes>", f'<route type="mix" sink="headset" sources="{",".join(microphones)}"/></routes>'))
        self.emu.shell("setprop ctl.restart audioserver")
        ready = self.until(lambda: "AUDIO_DEVICE_OUT_EARPIECE" in self.emu.shell("dumpsys media.audio_policy"), 30)
        (self.out / "sound.txt").write_text(self.emu.shell("dumpsys media.audio_policy"))
        return self.check("the phone has an earpiece", ready)

    def plug(self, name: str, on: bool) -> None:
        """Connect a headset or disconnect it: wired, headphones, usb or usb-headset."""
        said = self.emu.shell(f"CLASSPATH=/data/local/tmp/output.jar app_process /system/bin Output {name} {'on' if on else 'off'} 2>&1")
        if f"{name} is" not in said:
            self.note(f"       output.jar says {said[:300]!r}")
        time.sleep(2)

    def headset(self, program: list[str], *options: str) -> Headset:
        """Switch on a Bluetooth headset next to the phone. It remembers the phone that it was paired with."""
        radio = re.search(r"grpc.port=(\d+)", (Path(tempfile.gettempdir()) / "netsim.ini").read_text())
        assert radio, "the simulated radio doesn't say its port"
        said = self.out / f"headset-{len(list(self.out.glob('headset-*.txt')))}.txt"
        return Headset([*program, radio[1], str(self.out / "headset-keys.json"), *options], said)

    def output(self) -> str:
        """Return where Android plays our sound, such as EARPIECE."""
        # The first thread of Android's mixer plays. The others are for phone calls, and for microphones, which also know the output.
        found = re.search(r"Output devices?: .*?AUDIO_DEVICE_OUT_(\w+)", self.emu.shell("dumpsys media.audio_flinger"))
        return found[1] if found else "nowhere"

    def microphone(self) -> str:
        """Return where Android records us, such as BUILTIN_MIC."""
        found = re.search(r"Input device: .*?AUDIO_DEVICE_IN_(\w+)", self.emu.shell("dumpsys media.audio_flinger"))
        return found[1] if found else "nowhere"

    def ear(self, near: bool) -> bool:
        """Hold the phone to an ear, or take it away. Returns whether the screen is on then."""
        self.emu.adb("emu", "sensor", "set", "proximity", "0" if near else "5")
        time.sleep(3)
        return "mScreenState=ON" in self.emu.shell("dumpsys display")

    def grant(self, permission: str) -> None:
        """Give a permission like in the settings of the system."""
        self.emu.shell(f"pm grant {self.package} android.permission.{permission}")

    def forbid(self, *permissions: str) -> None:
        """Make the app ask for these again, as after a normal installation. This also stops it."""
        for name in permissions:
            self.emu.shell(f"pm revoke {self.package} android.permission.{name};"
                           f" pm clear-permission-flags {self.package} android.permission.{name} user-set user-fixed")

    def full_screen(self, on: bool) -> None:
        """Let calls cover the lock screen, or not."""
        mode = "allow" if on else "deny"
        said = self.emu.shell(f"for who in '{self.package}' '--uid {self.package}'; do cmd appops set $who USE_FULL_SCREEN_INTENT {mode}; done 2>&1;"
                              f" cmd appops get {self.package} USE_FULL_SCREEN_INTENT 2>&1")
        self.note(f"       full screen for calls: {said!r}")

    def notifications(self, shown: bool) -> None:
        """Open or close the list of notifications."""
        self.emu.shell(f"cmd statusbar {'expand-notifications' if shown else 'collapse'}")
        time.sleep(3)

    def heads_up(self, on: bool) -> None:
        """Let new notifications slide down over the app, or not. They cover the buttons that we want to tap."""
        self.emu.shell(f"settings put global heads_up_notifications_enabled {int(on)}")

    def notified(self, text: str) -> bool:
        """Check whether a notification of any app has this text."""
        return text in self.emu.shell("dumpsys notification --noredact | grep -E 'android.(title|text)'")

    def lock(self) -> None:
        self.emu.shell("input keyevent KEYCODE_SLEEP")
        time.sleep(4)

    def sleep(self, on: bool) -> None:
        """Make the phone sleep like on a table at night, or wake it up."""
        if on:
            self.lock()
            self.emu.shell("dumpsys battery unplug; dumpsys deviceidle force-idle")
        else:
            self.emu.shell("dumpsys deviceidle unforce; dumpsys battery reset")
            self.unlock()

    def network(self, wifi: bool, data: bool) -> None:
        """Turn Wi-Fi and mobile data on or off, and wait until Android uses the right one."""
        for what, on in (("wifi", wifi), ("data", data)):
            self.emu.shell(f"svc {what} {'enable' if on else 'disable'}")
        used = "WIFI" if wifi else "CELLULAR" if data else ""
        names = {"WIFI": "Wi-Fi", "CELLULAR": "mobile data", "": "no network"}
        ok = self.join_wifi() if wifi else self.until(lambda: self.transport() == used, 30)
        if not ok and used == "CELLULAR":
            # The emulator's modem doesn't always connect the first time.
            self.emu.shell("svc data disable")
            time.sleep(3)
            self.emu.shell("svc data enable")
            ok = self.until(lambda: self.transport() == used, 30)
        self.check(f"the phone has {names[used]}", ok, self.transport())

    def transport(self) -> str:
        """Return what Android's default network uses, like WIFI, or nothing if there is none."""
        said = self.emu.shell("dumpsys connectivity")
        default = re.search(r"Active default network: (\d+)", said)
        used = default and re.search(rf"network\{{{default[1]}\}}.*?Transports: (\w+)", said)
        return used[1] if used else ""

    def swipe_away(self) -> None:
        """Do what a user does with an app in the list of recent apps."""
        tasks = self.emu.shell("am stack list")
        task = re.search(rf"taskId=(\d+): {re.escape(self.package)}/", tasks)
        if self.check("the app is in the recent apps", task is not None, "" if task else tasks) and task:
            self.emu.shell(f"am stack remove {task[1]}")

    def kill(self) -> None:
        """End the process like Android does when it needs the memory."""
        before = self.pid()
        # On Android 11, run-as may not do that.
        self.emu.shell(f"run-as {self.package} kill -9 {before}" if self.api >= 31 else f"su 0 kill -9 {before}")
        self.check("the process ends", self.until(lambda: self.pid() != before, 10))

    def restart(self) -> None:
        """Restart the phone."""
        self.lost += self.crashes()
        self.save_log("log-before-the-restart.txt")
        self.emu.adb("reboot")
        time.sleep(10)
        self.emu.boot()
        self.calm_down()
        self.check("the phone has Wi-Fi", self.join_wifi())

    def awake(self) -> bool:
        return "mWakefulness=Awake" in self.emu.shell("dumpsys power | grep mWakefulness=")

    def unlock(self) -> None:
        self.emu.shell("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
        time.sleep(2)

    def save_screen(self, path: Path) -> None:
        screen = subprocess.run([self.emu.adb_path, "-s", self.emu.serial, "exec-out", "screencap -p"], env=self.emu.env,
                                capture_output=True)
        path.write_bytes(screen.stdout)

    def count_pixels(self, red: int, green: int, blue: int) -> int:
        """Count the pixels of exactly this colour on the screen."""
        screen = subprocess.run([self.emu.adb_path, "-s", self.emu.serial, "exec-out", "screencap"], env=self.emu.env, capture_output=True)
        return screen.stdout.count(bytes((red, green, blue, 255)))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int) -> None:
        self.emu.shell(f"input swipe {x1} {y1} {x2} {y2} {ms}")

    def tap_at(self, at: tuple[int, int], wait: float = 1.5) -> None:
        self.emu.shell(f"input tap {at[0]} {at[1]}")
        time.sleep(wait)

    def touch(self, at: tuple[int, int], seconds: float = 0.1) -> None:
        """Touch something that belongs to the system. On Android 11, the dialog for files ignores `input`, because it doesn't
        say that it's a finger. Newer systems take touches from the console for a pen."""
        if self.api >= 31:
            return self.tap_at(at, 0) if seconds < 0.5 else self.hold_at(at, seconds)
        for down in (1, 0):
            self.emu.adb("emu", "event", "mouse", str(at[0]), str(at[1]), "0", str(down))
            time.sleep(seconds if down else 0.1)

    def hold_at(self, at: tuple[int, int], seconds: float = 1) -> None:
        self.swipe(*at, *at, int(1000 * seconds))

    def screen_size(self) -> tuple[int, int]:
        return self.screen

    def drag(self, start: float, end: float, seconds: float) -> None:
        width, height = self.screen_size()
        self.swipe(width // 2, int(height * start), width // 2, int(height * end), int(1000 * seconds))

    def write(self, text: str) -> None:
        self.emu.shell("input keyevent KEYCODE_MOVE_END")
        for i in range(0, len(text), 16):
            self.emu.shell("input text " + repr(text[i:i + 16].replace(" ", "%s")))

    def delete(self, count: int) -> None:
        self.emu.shell("input keyevent KEYCODE_MOVE_END")
        self.emu.shell("input keyevent " + "67 " * count)

    def keyboard_shown(self) -> bool:
        # Android 11 doesn't list the keyboard among the insets.
        if self.api < 31:
            return "mInputShown=true" in self.emu.shell("dumpsys input_method")
        return bool(self.emu.keyboard_shown())

    def hide_keyboard(self) -> None:
        if self.keyboard_shown():
            self.back()

    def back(self) -> None:
        before = self.texts()
        self.emu.shell("input keyevent KEYCODE_BACK")
        time.sleep(1.5)
        # Pages change slowly on a busy machine, and one Back too many leaves the app.
        self.until(lambda: self.texts() != before, 5)

    def home(self) -> None:
        self.emu.shell("input keyevent KEYCODE_HOME")
        time.sleep(1.5)

    def open(self) -> None:
        # An open notification drawer stays in front of the app.
        self.emu.shell(f"cmd statusbar collapse; monkey -p {self.package} -c android.intent.category.LAUNCHER 1")

    def stop(self) -> None:
        self.emu.shell(f"am force-stop {self.package}")
        time.sleep(1)

    def reset(self, app: Path | None = None) -> None:
        self.emu.adb("uninstall", self.package)
        self.install(app or self.apk)

    def forget(self) -> None:
        # Each installation makes the emulator's disk larger, this doesn't.
        self.emu.shell(f"pm clear {self.package}; pm grant {self.package} android.permission.POST_NOTIFICATIONS")

    def update(self) -> None:
        self.install(self.apk)

    def pid(self) -> str:
        return str(self.emu.shell(f"pidof {self.package}"))

    def follow(self) -> Callable[[], str]:
        self.emu.shell("logcat -c")
        # Android itself writes how long it took until the first page.
        return lambda: str(self.emu.shell("logcat -d -s Hatter:* ActivityTaskManager:I"))

    def night(self, on: bool) -> None:
        self.emu.shell(f"cmd uimode night {'yes' if on else 'no'}")
        time.sleep(3)

    def fill(self, on: bool) -> str:
        """Use up all the storage, or free it again. Android deletes caches to get some space, so fill it again before each use.
        Returns the last line of `df`."""
        if on:
            left = int(self.emu.shell("df -k /data").splitlines()[-1].split()[3])
            name = f"/data/local/tmp/fill-{time.monotonic():.0f}"
            self.emu.shell(f"fallocate -l {max(left - 4096, 1) * 1024} {name}-big; dd if=/dev/zero of={name}-small bs=4096 2>/dev/null")
        else:
            self.emu.shell("rm -f /data/local/tmp/fill-*")
        return str(self.emu.shell("df -h /data").splitlines()[-1])

    def autofill(self) -> None:
        """Note what the autofill service has seen of the app. It could offer to save passwords."""
        said = self.emu.shell("settings get secure autofill_service; dumpsys autofill")
        lines = [line.strip() for line in said.splitlines() if re.search(rf"/|Sessions|{re.escape(self.package)}", line)]
        self.note("       autofill: " + "; ".join(lines)[:900])

    def three_buttons(self, on: bool) -> None:
        """Navigate with the three buttons at the bottom, which many people still use, or with gestures."""
        way = "threebutton" if on else "gestural"
        self.emu.shell(f"cmd overlay enable-exclusive --category com.android.internal.systemui.navbar.{way}")
        time.sleep(3)

    def bars(self) -> list[bool]:
        """Return for each window of the app whether it asks for dark buttons at the bottom."""
        said = self.emu.shell("dumpsys window windows")
        windows = re.split(r"\n  Window #", str(said))
        return ["LIGHT_NAVIGATION_BARS" in window for window in windows if f"package={self.package} " in window]

    def small(self, on: bool) -> bool:
        self.emu.shell("wm size 720x1278; wm density 360" if on else "wm size reset; wm density reset")
        self.screen = (720, 1278) if on else SCREEN
        time.sleep(4)
        return True

    def large_text(self, on: bool) -> None:
        self.emu.shell(f"settings put system font_scale {2.0 if on else 1.0}")
        time.sleep(4)

    def turn(self, wide: bool) -> None:
        self.emu.shell("settings put system accelerometer_rotation 0")
        self.emu.shell(f"settings put system user_rotation {int(wide)}")
        time.sleep(4)

    def place(self, latitude: float, longitude: float) -> None:
        self.emu.adb("emu", "geo", "fix", str(longitude), str(latitude))

    def add_picture(self, picture: Path) -> None:
        self.emu.adb("push", str(picture), "/sdcard/Pictures/")
        self.emu.shell("content call --uri content://media --method scan_volume --arg external_primary")

    def add_file(self, file: Path) -> None:
        self.emu.adb("push", str(file), "/sdcard/Download/")
        self.emu.shell("content call --uri content://media --method scan_volume --arg external_primary")

    def paste(self) -> None:
        self.emu.shell("input keyevent KEYCODE_PASTE")
        time.sleep(1)

    def log(self, buffer: str = "all") -> list[str]:
        return str(self.emu.adb("logcat", "-b", buffer, "-d", timeout=120)).splitlines()

    def crashes(self) -> list[str]:
        # The names of processes are cut off.
        crash = [line for line in self.log("crash") if self.package[-15:] in line]
        # Tox can stop while the app goes on.
        crash += [line for line in self.log("main") if "had to stop" in line]
        return self.lost + crash + [line for line in self.log("events") if "am_anr" in line and self.package in line]

    def save_log(self, name: str) -> None:
        (self.out / name).write_text("\n".join(self.log()) + "\n")
        # When an app doesn't react, Android writes down what all its threads do.
        if any("am_anr" in line for line in self.crashes()):
            stacks = self.emu.shell("su 0 sh -c 'cat $(ls -t /data/anr/anr_* | head -1)'")
            (self.out / name.replace("log", "log-stacks", 1)).write_text(stacks)

    def keep_log(self) -> None:
        """Write what the app logs to a file from now on. Android forgets old lines after a while."""
        with (self.out / "app-log.txt").open("wb") as log:
            self.logging = subprocess.Popen([self.emu.adb_path, "-s", self.emu.serial, "logcat", "-s", "Hatter:*", "AndroidRuntime:E"],
                                            env=self.emu.env, stdout=log)

    def close(self) -> None:
        if self.logging:
            self.logging.terminate()
        self.emu.close()


class IPhone(Phone):
    """A simulator. simctl can't touch the screen, so a UI test does that (ios/Driver.swift)."""

    def __init__(self, out: Path, work: Path, bundle: Path) -> None:
        super().__init__(out)
        self.work = work
        work.mkdir(parents=True, exist_ok=True)
        devices = json.loads(self.simctl("list", "devices", "available", "-j"))["devices"]
        # The names of the systems end with the version. Take the newest one.
        phones = [d for system in sorted(devices, reverse=True) for d in devices[system] if d["name"].startswith("iPhone")]
        # The size of an iPhone 11, if there is one like that.
        phone = next((d for d in phones if re.fullmatch(r"iPhone (1[1-6]|1[67]e)", d["name"])), phones[0])
        self.udid: str = phone["udid"]
        subprocess.run(["xcrun", "simctl", "boot", self.udid], capture_output=True)
        subprocess.run(["xcrun", "simctl", "bootstatus", self.udid], check=True, stdout=subprocess.DEVNULL)
        self.note(f"an {phone['name']} started")
        # Otherwise, the first tap on a field shows an introduction to the keyboard.
        self.prefer("com.apple.keyboard.preferences", "DidShowContinuousPathIntroduction", True)
        self.correct(False)
        with (bundle / "Info.plist").open("rb") as plist:
            info = plistlib.load(plist)
        self.bundle_id = str(info["CFBundleIdentifier"])
        self.program = str(info["CFBundleExecutable"])
        self.bundle = bundle
        self.install(bundle)
        self.process = 0
        self.library: Path | None = None
        with (out / "log.txt").open("w") as log:
            self.logger = subprocess.Popen(
                ["xcrun", "simctl", "spawn", self.udid, "log", "stream", "--level", "info", "--style", "compact",
                 "--predicate", f'process == "{self.program}" OR process == "PushExtension"'],
                stdout=log, stderr=subprocess.STDOUT)
        # What the system asked before we said yes.
        self.questions: list[str] = []
        self.commands = 0
        self.driver = self.start_driver()
        self.size = (0, 0)

    def simctl(self, *args: str, **env: str) -> str:
        result = subprocess.run(["xcrun", "simctl", *args], capture_output=True, text=True, timeout=300, env={**os.environ, **env})
        if result.returncode:
            raise RuntimeError(f"simctl {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout.strip()

    def prefer(self, domain: str, name: str, value: bool) -> None:
        self.simctl("spawn", self.udid, "defaults", "write", domain, name, "-bool", str(value).lower())

    def forbid(self, *permissions: str) -> None:
        """Make the app ask for these again, as after a normal installation. This also stops it."""
        for name in permissions:
            self.simctl("privacy", self.udid, "reset", name, self.bundle_id)

    def press(self, text: str) -> None:
        """Write with the keys on the screen, like a person."""
        self.ask("press", text=text)

    def correct(self, on: bool) -> None:
        """Let the keyboard correct what we write, as it does for most people, or not. An app has to start after that."""
        for name in ("KeyboardAutocorrection", "KeyboardPrediction", "KeyboardAutocapitalization"):
            self.prefer("-g", name, on)

    def install(self, app: Path) -> None:
        self.simctl("install", self.udid, str(app))
        self.simctl("privacy", self.udid, "grant", "all", self.bundle_id)

    def data(self) -> Path:
        """Return the folder with the data of the app."""
        return Path(self.simctl("get_app_container", self.udid, self.bundle_id, "data"))

    # ---- The UI test ----

    def start_driver(self) -> "subprocess.Popen[bytes]":
        if not shutil.which("xcodegen"):
            subprocess.run(["brew", "install", "--quiet", "xcodegen"], check=True)
        project = self.work / "driver"
        shutil.copytree(ROOT / "ios", project, dirs_exist_ok=True)
        subprocess.run(["xcodegen", "generate", "--spec", str(project / "project.yml")], check=True)
        command = ["xcodebuild", "-project", str(project / "Driver.xcodeproj"), "-scheme", "Driver", "-destination",
                   f"platform=iOS Simulator,id={self.udid}", "-derivedDataPath", str(self.work / "build"),
                   "CODE_SIGN_IDENTITY=-", "CODE_SIGNING_ALLOWED=NO"]
        with (self.out / "driver-build.txt").open("w") as log:
            subprocess.run([*command, "build-for-testing"], check=True, stdout=log, stderr=subprocess.STDOUT)
        self.folder = self.work / "commands"
        self.folder.mkdir(exist_ok=True)
        # xcodebuild removes the prefix and gives the rest to the test.
        env = {**os.environ, "TEST_RUNNER_FOLDER": str(self.folder), "TEST_RUNNER_APP": self.bundle_id}
        with (self.out / "driver.txt").open("w") as log:
            return subprocess.Popen([*command, "test-without-building"], env=env, stdout=log, stderr=subprocess.STDOUT)

    def ask(self, action: str, timeout: float = 120, **options: object) -> dict[str, Any]:
        self.commands += 1
        file = self.folder / f"{self.commands}"
        # The test must not see half a file.
        file.with_suffix(".new").write_text(json.dumps({"action": action, **options}))
        file.with_suffix(".new").rename(file)
        answer = file.with_suffix(".answer")
        # The first answer takes a while, because the test has to start.
        end = time.monotonic() + (timeout if self.commands > 1 else 300)
        while not answer.exists():
            if self.driver.poll() is not None:
                raise RuntimeError(f"the UI test ended with {self.driver.returncode} (see driver.txt)")
            if time.monotonic() > end:
                raise RuntimeError(f"no answer to {action!r}")
            time.sleep(0.05)
        said: dict[str, Any] = json.loads(answer.read_text())
        if said.get("problem"):
            self.note(f"       {action}: {said['problem']}")
        return said

    # ---- The screen ----

    @staticmethod
    def read(answer: dict[str, Any]) -> list[Node]:
        nodes = []
        for n in answer.get("nodes") or []:
            # VoiceOver reads a row as one button, with a comma between its texts.
            text = n["text"]
            texts = [text, *text.split(", ")] if ", " in text else [text]
            nodes += [Node(t, (int(n["at"][0]), int(n["at"][1])), {"0": False, "1": True}.get(n["value"])) for t in texts]
        return nodes

    def nodes(self) -> list[Node]:
        return self.read(self.ask("read"))

    def switches(self) -> list[Node]:
        return [node for node in self.nodes() if node.on is not None]

    def others(self) -> list[Node]:
        # Dialogs for files belong to a process of their own.
        return self.read(self.ask("read", system=True)) + self.read(self.ask("read", bundle="com.apple.DocumentManagerUICore.Service"))

    def save_screen(self, path: Path) -> None:
        self.simctl("io", self.udid, "screenshot", str(path))

    def tap_at(self, at: tuple[int, int], wait: float = 1.5) -> None:
        self.ask("tap", at=at)
        time.sleep(wait)
        self.answer_system()

    def answer_system(self) -> bool:
        """Say yes to a question of the system. Returns whether there was one."""
        nodes = self.read(self.ask("read", system=True))
        for node in nodes:
            if node.text in ("Allow", "Allow While Using App", "OK"):
                self.note(f"       the system asks, and we tap {node.text!r}")
                self.shot("question")
                self.questions += [node.text for node in nodes]
                self.ask("tap", system=True, at=node.at)
                time.sleep(2)
                return True
        return False

    def allow(self, what: str = "microphone") -> bool:
        # A tap already answers the question that comes right after it.
        return any(what in text.lower() for text in self.questions) or self.until(self.answer_system, 15)

    def hold_at(self, at: tuple[int, int], seconds: float = 1) -> None:
        self.ask("hold", at=at, seconds=seconds)

    def listeners(self, at: tuple[int, int]) -> str:
        # Haskell has functions with names like "window", and lldb finds those first.
        code = """NSMutableString *our_text = [NSMutableString string];
            for (UIWindowScene *our_scene in UIApplication.sharedApplication.connectedScenes)
                for (UIWindow *our_window in our_scene.windows)
                    for (UIView *our_view = [our_window hitTest:CGPointMake(X, Y) withEvent:nil]; our_view; our_view = our_view.superview) {
                        [our_text appendFormat:@"%@\\n", our_view.class];
                        for (UIGestureRecognizer *our_one in our_view.gestureRecognizers)
                            [our_text appendFormat:@"    %@\\n", our_one];
                    }
            our_text"""
        code = " ".join(code.replace("X", str(at[0])).replace("Y", str(at[1])).split())
        said = subprocess.run(["xcrun", "lldb", "--batch", "-p", self.pid(), "-o", "expression -l objc -- @import UIKit",
                               "-o", f"expression -l objc -O -- {code}", "-o", "detach"],
                              capture_output=True, text=True, timeout=300)
        return said.stdout + said.stderr

    def screen_size(self) -> tuple[int, int]:
        if self.size == (0, 0):
            size = self.ask("size")["size"]
            self.size = (int(size[0]), int(size[1]))
        return self.size

    def drag(self, start: float, end: float, seconds: float) -> None:
        width, height = self.screen_size()
        self.ask("drag", at=(width // 2, int(height * start)), to=(width // 2, int(height * end)), seconds=seconds)

    def write(self, text: str) -> None:
        self.ask("type", text=text)

    def delete(self, count: int) -> None:
        self.ask("type", text="\b" * count)

    def keyboard_shown(self) -> bool:
        return bool(self.ask("keyboard")["shown"])

    def hide_keyboard(self) -> None:
        keyboard = self.ask("keyboard")
        if not keyboard["shown"]:
            return
        for _ in range(3):
            if keyboard["lines"]:
                # Pull the messages down over the keyboard. It comes back if that's too slow. There can be a bar below them.
                self.drag(0.4, 0.97, 0.4)
            else:
                self.write("\n")
            time.sleep(1)
            if not self.keyboard_shown():
                break
        if keyboard["lines"]:
            # Go back to the newest message.
            self.drag(0.7, 0.3, 0.1)
            time.sleep(1)
        self.check("the keyboard closes", not self.keyboard_shown())

    def back(self) -> None:
        # A question of the system covers the other buttons. But there's also "Cancel" next to a file that we send.
        # The last one leads from the calls to the chats.
        for name in ("Close menu", "Back", "Cancel", "Chats"):
            node = self.look(name)
            if node:
                before = self.texts()
                width, height = self.screen_size()
                # The menu covers the middle.
                self.tap_at((width - 15, height // 2) if name == "Close menu" else node.at)
                if name != "Back" or self.texts() != before:
                    return

    def home(self) -> None:
        self.ask("home")
        time.sleep(1.5)

    def open(self) -> None:
        # This prints "BUNDLE_ID: PID". The process runs on this Mac.
        extra = {"SIMCTL_CHILD_DYLD_INSERT_LIBRARIES": str(self.library)} if self.library else {}
        said = self.simctl("launch", self.udid, self.bundle_id, **extra)
        self.process = int(said.rsplit(":", 1)[1])

    def stop(self) -> None:
        subprocess.run(["xcrun", "simctl", "terminate", self.udid, self.bundle_id], capture_output=True)
        time.sleep(1)

    def reset(self, app: Path | None = None) -> None:
        self.stop()
        self.simctl("uninstall", self.udid, self.bundle_id)
        self.install(app or self.bundle)

    def update(self) -> None:
        """On a real iPhone, the data moves to another folder. If it doesn't move here, we move it ourselves."""
        self.stop()
        before = self.data()
        self.install(self.bundle)
        if self.data() == before:
            kept = self.work / "data"
            shutil.copytree(before, kept, symlinks=True, ignore=shutil.ignore_patterns(".com.apple.*"))
            self.reset()
            shutil.copytree(kept, self.data(), symlinks=True, dirs_exist_ok=True)
        self.check("the data moved to another folder", self.data() != before)

    def pid(self) -> str:
        try:
            os.kill(self.process, 0)
            return str(self.process)
        except ProcessLookupError:
            return ""

    def follow(self) -> Callable[[], str]:
        log = self.out / "log.txt"
        begin = log.stat().st_size
        return lambda: log.read_bytes()[begin:].decode(errors="replace")

    def log_touches(self) -> None:
        """Log all touches with touches.m from the next start on."""
        self.library = self.work / "touches.dylib"
        subprocess.run(["xcrun", "-sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-dynamiclib", "-fobjc-arc", "-Wall",
                        "-framework", "UIKit", "-framework", "Foundation", "-o", str(self.library), str(Path(__file__).with_name("touches.m"))], check=True)

    @contextlib.contextmanager
    def stutter(self, processes: list[int], stop: float) -> Iterator[None]:
        """Stop these processes again and again, as if the computer or the phone was too busy for them."""
        done = threading.Event()

        def work() -> None:
            while not done.is_set():
                for process in processes:
                    os.kill(process, signal.SIGSTOP)
                time.sleep(stop)
                for process in processes:
                    os.kill(process, signal.SIGCONT)
                time.sleep(0.05)

        thread = threading.Thread(target=work)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()

    def system(self) -> list[int]:
        """Return the processes of iOS that get the touches before the app."""
        found = subprocess.run(["pgrep", "-f", "/(SpringBoard|backboardd)$"], capture_output=True, text=True).stdout.split()
        return [int(process) for process in found]

    def freeze(self, seconds: float) -> None:
        """Stop the process for a while, as iOS does in the background."""
        os.kill(self.process, signal.SIGSTOP)
        time.sleep(seconds)
        os.kill(self.process, signal.SIGCONT)

    def night(self, on: bool) -> None:
        self.simctl("ui", self.udid, "appearance", "dark" if on else "light")
        time.sleep(3)

    def small(self, on: bool) -> bool:
        return False

    def large_text(self, on: bool) -> None:
        self.simctl("ui", self.udid, "content_size", "accessibility-extra-extra-extra-large" if on else "large")
        time.sleep(3)

    def turn(self, wide: bool) -> None:
        self.ask("turn", text="wide" if wide else "tall")
        self.size = (0, 0)
        time.sleep(3)

    def place(self, latitude: float, longitude: float) -> None:
        self.simctl("location", self.udid, "set", f"{latitude},{longitude}")

    def add_picture(self, picture: Path) -> None:
        self.simctl("addmedia", self.udid, str(picture))

    def add_file(self, file: Path) -> None:
        groups = self.simctl("get_app_container", self.udid, "com.apple.DocumentsApp", "groups")
        folder = re.search(r"group\.com\.apple\.FileProvider\.LocalStorage\s+(.+)", groups)
        if self.check("the simulator has a folder for files", folder is not None, "" if folder else groups) and folder:
            target = Path(folder[1]) / "File Provider Storage"
            target.mkdir(exist_ok=True)
            shutil.copy(file, target)

    def paste(self) -> None:
        # The driver can't press the button that iOS shows for this.
        self.write(self.simctl("pbpaste", self.udid))

    def crashes(self) -> list[str]:
        reports = Path.home() / "Library/Logs/DiagnosticReports"
        found = sorted(reports.glob(f"{self.program}*.ips")) if reports.exists() else []
        for report in found:
            shutil.copy(report, self.out)
        return [report.name for report in found]

    def save_log(self, name: str) -> None:
        """The log is in log.txt already."""

    def close(self) -> None:
        if self.driver.poll() is None:
            try:
                self.ask("quit", timeout=10)
                self.driver.wait(60)
            except (RuntimeError, subprocess.TimeoutExpired):
                self.driver.kill()
        self.logger.terminate()
        subprocess.run(["xcrun", "simctl", "shutdown", self.udid], capture_output=True)


def script(port: int, work: Path, api: int = 35) -> Any:
    """Load ./test, with another port for the emulator so that several of them can run at the same time, and maybe with
    another Android. Android 11 is 30, and Android 16 is 36."""
    sys.path.insert(0, str(ROOT))
    module = types.ModuleType(f"clients_test_{port}")
    module.__file__ = str(ROOT / "test")
    sys.modules[module.__name__] = module
    source = (ROOT / "test").read_text().replace("5554", str(port)).replace("android-35;", f"android-{api};")
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    # We read the screen without a service, and Android 11 doesn't come with one.
    module.__dict__["Emulator"].enable_accessibility = lambda _: None
    if api != 35:
        tools = work / f"tools-{api}.nix"
        tools.write_text((ROOT / "nix/tools.nix").read_text().replace('platformVersions = [ "35" ]', f'platformVersions = [ "{api}" ]'))
        module.__dict__["nix_tools"] = lambda attr: Path(module.run_out(
            ["nix-build", "--no-out-link", str(tools), "--arg", "c-toxcore", str(module.CTOXCORE), "-A", attr]))
    return module
