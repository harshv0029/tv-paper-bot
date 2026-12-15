"""B-2005: compact encoding for large Upstash string values.

Large JSON payloads (the viable stack, fo option candle chunks) are stored as "z1:" + base64(zlib(utf-8 text)).
unpack() accepts both that form and the plain text written before B-2005, so old keys keep reading and are
re-written compressed only when their content next changes. Values under MIN_PACK_CHARS stay plain.
"""
import base64
import zlib

TAG = "z1:"
MIN_PACK_CHARS = 1024


def pack(text: str) -> str:
    if text is None or len(text) < MIN_PACK_CHARS:
        return text
    return TAG + base64.b64encode(zlib.compress(text.encode("utf-8"), 6)).decode("ascii")


def unpack(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    if isinstance(value, str) and value.startswith(TAG):
        return zlib.decompress(base64.b64decode(value[len(TAG):])).decode("utf-8")
    return value
