import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

import job_finder as jf

NOW = datetime(2026, 12, 23, 17, 0, tzinfo=jf.EASTERN)
TOWNS = jf.load_towns()

LISTING = """<table><tr>
<td class="t-head-01">Type Code:</td><td>SS - Statewide Solicitation</td>
<td class="t-head-01">Info Contact:</td><td>buyer@example.gov</td></tr>
<tr><td class="t-head-01">Bulletin Desc:</td><td>Rubbish removal at a rec facility in Quincy Mass.</td></tr>
<tr><td class="t-head-01">Ship-to Address:</td>
<td>Pat Example<br>1 High Street<br>Dedham,  MA 02026<br>US<br>Email: office@example.gov<br>Phone: (555) 555-0100</td>
</tr></table>"""


class Wanted(unittest.TestCase):
    def test_keeps_removal_jobs(self):
        for title in ["Junk Removal", "Bulky Item Diversion Program", "Vacant unit cleanouts", "Clean-out of attic",
                      "Rubbish Removal Services", "Removal and disposal of office furniture",
                      "Disposal of non-hazardous waste, hauling"]:
            self.assertTrue(jf.is_wanted(title), title)

    def test_drops_other_work(self):
        for title in ["Snow plowing and hauling", "Sludge hauling", "Purchase of trash bags", "New refuse truck",
                      "Landfill debris cover", "Roof repair", "Hazardous waste disposal"]:
            self.assertFalse(jf.is_wanted(title), title)

    def test_trash_code_rescues_vague_title_but_not_unwanted_work(self):
        self.assertTrue(jf.is_wanted("HEALTH- 122826-1100", has_trash_code=True))
        self.assertFalse(jf.is_wanted("Sludge Removal Services", has_trash_code=True))


