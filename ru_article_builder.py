"""Synthetic article structure with independent, explicitly unapproved layout."""
import hashlib
import json
from pathlib import Path
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm,Pt
from academic_writing import draft,verify_draft
from statistical_engine import LABEL
from report_engine import source_hash
from ru_word_runs import add_script_runs

PROFILE=Path(__file__).with_name("config")/"ru_article_profile.example.json"
NOTICE="SYNTHETIC ARTICLE STRUCTURE — NOT FOR SUBMISSION"

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def profile_digest(path):
    # Normalize only CRLF, not JSON content, indentation, or other bytes.
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n",b"\n")).hexdigest()

def profile_matches(manifest,path):
    raw=Path(path).read_bytes().replace(b"\r\n",b"\n")
    expected=manifest.get("layout_profile_sha256")
    scheme=manifest.get("layout_profile_hash_scheme")
    if scheme=="LF_NORMALIZED_V1":
        return expected==profile_digest(path)
    if scheme is None:
        # Legacy manifests used raw checkout bytes; accept only the two EOL variants.
        return expected in (hashlib.sha256(raw).hexdigest(),
                            hashlib.sha256(raw.replace(b"\n",b"\r\n")).hexdigest())
    return False

def model(report):
    d=draft(report);verify_draft(report,d)
    sections=[
        ("Title","ตัวอย่างโครงสร้างบทความวิจัย / Synthetic article structure"),
        ("Author information","รอข้อมูลผู้เขียนที่ได้รับอนุญาต"),
        ("บทคัดย่อ","รอบทคัดย่อจากงานที่ได้รับอนุมัติ"),
        ("Abstract","Pending approved English abstract."),
        ("คำสำคัญ / Keywords","รอคำสำคัญจากงานที่ได้รับอนุมัติ"),
        ("ความเป็นมาและความสำคัญของปัญหา","รอเนื้อหาและหลักฐานที่ผ่านการตรวจ"),
        ("วัตถุประสงค์การวิจัย","รอวัตถุประสงค์ที่ได้รับอนุมัติ"),
        ("สมมติฐานการวิจัย","รอสมมติฐานที่ได้รับอนุมัติ"),
        ("ขอบเขตของการวิจัย","รอขอบเขตที่ได้รับอนุมัติ"),
        ("แนวคิด ทฤษฎี และงานวิจัยที่เกี่ยวข้อง","รอแหล่งอ้างอิงที่ผ่านการตรวจ ไม่จำกัดอายุงานเพียงอย่างเดียว"),
        ("วิธีการดำเนินการวิจัย","ต่อไปนี้เป็นวิธีทดสอบซอฟต์แวร์ ไม่ใช่วิธีวิจัยภาคสนาม"),
    ]
    sections.extend(("Methods fixture",p["text"]) for p in d["paragraphs"] if p["section"]=="Methods")
    sections.append(("การวิเคราะห์ข้อมูล","รอแผนการวิเคราะห์ที่ได้รับอนุมัติ"))
    sections.append(("ผลการวิจัย","ข้อมูลสังเคราะห์เพื่อทดสอบการแสดงผลเท่านั้น"))
    sections.extend(("Results fixture",p["text"]) for p in d["paragraphs"] if p["section"]=="Results")
    sections.extend([("อภิปรายผล","ระงับการอภิปรายจนกว่าจะมีผลจริงและหลักฐานที่ผ่านการตรวจ"),
                     ("ข้อจำกัด","ไม่ใช้ผลสังเคราะห์เป็นผลการวิจัย"),
                     ("ข้อเสนอแนะ","รอผลการวิจัยจริง"),
                     ("เอกสารอ้างอิง","ยังไม่มีแหล่งอ้างอิงที่ตรวจรับสำหรับบทความนี้")])
    return {"label":LABEL,"notice":NOTICE,"status":"SYNTHETIC_ARTICLE_STRUCTURE_ONLY",
            "source_sha256":source_hash(report),"sections":[list(r) for r in sections],
            "facts":d["facts"],"official_article_template_verified":False,
            "final_acceptance":False}

