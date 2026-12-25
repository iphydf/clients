"""A phone with an app on it, and what a user does with them. The phone is an Android emulator or an iPhone simulator."""

import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
import types
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The clients repository, for ./test and the driver.
ROOT = Path(os.environ.get("CLIENTS", Path(__file__).resolve().parent.parent))
# Reads Android's screen. Without it, we use uiautomator, which can't read a page that changes all the time.
DUMP = Path(__file__).resolve().parent / "dump.jar"


@dataclass(frozen=True)
class Node:
    """A text on the screen, where to tap for it, and whether it's a switch that's on."""

    text: str
    at: tuple[int, int]
    on: bool | None = None


class Phone(ABC):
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
    def hold_at(self, at: tuple[int, int]) -> None: ...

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

    @abstractmethod
    def update(self) -> None:
        """Install the app over an older version of it."""

    @abstractmethod
    def pid(self) -> str: ...

    @abstractmethod
    def follow(self) -> Callable[[], str]:
        """Return a function that gives us what the app logs from now on."""

    @abstractmethod
    def allow(self) -> bool:
        """Wait until the system asks whether the app may use something, and say yes."""

    @abstractmethod
    def night(self, on: bool) -> None: ...

    @abstractmethod
    def turn(self, wide: bool) -> None: ...

    @abstractmethod
    def place(self, latitude: float, longitude: float) -> None:
        """Tell the phone where it is."""

    @abstractmethod
    def add_picture(self, picture: Path) -> None:
        """Put a picture into the gallery."""

    @abstractmethod
    def crashes(self) -> list[str]: ...

    @abstractmethod
    def save_log(self) -> None: ...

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

    def seek(self, pattern: str, pages: int = 8) -> Node | None:
        """Find a text on the page, and scroll for it if needed, first down and then up."""
        for start, end in ((0.7, 0.35), (0.35, 0.7)):
            for _ in range(pages):
                node = self.find(pattern, 1)
                if node:
                    return node
                before = self.texts()
                self.drag(start, end, 0.4)
                time.sleep(1)
                if self.texts() == before:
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

    def taps(self, *patterns: str) -> bool:
        return all(self.tap(pattern) for pattern in patterns)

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
        time.sleep(1)
        return True


