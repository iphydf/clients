# Tox clients

This repository builds all our Tox apps from their development branches in one
place. It's just a convenience for anyone who wants to try them out. Each app is
still built and released from its own repository.

The `./build` script clones the branches listed in `sources` into `src/` using
the same layout as a toktok-stack checkout. It then builds each app with its own
build scripts.

```sh
./build                          # build all Android apps
./build htox btox                # build only these apps
./build --system linux           # build all Linux apps
./build --no-fetch ktox          # skip updating src/
SOURCES=my-sources ./build       # use other repos or branches (e.g. local paths)
./build --lock out/sources.lock  # build from a saved lock file
./build --toxcore apple          # build toxcore for apps that don't build it
```

Built apps end up in `out/SYSTEM/` (e.g. `out/android/htox.apk`) and logs are
written to `out/logs/`. The fetched commits are saved to `out/sources.lock`.

Most apps build toxcore themselves from `src/c-toxcore`. The others (bTox on
desktops and iOS, rTox on macOS and iOS, and Go Tox on macOS) take it from
`out/toxcore/`, which `--toxcore` builds with c-toxcore's own `other/deploy`
scripts.

## Tests

The `./test` script starts each built app and checks that it's still running
after 30 seconds without a crash. Android apps run on an x86_64 emulator, which
runs arm64 code through its ARM translation. They also have to show some text to
accessibility services, because that's how the tests drive the apps. As on a
screen reader user's phone, an accessibility service is on during the tests:
some UI toolkits only show what's on screen while one is. Apps with a scenario
in `./test` then go through it, e.g. hTox opens its profile, shows its Tox ID
and goes online. Screenshots and logs end up in `out/test/SYSTEM/APP/`.

```sh
./test htox                      # test hTox on the emulator
./test --system linux rtox       # test rTox on Linux, under Xvfb
```

We don't test the web builds yet. iOS apps run in the simulator. We also build
them for iPhones, as `out/ios/APP.device.ipa`, which we can't test. Sign those
again before you install them.

## CI

The `ci` workflow builds toxcore for each target, and each app on each system.
Every job fetches the branches itself, so rerunning one app builds the newest
commits. A test job after each app build runs the same commits. Both upload
their outputs as workflow artifacts. Apps other than APKs are uploaded as
tarballs, because artifacts lose symlinks and file modes.

We sign the APKs with the same key as the builds on our phones, so they can be
installed over existing builds without losing app data. The debug keystore is
stored as base64 in the `ANDROID_DEBUG_KEYSTORE` secret.

We compile C and C++ with ccache, and keep one cache per app across runs.

## Apps

| App          | Repository           | Branch       | Built here                          |
| ------------ | -------------------- | ------------ | ----------------------------------- |
| bTox         | iphydf/btox          | `feats`      | Android, Linux, macOS, Windows, iOS |
| Go Tox       | iphydf/go-toxcore-c  | `client`     | Android, Linux, macOS               |
| hTox         | iphydf/hs-tox        | `client`     | Android, Linux, macOS, iOS, web     |
| JS Tox       | iphydf/js-toxcore-c  | `client`     | Android                             |
| kTox         | iphydf/jvm-toxcore-c | `client`     | Android, Linux, macOS               |
| PyTox        | iphydf/py-toxcore-c  | `apigen`     | Android                             |
| qTox         | iphydf/qTox          | `qml-ui`     | Android, Linux                      |
| qTox Widgets | iphydf/qTox          | `qml-ui`     | Android, Linux                      |
| rTox         | iphydf/rs-toxcore-c  | `chats-devs` | Android, Linux, macOS, iOS          |
| toxic        | iphydf/toxic         | `android`    | Android, Linux                      |

All apps build against the same toxcore version (`c-toxcore` on the
`array-params` branch).

## Prerequisites

- Nix.
- Python 3.10 or later.
- Flutter, for bTox on desktops and iOS (as in bTox's CI).
- podman (only needed for the qTox builder image). If it isn't installed,
  `./build` gets it from nixpkgs.
