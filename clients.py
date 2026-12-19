"""The apps we build for each system, and how to fetch and build them."""

import contextlib
import glob
import os
import shutil
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
OUT = ROOT / "out"
BUILD = OUT / "build"
CTOXCORE = SRC / "c-toxcore"
TOXCORE_OUT = OUT / "toxcore"


def shown(path: Path) -> str:
    """Return the path as we print it: from this directory where it is in it.

    An absolute path says where the user keeps things, and the output gets
    shared.
    """
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


QTOX_IMAGE = os.environ.get(
    "QTOX_IMAGE", "ghcr.io/toktok/qtox:android-builder.arm64-v8a.release_6.12.0"
)
GITHUB = "GITHUB_ACTIONS" in os.environ


@dataclass(frozen=True)
class App:
    # Directory under src/ to build and run in.
    dir: str
    command: list[str]
    # The newest file or directory matching this glob (relative to src/ or
    # absolute) is the app. It's copied to out/SYSTEM/APP with its suffix.
    output: str
    # Prepares the build and returns extra environment. Called only when we
    # build the app.
    setup: Callable[[], dict[str, str]] = field(default=dict)
    # Other builds, by name, each copied to out/SYSTEM/APP.NAME with its suffix.
    # Android: "x86_64" for the emulator, if `output` is arm64 only and can't run
    # there. iOS: "device" for iPhones, if `output` is for the simulator.
    extra: dict[str, str] = field(default_factory=dict)
    # Desktops: the command that starts the app in out/SYSTEM, run in `dir`.
    run: list[str] = field(default_factory=list)
    # Desktops: a command that gets everything `run` needs, e.g. a Nix shell,
    # so that the test's clock doesn't run while it downloads.
    run_setup: list[str] = field(default_factory=list)
    # macOS: Homebrew packages that the build and the app need.
    brew: tuple[str, ...] = ()
    # iOS: the log message for a failed start. The app keeps running and shows an
    # error page.
    failed: str = ""


def shell(script: str, nix: str | None = None) -> list[str]:
    """Run `script` in a nix-shell (default shell.nix) with our c-toxcore."""
    path = [] if nix is None else [nix]
    return ["nix-shell", *path, "--arg", "c-toxcore", str(CTOXCORE), "--run", script]


def nix_shell(script: str) -> list[str]:
    """Run `script` in shell.nix. Unlike `shell`, pass no c-toxcore."""
    return ["nix-shell", "--run", script]


def bash(script: str) -> list[str]:
    # On Windows, look in PATH (Git's bash) before System32 (WSL's bash).
    return [shutil.which("bash") or "bash", "-c", script]


def run(command: list[str], cwd: Path | None = None) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def run_out(command: list[str], cwd: Path | None = None) -> str:
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def install_brew(app: App) -> None:
    """Install the Homebrew packages the app needs."""
    if app.brew:
        run(["brew", "install", "--quiet", *app.brew])


