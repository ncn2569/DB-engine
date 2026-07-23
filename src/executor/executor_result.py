"""
executor_result.py
Kết quả cuối cùng sau khi ExecutionEngine chạy xong 1 plan (đã "rút cạn"
toàn bộ Tuple từ cây executor). Dùng để trả về cho tầng gọi query
(CLI, API...) mà không cần biết gì về Tuple/Schema/RID nội bộ.
"""

from storage.record.schema import Schema


class ExecutorResult:
    """
    Attributes:
        schema (Schema): schema của các cột trong rows.
        rows (list[list]): danh sách row, mỗi row là list giá trị thô
            (đã tách khỏi Tuple, không còn RID/schema đính kèm).
        affected_rows (int | None): số record bị ảnh hưởng, chỉ có ý nghĩa
            với INSERT/UPDATE/DELETE. None với SELECT (dùng len(rows) thay).
    """

    def __init__(self, schema: Schema, rows: list, affected_rows: int = None):
        self.schema = schema
        self.rows = rows
        self.affected_rows = affected_rows

    @property
    def column_names(self) -> list:
        return [column.name for column in self.schema.columns]

    def __len__(self) -> int:
        return len(self.rows)

    def __iter__(self):
        return iter(self.rows)

    def __repr__(self) -> str:
        return (
            f"ExecutorResult(columns={self.column_names}, "
            f"num_rows={len(self.rows)}, affected_rows={self.affected_rows})"
        )