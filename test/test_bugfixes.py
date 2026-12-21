"""Regression tests for the 2026-12-21 bug hunt (8 compiler bugs).

These check generated IR/project structure.  Execution semantics were
verified headlessly with the bug-hunt probes (scratch-vm is not a test
dependency, so it is not run from the unit suite).
"""

import unittest

from src.backend.ir.boolexpr import And, Truthy
from src.backend.ir.expr import Add, ImmExpr, VariableExpr
from src.backend.ir.flow import Branch, Call, Return, While
from src.backend.ir.list import ListGet
from src.backend.ir.stmt import ListPush, ListSet, Move
from src.backend.ir.value import Number, String
from src.backend.irgen import IRGenerator
from src.backend.tosb3.tosb3 import SB3Emitter
from src.frontend.ast.context import Context
from src.frontend.lexer.lexer import Lexer
from src.frontend.parser.parser import Parser
from src.frontend.semantic.collector import Collector
from src.frontend.semantic.resolver import Resolver


def build(source: str):
    context = Context({}, {}, {}, {}, {}, {}, {}, {}, {}, {})
    parser = Parser(Lexer(source).tokenize(), source)
    program = parser.parse()
    if parser.error:
        raise AssertionError(parser.error)
    scope = Collector(program, source, context).collect()
    resolver = Resolver(program, source, context, scope)
    resolver.resolve()
    if resolver.error:
        raise AssertionError(resolver.error)
    return IRGenerator(program, source, context).visit()


def walk(block):
    for instruction in block.instr:
        yield instruction
        if isinstance(instruction, Branch):
            yield from walk(instruction.true_label)
            if instruction.false_label is not None:
                yield from walk(instruction.false_label)
        elif isinstance(instruction, While):
            yield from walk(instruction.body)


def function(module, name, sprite=0):
    return next(f for f in module.sprites[sprite].func if f.name == name)


class WhileConditionTests(unittest.TestCase):
    def test_while_condition_call_reevaluates_each_iteration(self):
        module = build("""
            sprite Main {
                let c: int = 0;
                fn bump() -> int { c += 1; return c; }
                fn main() -> int {
                    let n: int = 0;
                    while bump() < 3 { n += 1; }
                    return n;
                }
            }
        """)
        main = function(module, "main")
        loop = next(i for i in walk(main.instr) if isinstance(i, While))
        # The bump call runs once before the loop and again at the end
        # of the body, so the condition reads a fresh value each time.
        calls_before = [
            i for i in main.instr.instr
            if isinstance(i, Call) and i.callee.name == "bump"
        ]
        calls_in_body = [
            i for i in walk(loop.body)
            if isinstance(i, Call) and i.callee.name == "bump"
        ]
        self.assertEqual(len(calls_before), 1)
        self.assertEqual(len(calls_in_body), 1)


class ReturnTests(unittest.TestCase):
    def test_statements_after_return_are_not_generated(self):
        module = build("""
            sprite Main {
                let c: int = 0;
                fn g() -> int { c = 99; return 0; }
                fn f() -> int { return 1; c = 99; g(); return 2; }
                fn main() -> int { return f(); }
            }
        """)
        f = function(module, "f")
        # Only the return-value store and the Return itself remain.
        self.assertEqual(len(f.instr.instr), 2)
        self.assertIsInstance(f.instr.instr[-1], Return)
        self.assertFalse(any(
            isinstance(i, Call) for i in walk(f.instr)
        ))


class FieldInitializerTests(unittest.TestCase):
    def test_class_field_initializers_run_at_new(self):
        module = build("""
            class K {
                let v: int = 42;
                let s: string = "hi";
                let w: int = v + 1;
            }
            sprite Main {
                fn main() -> int {
                    let a: K = new K;
                    return a.w;
                }
            }
        """)
        main = function(module, "main")
        sets = [i for i in walk(main.instr) if isinstance(i, ListSet)]
        values = [i.value for i in sets]
        self.assertTrue(any(
            isinstance(v, ImmExpr) and v.value == Number(42) for v in values
        ))
        self.assertTrue(any(
            isinstance(v, ImmExpr) and v.value == String("hi") for v in values
        ))
        # w = v + 1 reads the just-initialized field slot.
        self.assertTrue(any(
            isinstance(v, Add) and isinstance(v.left, ListGet) for v in values
        ))

    def test_sprite_field_initializer_may_call_user_function(self):
        module = build("""
            sprite Main {
                let a: int = seven();
                fn seven() -> int { return 7; }
                fn main() -> int { return a; }
            }
        """)
        emitter = SB3Emitter(module)
        seven = function(module, "seven")
        self.assertIn(seven, emitter.live_functions)
        project = emitter.project()
        main_target = next(
            t for t in project["targets"] if t["name"] == "Main"
        )
        self.assertTrue(main_target["blocks"])


