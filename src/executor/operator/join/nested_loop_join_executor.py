"""
nested_loop_join_executor.py
Inner join kiểu nested loop kinh điển: với mỗi Tuple bên trái (outer),
duyệt lại TOÀN BỘ executor bên phải (inner) từ đầu, ghép cặp nào thỏa
predicate thì trả ra.

Độ phức tạp O(N * M) - không cần index, dùng được với mọi cặp executor con,
nhưng chậm với table lớn (sau này có thể thêm HashJoinExecutor để tối ưu).

LƯU Ý QUAN TRỌNG: right_executor phải "seekable" theo nghĩa init() gọi lại
được nhiều lần và luôn cho ra đúng bộ dữ liệu ban đầu (SeqScanExecutor,
IndexScanExecutor, FilterExecutor bọc chúng... đều thỏa, vì init() của mấy
executor này luôn mở lại iterator mới từ đầu). Không dùng trực tiếp 1
executor mà việc gọi lại init() sẽ ra dữ liệu khác (ví dụ 1 executor có tác
dụng phụ ghi dữ liệu).
"""

from typing import Optional

from executor.operator.base_executor import BaseExecutor
from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import ExpressionEvaluator, Expression
from storage.record.tuple import Tuple
from storage.record.schema import Schema


class NestedLoopJoinExecutor(BaseExecutor):
    """
    Attributes:
        left_executor (BaseExecutor): outer loop, mỗi row chỉ duyệt qua 1 lần.
        right_executor (BaseExecutor): inner loop, bị init() lại từ đầu cho
            mỗi row bên trái.
        predicate (Expression | None): điều kiện join (ON ...), None nghĩa
            là CROSS JOIN (ghép mọi cặp).
        _output_schema (Schema): schema đã gộp cột trái + cột phải, TÊN CỘT
            PHẢI DUY NHẤT (caller tự lo việc đặt tên/alias tránh đụng độ,
            ví dụ "left.id", "right.id" thay vì "id", "id").
    """

    def __init__(
        self,
        context: ExecutorContext,
        left_executor: BaseExecutor,
        right_executor: BaseExecutor,
        predicate: Expression,
        output_schema: Schema,
    ):
        super().__init__(context)

        expected_columns = (
            left_executor.output_schema().num_columns()
            + right_executor.output_schema().num_columns()
        )
        if output_schema.num_columns() != expected_columns:
            raise ValueError(
                f"output_schema có {output_schema.num_columns()} cột, "
                f"không khớp tổng số cột trái+phải ({expected_columns})."
            )

        self.left_executor = left_executor
        self.right_executor = right_executor
        self.predicate = predicate
        self._output_schema = output_schema

        self._current_left_row: Optional[Tuple] = None

    def init(self) -> None:
        self.left_executor.init()
        self._current_left_row = self.left_executor.next()

        if self._current_left_row is not None:
            self.right_executor.init()

    def next(self) -> Optional[Tuple]:
        while self._current_left_row is not None:
            right_row = self.right_executor.next()

            if right_row is None:
                # Hết dữ liệu bên phải cho row trái hiện tại -> sang row
                # trái kế tiếp và duyệt lại bên phải từ đầu.
                self._current_left_row = self.left_executor.next()
                if self._current_left_row is None:
                    return None
                self.right_executor.init()
                continue

            combined_row = self._combine(self._current_left_row, right_row)

            if ExpressionEvaluator.evaluate_predicate(self.predicate, combined_row):
                return combined_row

        return None

    def _combine(self, left_row: Tuple, right_row: Tuple) -> Tuple:
        values = list(left_row.values) + list(right_row.values)
        return Tuple(values, self._output_schema)

    def output_schema(self) -> Schema:
        return self._output_schema

    def end(self) -> None:
        self.left_executor.end()
        self.right_executor.end()

    def __repr__(self) -> str:
        return f"NestedLoopJoinExecutor(predicate={self.predicate!r})"