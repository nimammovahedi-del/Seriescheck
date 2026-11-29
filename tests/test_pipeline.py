"""End-to-end test on a small made-up data set.

The names below are invented test fixtures, not real people. Run with:
    python -m unittest discover tests
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SUB = ["ACCESSIONNUMBER", "FILE_NUM", "FILING_DATE", "SIC_CODE", "SCHEMAVERSION",
       "SUBMISSIONTYPE", "TESTORLIVE", "OVER100PERSONSFLAG", "OVER100ISSUERFLAG"]
ISS = ["ACCESSIONNUMBER", "IS_PRIMARYISSUER_FLAG", "ISSUER_SEQ_KEY", "CIK", "ENTITYNAME",
       "STREET1", "STREET2", "CITY", "STATEORCOUNTRY", "STATEORCOUNTRYDESCRIPTION", "ZIPCODE"]
REL = ["ACCESSIONNUMBER", "RELATEDPERSON_SEQ_KEY", "FIRSTNAME", "MIDDLENAME", "LASTNAME",
       "STREET1", "STREET2", "CITY", "STATEORCOUNTRY", "STATEORCOUNTRYDESCRIPTION", "ZIPCODE",
       "RELATIONSHIP_1", "RELATIONSHIP_2", "RELATIONSHIP_3", "RELATIONSHIPCLARIFICATION"]
OFF = ["ACCESSIONNUMBER", "INDUSTRYGROUPTYPE", "FEDERALEXEMPTIONS_ITEMS_LIST",
       "TOTALOFFERINGAMOUNT", "TOTALAMOUNTSOLD", "SALESCOMM_DOLLARAMOUNT", "FINDERSFEE_DOLLARAMOUNT"]
REC = ["ACCESSIONNUMBER", "RECIPIENT_SEQ_KEY", "RECIPIENTNAME", "RECIPIENTCRDNUMBER", "ASSOCIATEDBDNAME",
       "ASSOCIATEDBDCRDNUMBER", "STREET1", "STREET2", "CITY", "STATEORCOUNTRY", "STATEORCOUNTRYDESCRIPTION",
       "ZIPCODE", "STATES_OR_VALUE_LIST", "DESCRIPTIONS_LIST", "FOREIGNSOLICITATION"]

# accession, date, cik, issuer, [(first, middle, last, street, city, state, zip)]
FILINGS = [
    ("0000000001-20-000001", "15-JAN-2020", "0000000101", "Zephyr Widgets Inc",
     [("Quentin", "R", "Testperson", "1 Main St", "Austin", "TX", "78701"),
      ("Petra", "", "Coexample", "9 Oak Ave", "Austin", "TX", "78702")]),
    ("0000000001-21-000002", "15-MAR-2021", "0000000102", "Zephyr Widgets II LLC",
     [("Quentin", "", "Testperson", "1 Main St", "Austin", "TX", "78701")]),
    ("0000000001-24-000003", "01-JUN-2024", "0000000103", "Nimbus Gadgets Inc",
     [("Quentin", "R.", "Testperson", "9 Other Rd", "Austin", "TX", "78702")]),
    # Same name, different middle initial, other state: a different person.
    ("0000000001-22-000004", "10-FEB-2022", "0000000104", "Orchard Fund LP",
     [("Quentin", "M", "Testperson", "5 Elm St", "Boise", "ID", "83702"),
      ("Acme Capital", "", "Management LLC", "5 Elm St", "Boise", "ID", "83702")]),
]


def tsv(header, rows):
    return "\t".join(header) + "\n" + "\n".join("\t".join(r) for r in rows) + "\n"


def make_zip(path: Path) -> None:
    sub, iss, rel, off = [], [], [], []
    for acc, date, cik, issuer, people in FILINGS:
        sub.append([acc, "021-1", date, "", "X0708", "D", "LIVE", "", ""])
        iss.append([acc, "YES", "101", cik, issuer, "1 Main St", "", "Austin", "TX", "TEXAS", "78701"])
        off.append([acc, "Technology", "06b", "1000000", "250000", "10000", "5000"])
        for i, (f, m, l, st, city, state, z) in enumerate(people):
            rel.append([acc, str(101 + i), f, m, l, st, "", city, state, "", z,
                        "Executive Officer", "Director", "", ""])
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("2024Q2_d/FORMDSUBMISSION.tsv", tsv(SUB, sub))
        zf.writestr("2024Q2_d/ISSUERS.tsv", tsv(ISS, iss))
        zf.writestr("2024Q2_d/RELATEDPERSONS.tsv", tsv(REL, rel))
        zf.writestr("2024Q2_d/OFFERING.tsv", tsv(OFF, off))
        zf.writestr("2024Q2_d/RECIPIENTS.tsv", tsv(REC, [
            [FILINGS[0][0], "101", "Examplefirm Securities LLC", "123456", "Examplefirm Securities LLC", "123456",
             "1 Wall St", "", "New York", "NY", "NEW YORK", "10005", "All States", "All States", "false"],
            [FILINGS[1][0], "101", "Ivy Finderly", "None", "None", "None",
             "2 Side St", "", "Austin", "TX", "TEXAS", "78701", "TX", "TEXAS", "false"]]))


def make_cf_zip(path: Path) -> None:
    """One crowdfunding offering by a Form D issuer, signed by the same person."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("2024Q3_cf/FORM_C_SUBMISSION.tsv", tsv(
            ["ACCESSION_NUMBER", "SUBMISSION_TYPE", "FILING_DATE", "CIK", "FILE_NUMBER", "PERIOD"],
            [["0000000002-24-000001", "C", "20240901", "0000000103", "020-1", ""]]))
        zf.writestr("2024Q3_cf/FORM_C_ISSUER_INFORMATION.tsv", tsv(
            ["ACCESSION_NUMBER", "NAMEOFISSUER", "CITY", "STATEORCOUNTRY"],
            [["0000000002-24-000001", "Nimbus Gadgets Inc", "Austin", "TX"]]))
        zf.writestr("2024Q3_cf/FORM_C_SIGNATURE.tsv", tsv(
            ["ACCESSION_NUMBER", "ID", "PERSONSIGNATURE", "PERSONTITLE", "SIGNATUREDATE"],
            [["0000000002-24-000001", "1", "/s/ Quentin Testperson", "CEO", "2024-09-01"]]))
        zf.writestr("2024Q3_cf/FORM_C_DISCLOSURE.tsv", tsv(
            ["ACCESSION_NUMBER", "COMPENSATIONAMOUNT", "OFFERINGAMOUNT", "MAXIMUMOFFERINGAMOUNT"],
            [["0000000002-24-000001", "6% of the amount raised", "10000", "1235000"]]))


