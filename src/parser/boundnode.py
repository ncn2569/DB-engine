from dataclasses import dataclass
from typing import Any, Optional

from src.common.interface import ColsInfo, TableInfo


@dataclass
class BoundExp:
    data_type: str  # "int" | "float" | "str" | "bool" | ...


@dataclass
class BoundStmt:
    pass


# Literal & tham chieu cot
@dataclass
class BoundLiteral(BoundExp):
    value: Any


@dataclass
class BoundColumnsRef(BoundExp):
    name: str
    col_info: ColsInfo
    # correlate_depth = 0: cot cua scope hien tai.
    # > 0: cot cua scope cha (correlated subquery), so tang di len.
    correlate_depth: int = 0


@dataclass
class BoundStar(BoundExp):
    # '*' con lai sau binding, chu yeu cho COUNT(*).
    # (SELECT * thi binder thuong khai trien thanh list BoundColumnsRef,
    #  nen BoundStar chi thuc su can trong doi so cua aggregate.)
    data_type: str = "any"


@dataclass
class BoundBinaryExp(BoundExp):
    op: str
    left: BoundExp
    right: BoundExp


@dataclass
class BoundUnaryExp(BoundExp):
    op: str  # "NOT" (data_type="bool") | "-" (giu kieu so cua operand)
    operand: BoundExp


# Ham / aggregate
#   Grammar khong tach aggregate vs scalar (xem grammar.txt); binder moi
#   la noi quyet dinh dua theo TEN ham -> luu vao 'is_aggregate'.
#   Gop chung 1 class + co (thay vi 2 class rieng) cho khop quyet dinh do.
@dataclass
class BoundFunctionCall(BoundExp):
    name: str
    args: list[BoundExp]
    is_aggregate: bool = False  # binder xac dinh: COUNT/SUM/AVG/MIN/MAX...
    distinct: bool = False  # COUNT(DISTINCT x)


# Alias: cot/bieu thuc dat ten o SELECT (anh huong ten cot output).
#   (alias cua BANG duoc gan thang vao BoundTableRef/BoundDerivedTable ben duoi,
#    vi bang khong phai mot gia tri -> khong boc bang BoundExp.)
@dataclass
class BoundAlias(BoundExp):
    value: BoundExp
    alias: str


# Nguon bang (KHONG phai BoundExp)
@dataclass
class BoundTableRef:
    table_name: str
    table_info: TableInfo
    alias: str | None = None


@dataclass
class BoundJoin:
    left: Any  # BoundTableRef | BoundJoin | BoundDerivedTable
    right: Any  # BoundTableRef | BoundJoin | BoundDerivedTable
    condition: BoundExp | None = None
    type: str = "INNER"


# ORDER BY item (KHONG phai BoundExp)
@dataclass
class BoundOrderItem:
    expr: BoundExp
    direction: str = "ASC"  # "ASC" | "DESC"


# Cau lenh SELECT sau binding
#   group_by / order_by la LIST (mot query co the group/sort nhieu cot).
#   limit / offset la int (parser da tra ve int, xem SelectStmt trong AST).
@dataclass
class BoundSelectStmt(BoundStmt):
    table: Any  # BoundTableRef | BoundJoin | BoundDerivedTable
    columns: list[BoundExp]
    where: Optional[BoundExp] = None
    distinct: bool = False
    group_by: Optional[list[BoundExp]] = None
    having: Optional[BoundExp] = None
    order_by: Optional[list[BoundOrderItem]] = None
    limit: Optional[int] = None
    offset: Optional[int] = None


@dataclass
class BoundDerivedTable:
    # subquery dung lam nguon FROM (derived table). Bat buoc co alias.
    # table_info: schema suy ra tu cot output cua subquery (binder dung
    # de dua vao scope) -- co the None cho toi khi binder tinh xong.
    subquery: BoundSelectStmt
    alias: str
    table_info: TableInfo | None = None


# Scalar subquery dung trong bieu thuc (IS mot BoundExp)
#   data_type = kieu cua cot duy nhat ma subquery tra ve.
@dataclass
class BoundSubquery(BoundExp):
    query: BoundSelectStmt


if __name__ == "__main__":
    #   SELECT name FROM users
    #   WHERE age < (SELECT max_age FROM limits WHERE limits.region = users.city)
    ncn = BoundSelectStmt(
        table=BoundTableRef(
            table_name="users",
            table_info=TableInfo(
                table_id=1,
                columns=[
                    ColsInfo(
                        id=1,
                        table_id=1,
                        feature="name",
                        column_type="str",
                        nullable=True,
                    ),
                    ColsInfo(
                        id=2,
                        table_id=1,
                        feature="city",
                        column_type="str",
                        nullable=True,
                    ),
                    ColsInfo(
                        id=3,
                        table_id=1,
                        feature="age",
                        column_type="int",
                        nullable=True,
                    ),
                ],
                primary_key=None,
            ),
        ),
        columns=[
            BoundColumnsRef(
                data_type="str",
                name="name",
                col_info=ColsInfo(
                    id=1, table_id=1, feature="name", column_type="str", nullable=True
                ),
            )
        ],
        where=BoundBinaryExp(
            data_type="bool",
            op="<",
            left=BoundColumnsRef(
                data_type="int",
                name="age",
                col_info=ColsInfo(
                    id=3, table_id=1, feature="age", column_type="int", nullable=True
                ),
            ),
            right=BoundSubquery(
                data_type="int",
                query=BoundSelectStmt(
                    table=BoundTableRef(
                        table_name="limits",
                        table_info=TableInfo(
                            table_id=2,
                            columns=[
                                ColsInfo(
                                    id=1,
                                    table_id=2,
                                    feature="region",
                                    column_type="str",
                                    nullable=True,
                                ),
                                ColsInfo(
                                    id=2,
                                    table_id=2,
                                    feature="max_age",
                                    column_type="int",
                                    nullable=True,
                                ),
                            ],
                            primary_key=None,
                        ),
                    ),
                    columns=[
                        BoundColumnsRef(
                            data_type="int",
                            name="max_age",
                            col_info=ColsInfo(
                                id=2,
                                table_id=2,
                                feature="max_age",
                                column_type="int",
                                nullable=True,
                            ),
                        )
                    ],
                    where=BoundBinaryExp(
                        data_type="bool",
                        op="=",
                        left=BoundColumnsRef(
                            data_type="str",
                            name="region",
                            col_info=ColsInfo(
                                id=1,
                                table_id=2,
                                feature="region",
                                column_type="str",
                                nullable=True,
                            ),
                            correlate_depth=0,
                        ),
                        right=BoundColumnsRef(
                            data_type="str",
                            name="city",
                            col_info=ColsInfo(
                                id=2,
                                table_id=1,
                                feature="city",
                                column_type="str",
                                nullable=True,
                            ),
                            correlate_depth=1,
                        ),
                    ),
                ),
            ),
        ),
    )
    print(ncn)
