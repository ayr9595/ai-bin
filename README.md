# ai-bin
Code for a self-sorting trash bin. A Raspberry Pi with a Hailo AI HAT classifies trash from a camera photo, then servos spin the lid and open the chute to drop it into the right section.

## Getting updates on the Pi

Code changes land here on GitHub. Once a change is merged, update the Pi from the green `ayrton@aibin` terminal:

```bash
cd ~/ai-bin
git pull
```

`git pull` never touches `positions.json`, photos (`*.jpg`), `dataset/`, `logs/` or `.venv/`, because they're listed in `.gitignore`. Those stay on each device.

**First time only** (Pi): `git clone https://github.com/ayr9595/ai-bin.git ~/ai-bin`

---

## Full setup guide

Goal: bin sorts an item end to end by **Jan 4** (back at school Jan 5).

## Tonight: servo tests from your Windows PC (no SD card needed)

The servo scripts work on Windows too. Only the camera and AI ones need the Pi.

1. Install Python 3 from python.org and tick **"Add python.exe to PATH"** on the first screen.
2. Get the code: download this repo (green **Code** button → **Download ZIP**) or `git clone` it, somewhere like `Documents\ai-bin`. Open that folder in VS Code, then open a terminal (Ctrl+`).
3. `pip install ftservo-python-sdk`
4. Wiring is the same as section 2: jumper on **B**, 12V into the board, and your USB-A to USB-C cable into the PC. Plug in **one servo** for now.
5. Open **Device Manager → Ports (COM & LPT)**. You should see something like *USB-SERIAL CH343 (COM5)* or *USB Serial Device (COM5)*.
   - If nothing appears, the cable might be charge-only, so try another one.
   - If it shows up with a yellow ⚠️, install the **CH343SER** driver from WCH's site (wch-ic.com).
6. Run `python 01_scan.py`. It finds the COM port by itself. If it picks the wrong one, add the port: `python 01_scan.py COM5`
7. With only the chute servo plugged in: `python 02_set_id.py 1 2`. Then plug both in and run `python 01_scan.py` again to check you get IDs 1 and 2.
8. Next, run steps 5–7 from the table below: park the lid at home, then teach and the move test once the lid is mounted. The `positions.json` they make carries over, so copy it to the Pi later with the rest of the folder.

**No SD reader?** A Pi 5 can install its OS straight onto the microSD with no PC. Plug in Ethernet, a keyboard and a monitor, then hold **Shift** while it boots to start Network Install. Otherwise you'll need the reader.

## 0. Parts check

The parts list in my notes is from November. Tell me if any of this changed:

**Names:** the **lid** is the whole spinning top, and the **chute** is the trapdoor on it that drops the item. The Pi and servo board ride on the lid. The lid servo sits underneath it.

- **Servos:** 2x Feetech STS3215, the **12V / 30kg** version ✅ (confirmed). The lid servo is ID 1 and the chute servo is ID 2.
- **Driver:** Waveshare **Bus Servo Adapter (A)**
- **Power:** 12V 5A barrel-jack supply for the servos. The Pi 5 gets its official 27W USB-C supply.
- **Pi side:** Pi 5 4GB, Active Cooler, AI HAT+ 13 TOPS, Camera Module 3 on the 500mm Pi 5 cable
- **Slices:** garbage, recycling and compost ✅ (confirmed)

## 1. Power rules (the "don't fry anything" part)

- **Everything stays unplugged while you connect stuff.** That means the 12V brick out of the wall and the Pi's USB-C out.
- The 12V supply goes **only into the servo driver board**. It never goes to the Pi.
- The Pi runs **only from its 27W USB-C supply**. The servos never take power from the Pi.
- The USB cable between the Pi and the driver board carries data only, so the two can safely share it.
- **Power on:** Pi first, let it boot, then plug in the 12V. **Power off:** unplug the 12V first, then shut down the Pi.
- The driver board takes 9–12.6V, and Waveshare says that has to match the servo voltage. That's why the 12V servos need the 12V brick.

## 2. Wiring

### Pi stack (skip anything already done)
1. Stick the Active Cooler on the Pi 5 and plug its fan cable into the FAN header.
2. Put the stacking header on the GPIO pins. Connect the AI HAT+ ribbon to the Pi's PCIe connector, then mount the HAT on the standoffs.
3. **Camera:** feed the ribbon through the slot in the AI HAT+.
   - **Pi end** (narrow 22-pin): plug it into **CAM/DISP 0**, the one between the micro-HDMI and Ethernet ports. Lift the flap, push the cable in with the **metal contacts facing away from the flap**, then press the flap down until it clicks.
   - **Camera end** (wide 15-pin): insert it with the **contacts facing the camera board**, then close the flap.
   - The camera, Pi and board all ride on the lid together, so the ribbon doesn't twist. Just don't fold it sharply.

### Servos + driver board
4. **Both servos ship as ID 1**, so give them different IDs before chaining them together (step 5 of the testing list below). Until then, plug in **one servo at a time**.
5. Move the driver board's **jumper cap to B**. B means USB mode (A is for wiring it to GPIO serial pins, which we're not doing).
6. Plug the servo's 3-pin cable into a servo port on the board. Later the second servo can go in the other port, or chain off the first servo's second port. Either works since they share one bus.
7. Plug the 12V brick's barrel into the board's **DC jack**. Use the jack or the green screw terminal, never both.
8. Run your **USB-A to USB-C cable** from the board's USB-C port to any USB port on the Pi.

```
wall ── 12V 5A brick ──► Waveshare board (DC jack) ──3-pin──► lid servo (ID 1) ──3-pin──► chute servo (ID 2)
                            │ USB-C (jumper on B)
wall ── 27W USB-C ──► Pi 5 ◄┘ USB-A
                      ├─ AI HAT+ (PCIe ribbon + GPIO)
                      └─ CAM/DISP 0 ── 500mm ribbon ──► Camera Module 3 (on the lid)
```


### Cables riding on the lid (no wind-up)
The Pi and board spin with the lid, so their power cables twist when it turns. The code makes sure that never builds up:
- The lid servo runs in normal single-turn position mode. It goes straight to a target angle and comes back the same way, so it can't do a full turn or keep spinning.
- The lid only ever goes **home → slice → home**, so every move gets undone on the way back.
- Lid home is fixed at 2048, the middle of the servo's range. `04_teach_positions.py` saves the lid's range (taught slices plus about 5°) **inside the servo itself**, and the code refuses any target outside it. It also stops you if a slice is more than ~165° from home.
- Leave enough cable slack for the furthest slice. The teach script prints the total swing. Give the short servo wire a little slack at the bottom so it doesn't catch.

## 3. Software setup (on the Pi, over VS Code Remote-SSH)

```bash
cat /etc/os-release            # should say trixie (64-bit). The Hailo docs are written for Trixie
sudo apt update && sudo apt full-upgrade -y
sudo rpi-eeprom-update -a
sudo reboot

sudo apt install -y dkms
sudo apt install -y hailo-all rpicam-apps
sudo usermod -aG dialout $USER  # lets you use the servo USB port without sudo
sudo reboot

hailortcli fw-control identify  # should print the Hailo-8L board. "<N/A>" for serial is normal
rpicam-hello -t 5000            # 5-second camera preview (view it through Pi Connect)
```

Get the code onto the Pi with git (see "Getting updates on the Pi" at the top). Then:

```bash
git clone https://github.com/ayr9595/ai-bin.git ~/ai-bin
cd ~/ai-bin
python3 -m venv --system-site-packages .venv   # system packages = picamera2 + Hailo come along
source .venv/bin/activate
pip install ftservo-python-sdk
```

## 4. Test one piece at a time

Run these in order and don't move on until each one works.

| # | Run | What you should see |
|---|---|---|
| 1 | `ls /dev/serial/by-id/` (Pi) or Device Manager (Windows) | one entry for the servo adapter (if not, check the USB cable and that the jumper is on B) |
| 2 | `python 01_scan.py` (one servo, 12V on) | `ID 1: model ..., position ...` |
| 3 | `python 02_set_id.py 1 2` with **only the chute servo** plugged in | chute servo is now ID 2 ✅ done |
| 4 | Plug in both, `python 01_scan.py` | IDs 1 and 2 |
| 5 | `python 03_lid_home.py` | moves the lid servo to **home (2048)** and holds it there. Build or line up the bottom part around this. ✅ Loose test passed |
| 6 | Mount the lid, then `python 04_teach_positions.py` | the lid goes to home (2048), then torque turns off. Turn it by hand to each slice and press Enter. Home is never changed. This saves `positions.json` and locks the lid's range into the servo. The chute keeps its measured positions (closed 2048, open 3100) unless you add `chute` |
| 7 | `python 05_move_test.py` | lid goes home → slice → home for each slice, opening the chute at each one. Half speed by default, `python 05_move_test.py full` for full |
| 8 | `python 06_camera_test.py` | `test.jpg` showing the chute |
| 9 | `rpicam-hello -t 0 --post-process-file /usr/share/rpi-camera-assets/hailo_yolov8_inference.json` | live boxes around objects, which means the AI HAT works |
| 10 | `python sort_bin.py --manual` | drop an item, type g/r/c, and it sorts. That's the mechanics done |
| 11 | `python sort_bin.py` | **AI picks the bin**. That's end to end done 🎉 |

**Speeds** (top of `bin_hw.py`): the chute runs near max (`CHUTE_SPEED = 3000`) and the lid runs slower (`LID_SPEED = 1000`, gentler accel) because it's carrying the Pi and board.

**Re-centring (the 0/360 seam fix):** writing 128 to a servo's torque register makes its current spot read 2048, which is as far from the 0/4095 seam as it gets. Both servos are **already done**: lid home is 2048 (old raw 295) and chute closed is 2048. ⚠️ **Don't re-centre the lid again.** The bottom part is built around its home, so re-centring would shift home. Nothing in the code re-centres the lid. `bus.recentre()` only runs on the chute, and only if you ask for it with `python 04_teach_positions.py chute`.

Ctrl+C stops `sort_bin.py` and parks the lid at home. Every item gets photographed into `logs/`, which is free training data and B-roll.

## 5. How the AI works (v1 → v2)

- **v1 (works day one):** the YOLOv8 model that comes with the AI HAT+ already recognises about 80 everyday things (bottle, cup, banana, apple, sandwich...). `sort_bin.py` maps those to bins in `COCO_TO_BIN`. Anything it doesn't know goes to **garbage**, since one wrong item can contaminate a whole recycling load. This version will get chip bags, wrappers and coffee cups wrong, and that's expected.
- **v2 (the real one):** run `python 07_collect_data.py` and take a few hundred photos per category of actual school trash on the chute. Then we train a custom model on those and drop it in. I'll set up the training steps once there's data. Bonus: "the v1 AI thinks a chip bag is a cell phone" is a great video moment.

## 6. If something's off

- **No servos found:** is the 12V on? Is the jumper on B? Do both servos still have ID 1? If so, unplug one and redo step 3.
- **Permission denied on /dev/tty…:** you need the `dialout` group plus a reboot, from section 3.
- **Teach script says a slice is too far from home:** the slices need to sit within about 165° either side of home. Check the bottom part lines up with home.
- **Servo buzzes or stalls:** the lid is rubbing or too heavy. Lower `SPEED` / `ACCEL` in `bin_hw.py`, check the lazy susan spins freely by hand.
- **Triggers with nothing on the chute / misses small items:** tune `PIXEL_CHANGE` and `ITEM_AREA` at the top of `sort_bin.py`. Steady lighting helps a lot.
- **`hailortcli` can't find the device:** reseat the PCIe ribbon (power off first) and run `sudo apt full-upgrade` again.

Sources: [Waveshare Bus Servo Adapter (A) wiki](https://www.waveshare.com/wiki/Bus_Servo_Adapter_(A)), [Waveshare wiring examples](https://docs.waveshare.com/Bus_Servo_Adapter_A/Product-Wiring-Example), [Raspberry Pi AI software docs](https://raspberrypi.com/documentation/computers/ai.html), [Camera Module 3 quick start](https://www.raspberrypi.com/quickstart/raspberry-pi-camera-module-3/), [Feetech FTServo_Python SDK](https://github.com/ftservo/FTServo_Python), [Feetech 12V STS3215](https://robotshop.com/products/feetech-12v-30kgcm-magnetic-encoding-servo-sts3215).