def make_rega_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("2024Q3_rega/REG_A_SUBMISSION.tsv", tsv(
            ["ACCESSION_NUMBER", "SUBMISSIONTYPE", "ISSUERCIK", "FILING_DATE"],
            [["0000000003-24-000001", "1-A", "0000000901", "15-AUG-2024"]]))
        zf.writestr("2024Q3_rega/REG_A_EMPLOYEES_INFO.tsv", tsv(
            ["ACCESSION_NUMBER", "EMP_ID", "ISSUERNAME", "CIK"],
            [["0000000003-24-000001", "1", "Quarry Example Homes LLC", "0000000901"]]))
        zf.writestr("2024Q3_rega/REG_A_ISSUER_INFO.tsv", tsv(
            ["ACCESSION_NUMBER", "STREET1", "CITY", "STATEORCOUNTRY"],
            [["0000000003-24-000001", "1 Road", "Boise", "ID"]]))


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.env = {**os.environ, "SERIESCHECK_DATA": str(cls.tmp / "data"),
                   "SERIESCHECK_DIST": str(cls.tmp / "dist"),
                   "SERIESCHECK_REVIEW": str(cls.tmp / "review")}
        raw = cls.tmp / "data" / "raw" / "formd"
        raw.mkdir(parents=True)
        make_zip(raw / "2024q2_d.zip")
        (cls.tmp / "data" / "raw" / "cf").mkdir()
        make_cf_zip(cls.tmp / "data" / "raw" / "cf" / "2024q3_cf.zip")
        (cls.tmp / "data" / "raw" / "rega").mkdir()
        make_rega_zip(cls.tmp / "data" / "raw" / "rega" / "2024q3_rega.zip")
        cls.run_mod("pipeline.load_formd")
        # Seed one SEC action naming the person and one of their issuers.
        from pipeline.fetch_actions import SCHEMA, save  # noqa: E402
        con = sqlite3.connect(cls.tmp / "data" / "state.db")
        con.executescript(SCHEMA)
        save(con, [{
            "action_id": "litigation:LR-99999", "kind": "litigation", "release_no": "LR-99999",
            "date": "2022-05-01", "respondents": "Quentin R. Testperson and Zephyr Widgets, Inc.",
            "url": "https://example.invalid/lr-99999", "file_number": "", "documents": "",
        }, {
            "action_id": "admin:33-99998", "kind": "admin", "release_no": "33-99998",
            "date": "2023-02-01", "respondents": "Examplefirm Securities LLC",
            "url": "https://example.invalid/33-99998.pdf", "file_number": "", "documents": "",
        }])
        con.commit()
        con.close()
        cls.run_mod("pipeline.resolve")
        cls.run_mod("pipeline.match")
        cls.run_mod("pipeline.match_recipients")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_mod(cls, mod, *args):
        res = subprocess.run([sys.executable, "-m", mod, *args], cwd=ROOT, env=cls.env,
                             capture_output=True, text=True)
        if res.returncode:
            raise AssertionError(f"{mod} failed:\n{res.stdout}\n{res.stderr}")
        return res.stdout

    def db(self):
        con = sqlite3.connect(self.tmp / "data" / "seriescheck.db")
        con.row_factory = sqlite3.Row
        return con

    def test_people_grouped_conservatively(self):
        rows = self.db().execute(
            "SELECT name, mi, n_filings, n_issuers FROM persons WHERE name LIKE 'Quentin%' ORDER BY n_filings DESC").fetchall()
        self.assertEqual(len(rows), 2, [dict(r) for r in rows])   # the LLC row is not a person
        self.assertEqual(rows[0]["mi"], "R")
        # Filings 1 and 2 share a street; filing 3 joins through city + middle initial.
        # Plus the Form C the same person signed for one of their issuers.
        self.assertEqual(rows[0]["n_filings"], 4)
        self.assertEqual(rows[1]["mi"], "M")

    def test_action_match_needs_corroboration(self):
        cands = self.db().execute("SELECT * FROM candidates").fetchall()
        by_mi = {self.db().execute("SELECT mi FROM persons WHERE person_id=?",
                                   (c["person_id"],)).fetchone()[0]: c for c in cands}
        self.assertEqual(by_mi["R"]["status"], "strong")
        self.assertNotIn("M", by_mi)   # conflicting middle initial is excluded
        queue = (self.tmp / "review" / "queue.jsonl").read_text()
        self.assertIn("LR-99999", queue)
        rq = [json.loads(x) for x in (self.tmp / "review" / "recipient_queue.jsonl").read_text().splitlines()]
        self.assertEqual([(r["recipient_key"], r["action_id"]) for r in rq], [("crd:123456", "admin:33-99998")])

    def test_site_builds_and_publishes_only_reviewed_links(self):
        out = self.run_mod("pipeline.build_site")
        stats = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(stats["reviewed_matches"], 0)
        dist = self.tmp / "dist"
        self.assertTrue((dist / "index.html").exists())
        self.assertTrue((dist / "search" / "index.json").exists())
        pages = list((dist / "p").glob("*/index.html"))
        self.assertEqual(len(pages), 1)   # only the 3-issuer person gets a page
        self.assertNotIn("LR-99999", pages[0].read_text())
        html = pages[0].read_text()
        self.assertIn("Named alongside", html)
        self.assertIn("Petra Coexample", html)
        self.assertIn("brokercheck.finra.org/firm/summary/123456", html)
        self.assertIn("Ivy Finderly", html)
        self.assertIn("no CRD listed", html)
        self.assertIn('property="og:image"', html)
        self.assertIn("Print this check", html)
        # Company search shards hold every issuer, keyed by the start of the name.
        co = json.loads((dist / "search" / "co" / "index.json").read_text())
        names = [e[0] for i in range(len(co)) for e in json.loads((dist / "search" / "co" / f"{i}.json").read_text())]
        self.assertIn("Zephyr Widgets Inc", names)
        self.assertIn("Orchard Fund LP", names)
        self.assertIn("Quarry Example Homes LLC", names)   # Reg A issuer
        self.assertIn("Form C crowdfunding", html)
        self.assertIn("Regulation Crowdfunding", html)
        self.assertIn("$1.2M", html)
        for f in ("feed.xml", "sitemap.xml", "robots.txt", "data/raised-after-an-action.csv", "data/reviewed-links.csv"):
            self.assertTrue((dist / f).exists(), f)
        self.assertIn("/p/", (dist / "sitemap.xml").read_text())

    def test_zz_old_person_ids_carry_over(self):
        """A decision saved under an id from a smaller data set still applies."""
        import hashlib
        old_pid = hashlib.sha1(b"0000000001-21-000002:101").hexdigest()[:12]
        dec = self.tmp / "review" / "decisions.jsonl"
        dec.write_text(json.dumps({"person_id": old_pid, "action_id": "litigation:LR-99999",
                                   "decision": "confirmed", "reason": "Test reason."}) + "\n")
        rdec = self.tmp / "review" / "recipient_decisions.jsonl"
        rdec.write_text(json.dumps({"recipient_key": "crd:123456", "action_id": "admin:33-99998",
                                    "decision": "confirmed", "reason": "Same firm and CRD."}) + "\n")
        try:
            stats = json.loads(self.run_mod("pipeline.build_site").strip().splitlines()[-1])
            self.assertEqual(stats["people_with_matches"], 1)
            page = next((self.tmp / "dist" / "p").glob("*/index.html")).read_text()
            self.assertIn("LR-99999", page)
            self.assertIn("33-99998", page)
            self.assertIn("Same firm and CRD.", page)
            dist = self.tmp / "dist"
            self.assertIn("LR-99999", (dist / "data" / "reviewed-links.csv").read_text())
            self.assertIn("Nimbus Gadgets Inc", (dist / "data" / "raised-after-an-action.csv").read_text())
            self.assertIn("<item>", (dist / "feed.xml").read_text())
            co = json.loads((dist / "search" / "co" / "index.json").read_text())
            flagged = [e for i in range(len(co)) for e in json.loads((dist / "search" / "co" / f"{i}.json").read_text())
                       if e[8]]
            self.assertTrue(flagged)
        finally:
            dec.unlink()
            rdec.unlink()


