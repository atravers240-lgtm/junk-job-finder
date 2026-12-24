"""Junk removal job finder: open government jobs around Boston, in one spreadsheet.

    python job_finder.py
    python job_finder.py --out my-jobs.xlsx
    python job_finder.py --all-areas
    python job_finder.py --page docs/jobs.json   (refreshes the web page's data)

It checks two public bid sites:

    COMMBUYS   Massachusetts state, city and town jobs
    SAM.gov    federal jobs in Massachusetts

It keeps open junk removal, cleanout, hauling and trash jobs in the towns listed
in towns.txt. The "Fit" column is a rough guess from the wording of the listing,
so read the full listing before you bid.
"""
import argparse
import csv
import io
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from requirements_reader import find_rules, packet_status, read_document

COMMBUYS_SEARCH = "https://www.commbuys.com/bso/view/search/external/advancedSearchBid.xhtml"
COMMBUYS_DOWNLOAD = "https://www.commbuys.com/bso/external/bidDetail.sda"
COMMBUYS_LISTING = "https://www.commbuys.com/bso/external/bidDetail.sda?docId={id}&external=true"
SAM_SEARCH = "https://sam.gov/api/prod/sgs/v1/search/"
SAM_DETAIL = "https://sam.gov/api/prod/opps/v2/opportunities/{id}"
SAM_LISTING = "https://sam.gov/opp/{id}/view"

EASTERN = ZoneInfo("America/New_York")
TOWNS_FILE = Path(__file__).with_name("towns.txt")
PAUSE_SECONDS = 0.3  # wait between requests, to go easy on the sites
MAX_ATTACHMENTS = 8  # per listing
MAX_ATTACHMENT_BYTES = 15_000_000

# Buyers also label jobs with standard codes. These catch vaguely titled listings.
COMMBUYS_TRASH_CLASS = "76-12"  # refuse disposal and treatment
SAM_TRASH_INDUSTRIES = {"562111", "562119"}  # solid waste and other waste collection
SAM_TRASH_SERVICE = "S205"  # trash and garbage collection
SAM_OPEN_TYPES = {  # leaves out award notices and general announcements
    "o": "Open for bids",
    "k": "Open for bids",
    "p": "Coming soon",
    "r": "Asking who is interested",
}

WANTED = re.compile(
    r"\bjunk|\brubbish|\btrash|\bgarbage|\brefuse\b|\bbulky\b|\bclean[- ]?outs?\b|\bdebris"
    r"|\bhaul(ing|er|ers|age)?\b|\bdumpsters?\b|\bsolid waste"
    r"|\bwaste (removal|collection|disposal|hauling)"
    r"|\bfurniture (removal|disposal)|\b(removal|disposal) of [\w\s,&]*(furniture|contents|surplus)",
    re.I,
)
UNWANTED = re.compile(
    r"\bsnow\b|\bsludge|\bwastewater|\bsewer|\bseptic|\bhazardous|\basbestos|\bbiohazard"
    r"|\bmedical waste|\blandfill|\bcatch basin"
    r"|\b(trash|refuse|garbage|packer|rubbish) (trucks?|bags?|barrels?|cans?|carts?|liners?|compactors?|receptacles?)",
    re.I,
)
NOT_UNWANTED = re.compile(r"\bnon-?\s?hazardous", re.I)
NOTICE_ONLY = re.compile(r"\bnotice of intent|\bNOI\b|\bannouncement only", re.I)
GOOD_FIT = re.compile(
    r"\bjunk|\bbulky\b|\bclean[- ]?outs?\b|\bfurniture (removal|disposal)"
    r"|\b(removal|disposal) of [\w\s,&]*(furniture|contents|surplus)", re.I
)
TOO_BIG = [
    (re.compile(r"\bweekly curbside|\bsolid waste\b.*\bcollection|\bcollection\b.*\bsolid waste", re.I | re.S),
     "Looks like a regular town-wide trash route"),
    (re.compile(r"\b\d{2,3}[- ](cubic[- ])?yard (trailer|container|dumpster|roll)", re.I),
     "Asks for large trailers or containers"),
    (re.compile(r"\bstatewide\b", re.I), "Covers the whole state"),
]
FIT_ORDER = ["Good match", "Worth a look", "Probably too big"]


class SiteChanged(Exception):
    """A bid site answered, but not in the form this script expects."""


