"""
Physical optimizer kieu Selinger (System R), left-deep, "fused".

Nhan mot logical plan, tra ve physical plan RE NHAT theo cost. "Fused" nghia la
mot lan quy hoach dong (DP) DONG THOI quyet dinh:
  - thu tu join (join order),
  - toan tu vat ly cho moi join (nested / hash / merge),
  - access path cho moi bang (sequential / index scan).

Diem cot loi: theo doi INTERESTING ORDER. State DP khong phai "moi tap bang ->
mot plan re nhat" ma "moi (tap bang, order) -> mot plan re nhat". Nho vay mot
plan dat hon nhung cho ra output DA sorted khong bi vut di - no co the lam merge
join tang tren / ORDER BY cuoi re di. Xem _keep_cheapest va _ensure_order.

Gioi han hien tai (xem docs/PIPELINE.md): chi INNER join, chua predicate
pushdown, chua ORDER BY cuoi, order 1 cot, selectivity xap xi.
"""

from dataclasses import dataclass
from itertools import combinations

from src.common.cost_model import CostModel
from src.common.interface import ColsInfo, ICataLogReader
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
from src.parser.planner import (
    LogicalFilter,
    LogicalJoin,
    LogicalOperator,
    LogicalProjection,
    LogicalScan,
)

# Mot order = chuoi cot (table_id, col_id) theo dung thu tu sort. () = khong order.
Order = tuple[tuple[int, int], ...]


@dataclass
class Leaf:
    """Mot la cua bai toan DP = mot bang goc."""

    index: int              # chi so trong subset DP (0..n-1), KHONG phai table_id
    table_id: int
    cardinality: float      # so dong sau filter (base cardinality)
    width: float            # bytes/dong
    columns: list[ColsInfo] # de biet cot nao co index / la khoa join