def remove(path: Path) -> None:
    """Remove a file or directory."""
    if path.is_dir() and not path.is_symlink():
        # Copies from the Nix store have read-only directories.
        for directory, _, _ in os.walk(path):
            os.chmod(directory, 0o755)
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def replace(src: Path, dst: Path) -> None:
    """Copy the file or directory `src` to `dst`, replacing what's there."""
    remove(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy(src, dst)


def qtox_env(extra: dict[str, str]) -> Callable[[], dict[str, str]]:
    """Return a function that sets up the qTox build environment.

    This puts podman on PATH. If podman isn't installed, we build it from
    nixpkgs.
    """

    def env() -> dict[str, str]:
        podman = shutil.which("podman") or run_out(
            ["nix-build", "--no-out-link", "-E", f"(import {CTOXCORE}/other/android {{ }}).pkgs.podman"]
        ) + "/bin/podman"
        return {
            "PATH": f"{Path(podman).parent}:{os.environ['PATH']}",
            "CI_TOOLS": str(SRC / "ci_tools"),
            **extra,
        }

    return env


def qtox(name: str, extra: dict[str, str]) -> App:
    return App(
        "qtox",
        shell(f"platform/android/build-apk.sh {QTOX_IMAGE} {BUILD}/{name}", f"{SRC}/toxic/android/shell.nix"),
        f"{BUILD}/{name}/qtox.apk",
        qtox_env(extra),
    )


def btox_toxcore(system: str) -> Callable[[], dict[str, str]]:
    """Put our toxcore where bTox's tools/prepare-toxcore looks first."""

    def setup() -> dict[str, str]:
        btox = SRC / "btox"
        if system == "linux":
            toxcore = TOXCORE_OUT / "linux-x86_64"
            for old in (btox / "linux/vendored").glob("libtoxcore.so*"):
                old.unlink()
            for lib in (toxcore / "lib").glob("libtoxcore.so*"):
                replace(lib, btox / "linux/vendored" / lib.name)
        elif system == "windows":
            toxcore = TOXCORE_OUT / "windows-x86_64"
            replace(toxcore / "bin/libtoxcore.dll", btox / "windows/vendored/libtoxcore.dll")
        else:
            toxcore = TOXCORE_OUT / "apple"
            for platform in ("ios", "macos"):
                replace(toxcore / "Tox.xcframework", btox / platform / "Tox.xcframework")
        replace(toxcore / "include/tox", btox / "tools/include/tox")
        return {}

    return setup


def btox(system: str, flutter: str, output: str, run: list[str]) -> App:
    return App("btox", bash(f"tools/prepare && flutter build {flutter}"), output, btox_toxcore(system), run=run)


def qtox_linux(name: str, ui: str) -> App:
    build = ["nix-build", "--arg", "c-toxcore", str(CTOXCORE), "--argstr", "ui", ui, "-o", f"{BUILD}/{name}-linux"]
    return App(
        "qtox",
        build,
        f"{BUILD}/{name}-linux",
        # The wrapper in the tarball names Nix store paths, so we build again on
        # the test machine to get them.
        run=[f"{BUILD}/{name}-linux/bin/qtox"],
        run_setup=build,
    )


MACOS_TOXCORE = TOXCORE_OUT / "macos-arm64"


def beside_toxcore(name: str, binary: str) -> str:
    """Return a script that puts `binary` and our libtoxcore in BUILD/NAME-macos.

    The binary looks for the library in its own directory (an
    @executable_path rpath).
    """
    out = BUILD / f"{name}-macos"
    return f"rm -rf {out} && mkdir -p {out} && cp {binary} {out}/ && cp -P {MACOS_TOXCORE}/lib/libtoxcore*.dylib {out}/"


SYSTEMS: dict[str, dict[str, App]] = {
    "android": {
        "btox": App(
            "btox",
            shell(
                "export FLUTTER_ROOT=$(dirname $(dirname $(readlink -f $(which flutter))))\n"
                "tools/prepare && flutter build apk --release --target-platform android-arm64,android-x64",
                "shell.nix",
            ),
            "btox/build/app/outputs/flutter-apk/app-release.apk",
        ),
        "go-tox": App(
            "go-toxcore-c/apps/client",
            shell(
                f"android/build.sh arm64 {BUILD}/go-tox.apk && android/build.sh amd64 {BUILD}/go-tox-x86_64.apk",
                "android/shell.nix",
            ),
            f"{BUILD}/go-tox.apk",
            # Go reads MIDR_EL1 at startup, which the emulator's arm64
            # translation doesn't allow.
            extra={"x86_64": f"{BUILD}/go-tox-x86_64.apk"},
        ),
        "htox": App(
            "hs-tox/apps/client",
            ["nix/build-apk.sh", f"{BUILD}/htox.apk"],
            f"{BUILD}/htox.apk",
        ),
        "js-tox": App(
            "js-toxcore-c/apps/client",
            shell(f"android/build.sh {BUILD}/js-tox.apk", "android/shell.nix"),
            f"{BUILD}/js-tox.apk",
        ),
        "ktox": App(
            "jvm-toxcore-c/apps/client",
            shell(
                "./gradlew --stop >/dev/null; native/build.sh android arm64-v8a x86_64"
                " && ./gradlew --no-daemon :androidApp:assembleDebug",
                "shell.nix",
            ),
            "jvm-toxcore-c/apps/client/androidApp/build/outputs/apk/debug/*.apk",
        ),
        "pytox": App(
            "py_toxcore_c/apps/client",
            shell("android_support/nix/build.sh", "android_support/nix/shell.nix"),
            str(Path.home() / ".cache/pytox-android/out/bin/*.apk"),
        ),
        "qtox": qtox("qtox", {}),
        "qtox-widgets": qtox("qtox-widgets", {"CMAKE_EXTRA": "-DQTOX_UI=widgets"}),
        "rtox": App(
            "rs-toxcore-c/apps/rtox/android",
            shell("./build.sh"),
            "rs-toxcore-c/apps/rtox/android/app/build/outputs/apk/debug/app-debug.apk",
        ),
        "toxic": App(
            "toxic",
            shell(
                "android/build-native.sh arm64-v8a && cd android && ./gradlew --no-daemon -q assembleDebug",
                "android/shell.nix",
            ),
            "toxic/android/app/build/outputs/apk/debug/*.apk",
        ),
    },
    "linux": {
        "btox": btox("linux", "linux --release", "btox/build/linux/x64/release/bundle", [f"{OUT}/linux/btox/btox"]),
        "go-tox": App(
            "go-toxcore-c/apps/client",
            shell(f"{{ [ -f fonts/emoji.ttf ] || fonts/emoji.sh; }} && go build -o {BUILD}/go-tox ."),
            f"{BUILD}/go-tox",
            # The shell has Mesa for drawing under Xvfb.
            run=shell(f"exec {OUT}/linux/go-tox"),
            run_setup=shell("true"),
        ),
        "htox": App(
            "hs-tox/apps/client",
            ["nix-build", "desktop", "-o", f"{BUILD}/htox-linux"],
            f"{BUILD}/htox-linux",
            # The test runs the build in the Nix store, which has what the
            # wrapper refers to.
            run=[f"{BUILD}/htox-linux/bin/htox"],
            run_setup=["nix-build", "desktop", "-o", f"{BUILD}/htox-linux"],
        ),
        "htox-terminal": App(
            "hs-tox/apps/client/terminal",
            nix_shell(f"cabal build exe:htox && cp $(cabal list-bin exe:htox) {BUILD}/htox-terminal"),
            f"{BUILD}/htox-terminal",
            # Run hTox in a terminal from `script`. Without a terminal around it,
            # `script` makes one with no rows or columns, and hTox draws nothing.
            run=nix_shell(f"exec script -qfec 'stty rows 24 cols 80 && exec {OUT}/linux/htox-terminal' /dev/null"),
            run_setup=nix_shell("true"),
        ),
        "ktox": App(
            "jvm-toxcore-c/apps/client",
            shell("native/build.sh desktop && ./gradlew --no-daemon :desktopApp:createDistributable", "shell.nix"),
            "jvm-toxcore-c/apps/client/desktopApp/build/compose/binaries/main/app/ktox",
            lambda: {"TOXCORE_SRC": str(CTOXCORE)},
            run=shell(f"{OUT}/linux/ktox/bin/ktox", "shell.nix"),
            run_setup=shell("true", "shell.nix"),
        ),
        "qtox": qtox_linux("qtox", "qml"),
        "qtox-widgets": qtox_linux("qtox-widgets", "widgets"),
        "rtox": App(
            "rs-toxcore-c",
            shell("cargo build --release -p rtox", "apps/rtox/shell.nix"),
            "rs-toxcore-c/target/release/rtox",
            run=shell(f"exec {OUT}/linux/rtox", "apps/rtox/shell.nix"),
            run_setup=shell("true", "apps/rtox/shell.nix"),
        ),
        "toxic": App(
            "toxic",
            shell("make -j$(nproc) ENABLE_RELEASE=1"),
            "toxic/build/toxic",
            # Run toxic in a terminal from `script`.
            run=shell(f"exec script -qfec {OUT}/linux/toxic /dev/null"),
            run_setup=shell("true"),
        ),
    },
    "macos": {
        "btox": btox(
            "macos",
            "macos --release",
            "btox/build/macos/Build/Products/Release/btox.app",
            [f"{OUT}/macos/btox.app/Contents/MacOS/btox"],
        ),
        "go-tox": App(
            "go-toxcore-c/apps/client",
            bash(
                "{ [ -f fonts/emoji.ttf ] || { python3 -m pip install --quiet fonttools && fonts/emoji.sh; }; }"
                # go-sqlite3 uses SQLCipher instead of its own SQLite.
                ' && export CGO_CFLAGS="-O2 -g -DUSE_LIBSQLITE3 $(pkg-config --cflags sqlcipher)"'
                ' && export CGO_LDFLAGS="$(pkg-config --libs sqlcipher)"'
                f" && go build -ldflags=-extldflags=-Wl,-rpath,@executable_path -o {BUILD}/go-tox ."
                f" && {beside_toxcore('go-tox', f'{BUILD}/go-tox')}"
            ),
            f"{BUILD}/go-tox-macos",
            lambda: {"PKG_CONFIG_PATH": str(MACOS_TOXCORE / "lib/pkgconfig")},
            run=[f"{OUT}/macos/go-tox/go-tox"],
            brew=("go", "pkgconf", "libsodium", "opus", "libvpx", "sqlcipher"),
        ),
        # The same Nix build as on Linux.
        "htox": App(
            "hs-tox/apps/client",
            ["nix-build", "desktop", "-o", f"{BUILD}/htox-macos"],
            f"{BUILD}/htox-macos",
            run=[f"{BUILD}/htox-macos/bin/htox"],
            run_setup=["nix-build", "desktop", "-o", f"{BUILD}/htox-macos"],
        ),
        "ktox": App(
            "jvm-toxcore-c/apps/client",
            bash("native/build.sh desktop && ./gradlew --no-daemon :desktopApp:createDistributable"),
            "jvm-toxcore-c/apps/client/desktopApp/build/compose/binaries/main/app/ktox.app",
            lambda: {"TOXCORE_SRC": str(CTOXCORE)},
            run=[f"{OUT}/macos/ktox.app/Contents/MacOS/ktox"],
            brew=("nasm", "ninja"),
        ),
        "rtox": App(
            "rs-toxcore-c",
            bash(
                "RUSTFLAGS=-Clink-arg=-Wl,-rpath,@executable_path cargo build --release -p rtox"
                f" && {beside_toxcore('rtox', 'target/release/rtox')}"
            ),
            f"{BUILD}/rtox-macos",
            lambda: {"PKG_CONFIG_PATH": str(MACOS_TOXCORE / "lib/pkgconfig")},
            run=[f"{OUT}/macos/rtox/rtox"],
            brew=("pkgconf", "libsodium", "opus", "libvpx"),
        ),
    },
    "windows": {
        "btox": btox("windows", "windows --release", "btox/build/windows/x64/runner/Release", [str(OUT / "windows/btox/btox.exe")]),
    },
    "web": {
        # A static page. Hatter's browser host reaches Tox relays through a
        # WebSocket gateway.
        "htox": App(
            "hs-tox/apps/client/browser",
            nix_shell(f"rm -rf {BUILD}/htox-web && ./build.sh {BUILD}/htox-web"),
            f"{BUILD}/htox-web",
        ),
    },
    "ios": {
        # A simulator build, which doesn't need signing, and an unsigned one for
        # iPhones. An IPA is a zip of the app in Payload/.
        "btox": App(
            "btox",
            bash(
                "tools/prepare && flutter build ios --simulator --debug && flutter build ios --release --no-codesign"
                f" && rm -rf {BUILD}/btox-ios && mkdir -p {BUILD}/btox-ios/Payload"
                f" && cp -R build/ios/iphoneos/Runner.app {BUILD}/btox-ios/Payload/"
                f" && cd {BUILD}/btox-ios && zip -qry btox.ipa Payload"
            ),
            "btox/build/ios/iphonesimulator/Runner.app",
            btox_toxcore("ios"),
            extra={"device": f"{BUILD}/btox-ios/btox.ipa"},
        ),
        "htox": App(
            "hs-tox/apps/client",
            bash(f"ios/build.sh {BUILD}/htox-ios"),
            f"{BUILD}/htox-ios/htox.app",
            extra={"device": f"{BUILD}/htox-ios/htox.ipa"},
            failed="hTox failed to start",
        ),
        "rtox": App(
            "rs-toxcore-c/apps/rtox/ios",
            bash(f"./build.sh {TOXCORE_OUT / 'apple'}"),
            "rs-toxcore-c/apps/rtox/ios/build/simulator/rTox.app",
            extra={"device": "rs-toxcore-c/apps/rtox/ios/build/device/rTox.ipa"},
            brew=("pkgconf",),
        ),
    },
}


def deploy(script: str, *args: str, name: str) -> None:
    """Run c-toxcore's other/deploy/SCRIPT and move its toxcore-NAME to out/toxcore/NAME."""
    run([f"other/deploy/{script}", *args], CTOXCORE)
    remove(TOXCORE_OUT / name)
    TOXCORE_OUT.mkdir(parents=True, exist_ok=True)
    shutil.move(CTOXCORE / f"toxcore-{name}", TOXCORE_OUT / name)


def toxcore_android() -> None:
    TOXCORE_OUT.mkdir(parents=True, exist_ok=True)
    run(["nix-build", "other/android", "-A", "toxcore", "-o", str(TOXCORE_OUT / "android")], CTOXCORE)


def framework(toxcore: Path, out: Path, versioned: bool) -> None:
    """Make a Tox.framework at `out` from c-toxcore's other/deploy output.

    Like c-toxcore's other/deploy/apple/make-framework.sh, which needs x86_64
    as well. Xcode only takes a macOS framework as a versioned bundle.
    """
    remove(out)
    inner = out / "Versions/A" if versioned else out
    inner.mkdir(parents=True)
    shutil.copytree(toxcore / "include/tox", inner / "Headers")
    shutil.copy(toxcore / "lib/libtoxcore.dylib", inner / "Tox")
    run(["install_name_tool", "-id", f"@rpath/Tox.framework/{(inner / 'Tox').relative_to(out)}", str(inner / "Tox")])
    resources = inner / "Resources" if versioned else inner
    resources.mkdir(exist_ok=True)
    shutil.copy(CTOXCORE / "other/deploy/apple/Info.plist", resources / "Info.plist")
    if versioned:
        (out / "Versions/Current").symlink_to("A")
        for name in ("Headers", "Resources", "Tox"):
            (out / name).symlink_to(f"Versions/Current/{name}")


def toxcore_apple() -> None:
    """Build a Tox.xcframework for macOS, iOS and the iOS simulator, on arm64 only."""
    work = BUILD / "apple"
    frameworks = []
    for target, command, versioned in (
        ("ios-arm64", ["other/deploy/ios.sh", "ios-arm64"], False),
        ("iphonesimulator-arm64", ["other/deploy/ios.sh", "iphonesimulator-arm64"], False),
        ("macos-arm64", ["other/deploy/macos.sh", "arm64"], True),
    ):
        run(command, CTOXCORE)
        framework(CTOXCORE / f"toxcore-{target}", work / target / "Tox.framework", versioned)
        frameworks += ["-framework", str(work / target / "Tox.framework")]
    remove(TOXCORE_OUT / "apple")
    run(["xcodebuild", "-create-xcframework", "-output", str(TOXCORE_OUT / "apple/Tox.xcframework"), *frameworks])
    replace(CTOXCORE / "toxcore-macos-arm64/include", TOXCORE_OUT / "apple/include")
    # Desktop apps on macOS link this directly.
    replace(CTOXCORE / "toxcore-macos-arm64", MACOS_TOXCORE)


TOXCORE: dict[str, Callable[[], None]] = {
    "android": toxcore_android,
    "apple": toxcore_apple,
    "linux": lambda: deploy("linux.sh", "x86_64", name="linux-x86_64"),
    "windows": lambda: deploy("windows.sh", name="windows-x86_64"),
}


@contextlib.contextmanager
def log_group(name: str, verbose: bool) -> Iterator[None]:
    """Use a collapsible group on GitHub Actions and a plain heading elsewhere."""
    if verbose:
        print(f"::group::{name}" if GITHUB else f"== {name}", flush=True)
    try:
        yield
    finally:
        if verbose and GITHUB:
            print("::endgroup::", flush=True)


def fetch_sources(sources: Path) -> bool:
    """Check out each source and record the fetched commits in out/sources.lock."""
    lock = []
    # Nix can't read the reftable format, which some set as their default. This
    # also covers the submodules that git clones for us.
    os.environ["GIT_DEFAULT_REF_FORMAT"] = "files"
    try:
        for line in sources.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            name, url, ref = line.split()
            print(f"== {name}: {url} {ref}", flush=True)
            repo = SRC / name
            if not (repo / ".git").is_dir():
                repo.mkdir(parents=True, exist_ok=True)
                run(["git", "init", "-q"], repo)
                run(["git", "remote", "add", "origin", url], repo)
            run(["git", "remote", "set-url", "origin", url], repo)
            run(["git", "fetch", "-q", "--depth", "1", "origin", ref], repo)
            run(["git", "checkout", "-q", "--force", "FETCH_HEAD"], repo)
            run(["git", "submodule", "update", "-q", "--init", "--recursive", "--depth", "1"], repo)
            lock.append(f"{name} {url} {run_out(['git', 'rev-parse', 'HEAD'], repo)}\n")
            print(f"   {run_out(['git', 'log', '-1', '--format=%h %s'], repo)}", flush=True)
    except subprocess.CalledProcessError:
        return False
    # Write the whole file at the end, because `sources` may be out/sources.lock.
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sources.lock").write_text("".join(lock))
    return True


def newest(pattern: str) -> Path | None:
    found = sorted(glob.glob(str(SRC / pattern)), key=os.path.getmtime)
    return Path(found[-1]) if found else None


def build_app(system: str, name: str, app: App, log: Path, verbose: bool) -> bool:
    """Build an app and copy it to out/SYSTEM. Return whether it worked."""
    with log.open("w") as out:
        try:
            install_brew(app)
            env = {**os.environ, **app.setup()}
            proc = subprocess.Popen(
                app.command, cwd=SRC / app.dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                out.write(line)
                if verbose:
                    print(line, end="", flush=True)
            if proc.wait() != 0:
                return False
        except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
            print(e, file=out)
            if verbose:
                print(e, flush=True)
            return False
        outputs = [(app.output, name)] + [(pattern, f"{name}.{key}") for key, pattern in app.extra.items()]
        for pattern, dest in outputs:
            found = newest(pattern)
            if found is None:
                print(f"no output matching {pattern}", file=out)
                return False
            # A nix-build result is a symlink to the Nix store: copy what it
            # points to, and take the suffix from the pattern, not the store name.
            replace(found.resolve(), OUT / system / (dest + Path(pattern).suffix))
        return True
