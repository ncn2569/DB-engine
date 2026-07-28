from dataclasses import dataclass
from enum import Enum


class TokenType(Enum):
    # keywords
    SELECT = "SELECT"
    FROM = "FROM"
    WHERE = "WHERE"
    AS = "AS"
    JOIN = "JOIN"
    ON = "ON"
    AND = "AND"
    OR = "OR"
    NOT = "NOT"
    LIMIT = "LIMIT"
    OFFSET = "OFFSET"
    DISTINCT = "DISTINCT"
    GROUP = "GROUP"
    BY = "BY"
    HAVING = "HAVING"
    ORDER = "ORDER"
    ASC = "ASC"
    DESC = "DESC"

    # literals / identifiers
    IDENTIFIER = "IDENTIFIER"
    STRING = "STRING"
    NUMBER = "NUMBER"

    # comparison operators
    EQ = "="
    NEQ = "!="
    GT = ">"
    LT = "<"
    GTE = ">="
    LTE = "<="

    # arithmetic operators
    PLUS = "+"
    MINUS = "-"
    STAR = "*"
    SLASH = "/"

    # punctuation
    LP = "("
    RP = ")"
    COMMA = ","
    DOT = "."
    SEMICOLON = ";"

    EOF = "EOF"


@dataclass
class Token:
    type: TokenType
    value: str


KEYWORD = {
    "SELECT": TokenType.SELECT,
    "FROM": TokenType.FROM,
    "WHERE": TokenType.WHERE,
    "AS": TokenType.AS,
    "JOIN": TokenType.JOIN,
    "ON": TokenType.ON,
    "AND": TokenType.AND,
    "OR": TokenType.OR,
    "NOT": TokenType.NOT,
    "LIMIT": TokenType.LIMIT,
    "OFFSET": TokenType.OFFSET,
    "DISTINCT": TokenType.DISTINCT,
    "GROUP": TokenType.GROUP,
    "BY": TokenType.BY,
    "HAVING": TokenType.HAVING,
    "ORDER": TokenType.ORDER,
    "ASC": TokenType.ASC,
    "DESC": TokenType.DESC,
}

COMPARE_OPS = {
    TokenType.EQ,
    TokenType.NEQ,
    TokenType.LT,
    TokenType.GT,
    TokenType.LTE,
    TokenType.GTE,
}

# ky tu duoc phep trong identifier (ngoai chu va so)
ID_EXTRA = "_"
