from __future__ import annotations

from dataclasses import dataclass
from abc import ABC

@dataclass
class Value(ABC):
    pass

@dataclass
class Variable(Value):
    id: int
    sprite: int
    name: str

@dataclass
class Immediate(Value, ABC):
    pass

@dataclass
class String(Immediate):
    value: str

@dataclass
class Number(Immediate):
    value: int | float

@dataclass
class ListInfo():
    list_name : str
    nested: ListInfo|None = None # ネスト先
    # Stage-level list shared by every sprite target.  Used as the
    # transfer buffer for list arguments in cross-sprite calls, where
    # caller and callee cannot reference each other's sprite lists.
    is_global: bool = False