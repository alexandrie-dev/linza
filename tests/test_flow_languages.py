"""Два независимых эталона для конечных журналов flow."""
from itertools import product
import unittest
from unittest.mock import ANY, Mock, call

from examples.chat.message import send
from linza import LinzaError, parse, parse_file
from linza.flow import _compile, check_trace, distinguish
from linza.semantic import check
from tests.test_flow import CHAT


NESTED = '''linza 1
module batch "Пакеты"
flow handle "Прервать все пакеты при отказе"
  each "Пакет"
    each "Запись"
      if "Отказ"
        step stop "Отметить отказ"
        return "Прервано"
      else
        step put "Добавить запись"
  step commit "Подтвердить"
  return "Готово"
'''


def languages(nodes, limit):
    """Слова продолжения и пары (слово, метка) возврата до заданной длины."""
    unit = {()}
    def concat(left, right):
        return {x + y for x in left for y in right if len(x) + len(y) <= limit}

    def prefix(left, exits):
        return {(x + y, label) for x in left for y, label in exits if len(x) + len(y) <= limit}

    normal, returned = unit, set()
    for node in nodes:
        if node.kind in ("requires", "ensures", "uses"):
            continue
        if node.kind == "step" and not node.children:
            n, r = ({(node.name,)} if limit else set()), set()
        elif node.kind == "return":
            n, r = set(), {((), node.text)}
        else:
            n, r = languages(node.children, limit)
            if node.kind == "if":
                other, exits = languages(node.otherwise, limit)
                n, r = n | other, r | exits
            elif node.kind == "each":
                star = unit
                while (larger := star | concat(star, n)) != star:
                    star = larger
                n, r = star, prefix(star, r)
            else:
                assert node.kind == "step"
        returned |= prefix(normal, r)
        normal = concat(normal, n)
    return normal, returned