class Fit(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(jf.judge_fit("Bulky Item Program", "")[0], "Good match")
        self.assertEqual(jf.judge_fit("Rubbish Removal", "")[0], "Worth a look")
        self.assertEqual(jf.judge_fit("Debris disposal", "provide 2- 100-yard trailers")[0], "Probably too big")
        self.assertEqual(jf.judge_fit("Solid Waste and Recycling Collection", "")[0], "Probably too big")


class Towns(unittest.TestCase):
    def test_buyer_town(self):
        self.assertEqual(jf.locate("Town of Bedford", "", "", TOWNS), "Bedford")
        self.assertEqual(jf.locate("Woburn Housing Authority", "", "", TOWNS), "Woburn")

    def test_longer_name_wins(self):
        self.assertEqual(jf.find_town("Town of East Bridgewater", TOWNS), "East Bridgewater")

    def test_outside_town_is_skipped_even_if_text_names_a_local_one(self):
        self.assertIsNone(jf.locate("City of Attleboro", "ads run in Boston", "Boston", TOWNS))

    def test_lookalikes(self):
        self.assertIsNone(jf.find_town("Town of New Salem", TOWNS))
        self.assertIsNone(jf.find_town("12 Lincoln Street", TOWNS))
        self.assertIsNone(jf.find_town("reading the packet", TOWNS))

    def test_job_site_beats_office(self):
        self.assertEqual(jf.locate("County of Norfolk", "facility in Quincy Mass.", "Dedham", TOWNS), "Quincy")

    def test_office_is_flagged(self):
        self.assertIn("check where", jf.locate("State Agency", "", "Boston", TOWNS))
        self.assertIsNone(jf.locate("State Agency", "", "Worcester", TOWNS))


class Commbuys(unittest.TestCase):
    def test_listing_page(self):
        listing = jf.parse_commbuys_listing(LISTING)
        self.assertEqual(listing["office_city"], "Dedham")
        self.assertEqual(listing["contact"], "buyer@example.gov, office@example.gov, (555) 555-0100")
        self.assertTrue(listing["statewide"])
        self.assertIn("Quincy", listing["summary"])

    def test_changed_layouts_are_reported(self):
        with self.assertRaises(jf.SiteChanged):
            jf.parse_commbuys_listing("<p>Down for maintenance</p>")
        with self.assertRaises(jf.SiteChanged):
            jf.parse_commbuys_csv('"A","B"\n"1","2"\n')

    def test_date(self):
        self.assertEqual(jf.parse_commbuys_date("01/07/2027 10:00 AM"),
                         datetime(2027, 1, 7, 10, tzinfo=jf.EASTERN))
        self.assertIsNone(jf.parse_commbuys_date(""))


class Sam(unittest.TestCase):
    def notice(self, code="k", due="2027-01-05T19:00:00+00:00"):
        return {"type": {"code": code}, "responseDate": due, "isCanceled": False}

    def test_open(self):
        self.assertTrue(jf.sam_is_open(self.notice(), NOW))
        self.assertTrue(jf.sam_is_open(self.notice(due=None), NOW))

    def test_not_open(self):
        self.assertFalse(jf.sam_is_open(self.notice(code="a"), NOW))
        self.assertFalse(jf.sam_is_open(self.notice(due="2026-12-18T17:00:00+00:00"), NOW))

    def test_deadline_is_shown_in_eastern_time(self):
        self.assertEqual(jf.parse_sam_date("2027-01-05T19:00:00+00:00").hour, 14)

    def test_codes(self):
        self.assertTrue(jf.has_trash_code({"naics": [{"code": ["562111"]}]}))
        self.assertTrue(jf.has_trash_code({"classificationCode": "S205"}))
        self.assertFalse(jf.has_trash_code({"naics": [{"code": ["238160"]}], "classificationCode": "Z2AA"}))

    def test_town(self):
        place = {"placeOfPerformance": {"city": {"name": "BEDFORD"}}}
        self.assertEqual(jf.sam_town(place, "", TOWNS), "Bedford")
        self.assertIsNone(jf.sam_town({"placeOfPerformance": {"city": {"name": "Chicopee"}}}, "", TOWNS))


class Spreadsheet(unittest.TestCase):
    def test_order_links_and_no_formulas(self):
        def job(title, fit, days):
            return jf.Job(title, "Buyer", "Boston", NOW + timedelta(days=days), "Open for bids",
                          "COMMBUYS", "https://example.gov/1", fit=fit)
        jobs = jf.sort_jobs([job("late", "Good match", 9), job("big", "Probably too big", 1), job("=1+1", "Good match", 2)])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "jobs.xlsx"
            jf.save_spreadsheet(jobs, ["note"], path, NOW)
            sheet = load_workbook(path)["Jobs"]
        self.assertEqual([sheet.cell(r, 2).value for r in (2, 3, 4)], ["=1+1", "late", "big"])
        self.assertEqual(sheet["B2"].data_type, "s")
        self.assertEqual(sheet["B2"].hyperlink.target, "https://example.gov/1")
        self.assertEqual(sheet["E2"].value, 2)


class PageData(unittest.TestCase):
    def run_main(self, path, commbuys, sam):
        with (patch("sys.argv", ["job_finder.py", "--page", str(path)]), redirect_stdout(io.StringIO()),
              patch.object(jf, "search_commbuys", **commbuys), patch.object(jf, "search_sam", **sam)):
            return jf.main()

    def test_saves_jobs(self):
        job = jf.Job("Junk", "Buyer", "Boston", NOW, "Open for bids", "COMMBUYS", "https://example.gov", fit="Good match")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "jobs.json"
            code = self.run_main(path, {"return_value": ([job], 10, 0)}, {"return_value": ([], 5, 0)})
            data = json.loads(path.read_text())
        self.assertEqual((code, data["listings_checked"], len(data["jobs"])), (0, 15, 1))
        self.assertEqual(data["jobs"][0]["due"], "2026-12-23T17:00:00-05:00")

    def test_failed_search_keeps_the_old_page(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "jobs.json"
            path.write_text("old")
            code = self.run_main(path, {"return_value": ([], 10, 0)}, {"side_effect": jf.SiteChanged("x")})
            self.assertEqual((code, path.read_text()), (1, "old"))


if __name__ == "__main__":
    unittest.main()
