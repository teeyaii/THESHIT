import tempfile
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from docx import Document
from openpyxl import load_workbook
from statistical_engine import analyze,LABEL
from report_engine import build_report,verify_report

def result():
    rng=np.random.default_rng(20)
    x=rng.normal(size=40);y=x+rng.normal(size=40)
    return analyze(pd.DataFrame({"=fixture":x,"y":y}),["=fixture"],"y",source_label=LABEL)

class ReportTests(unittest.TestCase):
    def test_roundtrip_and_formula_safety(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"report"
            qa=build_report(result(),out)
            self.assertEqual(qa["structural_qa"],"PASS")
            self.assertEqual(qa["tables"],7)
            self.assertGreater(qa["cells_verified_each_format"],50)
            workbook=load_workbook(out/"SYNTHETIC_tables.xlsx")
            self.assertEqual(workbook["Coefficients"]["A3"].data_type,"s")
            self.assertEqual(workbook["Coefficients"]["A3"].value,"=fixture")
            workbook.close()
            self.assertEqual(verify_report(out),qa)
            with self.assertRaises(FileExistsError):
                build_report(result(),out)
    def test_tampering(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"report"
            build_report(result(),out)
            path=out/"SYNTHETIC_report.docx"
            doc=Document(path);doc.tables[0].cell(1,1).text="999";doc.save(path)
            with self.assertRaises(ValueError):
                verify_report(out)
    def test_reject_non_demo(self):
        with tempfile.TemporaryDirectory() as d:
            invalid=result();invalid["label"]="REAL"
            out=Path(d)/"report"
            with self.assertRaises(ValueError):
                build_report(invalid,out)
            self.assertFalse(out.exists())

    def test_s07_n04_integer_df_all_formats_raw_preserved(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"report";r=result();qa=build_report(r,out)
            m=r["model"];doc=Document(out/"SYNTHETIC_report.docx")
            rows={row.cells[0].text:row.cells[1].text for row in doc.tables[3].rows}
            self.assertEqual(rows["Residual df"],str(int(m["df_residual"])))
            self.assertEqual(rows["Model df"],str(int(m["df_model"])))
            self.assertIn(f"| Residual df | {int(m['df_residual'])} |",(out/"SYNTHETIC_report.md").read_text(encoding="utf-8"))
            wb=load_workbook(out/"SYNTHETIC_tables.xlsx")
            try:
                cell=next(row[1] for row in wb["Model"].iter_rows() if row[0].value=="Residual df")
                self.assertEqual(cell.value,m["df_residual"])
                self.assertEqual(cell.number_format,"0")
            finally:wb.close()
            self.assertEqual(json.loads((out/"SYNTHETIC_results.json").read_text(encoding="utf-8")),r)
            self.assertEqual(verify_report(out),qa)
