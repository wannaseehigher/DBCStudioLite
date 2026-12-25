# -*- coding: utf-8 -*-
"""校验器、原子写入、异常输入与大数据量性能回归测试。"""
import ast
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

from dbc_model import Message, Network, Signal  # noqa: E402
from dbc_parser import DbcParseError, dump_dbc, load_dbc, parse_dbc  # noqa: E402
from io_utils import atomic_file, atomic_write_text  # noqa: E402
from validate import signal_bit_indices, validate_network  # noqa: E402

DEMO = os.path.join(ROOT, "app", "examples", "demo.dbc")


class ValidationTests(unittest.TestCase):
    def test_clean_demo_has_no_issues(self):
        self.assertEqual(validate_network(load_dbc(DEMO)), [])

    def test_bit_indices_intel_and_motorola(self):
        self.assertEqual(list(signal_bit_indices(Signal("i", 4, 12, 1))), list(range(4, 16)))
        self.assertEqual(
            list(signal_bit_indices(Signal("m", 7, 12, 0))),
            [7, 6, 5, 4, 3, 2, 1, 0, 15, 14, 13, 12],
        )

    def test_detects_overlap_and_overflow(self):
        net = Network(nodes=["VCU"], messages=[Message(
            frame_id=0x100, name="A", dlc=2, transmitter="VCU",
            signals=[
                Signal("S1", start_bit=0, length=8, byte_order=1),
                Signal("S2", start_bit=4, length=8, byte_order=1),
                Signal("S3", start_bit=12, length=8, byte_order=1),
            ],
        )])
        codes = {i.code for i in validate_network(net)}
        self.assertIn("BIT_OVERLAP", codes)
        self.assertIn("BIT_OVERFLOW", codes)

    def test_detects_duplicates_and_range_errors(self):
        net = Network(messages=[
            Message(frame_id=0x100, name="A", dlc=8, transmitter="VCU",
                    signals=[Signal("M", multiplexer="M")]),
            Message(frame_id=0x100, name="A", dlc=8, transmitter="VCU",
                    signals=[Signal("S", multiplexer="m0", factor=0, minimum=10, maximum=1,
                                    value_table={-1: "BAD"})]),
            Message(frame_id=0x900, name="B", dlc=70, transmitter="Unknown"),
        ])
        codes = {i.code for i in validate_network(net)}
        self.assertTrue({"DUP_ID", "DUP_MSG_NAME", "ID_RANGE", "DLC_RANGE",
                         "UNKNOWN_NODE", "ZERO_FACTOR", "RANGE_INVERTED",
                         "VALTABLE_NEGATIVE"}.issubset(codes))

    def test_mux_and_multiple_masters(self):
        net = Network(messages=[
            Message(frame_id=0x200, name="NoMaster", dlc=8,
                    signals=[Signal("S1", multiplexer="m0")]),
            Message(frame_id=0x201, name="TwoMasters", dlc=8,
                    signals=[Signal("S2", multiplexer="M"), Signal("S3", multiplexer="M")]),
        ])
        codes = {i.code for i in validate_network(net)}
        self.assertIn("MUX_NO_MASTER", codes)
        self.assertIn("MUX_MULTI_MASTER", codes)


class AtomicIoTests(unittest.TestCase):
    def test_write_and_replace(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "out.dbc")
            atomic_write_text(path, "VERSION \"v1\"\n")
            self.assertEqual(open(path, encoding="utf-8").read(), "VERSION \"v1\"\n")
            atomic_write_text(path, "VERSION \"v2\"\n")
            self.assertEqual(open(path, encoding="utf-8").read(), "VERSION \"v2\"\n")
            self.assertEqual([f for f in os.listdir(td) if f.startswith(".tmp_")], [])

    def test_failure_keeps_original_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "out.dbc")
            atomic_write_text(path, "ORIGINAL")
            with self.assertRaises(RuntimeError):
                with atomic_file(path, "wb") as fp:
                    fp.write(b"PARTIAL")
                    raise RuntimeError("disk full")
            self.assertEqual(open(path, encoding="utf-8").read(), "ORIGINAL")
            self.assertEqual([f for f in os.listdir(td) if f.startswith(".tmp_")], [])


class RobustnessAndPerfTests(unittest.TestCase):
    def test_malformed_dbc_reports_line(self):
        with self.assertRaises(DbcParseError) as ctx:
            parse_dbc("VERSION \"T\"\nBO_ 256 A: 8 VCU\n SG_ BAD LINE\n")
        self.assertIn("第 3 行", str(ctx.exception))

    def test_large_network_parse_and_index(self):
        lines = ['VERSION "BIG"', "BU_: VCU MCU", ""]
        for idx in range(500):
            fid = 0x100 + idx
            lines.append(f"BO_ {fid} Msg{idx}: 8 VCU")
            for s in range(10):
                lines.append(
                    f" SG_ Sig{s} : {s * 6}|8@1+ (1,0) [0|255] \"\" MCU"
                )
            lines.append(f"BA_ \"GenMsgCycleTime\" BO_ {fid} 10;")
            lines.append("")
        text = "\n".join(lines)
        t0 = time.perf_counter()
        net = parse_dbc(text)
        elapsed = time.perf_counter() - t0
        self.assertEqual(net.stats(), (500, 5000, 2))
        self.assertLess(elapsed, 5.0, f"parse too slow: {elapsed:.2f}s")
        for idx in range(500):
            self.assertIsNotNone(net.find_message(0x100 + idx))
        # 就地修改 frame_id 后需重建索引
        net.messages[0].frame_id = 0x900
        net.rebuild_index()
        self.assertEqual(net.find_message(0x900), net.messages[0])
        self.assertIsNone(net.find_message(0x100))
        self.assertEqual(dump_dbc(parse_dbc(dump_dbc(net))).strip(), dump_dbc(net).strip())


class GuiStaticTests(unittest.TestCase):
    def test_validate_action_and_clipboard_mime(self):
        path = os.path.join(ROOT, "app", "main_window.py")
        with open(path, encoding="utf-8") as fp:
            tree = ast.parse(fp.read())
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.assertIn("CLIP_MIME", names)
        self.assertIn("validate_network", names)
        self.assertIn("QMimeData", names)
