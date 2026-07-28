"""
filter_executor.py
Bọc ngoài 1 executor con, chỉ trả về những Tuple thỏa mãn predicate.

Dùng khi executor con không tự hỗ trợ predicate pushdown (ví dụ đứng sau
1 Join, hoặc sau 1 Projection), khác với SeqScanExecutor/IndexScanExecutor
đã có thể tự lọc ngay bên trong.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import ExpressionEvaluator, Expression
from storage.record.tuple import Tuple
from storage.record.schema import Schema


class FilterExecutor(BaseExecutor):
    """
    Attributes:
        child_executor (BaseExecutor): nguồn dữ liệu đầu vào.
        predicate (Expression): điều kiện lọc, bắt buộc phải có (nếu không
            cần lọc gì thì khỏi bọc FilterExecutor làm gì).
    """

    def __init__(
        self,
        context: ExecutorContext,
        child_executor: BaseExecutor,
        predicate: Expression,
    ):
        super().__init__(context)
        self.child_executor = child_executor
        self.predicate = predicate

    def init(self) -> None:
        self.child_executor.init()

    def next(self) -> Optional[Tuple]:
        while True:
            row = self.child_executor.next()
            if row is None:
                return None

            if ExpressionEvaluator.evaluate_predicate(self.predicate, row):
                return row

    def output_schema(self) -> Schema:
        return self.child_executor.output_schema()

    def end(self) -> None:
        self.child_executor.end()

    def __repr__(self) -> str:
        return f"FilterExecutor(predicate={self.predicate!r})"