class CrossSpriteListTests(unittest.TestCase):
    def test_list_argument_travels_through_global_transfer_list(self):
        module = build("""
            sprite Other {
                fn add9(xs: list int) -> int { xs.push(9); return xs[0]; }
            }
            sprite Main {
                fn main() -> int {
                    let a: list int;
                    a.push(1);
                    return Other.add9(a) + a.length();
                }
            }
        """)
        self.assertTrue(module.global_lists)
        self.assertTrue(all(l.is_global for l in module.global_lists))
        other = next(s for s in module.sprites if s.name == "Other")
        add9 = next(f for f in other.func if f.name == "add9")
        self.assertTrue(add9.cross_pre.instr)
        self.assertTrue(add9.cross_post.instr)
        project = SB3Emitter(module).project()
        stage = project["targets"][0]
        self.assertTrue(any(
            name.startswith("__nc_cross_list_arg_")
            for name, _ in stage["lists"].values()
        ))


class RecursiveListTests(unittest.TestCase):
    def test_recursive_frame_saves_local_list_contents(self):
        module = build("""
            sprite Main {
                fn f(n: int) -> int {
                    let a: list int;
                    a.push(n);
                    if n <= 0 { return 0; }
                    let r: int = f(n - 1);
                    return a[0] + r;
                }
                fn main() -> int { return f(3); }
            }
        """)
        f = function(module, "f")
        # Save pushes the list length onto the Frame stack; restore
        # pops contents back.  Both loops are present in the body.
        frame_pushes = [
            i for i in walk(f.instr)
            if isinstance(i, ListPush)
            and i.list_id.list_name.endswith("__Frame__")
        ]
        self.assertTrue(frame_pushes)
        loops = [i for i in walk(f.instr) if isinstance(i, While)]
        self.assertGreaterEqual(len(loops), 2)


class CompoundAssignExprTests(unittest.TestCase):
    def test_compound_assign_value_is_materialized_before_store(self):
        module = build("""
            sprite Main {
                let outl: list number;
                fn main() -> int {
                    let x: int = 1;
                    outl.push(x += 5);
                    return x;
                }
            }
        """)
        main = function(module, "main")
        pushes = [
            i for i in walk(main.instr)
            if isinstance(i, ListPush)
            and i.list_id.list_name.startswith("outl")
        ]
        self.assertEqual(len(pushes), 1)
        # The pushed value is a temp cell, not the ``x + 5`` tree that
        # would re-read the updated x.
        self.assertIsInstance(pushes[0].value, VariableExpr)


class ShortCircuitTests(unittest.TestCase):
    def test_false_and_call_never_calls(self):
        module = build("""
            sprite Main {
                let c: int = 0;
                fn f() -> boolean { c += 1; return true; }
                fn main() -> int {
                    if false && f() { return 1; }
                    return c;
                }
            }
        """)
        main = function(module, "main")
        self.assertFalse(any(
            isinstance(i, Call) and i.callee.name == "f"
            for i in walk(main.instr)
        ))

    def test_call_on_right_is_guarded_by_left(self):
        module = build("""
            sprite Main {
                let c: int = 0;
                fn f() -> boolean { c += 1; return true; }
                fn main() -> int {
                    let x: int = 1;
                    if x > 0 && f() { return 1; }
                    return c;
                }
            }
        """)
        main = function(module, "main")
        branches = [i for i in walk(main.instr) if isinstance(i, Branch)]
        guarded = [
            b for b in branches
            if any(
                isinstance(i, Call) and i.callee.name == "f"
                for i in walk(b.true_label)
            )
        ]
        self.assertEqual(len(guarded), 1)

    def test_pure_right_keeps_plain_and(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let a: int = 1;
                    if a < 2 && a < 4 { return 0; }
                    return 1;
                }
            }
        """)
        main = function(module, "main")
        branch = next(i for i in walk(main.instr) if isinstance(i, Branch))
        self.assertIsInstance(branch.cond, And)


if __name__ == "__main__":
    unittest.main()
