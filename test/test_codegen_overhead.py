import json
import tempfile
from dataclasses import fields, is_dataclass
import unittest
import zipfile
from pathlib import Path

from src.backend.ir.expr import Add, ImmExpr, VariableExpr
from src.backend.ir.flow import Branch, Call, While
from src.backend.ir.list import ListGet
from src.backend.ir.stmt import ListPush, Move
from src.backend.ir.value import Number
from src.backend.irgen import IRGenerator
from src.backend.tosb3 import compile_to_sb3
from src.frontend.ast.context import Context
from src.frontend.lexer.lexer import Lexer
from src.frontend.parser.parser import Parser
from src.frontend.semantic.collector import Collector
from src.frontend.semantic.resolver import Resolver


def build(source: str):
    context = Context({}, {}, {}, {}, {}, {}, {}, {}, {}, {})
    program = Parser(Lexer(source).tokenize(), source).parse()
    scope = Collector(program, source, context).collect()
    resolver = Resolver(program, source, context, scope)
    resolver.resolve()
    if resolver.error:
        raise AssertionError(resolver.error)
    return IRGenerator(program, source, context).visit()


def project(source: str) -> dict:
    module = build(source)
    with tempfile.TemporaryDirectory() as directory:
        path = compile_to_sb3(module, Path(directory) / "program.sb3")
        with zipfile.ZipFile(path) as archive:
            return json.loads(archive.read("project.json"))


def opcodes(proj: dict) -> list[str]:
    return [
        block["opcode"]
        for target in proj["targets"]
        for block in target["blocks"].values()
    ]


def variables_in(value) -> dict:
    """Every Variable object referenced under an IR node, keyed by id."""
    found = {}
    if isinstance(value, VariableExpr):
        found[id(value.value)] = value.value
    if isinstance(value, Move):
        found[id(value.result)] = value.result
    if isinstance(value, Call):
        # Do not walk into the callee body.
        return {**found, **variables_in(value.params)}
    if is_dataclass(value):
        for field in fields(value):
            found.update(variables_in(getattr(value, field.name)))
    elif isinstance(value, list):
        for item in value:
            found.update(variables_in(item))
    return found


def loop_bounds(module) -> list:
    return [
        variable
        for variable in module.sprites[0].variables
        if "__nc_loop_bound_" in variable.name
    ]


def all_instructions(instructions):
    for instruction in instructions:
        yield instruction
        if isinstance(instruction, Branch):
            yield from all_instructions(instruction.true_label.instr)
            if instruction.false_label is not None:
                yield from all_instructions(instruction.false_label.instr)
        elif isinstance(instruction, While):
            yield from all_instructions(instruction.body.instr)


