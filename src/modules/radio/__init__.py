from datetime import datetime
import json
import time
import math
from spidev import SpiDev
from ._config import Strobe as s, Register as r, Config, Address as addr, CRYSTAL_FREQ, Frequency as f
import OPi.GPIO as GPIO

class Radio:
    def __init__(self, bus=0, device=0, gd0_pin=None, gd2_pin=None):
        spi = SpiDev()
        spi.open(bus, device)
        spi.max_speed_hz = 50000
        GPIO.cleanup()
        GPIO.setmode(GPIO.SUNXI)
        if gd0_pin:
            GPIO.setup(gd0_pin, GPIO.IN)
        if gd2_pin:
            GPIO.setup(gd2_pin, GPIO.IN)
        self.spi = spi
        self.gd0_pin = gd0_pin
        self.gd2_pin = gd2_pin
        self.reset()
        self.configure()

    def reset(self):
        self._strobe(s.SRES.value)
        time.sleep(0.1)

    def configure(self, frequency=433.92):
        for c in Config:
            self._write_reg(r[c.name].value, c.value)

        if frequency == 433.92:
            freq_reg_value = f.Hz433.value
        elif frequency == 315:
            freq_reg_value = f.Hz315.value
        else:
            freq_reg_value = self._calculate_freq_reg(frequency)
        self._write_reg(r.FREQ2.value, freq_reg_value[0])
        self._write_reg(r.FREQ1.value, freq_reg_value[1])
        self._write_reg(r.FREQ0.value, freq_reg_value[2])

    def receive(self, timeout=5):
        self._strobe(s.SIDLE.value)
        self._strobe(s.SRX.value)
        start_time = time.time()
        detected = False
        signals_count = 0
        initial_signal = 0
        last_pulse = 0
        pulses = []

        rssi_samples = []
        for _ in range(20):
            rssi_raw = self._read_burst(r.RSSI.value, 1)[0]
            if rssi_raw >= 128:
                rssi_dbm = (rssi_raw - 256) / 2 - 74
            else:
                rssi_dbm = rssi_raw / 2 - 74
            rssi_samples.append(rssi_dbm)
            time.sleep(0.05)
        baseline_rssi = sum(rssi_samples) / len(rssi_samples)
        threshold = baseline_rssi + 10

        while time.time() - start_time < timeout:
            if self.gd0_pin and GPIO.input(self.gd0_pin) == GPIO.HIGH:
                timestamp = time.perf_counter()
                rssi_raw = self._read_burst(r.RSSI.value, 1)[0]
                if rssi_raw >= 128:
                    rssi_dbm = (rssi_raw - 256) / 2 - 74
                else:
                    rssi_dbm = rssi_raw / 2 - 74

                if not detected and rssi_dbm > threshold:
                    detected = True
                    initial_signal = timestamp
                    last_pulse = timestamp
                    pulses = []

                if detected:
                    state = "1" if rssi_dbm > threshold else "0"
                    pulses.append((timestamp - initial_signal, state, rssi_dbm))

                    if rssi_dbm > threshold:
                        last_pulse = timestamp
                    if timestamp - last_pulse > 0.3 and detected:
                        detected = False
                        duration = timestamp - initial_signal
                        if duration > 0.05:
                            signals_count += 1
                            rssi_max = max([p[2] for p in pulses])
                            pattern = ''.join([p[1] for p in pulses[::3]])
                            timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
                            filename = f"sinal.json"
                            if len(pulses) > 1:
                                sampling_rate = len(pulses) / duration
                            else:
                                sampling_rate = 0
                            signal_data = {
                                "duration": duration,
                                "timestamp": timestamp_str,
                                "rssi_max": rssi_max,
                                "pattern": pattern,
                                "sampling_rate": sampling_rate,
                                "pulses": pulses
                            }
                            with open(filename, 'w') as f:
                                json.dump(signal_data, f, indent=2)
                            return pattern
            time.sleep(0.01)
        return None

    def transmit(self, data):
        transform_data = []
        for byte in data:
            for i in range(8):
                bit = (int(byte) >> (7 - i)) & 0x01
                transform_data.append(0xFF if bit == 1 else 0x00)

        self._strobe(s.SIDLE.value)
        self._write_fifo(transform_data)
        self._strobe(s.STX.value)
        while True:
            if self.gd0_pin and GPIO.input(self.gd0_pin) == GPIO.HIGH:
                break
            time.sleep(0.01)

    def replay_signal(self, json_file):
        GPIO.cleanup()
        GPIO.setmode(GPIO.SUNXI)
        GPIO.setup(self.gd0_pin, GPIO.OUT)
        with open(json_file, 'r') as f:
            data = json.load(f)
        
        pattern = data['pattern']
        # O tempo que cada caractere do pattern representa
        bit_duration = 1.0 / data['sampling_rate'] 
        
        print(f"Sinal carregado: {len(pattern)} bits.")
        print(f"Cada bit dura: {bit_duration*1000000:.2f} us")

        # 1. Configurar Rádio para TX Assíncrono
        self._strobe(0x30) # Reset
        time.sleep(0.1)
        
        # Configurações base 433.92 MHz
        self._write_reg(0x0D, 0x10) # FREQ2
        self._write_reg(0x0E, 0xB1) # FREQ1
        self._write_reg(0x0F, 0x3B) # FREQ0
        self._write_reg(0x12, 0x30) # MDMCFG2 (OOK)
        
        # CRÍTICO: GDO0 como entrada serial e desativar pacotes
        self._write_reg(0x02, 0x0D) # IOCFG0
        self._write_reg(0x08, 0x32) # PKTCTRL0 (Asynchronous)

        # 2. Entrar em modo Transmissão
        self._strobe(0x36) # SIDLE
        self._strobe(0x35) # STX
        time.sleep(0.005) # Estabilizar

        print("Transmitindo...")
        
        # 3. Transmissão em Tempo Real
        for bit in pattern:
            # Liga/Desliga o pino baseado no bit
            GPIO.output(self.gd0_pin, GPIO.HIGH if bit == '1' else GPIO.LOW)
            # Espera o tempo do bit com precisão
            alvo = time.perf_counter() + bit_duration
            while time.perf_counter() < alvo:
                pass # Busy wait para evitar latência do Linux
        
        GPIO.output(self.gd0_pin, GPIO.LOW)
        self._strobe(0x36) # SIDLE

    def _calculate_freq_reg(self, freq_mhz):
        freq_hz = int(freq_mhz * 1e6)
        freq_reg = int((freq_hz / CRYSTAL_FREQ) * (1 << 16))
        return [(freq_reg >> 16) & 0xFF, (freq_reg >> 8) & 0xFF, freq_reg & 0xFF]

    def _strobe(self, cmd):
        return self.spi.xfer2([cmd])[0]

    def _read_reg(self, reg):
        return self.spi.xfer2([reg | addr.READ_BYTE.value])[0]

    def _read_burst(self, reg, length):
        header = reg | addr.READ_BURST.value
        corpo = [0x00] * length
        resp = self.spi.xfer2([header] + corpo)
        return resp[1:]

    def _read_fifo(self, length):
        header = addr.FIFO.value | addr.READ_BURST.value
        corpo = [0x00] * length
        resp = self.spi.xfer2([header] + corpo)
        return resp[1:]

    def _write_fifo(self, data):
        header = addr.FIFO.value | addr.WRITE_BURST.value
        self.spi.xfer2([header] + data)

    def _write_reg(self, reg, value):
        self.spi.xfer2([reg, value])
