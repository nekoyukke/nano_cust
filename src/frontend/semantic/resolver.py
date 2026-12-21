from __future__ import annotations

# resolve and typecheck.
# Notably, it processes members and methods as well.

import src.frontend.ast.stmt as stmt
import src.frontend.ast.base as base
import src.frontend.ast.expr as expr

import src.frontend.ast.symbol as symbol

from src.frontend.ast.scope import Scope

from src.frontend.ast.context import Context

import src.frontend.ast.type as types

from src.utils.error.collector import KinakoCollectorError
from src.utils.error.base import KinakoHelp, KinakoRelatedInfo, KinakoBaseError
from src.utils.error.type import KinakoTypeError


# Built-ins intentionally have no user-declarable symbol: IRGen recognizes
# their names and emits native Scratch blocks instead of a custom procedure.
BUILTIN_FUNCTIONS: dict[str, tuple[types.Type, list[types.Type]]] = {
    "Move": (types.NumberType(), [types.NumberType(), types.NumberType()]),
    "MoveSteps": (types.NumberType(), [types.NumberType()]),
    "TurnRight": (types.NumberType(), [types.NumberType()]),
    "TurnLeft": (types.NumberType(), [types.NumberType()]),
    "SetDirection": (types.NumberType(), [types.NumberType()]),
    "PenDown": (types.NumberType(), []),
    "PenUp": (types.NumberType(), []),
    "PenColor": (types.NumberType(), [types.StringType()]),
    "PenSize": (types.NumberType(), [types.NumberType()]),
    "ClearPen": (types.NumberType(), []),
    "KeyPressed": (types.BooleanType(), [types.StringType()]),
    "MousePressed": (types.BooleanType(), []),
    "MouseX": (types.NumberType(), []),
    "MouseY": (types.NumberType(), []),
    "Random": (types.NumberType(), [types.NumberType(), types.NumberType()]),
    "Join": (types.StringType(), [types.StringType(), types.StringType()]),
    "ToString": (types.StringType(), [types.NumberType()]),
    "ToNumber": (types.NumberType(), [types.StringType()]),
    "LetterOf": (types.StringType(), [types.NumberType(), types.StringType()]),
    "TextLength": (types.NumberType(), [types.StringType()]),
    "Contains": (types.BooleanType(), [types.StringType(), types.StringType()]),
    "Round": (types.NumberType(), [types.NumberType()]),
    "Abs": (types.NumberType(), [types.NumberType()]),
    "Floor": (types.NumberType(), [types.NumberType()]),
    "Ceil": (types.NumberType(), [types.NumberType()]),
    "Sqrt": (types.NumberType(), [types.NumberType()]),
    "Sin": (types.NumberType(), [types.NumberType()]),
    "Cos": (types.NumberType(), [types.NumberType()]),
    "Tan": (types.NumberType(), [types.NumberType()]),
    "Asin": (types.NumberType(), [types.NumberType()]),
    "Acos": (types.NumberType(), [types.NumberType()]),
    "Atan": (types.NumberType(), [types.NumberType()]),
    "Ln": (types.NumberType(), [types.NumberType()]),
    "Log": (types.NumberType(), [types.NumberType()]),
    "Exp": (types.NumberType(), [types.NumberType()]),
    "Exp10": (types.NumberType(), [types.NumberType()]),
    "Wait": (types.NumberType(), [types.NumberType()]),
    "Say": (types.NumberType(), [types.StringType()]),
    "SayFor": (types.NumberType(), [types.StringType(), types.NumberType()]),
    "Think": (types.NumberType(), [types.StringType()]),
    "ThinkFor": (types.NumberType(), [types.StringType(), types.NumberType()]),
    "Show": (types.NumberType(), []),
    "Hide": (types.NumberType(), []),
    "NextCostume": (types.NumberType(), []),
    "SetSize": (types.NumberType(), [types.NumberType()]),
    "ChangeSize": (types.NumberType(), [types.NumberType()]),
    "ClearEffects": (types.NumberType(), []),
    "SetX": (types.NumberType(), [types.NumberType()]),
    "SetY": (types.NumberType(), [types.NumberType()]),
    "ChangeX": (types.NumberType(), [types.NumberType()]),
    "ChangeY": (types.NumberType(), [types.NumberType()]),
    "GlideTo": (types.NumberType(), [types.NumberType(), types.NumberType(), types.NumberType()]),
    "ResetTimer": (types.NumberType(), []),
    "Timer": (types.NumberType(), []),
    # Music extension (Scratch "music" blocks).  Note numbers are MIDI
    # numbers (60 = middle C); durations are in beats.
    "PlayNote": (types.NumberType(), [types.NumberType(), types.NumberType()]),
    "PlayDrum": (types.NumberType(), [types.NumberType(), types.NumberType()]),
    "Rest": (types.NumberType(), [types.NumberType()]),
    "SetInstrument": (types.NumberType(), [types.NumberType()]),
    "SetTempo": (types.NumberType(), [types.NumberType()]),
    "ChangeTempo": (types.NumberType(), [types.NumberType()]),
    "Tempo": (types.NumberType(), []),
    # Sound files.  A string literal ending in .wav names a file relative
    # to the main source file; the compiler embeds it in the .sb3 and the
    # sound is known by the file stem.  A non-literal argument is a sound
    # name at runtime (it must match an embedded stem).
    "PlaySound": (types.NumberType(), [types.StringType()]),
    "PlaySoundWait": (types.NumberType(), [types.StringType()]),
    "StopSounds": (types.NumberType(), []),
    "SetVolume": (types.NumberType(), [types.NumberType()]),
    "ChangeVolume": (types.NumberType(), [types.NumberType()]),
    "Volume": (types.NumberType(), []),
}

