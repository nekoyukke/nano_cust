from __future__ import annotations

from dataclasses import dataclass, field
from abc import ABC

from src.frontend.ast.base import ASTNode, TypeDef, Parameter
import src.frontend.ast.expr as _expr

from src.frontend.ast.type import Type

@dataclass(repr=False)
class Stmt(ASTNode, ABC):
    pass

# 宣言系
@dataclass(repr=False)
class VariableDeclStmt(Stmt):
    name: _expr.Variable
    contract: TypeDef
    left: _expr.Expr | None
    tp: Type|None=None

@dataclass(repr=False)
class FunctionDeclStmt(Stmt):
    name: _expr.Variable
    result: TypeDef
    params: list[Parameter]
    body: Stmt
    tp: Type|None=None
    annotations: list[str] = field(default_factory=list)


@dataclass(repr=False)
class ClassDeclStmt(Stmt):
    name: _expr.Variable
    method: list[FunctionDeclStmt]
    member: list[VariableDeclStmt]

@dataclass(repr=False)
class SpriteDeclStmt(Stmt):
    name: _expr.Variable
    functions: list[FunctionDeclStmt]
    fields: list[VariableDeclStmt] = field(default_factory=list)

# そのほか

@dataclass(repr=False)
class ExprStmt(Stmt):
    expr: _expr.Expr

@dataclass(repr=False)
class ReturnStmt(Stmt):
    expr: _expr.Expr

# ブロック系
@dataclass(repr=False)
class BlockStmt(Stmt):
    instr: list[Stmt]

@dataclass(repr=False)
class ProgramStmt(Stmt):
    # ImportNode はローダー（main.load_program）が展開して取り除く。
    instr: list[SpriteDeclStmt | ClassDeclStmt | ImportNode]

# 制御構文系
@dataclass(repr=False)
class Ifstmt(Stmt):
    cond: _expr.Expr
    then_stmt: Stmt
    else_stmt: Stmt | None

@dataclass(repr=False)
class WhileStmt(Stmt):
    cond: _expr.Expr
    loop: Stmt

@dataclass(repr=False)
class ForEachStmt(Stmt):
    iterator: _expr.Expr
    variable: _expr.Variable
    loop: Stmt

@dataclass(repr=False)
class ImportNode(Stmt):
    source: str

@dataclass(repr=False)
class SaveNode(Stmt):
    source: _expr.Variable


@dataclass(repr=False)
class UnSaveNode(Stmt):
    source: _expr.Variable
