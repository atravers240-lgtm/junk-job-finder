# Junk removal job finder

Finds open government junk removal, cleanout and hauling jobs around Boston and
puts them in one spreadsheet, with the best matches first.

![The spreadsheet of matching jobs](screenshot.png)

## Why

I'm starting a junk removal company with a friend. Cities, towns and agencies
post this kind of work publicly, but it is buried among hundreds of listings on
different sites. This checks them all in under a minute.

## What it does

- Searches [COMMBUYS](https://www.commbuys.com) (Massachusetts state, city and
  town jobs) and [SAM.gov](https://sam.gov) (federal jobs in Massachusetts).
- Keeps jobs in Greater Boston, the North Shore and the South Shore.
- Sorts them into "Good match", "Worth a look" and "Probably too big", and says why.
- Saves the town, deadline, days left, contact, details and link for each job.

On December 23, 2026 it checked 893 listings and kept 5. That run is saved in
`sample_results.xlsx`.

## Run it

You need Python 3.10 or newer.

    pip install -r requirements.txt
    python job_finder.py

This saves a file such as `jobs-2026-12-23.xlsx`. Other options:

    python job_finder.py --out my-jobs.xlsx
    python job_finder.py --all-areas      # anywhere in Massachusetts

To change the area, edit `towns.txt`. To run the tests:

    python -m unittest

## How it works

1. **COMMBUYS** has no public data feed, so the script loads the search page,
   presses its "Export to CSV" button, and reads the full list of open bids.
2. It searches again using the site's own "refuse disposal" category. That
   catches vaguely titled jobs that a word search would miss.
3. **SAM.gov** listings come from the same web address its search page uses. The
   script drops awarded and expired notices, then checks each one's title and
   industry codes.
4. It opens each matching COMMBUYS listing to find where the work is.
5. If a site fails or changes its layout, the script says so in the spreadsheet
   instead of quietly showing no jobs.

## What it can't tell you

- "Fit" is a rough guess from the wording. Read the full listing before bidding.
- It doesn't check insurance, license or experience requirements.
- Some towns post jobs only on their own websites, and small jobs may not be
  posted anywhere. It won't find those.
- A vague title with no matching category code can still slip through.
- Either site could change and break the search until the script is updated.

Built with help from Claude.
