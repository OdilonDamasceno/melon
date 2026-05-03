
import time

from src import Radio

radio = Radio(
    bus=1,
    device=0,
    gd0_pin="PI00"
)

while True:
    data = radio.receive()
    if data:
        print("Received:", data)
        time.sleep(3)  # Simulate processing time
        print("Transmitting back...")
        radio.transmit(data)
        break
    else:
        print("No data received.")

radio.replay_signal("sinal.json")
