"""
insert_executor.py
Nhận Tuple từ 1 executor con (thường là ValuesExecutor, nhưng cũng có thể là
kết quả 1 SELECT khác cho INSERT ... SELECT), insert từng row vào table và
đồng bộ mọi index - toàn bộ logic đó đã có sẵn trong StorageEngine.insert_tuple(),
executor này chỉ đóng vai trò "bơm" dữ liệu qua.

Theo convention Volcano (giống Bustub): executor kiểu DML chỉ trả về ĐÚNG 1
Tuple duy nhất chứa số record đã xử lý, ở lần next() đầu tiên; các lần sau
trả về None.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from storage.record.tuple import Tuple
from storage.record.schema import Schema, Column, ColumnType


class InsertExecutor(BaseExecutor):
    """
    Attributes:
        table_name (str): table đích.
        child_executor (BaseExecutor): nguồn Tuple cần insert (schema phải
            khớp với schema của table_name).
    """

    _RESULT_SCHEMA = Schema([Column("inserted_count", ColumnType.INTEGER, nullable=False)])

    def __init__(
        self,
        context: ExecutorContext,
        table_name: str,
        child_executor: BaseExecutor,
    ):
        super().__init__(context)
        self.table_name = table_name
        self.child_executor = child_executor
        self._done = False

    def init(self) -> None:
        self.child_executor.init()
        self._done = False

    def next(self) -> Optional[Tuple]:
        if self._done:
            return None

        count = 0
        row = self.child_executor.next()
        while row is not None:
            # insert_tuple() tự lo: validate unique index -> ghi TableHeap
            # -> đồng bộ mọi B+Tree của table.
            self.context.storage_engine.insert_tuple(self.table_name, row.values)
            count += 1
            row = self.child_executor.next()

        self._done = True
        return Tuple([count], self._RESULT_SCHEMA)

    def output_schema(self) -> Schema:
        return self._RESULT_SCHEMA

    def end(self) -> None:
        self.child_executor.end()

    def __repr__(self) -> str:
        return f"InsertExecutor(table_name={self.table_name})"