"""
serializer.py
Chuyển đổi giữa Tuple (dạng logic - list Python values) và bytes (dạng vật lý -
để lưu vào slotted page).

Layout của 1 record đã serialize:

    [ Null Bitmap ][ Fixed-length area ][ Variable-length area ]

- Null Bitmap: 1 bit / cột, đánh dấu cột đó có NULL hay không. Số byte =
  ceil(num_columns / 8).
- Fixed-length area: mỗi cột fixed-length (INTEGER, BIGINT, FLOAT, BOOLEAN)
  chiếm đúng column_type.fixed_size byte theo thứ tự khai báo trong schema.
  Cột VARCHAR chiếm 8 byte placeholder: (offset uint32, length uint32) trỏ
  tới vị trí thật trong vùng variable-length.
  Nếu 1 cột là NULL, vùng fixed-length tương ứng vẫn chiếm chỗ nhưng giá trị
  không có ý nghĩa (thường ghi 0), consumer phải kiểm tra null bitmap trước.
- Variable-length area: nội dung thật sự (UTF-8 bytes) của các cột VARCHAR,
  nối tiếp nhau theo đúng thứ tự cột.
"""

import struct
import math

from storage.record.schema import Schema, ColumnType
from storage.record.tuple import Tuple
from storage.errors import SerializationError


class Serializer:
    """Stateless - chỉ cần 1 instance dùng chung cho mọi schema, hoặc dùng static method."""

    @staticmethod
    def serialize(tup: Tuple) -> bytes:
        """Chuyển 1 Tuple thành bytes theo schema của chính nó."""
        schema = tup.schema
        num_columns = schema.num_columns()

        null_bitmap = bytearray(math.ceil(num_columns / 8))
        for i, value in enumerate(tup.values):
            if value is None:
                null_bitmap[i // 8] |= (1 << (i % 8))

        fixed_area = bytearray()
        variable_area = bytearray()
        # placeholder positions trong fixed_area cần patch lại offset thật sau khi
        # biết fixed_area đã kết thúc ở đâu (vì offset variable tính từ đầu record)
        varchar_patch_positions = []  # list[(patch_offset_in_fixed_area, str_bytes)]

        for i, (value, column) in enumerate(zip(tup.values, schema.columns)):
            col_type = column.column_type

            if col_type == ColumnType.INTEGER:
                fixed_area += struct.pack("<i", value if value is not None else 0)

            elif col_type == ColumnType.BIGINT:
                fixed_area += struct.pack("<q", value if value is not None else 0)

            elif col_type == ColumnType.FLOAT:
                fixed_area += struct.pack("<d", value if value is not None else 0.0)

            elif col_type == ColumnType.BOOLEAN:
                fixed_area += struct.pack("<B", 1 if value else 0)

            elif col_type == ColumnType.VARCHAR:
                patch_pos = len(fixed_area)
                fixed_area += struct.pack("<II", 0, 0)  # placeholder, patch sau
                str_bytes = value.encode("utf-8") if value is not None else b""
                varchar_patch_positions.append((patch_pos, str_bytes))

            else:
                raise SerializationError(f"Kiểu cột không được hỗ trợ: {col_type}")

        # header size = null_bitmap + fixed_area, variable_area bắt đầu ngay sau đó
        header_size = len(null_bitmap) + len(fixed_area)
        variable_cursor = header_size

        for patch_pos, str_bytes in varchar_patch_positions:
            offset = variable_cursor
            length = len(str_bytes)
            struct.pack_into("<II", fixed_area, patch_pos, offset, length)
            variable_area += str_bytes
            variable_cursor += length

        return bytes(null_bitmap) + bytes(fixed_area) + bytes(variable_area)

    @staticmethod
    def deserialize(data: bytes, schema: Schema) -> Tuple:
        """Giải mã bytes thành Tuple theo schema cho trước."""
        num_columns = schema.num_columns()
        null_bitmap_size = math.ceil(num_columns / 8)

        if len(data) < null_bitmap_size:
            raise SerializationError(
                f"Dữ liệu quá ngắn để chứa null bitmap: {len(data)} byte, "
                f"cần ít nhất {null_bitmap_size} byte."
            )

        null_bitmap = data[:null_bitmap_size]

        def is_null(i: int) -> bool:
            return bool(null_bitmap[i // 8] & (1 << (i % 8)))

        cursor = null_bitmap_size
        values = []

        for i, column in enumerate(schema.columns):
            col_type = column.column_type

            if col_type == ColumnType.INTEGER:
                (raw_value,) = struct.unpack_from("<i", data, cursor)
                cursor += 4
                values.append(None if is_null(i) else raw_value)

            elif col_type == ColumnType.BIGINT:
                (raw_value,) = struct.unpack_from("<q", data, cursor)
                cursor += 8
                values.append(None if is_null(i) else raw_value)

            elif col_type == ColumnType.FLOAT:
                (raw_value,) = struct.unpack_from("<d", data, cursor)
                cursor += 8
                values.append(None if is_null(i) else raw_value)

            elif col_type == ColumnType.BOOLEAN:
                (raw_value,) = struct.unpack_from("<B", data, cursor)
                cursor += 1
                values.append(None if is_null(i) else bool(raw_value))

            elif col_type == ColumnType.VARCHAR:
                offset, length = struct.unpack_from("<II", data, cursor)
                cursor += 8
                if is_null(i):
                    values.append(None)
                else:
                    str_bytes = data[offset:offset + length]
                    values.append(str_bytes.decode("utf-8"))

            else:
                raise SerializationError(f"Kiểu cột không được hỗ trợ: {col_type}")

        return Tuple(values, schema)

    @staticmethod
    def get_serialized_size(tup: Tuple) -> int:
        """Tính trước kích thước record sau khi serialize, không cần thực sự encode.
        Hữu ích khi table_heap cần kiểm tra record có vừa page hay không trước khi insert."""
        return len(Serializer.serialize(tup))