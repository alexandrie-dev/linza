from pathlib import Path
import unittest
from unittest.mock import Mock, call

from examples.chat.message import send
from linza import parse, parse_file, LinzaError
from linza.codegen import generate
from linza.flow import check_trace
from linza.semantic import check
from linza.zoom import zoom


CHAT = Path(__file__).resolve().parents[1] / "examples/chat/linza/message.linza"


class FlowTests(unittest.TestCase):
    def test_handler(self):
        def interrupted():
            yield "Да"
            raise ConnectionError

        q = "Привет"
        for text, chunks, result, expected in (
            ("  ", [], "Пустое сообщение", [call.reject()]),
            ("\u2003", [], "Пустое сообщение", [call.reject()]),
            ("\u200b", [], "Готово", [call.request("\u200b"), call.save("\u200b", "")]),
            ("\tА\n", [], "Готово", [call.request("\tА\n"), call.save("\tА\n", "")]),
            (q, ["Да", "!"], "Готово", [call.request(q), call.show("Да"),
                                        call.show("!"), call.save(q, "Да!")]),
            (q, interrupted(), "Обрыв", [call.request(q), call.show("Да"), call.warn()]),
            (q, [], "Готово", [call.request(q), call.save(q, "")]),
        ):
            with self.subTest(text=text, result=result):
                chat = Mock()
                chat.request.return_value = chunks
                self.assertEqual(send(text, chat), result)
                self.assertEqual(chat.mock_calls, expected)
                check_trace(parse_file(CHAT), "send", [c[0] for c in chat.mock_calls])

    def test_wrong_traces(self):
        for events in [[], ["show"], ["request", "show"], ["reject", "request"],
                       ["request", "save", "show"], ["request", "warn", "save"]]:
            with self.subTest(events=events), self.assertRaisesRegex(LinzaError, "событие"):
                check_trace(parse_file(CHAT), "send", events)

    def test_contract_boundary(self):
        doc = parse_file(CHAT)
        with self.assertRaises(LinzaError):
            generate(doc)
        self.assertIn("message.py:", zoom(doc, 1, "send"))
        self.assertNotIn("step show", zoom(doc, 1))
        self.assertIn("step show", zoom(doc, 6))

    def test_other_language_and_empty_iteration(self):
        doc = parse('''linza 1
module domain "Настройки"
source "app.ts"
flow update "Записать настройки"
  each "Правка"
    if "Сохранить"
      step store "Записать"
    else
      return "Отменено"
  return "Конец"
''')
        self.assertEqual(doc.source.name, "app.ts")
        for events in ([], ["store"] * 3):
            check_trace(doc, "update", events)

    def test_reject_ambiguous_models(self):
        original = CHAT.read_text(encoding="utf-8")
        for text in (original.replace("step save", "step show"),
                     original.replace("Chat.submit", "Chat.unknown"),
                     original.replace('return "Обрыв"', 'step log "Журнал"'),
                     original + '      step extra "После возврата"\n',
                     original.replace("entity Message", 'source "../other.py"\nentity Message'),
                     original + 'fn other() -> int "Другая"\n  return 0\n'):
            with self.subTest(text=text), self.assertRaises(LinzaError):
                check(parse(text, CHAT))

    def test_selective_zoom(self):
        doc = parse_file(CHAT)
        detail = zoom(doc, 6, "send.receive")
        self.assertIn("step show", detail)
        self.assertNotIn("step save", detail)
        self.assertIn("Связь прервалась", detail)
        self.assertIn("step save", zoom(doc, 6, "send"))
        with self.assertRaises(LinzaError):
            zoom(doc, 6, "send.typo")

    def test_skill_reference_can_be_copied(self):
        import shutil
        from tempfile import TemporaryDirectory
        root = CHAT.parents[3]
        with TemporaryDirectory() as working:
            base = Path(working)
            for relative in (".claude/skills", ".agents/skills"):
                dest = shutil.copytree(root / "skills/linza", base / relative / "linza")
                reference = (dest / "references/language.md").read_text(encoding="utf-8")
                model = reference.split("```linza\n")[-1].split("```")[0]
                doc = parse(model, base / "linza/streaming.linza")
                self.assertEqual(doc.source, base / "chat.py")
                check_trace(doc, "send", ["request", "show", "warn"])
                with self.assertRaises(LinzaError):
                    check_trace(doc, "send", ["request", "warn", "save"])

    def test_streaming_is_not_buffering(self):
        def buffered(text, chat):
            parts = list(chat.request(text))
            for part in parts:
                chat.show(part)
            chat.save(text, "".join(parts))
            return "Готово"

        def run(handler, parts, broken=False):
            screen = []
            history = [("до", "опыта")]
            snapshots = []

            def stream(text):
                for part in parts:
                    yield part
                    # Перед следующим элементом, концом или исключением.
                    snapshots.append(tuple(screen))
                if broken:
                    raise ConnectionError

            chat = Mock()
            chat.request.side_effect = stream
            chat.show.side_effect = screen.append
            chat.save.side_effect = lambda text, answer: history.append((text, answer))
            result = handler(" x ", chat)
            check_trace(parse_file(CHAT), "send", [c[0] for c in chat.mock_calls])
            return (result, chat.mock_calls, screen, history), snapshots

        for parts in ([], ["а"], ["а", "", "б"]):
            actual, snapshots = run(send, parts)
            mutant, delayed = run(buffered, parts)
            self.assertEqual(actual, mutant)
            self.assertEqual(actual[2], parts)
            self.assertEqual(actual[3], [("до", "опыта"), (" x ", "".join(parts))])
            self.assertEqual(snapshots, [tuple(parts[:i]) for i in range(1, len(parts) + 1)])
            self.assertEqual(delayed, [()] * len(parts))
            self.assertEqual(snapshots == delayed, not parts)

            failed, interrupted = run(send, parts, broken=True)
            self.assertEqual(failed[0], "Обрыв")
            self.assertEqual(failed[2:], (parts, [("до", "опыта")]))
            self.assertEqual(interrupted, snapshots)