class LanguageTests(unittest.TestCase):
    def test_denotation(self):
        for doc, alphabet in (
            (parse_file(CHAT), "reject request show warn save receive"),
            (parse(NESTED), "put stop commit"),
        ):
            flow = next(node for node in doc.nodes if node.kind == "flow")
            normal, pairs = languages(flow.children, 4)
            returned = {word for word, _ in pairs}
            self.assertFalse(normal)
            for length in range(5):
                for word in product(alphabet.split(), repeat=length):
                    try:
                        check_trace(doc, flow.name, word)
                    except LinzaError as error:
                        self.assertNotIn(word, returned, str(error))
                    else:
                        self.assertIn(word, returned)

    def test_chat_product(self):
        # Эталон написан по spec.md. Отсутствие ребра ведёт в тупик.
        edges = {
            ("start", "reject"): "end", ("start", "request"): "open",
            ("open", "show"): "open", ("open", "warn"): "end",
            ("open", "save"): "end",
        }
        doc = parse_file(CHAT)
        check(doc)
        start, action, advance = _compile(next(n for n in doc.nodes if n.kind == "flow"))
        alphabet = {a for _, a in edges} | {a for a, _ in action.values()}
        pending = [(start, "start", ())]
        seen = set()
        for states, ref, word in pending:
            if (states, ref) in seen:
                continue
            seen.add((states, ref))
            self.assertEqual(0 in states, ref == "end", word)
            for event in alphabet:
                pending.append((advance(states, event), edges.get((ref, event)), word + (event,)))

    def test_early_return_and_empty_iteration(self):
        doc = parse(NESTED)
        for word in (["commit"], ["put", "stop"], ["put"] * 8 + ["commit"]):
            check_trace(doc, "handle", word)
        with self.assertRaisesRegex(LinzaError, "событие 2.*конец журнала"):
            check_trace(doc, "handle", ["stop", "commit"])

    def test_attempt_is_not_completion(self):
        doc = parse_file(CHAT)
        for failed in (False, True):
            chat = Mock()
            chat.request.return_value = []
            if failed:
                chat.save.side_effect = ConnectionError
                with self.assertRaises(ConnectionError):
                    send("x", chat)
            else:
                self.assertEqual(send("x", chat), "Готово")
            self.assertEqual(chat.mock_calls, [call.request("x"), call.save("x", "")])
            check_trace(doc, "send", [c[0] for c in chat.mock_calls])

    def test_return_mutation(self):
        # Удаление раннего выхода превращает отказ в обычное продолжение.
        mutant = parse(NESTED.replace('        return "Прервано"\n', ''))
        check(mutant)
        with self.assertRaisesRegex(LinzaError, "событие 2"):
            check_trace(mutant, "handle", ["stop"])
        check_trace(mutant, "handle", ["stop", "commit"])

    def test_literal_names(self):
        class Alias(str):
            def __eq__(self, other):
                raise AssertionError("вызван чужой __eq__")

        doc = parse_file(CHAT)
        for event in (ANY, Alias("missing"), b"reject"):
            with self.subTest(event=event), self.assertRaisesRegex(LinzaError, "событие 1"):
                check_trace(doc, "send", [event])
        with self.assertRaisesRegex(LinzaError, "не найден flow"):
            check_trace(doc, ANY, ["reject"])
        check_trace(doc, Alias("send"), [Alias("reject")])

    def test_chat_label(self):
        source = CHAT.read_text(encoding="utf-8")
        original = parse(source)
        mutant = parse(source.replace('return "Обрыв"', 'return "Готово"'))
        self.assertIsNone(distinguish(original, mutant, "send", compare_returns=False))
        witness = distinguish(original, mutant, "send")
        self.assertEqual(witness, ("request", "warn"))

        chat = Mock()
        chat.request.side_effect = ConnectionError
        self.assertEqual(send("x", chat), "Обрыв")
        self.assertEqual(tuple(c[0] for c in chat.mock_calls), witness)
        for model in (original, mutant):
            check_trace(model, "send", witness)

    def test_silent_cycle(self):
        # Удаление внешнего each исключает бесконечную цепочку пустых пакетов.
        lines = NESTED.splitlines()
        flat = parse("\n".join(lines[:3] + [s[2:] for s in lines[4:-2]] + lines[-2:]))
        self.assertIsNone(distinguish(parse(NESTED), flat, "handle"))
        mutant = parse(NESTED.replace('        return "Прервано"\n', ''))
        self.assertEqual(distinguish(parse(NESTED), mutant, "handle"), ("stop",))

    def test_finite_pairs(self):
        # Для бесцикловых моделей выписываем все пары (журнал, исход) вручную.
        header = 'linza 1\nmodule m "M"\nflow f "F"\n'
        cases = [
            ('  return "X"', {((), "X")}),
            ('  if "?"\n    return "X"\n  else\n    return "Y"',
             {((), "X"), ((), "Y")}),
            ('  if "?"\n    return "Y"\n  else\n    return "X"',
             {((), "X"), ((), "Y")}),
            ('  step a "A"\n  return "X"', {(("a",), "X")}),
            ('  step b "B"\n  return "X"', {(("b",), "X")}),
            ('  step a "A"\n  step b "B"\n  return "X"', {(("a", "b"), "X")}),
            ('  step a "A"\n  step b "B"\n  return "Y"', {(("a", "b"), "Y")}),
            ('  if "?"\n    return "X"\n  else\n    step a "A"\n  return "Y"',
             {((), "X"), (("a",), "Y")}),
        ]
        for labelled in (False, True):
            models = [(parse(header + body), {(w, r if labelled else None) for w, r in pairs})
                      for body, pairs in cases]
            for (left, x), (right, y) in product(models, repeat=2):
                expected = min((w for w, _ in x ^ y), key=lambda w: (len(w), w), default=None)
                self.assertEqual(distinguish(left, right, "f", compare_returns=labelled),
                                 expected, (labelled, x, y))

    def test_loops_against_tree(self):
        # Две видимые буквы. С каждой стороны после буквы достижимо
        # одно фиксированное замыкание либо тупик. Достаточно длины 6.
        header = 'linza 1\nmodule m "M"\nflow f "F"\n'
        models = []
        for loop_a, loop_b, outer, early, label in product((False, True), repeat=5):
            def step(name, loop):
                line = f'step {name} "Шаг"'
                return ['each "Часть"', '  ' + line] if loop else [line]

            body = step("a", loop_a)
            if early:
                body += ['if "Стоп"', '  return "X"', 'else']
            body += [("  " if early else "") + s for s in step("b", loop_b)]
            if outer:
                body = ['each "Пакет"'] + ["  " + s for s in body]
            body += ['return "Y"' if label else 'return "X"']
            doc = parse(header + "\n".join("  " + s for s in body))
            normal, pairs = languages(doc.nodes[0].children, 6)
            self.assertFalse(normal)
            models.append((doc, pairs))
        for (left, x), (right, y) in product(models, repeat=2):
            for labelled in (False, True):
                mismatch = ({w for w, _ in x ^ y} if labelled else
                            {w for w, _ in x} ^ {w for w, _ in y})
                expected = min(mismatch, key=lambda w: (len(w), w), default=None)
                self.assertEqual(distinguish(left, right, "f", compare_returns=labelled),
                                 expected, (labelled, x, y))
