from luma.core.interface.serial import i2c
from luma.core.interface.parallel import bitbang_6800
from luma.core.render import canvas
from src.modules.ch1116.ch1116 import ch1116
from time import sleep
from datetime import datetime
from subprocess import Popen,PIPE
from PIL import Image, ImageDraw, ImageFont

PORT=2
ADDR=0x3c

serial = i2c(port=PORT, address=ADDR)
device = ch1116(serial)
font = ImageFont.load_default(7)

WIDTH = device.width
HEIGHT = device.height

LINE_HEIGHT = font.size
MAX_LINES = HEIGHT // LINE_HEIGHT
MAX_CHARS = WIDTH // LINE_HEIGHT

LINES = [""]

def redraw(device):
  img = Image.new("1", device.size)
  draw = ImageDraw.Draw(img)
  for i, line in enumerate(LINES[-MAX_LINES:]):
    draw.text((0, i * LINE_HEIGHT), ''.join(LINES[:MAX_CHARS]), font=font, fill="white")
  device.display(img)

proc = Popen(["dmesg"], stdout=PIPE, text=True)

for line in proc.stdout:
  clean = line.strip()

  prev = LINES[-1]

  if clean != prev:
    LINES.append(clean)

  if len(LINES) > MAX_LINES:
    LINES.pop(0)

  redraw(device)
