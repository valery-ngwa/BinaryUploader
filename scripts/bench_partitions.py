"""ESP partition tables, OTA data, and the application description inside firmware images.

Pure functions only: nothing here opens a serial port.
"""

from __future__ import annotations

import binascii
import re
import struct
from dataclasses import dataclass
from pathlib import Path

PARTITION_TABLE_OFFSET = 0x8000
PARTITION_TABLE_SIZE = 0xC00
APP_DESC_OFFSET = 0x20  # 24-byte image header + 8-byte first segment header
APP_DESC_MAGIC = 0xABCD5432
APP_DESC_READ = 0x100
OTA_ENTRY_SIZE = 32
OTA_SECTOR = 0x1000

TYPE_NAMES = {0x00: "app", 0x01: "data", 0x02: "bootloader", 0x03: "partition_table"}
APP_SUBTYPES = {0x00: "factory", 0x20: "test", **{0x10 + n: f"ota_{n}" for n in range(16)}}
DATA_SUBTYPES = {
    0x00: "ota",
    0x01: "phy",
    0x02: "nvs",
    0x03: "coredump",
    0x04: "nvs_keys",
    0x05: "efuse",
    0x06: "undefined",
    0x80: "esphttpd",
    0x81: "fat",
    0x82: "spiffs",
    0x83: "littlefs",
}
OTA_INVALID_STATES = {3, 4}  # ESP_OTA_IMG_INVALID, ESP_OTA_IMG_ABORTED


@dataclass(frozen=True)
class Partition:
    label: str
    type: int
    subtype: int
    offset: int
    size: int
    flags: int = 0

    @property
    def type_name(self):
        return TYPE_NAMES.get(self.type, hex(self.type))

    @property
    def subtype_name(self):
        if self.type == 0x00:
            return APP_SUBTYPES.get(self.subtype, hex(self.subtype))
        if self.type == 0x01:
            return DATA_SUBTYPES.get(self.subtype, hex(self.subtype))
        return hex(self.subtype)

    @property
    def flag_names(self):
        names = []
        if self.flags & 1:
            names.append("encrypted")
        if self.flags & 2:
            names.append("readonly")
        return ", ".join(names)

    @property
    def is_app(self):
        return self.type == 0x00

    @property
    def end(self):
        return self.offset + self.size


def parse_partition_table(data):
    """Partitions from a partition table binary (partitions.bin, or flash read at 0x8000)."""
    data = bytes(data)
    partitions = []
    for start in range(0, len(data) - OTA_ENTRY_SIZE + 1, 32):
        entry = data[start:start + 32]
        magic = entry[:2]
        if magic == b"\xff\xff":
            break
        if magic == b"\xeb\xeb":  # MD5 checksum entry
            continue
        if magic != b"\xaa\x50":
            if not partitions:
                raise ValueError(
                    "No partition table was found. The data does not start with an ESP partition entry."
                )
            break
        type_, subtype, offset, size = struct.unpack_from("<BBII", entry, 2)
        label = entry[12:28].split(b"\x00", 1)[0].decode("ascii", "replace")
        flags = struct.unpack_from("<I", entry, 28)[0]
        partitions.append(Partition(label, type_, subtype, offset, size, flags))
    if not partitions:
        raise ValueError("The partition table is empty or erased.")
    return partitions


def find_partition(partitions, type_=None, subtype=None, label=None):
    for partition in partitions:
        if type_ is not None and partition.type != type_:
            continue
        if subtype is not None and partition.subtype != subtype:
            continue
        if label is not None and partition.label != label:
            continue
        return partition
    return None


def nvs_partition(partitions):
    """The default NVS partition: labelled nvs, otherwise the first data/nvs partition."""
    return find_partition(partitions, 0x01, 0x02, "nvs") or find_partition(partitions, 0x01, 0x02)


def ota_seq_valid(seq, crc, state):
    if seq in (0, 0xFFFFFFFF):
        return False
    if state in OTA_INVALID_STATES:
        return False
    return crc == (binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF)


def parse_otadata(data):
    """Highest valid OTA sequence number in the otadata partition, or None when it is blank."""
    best = None
    for sector in (0, OTA_SECTOR):
        entry = bytes(data[sector:sector + OTA_ENTRY_SIZE])
        if len(entry) < OTA_ENTRY_SIZE:
            continue
        seq = struct.unpack_from("<I", entry, 0)[0]
        state, crc = struct.unpack_from("<II", entry, 24)
        if ota_seq_valid(seq, crc, state) and (best is None or seq > best):
            best = seq
    return best


