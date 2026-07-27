"""
  - Scan : chon access path (sequential / index scan) theo predicate day xuong,
           va uoc luong so dong = n * selectivity(predicate cua bang do).
  - Join : chon thuat toan (nested / hash / merge).
  - Merge: chen Sort khi input chua sorted theo khoa join (enforcer).
  - Filter: predicate don-bang duoc DAY XUONG scan; phan da-bang boc PhysicalFilter.
"""

from src.common.cost_model import CostModel
from src.common.interface import ICataLogReader, col_size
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
    PhysicalProjection
)
from src.parser.planner import (
    LogicalFilter,
    LogicalJoin,
    LogicalOperator,
    LogicalProjection,
    LogicalScan,
)


class PhysicalOptimizer:
    def __init__(self, catalog: ICataLogReader):
        self.catalog = catalog
        self.cost = CostModel(catalog)

    def optimize(self, plan: LogicalOperator) -> PhysicalPlan:
        return self._build(plan)

    # ============================ dispatch theo loai node ============================
    def _build(self, node) -> PhysicalPlan:
        if isinstance(node, LogicalProjection):
            child = self._build(node.child)
            return PhysicalProjection(
                child.est_cost,
                child.est_cardinality,
                self._projection_width(node.columns),
                child.order,
                expression = node.columns,
                child=child
            )         
        if isinstance(node, LogicalFilter):
            preds, inner = self._peel_filters(node)          # boc chuoi filter lien tiep
            if isinstance(inner, LogicalScan):
                return self._build_scan(inner, preds)        # don-bang -> fuse vao scan
            if isinstance(inner, LogicalJoin):
                return self._build_join(inner, preds)        # da-bang -> giu lai o join
            child = self._build(inner)                       # fallback: filter tren node khac
            predicate = self._conjunction(preds)
            # nếu là node khác
            return PhysicalFilter(
                child.est_cost,
                child.est_cardinality * self._selectivity(predicate),
                child.est_width, child.order,
                child=child, predicate=predicate,
            )
        if isinstance(node, LogicalJoin):
            return self._build_join(node,[])
        if isinstance(node, LogicalScan):
            return self._build_scan(node,[])
        raise ValueError(f"Node chua ho tro: {type(node).__name__}")

    # ============================ PROJECTION ============================
    def _projection_width(self, expression) -> float:
        """Bytes/dong sau projection = tong size cac cot duoc chon."""
        width = 0
        for e in expression:
            if isinstance(e, BoundColumnsRef):
                width += col_size(e.col_info.column_type)
            else:
                raise NotImplementedError("Chưa hỗ trợ project cái khác tham chiếu cột")
        return width


    # ============================ FILTER ============================
    def _peel_filters(self, node):
        """Boc chuoi LogicalFilter lien tiep -> (list predicate, node that ben duoi)."""
        preds = []
        while isinstance(node, LogicalFilter):
            preds.append(node.predicate)
            node = node.child
        return preds, node
    # ============================ SCAN (base case) ============================
    def _build_scan(self, node: LogicalScan, predicates) -> PhysicalPlan:
        """Chon access path re nhat; cardinality = n * selectivity(predicate cua bang)."""
        info = node.table.table_info
        table_id = info.table_id
        width = self.catalog.tuple_size(table_id)

        # predicate cua RIENG bang nay (da duoc day xuong)
        cardinality = self.catalog.row_count(table_id)
        for p in predicates:
            cardinality *= self._selectivity(p)
        predicate = self._conjunction(predicates)

        # Ung vien 1: sequential scan - doc het block, output cardinality da giam, khong order.
        seq_cost = self.cost.seq_scan(table_id)
        best = PhysicalSequentialScan(seq_cost, cardinality, width, (), table_id, predicate)

        # Ung vien 2: index scan tren predicate điều kiện (cot = hang và cot co index).
        # Index scan chi doc phan khop -> co the RE hon seq scan (thang ve cost, khong
        # chi ve order). Cac predicate don-bang khac coi nhu loc kem khi scan.
        for p in predicates:
            col = self._indexable_column(p, table_id) # check xem có theo formcot = hang k
            if col is not None and self.catalog.check_index(table_id, col.id): # check xem cot đó có idx k
                idx_cost = self.cost.index_scan(table_id, self._selectivity(p))
                if idx_cost < best.est_cost:
                    best = PhysicalIndexScan(
                        idx_cost, cardinality, width, ((table_id, col.id),), table_id, predicate
                    )
        return best

    # ============================ JOIN (giu nguyen thu tu) ============================
    def _build_join(self, node: LogicalJoin, residual) -> PhysicalPlan:
        """Chon thuat toan join re nhat cho DUNG join nay (khong doi trai/phai)."""
        left = self._build(node.left)
        right = self._build(node.right)

        parts = ([node.condition] if node.condition else []) + residual
        condition = self._conjunction(parts)
        out_card = left.est_cardinality * right.est_cardinality * self._selectivity(node.condition)
        for p in residual:
            out_card *= self._selectivity(p)
        # Nested loop: dung duoc cho moi kieu; giu order ve trai (outer).
        cost, card, width = self.cost.nested_loop(left, right, out_card)
        best = PhysicalNestedJoin(cost, card, width, left.order, left, right, condition)
        
        # Hash / merge chi khi co equi-join.
        equi = self._equi_key(condition, node.left, node.right)
        if equi is None:
            return best # nếu không có equi key thì chỉ thực hiện được nestted join
        left_key, right_key = equi

        cost, card, width = self.cost.hash_join(left, right, out_card)
        hash_join = PhysicalHashJoin(cost, card, width, (), left, right, condition)
        if hash_join.est_cost < best.est_cost:
            best = hash_join

        # Merge: dam bao hai input sorted theo khoa join (tai dung order hoac boc Sort).
        left_sorted = self._ensure_order(left, left_key)
        right_sorted = self._ensure_order(right, right_key)
        cost, card, width = self.cost.merge_join(left_sorted, right_sorted, out_card)
        merge_join = PhysicalMergeJoin(
            cost, card, width, (left_key,), left_sorted, right_sorted, condition
        )
        if merge_join.est_cost < best.est_cost:
            best = merge_join
        return best

    def _ensure_order(self, plan: PhysicalPlan, key: tuple[int, int]) -> PhysicalPlan:
        """plan sorted theo key roi thi dung nguyen; chua thi boc Sort (enforcer)."""
        if len(plan.order) > 0 and plan.order[0] == key:
            return plan
        cost, card, width = self.cost.sort(plan)
        return PhysicalSort(cost, card, width, (key,), plan, (key,))

    # ============================ selectivity ============================
    def _selectivity(self, pred) -> float:
        """Uoc luong ti le dong song sot. None -> 1.0 (khong loc)."""
        if pred is None: # không có điều kiện lọc
            return 1.0
        if isinstance(pred, BoundBinaryExp) and pred.op == "AND":
            # nhân selectivity 2 vế
            return self._selectivity(pred.left) * self._selectivity(pred.right) 
        if isinstance(pred, BoundBinaryExp) and pred.op == "=":
            left, right = pred.left, pred.right
            # col = col  (equi-join)  -> 1 / max(V)
            if isinstance(left, BoundColumnsRef) and isinstance(right, BoundColumnsRef):
                va = self.catalog.distinct_values(left.col_info.table_id, left.name)
                vb = self.catalog.distinct_values(right.col_info.table_id, right.name)
                return 1.0 / max(va or 1, vb or 1, 1)
            # col = literal  -> 1 / V
            col = left if isinstance(left, BoundColumnsRef) else right
            if isinstance(col, BoundColumnsRef):
                v = self.catalog.distinct_values(col.col_info.table_id, col.name)
                return 1.0 / (v or 1)
        return 1.0 / 3.0   # xấp xỉ các phép so sánh khác phép = , giả định filter còn 1/3                                  

    def _indexable_column(self, pred, table_id):
        """Tra ColsInfo neu pred la `cot = hang` tren bang nay (dung duoc index), else None."""
        if isinstance(pred, BoundBinaryExp) and pred.op == "=":
            for a, b in ((pred.left, pred.right), (pred.right, pred.left)):
                if (
                    isinstance(a, BoundColumnsRef)
                    and isinstance(b, BoundLiteral)
                    and a.col_info.table_id == table_id
                ):
                    return a.col_info
        return None

    # ============================ helpers ============================
    def _equi_key(self, condition, left_node, right_node) -> tuple[tuple[int,int],tuple[int,int]] | None:
        """Tra (khoa_trai, khoa_phai) cua equi-join noi hai nhanh, hoac None."""
        if condition is None:
            return None
        left_extract_table_id_columnsref = self._extract_table_id_operator(left_node)
        right_extract_table_id_columnsref = self._extract_table_id_operator(right_node)
        for c in self._split_predicate(condition):
            if (
                isinstance(c, BoundBinaryExp)
                and c.op == "="
                and isinstance(c.left, BoundColumnsRef)
                and isinstance(c.right, BoundColumnsRef)
            ):
                lt, rt = c.left.col_info.table_id, c.right.col_info.table_id
                if lt in left_extract_table_id_columnsref and rt in right_extract_table_id_columnsref:
                    return (lt, c.left.col_info.id), (rt, c.right.col_info.id)
                if rt in left_extract_table_id_columnsref and lt in right_extract_table_id_columnsref:
                    return (rt, c.right.col_info.id), (lt, c.left.col_info.id)
        return None

    def _extract_table_id_operator(self, node) -> set:
        """Tap table_id xuat hien trong mot nhanh logical."""
        if isinstance(node, LogicalScan):
            return {node.table.table_info.table_id}
        if isinstance(node, LogicalJoin):
            return self._extract_table_id_operator(
                node.left
            ) | self._extract_table_id_operator(node.right)
        child = getattr(node, "child", None)
        if child is not None:
            return self._extract_table_id_operator(child)
        return set()

    def _extract_table_id_columnsref(self, exp) -> set:
        """Tap table_id ma mot bieu thuc dung toi."""
        if isinstance(exp, BoundColumnsRef):
            return {exp.col_info.table_id}
        if isinstance(exp, BoundBinaryExp):
            return self._extract_table_id_columnsref(
                exp.left
            ) | self._extract_table_id_columnsref(exp.right)
        return set()

    def _split_predicate(self, pred) -> list[BoundExp]:
        """Tach chuoi AND thanh cac menh de rieng ([pred] neu khong phai AND)."""
        if isinstance(pred, BoundBinaryExp) and pred.op == "AND":
            return self._split_predicate(pred.left) + self._split_predicate(pred.right)
        return [pred]

    def _conjunction(self, preds) -> BoundExp | None:
        """Gop nhieu menh de thanh mot chuoi AND (None neu rong)."""
        if not preds:
            return None
        result = preds[0]
        for p in preds[1:]:
            result = BoundBinaryExp(data_type="bool", op="AND", left=result, right=p)
        return result


