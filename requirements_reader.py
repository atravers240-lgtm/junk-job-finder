"""Pulls the rules that decide a bid (insurance, bonds, experience and so on) out of
a listing and the documents attached to it.

Every rule keeps the sentence it came from, so a person can check it. A rule that
isn't found is left out, never guessed.
"""
import html
import io
import logging
import re
import zipfile

import pypdf

logging.getLogger("pypdf").setLevel(logging.ERROR)

MAX_QUOTE = 260
FULL_PACKET_LENGTH = 6000  # shorter documents are usually just the public notice
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10}
MONEY = r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million)?"
NOT_NEEDED = re.compile(r"\b(no|not|waived?|without)\b[^.]{0,40}\b(required?|necessary|needed|deposit|bond|security)\b", re.I)

RULES = {
    "auto": r"\b(automobile|auto|motor vehicle|vehicle)\b[^.;]{0,30}\b(liability|insurance|coverage)",
    "workers_comp": r"\bworke?r[s'’]*\s*comp",
    "bid_deposit": r"\b(bid|proposal) (deposit|bond|security|guarant)",
    "bond": r"\b(performance|payment|surety)\b[\w\s,/&]{0,25}\bbonds?\b",
    "prevailing_wage": r"\bprevailing wages?",
    "visit": r"\bmandatory\b[^.]{0,30}\b(site|pre-?\s?(bid|proposal)|walk)|\b(site visit|walk-?through|pre-?\s?(bid|proposal) (meeting|conference))[^.]{0,40}\b(is|are) (mandatory|required)",
    "permit": r"\b(haul\w*|transport\w*)\s(permits?|licen[sc]es?)|\blicen[sc]ed\s(\w+\s)?haulers?",
    "reuse": r"\b(reuse|donat(e|ion|ions|ing))\b",
}
BIG_EQUIPMENT = re.compile(r"\b\d{2,3}[- ](cubic[- ])?(yard|yd\.?) (roll|trailer|container|dumpster|compactor|open)", re.I)
TRASH_ROUTE = re.compile(r"\bweekly curbside|\bsolid waste\b.*\bcollection|\bcollection\b.*\bsolid waste", re.I | re.S)
STATEWIDE = re.compile(r"\bstatewide\b", re.I)


# ---------- opening documents ----------

def read_document(data):
    """Text of a PDF, Word or text file, or an empty string if it can't be read."""
    try:
        if data[:4] == b"%PDF":
            return "\n".join(page.extract_text() or "" for page in pypdf.PdfReader(io.BytesIO(data)).pages)
        if data[:2] == b"PK":
            xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
            xml = re.sub(r"</w:p>", "\n\n", re.sub(r"<w:tab/>|<w:br/>|</w:tc>", " ", xml))
            return html.unescape(re.sub(r"<[^>]+>", "", xml))
    except Exception as error:  # a broken attachment must not stop the search
        print(f"    could not read an attachment: {error}")
    return ""


def split_sentences(text):
    text = re.sub(r"[ \t]+", " ", text)
    pieces = []
    for block in re.split(r"\n\s*\n", text):
        block = " ".join(block.split())
        pieces += re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"“•])", block)
    return [p for p in pieces if len(p) > 5]


# ---------- finding rules ----------

def shorten(sentence, around):
    if len(sentence) <= MAX_QUOTE:
        return sentence
    start = max(0, min(around - 60, len(sentence) - MAX_QUOTE))
    cut = sentence[start:start + MAX_QUOTE]
    return ("..." if start else "") + cut.strip() + ("..." if start + MAX_QUOTE < len(sentence) else "")


def money(match):
    value = float(match.group(1).replace(",", ""))
    return int(value * 1_000_000) if match.group(2) else int(value)


