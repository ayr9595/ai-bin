"""Step 5: grab one photo from the Pi Camera Module 3 to check it works and is aimed at the chute."""
import time

from picamera2 import Picamera2

with Picamera2() as cam:
    cam.configure(cam.create_still_configuration(main={"size": (1920, 1080)}))
    cam.start()
    time.sleep(2)               # let autofocus and exposure settle
    cam.capture_file("test.jpg")
print("Saved test.jpg. Open it in VS Code or Pi Connect to check the framing.")
