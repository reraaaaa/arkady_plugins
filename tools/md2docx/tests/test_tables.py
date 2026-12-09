import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import md2docx


def make_doc_with_table():
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Термин"
    table.cell(0, 1).text = "Определение"
    return doc, table


def child_tags(tbl_pr):
    return [c.tag.split("}")[1] for c in tbl_pr]


def test_table_gets_full_grid_borders():
    doc, table = make_doc_with_table()
    assert md2docx.apply_table_borders(doc) == 1

    borders = table._tbl.tblPr.find(qn("w:tblBorders"))
    edges = {c.tag.split("}")[1]: c.get(qn("w:val")) for c in borders}
    assert edges == {e: "single" for e in md2docx._TABLE_BORDER_EDGES}


def test_borders_are_placed_in_schema_order():
    doc, table = make_doc_with_table()
    md2docx.apply_table_borders(doc)
    tags = child_tags(table._tbl.tblPr)
    # CT_TblPr: tblStyle, tblW ... tblBorders ... tblLook
    assert tags.index("tblBorders") > tags.index("tblW")
    if "tblLook" in tags:
        assert tags.index("tblBorders") < tags.index("tblLook")


def test_existing_borders_are_left_alone():
    doc, _ = make_doc_with_table()
    md2docx.apply_table_borders(doc)
    assert md2docx.apply_table_borders(doc) == 0


def test_compact_style_is_added_once_without_indent():
    doc = Document()
    assert md2docx.ensure_compact_style(doc) is True
    assert md2docx.ensure_compact_style(doc) is False
    style = doc.styles["Compact"]
    assert style.paragraph_format.first_line_indent == 0
    assert style.paragraph_format.line_spacing == 1.0
