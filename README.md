# Deprecated: Wired CarPlay & Android Auto TBT

USE [projection.turn-by-turn](https://github.com/xwtk/projection.turn-by-turn) INSTEAD.

---

A NEMESIS package that displays turn-by-turn navigation directions on the instrument cluster via wired CarPlay.

Android Auto support is Work In Progress.

## Compatibility

Requires [NEMESIS](https://github.com/xwtk/hmg_nemesis) 1.17.4 or newer.

Cars with factory wi-fi capability are unsupported. Please use [projection.turn-by-turn](https://github.com/xwtk/projection.turn-by-turn)

This package also conflicts with the following packages and doesn't work if they are installed:
- `projection.turn-by-turn`
- `projection.carplay-aa`
- `enhanced.projection`

### Tested

- 2023 Hyundai Elantra N

## Installation

1. Open **Releases** on GitHub and download [`asurada.wired-carplay-aa-tbt-0.2.1-usb.zip`](https://github.com/asvrada/asurada.wired-carplay-aa-tbt/releases/download/v0.2.1/asurada.wired-carplay-aa-tbt-0.2.1-usb.zip).
2. Extract it to the root of a USB drive. You should see `NEMESIS.data` beside `asurada.wired-carplay-aa-tbt-0.2.1.zip`. Leave the inner ZIP intact.

See the [NEMESIS package installation guide](https://github.com/xwtk/hmg_nemesis/wiki/Packages#53-install-on-the-unit) for more details.

## Build

```sh
git submodule update --init --recursive
python3 -B -m unittest -q
./build.sh
(cd build/release && sha256sum -c sha256sums.txt)
```

[AGPL-3.0](LICENSE)
