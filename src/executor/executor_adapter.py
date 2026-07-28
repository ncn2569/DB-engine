"""
dịch physical plan của nguyên sang plan node của sáng, cách này không giữ được feature
của nguyên nhưng mà đây là cách nhanh nhất để ghép code lại :)))
    Hash join / Merge join  -> Nested loop join
    Index scan              -> Sequential scan
    Sort                    -> bo qua (dich thang con)
"""
from executor.executor_factory import ProjectionPlanNode
from src.parser.physicalnode import PhysicalProjection
from storage.record.schema import Column,Schema
from executor.executor_factory import (
    FilterPlanNode,
    NestedLoopJoinPlanNode,
    PlanNode,
    SeqScanPlanNode,
)
from executor.expression.expression_evaluator import (
    ColumnRefExpression,
    ComparisonExpression,
    Expression,
    LiteralExpression,
    LogicExpression,
)

from src.parser.boundnode import BoundBinaryExp, BoundColumnsRef, BoundExp, BoundLiteral
from src.parser.physicalnode import (
    PhysicalFilter,
    PhysicalHashJoin,
    PhysicalIndexScan,
    PhysicalMergeJoin,
    PhysicalNestedJoin,
    PhysicalPlan,
    PhysicalSequentialScan,
    PhysicalSort,
)

COMPARISIONS_OPS = {"=","!=","<","<=",">",">="}
LOGICAL_OPS = {"AND", "OR"}

class ExecutorAdapter:
    """table_names / table_schemas: tra cuu theo table_id (phia parser dung id,
    phia executor dung ten bang + Schema)."""
    def __init__(self, table_names: dict[int, str], table_schemas: dict[int, Schema]):
        self.table_names = table_names
        self.table_schemas = table_schemas

    def convert(self, plan: PhysicalPlan)-> PlanNode:
        node, _columns = self._convert(plan)
        return node

    def _convert(self, plan) -> tuple[PlanNode, list[Column]]:
        """Tra ve (plan node cua executor, danh sach Column cua output).

        Phai tra kem `columns` vi NestedLoopJoinPlanNode BAT BUOC co
        output_schema = cot ve trai + cot ve phai. Node cha can biet moi
        nhanh con ra nhung cot nao.
        """
        if isinstance(plan, (PhysicalSequentialScan, PhysicalIndexScan)):
            table_id=plan.table_id
            columns = self.table_schemas[table_id].columns
            node= SeqScanPlanNode(
                table_name=self.table_names[table_id],
                predicate=self._convert_expression(plan.predicate)
            )
            return node, list(columns)

        if isinstance(plan, PhysicalProjection):
            child, child_cols = self._convert(plan.child)

            expressions, columns = [], []
            for e in plan.expression:
                expressions.append(self._convert_expression(e))
                columns.append(self._find_column(e, child_cols))
            node = ProjectionPlanNode(
                child= child,
                expressions=expressions,
                output_schema=Schema(columns)
            )
            return node, columns

        if isinstance(plan,PhysicalFilter):
            child, columns=self._convert(plan.child)
            node = FilterPlanNode(
                child=child,
                predicate = self._convert_expression(plan.predicate)
            )
            return node, columns
        if isinstance(plan, (PhysicalNestedJoin, PhysicalHashJoin, PhysicalMergeJoin)):
            left, left_cols = self._convert(plan.left)
            right, right_cols = self._convert(plan.right)
            columns = left_cols + right_cols
            node = NestedLoopJoinPlanNode(
                left = left,
                right=right,
                predicate = self._convert_expression(plan.condition),
                output_schema=Schema(columns)
            )
            return node, columns
        if isinstance(plan, PhysicalSort):
            return self._convert(plan.child) # skip

        raise NotImplementedError(f"Chua dich duoc node: {type(plan).__name__}")

    def _convert_expression(self, exp: BoundExp | None) -> Expression | None:
        """BoundExp -> Expression. None -> None (khong co dieu kien)."""
        if exp is None:
            return None

        if isinstance(exp, BoundColumnsRef):
            return ColumnRefExpression(exp.name)
        
        if isinstance(exp, BoundLiteral):
            return LiteralExpression(exp.value)

        if isinstance(exp, BoundBinaryExp):
            left = self._convert_expression(exp.left)
            right =self._convert_expression(exp.right)
            if exp.op in COMPARISIONS_OPS:
                return ComparisonExpression(left, exp.op, right)
            if exp.op.upper() in  LOGICAL_OPS:
                return LogicExpression(left, exp.op.upper(), right)
            raise NotImplementedError
        raise NotImplementedError
    
    def _find_column(self, exp, child_cols: list[Column])->Column:
        """Tim Column (phia storage) tuong ung mot expression output.

        Tra theo TEN cot trong danh sach cot cua node con - day la ly do
        _convert phai tra kem `columns`.
        """
        if isinstance(exp, BoundColumnsRef):
            for col in child_cols:
                if col.name == exp.name:
                    return col
            raise NotImplementedError
        raise NotImplementedError