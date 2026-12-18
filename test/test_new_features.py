import json
import tempfile
import unittest
import zipfile
from pathlib import Path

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


class NewFeatureTests(unittest.TestCase):
    def test_true_false_not_and_boolean_variable_condition(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let ok: boolean = true;
                    if ok && !false { return 1; }
                    return 0;
                }
            }
        """)
        self.assertIn("operator_not", opcodes(proj))
        self.assertIn("operator_and", opcodes(proj))

    def test_compound_assignment_and_tostring(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let score: int = 40;
                    score += 2;
                    score *= 2;
                    let label: string = "score=";
                    label += ToString(score);
                    Say(label);
                    return score;
                }
            }
        """)
        self.assertIn("operator_join", opcodes(proj))
        self.assertIn("looks_say", opcodes(proj))

    def test_japanese_identifier_and_block_comment(self):
        build("""
            /* block comment */
            sprite Main {
                fn main() -> int {
                    let ねこ: int = 42;
                    return ねこ;
                }
            }
        """)

    def test_this_and_method_chain(self):
        build("""
            class Counter {
                let value: int;
                fn inc() -> Counter { value += 1; return this; }
            }
            sprite Main {
                fn main() -> int {
                    let counter: Counter = new Counter;
                    counter.inc().inc();
                    return counter.value;
                }
            }
        """)

    def test_this_outside_class_is_an_error(self):
        source = """
            sprite Main {
                fn main() -> int { return this; }
            }
        """
        context = Context({}, {}, {}, {}, {}, {}, {}, {}, {}, {})
        program = Parser(Lexer(source).tokenize(), source).parse()
        scope = Collector(program, source, context).collect()
        resolver = Resolver(program, source, context, scope)
        resolver.resolve()
        self.assertTrue(resolver.error)

    def test_list_insert_remove_contains_index_of(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let xs: list int = 0..3;
                    xs.insert(1, 50);
                    xs.remove(0);
                    if xs.contains(50) {
                        Say(ToString(xs.indexOf(2)));
                        return 0;
                    }
                    return -1;
                }
            }
        """)
        codes = opcodes(proj)
        self.assertIn("data_insertatlist", codes)
        self.assertIn("data_deleteoflist", codes)
        self.assertIn("data_listcontainsitem", codes)
        self.assertIn("data_itemnumoflist", codes)

    def test_unknown_list_method_is_a_clear_error(self):
        source = """
            sprite Main {
                fn main() -> int {
                    let xs: list int;
                    xs.shuffle();
                    return 0;
                }
            }
        """
        context = Context({}, {}, {}, {}, {}, {}, {}, {}, {}, {})
        program = Parser(Lexer(source).tokenize(), source).parse()
        scope = Collector(program, source, context).collect()
        resolver = Resolver(program, source, context, scope)
        resolver.resolve()
        self.assertTrue(resolver.error)

    def test_list_parameter_passed_onward(self):
        # This used to crash the compiler with a Python traceback.
        build("""
            sprite Main {
                fn inner(xs: list int) -> int {
                    xs.push(99);
                    return xs.length();
                }
                fn outer(xs: list int) -> int {
                    return inner(xs);
                }
                fn main() -> int {
                    let xs: list int = 0..3;
                    return outer(xs);
                }
            }
        """)

    def test_nested_list_operations(self):
        build("""
            sprite Main {
                fn main() -> int {
                    let xs: list int = 0..3;
                    let xss: list list int;
                    xss.push(xs);
                    xss[0][1] = 42;
                    let total: int = 0;
                    for inner in xss {
                        total += inner.length();
                    }
                    return xss[0][1] + total;
                }
            }
        """)

    def test_list_assignment_and_return_value(self):
        build("""
            sprite Main {
                fn make() -> list int {
                    let xs: list int = 10..13;
                    return xs;
                }
                fn main() -> int {
                    let ys: list int = make();
                    let zs: list int;
                    zs = ys;
                    return zs[0];
                }
            }
        """)

    def test_sprite_fields_with_initializers(self):
        proj = project("""
            sprite Enemy {
                let hp: int = 30;
                fn hit(damage: int) -> int {
                    hp -= damage;
                    return hp;
                }
            }
            sprite Main {
                let counter: int = 5;
                fn main() -> int {
                    counter += 1;
                    return counter + Enemy.hit(12);
                }
            }
        """)
        codes = opcodes(proj)
        # Enemy's field initializer runs through a broadcast-and-wait
        # before main starts.
        self.assertIn("event_broadcastandwait", codes)
        self.assertIn("event_whenbroadcastreceived", codes)

    def test_warp_is_default_and_unwarp_opts_out(self):
        proj = project("""
            sprite Main {
                @unwarp
                fn game() -> int { return 1; }
                fn compute() -> int { let total: int = 0; for i in 0..3 { total += i; } return total; }
                fn main() -> int { return compute() + game(); }
            }
        """)
        warps = {}
        for target in proj["targets"]:
            for block in target["blocks"].values():
                if block["opcode"] == "procedures_prototype":
                    warps[block["mutation"]["proccode"]] = block["mutation"]["warp"]
        self.assertEqual(warps["game"], "false")
        self.assertEqual(warps["compute"], "true")
        self.assertEqual(warps["main"], "true")

    def test_warp_loop_yields_periodically(self):
        proj = project("""
            sprite Main {
                fn main() -> int {
                    let sum: int = 0;
                    for i in 0..1000 { sum += i; }
                    return sum;
                }
            }
        """)
        self.assertIn("control_wait", opcodes(proj))

    def test_unwarp_loop_has_no_yield_counter(self):
        proj = project("""
            sprite Main {
                @unwarp
                fn main() -> int {
                    let sum: int = 0;
                    for i in 0..1000 { sum += i; }
                    return sum;
                }
            }
        """)
        self.assertNotIn("control_wait", opcodes(proj))

    def test_warp_and_unwarp_conflict_is_an_error(self):
        source = """
            sprite Main {
                @warp
                @unwarp
                fn main() -> int { return 0; }
            }
        """
        with self.assertRaises(Exception):
            Parser(Lexer(source).tokenize(), source).parse()


if __name__ == "__main__":
    unittest.main()
