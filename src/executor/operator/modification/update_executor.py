"""
update_executor.py
Cập nhật những record mà child_executor trả về (thường là 1 SeqScanExecutor
hoặc IndexScanExecutor với predicate = mệnh đề WHERE, scan trên chính
table_name), theo assignments = {tên cột: Expression tính giá trị mới}.
Cột không nằm trong assignments giữ nguyên giá trị cũ.

QUAN TRỌNG - iterator invalidation: TableIterator không chịu được việc vừa
duyệt vừa ghi đè lên chính page đang duyệt (update có thể dời record sang
page khác giữa chừng). Vì vậy executor này ĐỌC HẾT toàn bộ row cần update
từ child_executor trước, rồi mới bắt đầu ghi - tách hẳn 2 pha "đọc" và "ghi".
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import ExpressionEvaluator
from storage.record.tuple import Tuple
from storage.record.schema import Schema, Column, ColumnType


class UpdateExecutor(BaseExecutor):
    """
    Attributes:
        table_name (str): table đích, PHẢI trùng với table mà child_executor
            đang scan (vì mình dùng thẳng row.rid của child để update).
        child_executor (BaseExecutor): nguồn row cần update (đã lọc WHERE).
        assignments (dict[str, Expression]): cột -> expression tính giá trị mới.
    """

    _RESULT_SCHEMA = Schema([Column("updated_count", ColumnType.INTEGER, nullable=False)])

    def __init__(
        self,
        context: ExecutorContext,
        table_name: str,
        child_executor: BaseExecutor,
        assignments: dict,
    ):
        super().__init__(context)
        self.table_name = table_name
        self.child_executor = child_executor
        self.assignments = assignments
        self._done = False

    def init(self) -> None:
        self.child_executor.init()
        self._done = False

    def next(self) -> Optional[Tuple]:
        if self._done:
            return None

        # Pha 1: đọc hết row cần update ra trước, tránh vừa scan vừa ghi
        # trên cùng 1 page.
        target_rows = []
        row = self.child_executor.next()
        while row is not None:
            target_rows.append(row)
            row = self.child_executor.next()

        schema = self.context.catalog.get_table_metadata(self.table_name).schema

        # Pha 2: ghi từng row.
        count = 0
        for old_row in target_rows:
            new_values = list(old_row.values)
            for column_name, expression in self.assignments.items():
                index = schema.get_column_index(column_name)
                new_values[index] = ExpressionEvaluator.evaluate(expression, old_row)

            # update_tuple() tự lo: validate unique index -> ghi TableHeap
            # (kể cả trường hợp RID đổi) -> đồng bộ mọi B+Tree.
            self.context.storage_engine.update_tuple(self.table_name, old_row.rid, new_values)
            count += 1

        self._done = True
        return Tuple([count], self._RESULT_SCHEMA)

    def output_schema(self) -> Schema:
        return self._RESULT_SCHEMA

    def end(self) -> None:
        self.child_executor.end()

    def __repr__(self) -> str:
        return f"UpdateExecutor(table_name={self.table_name}, assignments={self.assignments!r})"