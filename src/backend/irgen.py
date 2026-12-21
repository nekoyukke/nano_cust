from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass, field

_type = type

import src.frontend.ast.expr as expr
import src.frontend.ast.stmt as stmt
import src.frontend.ast.base as base

from src.frontend.ast.context import Context
import src.frontend.ast.symbol as symbol
import src.frontend.ast.type as type

from src.backend.ir.boolexpr import *
from src.backend.ir.expr import *
from src.backend.ir.flow import *
from src.backend.ir.instr import *
from src.backend.ir.list import *
from src.backend.ir.module import *
from src.backend.ir.stmt import *
from src.backend.ir.value import *


@dataclass
class Expr_Result():
    exp:Expr
    stmt: list[Stmt] = field(default_factory=list[Stmt])


BOOLEAN_BUILTIN_REPORTERS = {"KeyPressed", "MousePressed", "Contains"}
VALUE_BUILTIN_REPORTERS = {
    "MouseX", "MouseY", "Random", "Join", "ToString", "ToNumber",
    "LetterOf", "TextLength", "Round",
    "Abs", "Floor", "Ceil", "Sqrt", "Sin", "Cos", "Tan", "Asin", "Acos",
    "Atan", "Ln", "Log", "Exp", "Exp10", "Timer", "Tempo", "Volume",
}

