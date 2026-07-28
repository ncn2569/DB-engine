"""
Physical plan nodes - cay ket qua cua physical optimizer.
  - uoc luong: est_cost / est_cardinality / est_width
  - physical property: `order` (output dang sort theo cot nao)
"""

from dataclasses import dataclass

from src.parser.boundnode import BoundExp


@dataclass
class PhysicalPlan:
    """Base cho moi node vat ly. Cac field uoc luong chay tu duoi len cay."""

    est_cost: float  # cost TICH LUY ca cay con (don vi: block I/O)
    est_cardinality: float  # so dong output uoc luong
    est_width: float  # bytes/dong output -> suy ra so block trung gian
    order: tuple[
        tuple[int, int], ...
    ]  # output dang sort theo chuoi cot; () = khong thu tu
    # ban đầu định để làm dp[{A,B}][((1,1),(1,2))] = plan rẻ nhất để giải quyết
    # join order nhưng hiện tại chưa có hỗ trợ nên để tạm để xét các cột đã sort.


# Cung mot bang nhung nhieu cach doc; khac nhau o cost va order sinh ra.


@dataclass
class PhysicalSequentialScan(PhysicalPlan):
    """Quet tuan tu ca bang (heap). Output KHONG co thu tu -> order = ()."""

    table_id: int
    predicate: BoundExp | None
    typ: str = "Sequential"


@dataclass
class PhysicalIndexScan(PhysicalPlan):
    """Doc theo index -> output DA sort theo khoa index (order "mien phi")."""

    table_id: int
    predicate: BoundExp | None
    typ: str = "Index"


# `condition` = toan bo dieu kien noi (equi + residual), executor se danh gia.


@dataclass
class PhysicalNestedJoin(PhysicalPlan):
    """Nested loop join. Giu nguyen thu tu cua ve TRAI (outer) -> order = left.order."""

    left: PhysicalPlan
    right: PhysicalPlan
    condition: BoundExp | None
    typ: str = "Nested Loop"


@dataclass
class PhysicalHashJoin(PhysicalPlan):
    """Hash join (equi-join). PHA moi thu tu -> order = ()."""

    left: PhysicalPlan
    right: PhysicalPlan
    condition: BoundExp | None
    typ: str = "Hash"


@dataclass
class PhysicalMergeJoin(PhysicalPlan):
    """Merge join. DOI hai input da sort theo khoa join; GIU order theo khoa do."""

    left: PhysicalPlan
    right: PhysicalPlan
    condition: BoundExp | None
    typ: str = "Merge"


@dataclass
class PhysicalSort(PhysicalPlan):
    """Enforcer: EP ra mot order khi khong access path/join nao cho san.

    Dung khi merge join can input sorted ma con chua co.
    output order = sort_key.
    """

    child: PhysicalPlan
    sort_key: tuple[tuple[int, int], ...]
    typ: str = "Sort"


@dataclass
class PhysicalFilter(PhysicalPlan):
    """Loc dong theo `predicate`. GIU nguyen order cua con (loc khong xao thu tu)."""

    child: PhysicalPlan
    predicate: BoundExp
    typ: str = "Filter"


@dataclass
class PhysicalProjection(PhysicalPlan):
    expression: list[BoundExp]
    child: PhysicalPlan
    typ: str = "Projection"