@dataclass
class Job:
    title: str
    buyer: str
    town: str
    due: datetime | None
    status: str
    source: str
    link: str
    contact: str = ""
    details: str = ""
    fit: str = ""
    why: str = ""
    rules: dict = field(default_factory=dict)  # what requirements_reader found
    packet: str = "none"  # "full", "notice" or "none": how much of the bid packet was read
    set_aside: str = ""  # federal code, when only some businesses may bid


# ---------- deciding what to keep ----------

def is_wanted(title, has_trash_code=False):
    """Is this a removal job? A trash code from the buyer counts even if the title is vague."""
    if UNWANTED.search(NOT_UNWANTED.sub("", title)):
        return False
    return has_trash_code or bool(WANTED.search(title))


def judge_fit(title, details):
    """Rough guess at whether a small junk removal crew could do the job, and why."""
    text = f"{title}\n{details}"
    for pattern, reason in TOO_BIG:
        if pattern.search(text):
            return "Probably too big", reason
    match = GOOD_FIT.search(text)
    if match:
        return "Good match", f'Mentions "{match.group(0).lower()}"'
    return "Worth a look", "Trash or hauling job, size not clear from the listing"


def load_towns(path=TOWNS_FILE):
    lines = (line.split("#")[0].strip() for line in Path(path).read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line]


def find_town(text, towns):
    """First listed town named in the text, ignoring street names and places like New Salem."""
    names = "|".join(re.escape(t) for t in sorted(towns, key=len, reverse=True))
    pattern = rf"(?<!New )\b({names})\b(?!\s+(Street|St|Road|Rd|Avenue|Ave|Highway|Hwy|Drive|Lane)\b)"
    match = re.search(pattern, text)
    return match.group(1) if match else None


def locate(buyer, details, office_city, towns):
    """Where the job is, or None if it is outside the area."""
    town = find_town(buyer, towns)
    if town:
        return town
    if re.match(r"(Town|City) of ", buyer, re.I):
        return None
    town = find_town(details, towns)
    if town:
        return town
    if find_town(office_city, towns) == office_city and office_city:
        return f"{office_city} (buyer's office, check where the work is)"
    return None


# ---------- COMMBUYS ----------

def parse_commbuys_csv(text):
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if rows and not {"Bid Solicitation #", "Organization Name", "Description",
                     "Bid Opening Date", "Status"} <= rows[0].keys():
        raise SiteChanged("the COMMBUYS download has different columns")
    return rows


def parse_commbuys_date(text):
    try:
        return datetime.strptime(text.strip(), "%m/%d/%Y %I:%M %p").replace(tzinfo=EASTERN)
    except ValueError:
        return None


def parse_commbuys_listing(html):
    """Pull the summary, contact and office city out of a listing page."""
    soup = BeautifulSoup(html, "html.parser")
    fields = {}
    for label in soup.select("td.t-head-01"):
        value = label.find_next_sibling("td")
        name = " ".join(label.get_text(" ").split()).rstrip(" :")
        if value and name not in fields:
            fields[name] = " ".join(value.get_text(" ").split())
    if "Ship-to Address" not in fields:
        raise SiteChanged("a COMMBUYS listing page has a different layout")
    address = fields["Ship-to Address"]
    email = re.search(r"Email: (\S+)", address)
    phone = re.search(r"Phone: (\([\d]+\) [\d-]+(?: Ext\. \d+)?)", address)
    contact = [fields.get("Info Contact", "")]
    if email and email.group(1).lower() not in contact[0].lower():
        contact.append(email.group(1))
    if phone:
        contact.append(phone.group(1))
    label = next((td for td in soup.select("td.t-head-01") if "Ship-to Address" in td.get_text()), None)
    lines = list(label.find_next_sibling("td").stripped_strings)
    city = next((m.group(1) for line in lines
                 if (m := re.match(r"(.+?),\s+MA\s+\d{5}", line))), "")
    return {
        "summary": fields.get("Bulletin Desc", ""),
        "contact": ", ".join(c for c in contact if c),
        "office_city": city.title(),
        "statewide": fields.get("Type Code", "").startswith("SS - "),
    }