def find_liability(sentences):
    """The liability cover asked for, with its amount when one is given."""
    plain = None
    for i, sentence in enumerate(sentences):
        match = re.search(r"\bliability\b", sentence, re.I)
        if not match or not re.search(r"insur|coverage|policy|limit", sentence, re.I):
            continue
        plain = plain or {"quote": shorten(sentence, match.start())}
        # The amount is often in the next sentence.
        for text in (sentence, *sentences[i + 1:i + 2]):
            for amount in re.finditer(MONEY, text, re.I):
                if money(amount) >= 100_000:
                    return {"quote": shorten(text, amount.start()), "amount": money(amount)}
    return plain


def find_experience(sentences):
    mention = None
    for sentence in sentences:
        years = re.search(r"\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\b\s*(?:\(\d+\)\s*)?\+?\s*(?:or more\s*)?"
                          r"(?:consecutive |full )?years?\b[’']?[^.;]{0,60}\bexperience", sentence, re.I) \
            or re.search(r"\bexperience\b[^.;]{0,60}?\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\b\s*(?:\(\d+\)\s*)?years?\b",
                         sentence, re.I) \
            or re.search(r"\bin business\b[^.;]{0,40}?\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\b\s*(?:\(\d+\)\s*)?years?\b",
                         sentence, re.I)
        if years:
            word = years.group(1).lower()
            return {"quote": shorten(sentence, years.start()), "years": NUMBER_WORDS.get(word) or int(word)}
        match = re.search(r"\b(demonstrated|qualified and experienced|relevant|prior|previous|similar)\b[^.;]{0,30}\bexperience"
                          r"|\bexperienced\b|\b(evaluat|select|criteria|qualif)\w*[^.;]{0,120}\bexperience", sentence, re.I)
        if match and not mention:
            mention = {"quote": shorten(sentence, match.start())}
    return mention


def find_value(sentences):
    for sentence in sentences:
        match = re.search(r"\b(estimated|anticipated|total|maximum|not[- ]to[- ]exceed)\b[^.$]{0,40}\b(value|cost|budget|amount|price)\b[^.$]{0,40}"
                          + MONEY, sentence, re.I)
        if match:
            amount = re.search(MONEY, sentence[match.start():], re.I)
            if money(amount) >= 500:
                return {"quote": shorten(sentence, match.start()), "amount": money(amount)}
    return None


def find_rules(title, listing, documents=()):
    """{rule: {"quote", "from", ...}} from the listing first, then each (name, text) document."""
    found = {}

    def keep(name, rule, source):
        if rule and (name not in found or ("amount" in rule and "amount" not in found[name])
                     or ("years" in rule and "years" not in found[name])):
            found[name] = {**rule, "from": source}

    for source, text in (("Listing", f"{title}\n\n{listing}"), *documents):
        sentences = split_sentences(text)
        keep("liability", find_liability(sentences), source)
        keep("experience", find_experience(sentences), source)
        keep("value", find_value(sentences), source)
        for name, pattern in RULES.items():
            for sentence in sentences:
                match = re.search(pattern, sentence, re.I)
                if match and not (name in ("bid_deposit", "bond") and NOT_NEEDED.search(sentence)):
                    keep(name, {"quote": shorten(sentence, match.start())}, source)
                    break
        for sentence in sentences:
            match = BIG_EQUIPMENT.search(sentence)
            if match:
                keep("big_equipment", {"quote": shorten(sentence, match.start())}, source)
                break
    # A trash route or statewide contract shows in the title or listing. Packets mention both too loosely.
    route = TRASH_ROUTE.search(f"{title}\n{listing}")
    if route:
        keep("trash_route", {"quote": title}, "Listing")
    if STATEWIDE.search(f"{title}\n{listing}"):
        keep("statewide", {"quote": "Posted as a statewide contract"}, "Listing")
    return found


def packet_status(documents):
    """"full" when a document long enough to hold the terms was read, else "notice" or "none"."""
    longest = max((len(text) for _, text in documents), default=0)
    if longest >= FULL_PACKET_LENGTH and any(re.search(r"\binsur", text, re.I) for _, text in documents):
        return "full"
    return "notice" if longest else "none"
