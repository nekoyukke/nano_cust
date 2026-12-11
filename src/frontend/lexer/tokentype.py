from enum import Enum

class TokenType(Enum):
    # 演算子
    COMMENT = r'//[^\n]*'
    BLOCK_COMMENT = r'/\*[\s\S]*?\*/'
    
    DOUBLE_DOT = r'\.\.'
    DOT = r'\.'
    ARROW = r'->'

    EQ = r'=='
    NE = r'!='
    LE = r'<='
    GE = r'>='
    PLUS_ASSIGN = r'\+='
    MINUS_ASSIGN = r'-='
    MULT_ASSIGN = r'\*='
    DIV_ASSIGN = r'/='
    MOD_ASSIGN = r'%='
    NOT = r'!'
    
    PLUS = r'\+'
    MINUS = r'-'
    MULT = r'\*'
    DIV = r'/'
    MOD = r'%'
    LOGIC_OR = r'\|\|'
    LOGIC_AND = r'&&'
    ADDR = r'&'
    AT = r'@'

    ASSIGN = r'='
    AS = r'as\b'
    # リテラル
    NONE = r'none\b'
    NULL = r'null\b'
    
    # バン
    UNION = r'\|'

    # 構文
    IF = r'if\b'
    ELSE = r'else\b'
    ELIF = r'elif\b'
    FOR = r'for\b'
    WHILE = r'while\b'
    IMPORT = r'import\b'
    FN = r'fn\b'
    RETURN = r'return\b'
    IN = r'in\b'
    LET = r'let\b'
    CLASS = r'class\b'
    SPRITE = r'sprite\b'
    SAVE = r'save\b'
    UNSAVE = r'unsave\b'
    NEW = r'new\b'
    TRUE = r'true\b'
    FALSE = r'false\b'
    THIS = r'this\b'

    # キーワード
    LABRACKET = r'<'
    RABRACKET = r'>'
    LPAREN = r'\('
    RPAREN = r'\)'
    LBRACE = r'\{'
    RBRACE = r'\}'
    LBRACKET = r'\['
    RBRACKET = r'\]'
    SEMI = r';'
    COMMA = r','
    COLON = r':'

    # 可変
    DECIMAL = r'\d+\.\d+'
    SKIP = r'\s+'
    STRING = r'"(\\.|[^"\\])*"'
    NUMBER  = r'\d+'
    ID = r'[a-zA-Z_\u3040-\u30ff\u3400-\u9fff][a-zA-Z0-9_\u3040-\u30ff\u3400-\u9fff]*'


    # 特殊
    EOF = ""
