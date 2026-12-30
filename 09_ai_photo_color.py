"""Lock the colours on the empty chute, take one photo, let the AI HAT say what it sees, and save it with boxes as ai.jpg."""
import time
import numpy as np
from PIL import Image, ImageDraw
from picamera2 import Picamera2
from picamera2.devices import Hailo

NAMES = """person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,
parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,
suitcase,frisbee,skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,
bottle,wine glass,cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,
cake,chair,couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,
toaster,sink,refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush""".replace("\n", "").split(",")

with Hailo("/usr/share/hailo-models/yolov8s_h8l.hef") as hailo, Picamera2() as cam:
    cam.configure(cam.create_still_configuration(
        main={"size": (640, 360), "format": "BGR888"}, sensor={"output_size": (2304, 1296), "bit_depth": 10}))
    cam.start()
    cam.set_controls({"AfMode": 2})
    input("Leave the chute EMPTY, hold the camera still, then press Enter: ")
    time.sleep(3)
    gains = cam.capture_metadata()["ColourGains"]
    cam.set_controls({"AwbEnable": False, "ColourGains": gains})
    print("Colours locked:", gains)
    input("Now put the trash on, then press Enter: ")
    time.sleep(2)
    square = np.zeros((640, 640, 3), dtype=np.uint8)
    square[140:500] = cam.capture_array("main")
    results = hailo.run(square)

picture = Image.fromarray(square)
draw = ImageDraw.Draw(picture)
found = 0
for number, boxes in enumerate(results):
    for y0, x0, y1, x1, score in boxes:
        if score < 0.3:
            continue
        found += 1
        label = f"{NAMES[number]} {score:.0%}"
        print("I see:", label)
        draw.rectangle([x0 * 640, y0 * 640, x1 * 640, y1 * 640], outline="red", width=3)
        draw.text((x0 * 640 + 5, y0 * 640 + 5), label, fill="red")
if not found:
    print("I don't recognize anything")
picture.save("ai.jpg")
print("Saved ai.jpg")
