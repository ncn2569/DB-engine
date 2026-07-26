from src.common.interface import ICataLogReader

from src.parser.boundnode import (
    BoundBinaryExp,
    BoundColumnsRef,
    BoundExp,

)
from src.parser.planner import (
    LogicalFilter,
    LogicalJoin,
    LogicalOperator,
    LogicalProjection,
    LogicalScan,
)


class OptimizeException(Exception):
    """Exception của lớp optimize"""
    pass



class Loigcal_Optimizer:
    def __init__(self, statistic_catalog: ICataLogReader):
        self.stats = statistic_catalog  # Cost otimize place holder

    def optimize(self, plan: LogicalOperator) -> LogicalOperator:

        # constant_folding, ConstantOrderNormalizationRule, ArithmeticSimplificationRule....

        plan = self._predicate_pushdown(plan) 

        # projection_pushdown, OUTER_JOIN_SIMPLIFICATION, predicate_pull_up,...


        return plan

    def _predicate_pushdown(self, plan: LogicalOperator) -> LogicalOperator:
        """trích xuất predicate từ filter và đẩy xuống sát phép scan trong join"""
        return self._push(plan, [])

    def _push(self, plan: LogicalOperator, to_place: list[BoundExp]) -> LogicalOperator:
        """to_place túi đựng predicate của filter đi xuống dưới scan"""

        # gặp projection skip.
        if isinstance(plan, LogicalProjection):
            return LogicalProjection(
                columns=plan.columns, child=self._push(plan.child, to_place)
            )

        # gặp filter, trích xuất predicate của các vế.
        if isinstance(plan, LogicalFilter):
            merged = to_place + self._split_predicate(plan.predicate)
            return self._push(plan.child, merged)

        # gặp scan, đặt fiter ngay trên scan.
        if isinstance(plan, LogicalScan):
            return self._wrap_filters(plan, to_place)

        # gặp join xử lý to_place, dùng bảng nào thì ở nhánh đó.
        if isinstance(plan, LogicalJoin):
            left_tables = self._extract_table_id_operator(plan.left)
            right_tables = self._extract_table_id_operator(plan.right)

            go_left, go_right, stay = [], [], []
            for c in to_place:
                tables = self._extract_table_id_columnsref(c)
                if (
                    tables <= left_tables
                ):  # chỉ dùng bảng trái thì đẩy xuống vế trái của join
                    go_left.append(c)
                elif tables <= right_tables:  # tương tự
                    go_right.append(c)
                else:
                    stay.append(c)  # dùng cả 2 bảng, giữ nguyên tại chỗ

            # ghép 2 bảng đã rewrite lại, đẩy xuống sát nhánh Scan
            new_join = LogicalJoin(
                left=self._push(plan.left, go_left),
                right=self._push(plan.right, go_right),
                condition=plan.condition,
                type=plan.type,
            )

            return self._wrap_filters(
                new_join, stay
            )  # đặt stay vào vị trí cũ vì filter binary exp tham chiếu đến cả 2 bảng

        ### các node khác từ từ xử lý

        raise OptimizeException

    def _split_predicate(self, pred: BoundExp) -> list[BoundExp]:
        """extract predicate của mỗi vế của phép AND, A AND B-> [A,B]"""
        if isinstance(pred, BoundBinaryExp) and pred.op == "AND":
            return self._split_predicate(pred.left) + self._split_predicate(pred.right)
        return [pred]

    def _wrap_filters(
        self, node: LogicalOperator, predicate: list[BoundExp]
    ) -> LogicalOperator:
        """bọc filter với list predicate đã trích xuất"""
        for p in predicate:
            node = LogicalFilter(predicate=p, child=node)
        return node

    def _extract_table_id_columnsref(self, exp: BoundExp) -> set[int]:
        """extract col_info.table_id ở mỗi BoundColumnsRef trong expression."""
        if isinstance(exp, BoundColumnsRef):
            return {exp.col_info.table_id}
        if isinstance(exp, BoundBinaryExp):
            return self._extract_table_id_columnsref(
                exp.left
            ) | self._extract_table_id_columnsref(exp.right)
        return set()

    def _extract_table_id_operator(self, plan: LogicalOperator) -> set[int]:
        """extract table.table_info.table_id của các phép scan."""
        if isinstance(plan, LogicalScan):
            return {plan.table.table_info.table_id}
        if isinstance(plan, LogicalJoin):
            return self._extract_table_id_operator(
                plan.left
            ) | self._extract_table_id_operator(plan.right)
        child = getattr(plan, "child", None)
        if child is not None:
            return self._extract_table_id_operator(child)
        return set()

    
    ###### many more


if __name__ == "__main__":
    ncn = Loigcal_Optimizer()
    # print(ncn.optimize(plan))