class DocumentTest(unittest.TestCase):
    def test_doc_links_prefer_case_documents(self):
        from pipeline.match import doc_links
        got = doc_links({"url": "https://example.invalid/lr-1", "documents":
                         "Exhibit|https://example.invalid/x.pdf\nSEC Complaint|https://example.invalid/comp1.pdf"})
        self.assertEqual(got[0], ("SEC Complaint", "https://example.invalid/comp1.pdf"))
        self.assertEqual(doc_links({"url": "https://example.invalid/33-1.pdf", "documents": ""})[0][0], "order")

    def test_focused_excerpts_prefer_issuer_mentions(self):
        from pipeline.match import focused_excerpts
        text = ("Testperson was born in 1970. " + "x " * 400 + "Testperson controlled Zephyr Widgets in Austin. "
                + "y " * 400 + "Testperson later moved.")
        got = focused_excerpts(text, "Testperson", ["Zephyr Widgets", "Austin"], width=120, limit=1)
        self.assertIn("Zephyr Widgets", got[0])


class TexasTest(unittest.TestCase):
    def test_parse_tx_listing(self):
        from pipeline.fetch_states import parse_tx
        html = ('<div class="views-row"><div><div class="news-date left">Aug 11<br/>2026</div>'
                '<h4><a href="/sites/default/files/2026-08/ENF-26-CDO-9999.pdf" rel="bookmark" target="_blank">'
                '<span>Order No. ENF-26-CDO-9999</span></a></h4>'
                '<div class="field field--name-field-description"><p>In the Matter of <strong>Examplecorp, LLC and '
                'Quentin R. Testperson aka Q Testperson</strong>: Emergency Cease and Desist Order</p></div></div>')
        rows = parse_tx(html)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["action_id"], "tx:ENF-26-CDO-9999")
        self.assertEqual(rows[0]["date"], "2026-08-11")
        self.assertEqual(rows[0]["respondents"], "Examplecorp, LLC and Quentin R. Testperson")
        self.assertTrue(rows[0]["url"].endswith("ENF-26-CDO-9999.pdf"))


