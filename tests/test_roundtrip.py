# -*- coding: utf-8 -*-
"""DBC / Excel / ARXML 往返与元数据回归测试。

运行方式：
    python3 -m unittest discover -s tests -v
或便携版：
    runtime\\python.exe -m unittest discover -s tests -v
"""
import ast
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

from arxml_io import dump_arxml, parse_arxml  # noqa: E402
from dbc_model import Network  # noqa: E402
from dbc_parser import dump_dbc, load_dbc, parse_dbc  # noqa: E402
from excel_io import (  # noqa: E402
    _parse_value_table, export_excel, import_excel, merge_networks,
)

DEMO = os.path.join(ROOT, "app", "examples", "demo.dbc")
SIG_FIELDS = (
    "unit", "factor", "offset", "minimum", "maximum",
    "is_signed", "comment", "value_table",
)


def _signal_diff(left: Network, right: Network):
    diffs = []
    for msg in left.messages:
        other = next((m for m in right.messages if m.frame_id == msg.frame_id), None)
        if other is None:
            diffs.append(f"message {msg.name} lost")
            continue
        for sig in msg.signals:
            match = next((s for s in other.signals if s.name == sig.name), None)
            if match is None:
                diffs.append(f"signal {msg.name}.{sig.name} lost")
                continue
            for attr in SIG_FIELDS:
                if getattr(sig, attr) != getattr(match, attr):
                    diffs.append(f"{msg.name}.{sig.name}.{attr}: "
                                 f"{getattr(sig, attr)!r} -> {getattr(match, attr)!r}")
    return diffs


class DbcTests(unittest.TestCase):
    def test_demo_dbc_roundtrip(self):
        net = load_dbc(DEMO)
        self.assertEqual(net.stats(), (4, 12, 3))
        dumped = dump_dbc(net)
        self.assertEqual(dump_dbc(parse_dbc(dumped)).strip(), dumped.strip())

    def test_attributes_and_val_table(self):
        sample = '''VERSION "T"
NS_ :
	VAL_TABLE_
	BA_DEF_
	BA_DEF_DEF_
	BA_

BS_:
BU_: VCU MCU

VAL_TABLE_ StateEnum 0 "OFF" 1 "ON" ;

BO_ 256 MsgA: 8 VCU
 SG_ Flag M : 0|2@1+ (1e-12,0) [0|3] "" MCU

BA_DEF_ BO_ "GenMsgCycleTime" INT 0 10000;
BA_DEF_ "NetNote" STRING;
BA_DEF_DEF_ "GenMsgCycleTime" 0;
BA_ "GenMsgCycleTime" BO_ 256 10;
BA_ "NetNote" "hello world";
'''
        net = parse_dbc(sample)
        dumped = dump_dbc(net)
        self.assertIn('VAL_TABLE_ StateEnum 0 "OFF" 1 "ON" ;', dumped)
        self.assertIn('BA_DEF_DEF_ "GenMsgCycleTime" 0;', dumped)
        self.assertIn('BA_ "NetNote" "hello world";', dumped)
        self.assertNotIn('"0";', dumped)
        again = parse_dbc(dumped)
        self.assertEqual(again.value_tables, net.value_tables)
        self.assertEqual(again.attributes, net.attributes)
        self.assertEqual(again.messages[0].attributes, net.messages[0].attributes)
        self.assertEqual(again.messages[0].signals[0].factor, 1e-12)


class ExcelTests(unittest.TestCase):
    def test_excel_roundtrip(self):
        net = load_dbc(DEMO)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "matrix.xlsx")
            export_excel(net, path)
            self.assertEqual(_signal_diff(net, import_excel(path)), [])

    def test_value_table_leading_zero(self):
        self.assertEqual(_parse_value_table("08=RUN;09=STOP"), {8: "RUN", 9: "STOP"})

    def test_merge_preserves_metadata(self):
        other = parse_dbc('''VERSION "Other"
BU_: VCU BMS
BO_ 768 OtherMsg: 8 BMS
 SG_ Temp : 0|8@1+ (1,0) [0|255] "C" VCU
CM_ BU_ BMS "battery";
BA_DEF_ BO_ "GenMsgCycleTime" INT 0 10000;
BA_DEF_DEF_ "GenMsgCycleTime" 0;
BA_ "GenMsgCycleTime" BO_ 768 100;
BA_ "NetNote" "merged";
''')
        merged = merge_networks(Network(), other)
        self.assertEqual(len(merged.attribute_defs), 1)
        self.assertEqual(merged.attribute_defaults, {"GenMsgCycleTime": "0"})
        self.assertEqual(merged.attributes, {"NetNote": "merged"})
        self.assertEqual(merged.node_comments, {"BMS": "battery"})
        self.assertEqual(merged.version, "Other")