class Resolver():
    def __init__(self, program: stmt.ProgramStmt, source:str, ctx:Context, scp:Scope, *, force_type: bool = False) -> None:
        self.program: stmt.ProgramStmt = program
        self.source: str = source
        self.scope:Scope = scp
        self.ctx:Context = ctx
        self.error:list[KinakoBaseError] = []
        self.ret_tp: types.Type | None = None
        self.sprite_sym:symbol.SpriteSymbol | None = None
        self.current_class:symbol.ClassSymbol | None = None
        self.force_type = force_type

    def CallTypeError(self, message: str, node: base.ASTNode) -> None:
        if not self.force_type:
            self.error.append(KinakoTypeError(message, node.line, node.col, self.source, node.len))


    def CallError(
            self, message:str ,node:base.ASTNode,
            related: list[KinakoRelatedInfo] | None = None,
            help: list[KinakoHelp] | None = None
        ):
        """
        エラー呼び出し
        """
        err =  KinakoCollectorError(
            message,
            node.line,
            node.col,
            self.source,
            node.len,
            related,
            help
        )
        self.error.append(err)

    def CallError_Symbol(self, node:base.ASTNode, string:str):
        sym = self.scope.sym[string]
        match (sym):
            case symbol.VariableSymbol():
                self.CallError(f"すでに'{string}'は存在します。", node, [KinakoRelatedInfo("かぶっている宣言場所", sym.decl.line, sym.decl.col, sym.decl.len)])
            case symbol.FunctionSymbol():
                self.CallError(f"すでに'{string}'は存在します。", node, [KinakoRelatedInfo("かぶっている宣言場所", sym.decl.line, sym.decl.col, sym.decl.len)])
            case symbol.ClassSymbol():
                self.CallError(f"すでに'{string}'は存在します。", node, [KinakoRelatedInfo("かぶっている宣言場所", sym.decl.line, sym.decl.col, sym.decl.len)])
            case symbol.MemberSymbol():
                self.CallError(f"すでに'{string}'は存在します。", node, [KinakoRelatedInfo("かぶっている宣言場所", sym.val.decl.line, sym.val.decl.col, sym.val.decl.len)])
            case symbol.MethodSymbol():
                self.CallError(f"すでに'{string}'は存在します。", node, [KinakoRelatedInfo("かぶっている宣言場所", sym.fnc.decl.line, sym.fnc.decl.col, sym.fnc.decl.len)])
            case symbol.ArgsSymbol():
                self.CallError(f"すでに'{string}'は存在します。", node, [KinakoRelatedInfo("かぶっている宣言場所", sym.decl.line, sym.decl.col, sym.decl.len)])
            case _:
                self.CallError(f"すでに'{string}'は存在します。", node)


    def TypeDef2Type(self, typed:base.TypeDef) -> types.Type:
        match (typed):
            case base.Number():
                return types.NumberType()
            case base.String():
                return types.StringType()
            case base.Boolean():
                return types.BooleanType()
            case base.List():
                return types.ListType(self.TypeDef2Type(typed.element))
            case base.UserDef_TypeDef():
                return types.UserDefType(self.ctx.types[typed.name])
            case _:
                raise

    def resolve(self):
        for instruction in self.program.instr:
            if isinstance(instruction, stmt.SpriteDeclStmt):
                self.declare_sprite_types(instruction)
        self.visit_Program(self.program)
        return self.scope

    def visit_Program(self, program:stmt.ProgramStmt):
        for instr in program.instr:
            match (instr):# isn't smart
                # case stmt.VariableDeclStmt():
                #     # ohohohohoho
                #     # self.visit_variable(instr) # miss!!!
                #     sym = self.scope.lookup(instr.name.ident)
                #     if not sym:
                #         continue # need error message.(maybe)
                #     if not isinstance(sym, symbol.VariableSymbol):
                #         continue # need erro...
                #     tp:types.Type = self.TypeDef2Type(instr.contract) # toilet paper
                #     if instr.left: # toilet paper
                #         if (tp_left := self.visit_expr(instr.left)): # toilet paper
                #             if tp != tp_left: # toilet paper
                #                 self.CallError(f"型が違います。設定元:{tp}, 検知先: {tp_left}", instr)
                #     instr.tp = tp # toilet paper
                #     instr.name.sym = sym
                #     self.scope.sym[instr.name.ident] = sym
                #     self.ctx.val_type[sym] = tp # ha?
                # case stmt.FunctionDeclStmt():
                #     self.visit_function(instr)
                case stmt.ClassDeclStmt():
                    self.visit_class(instr)
                case stmt.SpriteDeclStmt():
                    self.visit_sprite(instr)
                case _: # what !?!?!??!
                    continue

    def visit_stmt(self, node:stmt.Stmt) -> bool:
        match(node):
            case stmt.VariableDeclStmt():
                self.visit_variable(node)
                return False
            case stmt.FunctionDeclStmt():
                self.visit_function(node) # we may not need this
                return False
            case stmt.ClassDeclStmt():
                self.visit_class(node) # too.
                return False
            case stmt.SpriteDeclStmt():
                self.visit_sprite(node)
                return False
            case stmt.Ifstmt():
                return self.visit_if(node)
            case stmt.WhileStmt():
                return self.visit_while(node)
            case stmt.ForEachStmt():
                return self.visit_foreach(node)
            case stmt.ReturnStmt():
                return self.visit_return(node)
            case stmt.BlockStmt():
                self.scope = self.scope.push()
                ret = False
                for i in node.instr:
                    # Visit every statement even after a return: the
                    # short-circuit in ``ret or visit(...)`` used to skip
                    # resolving unreachable code entirely, leaving its
                    # symbols unset for IR generation.
                    if self.visit_stmt(i):
                        ret = True
                self.scope = self.scope.pop()
                return ret
            case _:
                for i in node.get_child():
                    if isinstance(i, stmt.Stmt):self.visit_stmt(i)
                    if isinstance(i, expr.Expr):self.visit_expr(i)
                return False

    def visit_return(self, node:stmt.ReturnStmt):
        tp = self.visit_expr(node.expr)
        if self.ret_tp != tp:
            self.CallTypeError(f"型が一致しません。宣言元:{self.ret_tp}実際の方:{tp}", node)
        return True

    def visit_foreach(self, node:stmt.ForEachStmt):
        # (=^.^=) < hello ~
        itt_tp = self.visit_expr(node.iterator)
        if isinstance(itt_tp, types.RangeType):
            element_type: types.Type = types.NumberType()
        elif isinstance(itt_tp, types.ListType):
            element_type = itt_tp.element
        else:
            self.CallError(f"繰り返し不可能な入力。{itt_tp}", node)
            return False
        self.scope = self.scope.push() # push corn
        # smybloo
        sym = symbol.VariableSymbol(
            node.variable.ident,
            node
        )
        self.scope.sym[node.variable.ident] = sym
        self.ctx.val_type[sym] = element_type
        node.variable.sym = sym
        ret = self.visit_stmt(node.loop)
        self.scope = self.scope.pop() # pop corn!!!
        return ret

    def visit_while(self, node:stmt.WhileStmt):
        cond_tp = self.visit_expr(node.cond) # (cond_tp looks like Condom)
        if not isinstance(cond_tp, types.BooleanType):
            self.CallError(f"Boolean値のみの入力。{cond_tp}", node)
            return False
        self.scope = self.scope.push() # push corn
        self.visit_stmt(node.loop)
        self.scope = self.scope.pop() # pop corn!!!
        # A while body may not execute at all, therefore a return in its body
        # cannot prove that the surrounding function returns on every path.
        return False

    def visit_if(self, node:stmt.Ifstmt):
        cond_tp = self.visit_expr(node.cond)
        if not isinstance(cond_tp, types.BooleanType):
            self.CallError(f"Boolean値のみの入力。{cond_tp}", node)
            return False
        # what???????
        self.scope = self.scope.push() # push corn <= ???
        then_returns = self.visit_stmt(node.then_stmt)
        self.scope = self.scope.pop() # pop corn!!!
        self.scope = self.scope.push() # push corn <= ???
        else_returns = self.visit_stmt(node.else_stmt) if node.else_stmt else False
        self.scope = self.scope.pop() # pop corn!!!
        return then_returns and else_returns
        
    def visit_variable(self, node:stmt.VariableDeclStmt):
        if node.name.ident in self.scope.sym:
            self.CallError_Symbol(node, node.name.ident)
            return
        tp:types.Type = self.TypeDef2Type(node.contract)
        if node.left:
            if (tp_left := self.visit_expr(node.left)):
                range_initializer = (
                    isinstance(tp, types.ListType)
                    and isinstance(tp.element, types.NumberType)
                    and isinstance(tp_left, types.RangeType)
                )
                if tp != tp_left and not range_initializer:
                    self.CallTypeError(f"型が違います。設定元:{tp}, 検知先: {tp_left}", node)
        node.tp = tp
        sym = symbol.VariableSymbol(
            node.name.ident,
            node
        )
        node.name.sym = sym
        self.scope.sym[node.name.ident] = sym
        self.ctx.val_type[sym] = tp
        if self.sprite_sym:
            self.ctx.sprites_variable[self.sprite_sym].append(sym)
        return
    
    def visit_function(self, node:stmt.FunctionDeclStmt, function_symbol:symbol.FunctionSymbol | None = None):
        # Add a variable symbol
        # function is not good. class to
        # ctx and scope have already been added function symbol and variable symbol
        sym = function_symbol or self.scope.get_global().sym[node.name.ident] # what doing??
        if not isinstance(sym, symbol.FunctionSymbol):
            return self.CallError("Oops...不明なシンボル[管理者向け]", node)
        self.scope = self.scope.push()# push | new scope
        parms: list[types.Type] = []
        # for i, j in zip(sym.parms, node.params): # fuckin'program
        for i in range(len(sym.parms)): # fuckin'program
            self.scope.sym[sym.parms[i].name] = sym.parms[i]
            # print("",sym.parms[i], hex(id(sym.parms[i])))
            self.ctx.args_type[sym.parms[i]] = self.TypeDef2Type(node.params[i].type)
            parms.append(self.ctx.args_type[sym.parms[i]]) # what !?
        # symbol
        tp:types.Function = types.Function(
            self.TypeDef2Type(node.result),
            parms
        )
        node.tp = tp;self.ctx.func_type[sym] = tp
        self.ret_tp = tp.ret
        res = self.visit_stmt(node.body) # body
        if not res: # trueならok
            self.CallError("functionから帰りません。", node)
        self.scope = self.scope.pop()# pop
        self.ret_tp = None
        return

    def visit_sprite(self, node:stmt.SpriteDeclStmt):
        sprite_symbol = self.scope.get_global().sym.get(node.name.ident)
        if not isinstance(sprite_symbol, symbol.SpriteSymbol):
            self.CallError("Sprite symbol was not collected", node)
            return
        self.sprite_sym = sprite_symbol
        # Sprite-local functions share a declaration scope so that direct and
        # forward calls can resolve while each function body gets its own
        # nested scope in visit_function().
        self.scope = self.scope.push()
        for function_symbol in sprite_symbol.functions:
            self.scope.sym[function_symbol.name] = function_symbol
        self.ctx.sprites_args[self.sprite_sym] = []
        self.ctx.sprites_func[self.sprite_sym] = []
        self.ctx.sprites_variable[self.sprite_sym] = []
        self.declare_sprite_types(node)
        # Sprite fields live in the sprite scope, so every function can use
        # them by name; locals and parameters shadow them.  Initializers run
        # once at startup (see IRGen's sprite init block).
        self.ctx.sprite_fields[self.sprite_sym] = []
        for field_symbol, field_node in zip(sprite_symbol.fields, node.fields):
            field_type = self.TypeDef2Type(field_node.contract)
            field_node.tp = field_type
            field_node.name.sym = field_symbol
            self.ctx.val_type[field_symbol] = field_type
            self.scope.sym[field_symbol.name] = field_symbol
            self.ctx.sprite_fields[self.sprite_sym].append(field_symbol)
            self.ctx.sprites_variable[self.sprite_sym].append(field_symbol)
        for field_symbol, field_node in zip(sprite_symbol.fields, node.fields):
            if field_node.left is not None:
                initializer_type = self.visit_expr(field_node.left)
                field_type = self.ctx.val_type[field_symbol]
                range_initializer = (
                    isinstance(field_type, types.ListType)
                    and isinstance(field_type.element, types.NumberType)
                    and isinstance(initializer_type, types.RangeType)
                )
                if initializer_type is not None and initializer_type != field_type and not range_initializer:
                    self.CallTypeError(
                        f"型が違います。設定元:{field_type}, 検知先: {initializer_type}",
                        field_node,
                    )
        for function_symbol, function_node in zip(sprite_symbol.functions, node.functions):
            self.ctx.sprites_args[self.sprite_sym] += function_symbol.parms
            self.ctx.sprites_func[self.sprite_sym].append(function_symbol)
            self.visit_function(function_node, function_symbol)
        self.scope = self.scope.pop()

    def declare_sprite_types(self, node:stmt.SpriteDeclStmt):
        sprite_symbol = self.scope.get_global().sym.get(node.name.ident)
        if not isinstance(sprite_symbol, symbol.SpriteSymbol):
            return
        for function_symbol, function_node in zip(sprite_symbol.functions, node.functions):
            self.ctx.func_type[function_symbol] = types.Function(
                self.TypeDef2Type(function_node.result),
                [self.TypeDef2Type(parameter.type) for parameter in function_node.params]
            )

    def visit_class(self, node:stmt.ClassDeclStmt):
        # no
        # getter
        sym_cls = self.ctx.types[node.name.ident]
        previous_class = self.current_class
        self.current_class = sym_cls
        # fuckin'program
        self.scope = self.scope.push()
        # for mb, ms in zip(node.member, sym_cls.member): # ms looks like Microsoft.
        # Register every field and method before resolving initializers,
        # so an initializer may reference other fields of the new object
        # (in any declaration order) and call its methods.  Initializers
        # run at ``new`` time in declaration order; a field read before
        # its own initializer has run yields its default value.
        for i in range(len(node.member)):
            mb, ms = node.member[i], sym_cls.member[i]
            tp:types.Type = self.TypeDef2Type(mb.contract)
            if isinstance(tp, types.ListType):
                self.CallError("クラスの list 型フィールドはまだサポートされていません。", mb)
                continue
            self.ctx.member_type[ms] = tp
            mb.tp = tp
            mb.name.sym = ms
            self.scope.sym[mb.name.ident] = ms
        for method_symbol, method_node in zip(sym_cls.method, node.method):
            self.scope.sym[method_symbol.fnc.name] = method_symbol
            parms = [
                self.TypeDef2Type(parameter.type)
                for parameter in method_node.params
            ]
            for parameter_symbol, parameter_type in zip(
                method_symbol.fnc.parms, parms
            ):
                self.ctx.args_type[parameter_symbol] = parameter_type
            self.ctx.method_type[method_symbol] = types.Function(
                self.TypeDef2Type(method_node.result), parms
            )
        for i in range(len(node.member)):
            mb, ms = node.member[i], sym_cls.member[i]
            if mb.left:
                if (tp_left := self.visit_expr(mb.left)):
                    if self.ctx.member_type[ms] != tp_left:
                        self.CallError(f"型が違います。設定元:{self.ctx.member_type[ms]}, 検知先: {tp_left}", node)
                        return
        # for md,cmd in zip(node.method, sym_cls.method):
        for i in range(len(node.method)):
            md, cmd = node.method[i], sym_cls.method[i]
            # md looks like MDMA
            sym = cmd # command prompt
            self.scope = self.scope.push()# push | new scope
            parms: list[types.Type] = []
            # for i, j in zip(sym.parms, md.params): # fuckin'program
            for j in range(len(sym.fnc.parms)): # fuckin'program
                sp = sym.fnc.parms[j]
                mp = md.params[j]
                self.scope.sym[sp.name] = sp
                self.ctx.args_type[sp] = self.TypeDef2Type(mp.type)
                parms.append(self.ctx.args_type[sp]) # what !?
            # symbol
            tp_:types.Function = types.Function(
                self.TypeDef2Type(md.result),
                parms
            )
            md.tp = tp_;self.ctx.method_type[sym] = tp_
            self.ret_tp = tp_.ret
            res = self.visit_stmt(md.body) # body
            if not res: # trueならok
                self.CallError("functionから帰りません。", node)
            self.scope = self.scope.pop()# pop
            self.ret_tp = None
        self.scope = self.scope.pop()# pop corn🍿
        self.current_class = previous_class
        return

    def visit_expr(self, node:expr.Expr) -> types.Type | None:
        match(node):
            case expr.Variable():
                sym = self.scope.lookup(node.ident)
                node.sym = sym
                if not sym: # if none
                    builtin = BUILTIN_FUNCTIONS.get(node.ident)
                    if builtin:
                        return types.Function(builtin[0], builtin[1])
                    self.CallError("symbolが不明。宣言されていません。", node)
                    return None
                if sym in self.ctx.val_type:# in variable
                    # ok
                    if isinstance(sym, symbol.VariableSymbol) and isinstance(sym.decl, stmt.VariableDeclStmt):
                        return sym.decl.tp
                    if isinstance(sym, symbol.VariableSymbol) and isinstance(sym.decl, stmt.ForEachStmt):
                        sym_ = sym.decl.variable.sym
                        if isinstance(sym_, symbol.VariableSymbol):
                            return self.ctx.val_type[sym_]
                    # else:
                elif sym in self.ctx.func_type: # tp looks like toilet paper.
                    if isinstance(sym, symbol.FunctionSymbol):
                        # declare_sprite_types registers every sprite function
                        # before any body is visited, so forward calls must use
                        # Context rather than waiting for decl.tp to be set.
                        return self.ctx.func_type[sym]
                    # else:
                elif sym in self.ctx.types.values() and isinstance(sym, symbol.ClassSymbol):
                    # self.ctx.func_type looks like fuck_type
                    return types.UserDefType(sym=sym)
                elif sym in self.ctx.args_type and isinstance(sym, symbol.ArgsSymbol):
                    return self.ctx.args_type[sym]
                elif sym in self.ctx.method_type and isinstance(sym, symbol.MethodSymbol):
                    return self.ctx.method_type[sym]
                elif sym in self.ctx.member_type and isinstance(sym, symbol.MemberSymbol):
                    return self.ctx.member_type[sym]
                self.CallError(f"不明なエラー！！！", node, help = [KinakoHelp(f"scope:{self.ctx}"), KinakoHelp(f"symbol:{sym}#{f"{id(sym):x}"[-4:]}")]) # fuckin error
                return None
            case expr.BinaryExpr():
                lt = self.visit_expr(node.left)
                rt = self.visit_expr(node.right)
                if not (lt and rt):
                    self.CallTypeError("型演算が失敗しました。", node)
                    return None
                if node.op in (expr.BinaryKind.LOGIC_AND, expr.BinaryKind.LOGIC_OR):
                    if isinstance(lt, types.BooleanType) and isinstance(rt, types.BooleanType):
                        return types.BooleanType()
                    self.CallTypeError("論理演算は boolean 型どうしにだけ適用できます。", node)
                    return types.BooleanType() if self.force_type else None
                if isinstance(lt, types.NumberType) and isinstance(rt, types.NumberType):
                    return types.NumberType()
                self.CallTypeError("算術演算は number 型どうしにだけ適用できます。", node)
                return types.NumberType() if self.force_type else None
            case expr.LogicExpr():
                lt = self.visit_expr(node.left)
                rt = self.visit_expr(node.right)
                if not (lt and rt):
                    self.CallError(f"型演算が失敗しました。", node)
                    return None
                if lt == rt:
                    return types.BooleanType()
                self.CallError(f"型が違います。{lt}と{rt}", node)
            case expr.AssignExpr():
                if not isinstance(node.left, expr.AccessExpr|expr.Variable):
                    self.CallError("代入可能値ではありません", node)
                lt = self.visit_expr(node.left)
                rt = self.visit_expr(node.right)
                if not (lt and rt):
                    self.CallTypeError("型演算が失敗しました。", node)
                    return None
                if node.op is not expr.AssignKind.ASSIGN:
                    if isinstance(lt, types.NumberType) and isinstance(rt, types.NumberType):
                        return lt
                    if (
                        node.op is expr.AssignKind.PLUS
                        and isinstance(lt, types.StringType)
                        and isinstance(rt, types.StringType)
                    ):
                        return lt
                    self.CallTypeError(
                        f"複合代入は number 型どうし（+= は string 型どうしも可）にだけ適用できます。{lt}と{rt}",
                        node,
                    )
                    return lt if self.force_type else None
                if lt == rt:
                    return lt
                self.CallTypeError(f"型が違います。{lt}と{rt}", node)
                return lt if self.force_type else None
            case expr.RangeExpr():
                start = self.visit_expr(node.start)
                end = self.visit_expr(node.end)
                if isinstance(start, types.NumberType) and isinstance(end, types.NumberType):
                    return types.RangeType()
                self.CallTypeError("数値範囲の両端は number 型である必要があります。", node)
                return types.RangeType() if self.force_type else None
            case expr.UnaryExpr():
                operand_type = self.visit_expr(node.expr)
                if node.op is expr.UnaryKind.NOT:
                    if not isinstance(operand_type, types.BooleanType):
                        self.CallTypeError("単項 ! は boolean 型にだけ適用できます。", node)
                        return types.BooleanType() if self.force_type else None
                    return types.BooleanType()
                if not isinstance(operand_type, types.NumberType):
                    self.CallTypeError("単項 + / - は number 型にだけ適用できます。", node)
                    return types.NumberType() if self.force_type else None
                return operand_type

            case expr.CallExpr():
                # 関数呼び出し (foo(a, b))
                call = self.visit_expr(node.call)
                type_list: list[types.Type] = []
                for i in node.args:
                    i_t = self.visit_expr(i)
                    if i_t:
                        type_list.append(i_t)
                    else:
                        self.CallError(f"不明な値。{i}", node)
                        return
                if not isinstance(call, types.Function):
                    self.CallError(f"呼び出し不可能な型, {call}", node.call)
                    return
                if len(type_list) != len(call.parms):
                    self.CallError(
                        f"引数の個数が一致しません。期待: {len(call.parms)}個, 実際: {len(type_list)}個",
                        node
                    )
                    return None

                mismatches:list[str] = []
                for i, (actual, expected) in enumerate(zip(type_list, call.parms)):
                    if actual != expected:
                        mismatches.append(f"第{i + 1}引数 (期待: {expected}, 実際: {actual})")

                if mismatches:
                    error_msg = "引数の型が一致しません:\n  - " + "\n  - ".join(mismatches)
                    self.CallError(error_msg, node)
                    return None
                # 製鋼
                return call.ret
            case expr.IndexExpr():
                # 配列・リストアクセス (arr[i])
                base = self.visit_expr(node.expr)
                idx = self.visit_expr(node.index)
                if not isinstance(idx, types.NumberType):
                    self.CallError(f"インデックスアクセスはnumberが強制されます{idx}", node)
                    return None
                if not isinstance(base, types.ListType):
                    self.CallError(f"添え字不可能な値, {base}", node)
                    return None
                return base.element

            case expr.MemberExpr():
                if isinstance(node.expr, expr.Variable):
                    sprite = self.scope.lookup(node.expr.ident)
                    if isinstance(sprite, symbol.SpriteSymbol):
                        node.expr.sym = sprite
                        for function_symbol in sprite.functions:
                            if function_symbol.name == node.member.ident:
                                node.member.sym = function_symbol
                                return self.ctx.func_type.get(function_symbol)
                        self.CallError(f"Sprite '{sprite.name}' に関数 '{node.member.ident}' はありません", node)
                        return None
                # メンバーアクセス (obj.field)
                base = self.visit_expr(node.expr)
                if not base: # eq if base is not none
                    self.CallError("不明な型", node)
                    return
                # ok
                match (base):
                    case types.UserDefType():
                        sym = base.sym
                        if sym not in set(self.ctx.types.values()) or not isinstance(sym, symbol.ClassSymbol):
                            self.CallError("不明[Errrorororoororororor]", node)
                            return None
                        mm = [i.val.name for i in sym.member]
                        mb = [i.fnc.name for i in sym.method]
                        if node.member.ident in mm:
                            # ok
                            idx = mm.index(node.member.ident)
                            node.member.sym = sym.member[idx]
                            return self.ctx.member_type[sym.member[idx]]
                        if node.member.ident in mb:
                            # ok
                            idx = mb.index(node.member.ident)
                            node.member.sym = sym.method[idx]
                            return self.ctx.method_type[sym.method[idx]]
                        # うんこ(Unknown)
                        self.CallError("不明なメンバー名", node)
                    case types.NumberType():
                        pass
                    case types.ListType():
                        if node.member.ident == "push":
                            return types.Function(types.BooleanType(), [base.element])
                        if node.member.ident == "pop":
                            return types.Function(base.element, [])
                        if node.member.ident == "length":
                            return types.Function(types.NumberType(), [])
                        if node.member.ident == "clear":
                            return types.Function(types.NumberType(), [])
                        if node.member.ident == "insert":
                            return types.Function(types.NumberType(), [types.NumberType(), base.element])
                        if node.member.ident == "remove":
                            return types.Function(types.NumberType(), [types.NumberType()])
                        if node.member.ident == "contains":
                            return types.Function(types.BooleanType(), [base.element])
                        if node.member.ident == "indexOf":
                            return types.Function(types.NumberType(), [base.element])
                        self.CallError(
                            f"リストに '{node.member.ident}' というメソッドはありません。"
                            "使えるのは push / pop / length / clear / insert / remove / contains / indexOf です",
                            node.member,
                        )
                        return None
                    case types.StringType():
                        pass
                    case types.BooleanType():
                        pass
                    case _:
                        raise
            case expr.ThisExpr():
                if self.current_class is None:
                    self.CallError("this はクラスのメソッド内でのみ使えます", node)
                    return None
                return types.UserDefType(self.current_class)
            case expr.BoolLiteral():
                return types.BooleanType()

            case expr.IntLiteral():
                return types.NumberType()

            case expr.FloatLiteral():
                return types.NumberType()

            case expr.StringLiteral():
                return types.StringType()

            case expr.NewExpr():
                return self.TypeDef2Type(node.types)

            case _:
                pass