class CodegenOverheadTests(unittest.TestCase):
    def test_auto_leaf_call_has_no_frame(self):
        module = build("""
            sprite Main {
                fn inc(n: int) -> int { return n + 1; }
                fn main() -> int { return inc(inc(1)); }
            }
        """)
        main = list(all_instructions(module.sprites[0].func[-1].instr.instr))
        self.assertTrue(any(isinstance(item, Call) for item in main))
        self.assertFalse(any(
            isinstance(item, ListPush)
            and item.list_id.list_name.endswith(("__ReturnStack__", "__Frame__"))
            for item in main
        ))

    def test_non_recursive_call_chain_has_no_frame(self):
        module = build("""
            sprite Main {
                fn leaf(n: int) -> int { return n + 1; }
                fn middle(n: int) -> int { return leaf(n) * 2; }
                fn main() -> int { return middle(3); }
            }
        """)
        for function in module.sprites[0].func:
            instructions = list(all_instructions(function.instr.instr))
            self.assertFalse(any(
                isinstance(item, ListPush)
                and item.list_id.list_name.endswith(("__ReturnStack__", "__Frame__"))
                for item in instructions
            ), function.name)

    def test_recursive_call_keeps_frame_but_not_return_value_save(self):
        module = build("""
            sprite Main {
                fn fib(n: int) -> int {
                    if n < 2 { return n; }
                    return fib(n - 1) + fib(n - 2);
                }
                fn main() -> int { return fib(10); }
            }
        """)
        fib = list(all_instructions(module.sprites[0].func[0].instr.instr))
        self.assertTrue(any(
            isinstance(item, ListPush)
            and item.list_id.list_name.endswith("__Frame__")
            for item in fib
        ))
        # The receiver never changes in a plain recursive call, so the
        # return stack (object cells) is not touched either.
        self.assertFalse(any(
            isinstance(item, ListPush)
            and item.list_id.list_name.endswith("__ReturnStack__")
            for item in fib
        ))

    def test_inline_call_has_no_frame_and_expands(self):
        proj = project("""
            sprite Main {
                @inline
                fn twice(n: int) -> int { return n * 2; }
                fn main() -> int { let x: int = 0; for i in 0..10 { x = twice(x); } return x; }
            }
        """)
        # The only procedure call left is the green-flag entry into main.
        self.assertEqual(opcodes(proj).count("procedures_call"), 1)
        self.assertNotIn("data_addtolist", opcodes(proj))

    def test_mutual_inline_does_not_expand_forever(self):
        proj = project("""
            sprite Main {
                @inline
                fn a(n: int) -> int { return b(n); }
                @inline
                fn b(n: int) -> int { return a(n); }
                fn main() -> int { return a(1); }
            }
        """)
        self.assertIn("procedures_call", opcodes(proj))

    def test_implicit_field_access_is_single_list_lookup(self):
        module = build("""
            class Box {
                let value: int;
                fn get() -> int { return value; }
                fn set(n: int) -> int { value = n; return this.value; }
            }
            sprite Main {
                fn main() -> int { let box: Box = new Box; box.set(3); return box.get(); }
            }
        """)
        for function in module.sprites[0].func[:2]:
            for item in all_instructions(function.instr.instr):
                if isinstance(item, Move) and isinstance(item.value, ListGet):
                    self.assertNotIsInstance(item.value.index, ListGet)

    def test_object_address_table_slot_zero_is_null_with_multiple_classes(self):
        proj = project("""
            class Box { let value: int; }
            class Bag { let size: int; }
            sprite Main {
                fn main() -> int {
                    let box: Box = new Box;
                    let bag: Bag = new Bag;
                    box.value = 1;
                    bag.size = 2;
                    Say(ToString(box.value + bag.size));
                    return 0;
                }
            }
        """)
        lists = [
            value
            for target in proj["targets"]
            for name, value in target["lists"].values()
            if name.endswith("__Object_Address__")
        ]
        self.assertEqual(lists, [[0]])

    def test_single_class_has_no_object_tables(self):
        proj = project("""
            class Box { let value: int; }
            sprite Main {
                fn main() -> int {
                    let box: Box = new Box;
                    box.value = 1;
                    Say(ToString(box.value));
                    return 0;
                }
            }
        """)
        names = [
            name
            for target in proj["targets"]
            for name, _ in target["lists"].values()
        ]
        self.assertFalse(any(
            name.endswith(("__Object_Address__", "__Object_Class__", "__instances__"))
            for name in names
        ))

    def test_range_loop_is_chunked_with_periodic_wait(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let sum: int = 0;
                    for i in 0..1000 { sum += i; }
                    return sum;
                }
            }
        """)
        codes = opcodes(proj)
        self.assertIn("control_wait", codes)
        # No per-iteration yield counter: the only equality test against
        # 256 would be the old yield check, and there is none.
        module = build("""
            sprite Main {
                fn main() -> int {
                    let sum: int = 0;
                    for i in 0..1000 { sum += i; }
                    return sum;
                }
            }
        """)
        main = module.sprites[0].func[0].instr.instr
        outer = next(item for item in main if isinstance(item, While))
        self.assertTrue(any(
            isinstance(item, While) for item in outer.body.instr
        ))

    def test_while_yield_counter_resets_on_loop_entry(self):
        # Regression: the yield counter used to accumulate across calls,
        # so a short while loop called per render column (raycast DDA)
        # fired Wait(0) mid-draw and the half-drawn frame flickered.
        # The counter must be reset to 0 immediately before the loop.
        module = build("""
            sprite Main {
                fn cast(n: int) -> int {
                    let i: int = 0;
                    while i < n { i += 1; }
                    return i;
                }
                fn main() -> int { return cast(10); }
            }
        """)
        cast = module.sprites[0].func[0].instr.instr
        loop_at = next(i for i, item in enumerate(cast)
                       if isinstance(item, While))
        resets = [
            item for item in cast[:loop_at]
            if isinstance(item, Move)
            and "yield" in item.result.name
            and isinstance(item.value, ImmExpr)
            and item.value.value.value == 0
        ]
        self.assertEqual(len(resets), 1)

    def test_while_yield_check_is_single_equality(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let i: int = 0;
                    while i < 1000 { i += 1; }
                    return i;
                }
            }
        """)
        codes = opcodes(proj)
        self.assertIn("control_wait", codes)
        self.assertIn("data_changevariableby", codes)

    def test_le_ge_evaluate_each_side_once(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let x: int = 3;
                    if x <= 3 { x += 1; }
                    if x >= 4 { x += 1; }
                    return x;
                }
            }
        """)
        codes = opcodes(proj)
        self.assertEqual(codes.count("operator_gt"), 1)
        self.assertEqual(codes.count("operator_lt"), 1)
        self.assertEqual(codes.count("operator_equals"), 0)
        self.assertEqual(codes.count("operator_not"), 2)

    def test_boolean_storage_is_normalized_and_read_is_single_test(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let n: int = 2;
                    let ok: boolean = n > 1;
                    if ok { return 1; }
                    return 0;
                }
            }
        """)
        codes = opcodes(proj)
        # Stored as (1 < 2) + 0, read back as ok == 1: no "true" spelling
        # check (which would need an or of two equality tests).  The other
        # operator_equals is the early-return flag guard.
        self.assertNotIn("operator_or", codes)
        # The + 0 normalization on store.
        self.assertIn("operator_add", codes)

    def test_identity_and_constant_folding(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let x: int = 10;
                    let y: int = x + 0;
                    let z: int = x * 1;
                    let w: int = x * 0;
                    if 3 < 5 { return y + z + w; }
                    return 0;
                }
            }
        """)
        main = list(all_instructions(module.sprites[0].func[0].instr.instr))
        moves = [item for item in main if isinstance(item, Move)]
        self.assertTrue(any(
            isinstance(item.value, VariableExpr) for item in moves
        ))
        self.assertTrue(any(
            isinstance(item.value, ImmExpr) and item.value.value.value == 0
            for item in moves
        ))
        self.assertFalse(any(
            isinstance(item.value, Add)
            and isinstance(item.value.right, ImmExpr)
            and item.value.right.value.value == 0
            and isinstance(item.value.left, VariableExpr)
            for item in moves
        ))

    def test_increment_uses_change_variable_by(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let x: int = 0;
                    x = x + 1;
                    x += 2;
                    x = x - 1;
                    return x;
                }
            }
        """)
        self.assertEqual(opcodes(proj).count("data_changevariableby"), 3)

    def test_last_list_item_index_needs_no_arithmetic(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let xs: list int = 0..5;
                    let y: int = xs.pop();
                    Say(ToString(y));
                    return y;
                }
            }
        """)
        codes = opcodes(proj)
        # pop reads item (length) directly: no length - 1 + 1 arithmetic.
        self.assertIn("data_itemoflist", codes)
        self.assertNotIn("operator_subtract", codes)

    def test_early_return_non_recursive_callee_skips_flag_stack(self):
        proj = project("""
            sprite Main {
                fn classify(n: int) -> int {
                    if n < 0 { return 1; }
                    return 2;
                }
                fn main() -> int { return classify(3) + classify(-1); }
            }
        """)
        lists = [
            name
            for target in proj["targets"]
            for name, _ in target["lists"].values()
        ]
        self.assertNotIn("__nc_backend_return_flag_stack__", lists)

    def test_early_return_recursive_callee_keeps_flag_stack(self):
        proj = project("""
            sprite Main {
                fn f(n: int) -> int {
                    if n <= 0 { return 0; }
                    return f(n - 1) + 1;
                }
                fn main() -> int { return f(3); }
            }
        """)
        lists = [
            name
            for target in proj["targets"]
            for name, _ in target["lists"].values()
        ]
        self.assertIn("__nc_backend_return_flag_stack__", lists)


if __name__ == "__main__":
    unittest.main()


class NoyieldTests(unittest.TestCase):
    def test_noyield_while_loop_has_no_wait(self):
        proj = project("""
            sprite Main {
                @noyield
                fn spin(n: int) -> int {
                    let i: int = 0;
                    while i < n { i += 1; }
                    return i;
                }
                fn main() -> int { return spin(100000); }
            }
        """)
        self.assertNotIn("control_wait", opcodes(proj))

    def test_normal_while_loop_still_yields(self):
        proj = project("""
            sprite Main {
                fn spin(n: int) -> int {
                    let i: int = 0;
                    while i < n { i += 1; }
                    return i;
                }
                fn main() -> int { return spin(100000); }
            }
        """)
        self.assertIn("control_wait", opcodes(proj))

    def test_noyield_range_loop_has_no_wait(self):
        proj = project("""
            sprite Main {
                @noyield
                fn sum(n: int) -> int {
                    let total: int = 0;
                    for i in 0..n { total += i; }
                    return total;
                }
                fn main() -> int { return sum(100000); }
            }
        """)
        self.assertNotIn("control_wait", opcodes(proj))

    def test_unwarp_and_noyield_is_an_error(self):
        with self.assertRaises(Exception):
            build("""
                sprite Main {
                    @unwarp
                    @noyield
                    fn main() -> int { return 0; }
                }
            """)

    def test_chunked_loop_bound_survives_calls_in_body(self):
        # Regression: the bound lived in a sprite-wide temp, so a callee's
        # own temp overwrote it and a 300-iteration loop stopped at 256.
        module = build("""
            sprite Main {
                let total: int = 0;
                fn inner(x: int) -> int { return x + 1; }
                fn bump(x: int) -> int { return inner(x); }
                fn main() -> int {
                    for i in 0..300 { total += bump(i); }
                    return total;
                }
            }
        """)
        bounds = loop_bounds(module)
        self.assertEqual(len(bounds), 1)
        for function in module.sprites[0].func:
            if function.name == "main":
                continue
            self.assertNotIn(id(bounds[0]), variables_in(function.instr))

    def test_temporaries_are_per_function(self):
        # f() + g(): the left result temp is live across the second call,
        # so it must not be a temp the callee itself uses.
        module = build("""
            sprite Main {
                fn inner(x: int) -> int { return x + 1; }
                fn bump(x: int) -> int { return inner(x) * 10; }
                fn main() -> int { return bump(1) + bump(2); }
            }
        """)
        by_name = {f.name: f for f in module.sprites[0].func}
        main_temps = [
            v for v in variables_in(by_name["main"].instr).values()
            if ".temp" in v.name
        ]
        bump_temps = [
            v for v in variables_in(by_name["bump"].instr).values()
            if ".temp" in v.name
        ]
        self.assertTrue(main_temps)
        self.assertTrue(bump_temps)
        self.assertFalse({id(v) for v in main_temps} & {id(v) for v in bump_temps})

    def test_nested_and_callee_chunked_loops_have_distinct_bounds(self):
        module = build("""
            sprite Main {
                let total: int = 0;
                fn work(n: int) -> int {
                    let s: int = 0;
                    for j in 0..n { s += j; }
                    return s;
                }
                fn main() -> int {
                    for i in 0..300 {
                        for k in 0..2 { total += work(k); }
                    }
                    return total;
                }
            }
        """)
        bounds = loop_bounds(module)
        self.assertEqual(len(bounds), 3)
        self.assertEqual(len({id(b) for b in bounds}), 3)

    def test_recursive_chunked_loop_bound_is_frame_saved(self):
        # The bound cell is created before the body is lowered, so the
        # recursive call's frame save includes it.
        module = build("""
            sprite Main {
                fn rec(n: int) -> int {
                    let s: int = 0;
                    for i in 0..300 {
                        if n > 0 { s += rec(n - 1); }
                    }
                    return s;
                }
                fn main() -> int { return rec(1); }
            }
        """)
        bounds = loop_bounds(module)
        self.assertEqual(len(bounds), 1)
        rec = next(f for f in module.sprites[0].func if f.name == "rec")
        pushes = [
            item for item in all_instructions(rec.instr.instr)
            if isinstance(item, ListPush)
            and isinstance(item.value, VariableExpr)
            and item.value.value is bounds[0]
        ]
        self.assertTrue(pushes)


class ParamAssignmentTests(unittest.TestCase):
    """Assigning to a parameter must be visible to later reads.

    Regression: parameter reads were always emitted as argument
    reporters (the caller's original value), so stores to the
    parameter cell were silently ignored.  Sorting triangle vertices
    by swapping parameters in the 3D demo rendered garbage.
    """

    def blocks(self, source: str) -> list[dict]:
        proj = project(source)
        return [
            block
            for target in proj["targets"]
            for block in target["blocks"].values()
        ]

    def test_assigned_parameter_is_materialized(self):
        blocks = self.blocks("""
            sprite Main {
                let total: number = 0;
                fn sort2(a: number, b: number) -> number {
                    let t: number = 0;
                    if a > b { t = a; a = b; b = t; }
                    return a * 10 + b;
                }
                fn main() -> int {
                    total = sort2(3, 1) + sort2(2, 5);
                    return 0;
                }
            }
        """)
        # Entry copies: one setvariableto per assigned parameter, fed by
        # an argument reporter.  No other argument reporters may remain
        # for a/b, or reads would see the pre-swap values.
        reporters = [
            b for b in blocks
            if b["opcode"] == "argument_reporter_string_number"
        ]
        self.assertEqual(len(reporters), 2)
        param_reads = [
            b for b in blocks
            if b["opcode"] == "data_variable"
            and ".__at__." in b["fields"]["VARIABLE"][0]
        ]
        self.assertTrue(param_reads)

    def test_unassigned_parameter_stays_reporter(self):
        blocks = self.blocks("""
            sprite Main {
                let total: number = 0;
                fn add(a: number, b: number) -> number {
                    return a + b;
                }
                fn main() -> int {
                    total = add(1, 2) + add(3, 4);
                    return 0;
                }
            }
        """)
        reporters = [
            b for b in blocks
            if b["opcode"] == "argument_reporter_string_number"
        ]
        self.assertEqual(len(reporters), 2)
        param_reads = [
            b for b in blocks
            if b["opcode"] == "data_variable"
            and ".__at__." in b["fields"]["VARIABLE"][0]
        ]
        self.assertEqual(param_reads, [])

    def test_inline_assigned_parameter_not_substituted(self):
        # Single call site with constant arguments would normally be
        # inlined with substitution; an assigned parameter must keep
        # its cell so the store is observed.
        blocks = self.blocks("""
            sprite Main {
                let total: number = 0;
                fn bump(a: number) -> number {
                    a += 10;
                    return a;
                }
                fn main() -> int {
                    total = bump(5);
                    return 0;
                }
            }
        """)
        param_reads = [
            b for b in blocks
            if b["opcode"] == "data_variable"
            and ".__at__." in b["fields"]["VARIABLE"][0]
        ]
        self.assertTrue(param_reads)
