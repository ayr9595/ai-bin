# ai-bin

<img src="docs/bin.jpg" alt="The bin's spinning lid with the Raspberry Pi, AI HAT, camera and servo board on top" width="420">

A trash bin that sorts itself. Drop something on the chute, a camera and a little AI chip figure out if it's garbage, recycling or compost, and the lid spins over the right section and drops it in.

I'm building it for a YouTube video (coming soon), mostly because sorting trash is kinda confusing and a lot of it ends up in the wrong bin.

> 🚧 **Work in progress.** The AI can recognize some items and both servos work, but the bin doesn't sort on its own yet.

## How it works

1. You put an item on the **chute**, a flap on top of the bin.
2. The **camera** notices something landed and waits for it to sit still.
3. The **AI HAT** on the Raspberry Pi looks at the photo and guesses what it is, like "apple" or "bottle".
4. The guess maps to a section. Apple goes to compost, bottle goes to recycling, and anything it isn't sure about goes to garbage, because one wrong item can mess up a whole recycling load.
5. The **lid** (the whole spinning top) turns over that section, the chute opens, the item drops, and the lid goes back home.

The bin itself is round and split into 3 pizza-slice sections. The Pi, camera and servo board all ride on the spinning lid.

## Progress

- [x] Lid and chute servos set up and tested
- [x] Camera mounted and aimed at the chute
- [x] AI recognizes stuff on the chute (an apple at 78%)
- [ ] Print and assemble the bottom part
- [ ] Sort an item end to end
- [ ] Train a custom model on real school trash (the stock one only knows about 80 everyday things and once called an apple a person)

## Parts

| Part | What it does |
|---|---|
| Raspberry Pi 5 (4GB) + Active Cooler | the brain |
| Raspberry Pi AI HAT+ (13 TOPS, Hailo-8L) | runs the AI fast enough to be useful |
| Raspberry Pi Camera Module 3 | looks at the chute |
| 2x Feetech STS3215 servos (12V) | one spins the lid, one opens the chute |
| Waveshare Bus Servo Adapter (A) + 12V supply | lets the Pi talk to and power the servos |
| 12" lazy susan bearing | lets the lid spin smoothly |
| 3D-printed parts | basically everything else, designed in Onshape |

## The code

| File | What it does |
|---|---|
| `sort_bin.py` | the main program: wait for an item, classify it, sort it |
| `bin_hw.py` | servo control, with safety limits so the lid can't wind up its own cables |
| `camera.py` | camera setup (autofocus, full view, colours locked on the empty chute) |
| `01`–`05` | servo setup: find, set IDs, home the lid, teach slice positions, test moves |
| `06`–`09` | camera and AI tests, plus `07` for collecting training photos |

It runs on Raspberry Pi OS with the `hailo-all` package for the AI HAT and [`ftservo-python-sdk`](https://github.com/ftservo/FTServo_Python) for the servos.
