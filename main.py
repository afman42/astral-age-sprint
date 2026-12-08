"""The Ninth Harmonic: original YUV artwork, baseline JPEG and PCM in an MP4.

Everything is synthesized with the Python standard library. The repository is
only imported; the finished movie is written to MAKEFUN_OUTPUT_DIR (or /tmp).
"""

import math
import os
from pathlib import Path
import struct
import tempfile
import zlib


WIDTH, HEIGHT = 360, 640
STRIDE = (WIDTH + 15) // 16 * 16
DURATION, SAMPLE_RATE, QUALITY = 30, 22050, 70

# ISO/IEC 10918-1 default quantization and canonical Huffman tables.
LUMA_Q = (
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99,
)
CHROMA_Q = (
    17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99,
    24, 26, 56, 99, 99, 99, 99, 99, 47, 66, 99, 99, 99, 99, 99, 99,
    99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99,
    99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99,
)
ZIGZAG = (
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
    12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
)
DC_COUNTS = (
    (0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0),
    (0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0),
)
AC_COUNTS = (
    (0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125),
    (0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 119),
)
AC_VALUES = (
    bytes.fromhex(
        "01020300041105122131410613516107227114328191a1082342b1c11552d1f0"
        "2433627282090a161718191a25262728292a3435363738393a434445464748494a"
        "535455565758595a636465666768696a737475767778797a838485868788898a"
        "92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4"
        "c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4"
        "f5f6f7f8f9fa"
    ),
    bytes.fromhex(
        "000102031104052131061241510761711322328108144291a1b1c109233352f0"
        "156272d10a162434e125f11718191a262728292a35363738393a434445464748494a"
        "535455565758595a636465666768696a737475767778797a82838485868788898a"
        "92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4"
        "c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5"
        "f6f7f8f9fa"
    ),
)
DCT = tuple(
    tuple((math.sqrt(0.125) if u == 0 else 0.5)
          * math.cos((2 * x + 1) * u * math.pi / 16) for x in range(8))
    for u in range(8)
)


def huffman(counts, values):
    codes = {}
    code = index = 0
    for length, count in enumerate(counts, 1):
        for _ in range(count):
            codes[values[index]] = (code, length)
            index += 1
            code += 1
        code <<= 1
    assert index == len(values)
    return codes


def marker(number, payload):
    return bytes((255, number)) + struct.pack(">H", len(payload) + 2) + payload


class BitWriter:
    def __init__(self):
        self.output = bytearray()
        self.pending = self.length = 0

    def write(self, value, length):
        self.pending = (self.pending << length) | value
        self.length += length
        while self.length >= 8:
            self.length -= 8
            value = (self.pending >> self.length) & 255
            self.output.append(value)
            if value == 255:
                self.output.append(0)
        self.pending &= (1 << self.length) - 1

    def finish(self):
        if self.length:
            self.write((1 << (8 - self.length)) - 1, 8 - self.length)
        return self.output


def dot8(a, b):
    return (a[0]*b[0] + a[1]*b[1] + a[2]*b[2] + a[3]*b[3]
            + a[4]*b[4] + a[5]*b[5] + a[6]*b[6] + a[7]*b[7])