class CaliforniaTest(unittest.TestCase):
    def test_load_rows_keeps_securities_and_never_fetches(self):
        import json, tempfile
        from pathlib import Path
        from pipeline import load_ca
        from pipeline.match import doc_links, release_text
        rows = [{"month": "October 2026", "pdf": "https://dfpi.ca.gov/wp-content/uploads/x.pdf", "section": "enforcement",
                 "subjects": ["Quentin R. Testperson", "Examplecorp LLC"], "places": ["Fresno, California"],
                 "action": "Desist and Refrain Order", "date": "2026-10-02",
                 "violations": "Unlawful Offer and Sale of Securities (Corporations Code Section 25110)",
                 "summary": "", "securities": True},
                {"month": "October 2026", "pdf": "https://dfpi.ca.gov/wp-content/uploads/x.pdf", "section": "enforcement",
                 "subjects": ["Some Escrow Inc."], "places": [], "action": "Order", "date": "2026-10-03",
                 "violations": "Unlawful Escrow Law Activity", "summary": "", "securities": False}]
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "ca.jsonl"
            src.write_text("\n".join(json.dumps(r) for r in rows))
            old = load_ca.SOURCE
            load_ca.SOURCE = src
            try:
                got = load_ca.load_rows()
                again = load_ca.load_rows()
            finally:
                load_ca.SOURCE = old
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["kind"], "ca")
        self.assertEqual(got[0]["action_id"], again[0]["action_id"])
        self.assertIn("Fresno, California", got[0]["_text"])
        self.assertEqual(doc_links(got[0]), [])

        class NoDb:
            def execute(self, *a):
                class R:
                    def fetchone(self):
                        return None
                return R()
        from pipeline import match
        match.FETCH_BUDGET["left"] = 5
        self.assertEqual(release_text(NoDb(), got[0]["action_id"], got[0]["url"]), "")
        self.assertEqual(match.FETCH_BUDGET["left"], 5)
        match.FETCH_BUDGET["left"] = 0


