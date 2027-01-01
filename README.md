# ai-bin

<img src="docs/bin.jpg" alt="The assembled bin: green 3D-printed lid with the camera arm, Raspberry Pi and AI HAT on top, sitting on the lazy susan bearing and the bottom part" width="420">

A trash bin that sorts itself. Drop something on the chute, a camera and a little AI chip figure out if it's garbage, recycling or compost, and the lid spins over the right section and drops it in.

I'm building it for a YouTube video (coming soon), mostly because sorting trash is kinda confusing and a lot of it ends up in the wrong bin.

> 🚧 **Work in progress.** The bin is fully built and it sorts real items on its own now 🎉 The AI still gets some things wrong, and big shadows can still fool it into sorting an empty chute.

## How it works

1. You put an item on the **chute**, a flap on top of the bin.
2. The **camera** notices something landed and waits until it's been sitting still for a second, so a passing hand or shadow doesn't count.
3. The Raspberry Pi compares the photo to the empty chute to find the item, and zooms in on it. Then its AIs vote for garbage, recycling or compost. One already knows everyday objects by name and has a slower big brother it asks when it isn't sure, and one was trained only on trash and runs on the **AI HAT**.
4. Anything it isn't sure about goes to garbage, because one wrong item can mess up a whole recycling load.
5. The **lid** (the whole spinning top) turns over that section, the chute opens, the item drops, and the lid goes back home.

The bin itself is round and split into 3 pizza-slice sections. The Pi, camera and servo board all ride on the spinning lid.

## Progress

- [x] Lid and chute servos set up and tested
- [x] Camera mounted and aimed at the chute
- [x] AI recognizes stuff on the chute (an apple at 78%)
- [x] Print and assemble the bottom part (the whole bin is built now, see photo)
- [x] Train a first custom model on photos from the bin's own camera (the stock one only knows about 80 everyday things and once called an apple a person)
- [x] Add two object models that know everyday items by name, so they can vote alongside the trash model
- [x] Make the AI zoom in on the item, test 15 or so other AIs, and switch to the best ones
- [x] Sort an item end to end (first real sorts with the AI on 2027-01-01)
- [x] Mostly stop it sorting an empty chute: it kept going off by itself, mostly because autofocus made the "empty" photo blurry. Focus is locked now, it ignores soft light changes and shadows, and the AI double-checks the chute isn't bare. On the real bin it ghosts a lot less, but a head shadow can still set it off
- [ ] Ignore shadows and notice clear tape: it now checks if the chute's brushed texture is covered up, because a shadow doesn't hide the texture and an item does (works on saved photos, not tested on the real bin yet)
- [ ] Get it back up to speed: the fix made it slower to notice items and to get ready again after a sort, so the waits were cut back (being tested)
- [ ] Keep tuning the AI until it gets things right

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
| `trash_ai.py` | the AIs and how their votes add up |
| `zoom.py` | finds the item on the chute so the AI can zoom in on it |
| `bin_hw.py` | servo control, with safety limits so the lid can't wind up its own cables |
| `camera.py` | camera setup (full view, with colours, focus and exposure locked on the empty chute) |
| `01`–`05` | servo setup: find, set IDs, home the lid, teach slice positions, test moves |
| `06`–`09` | camera and AI tests, plus `07` for collecting training photos |
| `10_test_my_ai.py` | try the custom model without moving the servos |

It runs on Raspberry Pi OS with the `hailo-all` package for the AI HAT and [`ftservo-python-sdk`](https://github.com/ftservo/FTServo_Python) for the servos. The object models need `onnxruntime`. They're the base and large versions of [PE-Core](https://github.com/facebookresearch/perception_models) by Meta (Apache 2.0 license), shrunk to fit on the Pi, each with a small extra layer trained for this bin.

## Training photos

The AIs learned from photos taken on the bin's own chute, plus free photo sets. For the object models' extra layers, pieces of trash were cut out of these sets. The AI studied about 11,700 of them directly, plus 2,900 practice photos made by pasting some onto the empty chute.

- [TrashNet](https://github.com/garythung/trashnet) by Gary Thung and Mindy Yang (MIT)
- [RealWaste](https://archive.ics.uci.edu/dataset/908/realwaste) by Single, Iranmanesh and Raad, UCI Machine Learning Repository (CC BY 4.0)
- [Open Images](https://storage.googleapis.com/openimages/web/index.html) by Google (photos CC BY 2.0, labels CC BY 4.0)
- [Amazon Berkeley Objects](https://amazon-berkeley-objects.s3.amazonaws.com/index.html) by Amazon and UC Berkeley (CC BY 4.0)

The small trash model was trained with [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) (AGPL-3.0).
