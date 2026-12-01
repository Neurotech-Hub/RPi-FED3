# Pi host setup

## Boot image

Raspberry Pi Imager was used to create the boot image.

## Sync this repo on the Pi

First time:

```bash
git clone https://github.com/Neurotech-Hub/RPi-FED3.git
cd RPi-FED3
```

Later updates:

```bash
cd ~/RPi-FED3   # or wherever you cloned it
git pull
```

## Coming soon

- OS / package prerequisites
- Installing `requirements.txt`
- USB serial permissions and `/dev/serial/by-id/` mapping
- Running `fed_tester.py`
