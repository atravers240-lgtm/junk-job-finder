import io
import unittest
import zipfile

import requirements_reader as rr


def rules(text, title="Cleanout", listing=""):
    return rr.find_rules(title, listing, [("Packet", text)])


class Rules(unittest.TestCase):
    def test_liability_amount(self):
        for text in ["General liability insurance of at least $1,000,000 per occurrence is required.",
                     "Carry commercial liability coverage. Limits shall be $1 million per occurrence.",
                     "Bidders carry liability insurance with a limit of $1,000,000.00 per claim."]:
            self.assertEqual(rules(text)["liability"]["amount"], 1_000_000, text)

    def test_liability_without_amount_or_insurance(self):
        self.assertNotIn("amount", rules("Proof of liability insurance is required.")["liability"])
        self.assertNotIn("liability", rules("The Town accepts no liability for late bids."))

    def test_experience(self):
        for text, years in [("Bidders must have at least five (5) years of experience in hauling.", 5),
                            ("A minimum of 3 years' experience is required.", 3),
                            ("Experience of not less than two years in similar work.", 2),
                            ("The company must have been in business for at least 10 years.", 10)]:
            self.assertEqual(rules(text)["experience"]["years"], years, text)
        self.assertNotIn("years", rules("Seeking a contractor with demonstrated experience.")["experience"])

    def test_contract_length_is_not_experience(self):
        self.assertNotIn("experience", rules("The contract runs for three years with two options."))

    def test_other_rules(self):
        for name, text in [("workers_comp", "Proof of Workers’ Compensation insurance is due at signing."),
                           ("auto", "Automobile liability of $1,000,000 is required."),
                           ("bid_deposit", "A 5% bid deposit must be included."),
                           ("bond", "A performance bond and payment bond are required."),
                           ("prevailing_wage", "Prevailing wage applies."),
                           ("visit", "A mandatory site visit is on Monday."),
                           ("permit", "The vendor needs a hauling permit from the Board of Health."),
                           ("reuse", "Describe how items will be donated or offered for donation."),
                           ("value", "The estimated value of this contract is $45,000.")]:
            self.assertIn(name, rules(text), text)

    def test_waived_bonds_are_not_rules(self):
        found = rules("No bid deposit is required for this job. A performance bond is not required.")
        self.assertNotIn("bid_deposit", found)
        self.assertNotIn("bond", found)

    def test_quote_and_source_are_kept(self):
        found = rules("Hello there. Prevailing wage applies to this work.")
        self.assertEqual(found["prevailing_wage"], {"quote": "Prevailing wage applies to this work.", "from": "Packet"})

    def test_an_amount_in_the_packet_beats_a_vague_listing(self):
        found = rr.find_rules("Cleanout", "Liability insurance required.",
                              [("Packet", "Liability insurance of $2,000,000 is required.")])
        self.assertEqual((found["liability"]["amount"], found["liability"]["from"]), (2_000_000, "Packet"))

    def test_size_rules(self):
        self.assertIn("big_equipment", rules("", listing="Provide 2- 100-yard trailers in good condition."))
        self.assertIn("trash_route", rules("", title="Solid Waste and Recycling Collection"))
        self.assertIn("statewide", rules("", listing="Waste removal\nStatewide"))
        self.assertEqual(rules("", title="Bulky Item Program"), {})


class Documents(unittest.TestCase):
    def test_word_file(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as file:
            file.writestr("word/document.xml", "<w:p><w:t>A &amp; B</w:t></w:p><w:p><w:t>Next</w:t></w:p>")
        self.assertEqual(rr.read_document(buffer.getvalue()).split(), ["A", "&", "B", "Next"])

    def test_unreadable_files_are_skipped(self):
        for data in (b"%PDF-broken", b"PKbroken", b"\x00\x01", b""):
            self.assertEqual(rr.read_document(data), "")

    def test_packet_status(self):
        self.assertEqual(rr.packet_status([]), "none")
        self.assertEqual(rr.packet_status([("a", "")]), "none")
        self.assertEqual(rr.packet_status([("a", "Short notice about insurance")]), "notice")
        self.assertEqual(rr.packet_status([("a", "insurance " * 700)]), "full")


if __name__ == "__main__":
    unittest.main()
