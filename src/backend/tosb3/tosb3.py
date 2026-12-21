from __future__ import annotations

import json
import zipfile
from dataclasses import fields, is_dataclass
from hashlib import md5
from pathlib import Path
from typing import Any

from src.backend.ir.boolexpr import And, Eq, Ge, Gt, Le, Lt, Ne, Not, Or, Truthy
from src.backend.ir.expr import Add, BuiltinBoolExpr, BuiltinExpr, Div, ImmExpr, Mod, Mul, Sub, VariableExpr
from src.backend.ir.flow import Block, Branch, BuiltinCall, Call, Return, While
from src.backend.ir.list import ListContains, ListGet, ListIndexOf, ListLength
from src.backend.ir.module import Function, Module, Sprite
from src.backend.ir.stmt import (
    ListDelete,
    ListInsert,
    ListPop,
    ListPush,
    ListReset,
    ListSet,
    Move,
)
from src.backend.ir.value import ListInfo, Number, String, Variable


class SB3Emitter:
    """Lower the Scratch-oriented IR into a self-contained Scratch 3 project."""

    def __init__(self, module: Module, sounds: list[dict[str, Any]] | None = None) -> None:
        self.module = module
        # Embedded .wav assets: dicts with name/data/rate/sample_count,
        # collected by the compiler front end from PlaySound("x.wav")
        # literals.  Every sprite target lists every sound (Scratch looks
        # sounds up by name on the target that plays them); the asset bytes
        # themselves are stored once, keyed by md5.
        self.sound_assets: list[dict[str, Any]] = sounds or []
        # Each source ``sprite`` remains a distinct Scratch target.  Function
        # calls across targets use the explicit broadcast calling convention
        # below; source sprites are not merely namespaces.
        self.flattened = False
        self.function_origin: dict[Function, str] = {}
        self.function_return_values: dict[Function, Variable] = {}
        if self.flattened:
            functions: list[Function] = []
            lists: list[ListInfo] = []
            variables: list[Variable] = []
            for sprite in module.sprites:
                return_value = next(
                    variable for variable in sprite.variables
                    if variable.name.endswith("__ReturnValue__")
                )
                for function in sprite.func:
                    functions.append(function)
                    self.function_origin[function] = sprite.name
                    self.function_return_values[function] = return_value
                lists.extend(sprite.lists)
                variables.extend(sprite.variables)
            self.sprites = [Sprite(functions, lists, variables, "nano_cust Runtime")]
        else:
            self.sprites = module.sprites
            for sprite in self.sprites:
                for function in sprite.func:
                    self.function_origin[function] = sprite.name
                    self.function_return_values[function] = next(
                        variable for variable in sprite.variables
                        if variable.name.endswith("__ReturnValue__")
                    )
        self.counter = 0
        self.blocks: dict[str, dict] = {}
        self.variable_ids: dict[int, str] = {}
        self.list_ids: dict[int, str] = {}
        self.argument_variables: set[int] = set()
        self.current_function: Function | None = None
        self.procedures: dict[Function, tuple[str, list[str], list[str]]] = {}
        self.assets: dict[str, bytes] = {}
        self.function_owner: dict[Function, int] = {}
        self.current_sprite: Sprite | None = None
        self.current_sprite_index: int | None = None
        self.current_return_value: Variable | None = None
        self.current_return_stack: ListInfo | None = None
        self.return_flag_id: str | None = None
        self.return_flag_stack_id: str | None = None
        self.global_variables: dict[str, str] = {}
        self.global_lists: dict[str, str] = {}
        self.broadcasts: dict[str, str] = {}
        self.broadcast_ids: dict[str, str] = {}
        self.uses_pen = False
        self.uses_music = False

        for sprite_index, sprite in enumerate(self.sprites):
            for function in sprite.func:
                self.function_owner[function] = sprite_index

        self.live_functions = self.find_live_functions()
        self.cross_sprite_functions = self.find_cross_sprite_functions()
        self.inline_functions = self.decide_inline_functions()
        self.propagate_temp_copies()
        self.remove_dead_literal_assignments()
        self.cyclic_functions = self.find_cyclic_functions()

        self.functions_requiring_return_flag = {
            function
            for sprite in self.sprites
            for function in sprite.func
            if function in self.live_functions and self.function_requires_return_flag(function)
        }
        self.sprites_requiring_return_flag = {
            index
            for index, sprite in enumerate(self.sprites)
            if any(function in self.functions_requiring_return_flag for function in sprite.func)
        }

        max_args = 0
        for sprite_index, sprite in enumerate(self.sprites):
            for function in sprite.func:
                if function in self.cross_sprite_functions:
                    max_args = max(max_args, len(function.params))
        self.cross_arg_count = max_args
        for name in ([] if self.flattened or not self.cross_sprite_functions else ["__nc_cross_return_value__", *[
            f"__nc_cross_arg_{index}__" for index in range(max_args)
        ]]):
            self.global_variables[name] = self.new_id("g")
        # A broadcast handler can itself make a foreign-sprite call.  The
        # argument and result cells above are therefore a calling convention,
        # not permanent storage: save their old values before each call and
        # restore them afterwards.
        for name in ([] if self.flattened or not self.cross_sprite_functions else ["__nc_cross_return_stack__", *[
            f"__nc_cross_arg_{index}_stack__" for index in range(max_args)
        ]]):
            self.global_lists[name] = self.new_id("gl")
        # Stage-level transfer lists for cross-sprite list arguments and
        # list return values (see IRGen._build_cross_handler_blocks).
        if not self.flattened:
            for list_info in module.global_lists:
                self.global_lists[list_info.list_name] = self.new_id("gl")
        for function, sprite_index in self.function_owner.items():
            if self.flattened or function not in self.cross_sprite_functions:
                continue
            message = f"__nc_call_{sprite_index}_{function.name}__"
            identifier = self.new_id("broadcast")
            # project.json stores broadcasts as {broadcast-id: display-name},
            # while blocks refer to them as [display-name, broadcast-id].
            self.broadcasts[identifier] = message
            self.broadcast_ids[message] = identifier
        # Sprite field initializers: Main runs its own init inline, then
        # broadcast-and-waits each other sprite's init before main starts.
        self.entry_sprite_index = next(
            (index for index, sprite in enumerate(self.sprites)
             if self.module.entry_point in sprite.func),
            None,
        )
        self.init_broadcasts: dict[int, str] = {}
        if not self.flattened:
            for index, sprite in enumerate(self.sprites):
                if index == self.entry_sprite_index or not sprite.init.instr:
                    continue
                message = f"__nc_init_{index}_{sprite.name}__"
                identifier = self.new_id("broadcast")
                self.broadcasts[identifier] = message
                self.broadcast_ids[message] = identifier
                self.init_broadcasts[index] = message

    def find_cross_sprite_functions(self) -> set[Function]:
        """Return only functions that are actually reached from another sprite."""
        cross_sprite_functions: set[Function] = set()

        def visit_block(block: Block, owner: int) -> None:
            for instruction in block.instr:
                if isinstance(instruction, Call):
                    if self.function_owner[instruction.callee] != owner:
                        cross_sprite_functions.add(instruction.callee)
                elif isinstance(instruction, Branch):
                    visit_block(instruction.true_label, owner)
                    if instruction.false_label is not None:
                        visit_block(instruction.false_label, owner)
                elif isinstance(instruction, While):
                    visit_block(instruction.body, owner)

        for function, owner in self.function_owner.items():
            if function not in self.live_functions:
                continue
            visit_block(function.instr, owner)
        for owner, sprite in enumerate(self.sprites):
            visit_block(sprite.init, owner)
        return cross_sprite_functions

    def find_live_functions(self) -> set[Function]:
        """Mark functions reachable from Main.main through IR Call edges."""
        if self.module.entry_point is None:
            return set()
        live = {self.module.entry_point}
        pending = [self.module.entry_point]

        def called_by(block: Block) -> list[Function]:
            callees: list[Function] = []
            for instruction in block.instr:
                if isinstance(instruction, Call):
                    callees.append(instruction.callee)
                elif isinstance(instruction, Branch):
                    callees.extend(called_by(instruction.true_label))
                    if instruction.false_label is not None:
                        callees.extend(called_by(instruction.false_label))
                elif isinstance(instruction, While):
                    callees.extend(called_by(instruction.body))
            return callees

        for sprite in self.sprites:
            for callee in called_by(sprite.init):
                if callee not in live:
                    live.add(callee)
                    pending.append(callee)
        while pending:
            function = pending.pop()
            for callee in called_by(function.instr):
                if callee not in live:
                    live.add(callee)
                    pending.append(callee)
        return live

    def _is_pure_expr(self, value: Any) -> bool:
        """Whether dropping this reporter tree loses no observable effect."""
        impure_builtins = {
            "Random", "Timer", "MouseX", "MouseY", "KeyPressed", "MousePressed",
        }
        if isinstance(value, (BuiltinExpr, BuiltinBoolExpr)):
            if value.name in impure_builtins:
                return False
            return all(self._is_pure_expr(param) for param in value.params)
        if is_dataclass(value):
            return all(
                self._is_pure_expr(getattr(value, field.name))
                for field in fields(value)
                if not isinstance(getattr(value, field.name), (Function, Sprite, Module))
            )
        if isinstance(value, list):
            return all(self._is_pure_expr(item) for item in value)
        return True

    def remove_dead_literal_assignments(self) -> None:
        """Drop stores to variables that are never read and have no effects.

        Covers literal and pure-expression stores, plus self-moves.  The
        return-value cell is exempt when cross-sprite handlers exist,
        because the handler copies it outside the IR read set.
        """
        reads: set[int] = set()

        def read_expr(value: Any) -> None:
            if isinstance(value, (Function, Sprite, Module)):
                # Call targets form cycles; their bodies are collected
                # separately through live_functions.
                return
            if isinstance(value, VariableExpr):
                reads.add(id(value.value))
                return
            if is_dataclass(value):
                for field in fields(value):
                    read_expr(getattr(value, field.name))
            elif isinstance(value, list):
                for item in value:
                    read_expr(item)

        def collect(block: Block) -> None:
            # Generic dataclass walk: every VariableExpr anywhere in the
            # instruction (builtin arguments and list indices included) is
            # a read.  A Move target is a bare Variable, not a VariableExpr,
            # so stores do not count as reads.
            for instruction in block.instr:
                read_expr(instruction)

        for function in self.live_functions:
            collect(function.instr)
            collect(function.cross_pre)
            collect(function.cross_post)
        for sprite in self.sprites:
            collect(sprite.init)

        def prune(block: Block) -> None:
            kept: list[Stmt] = []
            for instruction in block.instr:
                if isinstance(instruction, Branch):
                    prune(instruction.true_label)
                    if instruction.false_label is not None: prune(instruction.false_label)
                elif isinstance(instruction, While):
                    prune(instruction.body)
                if isinstance(instruction, Move) and (
                    (
                        isinstance(instruction.value, VariableExpr)
                        and instruction.value.value is instruction.result
                    )
                    or (
                        id(instruction.result) not in reads
                        and self._is_pure_expr(instruction.value)
                        and not (
                            self.cross_sprite_functions
                            and instruction.result.name.endswith("__ReturnValue__")
                        )
                    )
                ):
                    continue
                kept.append(instruction)
            block.instr = kept

        for function in self.live_functions:
            prune(function.instr)
            prune(function.cross_pre)
            prune(function.cross_post)
        for sprite in self.sprites:
            prune(sprite.init)

    def _called_functions(self, block: Block) -> list[Function]:
        callees: list[Function] = []
        for instruction in block.instr:
            if isinstance(instruction, Call):
                callees.append(instruction.callee)
            elif isinstance(instruction, Branch):
                callees.extend(self._called_functions(instruction.true_label))
                if instruction.false_label is not None:
                    callees.extend(self._called_functions(instruction.false_label))
            elif isinstance(instruction, While):
                callees.extend(self._called_functions(instruction.body))
        return callees

    def _assigned_variables(self, block: Block) -> set[int]:
        """Ids of variables stored to anywhere in a block (Move targets)."""
        assigned: set[int] = set()
        for instruction in block.instr:
            if isinstance(instruction, Move):
                assigned.add(id(instruction.result))
            elif isinstance(instruction, Branch):
                assigned |= self._assigned_variables(instruction.true_label)
                if instruction.false_label is not None:
                    assigned |= self._assigned_variables(instruction.false_label)
            elif isinstance(instruction, While):
                assigned |= self._assigned_variables(instruction.body)
        return assigned

    def find_cyclic_functions(self) -> set[Function]:
        """Functions that can be re-entered while suspended (recursion)."""
        graph = {
            function: self._called_functions(function.instr)
            for function in self.live_functions
        }
        cyclic: set[Function] = set()
        for start in graph:
            seen: set[Function] = set()
            pending = list(graph[start])
            while pending:
                current = pending.pop()
                if current is start:
                    cyclic.add(start)
                    break
                if current in seen:
                    continue
                seen.add(current)
                pending.extend(graph.get(current, []))
        return cyclic

    def propagate_temp_copies(self) -> None:
        """Fold ``temp = value; dst = temp`` into ``dst = value``.

        Only when the temporary is read exactly once in the whole program
        (the copy itself), so no other statement can observe the change.
        """
        reads: dict[int, int] = {}

        def count_reads(value: Any) -> None:
            if isinstance(value, (Function, Sprite, Module)):
                return
            if isinstance(value, VariableExpr):
                reads[id(value.value)] = reads.get(id(value.value), 0) + 1
                return
            if is_dataclass(value):
                for field in fields(value):
                    count_reads(getattr(value, field.name))
            elif isinstance(value, list):
                for item in value:
                    count_reads(item)

        for function in self.live_functions:
            count_reads(function.instr)
            count_reads(function.cross_pre)
            count_reads(function.cross_post)
        for sprite in self.sprites:
            count_reads(sprite.init)

        def fold(block: Block) -> None:
            for instruction in block.instr:
                if isinstance(instruction, Branch):
                    fold(instruction.true_label)
                    if instruction.false_label is not None:
                        fold(instruction.false_label)
                elif isinstance(instruction, While):
                    fold(instruction.body)
            index = 0
            while index + 1 < len(block.instr):
                first, second = block.instr[index], block.instr[index + 1]
                if (
                    isinstance(first, Move)
                    and isinstance(second, Move)
                    and isinstance(second.value, VariableExpr)
                    and second.value.value is first.result
                    and second.result is not first.result
                    and first.result.name.startswith("__nc_runtime__.temp")
                    and reads.get(id(first.result), 0) == 1
                ):
                    block.instr[index] = Move(second.result, first.value)
                    del block.instr[index + 1]
                    reads[id(first.result)] = 0
                else:
                    index += 1

        for function in self.live_functions:
            fold(function.instr)
            fold(function.cross_pre)
            fold(function.cross_post)
        for sprite in self.sprites:
            fold(sprite.init)

    def _change_by_amount(self, statement: Move) -> float | None:
        """``x = x + k`` / ``x = x - k`` as a change-variable-by amount."""
        value = statement.value
        if isinstance(value, Add):
            for side, other in ((value.left, value.right), (value.right, value.left)):
                if (
                    isinstance(side, VariableExpr)
                    and side.value is statement.result
                    and isinstance(other, ImmExpr)
                    and isinstance(other.value, Number)
                ):
                    return other.value.value
        if (
            isinstance(value, Sub)
            and isinstance(value.left, VariableExpr)
            and value.left.value is statement.result
            and isinstance(value.right, ImmExpr)
            and isinstance(value.right.value, Number)
        ):
            return -value.right.value.value
        return None

    def function_requires_return_flag(self, function: Function) -> bool:
        """Whether this function needs a runtime flag to implement early return."""
        return self.block_requires_return_flag(function.instr)

    def block_requires_return_flag(self, block: Block) -> bool:
        for index, statement in enumerate(block.instr):
            if isinstance(statement, While) and self.block_may_return(statement.body):
                return True
            if isinstance(statement, Branch):
                if self.block_requires_return_flag(statement.true_label):
                    return True
                if statement.false_label and self.block_requires_return_flag(statement.false_label):
                    return True
            if self.statement_may_return(statement) and index + 1 < len(block.instr):
                return True
        return False

    def default_costume(self, name: str) -> dict[str, Any]:
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1" viewBox="0 0 1 1"></svg>'
        asset_id = md5(svg).hexdigest()
        self.assets[f"{asset_id}.svg"] = svg
        return {
            "assetId": asset_id,
            "name": name,
            "md5ext": f"{asset_id}.svg",
            "dataFormat": "svg",
            "bitmapResolution": 1,
            "rotationCenterX": 0,
            "rotationCenterY": 0,
        }

    def sound_entries(self) -> list[dict[str, Any]]:
        entries = []
        for sound in self.sound_assets:
            asset_id = md5(sound["data"]).hexdigest()
            self.assets[f"{asset_id}.wav"] = sound["data"]
            entries.append({
                "name": sound["name"],
                "assetId": asset_id,
                "dataFormat": "wav",
                "format": "",
                "rate": sound["rate"],
                "sampleCount": sound["sample_count"],
                "md5ext": f"{asset_id}.wav",
            })
        return entries

    def new_id(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    def block(self, opcode: str, *, parent: str | None = None, top: bool = False) -> str:
        block_id = self.new_id("b")
        self.blocks[block_id] = {
            "opcode": opcode,
            "next": None,
            "parent": parent,
            "inputs": {},
            "fields": {},
            "shadow": False,
            "topLevel": top,
        }
        if top:
            self.blocks[block_id]["x"] = 0
            self.blocks[block_id]["y"] = 0
        return block_id

    def primitive(self, value: Number | String) -> list[Any]:
        if isinstance(value, Number):
            return [1, [4, str(value.value)]]
        return [1, [10, value.value]]

    def reporter_input(self, block_id: str, name: str, reporter: str | list[Any]) -> None:
        self.blocks[block_id]["inputs"][name] = reporter if isinstance(reporter, list) else [3, reporter, [10, ""]]
        if isinstance(reporter, str):
            self.blocks[reporter]["parent"] = block_id

    def variable_id(self, variable: Variable) -> str:
        return self.variable_ids[id(variable)]

    def list_id(self, list_info: ListInfo) -> str:
        if list_info.is_global:
            return self.global_lists[list_info.list_name]
        return self.list_ids[id(list_info)]

    def variable_reporter(self, variable: Variable, parent: str | None = None) -> str:
        if id(variable) in self.argument_variables:
            block_id = self.block("argument_reporter_string_number", parent=parent)
            self.blocks[block_id]["fields"] = {"VALUE": [variable.name, None]}
            return block_id
        block_id = self.block("data_variable", parent=parent)
        self.blocks[block_id]["fields"] = {"VARIABLE": [variable.name, self.variable_id(variable)]}
        return block_id

    def internal_variable_reporter(self, name: str, identifier: str, parent: str | None = None) -> str:
        block_id = self.block("data_variable", parent=parent)
        self.blocks[block_id]["fields"] = {"VARIABLE": [name, identifier]}
        return block_id

    def set_internal_variable(self, name: str, identifier: str, value: Any, parent: str | None = None) -> str:
        block_id = self.block("data_setvariableto", parent=parent)
        self.blocks[block_id]["fields"] = {"VARIABLE": [name, identifier]}
        self.reporter_input(block_id, "VALUE", value)
        return block_id

    def list_length(self, list_info: ListInfo, parent: str | None = None) -> str:
        block_id = self.block("data_lengthoflist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [list_info.list_name, self.list_id(list_info)]}
        return block_id

    def global_reporter(self, name: str, parent: str | None = None) -> str:
        block_id = self.block("data_variable", parent=parent)
        self.blocks[block_id]["fields"] = {"VARIABLE": [name, self.global_variables[name]]}
        return block_id

    def set_global(self, name: str, value: Any, parent: str | None = None) -> str:
        block_id = self.block("data_setvariableto", parent=parent)
        self.blocks[block_id]["fields"] = {"VARIABLE": [name, self.global_variables[name]]}
        self.reporter_input(block_id, "VALUE", value)
        return block_id

    def global_list_length(self, name: str, parent: str | None = None) -> str:
        block_id = self.block("data_lengthoflist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [name, self.global_lists[name]]}
        return block_id

    def runtime_list_push(self, list_info: ListInfo, value: Any, parent: str | None = None) -> str:
        block_id = self.block("data_addtolist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [list_info.list_name, self.list_id(list_info)]}
        self.reporter_input(block_id, "ITEM", value)
        return block_id

    def runtime_list_last(self, list_info: ListInfo, parent: str | None = None) -> str:
        block_id = self.block("data_itemoflist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [list_info.list_name, self.list_id(list_info)]}
        self.reporter_input(block_id, "INDEX", self.list_length(list_info))
        return block_id

    def runtime_list_pop(self, list_info: ListInfo, parent: str | None = None) -> str:
        block_id = self.block("data_deleteoflist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [list_info.list_name, self.list_id(list_info)]}
        self.reporter_input(block_id, "INDEX", self.list_length(list_info))
        return block_id

    def global_list_last(self, name: str, parent: str | None = None) -> str:
        block_id = self.block("data_itemoflist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [name, self.global_lists[name]]}
        self.reporter_input(block_id, "INDEX", self.global_list_length(name))
        return block_id

    def push_global_list(self, name: str, value: Any, parent: str | None = None) -> str:
        block_id = self.block("data_addtolist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [name, self.global_lists[name]]}
        self.reporter_input(block_id, "ITEM", value)
        return block_id

    def pop_global_list(self, name: str, parent: str | None = None) -> str:
        block_id = self.block("data_deleteoflist", parent=parent)
        self.blocks[block_id]["fields"] = {"LIST": [name, self.global_lists[name]]}
        self.reporter_input(block_id, "INDEX", self.global_list_length(name))
        return block_id

    def one_based(self, index: Expr, parent: str | None = None) -> str | list[Any]:
        """Convert a zero-based IR index to Scratch's one-based index.

        Peepholes keep the common shapes free of an extra add block:
        ``length - 1`` (the last item) becomes ``length`` directly,
        ``x - 1`` becomes ``x``, constants fold, and ``x + k`` merges.
        """
        if isinstance(index, ImmExpr) and isinstance(index.value, Number):
            return self.primitive(Number(index.value.value + 1))
        if isinstance(index, Sub) and isinstance(index.right, ImmExpr) \
                and isinstance(index.right.value, Number):
            if index.right.value.value == 1:
                return self.expr(index.left, parent)
            return self.expr(
                Add(index.left, ImmExpr(Number(1 - index.right.value.value))), parent
            )
        if isinstance(index, Add):
            for side, other in ((index.left, index.right), (index.right, index.left)):
                if isinstance(side, ImmExpr) and isinstance(side.value, Number):
                    return self.expr(
                        Add(other, ImmExpr(Number(side.value.value + 1))), parent
                    )
        add = self.block("operator_add", parent=parent)
        self.reporter_input(add, "NUM1", self.expr(index))
        self.reporter_input(add, "NUM2", self.primitive(Number(1)))
        return add

    def expr(self, expression: Expr, parent: str | None = None) -> str | list[Any]:
        if isinstance(expression, ImmExpr):
            return self.primitive(expression.value)
        if isinstance(expression, VariableExpr):
            return self.variable_reporter(expression.value, parent)
        if isinstance(expression, BuiltinExpr | BuiltinBoolExpr):
            reporters = {
                "KeyPressed": ("sensing_keypressed", ("KEY_OPTION",)),
                "MousePressed": ("sensing_mousedown", ()),
                "MouseX": ("sensing_mousex", ()),
                "MouseY": ("sensing_mousey", ()),
                "Random": ("operator_random", ("FROM", "TO")),
                "Join": ("operator_join", ("STRING1", "STRING2")),
                "LetterOf": ("operator_letter_of", ("LETTER", "STRING")),
                "TextLength": ("operator_length", ("STRING",)),
                "Contains": ("operator_contains", ("STRING1", "STRING2")),
                "Round": ("operator_round", ("NUM",)),
                "Timer": ("sensing_timer", ()),
                "Tempo": ("music_getTempo", ()),
                "Volume": ("sound_volume", ()),
            }
            math_operations = {
                "Abs": "abs", "Floor": "floor", "Ceil": "ceiling", "Sqrt": "sqrt",
                "Sin": "sin", "Cos": "cos", "Tan": "tan", "Asin": "asin",
                "Acos": "acos", "Atan": "atan", "Ln": "ln", "Log": "log",
                "Exp": "e ^", "Exp10": "10 ^",
            }
            if expression.name in math_operations:
                block_id = self.block("operator_mathop", parent=parent)
                self.blocks[block_id]["fields"] = {
                    "OPERATOR": [math_operations[expression.name], None]
                }
                self.reporter_input(block_id, "NUM", self.expr(expression.params[0]))
                return block_id
            if expression.name == "ToString":
                # Scratch's join coerces its inputs to strings.
                block_id = self.block("operator_join", parent=parent)
                self.reporter_input(block_id, "STRING1", self.expr(expression.params[0]))
                self.reporter_input(block_id, "STRING2", self.primitive(String("")))
                return block_id
            if expression.name == "ToNumber":
                block_id = self.block("operator_add", parent=parent)
                self.reporter_input(block_id, "NUM1", self.expr(expression.params[0]))
                self.reporter_input(block_id, "NUM2", self.primitive(Number(0)))
                return block_id
            try:
                opcode, inputs = reporters[expression.name]
            except KeyError as error:
                raise NotImplementedError(f"unsupported builtin reporter: {expression.name}") from error
            if opcode.startswith("music_"):
                self.uses_music = True
            block_id = self.block(opcode, parent=parent)
            for input_name, value in zip(inputs, expression.params):
                self.reporter_input(block_id, input_name, self.expr(value))
            return block_id
        if isinstance(expression, ListLength):
            return self.list_length(expression.list_id, parent)
        if isinstance(expression, ListContains):
            block_id = self.block("data_listcontainsitem", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [expression.list_id.list_name, self.list_id(expression.list_id)]}
            self.reporter_input(block_id, "ITEM", self.expr(expression.value))
            return block_id
        if isinstance(expression, ListIndexOf):
            # Scratch reports a one-based index, or 0 when absent; subtracting
            # one gives nano_cust's zero-based index, or -1 when absent.
            block_id = self.block("operator_subtract", parent=parent)
            item_number = self.block("data_itemnumoflist", parent=block_id)
            self.blocks[item_number]["fields"] = {"LIST": [expression.list_id.list_name, self.list_id(expression.list_id)]}
            self.reporter_input(item_number, "ITEM", self.expr(expression.value))
            self.reporter_input(block_id, "NUM1", item_number)
            self.reporter_input(block_id, "NUM2", self.primitive(Number(1)))
            return block_id
        if isinstance(expression, Truthy):
            # IRGen normalizes every boolean stored into a cell to 1/0
            # (comparisons are stored as ``(bool) + 0``), so one equality
            # test is enough.
            block_id = self.block("operator_equals", parent=parent)
            self.reporter_input(block_id, "OPERAND1", self.expr(expression.value))
            self.reporter_input(block_id, "OPERAND2", self.primitive(Number(1)))
            return block_id
        if isinstance(expression, ListGet):
            block_id = self.block("data_itemoflist", parent=parent)
            self.reporter_input(block_id, "INDEX", self.one_based(expression.index))
            self.blocks[block_id]["fields"] = {"LIST": [expression.list_id.list_name, self.list_id(expression.list_id)]}
            return block_id

        arithmetic = {
            Add: "operator_add", Sub: "operator_subtract", Mul: "operator_multiply",
            Div: "operator_divide", Mod: "operator_mod",
        }
        for ir_type, opcode in arithmetic.items():
            if isinstance(expression, ir_type):
                block_id = self.block(opcode, parent=parent)
                self.reporter_input(block_id, "NUM1", self.expr(expression.left))
                self.reporter_input(block_id, "NUM2", self.expr(expression.right))
                return block_id

        boolean = {
            Eq: "operator_equals", Lt: "operator_lt", Gt: "operator_gt",
            And: "operator_and", Or: "operator_or",
        }
        for ir_type, opcode in boolean.items():
            if isinstance(expression, ir_type):
                block_id = self.block(opcode, parent=parent)
                self.reporter_input(block_id, "OPERAND1" if ir_type in (And, Or) else "OPERAND1", self.expr(expression.left))
                self.reporter_input(block_id, "OPERAND2" if ir_type in (And, Or) else "OPERAND2", self.expr(expression.right))
                return block_id
        if isinstance(expression, Not):
            block_id = self.block("operator_not", parent=parent)
            self.reporter_input(block_id, "OPERAND", self.expr(expression.value))
            return block_id
        if isinstance(expression, Ne):
            block_id = self.block("operator_not", parent=parent)
            equals = self.block("operator_equals", parent=block_id)
            self.reporter_input(equals, "OPERAND1", self.expr(expression.left))
            self.reporter_input(equals, "OPERAND2", self.expr(expression.right))
            self.reporter_input(block_id, "OPERAND", equals)
            return block_id
        if isinstance(expression, Le):
            # Scratch has no <=; not(>) evaluates each side once.
            return self.expr(Not(Gt(expression.left, expression.right)), parent)
        if isinstance(expression, Ge):
            return self.expr(Not(Lt(expression.left, expression.right)), parent)
        raise NotImplementedError(f"unsupported expression: {type(expression).__name__}")

    def attach_substack(self, owner: str, name: str, block: Block) -> None:
        first = self.emit_statements(block.instr, owner)
        self.blocks[owner]["inputs"][name] = [2, first] if first else [2, None]

    def procedure_call(self, call: Call, parent: str | None) -> str:
        return self.procedure_call_inputs(call.callee, [self.expr(value) for value in call.params], parent)

    def _inlineable_body(self, function: Function) -> bool:
        """Straight-line bodies only: no branches, loops, or early return."""
        return not any(
            isinstance(statement, (Branch, While))
            for statement in function.instr.instr
        )

    def decide_inline_functions(self) -> set[Function]:
        """Functions to expand at call sites, @inline or automatically.

        Automatic inlining only fires when it provably reduces the block
        count: a single call site in the owning sprite, a straight-line
        body, and at most two parameters (definition + prototype + call
        is three blocks; each parameter costs one store when expanded).
        @unwarp functions are excluded because expanding them into a
        warp caller would drop their per-call frame yield.

        ``fully_inlined_functions`` additionally have every call site in
        the owning sprite, so their definition is not emitted at all.
        """
        sites: dict[Function, list[int]] = {}
        for sprite_index, sprite in enumerate(self.sprites):
            for function in sprite.func:
                if function not in self.live_functions:
                    continue
                for callee in self._called_functions(function.instr):
                    sites.setdefault(callee, []).append(sprite_index)
            for callee in self._called_functions(sprite.init):
                sites.setdefault(callee, []).append(sprite_index)
        self.call_sites = sites
        expandable: set[Function] = set()
        for function in self.live_functions:
            if function is self.module.entry_point:
                continue
            if function in self.cross_sprite_functions:
                continue
            if not self._inlineable_body(function):
                continue
            function_sites = sites.get(function, [])
            if "inline" in function.annotations:
                expandable.add(function)
            elif (
                len(function_sites) == 1
                and function_sites[0] == self.function_owner[function]
                and len(function.params) <= 2
                and "unwarp" not in function.annotations
            ):
                expandable.add(function)
        # Remove anything that can reach itself through expandable calls:
        # mutual or self recursion through expansion would never terminate.
        def reaches_self(start: Function) -> bool:
            seen: set[Function] = set()
            pending = [
                callee for callee in self._called_functions(start.instr)
                if callee in expandable
            ]
            while pending:
                current = pending.pop()
                if current is start:
                    return True
                if current in seen:
                    continue
                seen.add(current)
                pending.extend(
                    callee for callee in self._called_functions(current.instr)
                    if callee in expandable
                )
            return False

        expandable = {f for f in expandable if not reaches_self(f)}
        self.fully_inlined_functions = {
            function for function in expandable
            if sites.get(function)
            and all(
                site == self.function_owner[function]
                for site in sites[function]
            )
        }
        entry = self.module.entry_point
        self.entry_inlined = bool(
            entry is not None
            and "unwarp" in entry.annotations
            and not entry.params
            and entry not in self.cross_sprite_functions
            and not sites.get(entry)
        )
        return expandable

    def can_inline(self, function: Function) -> bool:
        return (
            function in self.inline_functions
            and self.function_owner[function] == self.current_sprite_index
        )

    def inline_call(self, call: Call, parent: str | None) -> str | None:
        """Expand a compact function at its call site.

        A parameter bound to a variable or constant is substituted into
        the body instead of stored, when nothing in the body can change
        that variable's value first (no calls, no store to it).  This
        keeps the parameter cell itself out of the generated project.
        """
        import copy

        instructions = call.callee.instr.instr
        if instructions and isinstance(instructions[-1], Return):
            instructions = instructions[:-1]
        # Deep-copy the body so substitution cannot mutate the shared IR,
        # but keep Variable/ListInfo/Function identity: the emitter keys
        # variable and list ids by object identity.
        memo: dict[int, Any] = {}

        def preserve(node: Any) -> None:
            if isinstance(node, (Variable, ListInfo, Function)):
                memo[id(node)] = node
                return
            if is_dataclass(node):
                for field_info in fields(node):
                    preserve(getattr(node, field_info.name))
            elif isinstance(node, list):
                for item in node:
                    preserve(item)

        preserve(instructions)
        instructions = copy.deepcopy(instructions, memo)
        body_has_call = bool(self._called_functions(Block(instructions)))
        stored_variables = self._assigned_variables(Block(instructions))
        substitutions: dict[int, Expr] = {}
        first: str | None = None
        previous: str | None = None
        for parameter, value in zip(call.callee.params, call.params):
            if isinstance(value, VariableExpr) and value.value is parameter:
                continue
            # A parameter the body assigns to must keep its cell: reads
            # after the store have to see the stored value, not the
            # caller's argument substituted in.
            if id(parameter) in stored_variables:
                assignment = self.emit_statement(Move(parameter, value), parent)
                if assignment is not None:
                    first, previous = self.link(first, previous, assignment)
                continue
            if isinstance(value, ImmExpr) or (
                isinstance(value, VariableExpr)
                and not body_has_call
                and id(value.value) not in stored_variables
            ):
                substitutions[id(parameter)] = value
                continue
            assignment = self.emit_statement(Move(parameter, value), parent)
            if assignment is None:
                continue
            first, previous = self.link(first, previous, assignment)
        if substitutions:
            def substitute(node: Any) -> Any:
                if isinstance(node, VariableExpr) and id(node.value) in substitutions:
                    return substitutions[id(node.value)]
                if is_dataclass(node) and not isinstance(
                    node, (Function, Sprite, Module)
                ):
                    for field_info in fields(node):
                        setattr(
                            node, field_info.name,
                            substitute(getattr(node, field_info.name)),
                        )
                elif isinstance(node, list):
                    return [substitute(item) for item in node]
                return node

            instructions = [substitute(instruction) for instruction in instructions]
        body = self.emit_statements(instructions, parent)
        if body is not None:
            first, previous = self.link(first, previous, body)
        return first

    def procedure_call_inputs(self, callee: Function, values: list[str | list[Any]], parent: str | None, *, manage_return_flag: bool = True) -> str:
        procedure = self.procedures[callee]
        proccode, argument_ids, _ = procedure
        block_id = self.block("procedures_call", parent=parent)
        self.blocks[block_id]["mutation"] = {
            "tagName": "mutation", "children": [], "proccode": proccode,
            "argumentids": json.dumps(argument_ids),
            "warp": "false" if "unwarp" in callee.annotations else "true",
        }
        for argument_id, value in zip(argument_ids, values):
            self.reporter_input(block_id, argument_id, value)
        if not manage_return_flag or callee not in self.functions_requiring_return_flag:
            return block_id
        if self.return_flag_id is None or self.return_flag_stack_id is None:
            raise RuntimeError("procedure call outside a sprite target")

        # Scratch has no return instruction for a custom block.  A callee sets
        # the flag when it executes IR Return.  A caller that is executing
        # has flag 0, so a non-recursive callee only needs the flag cleared
        # before and after the call.  The flag is saved on a stack per call
        # only when the callee can re-enter a suspended activation.
        first: str | None = None
        previous: str | None = None
        if callee not in self.cyclic_functions:
            sequence = (
                self.set_internal_variable("__nc_backend_return_flag__", self.return_flag_id, self.primitive(Number(0)), parent),
                block_id,
                self.set_internal_variable("__nc_backend_return_flag__", self.return_flag_id, self.primitive(Number(0)), parent),
            )
        else:
            sequence = (
                self.push_internal_return_flag(parent),
                self.set_internal_variable("__nc_backend_return_flag__", self.return_flag_id, self.primitive(Number(0)), parent),
                block_id,
                self.restore_internal_return_flag(parent),
            )
        for current in sequence:
            first, previous = self.link(first, previous, current)
        assert first is not None
        return first

    def push_internal_return_flag(self, parent: str | None) -> str:
        assert self.return_flag_id is not None and self.return_flag_stack_id is not None
        block_id = self.block("data_addtolist", parent=parent)
        self.blocks[block_id]["fields"] = {
            "LIST": ["__nc_backend_return_flag_stack__", self.return_flag_stack_id]
        }
        self.reporter_input(block_id, "ITEM", self.internal_variable_reporter("__nc_backend_return_flag__", self.return_flag_id))
        return block_id

    def restore_internal_return_flag(self, parent: str | None) -> str:
        assert self.return_flag_id is not None and self.return_flag_stack_id is not None
        set_flag = self.set_internal_variable(
            "__nc_backend_return_flag__", self.return_flag_id,
            self.internal_return_flag_stack_last(), parent,
        )
        delete = self.block("data_deleteoflist", parent=parent)
        self.blocks[delete]["fields"] = {
            "LIST": ["__nc_backend_return_flag_stack__", self.return_flag_stack_id]
        }
        self.reporter_input(delete, "INDEX", self.internal_return_flag_stack_length())
        self.blocks[set_flag]["next"] = delete
        self.blocks[delete]["parent"] = parent
        return set_flag

    def internal_return_flag_stack_length(self, parent: str | None = None) -> str:
        assert self.return_flag_stack_id is not None
        block_id = self.block("data_lengthoflist", parent=parent)
        self.blocks[block_id]["fields"] = {
            "LIST": ["__nc_backend_return_flag_stack__", self.return_flag_stack_id]
        }
        return block_id

    def internal_return_flag_stack_last(self, parent: str | None = None) -> str:
        assert self.return_flag_stack_id is not None
        block_id = self.block("data_itemoflist", parent=parent)
        self.blocks[block_id]["fields"] = {
            "LIST": ["__nc_backend_return_flag_stack__", self.return_flag_stack_id]
        }
        self.reporter_input(block_id, "INDEX", self.internal_return_flag_stack_length())
        return block_id

    def link(self, first: str | None, previous: str | None, block_id: str) -> tuple[str, str]:
        if first is None:
            first = block_id
        if previous is not None:
            self.blocks[previous]["next"] = block_id
            self.blocks[block_id]["parent"] = self.blocks[previous]["parent"]
        return first, self.tail(block_id)

    def tail(self, first: str) -> str:
        current = first
        while self.blocks[current]["next"] is not None:
            current = self.blocks[current]["next"]
        return current

    def cross_sprite_call(self, call: Call, parent: str | None) -> str:
        """Lower a foreign-sprite call through a synchronous broadcast."""
        if self.current_return_value is None:
            raise RuntimeError("cross-sprite call outside a sprite target")
        first: str | None = None
        previous: str | None = None
        def append(block_id: str) -> None:
            nonlocal first, previous
            first, previous = self.link(first, previous, block_id)

        # Preserve the complete foreign-call frame.  Saving every argument
        # slot, rather than just the callee's arity, is what makes A -> B -> C
        # calls restore A's pending B arguments exactly.
        append(self.push_global_list(
            "__nc_cross_return_stack__",
            self.global_reporter("__nc_cross_return_value__"),
            parent,
        ))
        for index in range(self.cross_arg_count):
            name = f"__nc_cross_arg_{index}__"
            append(self.push_global_list(
                f"__nc_cross_arg_{index}_stack__", self.global_reporter(name), parent
            ))
        for index, value in enumerate(call.params):
            set_arg = self.set_global(f"__nc_cross_arg_{index}__", self.expr(value), parent)
            append(set_arg)
        owner = self.function_owner[call.callee]
        message = f"__nc_call_{owner}_{call.callee.name}__"
        broadcast = self.block("event_broadcastandwait", parent=parent)
        self.blocks[broadcast]["fields"] = {"BROADCAST_OPTION": [message, self.broadcast_ids[message]]}
        append(broadcast)
        restore = self.block("data_setvariableto", parent=parent)
        self.blocks[restore]["fields"] = {
            "VARIABLE": [self.current_return_value.name, self.variable_id(self.current_return_value)]
        }
        self.reporter_input(restore, "VALUE", self.global_reporter("__nc_cross_return_value__"))
        append(restore)
        for index in reversed(range(self.cross_arg_count)):
            name = f"__nc_cross_arg_{index}__"
            append(self.set_global(
                name, self.global_list_last(f"__nc_cross_arg_{index}_stack__"), parent
            ))
            append(self.pop_global_list(f"__nc_cross_arg_{index}_stack__", parent))
        append(self.set_global(
            "__nc_cross_return_value__",
            self.global_list_last("__nc_cross_return_stack__"),
            parent,
        ))
        append(self.pop_global_list("__nc_cross_return_stack__", parent))
        if first is None:
            raise RuntimeError("call lowering produced no blocks")
        return first

    def emit_cross_sprite_handler(self, function: Function) -> None:
        owner = self.function_owner[function]
        message = f"__nc_call_{owner}_{function.name}__"
        hat = self.block("event_whenbroadcastreceived", top=True)
        self.blocks[hat]["fields"] = {"BROADCAST_OPTION": [message, self.broadcast_ids[message]]}
        inputs = [self.global_reporter(f"__nc_cross_arg_{index}__") for index in range(len(function.params))]
        call = self.procedure_call_inputs(function, inputs, hat)
        if self.current_return_value is None or self.current_return_stack is None:
            raise RuntimeError("cross-sprite handler has no return value variable")
        copy_result = self.set_global(
            "__nc_cross_return_value__",
            self.variable_reporter(self.current_return_value),
            hat,
        )
        # The target may already have a suspended procedure which made the
        # foreign call.  Re-entering it through a broadcast must therefore
        # save the return-value cell (object identity travels in hidden
        # arguments now, so there is no object cell to preserve).
        sequence = [
            self.runtime_list_push(
                self.current_return_stack,
                self.variable_reporter(self.current_return_value),
                hat,
            ),
        ]
        # List arguments arrive in global transfer lists; copy them
        # into the parameter lists before the call and back out after.
        pre_first = self.emit_statements(function.cross_pre.instr, hat)
        if pre_first is not None:
            sequence.append(pre_first)
        sequence.append(call)
        post_first = self.emit_statements(function.cross_post.instr, hat)
        if post_first is not None:
            sequence.append(post_first)
        sequence += [
            copy_result,
            self.set_internal_variable(
                self.current_return_value.name,
                self.variable_id(self.current_return_value),
                self.runtime_list_last(self.current_return_stack),
                hat,
            ),
            self.runtime_list_pop(self.current_return_stack, hat),
        ]
        # A foreign call is only emitted from an active statement.  Once its
        # handler has restored the suspended frame, its caller must be
        # runnable again even when this target was re-entered by a nested
        # broadcast.  Terminal-return-only targets have no such flag.
        if self.return_flag_id is not None:
            sequence.append(self.set_internal_variable(
                "__nc_backend_return_flag__", self.return_flag_id,
                self.primitive(Number(0)), hat,
            ))
        first: str | None = None
        previous: str | None = None
        for block_id in sequence:
            first, previous = self.link(first, previous, block_id)
        assert first is not None
        self.blocks[hat]["next"] = first

    def emit_statement(self, statement: Stmt, parent: str | None) -> str | None:
        if isinstance(statement, BuiltinCall):
            opcodes = {
                "Move": ("motion_gotoxy", ("X", "Y")),
                "MoveSteps": ("motion_movesteps", ("STEPS",)),
                "TurnRight": ("motion_turnright", ("DEGREES",)),
                "TurnLeft": ("motion_turnleft", ("DEGREES",)),
                "SetDirection": ("motion_pointindirection", ("DIRECTION",)),
                "PenDown": ("pen_penDown", ()),
                "PenUp": ("pen_penUp", ()),
                "PenColor": ("pen_setPenColorToColor", ("COLOR",)),
                "PenSize": ("pen_setPenSizeTo", ("SIZE",)),
                "ClearPen": ("pen_clear", ()),
                "Wait": ("control_wait", ("DURATION",)),
                "Say": ("looks_say", ("MESSAGE",)),
                "SayFor": ("looks_sayforsecs", ("MESSAGE", "SECS")),
                "Think": ("looks_think", ("MESSAGE",)),
                "ThinkFor": ("looks_thinkforsecs", ("MESSAGE", "SECS")),
                "Show": ("looks_show", ()), "Hide": ("looks_hide", ()),
                "NextCostume": ("looks_nextcostume", ()),
                "SetSize": ("looks_setsizeto", ("SIZE",)),
                "ChangeSize": ("looks_changesizeby", ("CHANGE",)),
                "ClearEffects": ("looks_cleargraphiceffects", ()),
                "SetX": ("motion_setx", ("X",)), "SetY": ("motion_sety", ("Y",)),
                "ChangeX": ("motion_changexby", ("DX",)), "ChangeY": ("motion_changeyby", ("DY",)),
                "GlideTo": ("motion_glidesecstoxy", ("SECS", "X", "Y")),
                "ResetTimer": ("sensing_resettimer", ()),
                "PlayNote": ("music_playNoteForBeats", ("NOTE", "BEATS")),
                "PlayDrum": ("music_playDrumForBeats", ("DRUM", "BEATS")),
                "Rest": ("music_restForBeats", ("BEATS",)),
                "SetInstrument": ("music_setInstrument", ("INSTRUMENT",)),
                "SetTempo": ("music_setTempo", ("TEMPO",)),
                "ChangeTempo": ("music_changeTempo", ("TEMPO",)),
                "StopSounds": ("sound_stopallsounds", ()),
                "SetVolume": ("sound_setvolumeto", ("VOLUME",)),
                "ChangeVolume": ("sound_changevolumeby", ("VOLUME",)),
            }
            if statement.name in ("PlaySound", "PlaySoundWait"):
                opcode = (
                    "sound_play" if statement.name == "PlaySound"
                    else "sound_playuntildone"
                )
                block_id = self.block(opcode, parent=parent)
                value = statement.params[0]
                if isinstance(value, ImmExpr) and isinstance(value.value, String):
                    # Literal: "sounds/shot.wav" plays the embedded sound
                    # named "shot"; a bare name plays that sound directly.
                    # Emit the normal shadow menu block the GUI generates.
                    name = value.value.value
                    if name.lower().endswith(".wav"):
                        name = Path(name).stem
                    menu = self.block("sound_sounds_menu", parent=block_id)
                    self.blocks[menu]["shadow"] = True
                    self.blocks[menu]["fields"] = {"SOUND_MENU": [name, None]}
                    self.blocks[block_id]["inputs"]["SOUND_MENU"] = [1, menu]
                else:
                    self.reporter_input(
                        block_id, "SOUND_MENU", self.expr(value)
                    )
                return block_id
            try:
                opcode, inputs = opcodes[statement.name]
            except KeyError as error:
                raise NotImplementedError(f"unsupported builtin: {statement.name}") from error
            if opcode.startswith("pen_"):
                self.uses_pen = True
            if opcode.startswith("music_"):
                self.uses_music = True
            block_id = self.block(opcode, parent=parent)
            for input_name, value in zip(inputs, statement.params):
                self.reporter_input(block_id, input_name, self.expr(value))
            return block_id
        if isinstance(statement, Move):
            change = self._change_by_amount(statement)
            if change is not None:
                block_id = self.block("data_changevariableby", parent=parent)
                self.blocks[block_id]["fields"] = {"VARIABLE": [statement.result.name, self.variable_id(statement.result)]}
                self.reporter_input(block_id, "VALUE", self.primitive(Number(change)))
                return block_id
            block_id = self.block("data_setvariableto", parent=parent)
            self.blocks[block_id]["fields"] = {"VARIABLE": [statement.result.name, self.variable_id(statement.result)]}
            self.reporter_input(block_id, "VALUE", self.expr(statement.value))
            return block_id
        if isinstance(statement, ListSet):
            block_id = self.block("data_replaceitemoflist", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [statement.list_id.list_name, self.list_id(statement.list_id)]}
            self.reporter_input(block_id, "INDEX", self.one_based(statement.index))
            self.reporter_input(block_id, "ITEM", self.expr(statement.value))
            return block_id
        if isinstance(statement, ListInsert):
            block_id = self.block("data_insertatlist", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [statement.list_id.list_name, self.list_id(statement.list_id)]}
            self.reporter_input(block_id, "INDEX", self.one_based(statement.index))
            self.reporter_input(block_id, "ITEM", self.expr(statement.value))
            return block_id
        if isinstance(statement, ListDelete):
            block_id = self.block("data_deleteoflist", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [statement.list_id.list_name, self.list_id(statement.list_id)]}
            self.reporter_input(block_id, "INDEX", self.one_based(statement.index))
            return block_id
        if isinstance(statement, ListPop):
            block_id = self.block("data_deleteoflist", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [statement.list_id.list_name, self.list_id(statement.list_id)]}
            self.reporter_input(block_id, "INDEX", self.list_length(statement.list_id))
            return block_id
        if isinstance(statement, ListPush):
            block_id = self.block("data_addtolist", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [statement.list_id.list_name, self.list_id(statement.list_id)]}
            self.reporter_input(block_id, "ITEM", self.expr(statement.value))
            return block_id
        if isinstance(statement, ListReset):
            block_id = self.block("data_deletealloflist", parent=parent)
            self.blocks[block_id]["fields"] = {"LIST": [statement.list_id.list_name, self.list_id(statement.list_id)]}
            return block_id
        if isinstance(statement, Branch):
            opcode = "control_if_else" if statement.false_label else "control_if"
            block_id = self.block(opcode, parent=parent)
            self.reporter_input(block_id, "CONDITION", self.expr(statement.cond))
            self.attach_substack(block_id, "SUBSTACK", statement.true_label)
            if statement.false_label:
                self.attach_substack(block_id, "SUBSTACK2", statement.false_label)
            return block_id
        if isinstance(statement, While):
            block_id = self.block("control_repeat_until", parent=parent)
            if (
                self.current_function not in self.functions_requiring_return_flag
                and isinstance(statement.cond, Not)
            ):
                # repeat until (not x) is repeat until x with one less block.
                self.reporter_input(block_id, "CONDITION", self.expr(statement.cond.value))
                self.attach_substack(block_id, "SUBSTACK", statement.body)
                return block_id
            not_active = self.block("operator_not")
            condition = (
                self.active_condition_reporter(statement.cond)
                if self.current_function in self.functions_requiring_return_flag
                else self.expr(statement.cond)
            )
            self.reporter_input(not_active, "OPERAND", condition)
            self.reporter_input(block_id, "CONDITION", not_active)
            self.attach_substack(block_id, "SUBSTACK", statement.body)
            return block_id
        if isinstance(statement, Call):
            if self.function_owner[statement.callee] != self.current_sprite_index:
                return self.cross_sprite_call(statement, parent)
            call = self.inline_call(statement, parent) if self.can_inline(statement.callee) else self.procedure_call(statement, parent)
            if self.flattened and call is not None:
                assert self.current_function is not None
                caller_return = self.function_return_values[self.current_function]
                callee_return = self.function_return_values[statement.callee]
                if caller_return is not callee_return:
                    copy = self.set_internal_variable(
                        caller_return.name,
                        self.variable_id(caller_return),
                        self.variable_reporter(callee_return),
                        parent,
                    )
                    self.blocks[self.tail(call)]["next"] = copy
            return call
        if isinstance(statement, Return):
            # The return value has already been stored in __ReturnValue__ by
            # IRGen.  Stop following statements through the per-call flag.
            if self.current_function not in self.functions_requiring_return_flag:
                return None
            assert self.return_flag_id is not None
            return self.set_internal_variable(
                "__nc_backend_return_flag__", self.return_flag_id,
                self.primitive(Number(1)), parent,
            )
        raise NotImplementedError(f"unsupported statement: {type(statement).__name__}")

    def active_condition_reporter(self, condition: BoolExpr) -> str:
        assert self.return_flag_id is not None
        block_id = self.block("operator_and")
        equals = self.block("operator_equals", parent=block_id)
        self.reporter_input(equals, "OPERAND1", self.internal_variable_reporter("__nc_backend_return_flag__", self.return_flag_id))
        self.reporter_input(equals, "OPERAND2", self.primitive(Number(0)))
        self.reporter_input(block_id, "OPERAND1", equals)
        self.reporter_input(block_id, "OPERAND2", self.expr(condition))
        return block_id

    def guard_active(self, first: str, parent: str | None) -> str:
        assert self.return_flag_id is not None
        guard = self.block("control_if", parent=parent)
        equals = self.block("operator_equals", parent=guard)
        self.reporter_input(equals, "OPERAND1", self.internal_variable_reporter("__nc_backend_return_flag__", self.return_flag_id))
        self.reporter_input(equals, "OPERAND2", self.primitive(Number(0)))
        self.reporter_input(guard, "CONDITION", equals)
        self.blocks[guard]["inputs"]["SUBSTACK"] = [2, first]
        current: str | None = first
        while current is not None:
            self.blocks[current]["parent"] = guard
            current = self.blocks[current]["next"]
        return guard

    def statement_may_return(self, statement: Stmt) -> bool:
        """Whether executing this statement can set the current return flag."""
        if isinstance(statement, Return):
            return True
        if isinstance(statement, Branch):
            return (
                self.block_may_return(statement.true_label)
                or (statement.false_label is not None and self.block_may_return(statement.false_label))
            )
        if isinstance(statement, While):
            return self.block_may_return(statement.body)
        # Calls restore the caller's flag before control returns, so they do
        # not require a guard around the following statement.
        return False

    def block_may_return(self, block: Block) -> bool:
        return any(self.statement_may_return(statement) for statement in block.instr)

    def emit_statements(self, statements: list[Stmt], parent: str | None) -> str | None:
        first: str | None = None
        previous: str | None = None
        segment_first: str | None = None
        segment_previous: str | None = None
        guard_segment = False

        def flush_segment() -> None:
            nonlocal first, previous, segment_first, segment_previous
            if segment_first is None or segment_previous is None:
                return
            block_id = (
                self.guard_active(segment_first, parent)
                if guard_segment and self.current_function in self.functions_requiring_return_flag
                else segment_first
            )
            if first is None:
                first = block_id
            if previous is not None:
                self.blocks[previous]["next"] = block_id
                self.blocks[block_id]["parent"] = parent
            previous = self.tail(block_id)
            segment_first = None
            segment_previous = None

        for statement in statements:
            block_id = self.emit_statement(statement, parent)
            if block_id is None:
                continue
            if segment_first is None:
                segment_first = block_id
            elif segment_previous is not None:
                self.blocks[segment_previous]["next"] = block_id
                self.blocks[block_id]["parent"] = parent
            segment_previous = self.tail(block_id)

            # Statements through the first possible return may run without a
            # guard.  Everything after it is grouped into one guarded segment
            # until the next possible return, preserving early-return behavior
            # without wrapping every individual Scratch block.
            if self.statement_may_return(statement):
                flush_segment()
                guard_segment = True
        flush_segment()
        return first

    def register_procedures(self, sprite: Sprite) -> None:
        for function in sprite.func:
            if function not in self.live_functions:
                continue
            names = [parameter.name for parameter in function.params]
            argument_ids = [self.new_id("arg") for _ in function.params]
            suffix = "" if not names else " " + " ".join("%s" for _ in names)
            name = function.name
            if self.flattened:
                name = f"{self.function_origin[function]}__{name}"
            self.procedures[function] = (name + suffix, argument_ids, names)

    def emit_function(self, function: Function, top_level: bool = True) -> None:
        proccode, argument_ids, names = self.procedures[function]
        definition = self.block("procedures_definition", top=top_level)
        prototype = self.block("procedures_prototype", parent=definition)
        self.blocks[prototype]["shadow"] = True
        self.blocks[prototype]["mutation"] = {
            "tagName": "mutation", "children": [], "proccode": proccode,
            "argumentids": json.dumps(argument_ids), "argumentnames": json.dumps(names),
            "argumentdefaults": json.dumps(["" for _ in names]),
            "warp": "false" if "unwarp" in function.annotations else "true",
        }
        self.blocks[definition]["inputs"] = {"custom_block": [1, prototype]}
        old_function = self.current_function
        old_arguments = self.argument_variables
        self.current_function = function
        # A parameter the body assigns to cannot be read through the
        # argument reporter: the reporter always yields the caller's
        # original value, so stores would be invisible to later reads
        # (this silently broke e.g. sorting vertices by swapping
        # parameters).  Such parameters are copied into their sprite
        # variable cell at entry and read from the cell instead.
        assigned = self._assigned_variables(function.instr)
        materialized = [
            parameter for parameter in function.params
            if id(parameter) in assigned
        ]
        self.argument_variables = {
            id(parameter) for parameter in function.params
        } - {id(parameter) for parameter in materialized}
        instructions = function.instr.instr
        if instructions and isinstance(instructions[-1], Return):
            # A trailing return only sets the return flag; nothing runs
            # after it, so the store is dead.
            instructions = instructions[:-1]
        first: str | None = None
        previous: str | None = None
        for parameter in materialized:
            reporter = self.block(
                "argument_reporter_string_number", parent=definition
            )
            self.blocks[reporter]["fields"] = {"VALUE": [parameter.name, None]}
            copy = self.block("data_setvariableto", parent=definition)
            self.blocks[copy]["fields"] = {
                "VARIABLE": [parameter.name, self.variable_id(parameter)]
            }
            self.reporter_input(copy, "VALUE", reporter)
            first, previous = self.link(first, previous, copy)
        body_first = self.emit_statements(instructions, definition)
        if body_first is not None:
            first, previous = self.link(first, previous, body_first)
        self.blocks[definition]["next"] = first
        self.current_function = old_function
        self.argument_variables = old_arguments

    def target(self, sprite: Sprite, layer_order: int) -> dict[str, Any]:
        self.blocks = {}
        self.current_sprite = sprite
        self.current_sprite_index = layer_order - 1
        self.variable_ids = {id(variable): self.new_id("v") for variable in sprite.variables}
        self.list_ids = {id(list_info): self.new_id("l") for list_info in sprite.lists}
        sprite_requires_return_flag = self.current_sprite_index in self.sprites_requiring_return_flag
        self.return_flag_id = self.new_id("v") if sprite_requires_return_flag else None
        self.return_flag_stack_id = self.new_id("l") if sprite_requires_return_flag else None
        self.current_return_value = next(
            (variable for variable in sprite.variables if variable.name.endswith("__ReturnValue__")),
            None,
        )
        self.current_return_stack = next(
            (list_info for list_info in sprite.lists if list_info.list_name.endswith("__ReturnStack__")),
            None,
        )
        self.register_procedures(sprite)
        for function in sprite.func:
            if function not in self.live_functions:
                continue
            if function in self.fully_inlined_functions:
                continue
            if function is self.module.entry_point and self.entry_inlined:
                continue
            self.emit_function(function)
        if not self.flattened:
            for function in sprite.func:
                if function in self.cross_sprite_functions:
                    self.emit_cross_sprite_handler(function)

        if self.module.entry_point in sprite.func:
            hat = self.block("event_whenflagclicked", top=True)
            sequence: list[str] = []
            if self.module.entry_point in self.functions_requiring_return_flag:
                assert self.return_flag_id is not None
                sequence.append(self.set_internal_variable(
                    "__nc_backend_return_flag__", self.return_flag_id,
                    self.primitive(Number(0)), hat,
                ))
            # Field initializers first: this sprite's inline, then every
            # other sprite's through broadcast-and-wait, then main.
            init_first = self.emit_statements(sprite.init.instr, hat)
            if init_first is not None:
                sequence.append(init_first)
            for message in self.init_broadcasts.values():
                broadcast = self.block("event_broadcastandwait", parent=hat)
                self.blocks[broadcast]["fields"] = {
                    "BROADCAST_OPTION": [message, self.broadcast_ids[message]]
                }
                sequence.append(broadcast)
            if self.entry_inlined:
                # An @unwarp main that nothing else calls runs directly in
                # the flag script: same non-warp yielding, no definition,
                # prototype, or call blocks.  A warp main stays a
                # procedure so its loops keep warp speed.
                entry = self.module.entry_point
                old_function = self.current_function
                old_arguments = self.argument_variables
                self.current_function = entry
                self.argument_variables = {
                    id(parameter) for parameter in entry.params
                }
                instructions = entry.instr.instr
                if instructions and isinstance(instructions[-1], Return):
                    instructions = instructions[:-1]
                body_first = self.emit_statements(instructions, hat)
                self.current_function = old_function
                self.argument_variables = old_arguments
                if body_first is not None:
                    sequence.append(body_first)
            else:
                sequence.append(self.procedure_call_inputs(
                    self.module.entry_point, [], hat, manage_return_flag=False
                ))
            first: str | None = None
            previous: str | None = None
            for block_id in sequence:
                first, previous = self.link(first, previous, block_id)
            self.blocks[hat]["next"] = first
        elif sprite.init.instr and self.current_sprite_index in self.init_broadcasts:
            message = self.init_broadcasts[self.current_sprite_index]
            hat = self.block("event_whenbroadcastreceived", top=True)
            self.blocks[hat]["fields"] = {
                "BROADCAST_OPTION": [message, self.broadcast_ids[message]]
            }
            self.blocks[hat]["next"] = self.emit_statements(sprite.init.instr, hat)

        used_variable_ids = {
            field[1]
            for block in self.blocks.values()
            for field_name, field in block["fields"].items()
            if field_name == "VARIABLE" and len(field) > 1
        }
        used_list_ids = {
            field[1]
            for block in self.blocks.values()
            for field_name, field in block["fields"].items()
            if field_name == "LIST" and len(field) > 1
        }
        return {
            "isStage": False, "name": sprite.name,
            "variables": {
                **{
                    self.variable_id(variable): [variable.name, 0]
                    for variable in sprite.variables
                    if self.variable_id(variable) in used_variable_ids
                },
                **({self.return_flag_id: ["__nc_backend_return_flag__", 0]}
                   if self.return_flag_id in used_variable_ids else {}),
            },
            "lists": {
                **{
                    # Slot 0 of the address table is the null object, so
                    # the first real object gets handle 1 instead of
                    # colliding with null (0).
                    self.list_id(list_info): [
                        list_info.list_name,
                        [0] if list_info.list_name.endswith(
                            "__Object_Address__"
                        ) else [],
                    ]
                    for list_info in sprite.lists
                    if self.list_id(list_info) in used_list_ids
                },
                **({self.return_flag_stack_id: ["__nc_backend_return_flag_stack__", []]}
                   if self.return_flag_stack_id in used_list_ids else {}),
            },
            "broadcasts": {}, "blocks": self.blocks, "comments": {}, "currentCostume": 0,
            "costumes": [self.default_costume("costume1")],
            "sounds": self.sound_entries(), "volume": 100, "layerOrder": layer_order,
            "tempo": 60, "videoTransparency": 50, "videoState": "on", "textToSpeechLanguage": None,
        }

    def project(self) -> dict[str, Any]:
        stage = {
            "isStage": True, "name": "Stage",
            "variables": {identifier: [name, 0] for name, identifier in self.global_variables.items()},
            "lists": {identifier: [name, []] for name, identifier in self.global_lists.items()},
            "broadcasts": self.broadcasts,
            "blocks": {}, "comments": {}, "currentCostume": 0,
            "costumes": [self.default_costume("backdrop1")], "sounds": [],
            "volume": 100, "layerOrder": 0, "tempo": 60, "videoTransparency": 50,
            "videoState": "on", "textToSpeechLanguage": None,
        }
        return {
            "targets": [stage, *[
                self.target(sprite, layer_order)
                for layer_order, sprite in enumerate(self.sprites, start=1)
            ]],
            "monitors": [],
            "extensions": [
                *(["pen"] if self.uses_pen else []),
                *(["music"] if self.uses_music else []),
            ],
            "meta": {"semver": "3.0.0", "vm": "0.2.0", "agent": "nano_cust"},
        }


def compile_to_sb3(
    module: Module,
    output_path: str | Path,
    sounds: list[dict[str, Any]] | None = None,
) -> Path:
    """Write ``module`` as a Scratch 3 ``.sb3`` archive and return its path."""
    destination = Path(output_path)
    if destination.suffix != ".sb3":
        destination = destination.with_suffix(".sb3")
    destination.parent.mkdir(parents=True, exist_ok=True)
    emitter = SB3Emitter(module, sounds)
    project = emitter.project()
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", json.dumps(project, ensure_ascii=False, separators=(",", ":")))
        for filename, data in emitter.assets.items():
            archive.writestr(filename, data)
    return destination
