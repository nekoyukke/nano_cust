from dataclasses import dataclass, field
from src.backend.ir.instr import *

from src.backend.ir.flow import *

@dataclass(eq=False)
class Function():
    name: str
    params: list[Variable]
    instr: Block
    annotations: set[str] = field(default_factory=set)
    # Methods receive ``this`` and/or the object's field-list address as
    # hidden trailing parameters (Scratch custom-block arguments are
    # per-call, so no save/restore of global object cells is needed).
    # Only the ones the body actually uses are present.
    hidden_this: bool = False
    hidden_addr: bool = False
    # Statements the cross-sprite broadcast handler runs around the
    # procedure call: copy list arguments from the global transfer
    # lists into the parameter lists (pre), and copy them back out
    # afterwards (post), including a list return value.
    cross_pre: Block = field(default_factory=lambda: Block([]))
    cross_post: Block = field(default_factory=lambda: Block([]))
    def __repr__(self) -> str:
        return self.format_repr()
    def format_repr(self, indent: int = 0) -> str:
        """再帰的に整形されたAST表現を生成する"""
        indent_str = "  " * indent
        next_indent_str = "  " * (indent + 1)
        
        class_name = self.__class__.__name__
        
        # フィールドを取得
        try:
            node_fields = fields(self)
        except TypeError:
            # dataclassではない場合は標準のreprを返す
            return object.__repr__(self)
        
        if not node_fields:
            return f"{class_name}()"
        
        field_strs: list[str] = []
        for f in node_fields:
            # line, column, len フィールドをスキップ
            
            value = getattr(self, f.name)
            formatted_value = self._format_value(value, indent + 1)
            
            # 値が複数行の場合は改行を入れる
            if "\n" in formatted_value:
                field_strs.append(f"{f.name}=\n{next_indent_str}{formatted_value}")
            else:
                field_strs.append(f"{f.name}={formatted_value}")
        
        # フィールド数が多い場合は各フィールドを改行する
        if len(field_strs) > 2 or any("\n" in fs for fs in field_strs):
            fields_str = f",\n{next_indent_str}".join(field_strs)
            return f"{class_name}(\n{next_indent_str}{fields_str}\n{indent_str})"
        else:
            return f"{class_name}({', '.join(field_strs)})"
    
    def _format_value(self, value: list[Any] | Any, indent: int) -> str:
        """値を適切にフォーマットする"""
        indent_str = "  " * indent
        next_indent_str = "  " * (indent + 1)
        
        # None
        if value is None:
            return "None"
        
        # ASTNode（再帰）
        if isinstance(value, module):
            return value.format_repr(indent=indent)
        
        # Enum
        if isinstance(value, Enum):
            return f"{value.__class__.__name__}.{value.name}"
        
        # リスト
        if isinstance(value, list):
            if not value:
                return "[]"
            nvalue: list[Any] = cast(list[Any], value)
            # 要素が複数またはASTNodeを含む場合は改行
            formatted_items: list[str] = [self._format_value(item, indent + 1) for item in nvalue]
            if len(nvalue) > 2 or any(isinstance(v, module) for v in nvalue):
                items_str = f",\n{next_indent_str}".join(formatted_items)
                return f"[\n{next_indent_str}{items_str}\n{indent_str}]"
            else:
                return f"[{', '.join(formatted_items)}]"
        
        # 文字列
        if isinstance(value, str):
            return repr(value)
        
        # 数値、真偽値など
        return repr(value)


