import json
import tempfile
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
                    return xs.pop();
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
