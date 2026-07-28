"""
index_scan_executor.py
Duyệt qua B+Tree index theo thứ tự key tăng dần (toàn bộ hoặc range scan),
với mỗi entry (key_values, rid) đọc ra thẳng record thật từ TableHeap qua
RID. Dùng khi WHERE có thể tận dụng index (equality hoặc range) thay vì
seq scan toàn bộ table.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import ExpressionEvaluator, Expression
from storage.record.tuple import Tuple
from storage.record.schema import Schema


class IndexScanExecutor(BaseExecutor):
    """
    Attributes:
        index_name (str): index dùng để scan.
        start_key_values (list | None): biên dưới (đóng) của range scan.
        end_key_values (list | None): biên trên (đóng) của range scan.
        predicate (Expression | None): lọc thêm sau khi đã đọc được record
            thật (ví dụ index chỉ cover 1 phần điều kiện WHERE).
    """

    def __init__(
        self,
        context: ExecutorContext,
        index_name: str,
        start_key_values: list = None,
        end_key_values: list = None,
        predicate: Expression = None,
    ):
        super().__init__(context)
        self.index_name = index_name
        self.start_key_values = start_key_values
        self.end_key_values = end_key_values
        self.predicate = predicate

        self._index_metadata = None
        self._table_heap = None
        self._index_iterator = None

    def init(self) -> None:
        self._index_metadata = self.context.catalog.get_index_metadata(self.index_name)
        self._table_heap = self.context.catalog.get_table_heap(self._index_metadata.table_name)

        # StorageEngine.scan_index() đã tự lo việc mở/tra B+Tree tương ứng.
        self._index_iterator = self.context.storage_engine.scan_index(
            self.index_name,
            self.start_key_values,
            self.end_key_values,
        )

    def next(self) -> Optional[Tuple]:
        while True:
            try:
                _key_values, rid = next(self._index_iterator)
            except StopIteration:
                return None

            row = self._table_heap.get_tuple(rid)

            if ExpressionEvaluator.evaluate_predicate(self.predicate, row):
                return row

    def output_schema(self) -> Schema:
        table_name = self.context.catalog.get_index_metadata(self.index_name).table_name
        return self.context.catalog.get_table_metadata(table_name).schema

    def __repr__(self) -> str:
        return (
            f"IndexScanExecutor(index_name={self.index_name}, "
            f"start={self.start_key_values}, end={self.end_key_values})"
        )