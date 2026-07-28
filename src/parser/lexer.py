# java -jar tools/antlr-4.13.2-complete.jar -Dlanguage=Python3 src/parser/Query.g4
from .tokens import TokenType, Token, KEYWORD, ID_EXTRA

class Lexer:
    def __init__(self, text):
        self.text = text
        self.pos = 0

    def current(self):
        if self.pos >= len(self.text):
            return None
        return self.text[self.pos]

    def peek(self, offset=1):
        # nhin truoc mot ky tu
        p = self.pos + offset
        if p >= len(self.text):
            return None
        return self.text[p]

    def advance(self):
        self.pos += 1

    def skip_space(self):
        while self.current() is not None and self.current().isspace():
            self.advance()

    def read_identifier(self):
        start = self.pos
        while self.current() is not None and (
            self.current().isalnum() or self.current() in ID_EXTRA
        ):
            self.advance()
        word = self.text[start : self.pos]
        token_type = KEYWORD.get(word.upper(), TokenType.IDENTIFIER) # keyword sensitive
        return Token(type=token_type, value=word)

    def read_string(self):
        # bo qua dau " mo
        self.advance()
        start = self.pos
        while self.current() != '"':
            if self.current() is None:
                raise ValueError(
                    f"Unterminated string starting at position {start - 1}"
                )
            self.advance()

        word = self.text[start : self.pos]
        # bo qua dau " dong
        self.advance()

        return Token(type=TokenType.STRING, value=word)

    def read_number(self):
        start = self.pos
        seen_dot = False
        while self.current() is not None and (
            self.current().isdigit() or self.current() == "."
        ):
            if self.current() == ".":
                if seen_dot:
                    raise ValueError(
                        f"Invalid number with two dots at position {self.pos}"
                    )
                seen_dot = True
            self.advance()
        word = self.text[start : self.pos]
        return Token(type=TokenType.NUMBER, value=word)

    def read_operator(self):
        # uu tien khop toan tu 2 ky tu truoc, roi moi 1 ky tu
        c = self.current()
        nxt = self.peek()

        two = None
        if c == ">" and nxt == "=":
            two = Token(TokenType.GTE, ">=")
        elif c == "<" and nxt == "=":
            two = Token(TokenType.LTE, "<=")
        elif c == "!" and nxt == "=":
            two = Token(TokenType.NEQ, "!=")
        elif c == "<" and nxt == ">":
            two = Token(TokenType.NEQ, "<>")

        if two is not None:
            self.advance()
            self.advance()
            return two

        single = {
            "=": TokenType.EQ,
            ">": TokenType.GT,
            "<": TokenType.LT,
            "+": TokenType.PLUS,
            "-": TokenType.MINUS,
            "*": TokenType.STAR,
            "/": TokenType.SLASH,
            "(": TokenType.LP,
            ")": TokenType.RP,
            ",": TokenType.COMMA,
            ".": TokenType.DOT,
            ";": TokenType.SEMICOLON,
        }
        if c in single:
            self.advance()
            return Token(single[c], c)

        raise ValueError(f"Unknown character {c!r} at position {self.pos}")

    def tokenize(self):
        tokens = []
        while self.current() is not None:
            c = self.current()
            if c.isspace():
                self.skip_space()
            elif c.isalpha() or c in ID_EXTRA:
                tokens.append(self.read_identifier())
            elif c.isdigit():
                tokens.append(self.read_number())
            elif c == '"':
                tokens.append(self.read_string())
            else:
                tokens.append(self.read_operator())

        tokens.append(Token(TokenType.EOF, "EOF"))

        return tokens


if __name__ == "__main__":
    string = """
    SELECT a - 2 AS x, b / 3.5 AS y, concat(c, "a", "b") AS z
    FROM users
    JOIN orders ON users.id = orders.id
    WHERE age >= 18 AND status != "banned" OR score < 3.14
    LIMIT 10 OFFSET 5;
"""
    lx = Lexer(string)
    for tok in lx.tokenize():
        print(tok)