class DocEvidenceTest(unittest.TestCase):
    def test_name_only_lead_upgraded_from_documents(self):
        import json, sqlite3
        from collections import defaultdict
        from pipeline.match import doc_evidence_pass
        con = sqlite3.connect(":memory:")
        con.executescript("""CREATE TABLE doc_texts (action_id TEXT, url TEXT, label TEXT, text TEXT);
            CREATE TABLE candidates (person_id TEXT, action_id TEXT, party TEXT, status TEXT, evidence TEXT);""")
        con.execute("INSERT INTO doc_texts VALUES ('litigation:LR-1','u','complaint',"
                    "'Defendant Quentin Testperson, age 51, resides in Fresno, California. He controlled Nimbus Gadgets LLC.')")
        con.execute("INSERT INTO candidates VALUES ('p1','litigation:LR-1','Quentin Testperson','name_only','[]')")
        con.execute("INSERT INTO candidates VALUES ('p2','litigation:LR-1','Quentin Testperson','name_only','[]')")
        issuers = defaultdict(set, {"p1": {"NIMBUS GADGETS"}, "p2": {"OTHER THING"}})
        cities = defaultdict(set, {"p1": {"Fresno"}, "p2": {"Boise"}})
        states = defaultdict(set, {"p1": {"CA"}, "p2": {"ID"}})
        self.assertEqual(doc_evidence_pass(con, issuers, cities, states), 1)
        st, ev = con.execute("SELECT status, evidence FROM candidates WHERE person_id='p1'").fetchone()
        self.assertEqual(st, "review")
        types = {e["type"] for e in json.loads(ev)}
        self.assertEqual(types, {"doc_place", "doc_issuer", "doc_city"})
        self.assertEqual(con.execute("SELECT status FROM candidates WHERE person_id='p2'").fetchone()[0], "name_only")


class PartySplitTest(unittest.TestCase):
    def test_split(self):
        from pipeline.fetch_actions import split_parties
        got = split_parties("Jane Q. Sample; Douglas and Joshua Sample; Acme Holdings, LLC, Relief Defendant")
        names = [(n, e, c) for n, e, c in got]
        self.assertIn(("Jane Q. Sample", False, "clean"), names)
        self.assertIn(("Douglas Sample", False, "shared"), names)
        self.assertIn(("Acme Holdings LLC", True, "clean"), names)
        self.assertFalse(any("Relief" in n for n, _, _ in names))


if __name__ == "__main__":
    unittest.main()
