# nghiên cứu visitor pattern
# from->join->where->groupby->having->select->order by->limit
from __future__ import annotations

from dataclasses import dataclass

from src.parser.boundnode import (
    BoundBinaryExp,
    BoundColumnsRef,
    BoundOrderItem,
    BoundSubquery,
)

from .boundnode import BoundExp, BoundJoin, BoundStmt, BoundTableRef


class PlanException(Exception):
    """Exception của phase planning"""

    pass


@dataclass
class LogicalOperator:
    pass


@dataclass
class LogicalScan(LogicalOperator):
    table: BoundTableRef


@dataclass
class LogicalProjection(LogicalOperator):
    columns: list[BoundExp]
    child: LogicalOperator


@dataclass
class LogicalFilter(LogicalOperator):
    predicate: BoundExp
    child: LogicalOperator


@dataclass
class LogicalJoin(LogicalOperator):
    left: LogicalOperator
    right: LogicalOperator
    condition: BoundExp | None  # None cho cross / SINGLE join
    type: str = "INNER"


@dataclass
class LogicalGroupBy(LogicalOperator):
    # Gom nhom + tinh aggregate trong MOT operator
    #   keys rong ([]) = aggregate TOAN BANG, vd: SELECT COUNT(*) FROM t
    keys: list[BoundExp]  # cac cot GROUP BY
    aggregates: list[BoundExp]  # cac BoundFunctionCall aggregate
    child: LogicalOperator


@dataclass
class LogicalOrderBy(LogicalOperator):
    # (vd ORDER BY a ASC, b DESC). Dung lai BoundOrderItem (expr + direction).
    keys: list[BoundOrderItem]
    child: LogicalOperator


@dataclass
class LogicalLimit(LogicalOperator):
    limit: int | None  # None = khong gioi han (chi co OFFSET)
    offset: int | None  # None = khong bo qua dong nao
    child: LogicalOperator


@dataclass
class LogicalDistinct(LogicalOperator):
    # SELECT DISTINCT. (Tach node rieng cho ro rang.)
    child: LogicalOperator


class Planner:
    def __init__(self):
        pass

    def create_plan(self, stmt: BoundStmt) -> LogicalOperator:
        root = self.plan_from(stmt.table)

        if stmt.where:
            root = self.plan_where(stmt.where, root)

        # chưa làm groupby + having + orderby + limit-> đang cố gắng tìm hiểu flow hết rồi mới
        # bắt đầu mở rộng sau.

        # if stmt.group_by:
        #     root = self.plan_groupby(stmt.group_by, root)

        # if stmt.having:
        #     root = self.plan_having(stmt.having, root)

        root = self.plan_select(stmt.columns, root)

        # if stmt.order_by:
        #     root = self.plan_orderby(stmt.order_by, root)

        # if stmt.limit:
        #     root = self.plan_limit(stmt.limit, root)

        return root

    def plan_from(self, table: BoundTableRef):
        """Xử lý from hoặc join."""
        if isinstance(table, BoundTableRef):
            return LogicalScan(table)
        elif isinstance(table, BoundJoin):
            left = self.plan_from(table.left)
            right = self.plan_from(table.right)
            return LogicalJoin(left, right, table.condition, table.type)

        raise PlanException

    def plan_where(self, exp: BoundExp, child: LogicalOperator):
        predicate, result_plan = self._extract_subquery(exp, child)
        return LogicalFilter(predicate, result_plan)

    def _extract_subquery(
        self, exp: BoundExp, child: LogicalOperator
    ) -> tuple[BoundExp, LogicalOperator]:
        if isinstance(exp, BoundBinaryExp):
            left, child1 = self._extract_subquery(exp.left, child)
            right, child2 = self._extract_subquery(exp.right, child1)

            return BoundBinaryExp(
                data_type=exp.data_type, op=exp.op, left=left, right=right
            ), child2
        elif isinstance(exp, BoundSubquery):
            sub_plan = self.create_plan(exp.query)
            correlated_predicate = self._check_correlate(sub_plan)
            if correlated_predicate is None:
                # trường hợp scalar query không correlated
                scalar_query = BoundColumnsRef(
                    data_type=exp.data_type,
                    name=sub_plan.columns[0].name,  # sub_plan.columns = BoundsColumnRef
                    col_info=sub_plan.columns[0].col_info,
                    correlate_depth=0,
                )
                return scalar_query, LogicalJoin(
                    child, sub_plan, condition=None, type="SINGLE"
                )
            else:
                # trường hợp scalar query có correlated và CHỈ RA 1 đáp án, chưa hỗ trợ nhiều đáp án
                decorrealte_pred = self._decorrelate_predicate(correlated_predicate)
                scan_plan = self._extract_scan(sub_plan)

                return sub_plan.columns[0], LogicalJoin(
                    child, scan_plan, condition=decorrealte_pred, type="INNER"
                )

        return exp, child

    def _check_correlate(self, plan: LogicalOperator) -> BoundBinaryExp | None:
        # trả nguyên predicate, gặp and sẽ fail, hiện mới chỉ xử lý được dấu =
        if isinstance(plan, LogicalProjection):
            exp = self._check_correlate(plan.child)
            return exp
        elif isinstance(plan, LogicalFilter):
            if isinstance(plan.predicate, BoundBinaryExp):
                if plan.predicate.op == "=":
                    if isinstance(plan.predicate.left, BoundColumnsRef):
                        if plan.predicate.left.correlate_depth > 0:
                            return plan.predicate
                    if isinstance(plan.predicate.right, BoundColumnsRef):
                        if plan.predicate.right.correlate_depth > 0:
                            return plan.predicate
        return None

    def _extract_scan(self, plan: LogicalOperator) -> LogicalScan | None:
        if isinstance(plan, LogicalProjection):
            return self._extract_scan(plan.child)
        elif isinstance(plan, LogicalFilter):
            return self._extract_scan(plan.child)
        elif isinstance(plan, LogicalScan):
            return plan
        return None

    def _decorrelate_predicate(self, pred: BoundBinaryExp) -> BoundBinaryExp:
        new_left = pred.left
        new_right = pred.right
        if pred.left.correlate_depth > 0:
            new_left = BoundColumnsRef(
                pred.left.data_type, pred.left.name, pred.left.col_info, 0
            )
        if pred.right.correlate_depth > 0:
            new_right = BoundColumnsRef(
                pred.right.data_type, pred.right.name, pred.right.col_info, 0
            )
        return BoundBinaryExp(pred.data_type, pred.op, new_left, new_right)

    def plan_select(self, columns: list[BoundExp], child: LogicalOperator):
        return LogicalProjection(columns, child)

    # def plan_groupby(self, stmt, child: LogicalOperator) -> LogicalGroupBy:
    #     return LogicalGroupBy()

    # def plan_orderby(self, stmt, child: LogicalOperator) -> LogicalOrderBy:
    #     return LogicalOrderBy()

    # def plan_having(self, stmt, child: LogicalOperator) -> LogicalFilter:
    #     return LogicalFilter(predicate=stmt.exp, child=child)

    # def plan_limit(self, stmt, child: LogicalOperator) -> LogicalLimit:
    #     return LogicalLimit(limit=stmt.limit, child=child)
