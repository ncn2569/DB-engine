"""
executor_factory.py
Định nghĩa PlanNode - mô tả CẤU TRÚC câu query dạng cây (muốn làm gì),
và ExecutorFactory - chuyển 1 cây PlanNode thành cây Executor tương ứng
(biết làm như thế nào), theo đúng danh sách operator đã có trong operator/.

PlanNode cố tình để tối giản (dataclass thuần, không validate nhiều) vì đây
chưa phải là tầng planner/optimizer thật sự - chỉ là "hợp đồng" giữa người
xây dựng plan (SQL parser sau này, hoặc tự tay build bằng code) và
ExecutorFactory.
"""

from dataclasses import dataclass, field
from typing import Optional

from executor.executor_context import ExecutorContext
from executor.expression.expression_evaluator import Expression
from storage.record.schema import Schema

from executor.operator.base_executor import BaseExecutor
from executor.operator.scan.seq_scan_executor import SeqScanExecutor
from executor.operator.scan.index_scan_executor import IndexScanExecutor
from executor.operator.filter.filter_executor import FilterExecutor
from executor.operator.projection.projection_executor import ProjectionExecutor
from executor.operator.join.nested_loop_join_executor import NestedLoopJoinExecutor
from executor.operator.modification.insert_executor import InsertExecutor
from executor.operator.modification.update_executor import UpdateExecutor
from executor.operator.modification.delete_executor import DeleteExecutor
from executor.operator.helper.values_executor import ValuesExecutor


# ---------------------------------------------------------------------
# Plan nodes
# ---------------------------------------------------------------------

class PlanNode:
    """Lớp cơ sở, chỉ để gom nhóm type-hint - không có hành vi chung."""
    pass


@dataclass
class SeqScanPlanNode(PlanNode):
    table_name: str
    predicate: Optional[Expression] = None


@dataclass
class IndexScanPlanNode(PlanNode):
    index_name: str
    start_key_values: Optional[list] = None
    end_key_values: Optional[list] = None
    predicate: Optional[Expression] = None


@dataclass
class FilterPlanNode(PlanNode):
    child: PlanNode
    predicate: Expression


@dataclass
class ProjectionPlanNode(PlanNode):
    child: PlanNode
    expressions: list
    output_schema: Schema


@dataclass
class NestedLoopJoinPlanNode(PlanNode):
    left: PlanNode
    right: PlanNode
    output_schema: Schema
    predicate: Optional[Expression] = None


@dataclass
class ValuesPlanNode(PlanNode):
    rows: list
    schema: Schema


@dataclass
class InsertPlanNode(PlanNode):
    table_name: str
    child: PlanNode


@dataclass
class UpdatePlanNode(PlanNode):
    table_name: str
    child: PlanNode
    assignments: dict


@dataclass
class DeletePlanNode(PlanNode):
    table_name: str
    child: PlanNode


# ---------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------

class ExecutorFactory:
    """Chuyển đổi đệ quy 1 cây PlanNode thành cây Executor tương ứng."""

    @staticmethod
    def create_executor(context: ExecutorContext, plan_node: PlanNode) -> BaseExecutor:
        if isinstance(plan_node, SeqScanPlanNode):
            return SeqScanExecutor(
                context,
                plan_node.table_name,
                plan_node.predicate,
            )

        if isinstance(plan_node, IndexScanPlanNode):
            return IndexScanExecutor(
                context,
                plan_node.index_name,
                plan_node.start_key_values,
                plan_node.end_key_values,
                plan_node.predicate,
            )

        if isinstance(plan_node, FilterPlanNode):
            child = ExecutorFactory.create_executor(context, plan_node.child)
            return FilterExecutor(context, child, plan_node.predicate)

        if isinstance(plan_node, ProjectionPlanNode):
            child = ExecutorFactory.create_executor(context, plan_node.child)
            return ProjectionExecutor(
                context,
                child,
                plan_node.expressions,
                plan_node.output_schema,
            )

        if isinstance(plan_node, NestedLoopJoinPlanNode):
            left = ExecutorFactory.create_executor(context, plan_node.left)
            right = ExecutorFactory.create_executor(context, plan_node.right)
            return NestedLoopJoinExecutor(
                context,
                left,
                right,
                plan_node.predicate,
                plan_node.output_schema,
            )

        if isinstance(plan_node, ValuesPlanNode):
            return ValuesExecutor(context, plan_node.rows, plan_node.schema)

        if isinstance(plan_node, InsertPlanNode):
            child = ExecutorFactory.create_executor(context, plan_node.child)
            return InsertExecutor(context, plan_node.table_name, child)

        if isinstance(plan_node, UpdatePlanNode):
            child = ExecutorFactory.create_executor(context, plan_node.child)
            return UpdateExecutor(
                context,
                plan_node.table_name,
                child,
                plan_node.assignments,
            )

        if isinstance(plan_node, DeletePlanNode):
            child = ExecutorFactory.create_executor(context, plan_node.child)
            return DeleteExecutor(context, plan_node.table_name, child)

        raise ValueError(
            f"ExecutorFactory chưa hỗ trợ plan node kiểu "
            f"'{type(plan_node).__name__}'."
        )