# Wired CarPlay & Android Auto TBT

Show turn arrows and distance on the instrument cluster using the factory USB connection for CarPlay or Android Auto.

**Android Auto is experimental.** This branch adds support for wired Android Auto. The published [v0.2.1 USB installer](https://github.com/asvrada/asurada.wired-carplay-aa-tbt/releases/download/v0.2.1/asurada.wired-carplay-aa-tbt-0.2.1-usb.zip) supports CarPlay only.

## Compatibility

Requires [NEMESIS](https://github.com/xwtk/hmg_nemesis) 1.17.4 or newer. For cars with factory Wi-Fi, use [projection.turn-by-turn](https://github.com/xwtk/projection.turn-by-turn).

The combined package requires compatible versions of all four factory apps (DiPO, iAP2, GPM and Navi) and the Android Auto receiver library. A mismatch can prevent installation even if you only use CarPlay.

Remove conflicting projection packages such as `projection.turn-by-turn`, `projection.carplay-aa` and `enhanced.projection` before installing. See [NEMESIS.data.in](NEMESIS.data.in) for the full conflict list.

CarPlay has been tested on a 2023 Hyundai Elantra N. Android Auto still needs an in-car test.

## Installation

For Android Auto, build this branch and copy `NEMESIS.data` and the package ZIP from `build/release/` to the root of a USB drive. If using a `-usb.zip` installer, extract the outer archive to the drive instead. Leave the inner ZIP intact.

Follow the [NEMESIS installation guide](https://github.com/xwtk/hmg_nemesis/wiki/Packages#53-install-on-the-unit).

## Testing in the car

While parked, connect an Android phone over USB and start a route in Google Maps. Check that the cluster shows the next turn and distance. Cancel the route and check that the guidance clears. Repeat with a USB disconnect during guidance. Check that factory navigation can take over again, then repeat with CarPlay.

## Build

```sh
git submodule update --init --recursive
python3 -B -m unittest -q
./build.sh
(cd build/release && sha256sum -c sha256sums.txt)
```

[AGPL-3.0](LICENSE)
