"""رمز QR بصيغة TLV (Tag-Length-Value) حسب متطلبات الهيئة.

الوسوم:
1 اسم البائع، 2 الرقم الضريبي، 3 تاريخ ووقت الفاتورة، 4 الإجمالي شامل الضريبة،
5 مبلغ الضريبة، 6 تجزئة الفاتورة، 7 التوقيع الرقمي، 8 المفتاح العام،
9 توقيع الشهادة (للفواتير المبسطة).
"""
import base64
import io


def build_tlv(values) -> str:
    out = bytearray()
    for tag, value in enumerate(values, start=1):
        if value is None:
            continue
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        if len(data) > 255:
            # طول متعدد البايتات (نادر، للمفاتيح الطويلة)
            out += bytes([tag, 0x81 if len(data) < 256 else 0x82])
            out += len(data).to_bytes(1 if len(data) < 256 else 2, "big")
        else:
            out += bytes([tag, len(data)])
        out += data
    return base64.b64encode(bytes(out)).decode()


def parse_tlv(b64: str) -> dict[int, bytes]:
    data = base64.b64decode(b64)
    i, result = 0, {}
    while i < len(data):
        tag, length = data[i], data[i + 1]
        i += 2
        result[tag] = data[i:i + length]
        i += length
    return result


def qr_png(b64_text: str) -> bytes:
    import qrcode
    img = qrcode.make(b64_text, box_size=6, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
