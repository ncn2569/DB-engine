"""
Catalog + Statistics:
    n      = row_count(table)         so dong cua bang
    l      = tuple_size(table)        bytes mot dong = sum(size cac cot)
    f      = BLOCK_SIZE // l          blocking factor: so dong / block
    b      = block_count(table)       = ceil(n / f), so block de doc het bang
    V(A,r) = distinct_values(t, col)  so gia tri phan biet -> selectivity
"""

import math
from dataclasses import dataclass
from typing import Protocol

# Kich thuoc mot block dia (bytes). Moi cong thuc cost quy ve don vi block.
BLOCK_SIZE = 4096

# Map kieu cot -> so bytes, de tinh `l` (kich thuoc mot dong).
TYPE_SIZE = {
    "int": 4,
    "bigint": 8,
    "float": 8,
    "bool": 1,
    "varchar": 8 # làm tạm trước
}


# ============================ STATISTICS ============================

@dataclass(frozen=True)
class ColsStatistic:
    """Thong ke mot cot."""

    V: int            # V(A,r): so gia tri phan biet -> selectivity = 1/V
    col_id: int
    col_name: str


@dataclass(frozen=True)
class TableStatistic:
    """Thong ke mot bang."""

    table_id: int
    num_rows: int                            # n: so DONG (khong phai so cot!)
    cols: list[ColsStatistic]
    indexed_cols: frozenset[int] = frozenset()  # tap col_id co index -> cho phep Index scan


# ============================ SCHEMA ============================

@dataclass(frozen=True)
class ColsInfo:
    """Mo ta mot cot trong schema (catalog)."""

    id: int
    table_id: int
    feature: str        # ten cot (binder phan giai theo truong nay)
    column_type: str    # "int" | "bool" | "varchar" | ... -> tra TYPE_SIZE ra bytes
    nullable: bool


@dataclass(frozen=True)
class TableInfo:
    """Mo ta mot bang trong schema."""

    table_id: int
    columns: list[ColsInfo]
    primary_key: str


# ============================ CATALOG INTERFACE ============================

class ICataLogReader(Protocol):
    """Giao dien doc catalog. Binder dung phan schema, optimizer dung phan stats."""

    def table_exist(self, table_name: str) -> bool: ...

    def get_table_info(self, table_name: str) -> TableInfo: ...

    def get_columns(self, table_name: str) -> list[ColsInfo]: ...

    def row_count(self, table_id: int) -> int:
        """n: so dong cua bang."""
        ...

    def distinct_values(self, table_id: int, column_name: str) -> int:
        """V(A,r): so gia tri phan biet cua cot -> selectivity join = 1/max(V)."""
        ...

    def check_index(self, table_id: int, column_id: int) -> bool:
        """Cot co index khong -> quyet dinh co sinh Index scan (access path sorted) hay khong."""
        ...

    def tuple_size(self, table_id: int) -> int:
        """l: bytes mot dong = sum(col_size cac cot)."""
        ...

    def block_count(self, table_id: int) -> int:
        """b = ceil(n / f), voi f = BLOCK_SIZE // l."""
        ...


class SangCataLogReader(ICataLogReader):
    """Catalog mock tren dict (chua co storage layer that).

    db_schema: {"tables": {ten_bang: TableInfo}}
    stats:     {table_id: TableStatistic}
    """

    def __init__(
        self, db_schema: dict[str, TableInfo], stats: dict[int, TableStatistic]
    ):
        self.db_schema = db_schema
        self.stats = stats

        # Index nguoc table_id -> TableInfo: cost model tra cuu bang id, con
        # schema thi key theo ten bang. Dung mot lan luc khoi tao.
        tables = db_schema.get("tables", {})
        self._by_id = {info.table_id: info for info in tables.values()}

    # ---- phan schema (binder dung) ----
    def table_exist(self, table_name: str) -> bool:
        return table_name in self.db_schema.get("tables", {})

    def get_table_info(self, table_name: str) -> TableInfo:
        return self.db_schema.get("tables", {}).get(table_name)

    def get_columns(self, table_name: str) -> list[ColsInfo]:
        table = self.get_table_info(table_name)
        return table.columns if table else []

    # ---- phan statistics (optimizer dung) ----
    def row_count(self, table_id: int) -> int:
        """n: so dong cua bang."""
        return self.stats.get(table_id).num_rows

    def distinct_values(self, table_id: int, column_name: str) -> int | None:
        """V(A,r): so gia tri phan biet cua cot."""
        for c in self.stats.get(table_id).cols:
            if c.col_name == column_name:
                return c.V
        return None

    def check_index(self, table_id: int, column_id: int) -> bool:
        stat = self.stats.get(table_id)

        table_info = self._by_id.get(table_id)
        table_pk = table_info.primary_key
        if stat is None or table_info is None:
            return False
            
        for c in table_info.columns:
            if table_pk == c.feature and column_id == c.id:
                return True # primary key thì đúng

        return stat is not None and column_id in stat.indexed_cols

    def tuple_size(self, table_id: int) -> int:
        """l: bytes mot dong = sum(col_size cac cot)."""
        table = self._by_id.get(table_id)
        if table is None:
            return 0
        return sum(col_size(c.column_type) for c in table.columns)

    def block_count(self, table_id: int) -> int:
        """b = ceil(n / f), f = BLOCK_SIZE // l."""
        row_size = self.tuple_size(table_id)
        if row_size <= 0:
            return 0
        # guard: neu mot dong lon hon 1 block thi f = 0 -> ep toi thieu 1
        f = max(BLOCK_SIZE // row_size, 1)
        return math.ceil(self.row_count(table_id) / f)


def col_size(column_type: str) -> int:
    """Size uoc luong cua mot cot theo bytes; kieu la thi mac dinh 4."""
    return TYPE_SIZE.get(column_type.lower().strip(), 4)
