import tempfile
import unittest
from pathlib import Path
from reviewed_references import prepare,export

def fixture():
    return {"reference_id":"R1","metadata_review_status":"REVIEWED","reviewer_id":"fixture",
            "type":"journal_article","apa_author_labels":["Example, A.","Fixture, B."],
            "reviewed_sort_key":"example","year":2003,"title":"Synthetic test","journal":"Fixture Journal",
            "volume":"12","issue":"3","pages":"1–9","doi":"10.1234/fixture"}

class ReferenceTests(unittest.TestCase):
    def test_old_year_and_italics(self):
        r=fixture();e=prepare([r])["entries"][0]["segments"]
        self.assertEqual(e[0]["text"],"Example, A., & Fixture, B. (2003). Synthetic test. ")
        self.assertEqual(e[1],{"text":"Fixture Journal, 12","italic":True})
        self.assertEqual(e[2]["text"],"(3), 1–9. https://doi.org/10.1234/fixture")
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(export([r],Path(d)/"out")["final_acceptance"])
    def test_unreviewed_duplicate_and_missing(self):
        r=fixture()
        with self.assertRaises(ValueError):prepare([dict(r,metadata_review_status="CANDIDATE")])
        with self.assertRaises(ValueError):prepare([r,dict(r,reference_id="R2")])
        with self.assertRaises(ValueError):prepare([dict(r,pages=None)])
    def test_long_author_list(self):
        r=fixture();r["apa_author_labels"]=[f"Author{i}, A." for i in range(21)]
        t=prepare([r])["entries"][0]["segments"][0]["text"]
        self.assertIn("Author18, A., … Author20, A.",t)
        self.assertNotIn("Author19,",t)

    def test_thai_author_connector_and_reviewed_types(self):
        r=dict(fixture(),language="th",apa_author_labels=["ผู้แต่ง ก","ผู้แต่ง ข"])
        self.assertIn("ผู้แต่ง ก และ ผู้แต่ง ข",prepare([r])["entries"][0]["segments"][0]["text"])
        for kind,fields in (("book",{"publisher":"Fixture Press"}),("thesis",{"thesis_description":"Master thesis","institution":"Fixture University"}),("website",{"site_name":"Fixture Site","url":"https://example.org/fixture"})):
            item=dict(r,type=kind,**fields)
            self.assertEqual(prepare([item])["entries"][0]["type"],kind)
            with self.assertRaises(ValueError):prepare([dict(item,metadata_review_status="CANDIDATE")])

    def test_s07_n02_title_terminal_punctuation(self):
        for title,ending in (("A question?","? "),("An exclamation!","! "),("Regular title",". "),("Already punctuated.",". ")):
            for kind,extra in (("journal_article",{}),("book",{"publisher":"Press"}),("thesis",{"thesis_description":"Master thesis","institution":"University"}),("website",{"site_name":"Site","url":"https://example.org/x"})):
                with self.subTest(title=title,kind=kind):
                    r=dict(fixture(),title=title,type=kind,**extra)
                    t="".join(x["text"] for x in prepare([r])["entries"][0]["segments"])
                    self.assertIn(title.rstrip(".")+(" " if ending in ("? ","! ") else ". "),t)
                    self.assertNotIn("?.",t)
                    self.assertNotIn("!.",t)