class Commbuys:
    """Works the public search page the way a browser does: load it, search, press "Export to CSV"."""

    def __init__(self, session):
        self.session = session
        response = session.get(COMMBUYS_SEARCH, params={"openBids": "true"}, timeout=90)
        response.raise_for_status()
        self.csrf = self._find(r'name="_csrf" value="([^"]+)"', response.text)
        self.view = self._find(r'ViewState:\d+" value="([^"]+)"', response.text)
        self.csv_button = self._find_csv_button(response.text)

    @staticmethod
    def _find(pattern, text):
        match = re.search(pattern, text)
        if not match:
            raise SiteChanged("the COMMBUYS search page has a different layout")
        return match.group(1)

    def _find_csv_button(self, text):
        return self._find(r"""title="Export to CSV File" onclick="[^"]*?\{'([^']+)'""", text)

    def download(self):
        """All rows of the current search."""
        response = self.session.post(COMMBUYS_SEARCH, timeout=120, data={
            "bidSearchResultsForm": "bidSearchResultsForm",
            "_csrf": self.csrf,
            "javax.faces.ViewState": self.view,
            self.csv_button: self.csv_button,
        })
        response.raise_for_status()
        if "csv" not in response.headers.get("Content-Type", ""):
            raise SiteChanged("COMMBUYS did not return a spreadsheet")
        return parse_commbuys_csv(response.content.decode("utf-8-sig"))

    def search_class(self, class_id):
        """Rows for one type of work, using the site's own category filter."""
        response = self.session.post(
            COMMBUYS_SEARCH, params={"openBids": "true"}, timeout=90,
            headers={"Faces-Request": "partial/ajax", "X-Requested-With": "XMLHttpRequest"},
            data={
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": "bidSearchForm:btnBidSearch",
                "javax.faces.partial.execute": "@all",
                "javax.faces.partial.render": "advSearchResults",
                "bidSearchForm:btnBidSearch": "bidSearchForm:btnBidSearch",
                "bidSearchForm": "bidSearchForm",
                "_csrf": self.csrf,
                "openBids": "true",
                "javax.faces.ViewState": self.view,
                "bidSearchForm:classId": class_id,
            })
        response.raise_for_status()
        if "0-0 of 0" in response.text:
            return []
        self.csv_button = self._find_csv_button(response.text)
        view = re.search(r'ViewState:\d+"><!\[CDATA\[([^\]]+)', response.text)
        if view:
            self.view = view.group(1)
        return self.download()


def fetch_attachments(session, html):
    """(name, text) of each file attached to a listing. A file that fails is skipped."""
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form", id="bidDetail")
    if not form:
        return []
    hidden = {i["name"]: i.get("value", "") for i in form.find_all("input", type="hidden") if i.get("name")}
    documents = []
    for link in soup.select('a[href*="downloadFile("]')[:MAX_ATTACHMENTS]:
        number = re.search(r"downloadFile\(\D*(\d+)", link["href"])
        if not number:
            continue
        time.sleep(PAUSE_SECONDS)
        name = " ".join(link.get_text(" ").split())
        try:
            response = session.post(COMMBUYS_DOWNLOAD, timeout=120, stream=True, data={
                **hidden, "mode": "download", "downloadFileNbr": number.group(1)})
            response.raise_for_status()
            data = b""
            for chunk in response.iter_content(1 << 16):
                data += chunk
                if len(data) > MAX_ATTACHMENT_BYTES:
                    raise requests.RequestException("file is too large")
        except requests.RequestException as error:
            print(f"    skipped the attachment {name}: {error}")
            continue
        documents.append((name, read_document(data)))
    return documents


def search_commbuys(session, towns, now, all_areas=False):
    site = Commbuys(session)
    everything = site.download()
    if not everything:
        raise SiteChanged("COMMBUYS returned no listings at all")
    trash = site.search_class(COMMBUYS_TRASH_CLASS)
    if len(trash) >= len(everything):
        raise SiteChanged("the COMMBUYS category filter is not working")
    trash_ids = {row["Bid Solicitation #"] for row in trash}

    jobs, outside = [], 0
    for row in everything:
        bid_id, title = row["Bid Solicitation #"], " ".join(row["Description"].split())
        due = parse_commbuys_date(row["Bid Opening Date"])
        if row["Status"] != "Sent" or (due and due < now):  # "Sent" means open for bids
            continue
        if not is_wanted(title, bid_id in trash_ids):
            continue
        time.sleep(PAUSE_SECONDS)
        link = COMMBUYS_LISTING.format(id=bid_id)
        response = session.get(link, timeout=60)
        response.raise_for_status()
        listing = parse_commbuys_listing(response.text)
        buyer = " ".join(row["Organization Name"].split())
        town = locate(buyer, f"{title}\n{listing['summary']}", listing["office_city"], towns)
        if not town:
            if not all_areas:
                outside += 1
                continue
            town = listing["office_city"]
        notes = listing["summary"] + ("\nStatewide" if listing["statewide"] else "")
        fit, why = judge_fit(title, notes)
        status = "Coming soon" if NOTICE_ONLY.search(title) else "Open for bids"
        documents = fetch_attachments(session, response.text)
        jobs.append(Job(title, buyer, town, due, status, "COMMBUYS", link,
                        listing["contact"], listing["summary"], fit, why,
                        find_rules(title, notes, documents), packet_status(documents)))
    return jobs, len(everything), outside