class IRGenerator:
    def __init__(self, Program:stmt.ProgramStmt, source:str, ctx:Context) -> None:
        self.module = Module([], None)
        self.program:stmt.ProgramStmt = Program
        self.ctx:Context = ctx
        # fuckin containers
        # fuckint meens "fuck int" and "fuckin t"
        
        # symbolの変換
        # A class method is emitted once per source sprite because every
        # sprite owns its own Scratch variables and runtime lists.
        self.module_function: dict[tuple[symbol.FunctionSymbol, int], Function] = {}
        self.function_symbols: dict[Function, symbol.FunctionSymbol] = {}
        self.recursive_components: dict[symbol.FunctionSymbol, int] = {}
        self.call_graph: dict[symbol.FunctionSymbol, set[symbol.FunctionSymbol]] = {}
        # Functions that call no user function at all.  Their calls need no
        # frame even without a hand-written @leaf annotation.
        self.leaf_functions: set[symbol.FunctionSymbol] = set()
        # Per-method hidden-parameter needs: (needs_this, needs_addr).
        self.method_needs: dict[symbol.FunctionSymbol, tuple[bool, bool]] = {}
        # Callees whose result is captured at some call site, and callees
        # reached from another sprite.  A function in neither set never has
        # its return-value cell read, so its return stores can be dropped.
        self.captured_callees: set[Function] = set()
        self.cross_callees: set[Function] = set()
        self.current_function_symbol: symbol.FunctionSymbol | None = None
        # Hidden this/address parameter variables of the method whose body
        # is being generated (None outside methods that use them).
        self.current_this: Variable | None = None
        self.current_addr: Variable | None = None
        self.current_annotations: set[str] = set()
        self.sprite_positions: dict[symbol.SpriteSymbol, int] = {}
        # Global transfer lists for cross-sprite list arguments, keyed
        # by parameter index, plus one for a list return value.  These
        # survive across sprites (unlike per-sprite storage).
        self.transfer_lists: dict[int, ListInfo] = {}
        self.return_transfer_list: ListInfo | None = None
        # Lists whose contents a recursive frame must preserve, per
        # (function, sprite): locals, list parameters, and lists
        # generated while lowering the body (for-in copies).
        self.function_saved_lists: dict[
            tuple[symbol.FunctionSymbol, int], list[ListInfo]
        ] = {}
        self.generated_lists: dict[
            tuple[symbol.FunctionSymbol, int], list[ListInfo]
        ] = {}
        self.list_chains: dict[int, list[ListInfo]] = {}
        # sprite整理
        self.sprite: list[Sprite] = []
        # spriteの今のindex
        self.sprite_pos:int = 0
        self._sprite_reset()

    def _sprite_reset(self):
        # sprict 共通ではないっす
        # counts
        self.count = 0
        self.temp_pos = 0
        self.temp_floor = 0
        # variable and lists
        self.return_value: Variable
        self.object_address: ListInfo
        self.alloc_stack: ListInfo
        self.scope_stack: ListInfo
        self.Frame: ListInfo
        self.return_stack: ListInfo
        # Member field lists of every class, and the first field list of
        # each class (its length is the next object address, so its
        # default-value pushes in `new` must be kept even if unread).
        self.member_field_lists: set[int] = set()
        self.address_source_lists: set[int] = set()
        # Handle counter for a fieldless class in a single-class program,
        # where no field list length can serve as the counter.
        self.class_counter: dict[symbol.ClassSymbol, Variable] = {}
        # Temporaries are pooled per function, not per sprite.  A caller
        # temp can be live across a light call (a chunked loop's bound, the
        # left operand of ``f() + g()``), and a sprite-wide pool let the
        # callee's own temps overwrite it -- a 300-iteration chunked loop
        # calling a function stopped at 256 because the callee's result
        # temp replaced the bound.  Distinct pools per function keep light
        # calls safe; recursive calls share the pool but save/restore every
        # variable in their frame.
        self.temp_pools: dict[int | None, list[Variable]] = {}
        self.sprite_variable: dict[symbol.Symbol, Variable] = {}
        self.sprite_list: dict[symbol.Symbol, ListInfo] = {}
        self.list_parameters: dict[symbol.ArgsSymbol, ListInfo] = {}
        self.list_handles: dict[int, Variable] = {}
        self.next_list_handle = 1
        # Compile-time handle number -> concrete Scratch list.  A list value
        # travelling through another list, a return value, or a for-in
        # element is only a handle at runtime, so operations on it dispatch
        # over this registry.
        self.list_handle_numbers: dict[int, ListInfo] = {}
        self.list_handle_number_of: dict[int, int] = {}
        # Stack of objects under construction: (class, handle temp).
        # While a class field initializer is being lowered, ``this`` and
        # bare field references mean the new object, not the enclosing
        # method's receiver.
        self.constructing: list[tuple[symbol.ClassSymbol, Variable]] = []

    def new_variable(self, name:str, es:bool = False) -> Variable:
        """変数追加"""
        self.count+=1
        if es:
            # nc is nano-cust
            return Variable(self.count, self.sprite_pos, "__nc_runtime__."+name)
        return Variable(self.count, self.sprite_pos, name)

    def new_list(self, name:str, nested:None|ListInfo, es:bool = False) -> ListInfo:
        """新しいリスト"""
        self.count+=1
        if es:
            # nc is nano-cust
            name = "__nc_runtime__."+name
        list_info = ListInfo(name, nested)
        if self.current_function_symbol is not None:
            # A list created while lowering a body (a for-in copy) is
            # activation-local in effect: a recursive call made while
            # it is live must not clobber it.
            key = (self.current_function_symbol, self.sprite_pos)
            self.generated_lists.setdefault(key, []).append(list_info)
        return list_info

    def reset_temp(self):
        """tempをリセット（stmt毎を想定）"""
        self.temp_pos = self.temp_floor

    @contextmanager
    def reserve_temps(self):
        """Keep a parent statement's live temporaries while lowering a body."""
        old_floor, old_pos = self.temp_floor, self.temp_pos
        self.temp_floor = self.temp_pos
        try:
            yield
        finally:
            self.temp_floor, self.temp_pos = old_floor, old_pos

    def get_temp(self):
        """あたらしいtempを生成して返す（関数ごとのプールから）"""
        key = (
            id(self.current_function_symbol)
            if self.current_function_symbol is not None
            else None
        )
        pool = self.temp_pools.setdefault(key, [])
        if self.temp_pos >= len(pool):
            # Unique name per cell: Scratch variables are identified by id,
            # but duplicate names would confuse the GUI variable list.
            temp = self.new_variable(
                f"temp{len(pool)}_{self.count + 1}", True
            )
            pool.append(temp)
            self.sprite[self.sprite_pos].variables.append(temp)
        temp = pool[self.temp_pos]
        self.temp_pos += 1
        return temp

    @property
    def single_class(self) -> bool:
        """Whether the program declares exactly one class.

        Then an object's field-list address is simply ``handle - 1``
        (handles start at 1; 0 is null), so no address table is needed.
        """
        return len(self.ctx.types) == 1

    def _analyze_method_needs(self) -> None:
        """Which hidden parameters each method actually needs.

        ``this`` is needed when the body uses the object identity itself;
        the address is needed for implicit/``this.`` field access.  An
        implicit call (``other()`` or ``this.other()``) forwards both, so
        needs propagate along those edges to a fixpoint.  A method that
        needs neither gets no hidden parameters at all.
        """
        from dataclasses import fields as dataclass_fields, is_dataclass

        needs: dict[symbol.FunctionSymbol, list[bool]] = {}
        forwards: dict[symbol.FunctionSymbol, set[symbol.FunctionSymbol]] = {}

        def walk(node: object, entry: list[bool], edges: set) -> None:
            if isinstance(node, expr.CallExpr):
                target = node.call
                if isinstance(target, expr.Variable) and isinstance(
                    target.sym, symbol.MethodSymbol
                ):
                    edges.add(target.sym.fnc)
                    for argument in node.args:
                        walk(argument, entry, edges)
                    return
                if (
                    isinstance(target, expr.MemberExpr)
                    and isinstance(target.expr, expr.ThisExpr)
                    and isinstance(target.member.sym, symbol.MethodSymbol)
                ):
                    edges.add(target.member.sym.fnc)
                    for argument in node.args:
                        walk(argument, entry, edges)
                    return
            if (
                isinstance(node, expr.MemberExpr)
                and isinstance(node.expr, expr.ThisExpr)
                and isinstance(node.member.sym, symbol.MemberSymbol)
            ):
                entry[1] = True
                return
            if isinstance(node, expr.ThisExpr):
                entry[0] = True
                return
            if isinstance(node, expr.Variable) and isinstance(
                node.sym, symbol.MemberSymbol
            ):
                entry[1] = True
                return
            if isinstance(node, (expr.Expr, stmt.Stmt)) and is_dataclass(node):
                for field_info in dataclass_fields(node):
                    walk(getattr(node, field_info.name), entry, edges)
            elif isinstance(node, list):
                for item in node:
                    walk(item, entry, edges)

        for node in self.program.instr:
            if not isinstance(node, stmt.ClassDeclStmt):
                continue
            for method in node.method:
                function_symbol = self._function_symbol(method)
                entry = [False, False]
                edges: set[symbol.FunctionSymbol] = set()
                walk(method.body, entry, edges)
                needs[function_symbol] = entry
                forwards[function_symbol] = edges
        changed = True
        while changed:
            changed = False
            for function_symbol, edges in forwards.items():
                entry = needs[function_symbol]
                for callee in edges:
                    callee_needs = needs.get(callee)
                    if callee_needs is None:
                        continue
                    for index in (0, 1):
                        if callee_needs[index] and not entry[index]:
                            entry[index] = True
                            changed = True
        self.method_needs = {
            function_symbol: (entry[0], entry[1])
            for function_symbol, entry in needs.items()
        }

    def visit(self) -> Module:
        "その名の通り。エントリーポイント"
        self._analyze_recursive_components()
        self._analyze_method_needs()
        # Register sprite functions before generating any body.  This lets a
        # sprite call a function owned by a sprite that appears later in the
        # source file; the placeholder is completed when its owner is visited.
        sprite_index = 0
        for node in self.program.instr:
            if isinstance(node, stmt.SpriteDeclStmt):
                sprite_symbol = self.ctx.sprite[node.name.ident]
                self.sprite_positions[sprite_symbol] = sprite_index
                for function_node in node.functions:
                    if isinstance(function_node.name.sym, symbol.FunctionSymbol):
                        function = Function(
                            function_node.name.ident,
                            [],
                            Block([]),
                        )
                        self.module_function[(function_node.name.sym, sprite_index)] = function
                        self.function_symbols[function] = function_node.name.sym
                sprite_index += 1
        for i in self.program.instr:
            if isinstance(i, stmt.SpriteDeclStmt):
                self.visit_sprite(i)
        if self.ctx.entry:
            for (function_symbol, _), function in self.module_function.items():
                if function_symbol is self.ctx.entry:
                    self.module.entry_point = function
                    break
        self._strip_uncaptured_return_stores()
        self.module.global_lists = [
            *self.transfer_lists.values(),
            *([self.return_transfer_list] if self.return_transfer_list else []),
        ]
        return self.module

    def transfer_list(self, index: int) -> ListInfo:
        if index not in self.transfer_lists:
            self.transfer_lists[index] = ListInfo(
                f"__nc_cross_list_arg_{index}__", None, True
            )
        return self.transfer_lists[index]

    def return_list(self) -> ListInfo:
        if self.return_transfer_list is None:
            self.return_transfer_list = ListInfo(
                "__nc_cross_list_return__", None, True
            )
        return self.return_transfer_list

    def _strip_uncaptured_return_stores(self) -> None:
        """Drop ``return_value = expr`` when nobody reads the result.

        Applies when every call site discards the result and the function
        is never called across sprites (whose handler copies the cell).
        Only pure values are dropped; a Random/Timer reporter still runs.
        """
        from dataclasses import fields as dataclass_fields, is_dataclass

        def strip(block: Block, return_value: Variable) -> None:
            kept: list[Stmt] = []
            for instruction in block.instr:
                if isinstance(instruction, Branch):
                    strip(instruction.true_label, return_value)
                    if instruction.false_label is not None:
                        strip(instruction.false_label, return_value)
                elif isinstance(instruction, While):
                    strip(instruction.body, return_value)
                if (
                    isinstance(instruction, Move)
                    and instruction.result is return_value
                    and self._is_pure(instruction.value)
                ):
                    continue
                kept.append(instruction)
            block.instr = kept

        for sprite in self.module.sprites:
            return_value = next(
                (variable for variable in sprite.variables
                 if variable.name.endswith("__ReturnValue__")),
                None,
            )
            if return_value is None:
                continue
            for function in sprite.func:
                if function in self.captured_callees:
                    continue
                if function in self.cross_callees:
                    continue
                if "inline" in function.annotations:
                    # An inlined body that becomes empty is handled by the
                    # emitter, but keep @inline bodies intact regardless.
                    continue
                strip(function.instr, return_value)

    def _function_symbol(self, node: stmt.FunctionDeclStmt) -> symbol.FunctionSymbol:
        if isinstance(node.name.sym, symbol.MethodSymbol):
            return node.name.sym.fnc
        if isinstance(node.name.sym, symbol.FunctionSymbol):
            return node.name.sym
        raise ValueError(f"unresolved function declaration: {node.name.ident}")

    def _source_functions(self) -> dict[symbol.FunctionSymbol, stmt.FunctionDeclStmt]:
        functions: dict[symbol.FunctionSymbol, stmt.FunctionDeclStmt] = {}
        for node in self.program.instr:
            if isinstance(node, stmt.ClassDeclStmt):
                for function in node.method:
                    functions[self._function_symbol(function)] = function
            elif isinstance(node, stmt.SpriteDeclStmt):
                for function in node.functions:
                    functions[self._function_symbol(function)] = function
        return functions

    def _called_functions_in_expr(self, node: expr.Expr) -> set[symbol.FunctionSymbol]:
        called: set[symbol.FunctionSymbol] = set()

        def visit_expr(current: expr.Expr) -> None:
            match current:
                case expr.CallExpr():
                    target = current.call
                    if isinstance(target, expr.Variable):
                        if isinstance(target.sym, symbol.FunctionSymbol):
                            called.add(target.sym)
                        elif isinstance(target.sym, symbol.MethodSymbol):
                            called.add(target.sym.fnc)
                    elif isinstance(target, expr.MemberExpr):
                        if isinstance(target.member.sym, symbol.FunctionSymbol):
                            called.add(target.member.sym)
                        elif isinstance(target.member.sym, symbol.MethodSymbol):
                            called.add(target.member.sym.fnc)
                        visit_expr(target.expr)
                    for argument in current.args:
                        visit_expr(argument)
                case expr.BinaryExpr() | expr.LogicExpr() | expr.AssignExpr():
                    visit_expr(current.left)
                    visit_expr(current.right)
                case expr.UnaryExpr():
                    visit_expr(current.expr)
                case expr.IndexExpr():
                    visit_expr(current.expr)
                    visit_expr(current.index)
                case expr.MemberExpr():
                    visit_expr(current.expr)

        visit_expr(node)
        return called

    def _called_functions_in_stmt(self, node: stmt.Stmt) -> set[symbol.FunctionSymbol]:
        called: set[symbol.FunctionSymbol] = set()

        def visit_stmt(current: stmt.Stmt) -> None:
            match current:
                case stmt.BlockStmt():
                    for instruction in current.instr:
                        visit_stmt(instruction)
                case stmt.VariableDeclStmt():
                    if current.left:
                        called.update(self._called_functions_in_expr(current.left))
                case stmt.ExprStmt() | stmt.ReturnStmt():
                    called.update(self._called_functions_in_expr(current.expr))
                case stmt.Ifstmt():
                    called.update(self._called_functions_in_expr(current.cond))
                    visit_stmt(current.then_stmt)
                    if current.else_stmt:
                        visit_stmt(current.else_stmt)
                case stmt.WhileStmt():
                    called.update(self._called_functions_in_expr(current.cond))
                    visit_stmt(current.loop)
                case stmt.ForEachStmt():
                    called.update(self._called_functions_in_expr(current.iterator))
                    visit_stmt(current.loop)
                case stmt.SaveNode() | stmt.UnSaveNode():
                    called.update(self._called_functions_in_expr(current.source))

        visit_stmt(node)
        return called

    def _analyze_recursive_components(self) -> None:
        """Find direct and indirect recursion with Tarjan's SCC algorithm."""
        functions = self._source_functions()
        graph = {
            function: self._called_functions_in_stmt(node.body) & functions.keys()
            for function, node in functions.items()
        }
        # A ``new`` also runs the class's field initializers, so calls in
        # them are edges from every function that constructs the class.
        # Without this, h -> new K -> initializer -> f -> h would look
        # acyclic and h's frame would not be saved across the call.
        initializer_callees: dict[str, set[symbol.FunctionSymbol]] = {}
        for node in self.program.instr:
            if isinstance(node, stmt.ClassDeclStmt):
                called: set[symbol.FunctionSymbol] = set()
                for member in node.member:
                    if member.left is not None:
                        called.update(
                            self._called_functions_in_expr(member.left)
                        )
                initializer_callees[node.name.ident] = (
                    called & functions.keys()
                )

        def constructed_classes(node: object) -> set[str]:
            found: set[str] = set()
            if isinstance(node, expr.NewExpr) and isinstance(
                node.types, base.UserDef_TypeDef
            ):
                found.add(node.types.name)
            get_child = getattr(node, "get_child", None)
            if get_child is not None:
                for child in get_child():
                    found.update(constructed_classes(child))
            elif isinstance(node, list):
                for child in node:
                    found.update(constructed_classes(child))
            return found

        for function, node in functions.items():
            for class_name in constructed_classes(node.body):
                graph[function].update(
                    initializer_callees.get(class_name, set())
                )
        self.call_graph = graph
        self.leaf_functions = {
            function for function, callees in graph.items() if not callees
        }
        index = 0
        stack: list[symbol.FunctionSymbol] = []
        on_stack: set[symbol.FunctionSymbol] = set()
        indexes: dict[symbol.FunctionSymbol, int] = {}
        lowlinks: dict[symbol.FunctionSymbol, int] = {}
        component_id = 0

        def visit(function: symbol.FunctionSymbol) -> None:
            nonlocal index, component_id
            indexes[function] = index
            lowlinks[function] = index
            index += 1
            stack.append(function)
            on_stack.add(function)

            for callee in graph[function]:
                if callee not in indexes:
                    visit(callee)
                    lowlinks[function] = min(lowlinks[function], lowlinks[callee])
                elif callee in on_stack:
                    lowlinks[function] = min(lowlinks[function], indexes[callee])

            if lowlinks[function] != indexes[function]:
                return
            component: list[symbol.FunctionSymbol] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member is function:
                    break
            if len(component) > 1 or function in graph[function]:
                for member in component:
                    self.recursive_components[member] = component_id
                component_id += 1

        for function in graph:
            if function not in indexes:
                visit(function)

    def _requires_call_frame(self, callee: Function) -> bool:
        if self.current_function_symbol is None:
            return True
        callee_symbol = self.function_symbols.get(callee)
        if callee_symbol is None:
            return True
        component = self.recursive_components.get(self.current_function_symbol)
        return component is not None and component == self.recursive_components.get(callee_symbol)

    def visit_sprite(self, node:stmt.SpriteDeclStmt):
        """sprite作る"""
        # sprict 共通ではないっす
        self._sprite_reset()
        sym = self.ctx.sprite[node.name.ident]
        self.make_sprite(sym)
        function_nodes: list[stmt.FunctionDeclStmt] = []
        for i in self.program.instr:
            if isinstance(i, stmt.ClassDeclStmt):
                function_nodes.extend(i.method)
        function_nodes.extend(node.functions)

        # 関数本体を生成する前に、すべての関数オブジェクトを登録する。
        # これにより再帰・前方参照を直接Function参照として表現できる。
        funcs = [self.declare_function(i) for i in function_nodes]
        self._prematerialize_list_storage(function_nodes)
        self._register_saved_lists(function_nodes)
        self._build_cross_handler_blocks(node, funcs)
        # Sprite field initializers become the sprite's init block.  The
        # emitter runs Main's init before main, and every other sprite's
        # init through a broadcast-and-wait before main starts, so fields
        # are ready before any function can observe them.
        init_instructions: list[Stmt] = []
        for field_node in node.fields:
            init_instructions.extend(self.visit_stmt(field_node))
        self.sprite[self.sprite_pos].init = Block(init_instructions)
        for function, function_node in zip(funcs, function_nodes):
            old_function_symbol = self.current_function_symbol
            old_annotations = self.current_annotations
            old_this, old_addr = self.current_this, self.current_addr
            self.current_function_symbol = self._function_symbol(function_node)
            self.current_annotations = set(function_node.annotations)
            hidden = function.params[
                len(function.params) - function.hidden_this - function.hidden_addr:
            ]
            self.current_this = hidden[0] if function.hidden_this else None
            self.current_addr = (
                hidden[function.hidden_this] if function.hidden_addr else None
            )
            self.temp_pos = 0
            self.temp_floor = 0
            function.instr = self.visit_stmt_entry(function_node.body)
            self.current_function_symbol = old_function_symbol
            self.current_annotations = old_annotations
            self.current_this, self.current_addr = old_this, old_addr
        self._prune_unread_field_pushes(funcs)
        # make_sprite() already registered the real target in module.sprites.
        # Appending a second Sprite here used to discard the runtime lists and
        # leave each source sprite represented twice.
        target = self.sprite[self.sprite_pos]
        target.func = funcs

    def _prematerialize_list_storage(
        self, function_nodes: list[stmt.FunctionDeclStmt]
    ) -> None:
        """Create every list local's storage before generating any body.

        Handle dispatch needs the complete registry up front: a body may
        index into a list that was declared inside another function and
        reached through a nested list or a return value.
        """
        def walk(node: object) -> None:
            if isinstance(node, stmt.VariableDeclStmt):
                if isinstance(node.tp, type.ListType) and node.name.sym is not None:
                    self.get_val_list(node.name.sym)
            get_child = getattr(node, "get_child", None)
            if get_child is not None:
                for child in get_child():
                    walk(child)
        for function_node in function_nodes:
            walk(function_node.body)

    def _register_saved_lists(
        self, function_nodes: list[stmt.FunctionDeclStmt]
    ) -> None:
        """Lists whose contents a recursive frame must preserve.

        Local lists and list parameters are activation-local in effect
        but live in sprite-wide Scratch lists, so a recursive call that
        declares or receives its own would otherwise destroy the
        caller's contents.  Sprite fields and object field lists are
        deliberately excluded: their sharing (including the observed
        rollback of scalar sprite fields) is existing semantics.
        """
        for function_node in function_nodes:
            function_symbol = self._function_symbol(function_node)
            saved: list[ListInfo] = []
            seen: set[int] = set()

            def add(list_info: ListInfo) -> None:
                for item in self.list_chains.get(id(list_info), [list_info]):
                    if id(item) not in seen:
                        seen.add(id(item))
                        saved.append(item)

            for parameter in function_symbol.parms:
                if parameter in self.list_parameters:
                    add(self.list_parameters[parameter])

            def walk(node: object) -> None:
                if (
                    isinstance(node, stmt.VariableDeclStmt)
                    and isinstance(node.tp, type.ListType)
                    and node.name.sym is not None
                ):
                    storage = self.get_val_list(node.name.sym)
                    if isinstance(storage, ListInfo):
                        add(storage)
                get_child = getattr(node, "get_child", None)
                if get_child is not None:
                    for child in get_child():
                        walk(child)

            walk(function_node.body)
            key = (function_symbol, self.sprite_pos)
            self.function_saved_lists[key] = saved

    def _build_cross_handler_blocks(
        self, node: stmt.SpriteDeclStmt, funcs: list[Function]
    ) -> None:
        """Copy-in/copy-out blocks for cross-sprite list arguments.

        The caller copies each list argument into a global (stage)
        transfer list before broadcasting; the handler copies it into
        the parameter list, and copies it back afterwards so mutations
        reach the caller, mirroring same-sprite copy-in/copy-out.  A
        list return value travels back through its own transfer list.
        Nested lists transfer only their outer level (inner elements
        are handle numbers from the callee sprite's registry).
        """
        sprite_functions = {
            self._function_symbol(function_node)
            for function_node in node.functions
        }
        for function in funcs:
            function_symbol = self.function_symbols[function]
            if function_symbol not in sprite_functions:
                continue
            list_params = [
                (index, parameter)
                for index, parameter in enumerate(function_symbol.parms)
                if parameter in self.list_parameters
            ]
            function_type = self.ctx.func_type.get(function_symbol)
            returns_list = (
                function_type is not None
                and isinstance(function_type.ret, type.ListType)
            )
            if not list_params and not returns_list:
                continue
            old_symbol = self.current_function_symbol
            old_annotations = self.current_annotations
            self.current_function_symbol = function_symbol
            self.current_annotations = set(function.annotations)
            self.temp_pos = 0
            self.temp_floor = 0
            pre: list[Stmt] = []
            post: list[Stmt] = []
            for index, parameter in list_params:
                destination = self.list_parameters[parameter]
                pre.extend(self.copy_list(
                    self.transfer_list(index), destination
                ))
                handle = self.list_handles.get(id(destination))
                number = self.list_handle_number_of.get(id(destination))
                if handle is not None and number is not None:
                    pre.append(Move(handle, ImmExpr(Number(number))))
                post.extend(self.copy_list(
                    destination, self.transfer_list(index)
                ))
            if returns_list:
                destination = self.return_list()
                post.append(ListReset(destination))
                post.extend(self.dispatch_on_handle(
                    VariableExpr(self.return_value),
                    lambda candidate, destination=destination: self.copy_list(
                        candidate, destination
                    ),
                ))
            function.cross_pre = Block(pre)
            function.cross_post = Block(post)
            self.current_function_symbol = old_symbol
            self.current_annotations = old_annotations

    def _prune_unread_field_pushes(self, funcs: list[Function]) -> None:
        """Drop default-value pushes for fields nobody ever reads.

        ``new`` pushes a default into every member field list so the
        address index exists.  For a write-only (or untouched) field the
        push is unobservable -- a later replace-item beyond the list
        length is a Scratch no-op -- except for each class's first field,
        whose list length is the next object address.
        """
        from dataclasses import fields as dataclass_fields, is_dataclass

        read_lists: set[int] = set()

        def collect(value: object) -> None:
            if isinstance(value, (Function, Sprite, Module)):
                return
            if isinstance(value, ListGet):
                read_lists.add(id(value.list_id))
            if is_dataclass(value):
                for field_info in dataclass_fields(value):
                    collect(getattr(value, field_info.name))
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        for function in funcs:
            collect(function.instr)
        collect(self.sprite[self.sprite_pos].init)

        def prune(block: Block) -> None:
            kept: list[Stmt] = []
            for instruction in block.instr:
                if isinstance(instruction, Branch):
                    prune(instruction.true_label)
                    if instruction.false_label is not None:
                        prune(instruction.false_label)
                elif isinstance(instruction, While):
                    prune(instruction.body)
                if (
                    isinstance(instruction, ListPush)
                    and id(instruction.list_id) in self.member_field_lists
                    and id(instruction.list_id) not in read_lists
                    and id(instruction.list_id) not in self.address_source_lists
                ):
                    continue
                kept.append(instruction)
            block.instr = kept

        for function in funcs:
            prune(function.instr)
        prune(self.sprite[self.sprite_pos].init)

    def make_sprite(self, sym: symbol.SpriteSymbol):
        """sprite用の環境を作っちゃう"""
        sprite = Sprite([], [], [], sym.name)
        self.sprite.append(sprite)
        self.module.sprites.append(sprite)
        self.sprite_pos = len(self.sprite) - 1
        self.make_runtime()
        self.make_storage(sym)

    def make_runtime(self,):
        """runtimeを作る"""
        # need neet now cow
        self.make_runtime_variable()
        self.make_runtime_list()
        return

    def make_runtime_variable(self):
        """特に変数"""
        # No global current-object cells: methods receive this/address as
        # hidden custom-block arguments, which are per-call in Scratch.
        self.return_value = self.new_variable("__ReturnValue__", True)
        self.sprite[self.sprite_pos].variables.append(self.return_value)
        return

    def make_runtime_list(self):
        """オブジェクト関連"""
        # The address table is only needed with several classes; with one
        # class the address is handle - 1.  Lists that end up unused are
        # filtered out by the emitter, so creating them here is harmless.
        self.object_address: ListInfo = self.new_list("__Object_Address__", None, True)
        self.alloc_stack: ListInfo = self.new_list("__AllocStack__", None, True)
        self.scope_stack: ListInfo = self.new_list("__Scope_Stack__", None, True)
        self.Frame: ListInfo = self.new_list("__Frame__", None, True)
        self.return_stack: ListInfo = self.new_list("__ReturnStack__", None, True)
        self.sprite[self.sprite_pos].lists.append(self.object_address)
        self.sprite[self.sprite_pos].lists.append(self.alloc_stack)
        self.sprite[self.sprite_pos].lists.append(self.scope_stack)
        self.sprite[self.sprite_pos].lists.append(self.Frame)
        self.sprite[self.sprite_pos].lists.append(self.return_stack)
        return

    def make_storage(self, sym: symbol.SpriteSymbol):
        """ストレージ生成"""
        # 特に変数
        for i in self.ctx.sprites_variable[sym]:
            self._register_storage_item(i, self.ctx.val_type[i], sym)
        # 特にclass
        for cls in self.ctx.types.values():
            for index, member in enumerate(cls.member):
                self._register_storage_item(member, self.ctx.member_type[member], sym)
                field_list = self.sprite_list[member]
                self.member_field_lists.add(id(field_list))
                if index == 0:
                    self.address_source_lists.add(id(field_list))
            if not cls.member and self.single_class:
                counter = self.new_variable(f"{cls.name}.__count__", True)
                self.class_counter[cls] = counter
                self.sprite[self.sprite_pos].variables.append(counter)

    def _register_storage_item(self, item: symbol.VariableSymbol | symbol.MemberSymbol | str, tp: type.Type, sym:symbol.Symbol):
        """ストレージアイテムを保存"""
        name = self._storage_name(item)
        if isinstance(item, symbol.MemberSymbol):
            storage = self.new_list(name, None)
            self.sprite_list[item] = storage
            self.sprite[self.sprite_pos].lists.append(storage)
            return
        if isinstance(tp, type.ListType):
            self._create_nested_lists(name, tp, item if not isinstance(item, str) else sym)
            return
        variable = self.new_variable(name)
        if not isinstance(item, str):
            self.sprite_variable[item] = variable
        self.sprite[self.sprite_pos].variables.append(variable)

    def _create_nested_lists(
        self,
        name: str,
        tp: type.ListType,
        storage_symbol: symbol.Symbol,
    ):
        """Create the concrete Scratch lists needed for a nested list value."""
        current_list = self.new_list(name, None)
        self.sprite[self.sprite_pos].lists.append(current_list)
        self.sprite_list[storage_symbol] = current_list
        # A list value is passed as a scalar handle.  The current direct-list
        # storage uses this stable handle as its reference identity; the arena
        # allocator can retain the same public handle convention.
        handle = self.new_variable(f"{name}.__handle__")
        self.list_handles[id(current_list)] = handle
        self.sprite[self.sprite_pos].variables.append(handle)
        if not name.startswith("__nc_runtime__"):
            number = self.next_list_handle
            self.next_list_handle += 1
            self.list_handle_numbers[number] = current_list
            self.list_handle_number_of[id(current_list)] = number
        chain = [current_list]
        current_name = f"{name}.__inner__"
        current_tp = tp.element
        while isinstance(current_tp, type.ListType):
            current_list = self.new_list(current_name, current_list)
            self.sprite[self.sprite_pos].lists.append(current_list)
            chain.append(current_list)
            current_name = f"{current_name}.__inner__"
            current_tp = current_tp.element
        self.list_chains[id(chain[0])] = chain

    def _storage_name(self, item: symbol.VariableSymbol | symbol.MemberSymbol | str | symbol.MethodSymbol | symbol.ArgsSymbol) -> str:
        """ストレージ名を生成"""
        if isinstance(item, str):
            return "__nc_runtime__"+item+f"{id(item):x}"[-4:]
        # なんで過去の私memberとmethodのメンバ統一しない？？？？？？
        if isinstance(item, symbol.MemberSymbol):
            return f"{item.cls.name}.__member__.{item.val.name}"+f"{id(item):x}"[-4:]
        if isinstance(item, symbol.MethodSymbol):
            return f"{item.cls.name}.__method__.{item.fnc.name}"+f"{id(item):x}"[-4:]
        if isinstance(item, symbol.ArgsSymbol):
            return f"{item.name}.__at__.{item.idx}"+f"{id(item):x}"[-4:]
        return item.name+f"{id(item):x}"[-4:]

    def declare_function(self, node:stmt.FunctionDeclStmt, inner_name:str | None = None) -> Function:
        """関数の空IRを生成して登録する。本文は後で生成する。"""
        if not isinstance(node.name.sym, symbol.FunctionSymbol | symbol.MethodSymbol):
            raise RuntimeError(node.name.sym)
        elif isinstance(node.name.sym, symbol.MethodSymbol):
            sym = node.name.sym.fnc
        else:
            sym = node.name.sym
        args:list[Variable] = []
        for p in sym.parms:
            name = self._storage_name(p)
            val = self.new_variable(name)
            self.sprite_variable[p] = val
            self.sprite[self.sprite_pos].variables.append(val)
            args.append(val) # おいしい
            if isinstance(self.ctx.args_type[p], type.ListType):
                list_param = self.new_list(self._storage_name(p) + ".__list__", None)
                self.list_parameters[p] = list_param
                self.sprite[self.sprite_pos].lists.append(list_param)
                # The parameter list gets the caller's handle at call time, so
                # passing it onward, returning it, or storing it in another
                # list keeps referring to the same logical list.
                handle = self.new_variable(self._storage_name(p) + ".__handle__")
                self.list_handles[id(list_param)] = handle
                self.sprite[self.sprite_pos].variables.append(handle)
                # Register the parameter list itself for handle dispatch:
                # a cross-sprite call fills it through the global
                # transfer list and stamps this number as its handle, so
                # passing it onward or returning it dispatches here.
                number = self.next_list_handle
                self.next_list_handle += 1
                self.list_handle_numbers[number] = list_param
                self.list_handle_number_of[id(list_param)] = number
        hidden_this = hidden_addr = False
        if isinstance(node.name.sym, symbol.MethodSymbol):
            hidden_this, hidden_addr = self.method_needs.get(sym, (False, False))
            # Hidden trailing parameters.  They are also sprite variables
            # so an @inline expansion can store into them and read them
            # back as ordinary variables; in a normal procedure body the
            # emitter renders them as argument reporters.
            if hidden_this:
                this_var = self.new_variable("__nc_this__", True)
                self.sprite[self.sprite_pos].variables.append(this_var)
                args.append(this_var)
            if hidden_addr:
                addr_var = self.new_variable("__nc_addr__", True)
                self.sprite[self.sprite_pos].variables.append(addr_var)
                args.append(addr_var)
        # Qualify method names with their class: Scratch identifies a
        # custom block by its proccode within a sprite, so two classes
        # with a same-named method (or a sprite function of that name)
        # would otherwise collide and call the wrong body.
        if isinstance(node.name.sym, symbol.MethodSymbol):
            name = f"{node.name.sym.cls.name}.{node.name.ident}"
        else:
            name = node.name.ident
        if inner_name:
            name += inner_name
        function_key = (sym, self.sprite_pos)
        function = self.module_function.get(function_key)
        if function is None:
            function = Function(name, args, Block([]), set(node.annotations))
        else:
            function.name = name
            function.params = args
            function.instr = Block([])
            function.annotations = set(node.annotations)
        function.hidden_this = hidden_this
        function.hidden_addr = hidden_addr
        self.module_function[function_key] = function
        self.function_symbols[function] = sym
        return function

    def get_function(self, sym: symbol.FunctionSymbol, sprite_pos: int | None = None) -> Function:
        key = (sym, self.sprite_pos if sprite_pos is None else sprite_pos)
        return self.module_function[key]

    def visit_function(self, node:stmt.FunctionDeclStmt, inner_name:str | None = None) -> Function:
        """互換用の単発生成。相互参照がある場合はdeclare_functionを先に使う。"""
        function = self.declare_function(node, inner_name)
        function.instr = self.visit_stmt_entry(node.body)
        return function

    def visit_class(self, node:stmt.ClassDeclStmt):
        """クラスの生成、ただ、forを回しているだけ"""
        funcs :list[Function] = []
        for i in node.method:
            funcs += [self.visit_function(i)]
        return funcs

    def visit_stmt_entry(self, node:stmt.Stmt) -> Block:
        """Blockを返す、entry関数"""
        if isinstance(node, stmt.BlockStmt):
            instructions: list[Stmt] = []
            for ast_stmt in node.instr:
                instructions.extend(self.visit_stmt(ast_stmt))
                if isinstance(ast_stmt, stmt.ReturnStmt):
                    # Everything after a return in the same block is
                    # unreachable.  It is still resolved (so name/type
                    # errors there are reported), but never generated:
                    # generating it used to let a second return overwrite
                    # the first one's value.
                    break
            return Block(instructions)
        body = self.visit_stmt(node)
        if isinstance(body, Block):
            return body
        return Block(body)

    def get_type(self, sym:symbol.Symbol) -> type.Type:
        match (sym):
            case symbol.ArgsSymbol():
                return self.ctx.args_type[sym]
            case symbol.VariableSymbol():
                return self.ctx.val_type[sym]
            case symbol.FunctionSymbol():
                return self.ctx.func_type[sym]
            case symbol.MemberSymbol():
                return self.ctx.member_type[sym]
            case symbol.MethodSymbol():
                return self.ctx.method_type[sym]
            case _:
                raise

    def get_default_value(self, sym:symbol.Symbol) -> ImmExpr | None:
        tp = self.get_type(sym)
        if not isinstance(tp, type.BuildinType):
            return None
        match(tp):
            case _:
                pass
        
    def get_val_list(self, sym:symbol.Symbol) -> Variable | ListInfo:
        if isinstance(sym, symbol.ArgsSymbol) and sym in self.list_parameters:
            return self.list_parameters[sym]
        if sym in self.sprite_variable:
            return self.sprite_variable[sym]
        if sym in self.sprite_list:
            return self.sprite_list[sym]
        # Function-local declarations are introduced by the resolver after
        # sprite storage has been prepared.  Materialize their Scratch storage
        # on first use instead of requiring them to be sprite fields.
        if isinstance(sym, symbol.VariableSymbol) and sym in self.ctx.val_type:
            self._register_storage_item(sym, self.ctx.val_type[sym], sym)
            if sym in self.sprite_variable:
                return self.sprite_variable[sym]
            if sym in self.sprite_list:
                return self.sprite_list[sym]
        raise KeyError(sym)

    def default_value(self, tp: type.Type) -> Expr | None:
        match tp:
            case type.NumberType():
                return ImmExpr(Number(0))
            case type.StringType():
                return ImmExpr(String(""))
            case type.BooleanType():
                return ImmExpr(Number(0))  # Scratchではfalse
            case type.UserDefType():
                return ImmExpr(Number(0))  # オブジェクトアドレス0をnull予約
            case type.ListType():
                return None               # ListResetを出す
            case _:
                raise TypeError(f"unsupported type: {tp}")
    
    def yield_check(self) -> tuple[list[Stmt], list[Stmt]]:
        """Periodic frame yield inside warp loops.

        Functions run with Scratch's "run without screen refresh" by
        default, so a long loop would freeze the stage until it finishes.
        Every 256 iterations the loop waits 0 seconds, handing one frame
        back to the renderer.  @unwarp functions already yield every
        iteration, so they get no counter.

        Returns (init, check): init resets the counter and must run once
        before the loop, check runs at the top of each iteration.  The
        reset matters: without it the counter accumulates across calls,
        so a short loop inside a per-frame render (e.g. a raycast DDA
        called once per column) fires Wait(0) in the middle of drawing,
        showing a half-drawn frame -- visible flicker.  With the reset,
        only a single loop entry that itself runs 256+ iterations yields.

        @noyield functions get no yield at all: the caller promises the
        loops terminate quickly (e.g. one frame of drawing), and a
        Wait(0) landing mid-draw would show a half-drawn frame.  The
        trade-off is real -- a @noyield function that loops forever or
        runs long freezes the stage with no redraw.
        """
        if "unwarp" in self.current_annotations:
            return [], []
        if "noyield" in self.current_annotations:
            return [], []
        counter = self.new_cell("yield")
        # The counter only ever increments by one and resets at 256, so a
        # single equality test replaces the >= double comparison.
        init = [Move(counter, ImmExpr(Number(0)))]
        check = [
            Move(counter, Add(VariableExpr(counter), ImmExpr(Number(1)))),
            Branch(
                Eq(VariableExpr(counter), ImmExpr(Number(256))),
                Block([
                    Move(counter, ImmExpr(Number(0))),
                    BuiltinCall("Wait", [ImmExpr(Number(0))]),
                ]),
                None,
            ),
        ]
        return init, check

    def chunked_loop(
        self,
        index: Variable,
        bound: Variable,
        inner_body: list[Stmt],
        chunk_end: Variable | None = None,
    ) -> list[Stmt]:
        """A counted loop split into 256-iteration chunks.

        Warp loops must hand a frame back every 256 iterations.  Checking a
        counter on every iteration costs more than the chunk bookkeeping
        here: the inner loop runs up to 256 iterations with no yield check
        at all, and Wait(0) runs once between chunks.  The bound is the
        caller's already-captured variable, and the index variable is
        re-read by both loop conditions, so a body that assigns the loop
        variable behaves as it did with the plain while form.
        """
        if "unwarp" in self.current_annotations or "noyield" in self.current_annotations:
            return [While(Lt(VariableExpr(index), VariableExpr(bound)), Block(inner_body))]
        if chunk_end is None:
            chunk_end = self.new_cell("chunk_end")
        return [
            While(
                Lt(VariableExpr(index), VariableExpr(bound)),
                Block([
                    Branch(
                        Lt(
                            Add(VariableExpr(index), ImmExpr(Number(256))),
                            VariableExpr(bound),
                        ),
                        Block([Move(
                            chunk_end,
                            Add(VariableExpr(index), ImmExpr(Number(256))),
                        )]),
                        Block([Move(chunk_end, VariableExpr(bound))]),
                    ),
                    While(
                        Lt(VariableExpr(index), VariableExpr(chunk_end)),
                        Block(inner_body),
                    ),
                    Branch(
                        Lt(VariableExpr(index), VariableExpr(bound)),
                        Block([BuiltinCall("Wait", [ImmExpr(Number(0))])]),
                        None,
                    ),
                ]),
            )
        ]

    def stored_value(self, value: Expr, tp: type.Type | None) -> Expr:
        """Normalize a boolean being stored into a scalar cell to 1/0.

        Scratch comparisons produce true/false while literals and defaults
        are 1/0.  Storing ``(bool) + 0`` at every typed boolean storage
        point keeps one representation, so reading a boolean back is a
        single ``== 1`` test instead of checking both spellings.
        """
        if isinstance(tp, type.BooleanType) and isinstance(value, BoolExpr):
            return Add(value, ImmExpr(Number(0)))
        return value

    def visit_stmt(self, node:stmt.Stmt) -> list[Stmt]:
        """Stmtを返すvisiter"""
        # A temporary only needs to survive the source statement that created
        # it.  Nested bodies retain their enclosing statement's live slots.
        self.reset_temp()
        # what the fuck!?
        match(node):
            # 宣言系
            case stmt.VariableDeclStmt():
                sym = node.name.sym
                if not sym:
                    raise
                storage = self.get_val_list(sym)
                if isinstance(storage, ListInfo):
                    handle = self.list_handles.get(id(storage))
                    initial: list[Stmt] = [ListReset(storage)]
                    number = self.list_handle_number_of.get(id(storage))
                    if handle is not None and number is not None:
                        initial.append(Move(handle, ImmExpr(Number(number))))
                    if isinstance(node.left, expr.RangeExpr):
                        start = self.visit_expr(node.left.start)
                        end = self.visit_expr(node.left.end)
                        index = self.new_cell("loop_index")
                        bound = self.new_cell("loop_bound")
                        return [
                            *initial,
                            *start.stmt,
                            *end.stmt,
                            Move(index, start.exp),
                            Move(bound, end.exp),
                            *self.chunked_loop(index, bound, [
                                ListPush(storage, VariableExpr(index)),
                                Move(index, Add(VariableExpr(index), ImmExpr(Number(1)))),
                            ]),
                        ]
                    if node.left is not None:
                        return [*initial, *self.copy_list_from_expr(node.left, storage)]
                    return initial
                if node.left:
                    left = self.visit_expr(node.left)
                    return [*left.stmt, Move(storage, self.stored_value(left.exp, node.tp))]
                if not node.tp:
                    raise ValueError("unresolved variable declaration")
                dv = self.default_value(node.tp)
                if dv:
                    return [Move(storage, dv)]
                raise ValueError(f"no default value for {node.tp}")

            # 式・返値系
            case stmt.ExprStmt():
                if isinstance(node.expr, expr.CallExpr):
                    if self.call_is_pure(node.expr):
                        return []
                left = self.visit_expr(node.expr, discard_result=True)
                # The value is discarded; expression trees are pure reporters
                # (calls are materialized in preceding statements), so no
                # store to a trash cell is needed.
                return left.stmt

            case stmt.ReturnStmt():
                value = self.visit_expr(node.expr)
                return_type = None
                if self.current_function_symbol is not None:
                    function_type = self.ctx.func_type.get(self.current_function_symbol)
                    if function_type is not None:
                        return_type = function_type.ret
                return [
                    *value.stmt,
                    Move(self.return_value, self.stored_value(value.exp, return_type)),
                    Return(VariableExpr(self.return_value)),
                ]

            # 制御構文系
            case stmt.Ifstmt():
                condition = self.as_bool(self.visit_expr(node.cond))
                assert isinstance(condition.exp, BoolExpr)
                with self.reserve_temps():
                    then_block = self.visit_stmt_entry(node.then_stmt)
                with self.reserve_temps():
                    else_block = self.visit_stmt_entry(node.else_stmt) if node.else_stmt else None
                return [*condition.stmt, Branch(condition.exp, then_block, else_block)]
            case stmt.WhileStmt():
                condition = self.as_bool(self.visit_expr(node.cond))
                assert isinstance(condition.exp, BoolExpr)
                # Create the yield counter before lowering the body so a
                # recursive call inside saves it in its frame.
                yield_init, yield_check = self.yield_check()
                with self.reserve_temps():
                    body = self.visit_stmt_entry(node.loop)
                # The condition's lowering statements (calls, list
                # transfers, short-circuit branches) must run again after
                # every iteration, not just once before the loop: a
                # condition like ``while bump() < 3`` otherwise reads the
                # first call's result forever.  The repeat-until test at
                # the top reads the cell the re-evaluation just wrote.
                body.instr = [*yield_check, *body.instr, *condition.stmt]
                return [*condition.stmt, *yield_init,
                        While(condition.exp, body)]
            case stmt.ForEachStmt():
                if isinstance(node.iterator, expr.RangeExpr):
                    if not node.variable.sym:
                        raise ValueError("unresolved range loop variable")
                    element = self.sprite_variable.get(node.variable.sym)
                    if element is None:
                        element = self.new_variable(self._storage_name(node.variable.sym))
                        self.sprite_variable[node.variable.sym] = element
                        self.sprite[self.sprite_pos].variables.append(element)
                    start = self.visit_expr(node.iterator.start)
                    end = self.visit_expr(node.iterator.end)
                    # Dedicated cells, created before the body: the bound
                    # is live across calls in the body, so it cannot be a
                    # temp the callee may reuse, and creating it before
                    # lowering the body makes a recursive call inside save
                    # it in its frame like other live variables.
                    bound = self.new_cell("loop_bound")
                    chunk_end = self.new_cell("chunk_end")
                    with self.reserve_temps():
                        body = self.visit_stmt_entry(node.loop)
                    return [
                        *start.stmt,
                        *end.stmt,
                        Move(element, start.exp),
                        Move(bound, end.exp),
                        *self.chunked_loop(element, bound, [
                            *body.instr,
                            Move(element, Add(VariableExpr(element), ImmExpr(Number(1)))),
                        ], chunk_end),
                    ]
                # The iteration bound is captured before the first iteration;
                # appending to the list in the body therefore cannot extend
                # this loop unexpectedly.
                preceding: list[Stmt] = []
                concrete = self.concrete_list(node.iterator)
                if concrete is not None:
                    list_id = concrete
                else:
                    # A nested element or call result: iterate over a copy.
                    # The bound is captured up front either way, so this
                    # matches the named-list semantics.
                    list_id = self.new_list(
                        f"__nc_for_each_{self.count}", None, True
                    )
                    self.sprite[self.sprite_pos].lists.append(list_id)
                    preceding = self.copy_list_from_expr(node.iterator, list_id)
                if not node.variable.sym:
                    raise ValueError("unresolved for-in variable")
                element = self.sprite_variable.get(node.variable.sym)
                if element is None:
                    element = self.new_variable(self._storage_name(node.variable.sym))
                    self.sprite_variable[node.variable.sym] = element
                    self.sprite[self.sprite_pos].variables.append(element)
                index = self.new_cell("loop_index")
                bound = self.new_cell("loop_bound")
                chunk_end = self.new_cell("chunk_end")
                with self.reserve_temps():
                    body = self.visit_stmt_entry(node.loop)
                return [
                    *preceding,
                    Move(index, ImmExpr(Number(0))),
                    Move(bound, ListLength(list_id)),
                    *self.chunked_loop(index, bound, [
                        Move(element, ListGet(list_id, VariableExpr(index))),
                        *body.instr,
                        Move(index, Add(VariableExpr(index), ImmExpr(Number(1)))),
                    ], chunk_end),
                ]

            # 外部操作・保存系
            case stmt.SaveNode():
                value = self.visit_expr(node.source)
                index = self.get_temp()
                # Deleting a matching item shifts the following items left,
                # so do not advance the cursor on that path.  This also
                # removes duplicate registrations defensively.
                yield_init, yield_check = self.yield_check()
                body = Block([
                    *yield_check,
                    Branch(
                        Eq(ListGet(self.alloc_stack, VariableExpr(index)), value.exp),
                        Block([ListDelete(self.alloc_stack, VariableExpr(index))]),
                        Block([Move(index, Add(VariableExpr(index), ImmExpr(Number(1))))]),
                    )
                ])
                return [
                    *value.stmt,
                    Move(index, ImmExpr(Number(0))),
                    *yield_init,
                    While(Lt(VariableExpr(index), ListLength(self.alloc_stack)), body),
                ]
            case stmt.UnSaveNode():
                value = self.visit_expr(node.source)
                return [*value.stmt, ListPush(self.alloc_stack, value.exp)]

            # 漏れ防止
            case _:
                raise ValueError(f"Unknown statement node: {_type(node).__name__}")

    def call_is_pure(self, node: expr.CallExpr) -> bool:
        """A discarded @pure call has no observable result and can vanish."""
        target = node.call
        if isinstance(target, expr.Variable):
            function_symbol = target.sym
            if isinstance(function_symbol, symbol.MethodSymbol):
                function_symbol = function_symbol.fnc
        elif isinstance(target, expr.MemberExpr):
            function_symbol = target.member.sym
            if isinstance(function_symbol, symbol.MethodSymbol):
                function_symbol = function_symbol.fnc
        else:
            return False
        return (
            isinstance(function_symbol, symbol.FunctionSymbol)
            and "pure" in function_symbol.decl.annotations
        )

    def as_bool(self, result: Expr_Result) -> Expr_Result:
        """Coerce a boolean-valued scalar cell into a BoolExpr.

        Comparisons already lower to BoolExpr, but a boolean variable, a
        boolean function result, and true/false live in scalar cells.  The
        value is materialized first so Truthy never evaluates it twice.
        """
        if isinstance(result.exp, BoolExpr):
            return result
        if isinstance(result.exp, ImmExpr) and isinstance(result.exp.value, Number):
            return Expr_Result(
                Eq(ImmExpr(Number(1)), ImmExpr(Number(1 if result.exp.value.value else 0))),
                result.stmt,
            )
        if isinstance(result.exp, VariableExpr):
            return Expr_Result(Truthy(result.exp), result.stmt)
        cell = self.get_temp()
        return Expr_Result(
            Truthy(VariableExpr(cell)),
            [*result.stmt, Move(cell, result.exp)],
        )


    def new_cell(self, prefix: str) -> Variable:
        """A dedicated scalar cell that survives calls in the same statement."""
        cell = self.new_variable(f"__nc_{prefix}_{self.count}", True)
        self.sprite[self.sprite_pos].variables.append(cell)
        return cell

    def this_expr(self) -> Expr:
        if self.constructing:
            return VariableExpr(self.constructing[-1][1])
        if self.current_this is not None:
            return VariableExpr(self.current_this)
        return ImmExpr(Number(0))

    def addr_expr(self) -> Expr:
        """The hidden address value: a one-based field-list index.

        Storing it one-based means field access can use it as the Scratch
        index directly (the emitter's one-based conversion cancels the
        ``- 1`` in the zero-based IR index), and with a single class it
        is simply the object handle itself.
        """
        if self.constructing:
            return self.address_of(VariableExpr(self.constructing[-1][1]))
        if self.current_addr is not None:
            return VariableExpr(self.current_addr)
        return ImmExpr(Number(0))

    def field_index_expr(self) -> Expr:
        """Zero-based IR index of this object's fields."""
        if self.constructing:
            return Sub(self.addr_expr(), ImmExpr(Number(1)))
        if self.current_addr is not None:
            return Sub(VariableExpr(self.current_addr), ImmExpr(Number(1)))
        return ImmExpr(Number(0))

    def address_of(self, handle: Expr) -> Expr:
        """One-based field-list index for an object handle expression."""
        if self.single_class:
            return handle
        return ListGet(self.object_address, handle)

    def concrete_list(self, node: expr.Expr) -> ListInfo | None:
        """The named Scratch list behind an expression, if it has one."""
        if isinstance(node, expr.Variable) and node.sym is not None:
            if isinstance(node.sym, symbol.MemberSymbol):
                return None
            try:
                storage = self.get_val_list(node.sym)
            except KeyError:
                return None
            if isinstance(storage, ListInfo):
                return storage
        return None

    def list_handle_expr(self, node: expr.Expr) -> Expr_Result:
        """Materialize a list value's handle into a dedicated cell."""
        value = self.visit_expr(node)
        cell = self.new_cell("list_handle")
        return Expr_Result(
            VariableExpr(cell),
            [*value.stmt, Move(cell, value.exp)],
        )

    def dispatch_on_handle(self, handle: Expr, make_block) -> list[Stmt]:
        """Run make_block(candidate) for the list a handle refers to."""
        return [
            Branch(
                Eq(handle, ImmExpr(Number(number))),
                Block(make_block(candidate)),
                None,
            )
            for number, candidate in sorted(self.list_handle_numbers.items())
        ]

    def copy_list_from_expr(self, node: expr.Expr, destination: ListInfo) -> list[Stmt]:
        """Copy a list value (named, nested element, or call result) over."""
        concrete = self.concrete_list(node)
        if concrete is not None:
            if concrete is destination:
                return []
            return self.copy_list(concrete, destination)
        handle = self.list_handle_expr(node)
        return [
            *handle.stmt,
            ListReset(destination),
            *self.dispatch_on_handle(
                handle.exp,
                lambda candidate: self.copy_list(candidate, destination),
            ),
        ]

    def visit_list_assign(
        self, node: expr.AssignExpr, target: ListInfo
    ) -> Expr_Result:
        if node.op is not expr.AssignKind.ASSIGN:
            raise TypeError("compound assignment does not apply to lists")
        handle = self.list_handles.get(id(target))
        return Expr_Result(
            VariableExpr(handle) if handle is not None else ImmExpr(Number(0)),
            self.copy_list_from_expr(node.right, target),
        )


    def visit_list_method(
        self,
        node: expr.CallExpr,
        values: list[Expr],
        preceding: list[Stmt],
        discard_result: bool,
    ) -> Expr_Result:
        """push/pop/length/clear/insert/remove/contains/indexOf.

        The receiver may be a named list or any list value (a nested
        element, a for-in element, a call result); the latter dispatches
        on its handle.
        """
        assert isinstance(node.call, expr.MemberExpr)
        method = node.call.member.ident
        arity = {
            "push": 1, "pop": 0, "length": 0, "clear": 0,
            "insert": 2, "remove": 1, "contains": 1, "indexOf": 1,
        }[method]
        if len(values) != arity:
            raise ValueError(f"list.{method} requires {arity} argument(s)")

        # A boolean stored in a list is normalized to 1/0 like any other
        # boolean cell, and lookups compare against the same form.
        if method in {"push", "contains", "indexOf"} and isinstance(values[0], BoolExpr):
            values = [Add(values[0], ImmExpr(Number(0))), *values[1:]]
        if method == "insert" and isinstance(values[1], BoolExpr):
            values = [values[0], Add(values[1], ImmExpr(Number(0)))]

        def statements_for(list_id: ListInfo, result: Variable | None) -> list[Stmt]:
            last = Sub(ListLength(list_id), ImmExpr(Number(1)))
            match method:
                case "push":
                    return [ListPush(list_id, values[0])]
                case "insert":
                    return [ListInsert(list_id, values[0], values[1])]
                case "remove":
                    return [ListDelete(list_id, values[0])]
                case "clear":
                    return [ListReset(list_id)]
                case "length":
                    assert result is not None
                    return [Move(result, ListLength(list_id))]
                case "contains":
                    assert result is not None
                    return [Move(result, ListContains(list_id, values[0]))]
                case "indexOf":
                    assert result is not None
                    return [Move(result, ListIndexOf(list_id, values[0]))]
                case "pop":
                    if result is None:
                        return [ListPop(list_id)]
                    return [Move(result, ListGet(list_id, last)), ListPop(list_id)]
            raise AssertionError(method)

        concrete = self.concrete_list(node.call.expr)
        if concrete is not None:
            if method == "length":
                return Expr_Result(ListLength(concrete), preceding)
            if method == "contains":
                return Expr_Result(ListContains(concrete, values[0]), preceding)
            if method == "indexOf":
                return Expr_Result(ListIndexOf(concrete, values[0]), preceding)
            if method == "pop" and not discard_result:
                result = self.get_temp()
                return Expr_Result(
                    VariableExpr(result),
                    [*preceding, *statements_for(concrete, result)],
                )
            return Expr_Result(
                ImmExpr(Number(0)),
                [*preceding, *statements_for(concrete, None)],
            )
        handle = self.list_handle_expr(node.call.expr)
        needs_result = method in {"length", "contains", "indexOf"} or (
            method == "pop" and not discard_result
        )
        result = self.new_cell("list_method") if needs_result else None
        return Expr_Result(
            VariableExpr(result) if result is not None else ImmExpr(Number(0)),
            [
                *preceding,
                *handle.stmt,
                *self.dispatch_on_handle(
                    handle.exp,
                    lambda candidate: statements_for(candidate, result),
                ),
            ],
        )

    def _constant_bool(self, value: Expr) -> bool | None:
        """The compile-time value of a boolean expression, if known."""
        if isinstance(value, ImmExpr) and isinstance(value.value, Number):
            return bool(value.value.value)
        if (
            isinstance(value, Eq)
            and isinstance(value.left, ImmExpr)
            and isinstance(value.left.value, Number)
            and isinstance(value.right, ImmExpr)
            and isinstance(value.right.value, Number)
        ):
            return value.left.value.value == value.right.value.value
        return None

    def _visit_logic_expr(self, node: expr.BinaryExpr) -> Expr_Result:
        """``&&`` / ``||`` with short-circuit evaluation.

        The right operand's lowering statements (calls and other side
        effects) run only when the left operand does not already decide
        the result, matching the usual language semantics: a guard like
        ``i < xs.length() && xs[i] > 0`` and ``false && f()`` never call
        or index on the right.  When the right side is a pure reporter
        with no statements, the plain Scratch and/or block is kept, so
        ordinary conditions cost exactly what they did before.
        """
        is_and = node.op is expr.BinaryKind.LOGIC_AND
        left = self.as_bool(self.visit_expr(node.left))
        assert isinstance(left.exp, BoolExpr)
        constant = self._constant_bool(left.exp)
        if constant is not None and constant != is_and:
            # false && _ / true || _: decided without touching the right.
            return Expr_Result(
                ImmExpr(Number(1 if constant else 0)), left.stmt
            )
        right = self.as_bool(self.visit_expr(node.right))
        assert isinstance(right.exp, BoolExpr)
        if constant is not None:
            # true && r / false || r is just r.
            return Expr_Result(right.exp, [*left.stmt, *right.stmt])
        if not right.stmt and self._is_pure(right.exp):
            combined = (
                And(left.exp, right.exp) if is_and
                else Or(left.exp, right.exp)
            )
            return Expr_Result(combined, left.stmt)
        cell = self.new_cell("logic")
        guard = left.exp if is_and else Not(left.exp)
        return Expr_Result(
            Truthy(VariableExpr(cell)),
            [
                *left.stmt,
                Move(cell, ImmExpr(Number(0 if is_and else 1))),
                Branch(
                    guard,
                    Block([
                        *right.stmt,
                        Move(cell, Add(right.exp, ImmExpr(Number(0)))),
                    ]),
                    None,
                ),
            ],
        )

    def visit_expr(self, node:expr.Expr, *, discard_result: bool = False) -> Expr_Result:
        """exprを返す関数。"""
        match node:
            # 二項演算・単項演算・論理・代入
            case expr.BinaryExpr():
                if node.op in (expr.BinaryKind.LOGIC_AND, expr.BinaryKind.LOGIC_OR):
                    return self._visit_logic_expr(node)
                left = self.visit_expr(node.left)
                right = self.visit_expr(node.right)
                statements = [*left.stmt, *right.stmt]
                match (node.op):
                    case expr.BinaryKind.PLUS:
                        value = self.fold_numbers(left.exp, right.exp, lambda a, b: a + b)
                        if value is None and self._is_number_imm(right.exp, 0):
                            return Expr_Result(left.exp, statements)
                        if value is None and self._is_number_imm(left.exp, 0):
                            return Expr_Result(right.exp, statements)
                        return Expr_Result(value or Add(left.exp, right.exp), statements)
                    case expr.BinaryKind.MINUS:
                        value = self.fold_numbers(left.exp, right.exp, lambda a, b: a - b)
                        if value is None and self._is_number_imm(right.exp, 0):
                            return Expr_Result(left.exp, statements)
                        return Expr_Result(value or Sub(left.exp, right.exp), statements)
                    case expr.BinaryKind.MULT:
                        value = self.fold_numbers(left.exp, right.exp, lambda a, b: a * b)
                        if value is None and self._is_number_imm(right.exp, 1):
                            return Expr_Result(left.exp, statements)
                        if value is None and self._is_number_imm(left.exp, 1):
                            return Expr_Result(right.exp, statements)
                        if value is None and (
                            (self._is_number_imm(right.exp, 0) and self._is_pure(left.exp))
                            or (self._is_number_imm(left.exp, 0) and self._is_pure(right.exp))
                        ):
                            return Expr_Result(ImmExpr(Number(0)), statements)
                        return Expr_Result(value or Mul(left.exp, right.exp), statements)
                    case expr.BinaryKind.DIV:
                        value = self.fold_numbers(left.exp, right.exp, lambda a, b: a / b if b else None)
                        if value is None and self._is_number_imm(right.exp, 1):
                            return Expr_Result(left.exp, statements)
                        return Expr_Result(value or Div(left.exp, right.exp), statements)
                    case expr.BinaryKind.MOD:
                        value = self.fold_numbers(left.exp, right.exp, lambda a, b: a % b if b else None)
                        return Expr_Result(value or Mod(left.exp, right.exp), statements)
                    case _:
                        raise ValueError(f"unknown binary operator: {node.op}")
            case expr.LogicExpr():
                left = self.visit_expr(node.left)
                right = self.visit_expr(node.right)
                comparisons: dict[expr.LogicKind, type[BoolExpr]] = {
                    expr.LogicKind.EQ: Eq,
                    expr.LogicKind.NE: Ne,
                    expr.LogicKind.LT: Lt,
                    expr.LogicKind.LE: Le,
                    expr.LogicKind.GT: Gt,
                    expr.LogicKind.GE: Ge,
                }
                folded = self._fold_comparison(node.op, left.exp, right.exp)
                if folded is not None:
                    return Expr_Result(folded, [*left.stmt, *right.stmt])
                return Expr_Result(
                    comparisons[node.op](left.exp, right.exp),
                    [*left.stmt, *right.stmt],
                )
            case expr.UnaryExpr():
                operand = self.visit_expr(node.expr)
                if node.op is expr.UnaryKind.NOT:
                    operand = self.as_bool(operand)
                    assert isinstance(operand.exp, BoolExpr)
                    return Expr_Result(Not(operand.exp), operand.stmt)
                if node.op is expr.UnaryKind.PLUS:
                    return operand
                if isinstance(operand.exp, ImmExpr) and isinstance(operand.exp.value, Number):
                    return Expr_Result(ImmExpr(Number(-operand.exp.value.value)), operand.stmt)
                return Expr_Result(Sub(ImmExpr(Number(0)), operand.exp), operand.stmt)
            case expr.AssignExpr():
                return self.visit_assign_expr(node, discard_result=discard_result)
            
            # 変数・呼び出し
            case expr.Variable():
                if not node.sym:
                    raise ValueError(f"unresolved variable {node.ident}")
                if isinstance(node.sym, symbol.MemberSymbol):
                    field = self.get_val_list(node.sym)
                    if not isinstance(field, ListInfo):
                        raise TypeError("object field storage must be a Scratch list")
                    return Expr_Result(
                        ListGet(field, self.field_index_expr())
                    )
                storage = self.get_val_list(node.sym)
                if not isinstance(storage, Variable):
                    handle = self.list_handles.get(id(storage))
                    if handle is not None:
                        return Expr_Result(VariableExpr(handle))
                    raise TypeError("a Scratch list cannot be used as a scalar expression")
                return Expr_Result(VariableExpr(storage))
            case expr.CallExpr():
                args = [self.visit_expr(arg) for arg in node.args]
                preceding = [instruction for arg in args for instruction in arg.stmt]
                values = [arg.exp for arg in args]
                if isinstance(node.call, expr.Variable) and node.call.sym is None:
                    if node.call.ident in BOOLEAN_BUILTIN_REPORTERS:
                        return Expr_Result(BuiltinBoolExpr(node.call.ident, values), preceding)
                    if node.call.ident in VALUE_BUILTIN_REPORTERS:
                        return Expr_Result(BuiltinExpr(node.call.ident, values), preceding)
                    return Expr_Result(
                        ImmExpr(Number(0)),
                        [*preceding, BuiltinCall(node.call.ident, values)],
                    )
                if isinstance(node.call, expr.Variable):
                    if isinstance(node.call.sym, symbol.FunctionSymbol):
                        transfers = self.list_argument_transfers(node.call.sym, node.args, values)
                        return self.emit_call(
                            self.get_function(node.call.sym),
                            self._normalize_call_arguments(node.call.sym, values), preceding,
                            list_transfers=transfers, capture_result=not discard_result,
                        )
                    if isinstance(node.call.sym, symbol.MethodSymbol):
                        transfers = self.list_argument_transfers(node.call.sym.fnc, node.args, values)
                        return self.emit_call(
                            self.get_function(node.call.sym.fnc),
                            self._normalize_call_arguments(node.call.sym.fnc, values),
                            preceding,
                            (self.this_expr(), self.addr_expr()),
                            transfers,
                            capture_result=not discard_result,
                        )
                    raise NotImplementedError("unsupported call target")
                if isinstance(node.call, expr.MemberExpr) and isinstance(node.call.member.sym, symbol.FunctionSymbol):
                    if not isinstance(node.call.expr, expr.Variable) or not isinstance(node.call.expr.sym, symbol.SpriteSymbol):
                        raise TypeError("sprite function call requires a sprite receiver")
                    target_sprite = self.sprite_positions[node.call.expr.sym]
                    if target_sprite == self.sprite_pos:
                        transfers = self.list_argument_transfers(
                            node.call.member.sym, node.args, values
                        )
                    else:
                        # Caller and callee cannot reference each other's
                        # sprite lists, so list arguments travel through
                        # global transfer lists (the handler copies them
                        # into the parameter lists and back).
                        transfers = self.list_argument_transfers(
                            node.call.member.sym, node.args, values,
                            cross_sprite=True,
                        )
                    return self.emit_call(
                        self.get_function(node.call.member.sym, target_sprite),
                        self._normalize_call_arguments(node.call.member.sym, values),
                        preceding,
                        list_transfers=transfers,
                        capture_result=not discard_result,
                    )
                if isinstance(node.call, expr.MemberExpr) and node.call.member.ident in {
                    "push", "pop", "length", "clear",
                    "insert", "remove", "contains", "indexOf",
                }:
                    return self.visit_list_method(node, values, preceding, discard_result)
                if isinstance(node.call, expr.MemberExpr) and isinstance(node.call.member.sym, symbol.MethodSymbol):
                    transfers = self.list_argument_transfers(node.call.member.sym.fnc, node.args, values)
                    if isinstance(node.call.expr, expr.ThisExpr):
                        # Forward this/address directly, no recomputation.
                        return self.emit_call(
                            self.get_function(node.call.member.sym.fnc),
                            self._normalize_call_arguments(node.call.member.sym.fnc, values),
                            preceding,
                            (self.this_expr(), self.addr_expr()),
                            transfers,
                            capture_result=not discard_result,
                        )
                    receiver = self.visit_expr(node.call.expr)
                    return self.emit_call(
                        self.get_function(node.call.member.sym.fnc),
                        self._normalize_call_arguments(node.call.member.sym.fnc, values),
                        [*receiver.stmt, *preceding],
                        (receiver.exp, None),
                        transfers,
                        capture_result=not discard_result,
                    )
                raise NotImplementedError("unsupported call target")
            
            # アクセス系 (AccessExpr)
            case expr.IndexExpr():
                concrete = self.concrete_list(node.expr)
                index = self.visit_expr(node.index)
                if concrete is not None:
                    return Expr_Result(ListGet(concrete, index.exp), index.stmt)
                # xss[0][1]: the inner element is a handle, so dispatch.
                index_cell = self.new_cell("index")
                handle = self.list_handle_expr(node.expr)
                result = self.new_cell("element")
                return Expr_Result(
                    VariableExpr(result),
                    [
                        *index.stmt,
                        Move(index_cell, index.exp),
                        *handle.stmt,
                        *self.dispatch_on_handle(
                            handle.exp,
                            lambda candidate: [Move(
                                result,
                                ListGet(candidate, VariableExpr(index_cell)),
                            )],
                        ),
                    ],
                )
            case expr.MemberExpr():
                if not isinstance(node.member.sym, symbol.MemberSymbol):
                    raise NotImplementedError("only object fields are implemented")
                field = self.get_val_list(node.member.sym)
                if not isinstance(field, ListInfo):
                    raise TypeError("object field storage must be a Scratch list")
                if isinstance(node.expr, expr.ThisExpr):
                    return Expr_Result(
                        ListGet(field, self.field_index_expr())
                    )
                object_id = self.visit_expr(node.expr)
                return Expr_Result(
                    ListGet(field, Sub(self.address_of(object_id.exp), ImmExpr(Number(1)))),
                    object_id.stmt,
                )
            
            # リテラル系 (Literal)
            case expr.BoolLiteral():
                return Expr_Result(ImmExpr(Number(1 if node.is_true else 0)))
            case expr.ThisExpr():
                return Expr_Result(self.this_expr())
            case expr.IntLiteral():
                return Expr_Result(ImmExpr(Number(node.number)))
            case expr.FloatLiteral():
                return Expr_Result(ImmExpr(Number(node.number)))
            case expr.NoneLiteral():
                return Expr_Result(ImmExpr(Number(0)))
            case expr.NullLiteral():
                return Expr_Result(ImmExpr(Number(0)))
            case expr.StringLiteral():
                return Expr_Result(ImmExpr(String(node.string)))

            case expr.NewExpr():
                if not isinstance(node.types, base.UserDef_TypeDef):
                    raise TypeError("new requires a class type")
                cls = self.ctx.types[node.types.name]
                result = self.get_temp()
                # Handles start at 1 (0 is null); field-list addresses are
                # zero-based IR indices, converted to Scratch's one-based
                # indexing by the emitter.  No class/instance tables are
                # kept: nothing reads them.  With one class the address is
                # handle - 1 and the first field list's length is the
                # counter; with several classes an address table maps the
                # handle to the per-class address (again the first field
                # list's length, or 0 for a fieldless class).
                if self.single_class:
                    if cls.member:
                        first_field = self.get_val_list(cls.member[0])
                        assert isinstance(first_field, ListInfo)
                        instructions: list[Stmt] = [
                            Move(result, Add(
                                ListLength(first_field), ImmExpr(Number(1))
                            )),
                        ]
                    else:
                        counter = self.class_counter[cls]
                        instructions = [
                            Move(result, Add(
                                VariableExpr(counter), ImmExpr(Number(1))
                            )),
                            Move(counter, Add(
                                VariableExpr(counter), ImmExpr(Number(1))
                            )),
                        ]
                else:
                    if cls.member:
                        first_field = self.get_val_list(cls.member[0])
                        assert isinstance(first_field, ListInfo)
                        address_value: Expr = Add(
                            ListLength(first_field), ImmExpr(Number(1))
                        )
                    else:
                        address_value = ImmExpr(Number(1))
                    instructions = [
                        Move(result, ListLength(self.object_address)),
                        ListPush(self.object_address, address_value),
                    ]
                for member in cls.member:
                    member_type = self.ctx.member_type[member]
                    if isinstance(member_type, type.ListType):
                        raise NotImplementedError("list-valued object fields are not implemented")
                    default = self.default_value(member_type)
                    if default is None:
                        raise TypeError(f"no default for member type {member_type}")
                    field = self.get_val_list(member)
                    if not isinstance(field, ListInfo):
                        raise TypeError("object field storage must be a Scratch list")
                    instructions.append(ListPush(field, default))
                # Field initializers run at ``new`` time, in declaration
                # order, after every field has its default slot.  An
                # initializer may read other fields of the new object
                # (earlier ones already initialized, later ones still at
                # their defaults), call methods on it, use builtins, and
                # create further objects.  Sprite functions and sprite
                # fields are not in scope in a class body, so referencing
                # them is an ordinary unresolved-name error.
                self.constructing.append((cls, result))
                try:
                    for member in cls.member:
                        declaration = member.val.decl
                        if not isinstance(
                            declaration, stmt.VariableDeclStmt
                        ) or declaration.left is None:
                            continue
                        initial = self.visit_expr(declaration.left)
                        field = self.get_val_list(member)
                        assert isinstance(field, ListInfo)
                        instructions.extend(initial.stmt)
                        instructions.append(ListSet(
                            field,
                            self.field_index_expr(),
                            self.stored_value(
                                initial.exp, self.ctx.member_type[member]
                            ),
                        ))
                finally:
                    self.constructing.pop()
                return Expr_Result(VariableExpr(result), instructions)
            
            # 漏れ防止
            case _:
                raise ValueError(f"Unknown expression node: {_type(node).__name__}")

    def _is_number_imm(self, value: Expr, expected: float) -> bool:
        return (
            isinstance(value, ImmExpr)
            and isinstance(value.value, Number)
            and value.value.value == expected
        )

    def _is_pure(self, value: Expr) -> bool:
        """Whether dropping this reporter tree loses no observable effect.

        Calls are materialized into preceding statements, so only native
        reporters such as Random or Timer make a tree impure.
        """
        if isinstance(value, (BuiltinExpr, BuiltinBoolExpr)):
            return False
        for attribute in ("left", "right", "value", "index"):
            child = getattr(value, attribute, None)
            if isinstance(child, Expr) and not self._is_pure(child):
                return False
        return True

    def _fold_comparison(
        self, op: expr.LogicKind, left: Expr, right: Expr
    ) -> ImmExpr | None:
        if not (isinstance(left, ImmExpr) and isinstance(right, ImmExpr)):
            return None
        a, b = left.value, right.value
        if isinstance(a, Number) and isinstance(b, Number):
            x, y = a.value, b.value
        elif isinstance(a, String) and isinstance(b, String):
            if op not in (expr.LogicKind.EQ, expr.LogicKind.NE):
                return None
            x, y = a.value, b.value
        else:
            return None
        result = {
            expr.LogicKind.EQ: x == y,
            expr.LogicKind.NE: x != y,
            expr.LogicKind.LT: x < y,
            expr.LogicKind.LE: x <= y,
            expr.LogicKind.GT: x > y,
            expr.LogicKind.GE: x >= y,
        }[op]
        return ImmExpr(Number(1 if result else 0))

    def _normalize_call_arguments(
        self, callee: symbol.FunctionSymbol, values: list[Expr]
    ) -> list[Expr]:
        return [
            self.stored_value(value, self.ctx.args_type.get(parameter))
            for parameter, value in zip(callee.parms, values)
        ] + values[len(callee.parms):]

    def fold_numbers(self, left: Expr, right: Expr, operation) -> ImmExpr | None:
        if not (
            isinstance(left, ImmExpr) and isinstance(left.value, Number)
            and isinstance(right, ImmExpr) and isinstance(right.value, Number)
        ):
            return None
        value = operation(left.value.value, right.value.value)
        return ImmExpr(Number(value)) if value is not None else None

    def emit_call(
        self,
        callee: Function,
        params: list[Expr],
        preceding: list[Stmt],
        receiver: tuple[Expr, Expr | None] | None = None,
        list_transfers: list[tuple[ListInfo | None, ListInfo, Expr, list[Stmt]]] | None = None,
        capture_result: bool = True,
    ) -> Expr_Result:
        """Emit a call and materialize its result in a temporary.

        ``receiver`` is ``(this, address)`` for a method call; a None
        address means "derive it from this".  Methods take this/address
        as hidden trailing parameters -- Scratch custom-block arguments
        are per-call, so no global object cells are saved or restored.

        Two calling conventions:

        * Light calls -- the callee cannot re-enter the caller (they are
          not in the same recursive component), which covers auto-detected
          leaf functions, @leaf/@inline functions, and ordinary calls.
          The return-value cell needs no saving: the result is copied
          out immediately, and a caller only writes the cell again at its
          own return statement.
        * Frame calls -- caller and callee are in the same recursive
          component, so this call site can be re-entered while suspended.
          Scalar variables are saved on the Frame stack.
        """
        if capture_result:
            self.captured_callees.add(callee)
        callee_owner = next(
            (sprite_pos for (sym, sprite_pos), function
             in self.module_function.items() if function is callee),
            self.sprite_pos,
        )
        if callee_owner != self.sprite_pos:
            self.cross_callees.add(callee)
        result = self.get_temp() if capture_result else None
        callee_symbol = self.function_symbols.get(callee)
        recursive = self._requires_call_frame(callee)
        light = (
            not recursive
            or "leaf" in callee.annotations
            or callee_symbol in self.leaf_functions
        )
        params = list(params)
        target_setup: list[Stmt] = []
        if callee.hidden_this or callee.hidden_addr:
            this_value, addr_value = receiver or (ImmExpr(Number(0)), None)
            if callee.hidden_this and callee.hidden_addr and addr_value is None:
                # Both hidden values read the receiver; materialize a
                # non-trivial one so it is not evaluated twice.
                if not isinstance(this_value, (VariableExpr, ImmExpr)):
                    target_cell = self.new_cell("receiver")
                    target_setup = [Move(target_cell, this_value)]
                    this_value = VariableExpr(target_cell)
                addr_value = self.address_of(this_value)
            if callee.hidden_this:
                params.append(this_value)
            if callee.hidden_addr:
                params.append(
                    addr_value if addr_value is not None
                    else self.address_of(this_value)
                )
        # A list returned from another sprite travels through the
        # global return transfer list into a fresh caller-side list;
        # the result is that list's handle.
        cross_return_type = None
        if (
            callee_owner != self.sprite_pos
            and callee_symbol is not None
            and capture_result
        ):
            callee_type = self.ctx.func_type.get(callee_symbol)
            if callee_type is not None and isinstance(
                callee_type.ret, type.ListType
            ):
                cross_return_type = callee_type.ret
        # Lists a recursive frame must preserve, decided before this
        # call creates any lists of its own.
        saved_lists: list[ListInfo] = []
        if not light and self.current_function_symbol is not None:
            key = (self.current_function_symbol, self.sprite_pos)
            seen: set[int] = set()
            for list_info in [
                *self.function_saved_lists.get(key, []),
                *self.generated_lists.get(key, []),
            ]:
                if id(list_info) not in seen and not list_info.is_global:
                    seen.add(id(list_info))
                    saved_lists.append(list_info)
        if result is not None and cross_return_type is not None:
            destination_name = f"__nc_cross_return_{self.count + 1}"
            self._create_nested_lists(
                destination_name, cross_return_type, destination_name
            )
            destination = self.sprite_list[destination_name]
            number = self.list_handle_number_of[id(destination)]
            capture: list[Stmt] = [
                *self.copy_list(self.return_list(), destination),
                Move(result, ImmExpr(Number(number))),
            ]
        else:
            capture = (
                [Move(result, VariableExpr(self.return_value))]
                if result is not None else []
            )
        list_transfers = list_transfers or []
        copy_in: list[Stmt] = []
        copy_out: list[Stmt] = []
        # For a frame call, copy-out is split around the frame restore:
        # snapshot the callee's final parameter contents first, restore
        # the caller's lists, then write the snapshot back to the
        # argument.  Restoring after a plain copy-out would undo the
        # mutations copy-in/copy-out promises to reflect.
        copy_out_snapshot: list[Stmt] = []
        copy_out_final: list[Stmt] = []
        for source, destination, handle, setup in list_transfers:
            destination_handle = self.list_handles.get(id(destination))
            copy_in.extend(setup)
            if source is not None:
                if source is not destination:
                    copy_in.extend(self.copy_list(source, destination))
            else:
                copy_in.append(ListReset(destination))
                copy_in.extend(self.dispatch_on_handle(
                    handle,
                    lambda candidate, destination=destination: self.copy_list(
                        candidate, destination
                    ),
                ))
            if destination_handle is not None:
                copy_in.append(Move(destination_handle, handle))
            if light:
                if source is not None:
                    if source is not destination:
                        copy_out.extend(self.copy_list(destination, source))
                else:
                    copy_out.extend(self.dispatch_on_handle(
                        handle,
                        lambda candidate, destination=destination: self.copy_list(
                            destination, candidate
                        ),
                    ))
            else:
                snapshot = self.new_list(
                    f"copy_out_{self.count + 1}", None, True
                )
                self.sprite[self.sprite_pos].lists.append(snapshot)
                copy_out_snapshot.extend(
                    self.copy_list(destination, snapshot)
                )
                if source is not None:
                    copy_out_final.extend(
                        self.copy_list(snapshot, source)
                    )
                else:
                    copy_out_final.extend(self.dispatch_on_handle(
                        handle,
                        lambda candidate, snapshot=snapshot: self.copy_list(
                            snapshot, candidate
                        ),
                    ))
        if light:
            instructions: list[Stmt] = [
                *preceding,
                *copy_in,
                *target_setup,
                Call(callee, params),
                *capture,
                *copy_out,
            ]
            return Expr_Result(
                VariableExpr(result) if result is not None else ImmExpr(Number(0)),
                instructions,
            )
        # Scratch variables and lists are sprite-wide.  Save the
        # caller's scalar variables and activation-local lists so
        # recursive/re-entrant calls cannot overwrite them.  Sprite
        # fields are saved as scalars (their existing rollback
        # behaviour); sprite field lists and object field lists are
        # shared and deliberately not saved.
        list_saves: list[Stmt] = []
        list_restores: list[Stmt] = []
        for list_info in saved_lists:
            list_saves.extend(self._save_list_contents(list_info))
        for list_info in reversed(saved_lists):
            list_restores.extend(self._restore_list_contents(list_info))
        protected = {id(self.return_value)}
        if result is not None:
            protected.add(id(result))
        frame_variables = [
            variable for variable in self.sprite[self.sprite_pos].variables
            if id(variable) not in protected
        ]
        instructions = [
            *preceding,
            *[ListPush(self.Frame, VariableExpr(variable)) for variable in frame_variables],
            *list_saves,
            *copy_in,
            *target_setup,
            Call(callee, params),
            *capture,
            *copy_out_snapshot,
            *list_restores,
            *[
                instruction
                for variable in reversed(frame_variables)
                for instruction in (
                    Move(variable, ListGet(
                        self.Frame,
                        Sub(ListLength(self.Frame), ImmExpr(Number(1))),
                    )),
                    ListDelete(
                        self.Frame,
                        Sub(ListLength(self.Frame), ImmExpr(Number(1))),
                    ),
                )
            ],
            *copy_out_final,
        ]
        return Expr_Result(
            VariableExpr(result) if result is not None else ImmExpr(Number(0)),
            instructions,
        )

    def _save_list_contents(self, list_info: ListInfo) -> list[Stmt]:
        """Push a list's contents onto the Frame stack.

        Items go on in reverse order with the length on top, so the
        restore can pop them back in original order.
        """
        index = self.new_cell("frame_save_index")
        yield_init, yield_check = self.yield_check()
        return [
            Move(index, Sub(ListLength(list_info), ImmExpr(Number(1)))),
            *yield_init,
            While(
                Ge(VariableExpr(index), ImmExpr(Number(0))),
                Block([
                    *yield_check,
                    ListPush(
                        self.Frame,
                        ListGet(list_info, VariableExpr(index)),
                    ),
                    Move(index, Sub(VariableExpr(index), ImmExpr(Number(1)))),
                ]),
            ),
            ListPush(self.Frame, ListLength(list_info)),
        ]

    def _restore_list_contents(self, list_info: ListInfo) -> list[Stmt]:
        """Pop list contents saved by _save_list_contents back in."""
        bound = self.new_cell("frame_restore_bound")
        index = self.new_cell("frame_restore_index")
        yield_init, yield_check = self.yield_check()
        last = Sub(ListLength(self.Frame), ImmExpr(Number(1)))
        return [
            Move(bound, ListGet(self.Frame, last)),
            ListDelete(self.Frame, last),
            ListReset(list_info),
            Move(index, ImmExpr(Number(0))),
            *yield_init,
            While(
                Lt(VariableExpr(index), VariableExpr(bound)),
                Block([
                    *yield_check,
                    ListPush(list_info, ListGet(self.Frame, last)),
                    ListDelete(self.Frame, last),
                    Move(index, Add(VariableExpr(index), ImmExpr(Number(1)))),
                ]),
            ),
        ]

    def list_argument_transfers(
        self,
        callee: symbol.FunctionSymbol,
        arguments: list[expr.Expr],
        values: list[Expr],
        *,
        cross_sprite: bool = False,
    ) -> list[tuple[ListInfo | None, ListInfo, Expr, list[Stmt]]]:
        """Copy-in/copy-out plan for each list parameter.

        A named list (including another function's list parameter, which is
        what used to crash) copies directly.  Any other list value -- a
        nested element, a for-in element, a call result -- copies through
        handle dispatch, and mutations copy back the same way.  For a
        cross-sprite call the destination is the global transfer list
        for that parameter index instead of the parameter list itself.
        """
        transfers: list[tuple[ListInfo | None, ListInfo, Expr, list[Stmt]]] = []
        for index, (parameter, argument, value) in enumerate(
            zip(callee.parms, arguments, values)
        ):
            if not isinstance(self.ctx.args_type[parameter], type.ListType):
                continue
            destination = (
                self.transfer_list(index) if cross_sprite
                else self.list_parameters[parameter]
            )
            concrete = self.concrete_list(argument)
            if concrete is not None:
                handle = self.list_handles.get(id(concrete))
                handle_exp: Expr = (
                    VariableExpr(handle) if handle is not None else value
                )
                transfers.append((concrete, destination, handle_exp, []))
            else:
                cell = self.new_cell("list_arg_handle")
                transfers.append((
                    None,
                    destination,
                    VariableExpr(cell),
                    [Move(cell, value)],
                ))
        return transfers

    def copy_list(self, source: ListInfo, destination: ListInfo) -> list[Stmt]:
        index = self.new_cell("copy_index")
        bound = self.new_cell("copy_bound")
        # The bound is captured after the reset, so copying a list onto
        # itself still copies nothing, as the length-checking form did.
        return [
            ListReset(destination),
            Move(index, ImmExpr(Number(0))),
            Move(bound, ListLength(source)),
            *self.chunked_loop(index, bound, [
                ListPush(destination, ListGet(source, VariableExpr(index))),
                Move(index, Add(VariableExpr(index), ImmExpr(Number(1)))),
            ]),
        ]

    def _left_type(self, node: expr.Expr) -> type.Type | None:
        """Best-effort static type of an assignment target."""
        match node:
            case expr.Variable():
                if node.sym is None:
                    return None
                try:
                    return self.get_type(node.sym)
                except Exception:
                    return None
            case expr.MemberExpr():
                if isinstance(node.member.sym, symbol.MemberSymbol):
                    return self.ctx.member_type.get(node.member.sym)
                return None
            case expr.IndexExpr():
                base = self._left_type(node.expr)
                if isinstance(base, type.ListType):
                    return base.element
                return None
            case _:
                return None

    def _compound_value(
        self, node: expr.AssignExpr, current: Expr, right: Expr
    ) -> Expr:
        if node.op is expr.AssignKind.PLUS and isinstance(
            self._left_type(node.left), type.StringType
        ):
            return BuiltinExpr("Join", [current, right])
        operations = {
            expr.AssignKind.PLUS: Add,
            expr.AssignKind.MINUS: Sub,
            expr.AssignKind.MULT: Mul,
            expr.AssignKind.DIV: Div,
            expr.AssignKind.MOD: Mod,
        }
        return operations[node.op](current, right)

    def _finish_assign(
        self, value: Expr, preceding: list[Stmt], make_store, discard_result: bool
    ) -> Expr_Result:
        """Store an assignment's value and return the expression result.

        When the result is used, the value is materialized into a temp
        before the store.  Returning the value tree itself would let the
        enclosing expression re-evaluate it after the store, so
        ``push(x += 5)`` with x=1 pushed 11 (the tree ``x + 5`` read the
        already-updated x) instead of 6.  A discarded assignment (the
        usual statement form) keeps the single-store lowering.
        """
        if discard_result:
            return Expr_Result(value, [*preceding, make_store(value)])
        cell = self.get_temp()
        return Expr_Result(
            VariableExpr(cell),
            [*preceding, Move(cell, value), make_store(VariableExpr(cell))],
        )

    def visit_assign_expr(
        self, node:expr.AssignExpr, *, discard_result: bool = False
    ) -> Expr_Result:
        compound = node.op is not expr.AssignKind.ASSIGN
        match node.left:
            case expr.Variable():
                if not node.left.sym:
                    raise ValueError(f"unresolved variable {node.left.ident}")
                if isinstance(node.left.sym, symbol.MemberSymbol):
                    field = self.get_val_list(node.left.sym)
                    if not isinstance(field, ListInfo):
                        raise TypeError("object field storage must be a Scratch list")
                    address = self.field_index_expr()
                    right = self.visit_expr(node.right)
                    value = (
                        self._compound_value(node, ListGet(field, address), right.exp)
                        if compound else self.stored_value(right.exp, self._left_type(node.left))
                    )
                    return self._finish_assign(
                        value, right.stmt,
                        lambda stored: ListSet(field, address, stored),
                        discard_result,
                    )
                target = self.get_val_list(node.left.sym)
                if isinstance(target, ListInfo):
                    return self.visit_list_assign(node, target)
                right = self.visit_expr(node.right)
                value = (
                    self._compound_value(node, VariableExpr(target), right.exp)
                    if compound else self.stored_value(right.exp, self._left_type(node.left))
                )
                return self._finish_assign(
                    value, right.stmt,
                    lambda stored: Move(target, stored),
                    discard_result,
                )
            case expr.IndexExpr():
                return self.visit_index_assign(node, discard_result=discard_result)
            case expr.MemberExpr():
                if not isinstance(node.left.member.sym, symbol.MemberSymbol):
                    raise NotImplementedError("only object field assignment is implemented")
                field = self.get_val_list(node.left.member.sym)
                if not isinstance(field, ListInfo):
                    raise TypeError("object field storage must be a Scratch list")
                if isinstance(node.left.expr, expr.ThisExpr):
                    right = self.visit_expr(node.right)
                    address = self.field_index_expr()
                    value = (
                        self._compound_value(node, ListGet(field, address), right.exp)
                        if compound else self.stored_value(right.exp, self._left_type(node.left))
                    )
                    return self._finish_assign(
                        value, right.stmt,
                        lambda stored: ListSet(field, address, stored),
                        discard_result,
                    )
                object_id = self.visit_expr(node.left.expr)
                # Capture the address before evaluating the right side, so
                # a compound assignment reads and writes the same slot even
                # if the right side reassigns the receiver variable.
                address_cell = self.new_cell("address")
                address = Sub(VariableExpr(address_cell), ImmExpr(Number(1)))
                right = self.visit_expr(node.right)
                value = (
                    self._compound_value(node, ListGet(field, address), right.exp)
                    if compound else self.stored_value(right.exp, self._left_type(node.left))
                )
                return self._finish_assign(
                    value,
                    [
                        *object_id.stmt,
                        Move(address_cell, self.address_of(object_id.exp)),
                        *right.stmt,
                    ],
                    lambda stored: ListSet(field, address, stored),
                    discard_result,
                )
            case _:
                raise NotImplementedError("only variables and list indexes are assignable")

    def visit_index_assign(
        self, node: expr.AssignExpr, *, discard_result: bool = False
    ) -> Expr_Result:
        assert isinstance(node.left, expr.IndexExpr)
        compound = node.op is not expr.AssignKind.ASSIGN
        concrete = self.concrete_list(node.left.expr)
        index = self.visit_expr(node.left.index)
        index_cell = self.new_cell("index")
        preceding = [*index.stmt, Move(index_cell, index.exp)]
        right = self.visit_expr(node.right)
        if concrete is not None:
            value = (
                self._compound_value(
                    node, ListGet(concrete, VariableExpr(index_cell)), right.exp
                )
                if compound else self.stored_value(right.exp, self._left_type(node.left))
            )
            return self._finish_assign(
                value,
                [*preceding, *right.stmt],
                lambda stored: ListSet(
                    concrete, VariableExpr(index_cell), stored
                ),
                discard_result,
            )
        # Dynamic receiver, e.g. xss[0][1] = value: dispatch on the handle.
        handle = self.list_handle_expr(node.left.expr)
        result = self.get_temp()
        branches: list[Stmt] = []
        for number, candidate in sorted(self.list_handle_numbers.items()):
            current = ListGet(candidate, VariableExpr(index_cell))
            value = (
                self._compound_value(node, current, right.exp)
                if compound else self.stored_value(right.exp, self._left_type(node.left))
            )
            branches.append(Branch(
                Eq(handle.exp, ImmExpr(Number(number))),
                Block([
                    Move(result, value),
                    ListSet(
                        candidate, VariableExpr(index_cell),
                        VariableExpr(result),
                    ),
                ]),
                None,
            ))
        return Expr_Result(
            VariableExpr(result),
            [*handle.stmt, *preceding, *right.stmt, *branches],
        )
