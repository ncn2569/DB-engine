# Recursive-descent parser theo grammar.txt (phan PARSER SPEC - CFG).
# Nguyen tac: moi rule de quy trai 'x -> x op y | y' trong grammar duoc
# KHU thanh vong lap 'parse_y (op parse_y)*' de tranh stack overflow ma
# van giu KET HOP TRAI.

from .lexer import Lexer
from .tokens import Token, TokenType, COMPARE_OPS
from .sql_ast import (
    BinaryExp,
    UnaryExp,
    Identifier,
    Number,
    String,
    Star,
    FuncCall,
    Alias,
    Subquery,
    OrderItem,
    SelectStmt,
    JoinExp,
)

class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    # ------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------
    def current(self) -> Token:
        # danh sach token luon ket thuc bang EOF nen khong lo index out of range
        return self.tokens[self.pos]

    def at(self, token_type) -> bool:
        return self.current().type == token_type

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def match(self, token_type):
        # neu token hien tai dung loai -> an va tra ve token; nguoc lai None (?)
        if self.at(token_type):
            return self.advance()
        return None

    def expect(self, token_type) -> Token:
        tok = self.current()
        if tok.type != token_type:
            raise SyntaxError(
                f"Expected {token_type.name}, got {tok.type.name} "
                f"({tok.value!r}) at token #{self.pos}"
            )
        return self.advance()

    # query -> select_stmt semi_opt EOF
    # semi_opt -> epsilon | SEMICOLON
    def parse(self):
        stmt = self.parse_select_stmt()
        self.match(TokenType.SEMICOLON) 
        self.expect(TokenType.EOF)
        return stmt

    # select_stmt -> SELECT distinct_opt select_list FROM from_clause
    #                where_opt group_opt having_opt order_opt limit_opt
    def parse_select_stmt(self) -> SelectStmt:
        self.expect(TokenType.SELECT)
        distinct = self.match(TokenType.DISTINCT) is not None
        columns = self.parse_select_list()
        self.expect(TokenType.FROM)
        table = self.parse_from_clause()

        where = self.parse_expr() if self.match(TokenType.WHERE) else None
        group_by = self.parse_group_by()
        having = self.parse_expr() if self.match(TokenType.HAVING) else None
        order_by = self.parse_order_by()
        limit, offset = self.parse_limit()

        return SelectStmt(
            table=table,
            columns=columns,
            where=where,
            distinct=distinct,
            group_by=group_by,
            having=having,
            order_by=order_by,
            limit=limit,
            offset=offset,
        )

    # select_list -> select_item ("," select_item)*
    
    def parse_select_list(self):
        items = [self.parse_select_item()]
        while self.match(TokenType.COMMA):
            items.append(self.parse_select_item())
        return items

    # select_item -> expr alias_opt
    def parse_select_item(self):
        expr = self.parse_expr()
        alias = self.parse_alias_opt()
        return Alias(expr, alias) if alias is not None else expr

    # alias_opt -> epsilon | AS IDENTIFIER | IDENTIFIER
    # (an toan: FROM/WHERE/JOIN/... la keyword rieng, khong phai IDENTIFIER)
    def parse_alias_opt(self):
        if self.match(TokenType.AS):
            return self.expect(TokenType.IDENTIFIER).value
        if self.at(TokenType.IDENTIFIER):
            return self.advance().value
        return None

    # from_clause   -> table_ref join_chain
    # join_chain    -> epsilon
    #             | JOIN table_ref ON expr join_chain
    def parse_from_clause(self):
        left = self.parse_table_ref()
        while self.match(TokenType.JOIN):
            right = self.parse_table_ref()
            self.expect(TokenType.ON)
            cond = self.parse_expr()
            left = JoinExp(left, right, cond)
        return left

    # table_ref -> table_primary alias_opt
    def parse_table_ref(self):
        prim = self.parse_table_primary()
        alias = self.parse_alias_opt()
        if isinstance(prim, Subquery) and alias is None:
            raise SyntaxError("Derived table (subquery trong FROM) bat buoc phai co alias")
        return Alias(prim, alias) if alias is not None else prim

    # table_primary -> IDENTIFIER | LP select_stmt RP
    def parse_table_primary(self):
        if self.match(TokenType.LP):
            sub = self.parse_select_stmt()
            self.expect(TokenType.RP)
            return Subquery(sub)
        name = self.expect(TokenType.IDENTIFIER).value
        return Identifier(name)

    # group_opt -> epsilon | GROUP BY expr ("," expr)*
    def parse_group_by(self):
        if not self.match(TokenType.GROUP):
            return None
        self.expect(TokenType.BY)
        items = [self.parse_expr()]
        while self.match(TokenType.COMMA):
            items.append(self.parse_expr())
        return items

    # order_opt -> epsilon | ORDER BY order_item ("," order_item)*
    # order_item -> expr (ASC | DESC)?
    def parse_order_by(self):
        if not self.match(TokenType.ORDER):
            return None
        self.expect(TokenType.BY)
        items = [self.parse_order_item()]
        while self.match(TokenType.COMMA):
            items.append(self.parse_order_item())
        return items

    def parse_order_item(self):
        expr = self.parse_expr()
        direction = "ASC"
        if self.match(TokenType.ASC):
            direction = "ASC"
        elif self.match(TokenType.DESC):
            direction = "DESC"
        return OrderItem(expr, direction)

    # limit_clause -> LIMIT NUMBER (OFFSET NUMBER)?
    #               | LIMIT NUMBER COMMA NUMBER   (kieu MySQL: offset, count)
    # tra ve (limit, offset)
    def parse_limit(self):
        if not self.match(TokenType.LIMIT):
            return (None, None)
        n1 = self.parse_int_literal()
        if self.match(TokenType.COMMA):
            # LIMIT offset, count  -> so DAU la offset, so SAU la count
            count = self.parse_int_literal()
            return (count, n1)
        if self.match(TokenType.OFFSET):
            offset = self.parse_int_literal()
            return (n1, offset)
        return (n1, None)

    def parse_int_literal(self) -> int:
        tok = self.expect(TokenType.NUMBER)
        if "." in tok.value:
            raise SyntaxError(f"LIMIT/OFFSET phai la so nguyen, gap {tok.value!r}")
        return int(tok.value)

    # BIEU THUC - xep tang theo do uu tien (thap -> cao):
    #   or -> and -> not -> comparison -> additive -> mul -> unary -> primary
    def parse_expr(self):
        return self.parse_or()

    # or_expr -> and_expr (OR and_expr)*
    def parse_or(self):
        node = self.parse_and()
        while self.at(TokenType.OR):
            op = self.advance().type.value
            node = BinaryExp(op, node, self.parse_and())
        return node

    # and_expr -> not_expr (AND not_expr)*
    def parse_and(self):
        node = self.parse_not()
        while self.at(TokenType.AND):
            op = self.advance().type.value
            node = BinaryExp(op, node, self.parse_not())
        return node

    # not_expr -> NOT not_expr | comparison   (NOT ket hop phai)
    def parse_not(self):
        if self.at(TokenType.NOT):
            op = self.advance().type.value
            return UnaryExp(op, self.parse_not())
        return self.parse_comparison()

    # comparison -> additive (comp_op additive)*   (ket hop trai, cho chuoi)
    def parse_comparison(self):
        node = self.parse_additive()
        while self.current().type in COMPARE_OPS:
            op = self.advance().type.value
            node = BinaryExp(op, node, self.parse_additive())
        return node

    # additive -> multiplicative (("+"|"-") multiplicative)*
    def parse_additive(self):
        node = self.parse_multiplicative()
        while self.current().type in (TokenType.PLUS, TokenType.MINUS):
            op = self.advance().type.value
            node = BinaryExp(op, node, self.parse_multiplicative())
        return node

    # multiplicative -> unary (("*"|"/") unary)*
    def parse_multiplicative(self):
        node = self.parse_unary()
        while self.current().type in (TokenType.STAR, TokenType.SLASH):
            op = self.advance().type.value
            node = BinaryExp(op, node, self.parse_unary())
        return node

    # unary -> "-" unary | primary
    def parse_unary(self):
        if self.at(TokenType.MINUS):
            op = self.advance().type.value
            return UnaryExp(op, self.parse_unary())
        return self.parse_primary()

    # primary     -> NUMBER
    #              | STRING
    #              | STAR                 // Star (SELECT *, count(*))
    #              | column_ref
    #              | func_call
    #              | LP expr RP           // gom nhom
    #              | LP select_stmt RP    // subquery long (nested select)
    # column_ref  -> IDENTIFIER
    #              | IDENTIFIER DOT IDENTIFIER   // table.col
    def parse_primary(self):
        tok = self.current()
        t = tok.type

        if t == TokenType.NUMBER:
            self.advance()
            return Number(tok.value)
        if t == TokenType.STRING:
            self.advance()
            return String(tok.value)
        if t == TokenType.STAR:
            self.advance()
            return Star()

        if t == TokenType.LP:
            self.advance()
            # peek SELECT -> subquery; nguoc lai -> gom nhom bieu thuc
            if self.at(TokenType.SELECT):
                sub = self.parse_select_stmt()
                self.expect(TokenType.RP)
                return Subquery(sub)
            expr = self.parse_expr()
            self.expect(TokenType.RP)
            return expr

        if t == TokenType.IDENTIFIER:
            self.advance()
            # peek LP -> func_call
            if self.at(TokenType.LP):
                return self.parse_func_call(tok.value)
            # peek DOT -> table.col
            if self.match(TokenType.DOT):
                col = self.expect(TokenType.IDENTIFIER).value
                return Identifier(col, table=tok.value)
            # con lai
            return Identifier(tok.value)

        raise SyntaxError(
            f"Unexpected token {t.name} ({tok.value!r}) at token #{self.pos}"
        )

    # func_call -> IDENTIFIER LP func_args RP
    # func_args -> epsilon | arg_list | DISTINCT arg_list
    # arg_list    -> expr arg_tail
    # arg_tail    -> epsilon
    #             | COMMA expr arg_tail
    def parse_func_call(self, name):
        self.expect(TokenType.LP)
        distinct = self.match(TokenType.DISTINCT) is not None

        args = []
        # neu co DISTINCT thi BAT BUOC co it nhat 1 doi so (theo grammar)
        if distinct or not self.at(TokenType.RP):
            args.append(self.parse_expr())
            while self.match(TokenType.COMMA):
                args.append(self.parse_expr())

        self.expect(TokenType.RP)
        return FuncCall(name, args, distinct=distinct)


if __name__ == "__main__":
    q1 = """
    SELECT DISTINCT u.id AS uid, COUNT(DISTINCT o.pid) AS cnt, price * 2 - 1 total
    FROM users u
    JOIN orders o ON u.id = o.uid
    WHERE age >= 18 AND NOT banned OR score < 3.14
    GROUP BY u.id
    HAVING COUNT(*) > 5
    ORDER BY cnt DESC, uid ASC
    LIMIT 10 OFFSET 5;
    """
    q2 = """
    SELECT x FROM (SELECT a AS x FROM t) sub
    WHERE x = (SELECT 1 FROM z)
    LIMIT 2, 3
    """
    for q in (q1, q2):
        print("=" * 60)
        print(q.strip())
        print("-" * 60)
        tokens = Lexer(q).tokenize()
        ast = Parser(tokens).parse()
        print(ast)
