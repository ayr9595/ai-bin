"""Step 5: grab one photo from the Pi Camera Module 3 to check it works and is aimed at the chute."""
from picamera2 import Picamera2

import camera

with Picamera2() as cam:
    camera.start(cam)          # full view + autofocus, same as the AI scripts
    cam.capture_file("test.jpg")
print("Saved test.jpg. Open it in VS Code or Pi Connect to check the framing.")
