"""
execution_engine.py
Điểm vào (entry point) duy nhất mà tầng gọi query (CLI, API, test...) nên
dùng. Nhận 1 PlanNode, build cây Executor qua ExecutorFactory, chạy theo
mô hình Volcano (init -> next lặp tới khi None -> end), rồi gói kết quả lại
thành ExecutorResult - tầng gọi không cần biết gì về Tuple/Schema/RID nội bộ.
"""

from executor.executor_context import ExecutorContext
from executor.executor_result import ExecutorResult
from executor.executor_factory import (
    ExecutorFactory,
    PlanNode,
    InsertPlanNode,
    UpdatePlanNode,
    DeletePlanNode,
)


class ExecutionEngine:
    """
    Attributes:
        context (ExecutorContext): cầu nối xuống StorageEngine, dùng chung
            cho mọi executor được tạo ra trong 1 lần execute().
    """

    def __init__(self, context: ExecutorContext):
        self.context = context

    def execute(self, plan_node: PlanNode) -> ExecutorResult:
        executor = ExecutorFactory.create_executor(self.context, plan_node)
        executor.init()

        rows = []
        row = executor.next()
        while row is not None:
            rows.append(list(row.values))
            row = executor.next()

        executor.end()

        schema = executor.output_schema()

        # Với INSERT/UPDATE/DELETE, executor luôn trả về đúng 1 row chứa
        # số record đã xử lý (xem InsertExecutor/UpdateExecutor/DeleteExecutor).
        is_dml = isinstance(plan_node, (InsertPlanNode, UpdatePlanNode, DeletePlanNode))
        affected_rows = rows[0][0] if is_dml and rows else None

        return ExecutorResult(schema=schema, rows=rows, affected_rows=affected_rows)

    def __repr__(self) -> str:
        return f"ExecutionEngine(context={self.context!r})"