# ============================================================================
# VI DU TU CHUA - chay:  python -m src.parser.physical_optimizer
# Dung logical plan bang TAY (khong qua lexer/parser/binder) de thay ro INPUT
# ma optimizer nhan, roi xem OUTPUT no chon.
# ============================================================================
if __name__ == "__main__":
    from src.common.interface import (
        ColsInfo,
        ColsStatistic,
        SangCataLogReader,
        TableInfo,
        TableStatistic,
    )
    from src.parser.boundnode import BoundTableRef

    # ----- 1. Schema: users(uid, age), orders(oid, buyer) -----
    users_cols = [
        ColsInfo(id=1, table_id=1, feature="uid", column_type="int", nullable=False),
        ColsInfo(id=2, table_id=1, feature="age", column_type="int", nullable=False),
    ]
    orders_cols = [
        ColsInfo(id=1, table_id=2, feature="oid",   column_type="int", nullable=False),
        ColsInfo(id=2, table_id=2, feature="buyer", column_type="int", nullable=False),
    ]
    users_info = TableInfo(table_id=1, columns=users_cols, primary_key="uid")
    orders_info = TableInfo(table_id=2, columns=orders_cols, primary_key="oid")

    # ----- 2. Statistics + catalog (uid CO index) -----
    catalog = SangCataLogReader(
        db_schema={"tables": {"users": users_info, "orders": orders_info}},
        stats={
            1: TableStatistic(1, num_rows=20000, indexed_cols=frozenset({1}),   # index tren uid
               cols=[ColsStatistic(V=20000, col_id=1, col_name="uid"),
                     ColsStatistic(V=80,    col_id=2, col_name="age")]),
            2: TableStatistic(2, num_rows=20000, indexed_cols=frozenset({2}),
               cols=[ColsStatistic(V=20000, col_id=1, col_name="oid"),
                     ColsStatistic(V=10000, col_id=2, col_name="buyer")]),
        },
    )

    # ----- 3. Dung LOGICAL PLAN bang tay -----
    #   SELECT users.uid, orders.oid
    #   FROM users JOIN orders ON users.uid = orders.buyer
    #   WHERE users.uid = 5
    uid_ref   = BoundColumnsRef("int", "uid",   users_cols[0])   # users.uid
    buyer_ref = BoundColumnsRef("int", "buyer", orders_cols[1])  # orders.buyer
    oid_ref   = BoundColumnsRef("int", "oid",   orders_cols[0])  # orders.oid

    join_cond = BoundBinaryExp("bool", "=", uid_ref, buyer_ref)  # users.uid = orders.buyer
    where_cond = BoundBinaryExp("bool", "=", uid_ref, BoundLiteral("int", 5))  # users.uid = 5
    # temp = LogicalFilter(predicate = BoundBinaryExp("bool", "=", uid_ref, BoundLiteral("int", 7)), child = LogicalScan(BoundTableRef("users", users_info)))
    
    logical = LogicalProjection(
        columns=[uid_ref, oid_ref],
        child=LogicalFilter(
            predicate=where_cond,
            child=LogicalJoin(
                left=LogicalScan(BoundTableRef("users", users_info)),
                # left=temp,
                right=LogicalScan(BoundTableRef("orders", orders_info)),
                condition=join_cond,
                type="INNER",
            ),
        ),
    )

    # # ----- 4. Chay optimizer + in ket qua -----
    # def show(plan: PhysicalPlan, indent: int = 0) -> None:
    #     print("    " * indent + f"{plan.typ:<12} cost={plan.est_cost:>7.0f}  "
    #           f"card={plan.est_cardinality:>7.0f}  order={plan.order}")
    #     for attr in ("left", "right", "child"):
    #         c = getattr(plan, attr, None)
    #         if isinstance(c, PhysicalPlan):
    #             show(c, indent + 1)

    physical = PhysicalOptimizer(catalog).optimize(logical)

    print("Logical:  Projection -> Filter(uid=5) -> Join(users, orders)")
    print("Physical:")
    print(physical)
    # Ky vong theo tung buoc:
    #   - Scan users: WHERE uid=5 day xuong -> card 20000 -> ~1; uid co index -> INDEX scan.
    #   - Scan orders: khong predicate -> SEQUENTIAL scan, card 20000.
    #   - Join: users chi ~1 dong -> NESTED LOOP re nhat (hash/merge deu dat hon).