class Android(Phone):
    """An emulator from ./test."""

    def __init__(self, out: Path, work: Path, apk: Path, port: int = 5554) -> None:
        super().__init__(out)
        self.t = script(port)
        self.emu = self.t.Emulator(work)
        self.calm_down()
        if DUMP.exists():
            self.emu.adb("push", str(DUMP), "/data/local/tmp/dump.jar")
        self.package = ""
        self.apk = apk
        # The crashes before the phone restarted.
        self.lost: list[str] = []
        self.logging: subprocess.Popen[bytes] | None = None
        self.heads_up(False)
        self.install(apk)

    def calm_down(self) -> None:
        """Turn off the accessibility service that ./test needs for some toolkits. Each time we read the screen, Android stops
        and starts it. Then it cancels the touch that's going on, and a new window may never get the keyboard."""
        self.emu.shell("settings delete secure enabled_accessibility_services; settings put secure accessibility_enabled 0")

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

    def tap_other(self, pattern: str, timeout: float = 15) -> bool:
        """Tap something that isn't part of the app, e.g. on a notification or a question of the system."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            node = next((node for node in self.others() if re.fullmatch(pattern, node.text)), None)
            if node:
                self.tap_at(node.at, 3)
                return True
            time.sleep(0.5)
        return False

    def allow(self) -> bool:
        return self.tap_other("While using the app|Allow")

    def forbid(self, permission: str) -> None:
        """Make the app ask for a permission again."""
        self.emu.shell(f"pm revoke {self.package} android.permission.{permission}")
        self.emu.shell(f"pm clear-permission-flags {self.package} android.permission.{permission} user-set user-fixed")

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

    def swipe_away(self) -> None:
        """Do what a user does with an app in the list of recent apps."""
        tasks = self.emu.shell("am stack list")
        task = re.search(rf"taskId=(\d+): {re.escape(self.package)}/", tasks)
        if self.check("the app is in the recent apps", task is not None, "" if task else tasks) and task:
            self.emu.shell(f"am stack remove {task[1]}")

    def kill(self) -> None:
        """End the process like Android does when it needs the memory."""
        before = self.pid()
        self.emu.shell(f"run-as {self.package} kill -9 {before}")
        self.check("the process ends", self.until(lambda: self.pid() != before, 10))

    def restart(self) -> None:
        """Restart the phone."""
        self.lost += self.crashes()
        self.save_log("log-before-the-restart.txt")
        self.emu.adb("reboot")
        time.sleep(10)
        self.emu.boot()
        self.calm_down()

    def awake(self) -> bool:
        return "mWakefulness=Awake" in self.emu.shell("dumpsys power | grep mWakefulness=")

    def unlock(self) -> None:
        self.emu.shell("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
        time.sleep(2)

    def save_screen(self, path: Path) -> None:
        screen = subprocess.run([self.emu.adb_path, "-s", self.emu.serial, "exec-out", "screencap -p"], env=self.emu.env,
                                capture_output=True)
        path.write_bytes(screen.stdout)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int) -> None:
        self.emu.shell(f"input swipe {x1} {y1} {x2} {y2} {ms}")

    def tap_at(self, at: tuple[int, int], wait: float = 1.5) -> None:
        self.emu.shell(f"input tap {at[0]} {at[1]}")
        time.sleep(wait)

    def hold_at(self, at: tuple[int, int]) -> None:
        self.swipe(*at, *at, 900)

    def drag(self, start: float, end: float, seconds: float) -> None:
        self.swipe(540, int(2400 * start), 540, int(2400 * end), int(1000 * seconds))

    def write(self, text: str) -> None:
        self.emu.shell("input keyevent KEYCODE_MOVE_END")
        for i in range(0, len(text), 16):
            self.emu.shell("input text " + repr(text[i:i + 16].replace(" ", "%s")))

    def delete(self, count: int) -> None:
        self.emu.shell("input keyevent KEYCODE_MOVE_END")
        self.emu.shell("input keyevent " + "67 " * count)

    def keyboard_shown(self) -> bool:
        return bool(self.emu.keyboard_shown())

    def hide_keyboard(self) -> None:
        if self.keyboard_shown():
            self.back()

    def back(self) -> None:
        self.emu.shell("input keyevent KEYCODE_BACK")
        time.sleep(1.5)

    def home(self) -> None:
        self.emu.shell("input keyevent KEYCODE_HOME")
        time.sleep(1.5)

    def open(self) -> None:
        self.emu.shell(f"monkey -p {self.package} -c android.intent.category.LAUNCHER 1")

    def stop(self) -> None:
        self.emu.shell(f"am force-stop {self.package}")
        time.sleep(1)

    def reset(self, app: Path | None = None) -> None:
        self.emu.adb("uninstall", self.package)
        self.install(app or self.apk)

    def update(self) -> None:
        self.install(self.apk)

    def pid(self) -> str:
        return str(self.emu.shell(f"pidof {self.package}"))

    def follow(self) -> Callable[[], str]:
        self.emu.shell("logcat -c")
        return lambda: str(self.emu.shell("logcat -d -s Hatter:*"))

    def night(self, on: bool) -> None:
        self.emu.shell(f"cmd uimode night {'yes' if on else 'no'}")
        time.sleep(3)

    def turn(self, wide: bool) -> None:
        self.emu.shell("settings put system accelerometer_rotation 0")
        self.emu.shell(f"settings put system user_rotation {int(wide)}")
        time.sleep(4)

    def place(self, latitude: float, longitude: float) -> None:
        self.emu.adb("emu", "geo", "fix", str(longitude), str(latitude))

    def add_picture(self, picture: Path) -> None:
        self.emu.adb("push", str(picture), "/sdcard/Pictures/")
        self.emu.shell("content call --uri content://media --method scan_volume --arg external_primary")

    def log(self, buffer: str = "all") -> list[str]:
        return str(self.emu.adb("logcat", "-b", buffer, "-d", timeout=120)).splitlines()

    def crashes(self) -> list[str]:
        crash = [line for line in self.log("crash") if self.package in line or "Fatal signal" in line]
        return self.lost + crash + [line for line in self.log("events") if "am_anr" in line and self.package in line]

    def save_log(self, name: str = "log.txt") -> None:
        (self.out / name).write_text("\n".join(self.log()) + "\n")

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
        for domain, name, value in (
            # Otherwise, the first tap on a field shows an introduction to the keyboard.
            ("com.apple.keyboard.preferences", "DidShowContinuousPathIntroduction", "true"),
            ("-g", "KeyboardAutocorrection", "false"),
            ("-g", "KeyboardPrediction", "false"),
            ("-g", "KeyboardAutocapitalization", "false"),
        ):
            self.simctl("spawn", self.udid, "defaults", "write", domain, name, "-bool", value)
        with (bundle / "Info.plist").open("rb") as plist:
            info = plistlib.load(plist)
        self.bundle_id = str(info["CFBundleIdentifier"])
        self.program = str(info["CFBundleExecutable"])
        self.bundle = bundle
        self.install(bundle)
        self.process = 0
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

    def simctl(self, *args: str) -> str:
        result = subprocess.run(["xcrun", "simctl", *args], capture_output=True, text=True, timeout=300)
        if result.returncode:
            raise RuntimeError(f"simctl {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout.strip()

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

    def allow(self) -> bool:
        # A tap already answers the question that comes right after it.
        return any("icrophone" in text for text in self.questions) or self.until(self.answer_system, 15)

    def hold_at(self, at: tuple[int, int]) -> None:
        self.ask("hold", at=at, seconds=1)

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
                # Pull the messages down over the keyboard. It comes back if that's too slow.
                self.drag(0.5, 0.97, 0.4)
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
        # The last one leads from the calls to the chats.
        for name in ("Cancel", "Close menu", "Back", "Chats"):
            node = self.look(name)
            if node:
                width, height = self.screen_size()
                # The menu covers the middle.
                self.tap_at((width - 15, height // 2) if name == "Close menu" else node.at)
                return

    def home(self) -> None:
        self.ask("home")
        time.sleep(1.5)

    def open(self) -> None:
        # This prints "BUNDLE_ID: PID". The process runs on this Mac.
        self.process = int(self.simctl("launch", self.udid, self.bundle_id).rsplit(":", 1)[1])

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

    def freeze(self, seconds: float) -> None:
        """Stop the process for a while, as iOS does in the background."""
        os.kill(self.process, signal.SIGSTOP)
        time.sleep(seconds)
        os.kill(self.process, signal.SIGCONT)

    def night(self, on: bool) -> None:
        self.simctl("ui", self.udid, "appearance", "dark" if on else "light")
        time.sleep(3)

    def turn(self, wide: bool) -> None:
        self.ask("turn", text="wide" if wide else "tall")
        self.size = (0, 0)
        time.sleep(3)

    def place(self, latitude: float, longitude: float) -> None:
        self.simctl("location", self.udid, "set", f"{latitude},{longitude}")

    def add_picture(self, picture: Path) -> None:
        self.simctl("addmedia", self.udid, str(picture))

    def crashes(self) -> list[str]:
        reports = Path.home() / "Library/Logs/DiagnosticReports"
        found = sorted(reports.glob(f"{self.program}*.ips")) if reports.exists() else []
        for report in found:
            shutil.copy(report, self.out)
        return [report.name for report in found]

    def save_log(self) -> None:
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


def script(port: int) -> Any:
    """Load ./test, with another port for the emulator so that several of them can run at the same time."""
    sys.path.insert(0, str(ROOT))
    module = types.ModuleType(f"clients_test_{port}")
    module.__file__ = str(ROOT / "test")
    sys.modules[module.__name__] = module
    source = (ROOT / "test").read_text().replace("5554", str(port))
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module
