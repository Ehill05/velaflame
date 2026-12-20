"""Just enough protobuf to speak ESP protocomm and esp_local_ctrl.

The messages are tiny and fixed, so a hand-rolled encoder keeps the
integration free of a protobuf dependency. Only varint (0) and
length-delimited (2) wire types are used by these protos.
"""

from __future__ import annotations


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def field_varint(num: int, value: int) -> bytes:
    """Encode a varint field. Proto3 skips zero values; so do we."""
    if not value:
        return b""
    return _varint(num << 3) + _varint(value)


def field_bytes(num: int, value: bytes, *, always: bool = False) -> bytes:
    """Encode a length-delimited field (bytes, string or sub-message)."""
    if not value and not always:
        return b""
    return _varint((num << 3) | 2) + _varint(len(value)) + value


def decode(data: bytes) -> dict[int, list]:
    """Decode one message level into {field number: [values]}.

    Varints come back as int, length-delimited fields as bytes (decode
    sub-messages by calling decode again).
    """
    fields: dict[int, list] = {}
    i, n = 0, len(data)

    def read_varint() -> int:
        nonlocal i
        shift = result = 0
        while True:
            if i >= n:
                raise ValueError("truncated varint")
            b = data[i]
            i += 1
            result |= (b & 0x7F) << shift
            if not b & 0x80:
                return result
            shift += 7

    while i < n:
        key = read_varint()
        num, wire = key >> 3, key & 7
        if wire == 0:
            val = read_varint()
        elif wire == 2:
            length = read_varint()
            if i + length > n:
                raise ValueError("truncated field")
            val = data[i : i + length]
            i += length
        elif wire == 5:
            val = int.from_bytes(data[i : i + 4], "little")
            i += 4
        elif wire == 1:
            val = int.from_bytes(data[i : i + 8], "little")
            i += 8
        else:
            raise ValueError(f"unsupported wire type {wire}")
        fields.setdefault(num, []).append(val)
    return fields


def first(fields: dict[int, list], num: int, default=None):
    vals = fields.get(num)
    return vals[0] if vals else default