# ---------- SAM.gov ----------

def parse_sam_date(text):
    return datetime.fromisoformat(text).astimezone(EASTERN) if text else None


def sam_is_open(notice, now):
    due = parse_sam_date(notice.get("responseDate"))
    return (notice["type"]["code"] in SAM_OPEN_TYPES
            and not notice.get("isCanceled")
            and (due is None or due > now))


def has_trash_code(data):
    industries = {code for entry in data.get("naics") or [] for code in entry.get("code") or []}
    return bool(industries & SAM_TRASH_INDUSTRIES) or data.get("classificationCode") == SAM_TRASH_SERVICE


def sam_town(data, details, towns):
    city = (((data.get("placeOfPerformance") or {}).get("city") or {}).get("name") or "").title()
    if city:
        return find_town(city, towns)
    return find_town(details, towns) or "Massachusetts (check where the work is)"


def search_sam(session, towns, now, all_areas=False):
    notices, page = [], 0
    while True:
        response = session.get(SAM_SEARCH, timeout=60, params={
            "index": "opp", "mode": "search", "responseType": "json", "is_active": "true",
            "pop_state": "MA", "sort": "-modifiedDate", "size": 100, "page": page,
        })
        response.raise_for_status()
        data = response.json()
        notices += data.get("_embedded", {}).get("results", [])
        page += 1
        if page >= data["page"]["totalPages"]:
            break
        time.sleep(PAUSE_SECONDS)
    if not notices:
        raise SiteChanged("SAM.gov returned no listings at all")

    jobs, outside = [], 0
    for notice in notices:
        if not sam_is_open(notice, now):
            continue
        time.sleep(PAUSE_SECONDS)
        response = session.get(SAM_DETAIL.format(id=notice["_id"]), timeout=60)
        response.raise_for_status()
        listing = response.json()
        data = listing["data2"]
        title = notice["title"]
        if not is_wanted(title, has_trash_code(data)):
            continue
        body = " ".join(part.get("body") or "" for part in listing.get("description") or [])
        details = " ".join(BeautifulSoup(body, "html.parser").get_text(" ").split())
        town = sam_town(data, details, towns)
        if not town:
            if not all_areas:
                outside += 1
                continue
            town = data["placeOfPerformance"]["city"]["name"].title()
        people = data.get("pointOfContact") or [{}]
        contact = ", ".join(v for v in (people[0].get(k) for k in ("fullName", "email", "phone")) if v)
        fit, why = judge_fit(title, details)
        buyer = " / ".join(o["name"] for o in notice["organizationHierarchy"][:2])
        jobs.append(Job(title, buyer, town, parse_sam_date(notice.get("responseDate")),
                        SAM_OPEN_TYPES[notice["type"]["code"]], "SAM.gov",
                        SAM_LISTING.format(id=notice["_id"]), contact, details, fit, why,
                        find_rules(title, details),
                        set_aside=(data.get("solicitation") or {}).get("setAside") or ""))
    return jobs, len(notices), outside


# ---------- saving ----------

COLUMNS = [("Fit", 17), ("Job", 50), ("Town", 22), ("Due", 21), ("Days left", 10), ("Buyer", 28),
           ("Why this fit", 32), ("Rules found", 34), ("Contact", 34), ("Details", 70), ("Status", 16), ("Source", 12)]
FIT_COLORS = {"Good match": "C6E7CE", "Worth a look": "FFF0C2", "Probably too big": "E6E6E6"}


RULE_NAMES = {
    "liability": "Liability insurance", "auto": "Vehicle insurance", "workers_comp": "Workers' comp",
    "experience": "Experience", "bid_deposit": "Bid deposit", "bond": "Performance or payment bond",
    "prevailing_wage": "Prevailing wage", "visit": "Required site visit", "permit": "Hauling permit",
    "reuse": "Reuse or donation", "big_equipment": "Large containers", "value": "Contract value",
}