def build(report,output_dir):
    data=model(report)
    profile=json.loads(PROFILE.read_text(encoding="utf-8"))
    if profile["status"]!="SYNTHETIC_LAYOUT_ONLY" or profile["official_article_template_verified"]:
        raise ValueError("Only synthetic unapproved example layout enabled")
    out=Path(output_dir);out.mkdir(parents=True,exist_ok=False)
    doc=Document()
    sec=doc.sections[0];sec.page_width=Mm(profile["paper_mm"][0]);sec.page_height=Mm(profile["paper_mm"][1])
    for side,mm in profile["margins_mm"].items():
        setattr(sec,side+"_margin",Mm(mm))
    for name,key,bold in [("RA Title","title_pt",True),("RA Heading","heading_pt",True),("RA Abstract Heading","heading_pt",True),("RA Body","body_pt",False),("RA Author","author_pt",False)]:
        s=doc.styles.add_style(name,WD_STYLE_TYPE.PARAGRAPH)
        s.font.name=profile["font"];s.font.size=Pt(profile[key]);s.font.bold=bold
        pr=s._element.get_or_add_rPr()
        bold_cs=OxmlElement("w:bCs");bold_cs.set(qn("w:val"),"1" if bold else "0");pr.insert_element_before(bold_cs,"w:sz","w:szCs")
        for attr in ("ascii","hAnsi","eastAsia","cs"):
            pr.rFonts.set(qn("w:"+attr),profile["font"])
        size=OxmlElement("w:szCs");size.set(qn("w:val"),str(profile[key]*2));pr.append(size)
        s.paragraph_format.line_spacing=profile["line_spacing"]
        s.paragraph_format.widow_control=True
        s.paragraph_format.keep_with_next=bold
        if name in ("RA Title","RA Abstract Heading"):s.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.CENTER
        if name=="RA Author":s.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.RIGHT
        if name=="RA Body":s.paragraph_format.first_line_indent=Mm(profile["body_first_line_mm"])
    doc.core_properties.author="THESHIT synthetic fixture"
    sec.header.paragraphs[0].text=NOTICE
    sec.header.paragraphs[0].style=doc.styles["RA Body"]
    sec.footer.paragraphs[0].text=NOTICE
    sec.footer.paragraphs[0].style=doc.styles["RA Body"]
    expected=[[ "RA Title",NOTICE],["RA Body","Source SHA256: "+data["source_sha256"]]]
    for heading,body in data["sections"]:
        if heading=="Title":expected.append(["RA Title",body])
        elif heading=="Author information":expected.append(["RA Author",body])
        elif heading in ("บทคัดย่อ","Abstract"):expected.extend([["RA Abstract Heading",heading],["RA Body",body]])
        elif heading in ("Methods fixture","Results fixture"):expected.append(["RA Body",body])
        else:expected.extend([["RA Heading",heading],["RA Body",body]])
    for style,text in expected:
        add_script_runs(doc.add_paragraph(style=style),text)
    path=out/"SYNTHETIC_RU_article.docx";doc.save(path)
    data.update(expected_paragraphs=expected,docx_sha256=digest(path),
                layout_profile_sha256=profile_digest(PROFILE),
                layout_profile_hash_scheme="LF_NORMALIZED_V1")
    (out/"SYNTHETIC_article_manifest.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    return verify(out)

def verify(output_dir):
    out=Path(output_dir)
    m=json.loads((out/"SYNTHETIC_article_manifest.json").read_text(encoding="utf-8"))
    path=out/"SYNTHETIC_RU_article.docx"
    if m["label"]!=LABEL or m["official_article_template_verified"] or m["docx_sha256"]!=digest(path) or not profile_matches(m,PROFILE):
        raise ValueError("Invalid article manifest or hash mismatch")
    doc=Document(path)
    if [[p.style.name,p.text] for p in doc.paragraphs]!=m["expected_paragraphs"]:
        raise ValueError("Article content/style mismatch")
    abstracts=[p for p in doc.paragraphs if p.text in ("บทคัดย่อ","Abstract")]
    if [p.text for p in abstracts]!=["บทคัดย่อ","Abstract"]:
        raise ValueError("Bilingual abstract headings missing")
    for p in abstracts:
        st=p.style;pr=st._element.rPr
        alignment=p.alignment if p.alignment is not None else st.paragraph_format.alignment
        if (st.name!="RA Abstract Heading" or alignment!=WD_ALIGN_PARAGRAPH.CENTER or
                st.font.size.pt!=16 or st.font.bold is not True or
                pr.find(qn("w:szCs")).get(qn("w:val"))!="32" or
                pr.find(qn("w:bCs")).get(qn("w:val"))!="1"):
            raise ValueError("Abstract heading formatting mismatch")
    if doc.sections[0].header.paragraphs[0].text!=NOTICE or doc.sections[0].footer.paragraphs[0].text!=NOTICE:
        raise ValueError("Missing synthetic markers")
    return {"status":"SYNTHETIC_ARTICLE_STRUCTURE_QA_PASS","paragraphs_checked":len(doc.paragraphs),
            "facts_in_manifest":len(m["facts"]),"official_article_template_verified":False,
            "left_margin_status":"UNRESOLVED_CONFLICT_X05",
            "word_visual_qa":"NOT_EXECUTED","final_acceptance":False}
