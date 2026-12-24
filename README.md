# Junk removal job finder

Finds open government junk removal, cleanout and hauling jobs around Boston and
puts them on one page. Each job gets a call, **Bid**, **Check first** or **No-Bid**,
with the reasons behind it.

**[See the current jobs](https://atravers240-lgtm.github.io/junk-job-finder/)**

![The web page of matching jobs](page.png)

## Why

I'm starting a junk removal company with a friend. Cities, towns and agencies
post this kind of work publicly, but it is buried among hundreds of listings on
different sites. This checks them all in under a minute.

## What it does

- Searches [COMMBUYS](https://www.commbuys.com) (Massachusetts state, city and
  town jobs) and [SAM.gov](https://sam.gov) (federal jobs in Massachusetts).
- Keeps jobs in Greater Boston, the North Shore and the South Shore.
- Opens the bid packet when it is attached on COMMBUYS and looks for the rules that
  decide a bid: insurance, bonds, experience, site visits, permits and wages.
- Compares those rules with your company and makes the call. It quotes the packet for
  each rule it found, and lists questions to ask the buyer about the rest.
- Shows the town, deadline, days left, contact, details and link for each job.
- Updates the web page once a day, and can save a spreadsheet when you run it yourself.

![The same jobs as a spreadsheet](screenshot.png)

On December 23, 2026 it checked 893 listings and kept 5. That run is saved in
`sample_results.xlsx`.

## Run it

You need Python 3.10 or newer.

    pip install -r requirements.txt
    python job_finder.py

This saves a file such as `jobs-2026-12-23.xlsx`. Other options:

    python job_finder.py --out my-jobs.xlsx
    python job_finder.py --all-areas      # anywhere in Massachusetts
    python job_finder.py --page docs/jobs.json      # refresh the web page's data

To change the area, edit `towns.txt`. To run the tests:

    python -m unittest
    node --test test_verdict.js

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
   instead of quietly showing no jobs. The web page keeps its last good list.
6. `requirements_reader.py` pulls the rules out of the listing and its PDF or Word files.
7. `docs/verdict.js` compares the rules with the company details you type on the page.
   It runs in your browser, so your answers are never sent or published.
8. `docs/index.html` is the web page, in plain HTML, CSS and JavaScript. GitHub
   Actions runs the search each morning and saves the results to `docs/jobs.json`.

## What it can't tell you

- The call is only as good as what it could read. Rules are found by matching words,
  so it can miss one or misread one. Read the full packet before bidding.
- Many buyers keep the full packet on their own site. Those jobs say "Check first",
  never "Bid", because the rules haven't been seen.
- It doesn't open files attached on SAM.gov, only the listing text.
- Some towns post jobs only on their own websites, and small jobs may not be
  posted anywhere. It won't find those.
- A vague title with no matching category code can still slip through.
- Either site could change and break the search until the script is updated.

Built with help from Claude.
