"""
values_executor.py
Sinh ra 1 chuỗi Tuple cố định từ danh sách giá trị literal cho trước, không
đọc từ TableHeap/Index nào cả. Dùng làm nguồn dữ liệu cho:
    - INSERT INTO table VALUES (...), (...), ...
    - Hoặc bất kỳ nơi nào cần "giả lập" 1 tập row có sẵn để test executor
      khác mà không cần tạo table thật.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from storage.record.tuple import Tuple
from storage.record.schema import Schema


class ValuesExecutor(BaseExecutor):
    """
    Attributes:
        rows (list[list]): danh sách giá trị thô, mỗi phần tử là 1 row
            (list giá trị theo đúng thứ tự cột của _schema).
        _schema (Schema): schema mô tả ý nghĩa từng cột trong mỗi row.
    """

    def __init__(
        self,
        context: ExecutorContext,
        rows: list,
        schema: Schema,
    ):
        super().__init__(context)

        for row_values in rows:
            if len(row_values) != schema.num_columns():
                raise ValueError(
                    f"Row {row_values!r} có {len(row_values)} giá trị, "
                    f"không khớp số cột trong schema ({schema.num_columns()})."
                )

        self.rows = rows
        self._schema = schema
        self._cursor = 0

    def init(self) -> None:
        self._cursor = 0

    def next(self) -> Optional[Tuple]:
        if self._cursor >= len(self.rows):
            return None

        values = self.rows[self._cursor]
        self._cursor += 1

        return Tuple(values, self._schema)

    def output_schema(self) -> Schema:
        return self._schema

    def end(self) -> None:
        pass

    def __repr__(self) -> str:
        return f"ValuesExecutor(num_rows={len(self.rows)})"