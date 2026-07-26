"""
Nhan thong ke (qua catalog) + cac subplan con, tra ve bo ba:
    (est_cost, est_cardinality, est_width)
Thuan metadata, khong dung du lieu that.

Hai nguyen tac xuyen suot:
  1. Cost do bang BLOCK I/O. Muon so sanh cac operator thi phai cung don vi;
     block cua ket qua trung gian suy tu (cardinality * width) -> _blocks().
  2. Cost la TICH LUY: cost(node) = cost(cac con) + cost cuc bo cua node.
     Nho vay DP so sanh tong cost ca subplan, khong so cost le tung node.

Cong thuc la mo hinh xap xi (giao trinh Silberschatz), du de so sanh tuong doi
giua cac plan, khong phai du doan thoi gian that. Nhieu cho da don gian hoa
(bo overhead hash, bo tham so buffer khi sort, index scan chua xet clustered).
"""

import math

from src.common.interface import BLOCK_SIZE, ICataLogReader
from src.parser.physicalnode import PhysicalPlan


class CostModel:
    def __init__(self, catalog: ICataLogReader):
        self.catalog = catalog

    # --------- Access paths (la) ---------
    def seq_scan(self, table_id: int) -> tuple[float, float, float]:
        """Quet tuan tu: doc het moi block -> cost = b."""
        num_rows = self.catalog.row_count(table_id)
        width = self.catalog.tuple_size(table_id)
        cost = self.catalog.block_count(table_id)
        return cost, num_rows, width

    def index_scan(self, table_id: int, selectivity: float) -> tuple[float, float, float]:
        """Index scan: chi doc phan khop predicate -> cost = ceil(b * selectivity)."""
        num_rows = self.catalog.row_count(table_id)
        width = self.catalog.tuple_size(table_id)
        block = self.catalog.block_count(table_id)
        cost = max(1, math.ceil(block * selectivity))
        return cost, num_rows, width

    # --------- Joins (cost = con trai + con phai + cuc bo) ---------
    def nested_loop(
        self, left: PhysicalPlan, right: PhysicalPlan, out_cardinality: float
    ) -> tuple[float, float, float]:
        """Block nested loop: cuc bo = b_l + b_l * b_r."""
        b_left, b_right = self._blocks(left), self._blocks(right)
        cost = left.est_cost + right.est_cost + (b_left + b_left * b_right)
        return cost, out_cardinality, left.est_width + right.est_width

    def hash_join(
        self, left: PhysicalPlan, right: PhysicalPlan, out_cardinality: float
    ) -> tuple[float, float, float]:
        """Grace hash join (equi-join): cuc bo = 3 * (b_l + b_r)."""
        b_left, b_right = self._blocks(left), self._blocks(right)
        cost = left.est_cost + right.est_cost + 3 * (b_left + b_right)
        return cost, out_cardinality, left.est_width + right.est_width

    def merge_join(
        self, left: PhysicalPlan, right: PhysicalPlan, out_cardinality: float
    ) -> tuple[float, float, float]:
        """Merge join: cuc bo = b_l + b_r. GIA DINH input da sorted.

        Cost sort (neu can) do node PhysicalSort ganh rieng, khong tinh o day.
        """
        b_left, b_right = self._blocks(left), self._blocks(right)
        cost = left.est_cost + right.est_cost + (b_left + b_right)
        return cost, out_cardinality, left.est_width + right.est_width

    # --------- Enforcer ---------
    def sort(self, child: PhysicalPlan) -> tuple[float, float, float]:
        """External merge sort (don gian hoa): cuc bo = 2 * b * log2(b)."""
        block = self._blocks(child)
        cost = child.est_cost + 2 * block * max(1, math.ceil(math.log2(max(block, 2))))
        return cost, child.est_cardinality, child.est_width

    # --------- helper ---------
    def _blocks(self, plan: PhysicalPlan) -> float:
        """Quy về blocks - đơn vị chung để đo cost I/O chính xác
        Bang goc va ket qua trung gian dung chung cong thuc: b = ceil(card * width / BLOCK).
        Day la ly do PhysicalPlan phai luu est_width.
        """
        return max(1, math.ceil(plan.est_cardinality * plan.est_width / BLOCK_SIZE))
