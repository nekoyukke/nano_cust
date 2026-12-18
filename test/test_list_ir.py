import unittest

from src.backend.ir.list import ListGet, ListLength
from src.backend.ir.flow import Branch, Return, While
from src.backend.ir.stmt import ListPush, ListReset, ListSet, Move
from src.backend.irgen import IRGenerator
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


class ListIRTests(unittest.TestCase):
    def test_list_uses_direct_scratch_list_operations(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let numbers: list int;
                    numbers[0] = 20;
                    return numbers[0];
                }
            }
        """)

        sprite = module.sprites[0]
        names = [item.list_name for item in sprite.lists]
        self.assertTrue(any("numbers" in name for name in names))

        instructions = sprite.func[0].instr.instr
        self.assertTrue(any(isinstance(item, ListReset) for item in instructions))
        self.assertTrue(any(isinstance(item, ListSet) for item in instructions))

        # main's return value is unobservable, so its store is dropped.
        self.assertIsInstance(instructions[-1], Return)

    def test_for_in_captures_the_list_length_before_looping(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let numbers: list int;
                    for value in numbers { }
                    return 0;
                }
            }
        """)
        self.assertTrue(any(
            isinstance(instruction, While)
            for instruction in module.sprites[0].func[0].instr.instr
        ))

    def test_list_argument_is_available_to_for_in_and_copied_back(self):
        module = build("""
            sprite Main {
                fn append_one(values: list int) -> int {
                    values.push(1);
                    for value in values { }
                    return 0;
                }
                fn main() -> int {
                    let values: list int;
                    append_one(values);
                    return values[0];
                }
            }
        """)

        sprite = module.sprites[0]
        main_instructions = sprite.func[-1].instr.instr
        self.assertTrue(any(isinstance(instruction, ListReset) for instruction in main_instructions))
        # Copy-in/copy-out loops are chunked: the push lives in the inner
        # while of the 256-iteration chunk structure.
        def contains_push(instructions):
            for instruction in instructions:
                if isinstance(instruction, ListPush):
                    return True
                if isinstance(instruction, While) and contains_push(instruction.body.instr):
                    return True
                if isinstance(instruction, Branch) and (
                    contains_push(instruction.true_label.instr)
                    or (instruction.false_label and contains_push(instruction.false_label.instr))
                ):
                    return True
            return False
        self.assertTrue(contains_push(main_instructions))
        self.assertTrue(any(isinstance(instruction, While) for instruction in sprite.func[0].instr.instr))

    def test_list_length_returns_a_number_expression(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let values: list int;
                    values.push(10);
                    return values.length();
                }
            }
        """)

        # The length expression is the (dropped) return value of main;
        # check it through a captured helper result instead.
        module = build("""
            sprite Main {
                fn size() -> int {
                    let values: list int;
                    values.push(10);
                    return values.length();
                }
                fn main() -> int { Say(ToString(size())); return 0; }
            }
        """)
        value_move = module.sprites[0].func[0].instr.instr[-2]
        self.assertIsInstance(value_move, Move)
        self.assertIsInstance(value_move.value, ListLength)

    def test_numeric_range_initializes_a_number_list(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let values: list int = 0..10;
                    return values[9];
                }
            }
        """)
        instructions = module.sprites[0].func[0].instr.instr
        loop = next(instruction for instruction in instructions if isinstance(instruction, While))
        inner = next(
            instruction for instruction in loop.body.instr
            if isinstance(instruction, While)
        )
        self.assertTrue(any(isinstance(instruction, ListPush) for instruction in inner.body.instr))

    def test_list_clear_resets_the_list(self):
        module = build("""
            sprite Main {
                fn main() -> int {
                    let values: list int = 0..3;
                    values.clear();
                    return values.length();
                }
            }
        """)
        resets = [
            instruction for instruction in module.sprites[0].func[0].instr.instr
            if isinstance(instruction, ListReset)
        ]
        self.assertGreaterEqual(len(resets), 2)



if __name__ == "__main__":
    unittest.main()