def describe_rules(rules):
    """The rules as short text for the spreadsheet."""
    parts = []
    for key, name in RULE_NAMES.items():
        if key in rules:
            amount, years = rules[key].get("amount"), rules[key].get("years")
            parts.append(name + (f" ${amount:,}" if amount else "") + (f" ({years} years)" if years else ""))
    return ", ".join(parts) or "None found, read the packet"


def sort_jobs(jobs):
    last = datetime.max.replace(tzinfo=EASTERN)
    return sorted(jobs, key=lambda j: (FIT_ORDER.index(j.fit), j.due or last))


def save_spreadsheet(jobs, notes, path, now):
    book = Workbook()
    sheet = book.active
    sheet.title = "Jobs"
    sheet.append([name for name, _ in COLUMNS])
    for i, (_, width) in enumerate(COLUMNS, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
        sheet.cell(1, i).font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        sheet.cell(1, i).fill = PatternFill("solid", fgColor="1F4E5F")
    for row, job in enumerate(jobs, 2):
        due = job.due.replace(tzinfo=None) if job.due else "Not given"
        days = (job.due.date() - now.date()).days if job.due else ""
        details = job.details if len(job.details) <= 500 else job.details[:500].rstrip() + "..."
        values = [job.fit, job.title, job.town, due, days, job.buyer, job.why,
                  describe_rules(job.rules), job.contact, details, job.status, job.source]
        for column, value in enumerate(values, 1):
            cell = sheet.cell(row, column, value)
            if isinstance(value, str):
                cell.data_type = "s"  # never let listing text run as a formula
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.cell(row, 1).fill = PatternFill("solid", fgColor=FIT_COLORS[job.fit])
        sheet.cell(row, 2).hyperlink = job.link
        sheet.cell(row, 2).font = Font(name="Calibri", size=11, color="0563C1", underline="single")
        sheet.cell(row, 4).number_format = "mmm d, yyyy h:mm AM/PM"
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    about = book.create_sheet("About this search")
    about.column_dimensions["A"].width = 100
    for note in notes:
        about.append([note])
    book.save(path)


def save_page_data(jobs, checked, path, now):
    """Write the file the web page reads."""
    data = {
        "checked_at": now.isoformat(timespec="minutes"),
        "listings_checked": checked,
        "jobs": [{
            "title": job.title, "buyer": job.buyer, "town": job.town,
            "due": job.due.isoformat() if job.due else None,
            "status": job.status, "source": job.source, "link": job.link,
            "contact": job.contact, "details": job.details[:600], "fit": job.fit, "why": job.why,
            "rules": job.rules, "packet": job.packet, "set_aside": job.set_aside,
        } for job in jobs],
    }
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Find open junk removal jobs around Boston.")
    parser.add_argument("--out", help="spreadsheet to write (default: jobs-<today>.xlsx)")
    parser.add_argument("--all-areas", action="store_true", help="keep jobs anywhere in Massachusetts")
    parser.add_argument("--page", metavar="FILE", help="write the web page's data here instead of a spreadsheet")
    args = parser.parse_args()

    now = datetime.now(EASTERN)
    towns = load_towns()
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0 (compatible; junk-job-finder/1.0)"

    jobs, failed, total = [], False, 0
    notes = [f"Searched {now:%B %d, %Y at %I:%M %p} Eastern time"]
    for name, search in [("COMMBUYS", search_commbuys), ("SAM.gov", search_sam)]:
        print(f"Searching {name}...")
        try:
            found, checked, outside = search(session, towns, now, args.all_areas)
        except (requests.RequestException, SiteChanged) as error:
            failed = True
            note = f"{name}: SEARCH FAILED, so its jobs are missing. {error}"
        else:
            jobs += found
            total += checked
            note = f"{name}: checked {checked} listings, kept {len(found)}, skipped {outside} outside the area"
        notes.append(note)
        print("  " + note)

    jobs = sort_jobs(jobs)
    if args.page:
        if failed:
            print("Left the page as it was, because a search failed.")
            return 1
        save_page_data(jobs, total, args.page, now)
        print(f"Saved {len(jobs)} jobs to {args.page}")
        return 0
    path = args.out or f"jobs-{now:%Y-%m-%d}.xlsx"
    notes.append("Fit is a rough guess from the listing's wording. Read the full listing before bidding.")
    save_spreadsheet(jobs, notes, path, now)
    print()
    for job in jobs:
        due = f"{job.due:%b %d, %I:%M %p}" if job.due else "no date"
        print(f"{job.fit:<17} due {due:<17} {job.town}: {job.title}")
    print(f"\nSaved {len(jobs)} jobs to {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
