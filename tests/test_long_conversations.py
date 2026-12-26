"""Les longues conversations : front.py ne les relit jamais en entier quand elles s'allongent, ni ne les charge d'un bloc."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import front as F  # noqa: E402


def row(n, pad=0):
    return json.dumps({"type": "user", "timestamp": "2026-12-26T09:00:00Z", "message": {"content": "message %d" % n},
                       "pad": "x" * pad}) + "\n"


class Reading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "c.jsonl")
        F._THREADS.clear()
        self.addCleanup(F._THREADS.clear)
        self.lines, real = [], F.ThreadReader.line

        def line(reader, o):
            self.lines.append(o)
            return real(reader, o)
        F.ThreadReader.line = line
        self.addCleanup(setattr, F.ThreadReader, "line", real)

    def write(self, text, mode="a"):
        with open(self.path, mode, encoding="utf-8") as f:
            f.write(text)

    def said(self):
        return [it["text"] for it in F.thread_reader(self.path)[0].view]

    def test_pages_in_line_while_it_grows(self):
        # Mesuré avant d'attendre son tour, le fichier semblait avoir rétréci : chaque page le relisait en entier.
        self.write("".join(row(i) for i in range(500)))
        reader, _sig = F.thread_reader(self.path)
        self.assertEqual(len(self.lines), 500)
        del self.lines[:]
        threads = []
        with reader.lock:
            for i in range(8):
                threads.append(threading.Thread(target=F.thread_reader, args=(self.path,)))
                threads[-1].start()
                time.sleep(0.02)
                self.write(row(500 + i))
        for t in threads:
            t.join(10)
        self.assertEqual(self.said(), ["message %d" % i for i in range(508)])
        self.assertEqual(len(self.lines), 8)

    def test_same_for_an_agent(self):
        base = os.path.join(self.dir, "session")
        os.makedirs(os.path.join(base, "subagents"))
        self.path = os.path.join(base, "subagents", "agent-a1.jsonl")
        call = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}) + "\n"
        self.write(call * 50)
        taken, real = [], F.AgentReader.line
        F.AgentReader.line = lambda reader, o: (taken.append(o), real(reader, o))
        self.addCleanup(setattr, F.AgentReader, "line", real)
        reader = F.agent_reader(base, "a1")
        threads = []
        with reader.lock:
            for _i in range(4):
                threads.append(threading.Thread(target=F.agent_reader, args=(base, "a1")))
                threads[-1].start()
                time.sleep(0.02)
                self.write(call)
        for t in threads:
            t.join(10)
        self.assertIs(F.agent_reader(base, "a1"), reader)
        self.assertEqual((reader.tools, len(taken)), (54, 54))

    def test_line_being_written(self):
        self.write(row(0) + row(1)[:20])
        self.assertEqual(self.said(), ["message 0"])
        self.write(row(1)[20:])
        self.assertEqual(self.said(), ["message 0", "message 1"])
        self.assertEqual(len(self.lines), 2)

    def test_rewritten_file_is_read_again(self):
        self.write("".join(row(i) for i in range(5)))
        self.said()
        self.write(row(7), "w")
        self.assertEqual(self.said(), ["message 7"])
        self.write(row(8) + "".join(row(i) for i in range(9)), "w")  # plus long qu'avant, mais un autre début
        self.assertEqual(self.said()[:2], ["message 8", "message 0"])

    def test_lines_removed_then_others_written(self):
        # Claude Code peut retirer un message de la fin, puis continuer : même fichier, même début, et plus long qu'avant.
        self.write("".join(row(i) for i in range(5)))
        self.said()
        with open(self.path, "r+b") as f:
            f.truncate(len(row(0)) * 4)
        self.write("".join(row(i) for i in range(11, 14)))
        self.assertEqual(self.said(), ["message %d" % i for i in (0, 1, 2, 3, 11, 12, 13)])

    def test_shorter_or_replaced(self):
        self.write("".join(row(i) for i in range(5)))
        self.said()
        with open(self.path, "r+b") as f:
            f.truncate(len(row(0)) * 2)
        self.assertEqual(self.said(), ["message 0", "message 1"])
        other = self.path + ".new"
        with open(other, "w", encoding="utf-8") as f:
            f.write("".join(row(i) for i in range(4)))
        os.replace(other, self.path)
        self.assertEqual(self.said(), ["message %d" % i for i in range(4)])

    def test_a_line_it_cannot_take_is_skipped(self):
        real = F.ThreadReader.line

        def line(reader, o):
            if o["message"]["content"] in ("message 1", "message 2"):
                raise RuntimeError("panne voulue")
            return real(reader, o)
        F.ThreadReader.line = line
        self.write("".join(row(i) for i in range(4)))
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.said(), ["message 0", "message 3"])
        self.assertEqual(log.getvalue().count("Traceback"), 2)

    def test_not_loaded_in_one_piece(self):
        F.ThreadReader.line = lambda reader, o: None
        for i in range(40):
            self.write(row(i, 1 << 20))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        F.thread_reader(self.path)
        self.assertLess(tracemalloc.get_traced_memory()[1], 12 << 20)  # 40 Mo sur le disque

    def test_the_one_every_page_reads_is_kept(self):
        self.write(row(0))
        reader = F.thread_reader(self.path)[0]
        for i in range(120):
            other = os.path.join(self.dir, "o%d.jsonl" % i)
            with open(other, "w", encoding="utf-8") as f:
                f.write(row(i))
            F.thread_reader(other)
            self.assertIs(F.thread_reader(self.path)[0], reader)
        self.assertLessEqual(len(F._THREADS), 40)

    def test_a_first_reading_under_way_is_kept(self):
        self.write(row(0))
        reader = F.thread_reader(self.path)[0]
        with reader.lock:
            for i in range(60):
                F.reader_of(F._THREADS, "o%d" % i, F.ThreadReader, 40)
        self.assertIs(F.thread_reader(self.path)[0], reader)
        self.assertEqual(len(F._THREADS), 40)

    def test_missing(self):
        for path in (None, "", os.path.join(self.dir, "none.jsonl")):
            self.assertEqual(F.thread_reader(path), (None, "0"))


if __name__ == "__main__":
    unittest.main()
