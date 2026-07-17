"""
tuple.py
Đại diện cho 1 dòng dữ liệu (record/row) ở dạng đã giải mã (Python values),
gắn liền với 1 Schema cụ thể để biết ý nghĩa từng field.

Đây là dạng "logic" - khác với bytes thô lưu trong slotted page (dạng "physical").
Serializer (serializer.py) chịu trách nhiệm chuyển đổi qua lại giữa 2 dạng này.
"""

from storage.record.schema import Schema, ColumnType
from storage.record.rid import RID
from storage.constants import INVALID_PAGE_ID, INVALID_SLOT_ID
from storage.errors import SchemaMismatchError


class Tuple:
    """
    Attributes:
        values (list): danh sách giá trị theo đúng thứ tự cột trong schema.
                        Giá trị None đại diện cho NULL.
        schema (Schema): schema mô tả ý nghĩa của values.
        rid (RID): vị trí vật lý của tuple này trong table heap (có thể INVALID
                    nếu tuple chưa được insert vào đâu, ví dụ tuple mới tạo trong bộ nhớ).
    """

    def __init__(self, values: list, schema: Schema, rid: RID = None):
        if len(values) != schema.num_columns():
            raise SchemaMismatchError(
                f"Số lượng giá trị ({len(values)}) không khớp số cột trong schema "
                f"({schema.num_columns()})."
            )

        for i, (value, column) in enumerate(zip(values, schema.columns)):
            if value is None and not column.nullable:
                raise SchemaMismatchError(
                    f"Cột '{column.name}' (index={i}) không cho phép NULL."
                )

        self.values = values
        self.schema = schema
        self.rid = rid if rid is not None else RID(INVALID_PAGE_ID, INVALID_SLOT_ID)

    def get_value(self, column_name: str):
        """Lấy giá trị theo tên cột."""
        index = self.schema.get_column_index(column_name)
        return self.values[index]

    def get_value_by_index(self, index: int):
        return self.values[index]

    def set_rid(self, rid: RID) -> None:
        self.rid = rid

    def is_null(self, index: int) -> bool:
        return self.values[index] is None

    def __repr__(self) -> str:
        return f"Tuple(rid={self.rid}, values={self.values})"

    def __eq__(self, other) -> bool:
        if not isinstance(other, Tuple):
            return NotImplemented
        return self.values == other.values

    def __len__(self) -> int:
        return len(self.values)