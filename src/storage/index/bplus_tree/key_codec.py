"""
key_codec.py
Encode/decode giá trị key của B+Tree thành bytes có độ dài CỐ ĐỊNH, theo
kiểu "order-preserving binary encoding": nếu value_a < value_b (theo nghĩa
logic của kiểu dữ liệu) thì encode(value_a) < encode(value_b) khi so sánh
bytes thô (memcmp). Nhờ vậy B+Tree chỉ cần so sánh bytes, không cần decode
để biết thứ tự - giúp code node đơn giản và nhanh hơn.

Composite key (nhiều cột) được hỗ trợ bằng cách NỐI các phần encode của
từng cột lại, mỗi cột chiếm đúng MAX_KEY_SIZE byte:

    encoded_key = encode(col_0) + encode(col_1) + ... + encode(col_n)

Vì mỗi phần có độ dài cố định và tự nó order-preserving, việc nối chuỗi
theo đúng thứ tự cột vẫn giữ tính order-preserving cho toàn bộ tuple
(so sánh bytes tương đương so sánh tuple theo thứ tự từ điển).

GIỚI HẠN: VARCHAR bị cắt bớt (truncate) nếu dài hơn MAX_KEY_SIZE byte khi
encode dưới dạng UTF-8. Đây là đánh đổi để giữ kích thước entry trong
B+Tree page cố định, đơn giản hoá việc tính offset. Nếu cần hỗ trợ khoá
VARCHAR dài, cần MAX_KEY_SIZE lớn hơn hoặc thiết kế lại thành variable-length
entry (phức tạp hơn nhiều).
"""

import struct

from storage.record.schema import ColumnType
from storage.constants import MAX_KEY_SIZE
from storage.errors import SerializationError


class KeyCodec:

    @staticmethod
    def encode_value(value, column_type: ColumnType) -> bytes:
        """Encode 1 giá trị đơn thành đúng MAX_KEY_SIZE byte, order-preserving."""
        if column_type == ColumnType.INTEGER:
            # signed 32-bit -> unsigned bằng cách flip sign bit, big-endian để
            # so sánh bytes = so sánh số
            unsigned = (value if value is not None else 0) + (1 << 31)
            packed = struct.pack(">I", unsigned)

        elif column_type == ColumnType.BIGINT:
            unsigned = (value if value is not None else 0) + (1 << 63)
            packed = struct.pack(">Q", unsigned)

        elif column_type == ColumnType.FLOAT:
            v = value if value is not None else 0.0
            (bits,) = struct.unpack(">Q", struct.pack(">d", v))
            if bits & (1 << 63):
                # số âm: đảo hết các bit để đảo ngược thứ tự đúng cách
                bits = ~bits & 0xFFFFFFFFFFFFFFFF
            else:
                # số dương: chỉ cần lật bit dấu để nó > mọi số âm đã đảo
                bits = bits | (1 << 63)
            packed = struct.pack(">Q", bits)

        elif column_type == ColumnType.BOOLEAN:
            packed = struct.pack(">B", 1 if value else 0)

        elif column_type == ColumnType.VARCHAR:
            str_bytes = (value or "").encode("utf-8")[:MAX_KEY_SIZE]
            packed = str_bytes

        else:
            raise SerializationError(f"Kiểu cột không hỗ trợ làm khoá index: {column_type}")

        if len(packed) > MAX_KEY_SIZE:
            raise SerializationError(
                f"Giá trị key sau khi encode ({len(packed)} byte) vượt quá "
                f"MAX_KEY_SIZE ({MAX_KEY_SIZE} byte)."
            )
        # pad zero ở CUỐI - không ảnh hưởng thứ tự vì mọi entry cùng kiểu
        # đều có phần "ý nghĩa" ở đầu, phần đệm zero ở sau
        return packed + b"\x00" * (MAX_KEY_SIZE - len(packed))

    @staticmethod
    def decode_value(data: bytes, column_type: ColumnType):
        """Giải mã đúng MAX_KEY_SIZE byte về lại giá trị Python gốc."""
        if column_type == ColumnType.INTEGER:
            (unsigned,) = struct.unpack(">I", data[:4])
            return unsigned - (1 << 31)

        elif column_type == ColumnType.BIGINT:
            (unsigned,) = struct.unpack(">Q", data[:8])
            return unsigned - (1 << 63)

        elif column_type == ColumnType.FLOAT:
            (bits,) = struct.unpack(">Q", data[:8])
            if bits & (1 << 63):
                bits = bits & ~(1 << 63)
            else:
                bits = ~bits & 0xFFFFFFFFFFFFFFFF
            (value,) = struct.unpack(">d", struct.pack(">Q", bits))
            return value

        elif column_type == ColumnType.BOOLEAN:
            (raw,) = struct.unpack(">B", data[:1])
            return bool(raw)

        elif column_type == ColumnType.VARCHAR:
            return data.rstrip(b"\x00").decode("utf-8")

        else:
            raise SerializationError(f"Kiểu cột không hỗ trợ làm khoá index: {column_type}")

    @staticmethod
    def encode_composite(values: list, column_types: list) -> bytes:
        """Encode composite key (nhiều cột) bằng cách nối các phần lại."""
        if len(values) != len(column_types):
            raise SerializationError(
                f"Số giá trị ({len(values)}) không khớp số kiểu cột ({len(column_types)})."
            )
        return b"".join(
            KeyCodec.encode_value(v, t) for v, t in zip(values, column_types)
        )

    @staticmethod
    def decode_composite(data: bytes, column_types: list) -> tuple:
        """Giải mã composite key về lại tuple giá trị gốc."""
        values = []
        for i, col_type in enumerate(column_types):
            chunk = data[i * MAX_KEY_SIZE:(i + 1) * MAX_KEY_SIZE]
            values.append(KeyCodec.decode_value(chunk, col_type))
        return tuple(values)

    @staticmethod
    def key_size(num_columns: int) -> int:
        return MAX_KEY_SIZE * num_columns