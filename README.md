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
./build --no-fetch ktox          # skip updating src/
SOURCES=my-sources ./build       # use other repos or branches (e.g. local paths)
./build --lock out/sources.lock  # build from a saved lock file
```

Built APKs end up in `out/android/` and logs are written to `out/logs/`. The
fetched commits are saved to `out/sources.lock`.

## CI

The `android` workflow builds `c-toxcore/other/android` once and saves the
locked commits. It then builds all the apps in parallel against those commits
and uploads the APKs as workflow artifacts.

We sign the APKs with the same key as the builds on our phones, so they can be
installed over existing builds without losing app data. The debug keystore is
stored as base64 in the `ANDROID_DEBUG_KEYSTORE` secret.

We compile C and C++ with ccache, and keep one cache per app across runs.

## Apps

| App          | Repository              | Branch       | Built here |
| ------------ | ----------------------- | ------------ | ---------- |
| bTox         | iphydf/btox             | `feats`      | Android    |
| Go Tox       | iphydf/go-toxcore-c     | `client`     | Android    |
| hTox         | iphydf/hs-tox           | `client`     | Android    |
| JS Tox       | iphydf/js-toxcore-c     | `client`     | Android    |
| kTox         | iphydf/jvm-toxcore-c    | `client`     | Android    |
| PyTox        | iphydf/py-toxcore-c     | `apigen`     | Android    |
| qTox         | iphydf/qTox             | `qml-ui`     | Android    |
| qTox Widgets | iphydf/qTox             | `qml-ui`     | Android    |
| rTox         | iphydf/rs-toxcore-c     | `chats-devs` | Android    |
| toxic        | iphydf/toxic            | `android`    | Android    |

All apps build against the same toxcore version (`other/android` in `c-toxcore`
on the `array-params` branch).

## Prerequisites

- Nix.
- Python 3.10 or later.
- podman (only needed for the qTox builder image). If it isn't installed,
  `./build` gets it from nixpkgs.