class PhysicalOptimizer:
    def __init__(self, catalog: ICataLogReader):
        self.catalog = catalog
        self.cost = CostModel(catalog)

    def optimize(self, plan: LogicalOperator) -> PhysicalPlan:
        """Bien logical plan thanh physical plan re nhat."""
        # Projection: chua co PhysicalProjection -> tam bo qua (chua doi cost/card).
        if isinstance(plan, LogicalProjection):
            return self.optimize(plan.child)

        # Filter (WHERE): boc PhysicalFilter len tren ket qua con.
        # (Chua predicate pushdown -> chua giam so dong vao join.)
        if isinstance(plan, LogicalFilter):
            child = self.optimize(plan.child)
            selectivity = self._filter_selectivity(plan.predicate)
            return PhysicalFilter(
                est_cost=child.est_cost,                       # loc tren luong ra, ~ khong them I/O
                est_cardinality=child.est_cardinality * selectivity,
                est_width=child.est_width,
                order=child.order,                             # filter GIU order
                child=child,
                predicate=plan.predicate,
            )

        # Join: gom la + dieu kien roi chay DP.
        if isinstance(plan, LogicalJoin):
            leaves: list[Leaf] = []
            predicates: list[BoundExp] = []
            self._collect(plan, leaves, predicates)
            return self._dynamic_programming(leaves, predicates)

        # Mot bang don: chi can chon access path re nhat.
        leaf = self._make_leaf(plan, 0)
        return self._cheapest(self._access_paths(leaf, set()))

    def _access_paths(self, leaf: Leaf, join_keys: set) -> dict[Order, PhysicalPlan]:
        """Sinh cac cach doc mot bang, gom theo {order -> plan re nhat}."""
        bucket: dict[Order, PhysicalPlan] = {}

        # Sequential scan: luon co, khong order.
        cost, cardinality, width = self.cost.seq_scan(leaf.table_id)
        self._keep_cheapest(
            bucket,
            PhysicalSequentialScan(cost, leaf.cardinality, width, (), leaf.table_id),
        )

        # Index scan: CHI sinh cho cot vua co index vua la khoa join. Cot nhu vay
        # cho ra access path DA sorted -> co the phuc vu merge join. Han che sinh
        # o day chinh la cach hien thuc "interesting order" gon nhat: order xuat
        # hien trong DP luon la order dang gia (khoa join) hoac ().
        for col in leaf.columns:
            col_key = (col.table_id, col.id)
            if col_key in join_keys and self.catalog.check_index(leaf.table_id, col.id):
                cost, cardinality, width = self.cost.index_scan(leaf.table_id, 1.0)
                self._keep_cheapest(
                    bucket,
                    PhysicalIndexScan(cost, leaf.cardinality, width, (col_key,), leaf.table_id),
                )
        return bucket

    def _dynamic_programming(
        self, leaves: list[Leaf], predicates: list[BoundExp]
    ) -> PhysicalPlan:
        """DP left-deep: xay plan cho tap bang lon tu tap nho hon.

        dp[tap_bang][order] = plan re nhat cho tap bang do voi output theo order do.
        """
        n = len(leaves)
        join_keys = self._interesting_join_keys(predicates)

        dp: dict[frozenset[int], dict[Order, PhysicalPlan]] = {}

        # Base: moi bang don -> cac access path.
        for leaf in leaves:
            dp[frozenset([leaf.index])] = self._access_paths(leaf, join_keys)

        # Quy nap theo kich thuoc tap bang.
        for size in range(2, n + 1):
            for subset in combinations(range(n), size):
                group = frozenset(subset)
                bucket: dict[Order, PhysicalPlan] = {}

                # Left-deep: ve PHAI luon la mot bang don `r`, ve trai la phan con lai.
                for r in subset:
                    left_group = group - frozenset([r])
                    left_plans = dp.get(left_group)
                    right_plans = dp.get(frozenset([r]))
                    if not left_plans or not right_plans:
                        continue

                    left_tables = self._table_ids(left_group, leaves)
                    right_table = {leaves[r].table_id}
                    conds = self._connecting_predicates(left_tables, right_table, predicates)
                    out_card = self._join_cardinality(left_plans, right_plans, conds)
                    equi = self._equi_join_key(conds, left_tables, right_table)

                    # Thu moi cap (plan trai, plan phai) x moi thuat toan join.
                    for left_plan in left_plans.values():
                        for right_plan in right_plans.values():
                            for cand in self._join_candidates(
                                left_plan, right_plan, out_card, equi, conds
                            ):
                                self._keep_cheapest(bucket, cand)

                if bucket:
                    dp[group] = bucket

        return self._cheapest(dp[frozenset(range(n))])

    def _join_candidates(
        self,
        left_plan: PhysicalPlan,
        right_plan: PhysicalPlan,
        out_card: float,
        equi: tuple[tuple[int, int], tuple[int, int]] | None,
        conds: list[BoundExp],
    ) -> list[PhysicalPlan]:
        """Sinh cac plan join cho mot cap subplan; gan cost + order + dieu kien."""
        candidates: list[PhysicalPlan] = []
        condition = self._conjunction(conds)   # toan bo dieu kien noi (equi + residual)

        # Nested loop: dung duoc cho moi kieu; giu order cua ve trai (outer).
        cost, card, width = self.cost.nested_loop(left_plan, right_plan, out_card)
        candidates.append(
            PhysicalNestedJoin(cost, card, width, left_plan.order, left_plan, right_plan, condition)
        )

        # Hash / merge chi ap dung khi co equi-join.
        if equi is None:
            return candidates
        left_key, right_key = equi

        # Hash join: pha order.
        cost, card, width = self.cost.hash_join(left_plan, right_plan, out_card)
        candidates.append(
            PhysicalHashJoin(cost, card, width, (), left_plan, right_plan, condition)
        )

        # Merge join: can hai input sorted theo khoa join. _ensure_order tai dung
        # order san co (index scan / merge truoc) hoac boc Sort. Output giu order khoa join.
        left_sorted = self._ensure_order(left_plan, left_key)
        right_sorted = self._ensure_order(right_plan, right_key)
        cost, card, width = self.cost.merge_join(left_sorted, right_sorted, out_card)
        candidates.append(
            PhysicalMergeJoin(cost, card, width, (left_key,), left_sorted, right_sorted, condition)
        )
        return candidates

    def _ensure_order(self, plan: PhysicalPlan, key: tuple[int, int]) -> PhysicalPlan:
        """Dam bao `plan` sorted theo `key`: da dung thi tra nguyen, chua thi boc Sort."""
        if plan.order[:1] == (key,):
            return plan
        cost, card, width = self.cost.sort(plan)
        return PhysicalSort(cost, card, width, (key,), plan, (key,))

    def _keep_cheapest(self, bucket: dict[Order, PhysicalPlan], plan: PhysicalPlan) -> None:
        """Giu plan re nhat CHO MOI order rieng.

        Khong so cost giua cac order khac nhau -> khong vut nham plan sorted (von
        co "gia tri tiem tang" cho cac buoc sau). Day la luat prune cua Selinger.
        """
        current = bucket.get(plan.order)
        if current is None or plan.est_cost < current.est_cost:
            bucket[plan.order] = plan

    def _cheapest(self, bucket: dict[Order, PhysicalPlan]) -> PhysicalPlan:
        """Plan re nhat trong mot nhom (bo qua order)."""
        return min(bucket.values(), key=lambda p: p.est_cost)

    def _join_cardinality(self, left_plans, right_plans, conds) -> float:
        """card ra = card_trai * card_phai * tich(selectivity cac dieu kien noi)."""
        left_card = next(iter(left_plans.values())).est_cardinality
        right_card = next(iter(right_plans.values())).est_cardinality
        selectivity = 1.0
        for c in conds:
            selectivity *= self._join_selectivity(c)
        return left_card * right_card * selectivity

    def _join_selectivity(self, cond: BoundExp) -> float:
        """Equi-join `a = b`: 1/max(V(a), V(b)); dieu kien khac: 1/3 (xap xi)."""
        if (
            isinstance(cond, BoundBinaryExp)
            and cond.op == "="
            and isinstance(cond.left, BoundColumnsRef)
            and isinstance(cond.right, BoundColumnsRef)
        ):
            va = self.catalog.distinct_values(cond.left.col_info.table_id, cond.left.name)
            vb = self.catalog.distinct_values(cond.right.col_info.table_id, cond.right.name)
            return 1.0 / max(va or 1, vb or 1, 1)
        return 1.0 / 3.0

    def _filter_selectivity(self, pred: BoundExp) -> float:
        """WHERE `col = literal`: 1/V; con lai: 1/3 (xap xi)."""
        if (
            isinstance(pred, BoundBinaryExp)
            and pred.op == "="
            and isinstance(pred.left, BoundColumnsRef)
            and isinstance(pred.right, BoundLiteral)
        ):
            v = self.catalog.distinct_values(pred.left.col_info.table_id, pred.left.name)
            return 1.0 / (v or 1)
        return 1.0 / 3.0

    def _collect(self, node, leaves: list[Leaf], predicates: list[BoundExp]) -> None:
        """Duyet cay INNER join -> gom la (leaves) + dieu kien ON (predicates)."""
        if isinstance(node, LogicalJoin):
            if node.condition is not None:
                predicates.append(node.condition)
            self._collect(node.left, leaves, predicates)
            self._collect(node.right, leaves, predicates)
        else:
            leaves.append(self._make_leaf(node, len(leaves)))

    def _make_leaf(self, node, index: int) -> Leaf:
        scan = self._find_scan(node)
        info = scan.table.table_info
        return Leaf(
            index=index,
            table_id=info.table_id,
            cardinality=self._base_cardinality(node),
            width=self.catalog.tuple_size(info.table_id),
            columns=info.columns,
        )

    def _find_scan(self, node) -> LogicalScan:
        """Di xuong qua Filter... toi LogicalScan cua la."""
        while not isinstance(node, LogicalScan):
            node = node.child
        return node

    def _base_cardinality(self, node) -> float:
        """So dong goc cua la (Filter -> xap xi chia 3)."""
        if isinstance(node, LogicalScan):
            return float(self.catalog.row_count(node.table.table_info.table_id))
        if isinstance(node, LogicalFilter):
            return self._base_cardinality(node.child) / 3.0
        return self._base_cardinality(node.child)

    def _interesting_join_keys(self, predicates: list[BoundExp]) -> set:
        """Tap cot xuat hien trong equi-join = tap order "dang gia" can theo doi."""
        keys = set()
        for p in predicates:
            if (
                isinstance(p, BoundBinaryExp)
                and p.op == "="
                and isinstance(p.left, BoundColumnsRef)
                and isinstance(p.right, BoundColumnsRef)
            ):
                keys.add(_col_key(p.left))
                keys.add(_col_key(p.right))
        return keys

    def _equi_join_key(self, conds, left_tables, right_tables):
        """Tra (khoa_trai, khoa_phai) cua equi-join noi trai<->phai, hoac None."""
        for c in conds:
            if (
                isinstance(c, BoundBinaryExp)
                and c.op == "="
                and isinstance(c.left, BoundColumnsRef)
                and isinstance(c.right, BoundColumnsRef)
            ):
                lt, rt = c.left.col_info.table_id, c.right.col_info.table_id
                if lt in left_tables and rt in right_tables:
                    return _col_key(c.left), _col_key(c.right)
                if rt in left_tables and lt in right_tables:
                    return _col_key(c.right), _col_key(c.left)
        return None

    def _connecting_predicates(self, left_tables, right_table, predicates) -> list[BoundExp]:
        """Dieu kien noi giua left_tables va bang phai (canh join giua hai phia)."""
        available = left_tables | right_table
        out = []
        for p in predicates:
            tabs = self._predicate_tables(p)
            if (tabs & left_tables) and (tabs & right_table) and tabs <= available:
                out.append(p)
        return out

    def _predicate_tables(self, exp) -> set:
        """Tap table_id ma mot bieu thuc dung toi."""
        if isinstance(exp, BoundColumnsRef):
            return {exp.col_info.table_id}
        if isinstance(exp, BoundBinaryExp):
            return self._predicate_tables(exp.left) | self._predicate_tables(exp.right)
        return set()

    def _table_ids(self, group, leaves) -> set:
        """Subset chi so -> tap table_id."""
        return {leaves[i].table_id for i in group}

    def _conjunction(self, conds) -> BoundExp | None:
        """Gop nhieu dieu kien thanh mot chuoi AND (None neu rong)."""
        if not conds:
            return None
        result = conds[0]
        for c in conds[1:]:
            result = BoundBinaryExp(data_type="bool", op="AND", left=result, right=c)
        return result


def _col_key(ref: BoundColumnsRef) -> tuple[int, int]:
    """Khoa dinh danh mot cot: (table_id, col_id)."""
    return ref.col_info.table_id, ref.col_info.id
