import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from src.backend.ir.flow import Branch, Call, While
from src.backend.ir.stmt import ListPush, Move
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


def proccodes(proj: dict) -> list[str]:
    return [
        block["mutation"]["proccode"]
        for target in proj["targets"]
        for block in target["blocks"].values()
        if block["opcode"] == "procedures_prototype"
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


class HiddenArgumentTests(unittest.TestCase):
    def test_method_needing_only_address_gets_one_hidden_param(self):
        module = build("""
            class Box {
                let value: int;
                fn get() -> int { return value; }
            }
            sprite Main {
                fn main() -> int { let b: Box = new Box; Say(ToString(b.get())); return 0; }
            }
        """)
        get = module.sprites[0].func[0]
        self.assertFalse(get.hidden_this)
        self.assertTrue(get.hidden_addr)
        self.assertEqual(len(get.params), 1)
        self.assertEqual(get.params[0].name, "__nc_runtime__.__nc_addr__")

    def test_method_needing_only_this_gets_one_hidden_param(self):
        module = build("""
            class Token {
                fn selfRef() -> Token { return this; }
            }
            sprite Main {
                fn main() -> int { let t: Token = new Token; let u: Token = t.selfRef(); return 0; }
            }
        """)
        self_ref = module.sprites[0].func[0]
        self.assertTrue(self_ref.hidden_this)
        self.assertFalse(self_ref.hidden_addr)
        self.assertEqual(len(self_ref.params), 1)

    def test_method_needing_neither_gets_no_hidden_param(self):
        module = build("""
            class Token {
                fn ping() -> int { return 42; }
            }
            sprite Main {
                fn main() -> int { let t: Token = new Token; Say(ToString(t.ping())); return 0; }
            }
        """)
        ping = module.sprites[0].func[0]
        self.assertFalse(ping.hidden_this)
        self.assertFalse(ping.hidden_addr)
        self.assertEqual(len(ping.params), 0)

    def test_implicit_call_forwards_hidden_needs(self):
        module = build("""
            class Box {
                let value: int;
                fn get() -> int { return value; }
                fn doubleVia() -> int { return get() * 2; }
                fn selfVia() -> Box { return this; }
                fn chain() -> Box { return selfVia(); }
            }
            sprite Main {
                fn main() -> int {
                    let b: Box = new Box;
                    Say(ToString(b.doubleVia()));
                    let c: Box = b.chain();
                    return 0;
                }
            }
        """)
        funcs = {f.name: f for f in module.sprites[0].func}
        # doubleVia forwards the address to get; chain forwards this.
        self.assertTrue(funcs["Box.doubleVia"].hidden_addr)
        self.assertFalse(funcs["Box.doubleVia"].hidden_this)
        self.assertTrue(funcs["Box.chain"].hidden_this)
        self.assertFalse(funcs["Box.chain"].hidden_addr)

    def test_no_current_object_cells_anywhere(self):
        proj = project("""
            class Box {
                let value: int;
                fn inc() -> Box { value += 1; return this; }
                fn get() -> int { return value; }
            }
            sprite Main {
                fn main() -> int {
                    let b: Box = new Box;
                    b.inc().inc();
                    Say(ToString(b.get()));
                    return 0;
                }
            }
        """)
        names = [
            name
            for target in proj["targets"]
            for name, _ in target["variables"].values()
        ]
        self.assertFalse(any(
            name.endswith(("__CurrentObject__", "__CurrentAddress__", "__trash"))
            for name in names
        ))
        self.assertFalse(any("saved_object" in name for name in names))

    def test_recursive_method_uses_hidden_args_not_saved_cells(self):
        module = build("""
            class Node {
                let value: int;
                let next: Node;
                fn sumFrom(depth: int) -> int {
                    if depth == 0 { return value; }
                    return value + next.sumFrom(depth - 1);
                }
            }
            sprite Main {
                fn main() -> int {
                    let a: Node = new Node;
                    Say(ToString(a.sumFrom(0)));
                    return 0;
                }
            }
        """)
        sum_from = module.sprites[0].func[0]
        self.assertTrue(sum_from.hidden_addr)
        instructions = list(all_instructions(sum_from.instr.instr))
        self.assertFalse(any(
            isinstance(item, Move)
            and "saved_" in item.result.name
            for item in instructions
        ))
        calls = [item for item in instructions if isinstance(item, Call)]
        self.assertTrue(calls)
        # depth + hidden address
        self.assertEqual(len(calls[0].params), 2)

    def test_same_named_methods_get_qualified_proccodes(self):
        proj = project("""
            class Box { let value: int; fn set(n: int) -> int { value = n; return value; } }
            class Bag { let size: int; fn set(n: int) -> int { size = n; return size; } }
            sprite Main {
                fn main() -> int {
                    let b1: Box = new Box;
                    let b2: Box = new Box;
                    let g1: Bag = new Bag;
                    let g2: Bag = new Bag;
                    b1.set(1); b2.set(2); g1.set(3); g2.set(4);
                    Say(ToString(b1.value + g1.size));
                    return 0;
                }
            }
        """)
        codes = proccodes(proj)
        self.assertTrue(any(code.startswith("Box.set") for code in codes))
        self.assertTrue(any(code.startswith("Bag.set") for code in codes))
        self.assertEqual(len(codes), len(set(codes)))


class ObjectTableTests(unittest.TestCase):
    def test_multi_class_keeps_only_address_table(self):
        proj = project("""
            class Box { let value: int; }
            class Bag { let size: int; }
            sprite Main {
                fn main() -> int {
                    let b: Box = new Box;
                    let g: Bag = new Bag;
                    b.value = 1;
                    g.size = 2;
                    Say(ToString(b.value + g.size));
                    return 0;
                }
            }
        """)
        names = [
            name
            for target in proj["targets"]
            for name, _ in target["lists"].values()
        ]
        self.assertTrue(any(name.endswith("__Object_Address__") for name in names))
        self.assertFalse(any(
            name.endswith(("__Object_Class__", "__instances__"))
            for name in names
        ))

    def test_write_only_field_push_is_pruned(self):
        module = build("""
            class Logger {
                let seen: int;
                let secret: int;
                fn log(n: int) -> int { seen = n; secret = n * 2; return seen; }
            }
            sprite Main {
                fn main() -> int {
                    let l: Logger = new Logger;
                    Say(ToString(l.log(8)));
                    return 0;
                }
            }
        """)
        pushes = [
            item
            for function in module.sprites[0].func
            for item in all_instructions(function.instr.instr)
            if isinstance(item, ListPush) and "__member__" in item.list_id.list_name
        ]
        pushed = {item.list_id.list_name for item in pushes}
        self.assertTrue(any("seen" in name for name in pushed))
        self.assertFalse(any("secret" in name for name in pushed))


class InlineDecisionTests(unittest.TestCase):
    def test_single_use_small_function_is_auto_inlined(self):
        proj = project("""
            sprite Main {
                fn inc(n: int) -> int { return n + 1; }
                fn main() -> int { Say(ToString(inc(41))); return 0; }
            }
        """)
        # No definition for inc, and main is the only procedure left.
        self.assertEqual(proccodes(proj), ["main"])
        self.assertEqual(opcodes(proj).count("procedures_call"), 1)

    def test_multi_use_function_is_not_auto_inlined(self):
        proj = project("""
            sprite Main {
                fn inc(n: int) -> int { return n + 1; }
                fn main() -> int { Say(ToString(inc(1) + inc(2))); return 0; }
            }
        """)
        self.assertIn("inc %s", proccodes(proj))

    def test_unwarp_function_is_not_auto_inlined(self):
        proj = project("""
            sprite Main {
                @unwarp
                fn frame() -> int { return 7; }
                fn main() -> int { Say(ToString(frame())); return 0; }
            }
        """)
        self.assertIn("frame", proccodes(proj))

    def test_inline_method_expands_with_hidden_address(self):
        proj = project("""
            class Box {
                let value: int;
                @inline
                fn twice() -> int { return value * 2; }
            }
            sprite Main {
                fn main() -> int {
                    let b: Box = new Box;
                    b.value = 21;
                    Say(ToString(b.twice()));
                    return 0;
                }
            }
        """)
        self.assertFalse(any(
            code.startswith("Box.twice") for code in proccodes(proj)
        ))
        self.assertIn("operator_multiply", opcodes(proj))

    def test_unwarp_main_runs_in_flag_script(self):
        proj = project("""
            sprite Main {
                @unwarp
                fn main() -> int {
                    let i: int = 0;
                    while i < 3 { i += 1; }
                    Say(ToString(i));
                    return 0;
                }
            }
        """)
        self.assertEqual(proccodes(proj), [])
        self.assertEqual(opcodes(proj).count("procedures_call"), 0)
        self.assertIn("event_whenflagclicked", opcodes(proj))

    def test_warp_main_stays_a_procedure(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let i: int = 0;
                    while i < 3 { i += 1; }
                    Say(ToString(i));
                    return 0;
                }
            }
        """)
        self.assertEqual(proccodes(proj), ["main"])


class DeadStoreTests(unittest.TestCase):
    def test_uncaptured_return_store_is_dropped(self):
        module = build("""
            sprite Main {
                fn f() -> int { return 42; }
                fn main() -> int { f(); return 0; }
            }
        """)
        f = module.sprites[0].func[0]
        self.assertFalse(any(
            isinstance(item, Move)
            and item.result.name.endswith("__ReturnValue__")
            for item in all_instructions(f.instr.instr)
        ))

    def test_captured_return_store_is_kept(self):
        module = build("""
            sprite Main {
                fn f() -> int { return 42; }
                fn main() -> int { Say(ToString(f())); return 0; }
            }
        """)
        f = module.sprites[0].func[0]
        self.assertTrue(any(
            isinstance(item, Move)
            and item.result.name.endswith("__ReturnValue__")
            for item in all_instructions(f.instr.instr)
        ))

    def test_dead_pure_store_dropped_but_random_kept(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let unused: int = Sin(30) + 1;
                    let rolled: int = Random(1, 10);
                    Say("done");
                    return 0;
                }
            }
        """)
        codes = opcodes(proj)
        self.assertNotIn("operator_mathop", codes)
        self.assertIn("operator_random", codes)


class SerializationTests(unittest.TestCase):
    def test_no_primitive_variable_or_list_inputs(self):
        # Generated projects must use ordinary blocks only, as the
        # Scratch GUI itself serializes them: no [12, name, id] variable
        # primitives or [13, name, id] list primitives in inputs.
        proj = project("""
            class Box {
                let value: int;
                fn inc() -> Box { value += 1; return this; }
            }
            sprite Main {
                fn main() -> int {
                    let b: Box = new Box;
                    let xs: list int = 0..3;
                    b.inc();
                    Say(ToString(b.value + xs[1]));
                    return 0;
                }
            }
        """)
        for target in proj["targets"]:
            for block in target["blocks"].values():
                for input_value in block.get("inputs", {}).values():
                    for part in input_value[1:]:
                        if isinstance(part, list) and part:
                            self.assertNotIn(part[0], (12, 13))


if __name__ == "__main__":
    unittest.main()
