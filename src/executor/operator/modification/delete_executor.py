"""
delete_executor.py
Xóa những record mà child_executor trả về (thường là SeqScanExecutor/
IndexScanExecutor với predicate = WHERE, scan trên chính table_name).

Cùng lý do với UpdateExecutor: đọc hết row cần xóa ra trước, rồi mới xóa,
tránh vừa duyệt TableIterator vừa tombstone-delete record trên cùng page.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from storage.record.tuple import Tuple
from storage.record.schema import Schema, Column, ColumnType


class DeleteExecutor(BaseExecutor):
    """
    Attributes:
        table_name (str): table đích, PHẢI trùng với table mà child_executor
            đang scan (vì mình dùng thẳng row.rid của child để xóa).
        child_executor (BaseExecutor): nguồn row cần xóa (đã lọc WHERE).
    """

    _RESULT_SCHEMA = Schema([Column("deleted_count", ColumnType.INTEGER, nullable=False)])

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

        # Pha 1: đọc hết row cần xóa ra trước.
        target_rows = []
        row = self.child_executor.next()
        while row is not None:
            target_rows.append(row)
            row = self.child_executor.next()

        # Pha 2: xóa từng row.
        count = 0
        for old_row in target_rows:
            # delete_tuple() tự lo: xóa khỏi mọi B+Tree trước -> rồi mới
            # tombstone-delete khỏi TableHeap.
            self.context.storage_engine.delete_tuple(self.table_name, old_row.rid)
            count += 1

        self._done = True
        return Tuple([count], self._RESULT_SCHEMA)

    def output_schema(self) -> Schema:
        return self._RESULT_SCHEMA

    def end(self) -> None:
        self.child_executor.end()

    def __repr__(self) -> str:
        return f"DeleteExecutor(table_name={self.table_name})"