@dataclass
class Sprite():
    func: list[Function]
    lists: list[ListInfo]
    variables: list[Variable]
    name: str = "Sprite"
    # Field initializers, run once when the green flag is clicked.
    init: Block = field(default_factory=lambda: Block([]))
    def __repr__(self) -> str:
        return self.format_repr()
    def format_repr(self, indent: int = 0) -> str:
        """再帰的に整形されたAST表現を生成する"""
        indent_str = "  " * indent
        next_indent_str = "  " * (indent + 1)
        
        class_name = self.__class__.__name__
        
        # フィールドを取得
        try:
            node_fields = fields(self)
        except TypeError:
            # dataclassではない場合は標準のreprを返す
            return object.__repr__(self)
        
        if not node_fields:
            return f"{class_name}()"
        
        field_strs: list[str] = []
        for f in node_fields:
            # line, column, len フィールドをスキップ
            
            value = getattr(self, f.name)
            formatted_value = self._format_value(value, indent + 1)
            
            # 値が複数行の場合は改行を入れる
            if "\n" in formatted_value:
                field_strs.append(f"{f.name}=\n{next_indent_str}{formatted_value}")
            else:
                field_strs.append(f"{f.name}={formatted_value}")
        
        # フィールド数が多い場合は各フィールドを改行する
        if len(field_strs) > 2 or any("\n" in fs for fs in field_strs):
            fields_str = f",\n{next_indent_str}".join(field_strs)
            return f"{class_name}(\n{next_indent_str}{fields_str}\n{indent_str})"
        else:
            return f"{class_name}({', '.join(field_strs)})"
    
    def _format_value(self, value: list[Any] | Any, indent: int) -> str:
        """値を適切にフォーマットする"""
        indent_str = "  " * indent
        next_indent_str = "  " * (indent + 1)
        
        # None
        if value is None:
            return "None"
        
        # ASTNode（再帰）
        if isinstance(value, module):
            return value.format_repr(indent=indent)
        
        # Enum
        if isinstance(value, Enum):
            return f"{value.__class__.__name__}.{value.name}"
        
        # リスト
        if isinstance(value, list):
            if not value:
                return "[]"
            nvalue: list[Any] = cast(list[Any], value)
            # 要素が複数またはASTNodeを含む場合は改行
            formatted_items: list[str] = [self._format_value(item, indent + 1) for item in nvalue]
            if len(nvalue) > 2 or any(isinstance(v, module) for v in nvalue):
                items_str = f",\n{next_indent_str}".join(formatted_items)
                return f"[\n{next_indent_str}{items_str}\n{indent_str}]"
            else:
                return f"[{', '.join(formatted_items)}]"
        
        # 文字列
        if isinstance(value, str):
            return repr(value)
        
        # 数値、真偽値など
        return repr(value)

@dataclass
class Module():
    sprites: list[Sprite]
    entry_point : Function | None = None
    global_lists: list[ListInfo] = field(default_factory=list)

    def __repr__(self) -> str:
        return self.format_repr()
    def format_repr(self, indent: int = 0) -> str:
        """再帰的に整形されたAST表現を生成する"""
        indent_str = "  " * indent
        next_indent_str = "  " * (indent + 1)
        
        class_name = self.__class__.__name__
        
        # フィールドを取得
        try:
            node_fields = fields(self)
        except TypeError:
            # dataclassではない場合は標準のreprを返す
            return object.__repr__(self)
        
        if not node_fields:
            return f"{class_name}()"
        
        field_strs: list[str] = []
        for f in node_fields:
            # line, column, len フィールドをスキップ
            
            value = getattr(self, f.name)
            formatted_value = self._format_value(value, indent + 1)
            
            # 値が複数行の場合は改行を入れる
            if "\n" in formatted_value:
                field_strs.append(f"{f.name}=\n{next_indent_str}{formatted_value}")
            else:
                field_strs.append(f"{f.name}={formatted_value}")
        
        # フィールド数が多い場合は各フィールドを改行する
        if len(field_strs) > 2 or any("\n" in fs for fs in field_strs):
            fields_str = f",\n{next_indent_str}".join(field_strs)
            return f"{class_name}(\n{next_indent_str}{fields_str}\n{indent_str})"
        else:
            return f"{class_name}({', '.join(field_strs)})"
    
    def _format_value(self, value: list[Any] | Any, indent: int) -> str:
        """値を適切にフォーマットする"""
        indent_str = "  " * indent
        next_indent_str = "  " * (indent + 1)
        
        # None
        if value is None:
            return "None"
        
        # ASTNode（再帰）
        if isinstance(value, module):
            return value.format_repr(indent=indent)
        
        # Enum
        if isinstance(value, Enum):
            return f"{value.__class__.__name__}.{value.name}"
        
        # リスト
        if isinstance(value, list):
            if not value:
                return "[]"
            nvalue: list[Any] = cast(list[Any], value)
            # 要素が複数またはASTNodeを含む場合は改行
            formatted_items: list[str] = [self._format_value(item, indent + 1) for item in nvalue]
            if len(nvalue) > 2 or any(isinstance(v, module) for v in nvalue):
                items_str = f",\n{next_indent_str}".join(formatted_items)
                return f"[\n{next_indent_str}{items_str}\n{indent_str}]"
            else:
                return f"[{', '.join(formatted_items)}]"
        
        # 文字列
        if isinstance(value, str):
            return repr(value)
        
        # 数値、真偽値など
        return repr(value)

module = instr | Module | Function | Sprite
