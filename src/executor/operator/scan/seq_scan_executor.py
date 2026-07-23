"""
seq_scan_executor.py
Duyệt tuần tự toàn bộ record còn sống của 1 table (table scan), có hỗ trợ
predicate pushdown: nếu truyền predicate vào, executor tự lọc ngay tại đây
thay vì trả hết ra ngoài rồi mới lọc bằng FilterExecutor riêng - đỡ tốn
1 lớp bọc không cần thiết cho trường hợp WHERE đơn giản trên 1 table.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import ExpressionEvaluator, Expression
from storage.record.tuple import Tuple
from storage.record.schema import Schema
from storage.table.table_iterator import TableIterator


class SeqScanExecutor(BaseExecutor):
    """
    Attributes:
        table_name (str): table cần scan.
        predicate (Expression | None): điều kiện lọc, None nghĩa là lấy hết.
    """

    def __init__(
        self,
        context: ExecutorContext,
        table_name: str,
        predicate: Expression = None,
    ):
        super().__init__(context)
        self.table_name = table_name
        self.predicate = predicate

        self._table_heap = None
        self._iterator = None

    def init(self) -> None:
        self._table_heap = self.context.catalog.get_table_heap(self.table_name)
        self._iterator = TableIterator(self._table_heap)

    def next(self) -> Optional[Tuple]:
        while True:
            try:
                row = next(self._iterator)
            except StopIteration:
                return None

            if ExpressionEvaluator.evaluate_predicate(self.predicate, row):
                return row

    def output_schema(self) -> Schema:
        return self.context.catalog.get_table_metadata(self.table_name).schema

    def __repr__(self) -> str:
        return f"SeqScanExecutor(table_name={self.table_name}, predicate={self.predicate!r})"