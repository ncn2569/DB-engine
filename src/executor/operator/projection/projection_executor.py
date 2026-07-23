"""
projection_executor.py
Tính lại 1 tập expression (chọn cột, đổi tên, hoặc tính toán như a + 1) từ
mỗi Tuple đầu vào, tạo ra Tuple mới theo output_schema riêng - dùng cho
mệnh đề SELECT <danh sách cột/expression>.
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import ExpressionEvaluator, Expression
from storage.record.tuple import Tuple
from storage.record.schema import Schema


class ProjectionExecutor(BaseExecutor):
    """
    Attributes:
        child_executor (BaseExecutor): nguồn dữ liệu đầu vào.
        expressions (list[Expression]): mỗi phần tử ứng với 1 cột output,
            theo đúng thứ tự trong output_schema.
        _output_schema (Schema): schema của Tuple sau khi projection
            (số cột = len(expressions)).
    """

    def __init__(
        self,
        context: ExecutorContext,
        child_executor: BaseExecutor,
        expressions: list,
        output_schema: Schema,
    ):
        super().__init__(context)

        if len(expressions) != output_schema.num_columns():
            raise ValueError(
                f"Số expression ({len(expressions)}) không khớp số cột "
                f"trong output_schema ({output_schema.num_columns()})."
            )

        self.child_executor = child_executor
        self.expressions = expressions
        self._output_schema = output_schema

    def init(self) -> None:
        self.child_executor.init()

    def next(self) -> Optional[Tuple]:
        row = self.child_executor.next()
        if row is None:
            return None

        values = [
            ExpressionEvaluator.evaluate(expr, row)
            for expr in self.expressions
        ]

        # Tuple mới không kế thừa rid của row gốc: sau projection, dữ liệu
        # không còn tương ứng 1-1 với 1 vị trí vật lý cụ thể nào nữa (có thể
        # gồm cột tính toán, hoặc trộn từ nhiều table sau join).
        return Tuple(values, self._output_schema)

    def output_schema(self) -> Schema:
        return self._output_schema

    def end(self) -> None:
        self.child_executor.end()

    def __repr__(self) -> str:
        return f"ProjectionExecutor(expressions={self.expressions!r})"