def running_app_partition(partitions, ota_seq=None):
    """The app partition the bootloader starts, given the otadata sequence number."""
    otas = sorted((p for p in partitions if p.is_app and 0x10 <= p.subtype <= 0x1F), key=lambda p: p.subtype)
    if ota_seq is not None and otas:
        return otas[(ota_seq - 1) % len(otas)]
    factory = find_partition(partitions, 0x00, 0x00)
    if factory is not None:
        return factory
    return otas[0] if otas else None


def _text(raw):
    return raw.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()


def parse_app_description(image):
    """Version, project name and build date from the start of an application image. None if absent."""
    image = bytes(image)
    if len(image) < APP_DESC_OFFSET + 0xB0 or image[0] != 0xE9:
        return None
    magic = struct.unpack_from("<I", image, APP_DESC_OFFSET)[0]
    if magic != APP_DESC_MAGIC:
        return None
    base = APP_DESC_OFFSET + 16
    sha = image[base + 128:base + 160]
    project = _text(image[base + 32:base + 64])
    version = _text(image[base:base + 32])
    return {
        "version": version,
        "project": project,
        "time": _text(image[base + 64:base + 80]),
        "date": _text(image[base + 80:base + 96]),
        "idf": _text(image[base + 96:base + 128]),
        # Unique per build. Arduino builds fill this even though their version field is generic.
        "sha256": sha.hex() if any(byte not in (0, 255) for byte in sha) else None,
        # Arduino-ESP32 images carry the Arduino core's description, not the project's own version.
        "generic": project == "arduino-lib-builder" or version.startswith("esp-idf:"),
    }


def describe_app(desc):
    if not desc:
        return "unknown firmware"
    if desc.get("generic"):
        sha = desc.get("sha256")
        return f"Arduino build, no version recorded (id {sha[:12]})" if sha else "Arduino build, no version recorded"
    parts = [desc.get("project") or "firmware", desc.get("version") or "no version"]
    built = " ".join(value for value in (desc.get("date"), desc.get("time")) if value)
    text = " ".join(parts)
    return f"{text} (built {built})" if built else text


def app_description_from_parts(parts):
    """Application description from flash files: (address, path) pairs or a merged image at 0x0."""
    for address, path in sorted(parts, key=lambda item: item[0]):
        path = Path(path)
        try:
            with path.open("rb") as handle:
                head = handle.read(APP_DESC_READ)
                desc = parse_app_description(head)
                if desc:
                    return desc
                if address == 0:
                    # Merged image: find the app through its own partition table.
                    handle.seek(PARTITION_TABLE_OFFSET)
                    table = handle.read(PARTITION_TABLE_SIZE)
                    try:
                        partitions = parse_partition_table(table)
                    except ValueError:
                        partitions = []
                    app = running_app_partition(partitions)
                    if app is not None:
                        handle.seek(app.offset)
                        desc = parse_app_description(handle.read(APP_DESC_READ))
                        if desc:
                            return desc
        except OSError:
            continue
    return None


_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)")


def app_version(desc):
    """The project's own version, or None for builds that do not record one."""
    if not desc or desc.get("generic"):
        return None
    return desc.get("version") or None


def version_key(text):
    match = _VERSION.search(text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def compare_versions(left, right):
    """-1, 0 or 1 like cmp(); None when either version has no number to compare."""
    a, b = version_key(left), version_key(right)
    if a is None or b is None:
        return None
    width = max(len(a), len(b))
    a += (0,) * (width - len(a))
    b += (0,) * (width - len(b))
    return (a > b) - (a < b)


def build_partition_entry(label, type_, subtype, offset, size, flags=0):
    """One 32-byte partition entry. Used by tests and by tools that need a synthetic table."""
    name = label.encode("ascii")[:16].ljust(16, b"\x00")
    return b"\xaa\x50" + struct.pack("<BBII", type_, subtype, offset, size) + name + struct.pack("<I", flags)


def build_ota_entry(seq, state=2):
    crc = binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF
    return struct.pack("<I", seq) + b"\xff" * 20 + struct.pack("<II", state, crc)


def build_app_image(version, project="app", date="Nov 18 2026", time="12:00:00"):
    """Minimal image header and app description, for tests."""
    header = bytearray(b"\xff" * APP_DESC_READ)
    header[0] = 0xE9
    struct.pack_into("<I", header, APP_DESC_OFFSET, APP_DESC_MAGIC)
    base = APP_DESC_OFFSET + 16
    for offset, value, width in (
        (0, version, 32),
        (32, project, 32),
        (64, time, 16),
        (80, date, 16),
        (96, "v5.1", 32),
    ):
        raw = value.encode()[:width].ljust(width, b"\x00")
        header[base + offset:base + offset + width] = raw
    return bytes(header)
