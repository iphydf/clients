"""A toxxi on this machine, as the home of a linked hTox. It runs in a tmux of its own, where we type and read its screen.

It doesn't use UDP, like behind a strict router. So everything goes through relays, which takes longer than a direct way.
"""

import contextlib
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

# hTox shows the host name of its home. So that our pictures don't have the one of this
# computer, toxxi gets another one.
ON_A_DESK = """
import os, socket, sys
me = os.getuid()
try:
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWUTS)
    with open("/proc/self/uid_map", "w") as ids:
        ids.write(f"{me} {me} 1")
    socket.sethostname("desk")
except (AttributeError, OSError):
    pass  # Needs Python 3.12 and a system that allows it.
os.execv(sys.argv[1], sys.argv[1:])
"""


class Toxxi:
    def __init__(self, program: Path, folder: Path) -> None:
        self.server = f"htox-walk-{os.getpid()}"
        folder.mkdir(parents=True, exist_ok=True)
        # A link must fit in one line.
        self.tmux("new-session", "-d", "-s", "toxxi", "-x", "320", "-y", "50", "env", f"HOME={folder}",
                  f"XDG_DATA_HOME={folder}/data", f"XDG_CONFIG_HOME={folder}/config",
                  sys.executable, "-c", ON_A_DESK, str(program), "--udp=false")
        # Enter does nothing if we type before that.
        self.shows("Welcome to Toxxi!", 60)

    def tmux(self, *args: str) -> str:
        return subprocess.run(["tmux", "-L", self.server, *args], check=True, capture_output=True, text=True).stdout

    def type(self, line: str) -> None:
        self.tmux("send-keys", "-t", "toxxi", "-l", line)
        time.sleep(0.3)
        self.tmux("send-keys", "-t", "toxxi", "Enter")

    def screen(self) -> str:
        return self.tmux("capture-pane", "-p", "-t", "toxxi")

    def shows(self, pattern: str, timeout: float = 30) -> str | None:
        """Wait for a text on the screen, and return it."""
        end = time.monotonic() + timeout
        while True:
            found = re.search(pattern, self.screen())
            if found or time.monotonic() > end:
                return found[0] if found else None
            time.sleep(0.5)

    def close(self) -> None:
        # Older versions of toxxi go on without their terminal.
        toxxi = int(self.tmux("display-message", "-p", "-t", "toxxi", "#{pane_pid}"))
        self.tmux("kill-server")
        time.sleep(3)
        with contextlib.suppress(ProcessLookupError):
            os.kill(toxxi, signal.SIGKILL)