class ArxmlTests(unittest.TestCase):
    def test_arxml_roundtrip_fidelity(self):
        net = load_dbc(DEMO)
        text = dump_arxml(net)
        self.assertIn("CAN-CLUSTER-VARIANTS", text)
        self.assertIn("CAN-CLUSTER-CONDITIONAL", text)
        self.assertIn("<L-2", text)
        self.assertIn("BASE-TYPE-REF", text)
        self.assertIn("<DISPLAY-NAME>km/h</DISPLAY-NAME>", text)
        diffs = _signal_diff(net, parse_arxml(text))
        # AUTOSAR TEXTTABLE 无独立 min/max 字段，仅值表信号的 min/max 不保真
        unexpected = [d for d in diffs if not (".minimum:" in d or ".maximum:" in d)]
        self.assertEqual(unexpected, [])
        self.assertEqual(len(diffs), 2, diffs)

    def test_legacy_arxml_compatibility(self):
        net = load_dbc(DEMO)
        legacy = '''<?xml version="1.0" encoding="UTF-8"?>
<AUTOSAR xmlns="http://autosar.org/schema/r4.0">
  <AR-PACKAGES><AR-PACKAGE><SHORT-NAME>Communication</SHORT-NAME><ELEMENTS>
    <I-SIGNAL><SHORT-NAME>VehicleSpeed</SHORT-NAME><LENGTH>16</LENGTH>
      <DESC>speed comment</DESC>
      <PHYSICAL-PROPS><SW-DATA-DEF-PROPS><SW-DATA-DEF-PROPS-VARIANTS>
        <SW-DATA-DEF-PROPS-CONDITIONAL>
          <COMPU-METHOD><CATEGORY>LINEAR</CATEGORY>
            <COMPU-INTERNAL-TO-PHYS><COMPU-SCALES><COMPU-SCALE>
              <COMPU-RATIONAL-COEFFS>
                <COMPU-NUMERATOR><V>0</V><V>0.01</V></COMPU-NUMERATOR>
                <COMPU-DENOMINATOR><V>1</V></COMPU-DENOMINATOR>
              </COMPU-RATIONAL-COEFFS>
              <LOWER-LIMIT INTERVAL-TYPE="CLOSED">0</LOWER-LIMIT>
              <UPPER-LIMIT INTERVAL-TYPE="CLOSED">655.35</UPPER-LIMIT>
            </COMPU-SCALE></COMPU-SCALES></COMPU-INTERNAL-TO-PHYS>
          </COMPU-METHOD>
          <UNIT-REF DEST="UNIT">/Communication/Units/km_h</UNIT-REF>
        </SW-DATA-DEF-PROPS-CONDITIONAL>
      </SW-DATA-DEF-PROPS-VARIANTS></SW-DATA-DEF-PROPS></PHYSICAL-PROPS>
    </I-SIGNAL>
    <UNIT><SHORT-NAME>km_h</SHORT-NAME><DISPLAY-NAME>km/h</DISPLAY-NAME></UNIT>
    <I-SIGNAL-I-PDU><SHORT-NAME>VehicleSpeed</SHORT-NAME><LENGTH>8</LENGTH>
      <SIGNAL-TO-PDU-MAPPINGS><I-SIGNAL-TO-I-PDU-MAPPING>
        <SHORT-NAME>Map_VehicleSpeed</SHORT-NAME>
        <I-SIGNAL-REF DEST="I-SIGNAL">/Communication/Signals/VehicleSpeed</I-SIGNAL-REF>
        <PACKING-BYTE-ORDER>MOST-SIGNIFICANT-BYTE-LAST</PACKING-BYTE-ORDER>
        <START-POSITION>0</START-POSITION>
      </I-SIGNAL-TO-I-PDU-MAPPING></SIGNAL-TO-PDU-MAPPINGS>
    </I-SIGNAL-I-PDU>
    <CAN-FRAME><SHORT-NAME>VehicleSpeed</SHORT-NAME><FRAME-LENGTH>8</FRAME-LENGTH>
      <PDU-TO-FRAME-MAPPINGS><PDU-TO-FRAME-MAPPING>
        <SHORT-NAME>PduToFrame_VehicleSpeed</SHORT-NAME>
        <PDU-REF DEST="I-SIGNAL-I-PDU">/Communication/PDUs/VehicleSpeed</PDU-REF>
      </PDU-TO-FRAME-MAPPING></PDU-TO-FRAME-MAPPINGS>
    </CAN-FRAME>
    <CAN-CLUSTER><SHORT-NAME>CANNetwork</SHORT-NAME>
      <PHYSICAL-CHANNELS><CAN-PHYSICAL-CHANNEL><SHORT-NAME>Ch</SHORT-NAME>
        <FRAME-TRIGGERINGS><CAN-FRAME-TRIGGERING>
          <SHORT-NAME>FT_VehicleSpeed</SHORT-NAME>
          <FRAME-REF DEST="CAN-FRAME">/Communication/Frames/VehicleSpeed</FRAME-REF>
          <IDENTIFIER>256</IDENTIFIER>
        </CAN-FRAME-TRIGGERING></FRAME-TRIGGERINGS>
      </CAN-PHYSICAL-CHANNEL></PHYSICAL-CHANNELS>
    </CAN-CLUSTER>
  </ELEMENTS></AR-PACKAGE></AR-PACKAGES>
</AUTOSAR>
'''
        parsed = parse_arxml(legacy)
        self.assertEqual(len(parsed.messages), 1)
        sig = parsed.messages[0].signals[0]
        self.assertEqual(sig.unit, "km/h")
        self.assertEqual(sig.minimum, 0.0)
        self.assertEqual(sig.maximum, 655.35)
        self.assertEqual(sig.factor, 0.01)
        self.assertEqual(sig.comment, "speed comment")


class GuiRegressionTests(unittest.TestCase):
    def test_qpushbutton_imported(self):
        path = os.path.join(ROOT, "app", "main_window.py")
        with open(path, encoding="utf-8") as fp:
            tree = ast.parse(fp.read())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update(a.asname or a.name for a in node.names)
            elif isinstance(node, ast.Import):
                imported.update(a.asname or a.name for a in node.names)
        self.assertIn("QPushButton", imported)


if __name__ == "__main__":
    unittest.main()
