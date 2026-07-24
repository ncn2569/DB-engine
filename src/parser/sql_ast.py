from typing import Optional
from dataclasses import dataclass

@dataclass
class Exp:
    pass

@dataclass
class Stmt:
    pass

@dataclass
class Identifier(Exp):
    value: str
    table: str | None = None  # qualifier cho dang table.col; None neu cot tron

@dataclass
class Number(Exp):
    value: str

@dataclass
class String(Exp):
    value: str

@dataclass
class Bool(Exp):
    value: str

@dataclass
class Star(Exp):
    pass

@dataclass
class BinaryExp(Exp):
    op: str
    left: Exp
    right: Exp

@dataclass
class UnaryExp(Exp):
    op: str          # "NOT" hoac "-"
    operand: Exp

@dataclass
class FuncCall(Exp):
    name: str
    args: list[Exp]
    distinct: bool = False   # True cho COUNT(DISTINCT x); aggregate do binder quyet

@dataclass
class Alias(Exp):
    value: Exp       # bieu thuc / bang / subquery duoc dat ten
    alias: str

@dataclass
class OrderItem:
    expr: Exp
    direction: str = "ASC"   # "ASC" | "DESC"

@dataclass
class TableRef:
    table_name: str

@dataclass
class JoinExp(Exp):
    left: Exp
    right: Exp
    condition: Exp
    type: str = "INNER"


@dataclass
class ColumnsRef(Exp):
    column_name: str


@dataclass
class SelectStmt(Stmt):
    table: Exp
    columns: list[Exp]
    where: Optional[Exp] = None
    distinct: bool = False
    group_by: Optional[list[Exp]] = None
    having: Optional[Exp] = None
    order_by: Optional[list[OrderItem]] = None
    limit: Optional[int] = None
    offset: Optional[int] = None

@dataclass
class Subquery(Exp):
    select: SelectStmt   # boc SelectStmt de dung nhu mot Exp