class JPEGEncoder:
    """Baseline 4:2:0 JPEG; cache quantized DC and packed AC for identical blocks."""

    def __init__(self, quality=QUALITY):
        scale = 200 - quality * 2
        self.quant = [tuple(max(1, min(255, (v * scale + 50) // 100))
                            for v in table) for table in (LUMA_Q, CHROMA_Q)]
        self.dc = [huffman(c, bytes(range(12))) for c in DC_COUNTS]
        self.ac = [huffman(c, v) for c, v in zip(AC_COUNTS, AC_VALUES)]
        self.cache = [{}, {}]
        header = bytearray(b"\xff\xd8")
        header += marker(0xE0, b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0")
        header += marker(0xDB, b"".join(
            bytes((i,)) + bytes(q[j] for j in ZIGZAG) for i, q in enumerate(self.quant)))
        header += marker(0xC0, struct.pack(">BHHB", 8, HEIGHT, WIDTH, 3)
                         + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
        for i in range(2):
            header += marker(0xC4, bytes((i,)) + bytes(DC_COUNTS[i]) + bytes(range(12)))
            header += marker(0xC4, bytes((0x10 + i,)) + bytes(AC_COUNTS[i]) + AC_VALUES[i])
        header += marker(0xDA, b"\x03\x01\x00\x02\x11\x03\x11\x00\x3f\x00")
        self.header = bytes(header)

    def block(self, pixels, component):
        cached = self.cache[component].get(pixels)
        if cached is not None:
            return cached
        quant = self.quant[component]
        if pixels.count(pixels[0]) == 64:
            result = (round(8 * (pixels[0] - 128) / quant[0]), *self.ac[component][0])
            self.cache[component][pixels] = result
            return result
        rows = []
        for y in range(0, 64, 8):
            row = tuple(v - 128 for v in pixels[y:y+8])
            if row.count(row[0]) == 8:
                rows.append((row[0] * math.sqrt(8), 0, 0, 0, 0, 0, 0, 0))
            else:
                rows.append(tuple(dot8(row, basis) for basis in DCT))
        coefficients = [0] * 64
        for u in range(8):
            column = tuple(row[u] for row in rows)
            if any(column):
                for v, basis in enumerate(DCT):
                    index = v * 8 + u
                    coefficients[index] = round(dot8(column, basis) / quant[index])
        packed = bit_count = zero_run = 0
        table = self.ac[component]
        for index in ZIGZAG[1:]:
            value = coefficients[index]
            if not value:
                zero_run += 1
                continue
            while zero_run >= 16:
                code, length = table[0xF0]
                packed = (packed << length) | code
                bit_count += length
                zero_run -= 16
            category = abs(value).bit_length()
            code, length = table[zero_run * 16 + category]
            amplitude = value if value >= 0 else value + (1 << category) - 1
            packed = (packed << (length + category)) | (code << category) | amplitude
            bit_count += length + category
            zero_run = 0
        if zero_run:
            code, length = table[0]
            packed = (packed << length) | code
            bit_count += length
        result = (coefficients[0], packed, bit_count)
        self.cache[component][pixels] = result
        return result

    def encode(self, planes):
        bits = BitWriter()
        previous = [0, 0, 0]
        for top in range(0, HEIGHT, 16):
            for left in range(0, STRIDE, 16):
                for channel, dy, dx in ((0, 0, 0), (0, 0, 8), (0, 8, 0),
                                        (0, 8, 8), (1, 0, 0), (2, 0, 0)):
                    stride = STRIDE if channel == 0 else STRIDE // 2
                    x = left + dx if channel == 0 else left // 2
                    y = top + dy if channel == 0 else top // 2
                    plane = planes[channel]
                    start = y * stride + x
                    pixels = b"".join(plane[start + row * stride:start + row * stride + 8]
                                      for row in range(8))
                    table_id = int(channel != 0)
                    dc, ac, ac_length = self.block(pixels, table_id)
                    difference = dc - previous[channel]
                    previous[channel] = dc
                    category = abs(difference).bit_length()
                    code, length = self.dc[table_id][category]
                    bits.write(code, length)
                    if category:
                        amplitude = (difference if difference >= 0
                                     else difference + (1 << category) - 1)
                        bits.write(amplitude, category)
                    bits.write(ac, ac_length)
        return self.header + bits.finish() + b"\xff\xd9"


# Hand-drawn 5x7 alphabet. No fonts, images, samples or other runtime assets.
FONT_ROWS = {
    "A": "0E11111F111111", "B": "1E11111E11111E", "C": "0F10101010100F",
    "D": "1E11111111111E", "E": "1F10101E10101F", "F": "1F10101E101010",
    "G": "0F10101711110F", "H": "1111111F111111", "I": "0E04040404040E",
    "J": "0702020212120C", "K": "11121418141211", "L": "1010101010101F",
    "M": "111B1515111111", "N": "11191915131311", "O": "0E11111111110E",
    "P": "1E11111E101010", "Q": "0E11111115120D", "R": "1E11111E141211",
    "S": "0F10100E01011E", "T": "1F040404040404", "U": "1111111111110E",
    "V": "11111111110A04", "W": "11111115151B11", "X": "11110A040A1111",
    "Y": "11110A04040404", "Z": "1F01020408101F", "0": "0E11131519110E",
    "1": "040C040404040E", "2": "0E11010204081F", "3": "1E01010E01011E",
    "/": "01010204081010", "-": "0000001F000000", ".": "00000000000C0C",
}
FONT = {letter: bytes.fromhex(rows) for letter, rows in FONT_ROWS.items()}
GOLD = (220, 86, 151)
CYAN = (205, 151, 99)
WHITE = (223, 132, 126)


class Sprite:
    """Precompute opaque runs in each YUV plane for fast slice-based blitting."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.planes = [bytearray(width * height), bytearray(width * height // 4),
                       bytearray(width * height // 4)]
        self.masks = [bytearray(width * height), bytearray(width * height // 4)]
        self.runs = None

    def pixel(self, x, y, color):
        if not (0 <= x < self.width and 0 <= y < self.height):
            return
        index = y * self.width + x
        small = (y // 2) * (self.width // 2) + x // 2
        self.planes[0][index] = color[0]
        self.planes[1][small], self.planes[2][small] = color[1:]
        self.masks[0][index] = self.masks[1][small] = 1

    def rectangle(self, x, y, width, height, color):
        for row in range(y, y + height):
            for column in range(x, x + width):
                self.pixel(column, row, color)

    def freeze(self):
        self.runs = []
        for channel, plane in enumerate(self.planes):
            divisor = 1 if channel == 0 else 2
            width, height = self.width // divisor, self.height // divisor
            mask = self.masks[int(channel != 0)]
            runs = []
            for y in range(height):
                x = 0
                while x < width:
                    if not mask[y * width + x]:
                        x += 1
                        continue
                    start = x
                    while x < width and mask[y * width + x]:
                        x += 1
                    runs.append((y, start, bytes(plane[y * width + start:y * width + x])))
            self.runs.append(runs)
        self.planes = self.masks = None
        return self

    def blit(self, planes, x, y):
        for channel, runs in enumerate(self.runs):
            divisor = 1 if channel == 0 else 2
            stride = STRIDE // divisor
            origin = (y // divisor) * stride + x // divisor
            for row, column, data in runs:
                start = origin + row * stride + column
                planes[channel][start:start + len(data)] = data


def text_sprite(text, scale=1, color=WHITE):
    width = (len(text) * 6 * scale + 1) // 2 * 2
    sprite = Sprite(width, (7 * scale + 1) // 2 * 2)
    for index, letter in enumerate(text):
        for y, row in enumerate(FONT.get(letter, b"\0" * 7)):
            for x in range(5):
                if row & (16 >> x):
                    sprite.rectangle(index * 6 * scale + x * scale, y * scale,
                                     scale, scale, color)
    return sprite.freeze()


def make_seal(pulse):
    sprite = Sprite(192, 192)
    for y in range(192):
        for x in range(192):
            dx, dy = x - 96, y - 96
            radius = math.hypot(dx, dy)
            distance = min(abs(radius - 72), abs(radius - 62),
                           abs(abs(dx) + abs(dy) - 48) / 1.4)
            if (abs(dx) < 1.5 and 80 < abs(dy) < 91
                    or abs(dy) < 1.5 and 80 < abs(dx) < 91):
                distance = 0
            if distance < 6:
                strength = math.exp(-distance * 0.9) * pulse
                sprite.pixel(x, y, (int(40 + 200 * strength),
                                    int(146 - 58 * strength), int(149 + 6 * strength)))
    return sprite.freeze()


def make_traveller():
    sprite = Sprite(128, 208)
    for y in range(208):
        for x in range(128):
            hood = ((x - 56) / 25) ** 2 + ((y - 34) / 33) ** 2
            face = ((x - 56) / 16) ** 2 + ((y - 42) / 21) ** 2
            edge = 22 + (y - 53) * 0.18
            robe = 53 <= y < 196 and abs(x - 56) < edge
            if hood < 1 or robe:
                color = (8, 135, 132)
                if hood > 0.86 and hood < 1 or robe and abs(x - 56) > edge - 2:
                    color = (105, 149, 104)
                if robe and 51 < x < 54:
                    color = (29, 143, 134)
                if face < 1:
                    color = (3, 133, 130)
                if 39 <= y <= 40 and 48 < x < 64:
                    color = GOLD
                if 77 < y < 91 and (abs(x - 56) < 1.4 or y < 82 and abs(abs(x - 56) - 5) < 1.5):
                    color = CYAN
                sprite.pixel(x, y, color)
            if 105 <= x <= 107 and 45 <= y <= 200:
                sprite.pixel(x, y, (145, 143, 119))
            if (x - 106) ** 2 + (y - 39) ** 2 < 25:
                sprite.pixel(x, y, GOLD)
    return sprite.freeze()


def make_chrome():
    sprite = Sprite(144, 192)
    for y in range(192):
        for x in range(144):
            dx, dy = x - 72, y - 96
            norm = abs(dx) / 54 + abs(dy) / 82
            if norm < 1:
                sheen = int(20 * math.sin((x + y * 0.3) / 11))
                light = 70 + 74 * (dx < 0) + 45 * (dy > 0) + sheen
                if norm > 0.965 or abs(dx) < 1.3 or abs(dy) < 1.3:
                    light = 242
                sprite.pixel(x, y, (light, 149 if dy < 0 else 132, 116))
    return sprite.freeze()


def make_background():
    """A wide sky is built once; 8-pixel drift preserves JPEG block reuse."""
    width, height = 400, 672
    planes = []
    for channel in range(3):
        divisor = 1 if channel == 0 else 2
        stride = width // divisor
        plane = bytearray(stride * (height // divisor))
        for row in range(height // divisor):
            y = row * divisor
            # Start with a row-constant gradient, then add wide cloud ribbons.
            base = (int(13 + y / 100), 151, 149)[channel]
            line = bytearray(bytes((base,)) * stride)
            for column in range(0, stride, 8 // divisor):
                x = column * divisor
                ribbon = math.exp(-((x - 185 - 85 * math.sin(y / 170)) / 120) ** 2)
                cloud = ribbon * (0.5 + 0.5 * math.sin(y / 57 + x / 92))
                if channel == 0:
                    value = int(base + 24 * cloud + 8 * ribbon)
                elif channel == 1:
                    value = int(153 + 24 * cloud - 23 * ribbon * math.sin(y / 200))
                else:
                    value = int(149 + 24 * cloud - 25 * ribbon * math.cos(y / 230))
                line[column:column + 8 // divisor] = bytes((value,)) * (8 // divisor)
            plane[row * stride:(row + 1) * stride] = line
        planes.append(plane)
    seed = 731
    for index in range(180):
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        x = 8 + seed % 380
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        y = 8 + seed % 650
        planes[0][y * width + x] = 160 + index % 80
        if index % 17 == 0:
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                planes[0][(y + dy) * width + x + dx] = 105
    return planes


class Scene:
    def __init__(self):
        self.background = make_background()
        self.seals = [make_seal(pulse) for pulse in (0.72, 0.88, 1.0)]
        self.traveller, self.chrome = make_traveller(), make_chrome()
        self.captions = {}
        self.timeline = [
            (0, 2.8, "THE STARS HAVE GONE SILENT", 108, 1),
            (2.8, 5.4, "SHE CARRIES THEIR LAST NOTE", 108, 1),
            (5.4, 9.2, "THE NINTH", 102, 4),
            (5.4, 9.2, "H A R M O N I C", 142, 2),
            (5.4, 9.2, "01 / THE LISTENING GATE", 556, 1),
            (9.2, 13.8, "A WORLD HELD IN A SINGLE CHORD", 518, 1),
            (13.8, 17.8, "ONE NOTE CAN OPEN IT", 518, 2),
            (17.8, 22.7, "ONE NAME MUST BE LEFT BEHIND", 518, 1),
            (22.7, 26.4, "I REMEMBER", 108, 3),
            (26.4, 30, "HER NAME WAS VEY", 108, 2),
            (26.4, 30, "THE NINTH HARMONIC / TO BE CONTINUED", 566, 1),
        ]
        for _, _, text, _, scale in self.timeline:
            self.captions[text] = text_sprite(text, scale, GOLD if scale > 1 else WHITE)
        self.brand = text_sprite("A S T R A L   A G E", 2, CYAN)
        self.mote = Sprite(8, 8)
        for y in range(8):
            for x in range(8):
                if (x - 3.5) ** 2 + (y - 3.5) ** 2 < 10:
                    self.mote.pixel(x, y, GOLD)
        self.mote.freeze()

    def frame(self, second, duration):
        planes = []
        drift_x = (int(second) // 6 % 3) * 8
        drift_y = (int(second) // 10 % 2) * 8
        for channel, source in enumerate(self.background):
            divisor = 1 if channel == 0 else 2
            source_stride, stride = 400 // divisor, STRIDE // divisor
            result = bytearray(stride * (HEIGHT // divisor))
            for row in range(HEIGHT // divisor):
                start = (row + drift_y // divisor) * source_stride + drift_x // divisor
                result[row * stride:(row + 1) * stride] = source[start:start + stride]
            planes.append(result)
        self.seals[int(second) % 3].blit(planes, 80, 144 + (int(second) // 5 % 2) * 8)
        if second < 5.4 or second >= 22.7:
            self.traveller.blit(planes, 120, 376)
        else:
            self.chrome.blit(planes, 112, 288 + (int(second) // 3 % 2) * 8)
        angle = second * math.pi / 15
        self.mote.blit(planes, int((176 + 89 * math.cos(angle)) / 2) * 2,
                       int((236 + 89 * math.sin(angle)) / 2) * 2)
        self.brand.blit(planes, ((WIDTH - self.brand.width) // 4) * 2, 48)
        for start, end, text, y, _ in self.timeline:
            if start <= second < end:
                sprite = self.captions[text]
                sprite.blit(planes, ((WIDTH - sprite.width) // 4) * 2, y)
        for y in (32, 596):
            planes[0][y * STRIDE + 28:y * STRIDE + 332] = bytes((112,)) * 304
        # Fade the seal and sky gently, but retain the traveller in the final frame.
        fade = max(0.48, min(1.0, (duration - second) / 3))
        if fade < 1:
            for channel in range(3):
                center = 0 if channel == 0 else 128
                table = bytes(max(0, min(255, round(center + (i - center) * fade)))
                              for i in range(256))
                planes[channel] = planes[channel].translate(table)
        return planes


def synthesize_audio(duration):
    """Warm detuned chords, a low fundamental and a sparse bell arpeggio."""
    count = round(duration * SAMPLE_RATE)
    size = 8192
    sine = tuple(math.sin(2 * math.pi * i / size) for i in range(size))
    chords = ((110, 164.8138, 246.9417, 261.6256),
              (130.8128, 195.9977, 246.9417, 293.6648),
              (87.3071, 174.6141, 220, 261.6256))
    voice_steps = [[int(f * detune * size / SAMPLE_RATE * 65536)
                    for f in chord for detune in (1.0, 1.0021)] for chord in chords]
    phases = [[0] * 8 for _ in chords]
    bass_step = int(55 * size / SAMPLE_RATE * 65536)
    bass_phase = 0
    notes = (440, 659.255, 783.991, 987.767)
    arp_steps = [int(f * size / SAMPLE_RATE * 65536) for f in notes]
    arp_phase = 0
    half_second = SAMPLE_RATE // 2
    envelope = tuple(math.exp(-8 * i / SAMPLE_RATE) * min(1, i / 160)
                     for i in range(half_second))
    output = bytearray(count * 2)
    pack = struct.pack_into
    for i in range(count):
        t = i / SAMPLE_RATE
        first = min(1.0, max(0.0, (t - 4.7) / 2))
        last = min(1.0, max(0.0, (t - 20.7) / 2))
        weights = (1 - first, first - last, last)
        pad = 0.0
        for chord_index, weight in enumerate(weights):
            if weight == 0:
                continue
            chord_phases = phases[chord_index]
            steps = voice_steps[chord_index]
            total = 0.0
            for voice in range(8):
                chord_phases[voice] += steps[voice]
                total += sine[(chord_phases[voice] >> 16) & (size - 1)] * (1 if voice % 2 == 0 else 0.65)
            pad += total * weight * 0.045
        bass_phase += bass_step
        position = i % half_second
        arp_phase += arp_steps[(i // half_second) % 4]
        signal = (pad + 0.09 * sine[(bass_phase >> 16) & (size - 1)]
                  + 0.065 * sine[(arp_phase >> 16) & (size - 1)] * envelope[position])
        fade = min(1.0, t / 1.2, max(0.0, (duration - t) / 3))
        pack("<h", output, i * 2, max(-32768, min(32767, round(signal * fade * 26000))))
    return output


# Exact sample-description entries from the reference's MJPEG/PCM tracks.
# They describe codecs only: no reference pixels, audio or movie are embedded.
VIDEO_ENTRY = bytes.fromhex(
    "000000b06d703476000000000000000100000000000000000000000000000000"
    "016802800048000000480000000000000001134c61766336322e32382e31303220"
    "6d6a7065670000000000000000000000000018ffff0000002c6573647300000000"
    "038080801b000100048080800d6c1100000000030d4000009b32068080800102"
    "0000000a6669656c0100000000107061737000000001000000010000001462747274"
    "0000000000030d4000009b32"
)
AUDIO_ENTRY = bytes.fromhex(
    "000000466970636d000000000000000100000000000000000001001000000000"
    "562200000000000e70636d430000000001100000001462747274000000000005622000056220"
)
MATRIX = struct.pack(">9I", 65536, 0, 0, 0, 65536, 0, 0, 0, 0x40000000)


def box(kind, payload=b""):
    return struct.pack(">I4s", 8 + len(payload), kind.encode("ascii")) + payload


def fullbox(kind, payload=b"", flags=0):
    return box(kind, struct.pack(">I", flags) + payload)


def uints(*values):
    return struct.pack(">" + "I" * len(values), *values)


def runs(values):
    result = []
    for value in values:
        if result and result[-1][1] == value:
            result[-1] = (result[-1][0] + 1, value)
        else:
            result.append((1, value))
    return result


def make_track(track_id, duration_ms, sizes, offsets, deltas, samples_per_chunk):
    video = track_id == 1
    count = len(sizes) if video else sum(samples_per_chunk)
    media_scale = 1000 if video else SAMPLE_RATE
    media_duration = sum(deltas) if video else count
    tkhd = fullbox("tkhd", uints(0, 0, track_id, 0, duration_ms) + bytes(8)
                   + struct.pack(">hhhh", 0, 0 if video else 1, 0 if video else 256, 0)
                   + MATRIX + uints(WIDTH << 16 if video else 0, HEIGHT << 16 if video else 0), 3)
    edts = box("edts", fullbox("elst", uints(1, duration_ms, 0) + struct.pack(">hh", 1, 0)))
    mdhd = fullbox("mdhd", uints(0, 0, media_scale, media_duration) + struct.pack(">HH", 0x55C4, 0))
    handler = b"vide" if video else b"soun"
    name = b"VideoHandler\0" if video else b"SoundHandler\0"
    hdlr = fullbox("hdlr", uints(0) + handler + bytes(12) + name)
    header = fullbox("vmhd", bytes(8), 1) if video else fullbox("smhd", bytes(4))
    dinf = box("dinf", fullbox("dref", uints(1) + fullbox("url ", flags=1)))
    stsd = fullbox("stsd", uints(1) + (VIDEO_ENTRY if video else AUDIO_ENTRY))
    timing = runs(deltas) if video else [(count, 1)]
    stts = fullbox("stts", uints(len(timing)) + b"".join(uints(*entry) for entry in timing))
    chunks = []
    for index, samples in enumerate(samples_per_chunk, 1):
        if not chunks or chunks[-1][1] != samples:
            chunks.append((index, samples, 1))
    stsc = fullbox("stsc", uints(len(chunks)) + b"".join(uints(*entry) for entry in chunks))
    if video:
        stsz = fullbox("stsz", uints(0, count) + uints(*sizes))
    else:
        stsz = fullbox("stsz", uints(2, count))
    stco = fullbox("stco", uints(len(offsets)) + uints(*offsets))
    stbl = box("stbl", stsd + stts + stsc + stsz + stco)
    return box("trak", tkhd + edts + box("mdia", mdhd + hdlr + box("minf", header + dinf + stbl)))


def write_movie(path, duration):
    duration_ms = round(duration * 1000)
    scene, encoder = Scene(), JPEGEncoder()
    audio = synthesize_audio(duration)
    video_sizes, video_offsets, audio_offsets, deltas, audio_chunks = [], [], [], [], []
    with path.open("wb") as output:
        output.write(box("ftyp", b"isom" + uints(512) + b"isomiso2mp41"))
        output.write(box("free"))
        mdat_start = output.tell()
        output.write(box("mdat"))
        for second in range(math.ceil(duration)):
            delta = min(1000, duration_ms - second * 1000)
            image = encoder.encode(scene.frame(second, duration))
            video_offsets.append(output.tell())
            video_sizes.append(len(image))
            deltas.append(delta)
            output.write(image)
            start = round(second * SAMPLE_RATE)
            stop = min(len(audio) // 2, round((second + delta / 1000) * SAMPLE_RATE))
            audio_offsets.append(output.tell())
            audio_chunks.append(stop - start)
            output.write(audio[start * 2:stop * 2])
        mdat_end = output.tell()
        output.seek(mdat_start)
        output.write(struct.pack(">I4s", mdat_end - mdat_start, b"mdat"))
        output.seek(mdat_end)
        mvhd = fullbox("mvhd", uints(0, 0, 1000, duration_ms, 65536)
                       + struct.pack(">H", 256) + bytes(10) + MATRIX + bytes(24) + uints(3))
        video = make_track(1, duration_ms, video_sizes, video_offsets, deltas, [1] * len(deltas))
        sound = make_track(2, duration_ms, [], audio_offsets, [], audio_chunks)
        output.write(box("moov", mvhd + video + sound))
    return scene


def write_poster(path, planes):
    """Encode one full-range BT.601 YUV420 still as an RGB PNG, filter zero."""
    luminance, blue_chroma, red_chroma = planes
    scanlines = bytearray(HEIGHT * (1 + WIDTH * 3))
    offset = 0
    for y in range(HEIGHT):
        offset += 1  # The already-zero byte selects PNG's None row filter.
        luma_start = y * STRIDE
        chroma_start = (y // 2) * (STRIDE // 2)
        for x in range(WIDTH):
            value = luminance[luma_start + x]
            u = blue_chroma[chroma_start + x // 2] - 128
            v = red_chroma[chroma_start + x // 2] - 128
            # JPEG planes are full-range YCbCr, so Y has no 16-level offset.
            red = value + ((91881 * v + 32768) >> 16)
            green = value - ((22554 * u + 46802 * v + 32768) >> 16)
            blue = value + ((116130 * u + 32768) >> 16)
            scanlines[offset] = max(0, min(255, red))
            scanlines[offset + 1] = max(0, min(255, green))
            scanlines[offset + 2] = max(0, min(255, blue))
            offset += 3

    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(scanlines, 9)) + chunk(b"IEND", b""))


def output_path():
    destination = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if destination:
        try:
            folder = Path(destination).resolve()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "astral-age-sprint.mp4"
            # Check the actual file, not os.access (which can be misleading).
            with path.open("wb"):
                pass
            return path
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix="astral-output-")) / "astral-age-sprint.mp4"


def main():
    preview = os.environ.get("ASTRAL_PREVIEW_SECONDS")
    duration = min(DURATION, max(0.1, float(preview))) if preview else DURATION
    path = output_path()
    scene = write_movie(path, duration)
    poster = path.with_name("entry.png")
    # The two-second opening frame has the brightest seal pulse, the traveller,
    # and the opening hook. Use the full timeline even during short previews.
    write_poster(poster, scene.frame(2, DURATION))
    print(path.resolve())
    print(poster.resolve())


if __name__ == "__main__":
    main()
