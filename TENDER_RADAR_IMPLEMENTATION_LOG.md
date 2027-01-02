# Tender Radar: Implementation Log

Newest entries first. Each entry records what changed, the evidence, what was deployed (if anything), and how to roll
it back.

---

## 2027-01-02: GeM refuses the app at its first request; a "no" now counts for the whole run

**What the live version got from GeM: nothing.** Its first two runs with the honest name asked once each and ended there
(`last_refresh` GeM: 1 January 19:40 UTC and 2 January 03:27 UTC, `no_token`, `drops` [1, 0], 0.3 s): GeM answered its list page at
once, but without the search token. That is most likely its check for programs; from this version on the error says what the
page said. The last GeM bids were read on 1 January 08:58 IST, and the page says so. **The app does not replace the GeM site.**

**Correction to the entry below.** "After the third in a row the run leaves GeM alone" was true for the search only. The documents,
"Document enrichment" and "Money fields" still asked GeM up to 15 times in the same run.

**Done, after a third round of three reviewers with a checker each, and two reviewers of the finished version (every fix has a test
that fails without it).**
- `GemGate`: all steps of a run share one way to GeM: 3 s apart, a longer pause after a failure, nothing more after a refusal or the
  third failure in a row. `[gem] enabled = false` closes it. "Money fields" no longer opens GeM's bid pages (they never gave one).
  The PC's step that signs in to GeM (unused, no saved session) keeps to it too, under the app's own name. An answer that breaks
  off and a circle of redirects count as failures.
- One answer without bids to a later page halved the word's count or ended its list, and new bids waited a week. A count that GeM
  gave in the same run is believed now. 960 random cases: none left hidden.
- A refused word no longer keeps the others from being asked for ("grant" alone could have blocked 43). A side word goes to the back
  of the queue. A main word comes last in the next run only: mostly GeM does not mean the word, and a mark that stayed until the
  word was answered put "consultants" behind 50 others for days after one chance refusal.
- Words stay due when their bids could not be stored ("database is locked"), and the catch-up asks again. One bid that can never be
  stored (half an emoji in its title) no longer keeps the others out.
- The page's message depends on the two words of GeM's consultancy categories (`GEM_MAIN`, `main_due`), not on whichever word
  failed. A run that had nothing to ask leaves GeM's row in Settings as it was.
- Documents: one slow or refusing bid no longer keeps the others waiting; a stored link goes only when GeM says the file is gone or
  sends a web page in its place; an Excel price schedule is a file; two links that are one file are compared once a week, not daily.
- Time: World Bank, CPPP, the late steps and the search after a roll-back to scorer v1/v2 end with the run. A CPPP that hangs could
  take a run past Vercel's 300 s, and then everything it read is lost; now 202 s at most in the simulations. A slow CPPP is still
  read while the run has time.
- `refresh()` closes its database connection after a crash too. An open write locked out the next run of the same process.

**Tried and not kept.** The other words' new bids before a main word's whole list. Simulated with 45% of the requests dropped it found
8 more of 100 tenders that only those words find (none of the 14 GeM tenders the page would show from `seed.db` is one), but never
noticed 58 of 100 extended closing dates, against none in the order that stays.

**Left as it is.**
- Three side words that never get an answer, in a row, would still end every run there. Nothing points to that.
- In the cloud the weekly check of bids that have both files hardly ever gets its turn, so a link that died can stay.
- When one of the four requests of a comparison gets no answer, the same file shows under two buttons until the next one.

**Evidence.** Full suite: 848 passed, 1 skipped. Month-long simulations with 30% and 45% of the requests dropped and 2% refused by
chance: 97 of 100 new consultancies are stored within two days. That holds only while GeM answers at all. GeM and the other sites
were not asked from development. Deployed to both addresses on 2 January with this commit; the daily run of that evening (14:30 to
15:30 UTC) is the first on it.

**Roll back.** Revert and deploy.

---

## 2027-01-01 (late night): GeM turns programs away, so the app asks politely and stops when refused

**Found.** The dropped connections are no fault of ours and no overload. GeM's list and search (`bidplus.gem.gov.in`) have had bot
protection since 2 December 2026. Other developers report the same in public: GeMSentry (commit b11e059e: "GeM added F5 bot
protection on 2 Dec 2026 and every automated search failed"), gem-tender-match (F5 cookies and a bot-defence script on 13 December,
from AWS Mumbai), Tender-os (stops when GeM keeps refusing). Our own runs: the daily run of 1 January 14:44 UTC and the one of 17:31
UTC both lost every connection (4 of 4, no bid read).

**Decided.** The app does not work around it: no borrowed browser name, no asking until it gives in, no real browser behind the scenes.
The version that kept asking while the run had time was live from 263fcbf until this deploy; a version with 45 tries and two names
was written and thrown away before any deploy.

**Done (`tenders.fetch_gem`, `fetch_gem_step`, `fetch_gem_docs_public`, `refresh`).**
- One honest name for every GeM request (`tenders.UA`). The document step called itself Chrome; it does not any more.
- One request at a time, at least 3 s apart (`GEM_PACE`), at most 150 a run (`GEM_MOST`).
- After a failure 10 s, after a second 30 s (`GEM_WAITS`); after the third in a row the run leaves GeM alone. HTTP 401, 403, 429
  and GeM's check page, in place of its list or of an answer, end it at once. After such a refusal the day's catch-ups do not ask
  again (`refused`; 429 means "later", so they do).
- Every word's newest bids are asked for about once a day (`GEM_FRESH`, 20 h), the longest unread first (`gem_due`; before, a run
  took ten of the 44 other words in turn, so some waited 60 hours), its whole list once a week (`GEM_AGAIN`).
- New bids that failed wait for the next run; the four catch-ups ask again. An older page has a second try.
- A list is read on by how many bids at its END are unread (`left`), not by a page number, which new and closed bids move.
- `last_refresh.sources` GeM keeps `drops`: requests and dropped ones of the last 30 runs.
- Filter, from three readers' verdicts on all 262 open tenders: "transaction advisor" and setting up in GIFT City are ours; legal
  advisers, sale of an equity stake, hydrology, training partners and NGOs as doers are not. NTPC titles lose "(opens in a new tab)".

**Found by five reviewers and a verifier each, in two rounds, and fixed with a test.**
- GeM's record was not committed, so "GeM documents", which writes with a connection of its own, lost every file of a run in which
  GeM had answered (in the live version too).
- A page full of bids that ANOTHER word had stored in an earlier run ended a word's reading. New is now judged per word: stored
  since the word was last read (`known` has the time).
- Errors in answer to every search did not end the run, because the list page between them counted as a success.
- A list that had become empty was asked for page after page; one that fell from more than ten bids to none was never believed.
- The document step did not look at the clock. It now ends with the run, asks once a second, and stops after three errors of GeM's.
  A dropped connection no longer counts as proof that a stored file is gone, nor does a page without files ("under
  maintenance", GeM's check for programs).
- After two drops a refusal was reported as "dropped", and the catch-ups asked again. The refusal counts now.
- When an unread end was read on from page 1, new bids on page 2 could stay unseen. The word now stays due.
- A document step left out for lack of time came before the search next time and used up its time. It now comes after it, and has
  30 s at most in a cloud run.

**What it can and cannot do (simulated on the real timetable, 12 new consultancies a day, 180 already open).**

| GeM drops | requests a day | new consultancies found | the 180 already open |
|---|---|---|---|
| 30% | about 95 | nearly all, within a day | all within a day |
| 45% | about 65 | nearly all, within a day | all in 3 to 6 days |
| 60% | about 40 | 8 to 10 of 10 | a fifth to a third in a week |
| 76% | about 25 | 4 to 7 of 10 | next to none |

**So GeM cannot be promised.** When GeM drops everything, as on the evening of 1 January, the app reads nothing there and says so on
the page. Full coverage needs a way GeM offers: its e-mail alerts to registered sellers in their categories, or its permission.

**Evidence.** Full suite: 801 passed, 1 skipped (`tests/test_gem_again.py`, `tests/test_gem_coverage.py`). GeM itself was not asked
from development. Deployed to both addresses on 2 January 00:13 IST (`a864daf`, first round) and after the second round.

**Roll back.** Revert and deploy; that brings the insistent reader back, so rather switch GeM off.

---

## 2027-01-01 (evening run): GeM was mostly not being read

> The reading described here (turns until six in a row fail, all the time a run has) was replaced the same night, see above.

**Instruction.** Owner: "my manager is still using gem site for all the tenders, and this app was not able to do the work, check if
now we have solved the problem before i give it to him".

**Answer: no. Found in the live data (read only; GeM itself was not asked).**
1. **Searches of several words.** GeM finds a bid when ANY word of the search stands, as a whole word, in its title or its buyer's
   name. Since 2026-12-28 the main search was "hiring of consultants": of its 77 new bids 9 were consultancies, the rest taxis,
   buses and trucks. "Skill development", "smart city", "export promotion" brought nothing of theirs. The word it replaced,
   "consultancy", had 101 of 126. "Consultants", the word of GeM's main category, had never been searched alone.
2. **Dropped connections.** In the run of 1 January 11 of 19 GeM searches failed, and the run counted as read.
3. **Only the newest pages** were ever read, so a bid missed once stayed missed, and an extended closing date was not noticed.
4. **Hidden by the filter.** Titles made only of the choices of GeM's form ("Management Consultants; Project Management; As per
   RFP") from our own buyers: two were open that day, from DPIIT (GEM/2026/B/8409385) and the skills ministry (GEM/2026/B/8370646).

**Done.**
- `practice.SEARCH_ALWAYS` / `SEARCH_ROTATE`: one word per search; the words of GeM's consultancy categories in every run.
- `tenders.fetch_gem`: `newest()` reads the new bids, a page of each word in turn, until a page brings nothing new; `older()` reads
  every word's list on to its end, from where the last run stopped (meta `gem_search`), again after 3 days (main words) or 7. A
  dropped page has another turn until six turns in a row brought nothing. First the main words, then the others.
- Simulated with 220 open consultancies and 2,780 matching bids: all consultancies are read in the first run when GeM answers, in
  the second with 40% of the connections dropped, within a day with 75% dropped (as on that morning).
- 70 s in a daily run. The catch-up updates go on with GeM until nothing is left (`catchup_plan`: `unread`, `older`), then stop.
- A list whose new bids were not all read (a page that stayed dropped, more than the page limit, no time left) counts as not read,
  and the reading goes on at that page. Page 1 alone would say "nothing new" next time, because its bids are stored by then.
- The list says "GeM could not be read" when its main word failed, although other searches worked.
- `practice._VAGUE`: the choices of GeM's form name no subject, so the buyer decides. "Transaction structuring" and "mid term
  evaluation" are subjects. On 5,997 stored rows this adds one tender, of DPIIT.
- GeM documents are fetched only for bids the page shows and for consultancies without a subject, not for taxis.

**How to see that it is complete.** `meta gem_search` keeps per word how many bids GeM has (`total`) and when the list was last read
to its end (`whole`); `last_refresh.sources` names what is left (`unread`, `older`) and GeM's count per word (`totals`).

**Not solved.** A consultancy titled only "As per ATC" from another buyer stays out: only its document says what it is.

**Roll back.** Revert and deploy.

---

## 2027-01-01 (night): The alerts in New, not in a tab of their own

**Instruction.** Owner: "don't make an alert tab, show them in new tab".

**Done.** The Alerts tab and its count are gone. New starts with the group "Alerts": the open tenders alerted in the last 7 days,
latest first, each with a line such as "Closing soon alert, 1 Jan, 08:59"; the rest follows by the day it was posted. Each tender
appears once. The filters and search work on it as before; with another sort order the line stays and the group does not. An alert
for a list of tenders (`/#inbox`) opens New. Page and service worker version 22.

**Evidence.** Full suite: 745 passed, 1 skipped. Deployed 2027-01-01 (`71b3279`) to both addresses: page `e422f3fab429`, version 22,
health ok. The live list of 27 tenders shows the groups "Alerts" and "Earlier".

**Roll back.** Revert, with a page number higher than the live one, and deploy both addresses.

---

## 2027-01-01 (evening): Links and undated tenders as before, and the alerts in the app

**Instruction.** Owner: "no, the app needs the link the same way we were doing and alerts are fine but the app must show them
and don't drop those with no closing dates". This takes back two parts of the entry below.

**Taken back.** The list leaves nothing out for a missing closing date; corrigenda without one are back in it too. "Open tender"
on every tender, no "Open portal" and no number to copy. `lifecycle.direct_link`, `undated_old` and `list_link` are removed. A new
tender without a closing date is alerted again. A tap on a phone alert opens the tender in the app; "Open tender" is a button on
the alert.

**Kept.** One alert per tender, no alerts for corrigenda, the message when alerts are off on a device.

**New.** Alerts is a tab beside New, Closing soon and Saved, on the phone and the laptop, with the number not seen yet. It lists the
tenders alerted in the last two weeks by the day of their latest alert, as the usual cards with their link. It replaces the
Notifications panel of the menu, which showed plain text. `tenders.notify` ends the stored text of an alert about one tender with
`[tender: <id>]`; older alerts and lists are matched by title and closing date, and left out when two tenders fit. No schema change.
`/api/data` carries 150 log rows instead of 30. Page and service worker version 21.

**Evidence.** Full suite: 745 passed, 1 skipped (`tests/test_one_alert_each.py`: real alert text to page). In the browser on
made-up data, phone and laptop. Deployed 2027-01-01 (`cf9edcc`) to both addresses after the limits check (softBlock None; Fast
Origin Transfer 1.77 of 10 GB): page `7b6aec5961e2`, `tender-radar-v21` on both. Live, read only: 27 tenders, 18 of them without a
closing date, all with a link; 14 tenders under Alerts.

**Roll back.** Revert, with a page number higher than the live one, and deploy both addresses.

---

## 2027-01-01: One alert per tender with its link, and a list of open tenders only

**Instruction.** Owner: "only free solutions are needed"; then "i only need the links of these tenders and their alerts when
they open up or closes nothing else and filters are already there for my preferences".

**Found on the live app (read only).** Alerts reached one Windows computer and no phone. Several tenders shared one alert, whose
tap opened the alerts page. 18 of the 27 tenders on the list had no closing date, many of them months old, and five were
corrigenda. CPPP and state-portal links open the portal, not the tender, and the button did not say so.

**Done.**
- `tenders._notify_each`: an alert per tender (title: new or closing, with the date; body: the tender, who issued it), up to
  six; more: five and one list. It stops after 30 s when the push service is slow and lists the rest. The new-tender alert
  counts as the closing reminder of the step it falls in, so a tender is not alerted twice in one run.
- A tap opens the official notice (`link` in the push, `sw.js`), or the tender in the app when the portal has no page per tender
  (`lifecycle.direct_link`). "See in the app" is a second button. A later alert replaces the earlier one of the same tender.
- `[notify.events] exclude_notices` is now on by default: corrigenda and results are not alerted.
- List, counts and new-tender alerts leave out corrigenda and, 21 days after posting, tenders without a closing date
  (`lifecycle.undated_old`, `UNDATED_DAYS` in the page). Both stay under Filters, Other lists. Nothing is deleted.
- "Open portal" and the number to copy where the link is only the portal (`list_link` in `/api/data`).
- The page says when alerts are off or blocked on a device; closing that message hides it for a week.
- Page and service worker version 20.

**Evidence.** Full suite: 759 passed, 1 skipped (new: `tests/test_one_alert_each.py`). Deployed 2027-01-01 (`84ac3d8`) to both
addresses after the limits check (softBlock None; Fast Origin Transfer 1.77 of 10 GB; Active CPU 40 min of 4 h): page
`9d86f2f921fe`, `tender-radar-v20` on both. Live list, read only: 10 tenders (27 before), 7 with a link to the tender itself and 3
to the portal. No real push has been sent with the new format yet.

**Not changed.** Where and how often sites are read. Vercel's fair-use page names scrapers as "never fair use" and its free plan
is for non-commercial use (both read on 2027-01-01; told to the owner).

**Roll back.** `[notify.events] exclude_notices = false` for the corrigenda alerts alone. For the rest: revert, with a page number
higher than the live one, and deploy both addresses.

---

## 2026-12-31 (evening): Catch-up updates, and a message when a site could not be read

**Instruction.** Owner: "why this problem is coming up everytime", then "Build both": a site that failed was not read again
for 12 hours, and the list did not say so.

**Done.**
- `/api/cron/catchup` (four new daily jobs in `vercel.json`: 05:00, 07:00, 17:00, 19:00 UTC, each starting within its hour),
  same bearer check and save rules as `/api/cron`. `tenders.catchup_plan()` picks the steps that failed for the moment
  (`outcomes.is_passing`: dropped connection, timeout, HTTP 5xx or 429, maintenance) or had no time left; all steps when no
  run was completed in the last 8 hours; otherwise nothing is read or saved. A refusal (ADB, HTTP 403) is not asked again.
- `refresh(only=..., hold=...)`: a catch-up's results are put into the daily run's record (`merge_catchup`, `caught_up`);
  "at" stays the daily run's time. Closing reminders stay with the daily runs. Between 22:00 and 07:00 IST new tenders are
  stored and their alert goes out with the morning run.
- Page: a message above the list names the site, since when tenders may be missing and when it is read again; it goes away by
  itself. The menu shows the next update's time in the cloud too. Page and service worker version 19.
- **Correction to the entry below:** GeM's second try in a run started only after a dropped connection, not after a
  timeout (a timeout has no reason text). Fixed, with a test.

**Evidence.** Full suite: 734 passed, 1 skipped (new: `tests/test_catchup.py`); after a last change of wording and spacing the
465 page and catch-up tests again. In the browser on made-up data, laptop and phone.

**Roll back.** Remove the four jobs from `vercel.json` to stop the catch-ups alone. For the page: revert, but with a higher
number than the live one, and deploy both addresses.

## 2026-12-31: GeM is tried again, and a new version loads by itself

**Report.** Owner: "the app is not updating automatically".

**Found (read only, on the live app).** The two daily runs do take place (last ones 30 Dec 14:45 and 31 Dec 03:28 UTC). GeM, the
source of most of our tenders, failed in both: this morning it dropped the connection on its first page, the run gave up
after 1.5 s and had no GeM at all, while the next step reached GeM seconds later. The last new tender of the six areas
came on 30 Dec 03:28. Apart from that, a new version of the page only showed a bar and waited for a tap.

**Done.**
- `fetch_gem`: the first page is tried 4 times, with pauses of 2, 5 and 10 s, no new try after 40 s (`GEM_START_WAITS`).
- `refresh`: when GeM still drops the connection or times out, it is read once more after the other sites, if 75 s of the
  run are left (`AGAIN_RESERVE`). One record per run; a refusal (HTTP 403) is not asked again.
- Page: a newer version loads by itself when the app comes back to the screen, or after 2 minutes without a touch. Not with
  a sheet or a phone's tender open, something typed or a refresh running: then the bar asks, as before. Once per version, so
  no reload loop. On a laptop the tender being read opens again.
- Page and service worker version 18.

**Evidence.** Full suite: 727 passed, 1 skipped (new: `tests/test_gem_again.py`). In the browser on made-up data, laptop and phone.

**Not changed.** ADB refuses the cloud server (HTTP 403), and several small sites fail on certificates.

**Roll back.** Revert the commit, but give the page a higher number than the live one, then deploy both addresses.

## 2026-12-28 (late night): Name and logo on top, the logo's colours, and the missing state

**Instruction.** Owner, with a phone screenshot: "app looks very boring and stale and app name and logo must be shown on
top", then "option A" of two drawings.

**Done.**
- A teal header with the logo, "Tender Radar" and the number of open tenders on every page, phone and laptop; the search box
  is in it (`.search-band`). The page's own name is a heading under it.
- Each tender is a card: practice area, days left, a filled "Open tender" button. Orange (`--soon`) marks what closes within
  7 days, solid for today and tomorrow; it replaces red there. The phone's tender page has a teal bar too.
- The dot on the menu icon is gone; the menu says which update failed or is late.
- **State:** a tender from a state's own portal had no state when its title and authority named none ("Arunachal GeP"), so the
  State filter missed it. `tenders.state_of()` works the state out on reading (stored place, city, else the portal); the
  page's filter and state counts use it. Nothing stored is changed.
- Theme colour `#14505e`, service worker and page version 17.

**Evidence.** Full suite: 721 passed, 1 skipped. In the browser on made-up data at 360, 375, 1024 and 1280 px, no script errors.

**Roll back.** Revert the commit, but give the page a higher number than the live one, then deploy both addresses.

## 2026-12-28 (late night): A bar that offers a new version

**Instruction.** Owner: "Add the update bar", deploy to both addresses. An installed app gets the new page when it opens; one
left open or paused for days did not know there was one.

**Done.** `dashboard.html` compares its `PAGE_VERSION` with the number in the live `sw.js` when the person comes back to the
app, when the connection returns and every 15 minutes (at most once in 10 minutes). A higher number shows "New version
available"; Update saves a note being typed and reloads, the cross hides the bar for that version.

**With every page change:** raise `PAGE_VERSION` and `CACHE_NAME` together and put the new page fingerprint in `sw.js`;
`tests/test_update_bar.py` fails until that is done and prints the fingerprint. Service worker `tender-radar-v16`.

**Roll back.** Revert the commit, but give the page a higher number than the live one, then deploy both addresses.

## 2026-12-28 (late night): Professional filters

**Instruction.** Owner, after using design 11 on a phone ("too simple and a bit confusing") and three rounds of drawings:
"i need better and professional filters", then "Build it", deploy to both addresses.

**Done (`dashboard.html`; the server is unchanged).**
- Five filters: practice area, closing date, state, source, documents. Several choices in one filter widen the list,
  different filters narrow it. Each choice shows how many tenders it would give (`FACETS`, `passes`).
- Phone: Area, Closing and State buttons plus "All filters"; the button at the bottom counts live. Laptop: a filter column
  left of the list. Chosen filters stay above the list and go with one tap.
- An empty list names the filter to remove and how many tenders that brings back.
- The filters are remembered per device (`filters` in local storage). Search is always visible; its icon is gone.
- Each row again has "Save" and "Open tender", with the practice area and days left above the title. Navy accent.
- Corrigenda, overseas and the other lists are under "Other lists". Service worker `tender-radar-v15`.

**Evidence.** Full suite: 708 passed, 1 skipped; one test runs the page's own filter code in Node. In the browser on made-up
data at 360, 375, 1024 and 1280 px, no script errors.

**Roll back.** Revert the commit and deploy both addresses.

## 2026-12-28 (night): Design 11, a new page for phone and laptop

**Instruction.** Owner, after 12 drawings and a clickable prototype: "do 11", then "Build number 11", deploy to both
addresses.

**Done (`dashboard.html`, about 21 KB smaller; the server is unchanged).**
- One list with three tabs: New (newest first, split by day), Closing soon, Saved. A row shows the title, who issued it and
  when it closes. Red only for today and tomorrow. Gone: sidebar, number tiles, the "Latest bids" strip, scores, badges.
- One tender page: closing date, practice area, about, documents, team note, "Open tender". The rest is under "More details".
  A phone shows it full screen; from 1024 px it stays beside the list, and the first tender shown by itself is not marked seen.
- Search icon: words, practice area, state, and More filters (sort, sources, RFP only, corrigenda, overseas and other lists).
- Menu: last and next update, failed sites, refresh, notifications, documents, states, tender sites, settings, mark all as
  seen, install, sign out.
- The team note saves itself when the person leaves the box, and only if it was typed on that screen.
- White page, one plain font. Service worker `tender-radar-v14`.

**Evidence.** Full suite: 706 passed, 1 skipped. In the browser on made-up data at 375, 768, 1024 and 1280 px: tabs, save,
note, Back button, search, menu and every page behind it, no script errors.

**Roll back.** Revert the commit and deploy both addresses.

## 2026-12-28 (night): Light only, the dark theme is gone

**Instruction.** Owner, while choosing a new design: "don't show dark modes, remove the dark mode".

**Done.** `dashboard.html`: the dark colours, the light/dark button and `setTheme()` are removed, and a phone or PC set to
dark gets the light page too. `manifest.json` uses the light background. Service worker `tender-radar-v13`.

**Evidence.** Full suite: 703 passed, 1 skipped. In the browser with the system set to dark, the page stays light.

**Roll back.** Revert the commit and deploy both addresses.

## 2026-12-28 (evening): Saving to Turso row by row, live

**Instruction.** Owner: "use turso or neon". Turso: SQLite like the app, 10 million rows written a month free, nearest
region Mumbai by its own check.

**Done.** `rowstore.py`, chosen by `cloudsync.py` when `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` are set. The SQLite
working copy and all database calls stay. A save sends only the rows that differ from the last load, in one transaction,
and is refused and merged when another server saved first. The Blob store keeps the daily backups and a full copy after
each cron run. The first save after connecting copies everything from the Blob store.

**Evidence.** `tests/test_rowstore.py`: 16 tests against a stand-in for Turso's HTTP API (round trip, one-row saves,
deletes, two servers, big saves, lost replies, outage, new column, move from Blob). On a made-up 25 MB database: load
1.5 s, one star 0.5 s and one row. Full suite: 703 passed, 1 skipped.

**Connected and deployed (a24a944, 8ad86a0).** On the owner's word ("you do it") the free Starter plan was installed from the
Vercel Marketplace in the owner's Chrome, which accepted Turso's terms: database `tender-radar`, Mumbai, connected to the
project for Production only, both settings hidden. Deployed with `--skip-domain` first; that copy read the empty Turso and
loaded the real data, then it was promoted: `tender-radar-7jqag1di7-…`. Both addresses pass the smoke tests.
Limits before it: not blocked, Fast Origin Transfer 1.05 of 10 GB.

**The move itself happens with the first real save** (a star, an opened tender, or the 14:30 UTC run). It copies everything,
reads it back and compares every row; on any failure it keeps saving to the Blob store. The Vercel log then says
`moved to Turso: N rows` or `not moved to Turso`. **Seen later the same evening:**
`moved to Turso: 37992 rows, read back and compared, 21.0 s`.

---

## 2026-12-28 (later): A Cloudflare address, https://tender-radar-india.pages.dev

**Instruction.** Owner: "make it on cloudflare as IT option is a no"; Vercel does not open on the company laptop.

**Done (9aaf58e).** New Pages project `tender-radar-india`. Cloudflare serves the page and forwards only `/api/*` and
`/favicon.ico` to Vercel; the browser never contacts Vercel. Files restored from before b1ffa7d, new name, the retired
address still forbidden by a test, `deploy_live.ps1` deploys Vercel then Cloudflare. Vercel was not redeployed.

**Why Python stays on Vercel.** Workers Free allows 10 ms of computing per request and per cron run, and 50 outgoing
requests; a refresh needs minutes. Containers need the $5 a month plan.

**Free databases compared (official pages, 2026-12-28).** Cloudflare D1 (SQLite; 500 MB per database, 100,000 rows
written a day, 7 days of restore; same account), Supabase (PostgreSQL; 500 MB, Mumbai, paused after a week unused, no
backups), Neon (PostgreSQL; 1 GB, 100 compute hours, nearest region Singapore), Turso (SQLite; 5 GB, 10 million rows
written a month). None adopted: moving about 200 database calls is only worth it if OPS-4 and OPS-5 are not enough.

**Evidence.** 683 passed, 1 skipped. The real worker run locally over the safe preview: page, data and a save. Live: page
equals `dashboard.html`, service worker v12, health equals Vercel's, `/api/data`, `/api/notify/preview`, `/api/cron` and
`/api/doc` 401, `/docs` and `//example.com/` 404. Not tested: the company laptop, and a signed-in session at this address.

**Roll back.** Delete the Pages project `tender-radar-india` and revert 9aaf58e. No data lives there.

---

## 2026-12-28: Only tenders of the six practice areas

**Instruction.** Owner, with a slide of six solution workstreams: "we need tenders of only these nothing else ... we only
need the link ... new bids on top of the list ... closing soon as a new component on side bar".

**Why the list was wrong.** v2 gave any title with "consultancy" 55 points, whatever the subject. In the copy of
2026-12-05, 136 of 1,763 open tenders passed; most were architects, soil tests, NABL, accounting, HR, IT or shop leases.

**Done (92b5c43).**
- `practice.py`, scorer v3, the default: the subject must be in one of the six areas and the work advisory. 26 of the
  1,763 pass. v1 and v2 are still computed. Judged by eye on that copy (no labelled set yet).
- GeM search words follow the areas: 21 requests per cloud run, every word covered in 4 runs. CPPP rows of an area are
  kept whatever the keyword list says. No change to anything behind a CAPTCHA.
- Alerts follow the same rules. Rows not rescored yet are judged when read and when alerting.
- Page: the areas as filters, "Open tender" on every card, "Closing soon" in the sidebar and the phone bar (7 days, or
  14 when fewer than four close in 7), newest first reset once per device; service worker v12.
- `tests/test_practice.py` (69 tests, one title per line of the slide). Full suite: 681 passed, 1 skipped.

**Deployed.** 2026-12-28 06:27 UTC: `tender-radar-auief7qy1-jatin-singhs-projects-e696f950.vercel.app`. Smoke tests without
cookies: health ok, page equals `dashboard.html`, service worker v12, `/api/data`, `/api/notify/preview`, `/api/cron` and
`/api/relevance/shadow` 401. Not seen yet: the first refresh with the new searches, and the signed-in page with live data.

**Limits before it.** Not blocked. Since 2026-12-26 16:45 UTC: Blob advanced operations 142 to 572 of 2,000, Fast Origin
Transfer 180 to 829 MB of 10 GB. See OPS-4 and OPS-5.

**Roll back.** `[relevance] scorer = "v2"` in `config.toml` and deploy, or promote the deployment before it.

---

## 2026-12-26 (evening): The saved data now lives in jatinsingh212 too

**Instruction.** Owner: "Copy the data store ... the password stays as it is".

**Done.**
- New private store `tender-radar-data` (`store_PvSSNFI4yMmfE7Ch`, Mumbai, next to the app; the old one was in the US).
- All 30 files (database, 28 daily backups, refresh lease; 117.9 MB) copied from the old store, create-only, then
  downloaded again and compared: 30 of 30 identical (sha256). The old store was only read.
- The store is connected to the project for Production only, with a sensitive key under the prefix `TENDER_DATA`, so the
  old key was not overwritten. For the copy it was also open to the development environment for a few minutes, without a
  key; that is undone.
- Commit 2bf7d6e: the app prefers `TENDER_DATA_READ_WRITE_TOKEN` over `BLOB_READ_WRITE_TOKEN`.
  `tests/test_store_key.py` (4 tests). Full suite: 612 passed, 1 skipped.

**Deployed.** 2bf7d6e, 2026-12-26 16:46 UTC: `tender-radar-m2w16rl8l-jatin-singhs-projects-e696f950.vercel.app`. Limits
before it: not blocked, Fast Origin Transfer 180 MB of 10 GB, Blob uploads 142 of 2,000. Smoke tests without cookies:
health ok, `last_refresh_at` 1798296404 (that evening's refresh, so the copied data and not the seed); page hash equals
`dashboard.html`; `/api/data`, `/api/notify/preview` and `/api/cron` 401; no errors in the log. The old store had not
changed between the copy and the switch. Not seen yet: a save to the new store.

**Learned.** The copy's check downloads (118 MB) raised Fast Origin Transfer from 44 to 180 MB, so reads of a private store
count there. The app downloads the 22 MB database on every cold start, which is the likely reason `adinos` was blocked, and
it will use up this account in the same way unless the file gets smaller (OPS-4).

**Roll back.** `git revert 2bf7d6e` and deploy: the app then uses the old store with the data of 2026-12-26 14:46 UTC, and
anything saved since is only in the new store.

---

## 2026-12-26: Moved to the Vercel account jatinsingh212, and responses compressed

**Instruction.** Owner: "remove from adinos and then redoploy on jatinsingh212 from local", after being told that
running the app from another free account may go against Vercel's fair use rules.

**Why.** Vercel blocked the whole `adinos` team on 2026-12-25 11:51 UTC (`FAIR_USE_LIMITS_EXCEEDED`, Fast Origin
Transfer: 10 GB in 30 days on the free plan, shared by all its projects). Every site there answered 402
`DEPLOYMENT_DISABLED` and deploys were refused. Which project used the allowance is not known.

**Done.**
- Commit 10d45d9: `GZipMiddleware` on every response. `/api/data` is about 5.9 MB as JSON and 0.9 MB compressed; the
  page went from 178 KB to 47 KB. `tests/test_compression.py` (3 tests).
- The project was transferred, not deleted and made again: eight of its nine settings cannot be read back from Vercel.
  The address, the settings and the deployments came along. The owner confirmed the transfer with Vercel's e-mail code.
- The transfer dropped the two cron schedules; the deploy below registered them again.
- The Blob store did not move. It stays in `adinos` and still answers (OPS-3).
- `deploy_live.ps1`, the guide and the README name the new account. The script now stops when the account is blocked.
  The guide also lost two Cloudflare rows that the retirement of 2026-12-24 had missed.

**Deployed.** 10d45d9, 2026-12-26 09:13 UTC: `tender-radar-6tmknwrnq-jatin-singhs-projects-e696f950.vercel.app`,
production, Ready. Limits before it: not blocked, Fast Origin Transfer 44 MB of 10 GB. Smoke tests without cookies at
09:14 UTC: health ok, `last_refresh_at` 1798168368 (the 2026-12-25 02:30 UTC run, so the saved copy and not the seed);
page hash equals `dashboard.html` (`f5730fdbac03`); `/api/data`, `/api/doc`, `/api/notify/preview` and `/api/cron`
401; `sw.js` v11; manifest and icon 200; security headers present; both crons listed; no errors in the log. Not seen:
the signed-in page, and a cron run in the new account. The runs between the block and the move were missed.

**Roll back.** Promote the previous deployment in the project (it moved too), or `git revert 10d45d9` and deploy.

---

## 2026-12-24 (close): The Cloudflare copy is retired

**Instruction.** Owner, after asking "do we need cloudflare?" and being told what the copy did and cost: "Retire it.
Delete the Pages project and remove its folder, tests and deploy steps".

**What it was.** A Cloudflare Pages project (`tender-radar`, address `tender-radar-3lq.pages.dev`) set up on
2026-11-25 because the owner asked to "deploy on cloudflare too". It served the page file and icons and forwarded
every `/api/*` request to Vercel. The data, the refreshes, sign-in, alerts and storage were always Vercel's.

**Done.**
- Looked at the target first: `wrangler pages project list` showed three projects on the account. Only
  `tender-radar` (domain `tender-radar-3lq.pages.dev`, no custom domain) was deleted, with
  `wrangler pages project delete tender-radar --yes`: "Successfully deleted tender-radar". The two Manufacturing
  Atlas projects are still listed and were not touched.
- Repository: `tender_dashboard/cloudflare/` (`worker.js`, `build.mjs`, `wrangler.jsonc`, `package.json`, and the
  untracked `dist/` and `.wrangler/`), `tests/worker/worker.test.mjs` and `tests/test_worker_node.py` are removed.
  The CSP comparison between the two builds left `tests/test_phase12.py`; the worker lines left
  `tests/test_fixes_20261224.py` and `tests/test_showcase_removed.py`.
- `deploy_live.ps1` deploys Vercel only. `DEPLOYMENT_GUIDE.md`: one place where things run, one deploy command,
  Vercel-only smoke tests, no Cloudflare roll-back row. `README.md`, `PROJECT_ARCHITECTURE.md`, the ignore files
  and the engineering memory follow. The dated audits, the execution plan and older log entries keep their
  mentions: they describe the app as it was.
- Comments only in `app.py` (two) and `dashboard.html` (one) that explained behaviour by the Cloudflare copy. The
  behaviour is unchanged: the cloud page still does not wait for `/api/refresh`.
- Register: OPS-2 added; SEC-17 (one login-limiter key for all visitors of the copy) closed by the retirement.

**What the owner should know.**
- Anyone who used the old address must switch: remove the app installed from it, open
  `https://tender-radar-tau.vercel.app`, install from there, sign in and turn alerts on again. A phone that keeps
  the old app sees its saved page and the last saved list marked as an offline copy, and no new data.
- The old address is free for anyone to register on Cloudflare Pages. A device that is still signed in there would
  send its session cookie to whoever takes it. Changing the sign-in password, or `TENDER_SESSION_EPOCH`, signs every
  device out and closes this; both are the owner's to do (the password change has been advised since 2026-12-24).

**Evidence.**
- Before: `/`, `/sw.js` and `/api/health` on the old address answered 200. After: `/` and `/api/health` answer 530
  and the project is no longer listed. `https://tender-radar-tau.vercel.app/api/health`: ok, `last_refresh_at`
  1798082005, unchanged.
- `python -B -m pytest`: 605 passed, 1 skipped (on the second run; in the first, `test_xlsx_export_is_linear` failed on time alone: the
  export answered 200 but took 303 s while the PC stalled and the whole suite took 7 minutes. That test passes on its
  own in 6 s). New `tests/test_mirror_retired.py` (4 tests): the folder and its tests are
  gone; the page, the server, the service worker, the manifest and the deploy script do not mention the old
  address; the deploy script and the guide have one target.

**Deployed.** Commit b1ffa7d, 2026-12-24 11:18 UTC: Vercel only (`tender-radar-9kwrlwf0b-adinos.vercel.app`, target
production, Ready), so that the live files equal the commit (the comment changes move the page's hash). Smoke tests
without cookies at 11:19 UTC: `/api/health` ok with the same `last_refresh_at` as before the deploy (1798082005);
the page answers 200 `text/html` and its hash equals `dashboard.html` (`f5730fdbac03`), with no mention of the old
address; `/api/data`, `/api/doc` and `/api/notify/preview` 401; `/api/me` `"user": ""`; `sw.js` says
`tender-radar-v11`; the manifest and an icon answer 200; the headers hold `Cache-Control: private, no-store`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` and `X-Frame-Options: DENY`. The old address no
longer connects (530 right after the deletion, then no answer). Not seen: the signed-in page in production.

**Roll back.** The Pages project cannot be restored. To have a copy again: `git revert` this commit, create a
Pages project (`wrangler pages project create <name> --production-branch main --force`) and deploy it; Cloudflare
assigns the address, which may not be the old one.

---

## 2026-12-24 (end of day): Phone pass: install help, a filter sheet, tenders on the first screen

**Instruction.** Owner: "does this have PWA for mobile installment?, if not get it done and optimise for mobile UI/UX
and make it user rich experience and easy to use UI".

**What was there.** The app was already installable: a manifest, a service worker, 192/512/maskable/Apple icons and
an install prompt. The gaps, measured in the safe preview at 375x812:
- The manifest's colours (`#0b0f19`, `#1e3a8a`) and the page's `theme-color` (`#0a0e17`, `#f5f7fb`) were not the
  page's colours (`#1d2027` dark, `#faf8f4` light), so the splash screen and the phone's status bar did not match.
- The Install button sat in the desktop sidebar only, which a phone never shows. Once the banner was dismissed a
  phone had no way to install. iPhone has no install prompt at all, and its only help was a two-second toast.
- On Opportunities the first tender started 971 px down an 812 px screen: a three-line failure banner, a page
  title, the search box, a row of selects whose "sort" was off-screen to the right, theme chips, view chips, four
  tiles in a 2x2 block and two carousels came first.
- The Back button left the app while a tender was open. "Sources & refresh" was a five-column table at 375 px.

**Install (`manifest.json`, `dashboard.html`, `sw.js`).**
- Manifest: `id`, the page's dark background as `background_color` and `theme_color`, `short_name` "Tender Radar",
  language, and four shortcuts with icons (Open tenders `/#opps`, Closing this week `/#closing`, Alerts inbox
  `/#inbox`, States & UTs `/#regions`). `#closing` is a new address the page handles: the "Closing soon" view sorted
  by deadline.
- `theme-color` now holds the page's real backgrounds, and `setTheme()` updates it, because the theme button
  overrides the system setting.
- Settings has an **Install the app** panel on every device with three states: the browser's own prompt behind an
  Install button (Android, desktop Chrome and Edge); the three Share-menu steps on iPhone and iPad, with the note
  that iPhone alerts need the installed app; "Installed on this device" inside the installed app or after the
  `appinstalled` event. Other browsers get one line pointing at their menu.
- iPhone and iPad now see the install banner too (button "How", which opens that panel). An iPad that reports
  itself as a Mac is recognised by its touch screen.
- Installed app: the count of new tenders is set on the app's icon (`navigator.setAppBadge`, only where it exists).
- `sw.js`: cache `tender-radar-v11`, so the saved copy of the old manifest goes.

**Phone layout (one block at the end of the style sheet, "phone pass (FE-20)"; desktop rules untouched).**
- Up to 1023 px: the Opportunities title and the toolbar are hidden. A sticky bar holds the search box and a
  **Filters** button with a count of active filters. The failure banner is one line with its Details button.
  The results line shows the count and a removable pill per active theme or source filter. A "back to top" button
  appears after 700 px of scrolling. Sheet buttons are 44 px; the reference button is 40 px.
- Up to 640 px: the theme chips and the two carousels are hidden (themes are in the sheet; "Latest" and "Closing
  soon" are one tap away as view chips and tiles, and the list itself is newest first). The four tiles sit in one
  row. `Sources & refresh` and `Source health` stack each row (`table.stack-sm`, labels from `data-l`).
- **Filter & sort** sheet (`#filterSheet`, `renderFilterSheet()`): sort (the same four orders as the desktop
  select), theme chips with counts, state, "only with an RFP document", sources with counts, Reset, and
  "Show N results". It drives the same state and actions as the toolbar.
- The Back button closes an open sheet (tender, inbox, filters) instead of leaving the app: opening pushes one
  history entry (`sheetOpened`), closing by any other route takes it back (`sheetClosed`). Deep links (`#opp=`,
  `#inbox`) tidy the address before their sheet opens. A swipe down on the handle or header now closes the inbox
  and the filter sheet as well as the tender.
- Touch screens: cards no longer keep their hover lift after a tap; they press in slightly instead.

**Not done, and why.** Manifest screenshots (the richer Android install dialog) need real pictures of the live app;
none were made. `apple-mobile-web-app-status-bar-style` is unchanged: it cannot be checked without an iPhone.
Pull-to-refresh is left to the browser. No server code, data, credential or scorer changed.

**Evidence.**
- `python -B -m pytest`: 603 passed, 1 skipped. New `tests/test_mobile_pwa.py` (12 tests): the manifest is installable and its
  icons have the sizes they declare; its colours and the `theme-color` values equal the style sheet's `--bg`; every
  shortcut opens an address the page handles; the install panel has its three states; the phone rules hide the
  toolbar and keep tenders first; the sheet offers every sort the desktop select has; opening and closing every
  sheet goes through the history entry; the cache is v11.
- Safe preview (`tender-preview-safe`), 375x812 and 360x740: no sideways scroll; the first tender starts at 366 px
  (was 971) and a second one shows on the first screen; in the sheet, sort, theme, source and state each changed
  the list, the count on the button and the pills; Back closed the filter sheet, the tender and the inbox and left
  the page in place with the history length unchanged; inbox to tender kept one entry; a swipe closed the inbox;
  Escape closed the sheet; `#closing` and `#inbox` opened their views; a simulated install prompt showed the
  Install button, called `prompt()` once, and `appinstalled` turned the panel to "installed"; with an iPhone user
  agent the panel listed the three steps; the light theme set both `theme-color` values to `#faf8f4`. At 768 px
  the tiles, chips and carousels are as before. At desktop width (1024 px) the toolbar, chips and carousels are
  unchanged and none of the phone-only elements is displayed. No console error from these loads.
- Not seen: a real phone. The install prompt, the iPhone steps and the icon badge were exercised with simulated
  events and a user-agent override in the desktop preview, not on an Android or iOS device.

**Deployed.** Commit 089c53b, 2026-12-24 about 10:58 UTC: Vercel (`tender-radar-dwyvfl7hp-adinos.vercel.app`, target
production, Ready), then Cloudflare (`f38e76aa`; 3 files uploaded, 7 already there). The first Vercel attempt was
held by the session's permission check and ran once the owner allowed it. Smoke tests without cookies on both sites
at 11:00 UTC: `/api/health` ok with the same `last_refresh_at` as before the deploy (1798082005); `/api/data` and
`/api/notify/preview` 401; `/api/me` `"user": ""`; the page's hash equals `dashboard.html` (`1b73649a3707`) and the
page holds the install panel, the filter sheet and the phone rules; `sw.js` says `tender-radar-v11`;
`/manifest.json` answers 200 as `application/manifest+json` with `id` `/`, "Tender Radar", `#1d2027` twice and the
four shortcuts; the four icons answer 200 as `image/png`; `X-Frame-Options: DENY`. Not seen: the signed-in page in
production, and the app on a real phone.

**Roll back.** `git revert` 089c53b and redeploy both sites; phones then take the old page on their next load.

---

## 2026-12-24 (late night): The NIC 2025 showcase is removed everywhere

**Instruction.** Owner, after asking why the "Contributor | NIC 2025" card was on the Opportunities page: "Remove
everywhere. Drop the card, the sidebar entry, the tab and the bundled PDF". The showcase was in the app as found on
2026-11-28 (first commit); it was never a tender.

**Removed.**
- `dashboard.html` (about 510 lines, 184 KB to 165 KB): the showcase's styles; the "National Publications" sidebar
  entry and the sidebar banner; the card above the tender list; the card on the documents page; the whole tab with
  the embedded PDF and the list of officers; the mobile-navigation entry; and the script that special-cased the row
  (`NIC_ID`, `counted()`, the three document-button exceptions, the `nic-preview` action). An old `#nic` link opens
  the tender list.
- `app.py`: the routes `/NIC_2025_Final.pdf`, `/api/nic-pdf`, `/nic_2025_banner.png`, `/icons/nic_2025_banner.png`
  and the branch of `/api/doc` that served the PDF without sign-in. No file of the app folder is a document any
  more: `docfetch.LOCAL_FILES` is gone and `valid_doc_value` accepts web links only.
- Cloudflare mirror: the two files left `STATIC` and the build's copy list; the worker's own `/api/nic-pdf` answer
  is gone. `sw.js`: the banner left the pre-cache list and the cache is `tender-radar-v10`, so phones drop the old
  cache (the banner and any offline copy that still holds the row).
- Files deleted from the repository (they stay in git history): `NIC_2025_Final.pdf` (root and `tender_dashboard/`,
  5.1 MB each), `tender_dashboard/nic_2025_banner.png` and `tender_dashboard/icons/nic_2025_banner.png` (0.75 MB
  each).

**The stored row is kept and hidden, not deleted.** `nic:2025` (source MoSPI, kind Publication, open until
2030-12-31, relevance 30) is in every database and in `seed.db`, and the PC's push mirror sends every open row, so a
deleted row would come back. `lifecycle.RETIRED_IDS` skips it in `app.rows()` (the page, the exports, single-tender
calls) and in `tenders.alert_worthy` (alerts and reminders). No production data was written.

**Also touched.** `tools/preview_safe.py`: its first sample row used the bundled PDF as a document; it now points at
an allowed portal host, which the preview cannot reach, so it shows the failure message instead.
`DEPLOYMENT_GUIDE.md` section 4: smoke test 6 now expects 401. Left as it is: the page's CSP still allows
`frame-src 'self'` and `object-src 'self'`, which only the removed preview used.

**Evidence.**
- `python -B -m pytest`: 591 passed, 1 skipped. New `tests/test_showcase_removed.py` (11 tests): no trace in the
  page, the worker, the build or `sw.js`; the four addresses answer 404; the files are gone; the seed's row is
  stored but not listed, exported, served or alerted; a pushed copy loses its local document value. The worker's
  Node tests: the two file addresses answer 404 without any fetch, `/api/nic-pdf` is forwarded like any API call.
- Safe preview (`tender-preview-safe`): the page loads with five sections and five sidebar entries, no element,
  text or request of the showcase, no console error from this load; the documents page lists its two rows; at
  375 px the bottom navigation has five equal entries and nothing overflows. The PC app was not running (port
  8090), so no old server was left serving the new page.

**Deployed.** Commit e222d0a, 2026-12-24 10:31 UTC: Vercel (`tender-radar-i80y945ed-adinos.vercel.app`, target
production, Ready), then Cloudflare (`b19bd92b`; the build holds the page, `sw.js`, the manifest and seven icons).
Smoke tests without cookies on both sites: `/api/health` ok with the same `last_refresh_at` as before the deploy
(1798082005); `/api/data` 401; `/api/me` `"user": ""`; the page's hash equals `dashboard.html` (`43c88547208b`)
and the page holds none of the showcase's words; `sw.js` says `tender-radar-v10`; `/NIC_2025_Final.pdf`,
`/nic_2025_banner.png` and `/api/nic-pdf` answer 404; `/api/doc?id=nic:2025&which=bid` answers 401;
`X-Frame-Options: DENY`; a path outside the API on the mirror 404.
**Seen and left:** on the mirror only, `/icons/nic_2025_banner.png` answers 200 with the dashboard page (text/html),
as does any made-up name under `/icons/`: Cloudflare Pages falls back to the page for a file it does not have and
the worker passes that on. The image itself is gone. On Vercel the same address answers 404.
**Not seen:** the signed-in page in production (no sign-in from here); that the stored row is hidden there rests on
the tests and the preview.

**Roll back.** `git revert e222d0a` and redeploy Vercel, then Cloudflare (`npm run deploy` in
`tender_dashboard/cloudflare/`). The revert restores the four files from git history; no data changed.

---

## 2026-12-24 (night): REL-16 adopted: rule R10 is in the scorer

**Instruction.** Owner: "manager approved, apply the patch and deploy". This is the manager's sign-off the word
lists need (engineering notes, section 4), relayed by the owner; the list he approved is
`engineering/rel16/compare_2026-12-24.md`.

**Changed.**
- `tender_dashboard/relevance_v2.py`: `engineering/rel16/relevance_v2.patch` applied as it was reviewed (21 lines
  added, 3 comment lines replaced). Rule R10: "supply" followed by installation, delivery, erection, fixing,
  fitting, laying, testing or commissioning is goods wording whatever joins the words (not after
  water/power/gas/energy/electricity); "PMC" next to a municipal word earns nothing.
- `tests/test_phase9.py::test_port_equals_the_frozen_scorer`: score, themes and explanation must still equal the
  frozen scorer on every holdout row; the only difference allowed is R10's label among the goods words of an
  explanation (one goods row, score 0 either way).
- `tests/test_rel16_draft.py` became `tests/test_rel16.py`: "before" is the frozen scorer, "after" the scorer in
  force. New: every line the patch adds is in the scorer, the word lists other than the two PMC idioms equal the
  frozen ones, and a goods tender stored through `upsert` scores 0 and does not pass P5 while a real PMC
  assignment does.
- `engineering/rel16/relevance_v2_draft.py` removed (it is now the scorer itself). The proposal says "adopted".
- `tools/relevance_compare.py`: `--before <file>` compares any two scorer files (default: the one in force).

**Evidence.**
- The scorer in force equals the reviewed draft byte for byte (line endings aside), checked before the draft was
  removed.
- The comparison run again with the frozen scorer as "before" and the scorer in force as "after" gives exactly the
  signed-off list: 5,562 rows, 1 stops alerting, 0 start, 2 more scores move from 15 to 10, totals equal.
- `python -B -m pytest`: 577 passed, 1 skipped (the crypto vector test, which needs the `.venv`).

**What happens in production.** The rules changed, so the next refresh re-scores every stored tender by itself
(`rescore_if_rules_changed`, in slices on the cloud). Tenders that fall below 25 stop alerting; none can start.

**Still to watch.** The list was made without production data and without a new blind set, and state-portal
tenders are new to the app. After a few days of state runs, compare on a backup copy (command in the proposal).

**Deployed.** Commit bd40ea5, 2026-12-24 10:08 UTC: Vercel only (`tender-radar-cah1gny46-adinos.vercel.app`, target
production, Ready); neither the page nor the worker changed, so Cloudflare was not redeployed. Smoke tests without
cookies: `/api/health` ok on both sites with the same `last_refresh_at` as before the deploy (1798082005);
`/api/data` and `/api/notify/preview` 401; `/api/me` `"user": ""`; the page's hash equals `dashboard.html`
(`60e592f88a78`) on both sites; the NIC PDF 200; `X-Frame-Options: DENY`. **Not yet seen in production:** the
re-score happens at the next refresh (the 14:30 UTC cron, also the first cloud run of the CPPP and state readers);
nothing without a sign-in shows a score, so the rule's effect on the stored tenders was not observed.

**Roll back.** `git revert bd40ea5` and redeploy Vercel; the next refresh scores everything back (no data change
beyond the scores).

---

## 2026-12-24 (evening): REL-16 drafted for sign-off (scorer unchanged, nothing deployed)

**Instruction.** Owner: "Prepare the fix. Draft both word changes with a before-and-after alert list; deploy nothing".

**Done.** Everything is in `engineering/rel16/` and `tools/`; no file of the app changed.
- `relevance_v2_draft.py` and `relevance_v2.patch`: rule R10 for the scorer. "supply" followed by installation,
  delivery, erection, fixing, fitting, laying, testing or commissioning is goods wording whatever joins the words
  (not after water/power/gas/energy/electricity); "PMC" next to a municipal word ("PMC schools", "PMC limits",
  "Municipal Corporation (PMC)") earns nothing.
- `tools/relevance_compare.py` (new): scores rows with the scorer in force and a draft, applies policy P5 to both
  and writes the lists. It imports nothing of the app (the policy's word lists are read from `tenders.py` as text)
  and opens a database only as a clean copy, read-only.
- `compare_2026-12-24.md/.json`: 5,562 rows (seed database of 2026-11-26 read as a copy, the CPPP and Maharashtra
  fixtures of today, the labelled set). **1 tender would stop alerting** (the Maharashtra goods tender, 25 to 0),
  **0 would start**, 2 more scores move from 15 to 10; the labelled set keeps precision 0.906 and recall 1.0.
- `REL-16_PROPOSAL.md`: the two changes in plain words, the lists, the known cost (a study worded like a purchase
  loses 10 points, as with today's goods words), what the evidence does not show, and the steps to adopt or undo.

**Not done, by design.** The scorer in force is untouched (`tests/test_rel16_draft.py::test_the_draft_is_not_in_force`
pins that). No production data was read, the PC's `tenders.db` was not opened (its -wal/-shm files are present), no
new blind set was drawn. The alert policy's own goods list has the same comma gap for World Bank CS / UNDP RFP
notices; no row is affected, so it is described in the proposal and left out of the patch.

**Evidence.** `python -B -m pytest`: 577 passed, 1 skipped. New `tests/test_rel16_draft.py` (18 tests).

**Deployed.** Nothing. `main` is ahead of production only by files outside the Vercel bundle (`engineering/`,
`tools/`, `tests/`, the records).

---

## 2026-12-24 (later): The public state list no longer depends on the CAPTCHA switch

**Instruction.** The owner pasted an independent review of 35e510e (nothing to fix; two findings) without further
words. Finding 3 offered a small change; finding 1 is recorded, not acted on.

**Done.**
- `[captcha] automation = "off"` used to skip the whole "State portals (GeP)" step, the CAPTCHA-free public list
  included. Now the step runs while `[stategep] public` is on: `fetch_stategep._pass(captcha=False)` reads the
  rebuilt portals' public lists, never calls the CAPTCHA route, records every other portal as
  `CAPTCHA_UNAVAILABLE` / `switched_off` (not run) and lets the rotation move past it. With both switches off the
  step is gated as before and nothing is requested. Automation is on in production, so nothing changes there today.
- `refresh_steps` sends `captcha=False` to the GeP pass only when automation is off (fakes and callers that do not
  know the argument are unaffected). DEPLOYMENT_GUIDE section 7 describes both switches.

**Recorded, not changed (REL-16).** The review scored the 10 saved Maharashtra rows: 9 are dropped, one goods tender
("Supply, Installation and Commissioning of Desktop Computers ... For PMC Schools") scores 25 and passes P5.
Verified here: the comma keeps "supply installation" from matching, and "PMC" scores as project-management
consultancy. The scorer's word lists change only with a new blind holdout and the manager's sign-off.

**Evidence.** `python -B -m pytest`: 559 passed, 1 skipped. New: two refresh tests in `tests/test_refresh_phase1.py`
(public list read with automation off; nothing run with both switches off) and one pass test in
`tests/test_gep_public.py`; the fixture of `test_refresh_phase1.py` now forbids the CAPTCHA routes instead of the
whole pass.

**Deployed.** Commit cb5aa2c, 2026-12-24 about 09:00 UTC: Vercel only (`tender-radar-fh7hdfoj2-adinos.vercel.app`);
the page did not change, so Cloudflare was not redeployed. Smoke tests without cookies: `/api/health` ok on both
sites with the same `last_refresh_at` (1798082005); `/api/data` 401; `/api/me` `"user": ""`; the page's hash equals
`dashboard.html`; the NIC PDF 200. The 14:30 UTC cron is still the first cloud run of the CPPP and state readers.

**Roll back.** `git revert` this commit and redeploy Vercel (no page change, no data change).

---

## 2026-12-24 (afternoon): State portals from the rebuilt portal's public list (no CAPTCHA)

**Instruction.** The owner pasted the CAPTCHA solver audit (b9a0355: the solver is built, but no portal reaches it,
and no verified label exists) without further words. Its open point that needs no CAPTCHA work is a reader for the
rebuilt state portals. No live portal request was made in this step: the 40 approved requests were used in the
morning, and the reader is built from the Maharashtra answer saved then.

**Done.**
- `tender_dashboard/fetch_gep_public.py` (new): for a state portal, `GET /nggepnic_home_service/home/getToken`; if
  the answer is "Server is up" the host is a rebuilt portal and `POST .../home/get-home-page-active-tenders` (no
  body) gives its 10 latest tenders. Nothing is typed or submitted, no CAPTCHA is requested or answered, the
  certificate is checked, there is no impersonation. A host that answers anything else is left to the older route.
- `fetch_stategep._pass`: every portal of the slice is asked for that list first; the CAPTCHA route then runs for
  the portals that have none (cloud: at most `serverless_per_run`, default 2, as before). The cloud slice is
  `[stategep] public_per_run` portals (default 10, was 2). The next run starts with the first portal that did not
  get its turn. `[stategep] public = false` switches the public list off.
- Records: a portal read this way is `SUCCESS_WITH_RESULTS` or `SUCCESS_EMPTY` with reason `latest_only`, and
  Settings shows "OK: latest 10 only" with the note. A rebuilt portal whose list fails is a failure of its own and
  is not sent to the CAPTCHA route.
- Rows: id `<slug>gep:pub-<sha1 of reference|title, 16 hex>` (the list has no NIC tender id; its own `id` is an
  opaque token of unknown stability and is not stored), title, reference, deadline with time, link to the portal's
  home page. **No organisation, published date, value, documents or tender page**: those are behind the CAPTCHA.
- The register's entry for the rebuilt portals is now STATEGEP-14 (STATEGEP-5 was already a Phase 2 finding).

**Evidence.** `python -B -m pytest`: 556 passed, 1 skipped. New `tests/test_gep_public.py` (19 tests; fixture
`tests/fixtures/gep_public/2026-12-24/mh_home_active.json`). Page text checked in the safe preview.

**Deployed.** Commit 35e510e, 2026-12-24 about 08:40 UTC: Vercel (`tender-radar-psy8a1fsm-adinos.vercel.app`), then
Cloudflare (`2ab732f3`). This deploy also carries f18f7ea (SRC-23, migration 8: one new empty table), which had been
committed but not deployed. Smoke tests without cookies on both sites: `/api/health` ok with the same
`last_refresh_at` as before (1798082005); `/api/data` 401; `/api/me` `"user": ""`; the page's hash equals
`dashboard.html` of the commit; the NIC PDF 200. **Not yet seen in production:** the new CPPP reader and this state
reader first run in the 14:30 UTC cron of 2026-12-24. Check Settings, Sources & refresh: "CPPP" and the
"GeP: <portal>" rows ("OK: latest 10 only" marks a rebuilt portal).

**What this does not do.** It is a thin feed: 10 rows a visit, mostly works and goods that the relevance filter
drops, and only on portals that have moved to the new app (unknown how many of the 31). The same tender read later
through the CAPTCHA route or CPPP would be a second row (different id). The CAPTCHA solver, its labels and its
thresholds are untouched; the audit's items 1, 3 and 5 (live solving, labelled CAPTCHAs, solver keys) are the
owner's to arrange.

**Roll back.** `[stategep] public = false` in `config.toml` and redeploy Vercel, or `git revert` this commit.

---

## 2026-12-24 (latest): CAPTCHA solver audit (offline): built, not in use, portals block before CAPTCHAs

**Instruction.** Owner: "is our captcha solver working and coming usage? if not why? do audit of our captcha solver
on these tender and if not bypassing then train it and solve it and resolve this issue, the main purpose is not being
served if this is not happening". Offline audit only: no live portal request, no training, no model/config change, no
deploy.

**Found.**
- The solver code and bundled weights load and pass their offline tests. `tender_dashboard/models_quant/`
  `rescrnn_{cppp,gep}_int8_noconv.onnx` (37 MB each; the old all-int8 files are the ones `.vercelignore` leaves out)
  are shipped; `tools/asset_manifest.py check`: 319 recorded, 0 changed, 0 missing, 0 new. Offline runs: the GeP
  model reads the three saved NIC fixtures as `kpbzp`, `spfn13`, `hyxhc6`; on `data/cppp_real` (labels are the old
  model's own `model_text`) the CPPP model agrees 9/12.
- In practice the solver is not being used and no portal has been solved:
  - CPPP needs no CAPTCHA since the rebuild: `fetch_cppp2.py` reads the public lists and the step is not
    CAPTCHA-gated (`tenders.py:2905-2911,3038-3039`).
  - Local `tender_dashboard/tenders.db` (last refresh 2026-12-05): all 24 tried `GeP: <portal>` rows have
    `last_successful` empty and `count` 0. Outcomes: `CAPTCHA_UNAVAILABLE`/`captcha_blank` (no usable image:
    "Portal Maintenance" / "Important Notice ... under maintenance" pages, Goa 403), `ACCESS_RESTRICTED`
    (maintenance), `TIMEOUT` (MH, UP), `NETWORK_FAILURE` (TN reset). The step's last result was
    `ACCESS_RESTRICTED`/maintenance, 7 of 7 failed. `diagnostics/` holds the maintenance/403 pages saved 2026-12-05.
  - `server_8000.log` is from 2026-10-05: 19 `/solve` calls total (14 `fast`, 5 `cppp`), **0 `stategep`**. The
    FastAPI solver (`server.py` on the PC, port 8000) is not part of the Vercel app; the cloud GeP step solves
    in-process (`fetch_stategep.py:533-625`).
  - Verified feedback has never been written: `feedback/` holds only the 210 October `unverified_self_label` PNGs
    (no `.json` sidecars, no `rejected/`). The PC GeP flow posts labels to the local solver's `/feedback` only when
    it has a solver URL and an API key (`_GepSolver.label`, `fetch_stategep.py:186-197`); this workspace has neither
    `CAPTCHA_API_KEY` nor `[captcha] api_key` nor `config.local.toml`. The cloud GeP flow
    (`fetch_portal_serverless`) has no label call at all.
- Real accuracy is poor: the only portal-verified real GeP image (`tests/fixtures/stategep/captchas/manual_captcha.png`,
  human answer `jkp3zp` accepted by NIC on 2026-10-05) is read `kpbzp` (5 characters, confidence 0.87) and refused
  by `captcha_image.answer_problem()` (length). The adversarial re-check's visual labels on 6 real NIC fixtures put
  the model at 3/6 exact (engineering/baseline-2026-11-28/notes/captcha_ml_cml2_verify.md). The GeP model was already
  trained on 25k synthetic GeP images (~95% synthetic); the synthetic-to-real gap remains. There is no real
  portal-verified accuracy for the CPPP model, and thresholds stay uncalibrated (`min_confidence = 0`).
- `models/thresholds.json` has no `stategep` key; `server.py` hard-codes a 0.80 default, which the fetchers ignore
  while `min_confidence` is 0.

**Done.** Documentation only: this entry, a memory bullet in section 0 and a note in the issues register. No code,
config, model, weight, threshold or data file changed.

**Evidence.** `python -B tools/asset_manifest.py check` -> 319 recorded, 0 changed, 0 missing, 0 new. `python -B -m
pytest -q tests/test_phase3.py tests/test_phase4.py tests/test_solver_server.py` -> 73 passed in 80.75s. Local DB and
`seed.db` opened only as temp copies; `server_8000.log`, `diagnostics/` and `engineering/` read in place. No live
portal request, production read/write, push or deploy was made.

**Deployed.** Nothing: documentation commit on `main` only (post-commit hook pushes to GitHub).

**Not done.** Any live probe/solve/label collection needs a per-session written approval naming the portals, request
cap and purpose, and covering CAPTCHA solving on live pages. Training/calibration needs independently labelled real
CAPTCHAs: only 1 portal-verified real GeP label exists, and the 210 old `feedback/` files are `unverified_self_label`
and must not be used. A reader for the rebuilt state portals (STATEGEP-14; new `/nggepnic_home_service/...` app) has
to exist before any CAPTCHA can reach the solver, because today the tried pages answer maintenance/403/blank. The
latest cloud-side source health (live Blob DB) was not read from development; the owner can read Settings -> Sources
& refresh for the cloud `State portals (GeP)` / `GeP: ...` rows. Owner actions: (1) check those cloud rows; (2) if a
bounded live collection is wanted, approve portals/caps/purpose in writing; (3) to collect labels from the PC worker,
set the solver's `API_KEY` and the client's `CAPTCHA_API_KEY` (or `config.local.toml [captcha] api_key`) to the same
value (credentials are not changed here); (4) approve/provide human labels for real GeP CAPTCHAs for a candidate
fine-tune and later threshold calibration.

**Roll back.** `git revert` this documentation-only commit; there is no code or data migration to undo.

---

## 2026-12-24 (later): SRC-23: honest static sources, stable ids, enrichment back-off

**Instruction.** The same day's audit instruction ("understand this project from scratch and do full audit of it ...
do testing and find solutions and update it"): close the remaining safe, code-only findings of the static-source
group SRC-23 offline, with no live portal requests and no deploy. Hosting stays on Vercel with the Cloudflare mirror
(owner: "vercel is fine").

**Found.**
- Most static fetchers returned `[]` on a failed request or a changed page, and the page's records were signalled by
  only five of them, so a block page, an error page or a layout change read as an empty success. DPIIT and ADB
  swallowed every error; SAIL, EEPC, AIIB and the Playwright pages looked the same as an empty portal. Error pages
  ("503 Service Unavailable") could be stored as tender titles.
- Several ids came from fields that move or are cut short: EEPC hashed the deadline (a moved date made a new row),
  REC cut titles at 220 characters (two long tenders collided), Coffee Board hashed the posting date, DGFT hashed a
  missing PDF or reused its key, NIFTEM and UNIDO hashed the posting date or type when no link or number was
  present, UNDP cut references at 24 characters, ADB used a salted `hash()` for feed items and labelled every row
  "India".
- `dates.py` read "15 Dec 17:00" as the year 2017 and did not read ISO datetimes ("2026-12-15T10:00:00Z").
- `enrich_from_docs()` read the same top-ranked documents again every week forever; a failed download left no record
  anywhere, so the per-run cap was spent on the same rows.

**Done.**
- `tender_dashboard/fetch_static.py`:
  - DPIIT, EEPC, SAIL, AIIB and the Playwright fetchers (SIDBI, IIFT, UNIDO, ITC) now raise `OutcomeError` or return
    `Partial` with the HTTP status, JSON/shape error or network cause; DPIIT's media lookups are capped by
    `max_details`, stop before the run deadline and note failed lookups; Playwright browsers close in `finally`;
    `_detail_title` refuses non-2xx pages and error headings (`ERROR_TITLES`).
  - Structural record signals (`_signal_records`, `_rows_with_cells`, `_pdf_anchors`) count what a page shows before
    it is parsed (never before a keyword, date or other business filter), so records none of which parse become
    `PARSE_FAILURE`. `RecordingSession` carries the run deadline (`fetch_static_all` sets it) and records statuses
    and errors from the curl_cffi and Playwright paths too; the recording helpers skip errors already noted by the
    session.
  - New id formulas keep the old ids reachable: REC `md5(title[:600])` (legacy `md5(full title)`), Coffee Board
    `md5(title[:600])` (legacy `md5(published+title)`), NIFTEM `md5(href)` else `md5(title|published)` (legacy
    `md5(href)`/`md5(title)`), DGFT `ref or pdf or title|published` (legacy `md5(pdf)`), UNIDO native event number
    else `md5(title|type)` (legacy `md5(title+when)` when no number), EEPC `md5(ref or title[:600])` with
    `legacy_id` for the old ref+title+deadline formula and `legacy_ref` = reference, UNDP the whole reference
    (64-character key) and typed `notice_`/`nego_` page keys (legacy 24-character slug). `_sail_dt` uses
    `dates.parse_date` only (numeric dates day first).
- `tender_dashboard/tenders.py`:
  - `upsert()` matches an incoming item to an existing row by `legacy_id` (string or list) and by
    `(source, reference)` when `legacy_ref` names exactly one stored row, then updates that row in place under its
    existing `id`. Both keys are stripped before storing; no row is re-keyed or merged.
  - UNDP keeps the whole reference in its key. ADB: notices keep `md5(title+published)`, feed items use
    `md5(link or title)` with `adb:<title prefix>` as `legacy_id`; the notices page and two feeds are checked for
    status, emptiness and shape; one working source returns `Partial` (the error names the failure), all failing
    raises `OutcomeError`; locations come from `detect_region`, not a fixed "India".
  - `enrich_from_docs()`: every try is recorded in `enrich_attempt` (updated, nothing new, errors included); the
    wait is 7 days, doubling to 56 while nothing new comes of the document, back to 7 on a new version or filled
    fields; rows read before migration 8 fall back to the DOC-8 week, and the `now` given to `_enrich_due` is used
    by that fallback.
- `tender_dashboard/dates.py`: ISO datetimes parse ("2026-12-15T10:00:00Z"); a time after a missing year
  ("15 Dec 17:00") is no longer read as a year.
- `tender_dashboard/migrations.py`: migration 8 adds the empty `enrich_attempt` table (additive only); `LATEST = 8`.

**Evidence.** `python -B -m pytest`: 537 passed, 1 skipped in 187.26s (the skip is `tests/test_cppp_public.py:40`,
which needs `cryptography`, missing under the system Python). New `tests/test_src23_fixes.py` (30 tests, offline:
fake HTTP/curl_cffi/Playwright sessions and temp databases) covers dates and error pages, recording helpers, AIIB
shape/signal, DPIIT fingerprint/media cap/deadline/errors, EEPC ids/errors, SAIL partial/all-fail/signal,
REC/Coffee/NIFTEM/DGFT ids, UNIDO/ITC, missing Playwright, the deadline hand-off, `upsert` legacy matching,
UNDP/ADB ids and failures, enrichment back-off and migration 8 fresh/upgrade. No live portal request, push,
publish or deploy was made.

**Deployed.** Nothing: commit on `main` only (pushed to the private GitHub copy by the post-commit hook); deploys
need the owner's approval.

**Not done.** The audit's "no alert when a source stays broken" is deferred: Source health stays display-only
(`sourcehealth.py:14`), no send path was added, because changing notifications needs
`/api/notify/preview?compare=<policy>` and the pending manager sign-offs (CHG-1/2/11, CHG-4/7, SRC-16). The state
portals (STATEGEP-14), SYNC-1 (D23), the sign-in password change and the other open register items are unchanged.

**Roll back.** `git revert` this commit; migration 8 only added the `enrich_attempt` table, which older code ignores
(no data migration to undo). Existing rows keep their ids either way.

---

## 2026-12-24: Full audit, CPPP rebuilt-portal fetcher, data and sign-in fixes

**Instruction.** Owner: "understand this project from scratch and do full audit of it", then "i want you to fix this,
see if only cloudflare could be used and the main purpose must be solved ... do testing and find solutions and update
it". Live portal contact was approved in the session: at most 40 read-only requests to eprocure.gov.in and up to 3
NIC state portals, nothing submitted, no push to production. All 40 were used (eprocure.gov.in and
mahatenders.gov.in); the pages are kept outside the repository, the decoded lists are in
`tests/fixtures/cppp2/2026-12-24/`.

**Found.**
- **CPPP was rebuilt** ("GeM-CPPP 2.0"). The old search page `cppp/latestactivetendersnew/cpppdata` answers 404, so
  the CAPTCHA fetcher `tenders.fetch_cppp` can never work again (this, not the solver, is why CPPP delivered nothing).
  The new site is a single page that reads JSON from `/cppp/cpppapi`. Its Active Tenders page loads the whole central
  and state lists on opening with no CAPTCHA; only its Search button asks for one.
- **The NIC state portals are being rebuilt too** (seen on mahatenders.gov.in and on eprocure.gov.in/eprocure/app:
  a new single-page app with the service `nggepnic_home_service`). The pages `fetch_stategep.py` reads
  (`?page=FrontEndLatestActiveTenders`) answer "session expired". On the new portal the Active Tenders list, Tenders
  by Organisation and the tender detail are each behind a server-checked CAPTCHA; only the home page's 10 latest
  tenders (title, reference, closing date, no organisation) are public. **Not fixed**: see STATEGEP-14 in the register.
- The last commit (4d28c3d, the logo) had not been deployed to either site.

**Done.**
- `tender_dashboard/fetch_cppp2.py` (new): reads CPPP's public central and state lists (one request each, no CAPTCHA,
  no keyword or filter ever sent, certificate checked, no impersonation), matches the `[cppp] keywords` locally, and
  asks for the detail (value, EMD, location, tender category, the link to the publishing portal) of matching rows,
  `[cppp] detail_cap` per run (default 15), skipping rows that already have it. The "CPPP" refresh step uses it on
  the PC and in the cloud and is no longer CAPTCHA-gated. Old NIC-format ids keep their form (`CPPP:2026_..._1`);
  other tenders are keyed by the portal's record number (`CPPP:id-<n>`). Live run on 2026-12-24: 313 central and 12
  state rows read, 19 matched, newest published 2026-12-22. `cryptography` is now named in `requirements.txt`.
- Push (`tenders.push_rows`, `app.push_tenders`): each row carries when the PC last saw and changed it. A copy older
  than what the live app read itself (6 hours or more) only fills empty fields and never moves `last_seen`; `last_seen`
  is the PC's time, not the push time. New pushed rows wait for a phone alert from the live app.
- Deadlines (`tenders.upsert`, `set_override`): expiry is judged on the deadline in force, so a later date set by hand
  keeps a tender open; a scrape without a date no longer flips an expired row open and closed; expiry never replaces
  "awarded" or "cancelled"; a later manual date re-opens a tender that only expiry had closed (audit kind `reopened`).
- New-bid alerts: new ids wait in `meta.alert_pending` (committed with the rows) until the alert is sent, so a
  stopped run no longer loses them. A failing push send no longer stops the inbox entry.
- Sign-in: the cookie's first field is `v2`, not the sign-in id; `/api/me` and `/api/login` return `"user": ""`.
  Cookies in the old format still work and are replaced on the next API call, so nobody is signed out.
- Static portals: results with failed requests are recorded as `partial` with the error; on the cloud no portal is
  started within 25 s of the run's end, and the rotation continues with the first portal not reached.
- Money fields: only an empty field is filled (never a stored or manual value); a page is not re-read for 14 days;
  documents and the CPPP list page are skipped.
- Page: "Closing soonest" no longer empties a view that has no live tenders; the open panel follows a reload; a
  sign-out that the server did not confirm says so; Downloads follows "Relevant only". `X-Frame-Options: DENY` on
  every response (Vercel and the Cloudflare worker).

**Evidence.** `python -B -m pytest`: 507 passed, 1 skipped (the encoding vector needs `cryptography`, which the
system Python lacks; it passes under `.venv`). New: `tests/test_cppp_public.py` (10), `tests/test_fixes_20261224.py`
(16), two session tests in `tests/test_app_phase1.py`. Page checked in the safe preview (no console errors).

**Deployed.** Commit c902036, 2026-12-24 about 05:07 UTC: Vercel (`tender-radar-rbt608lqs-adinos.vercel.app`, the
first `vercel deploy` answered "Not authorized" and the retry succeeded), then Cloudflare (`7ba66c33`). Smoke tests
without cookies on both sites: `/api/health` ok with the same `last_refresh_at` as before the deploy (1798082005), so
no fall-back to the seed; `/api/data` 401; `/api/me` `"user": ""`; the page's hash equals `dashboard.html` of the
commit; `/icons/logo.png` 200 (it was 404: the logo commit had never been deployed); `X-Frame-Options: DENY`; the NIC
PDF 200. **Not yet seen in production:** the first cloud run of the new CPPP step is the 14:30 UTC cron of
2026-12-24. Check Settings, Sources & refresh, CPPP after it; from Vercel's address the portal may answer differently
than it did from this PC.

**Cloudflare only?** Researched against Cloudflare's documentation on 2026-12-24. Python Workers cannot run this app
(no onnxruntime or curl_cffi, 128 MB). Cloudflare Containers can, with the database in R2: about 3-4 days of work,
about $7-12 a month (Workers Paid is required), and one open risk: nothing pins outbound traffic to India, which the
government portals may require. **Owner's decision, 2026-12-24: "vercel is fine".** Hosting stays on Vercel with the Cloudflare mirror; no
migration and no egress test.

**Not done.** The sign-in password was typed into the chat and is unchanged (credentials are the owner's to change).
SYNC-1 (concurrent cloud writes), unpinned dependencies, the CSP still report-only, and the audit's lower-priority
items remain as listed in the register.

**Roll back.** `git revert` this commit and redeploy; or promote the previous Vercel deployment and roll back the
Cloudflare one (DEPLOYMENT_GUIDE section 5). Old-format cookies keep working either way.

---

## 2026-12-05 (evening): New logo

**Instruction.** prashantj27 (collaborator): "change the logo of tender radar to something better", then supplied
the artwork to use: a light bulb holding a target, with radar waves (teal and orange). "no need to test or review. i
will check manually".

**Done.**
- `tender_dashboard/icons/logo-source.png` is the supplied artwork (213x226 px). `generate_pwa_assets.py` now builds
  every icon from it instead of drawing the old radar. The artwork is small, so it is redrawn at 10x first (smooth
  upscale, each pixel snapped to the logo's teal or orange) and the 512 px icons stay sharp. Regenerated on white:
  `icon-192`, `icon-512`, `icon-maskable` (logo inside the safe zone), `apple-touch-icon` and `favicon`; new:
  `logo.png` (transparent) for the page.
- `dashboard.html`: the sidebar, the mobile header and the sign-in screen show `/icons/logo.png` on a white tile
  instead of the gold clock-like mark. It is a new file name, so no cached copy of the old mark can show. No inline
  script changed, so the CSP hashes are unchanged. `CACHE_NAME` stays v9: the service worker fetches icons
  network-first.

**Not done.** Tests and review, at the requester's instruction. Not deployed: deploys go from the owner's PC.
Browsers may keep the old favicon and app icons for a while (the app sends icons with a 7-day cache), and an
installed app keeps its old icon until Chrome refreshes it (Android) or it is added to the home screen again (iOS).

**Roll back.** `git revert` this commit, then redeploy.

---

## 2026-12-05 (afternoon): The code pushed to a private GitHub repository

**Owner's instruction.** "is it deployed on github", then "push here" (the Jatinsingh212 GitHub account).

**Done.**
- Before the push, every file version in the history (618 blobs, all 53 commits) was scanned against the known
  credential values (`VERCEL_OIDC_TOKEN`, `CRON_SECRET`, `push_key`) and token patterns. Nothing was found. Six lines
  that looked like key assignments were read: all code references or test placeholders.
- `config.toml`, the `.env` files, `.vercel_deploy_token`, `gem_session.json` and the databases are all ignored.
- Private repository `Jatinsingh212/tender-radar` created; `main` pushed (`e8be74e`) and set to track `origin/main`.
- This repository's git config: the GitHub CLI as credential helper, user name Jatinsingh212 (the CLI's active
  account is another one, left as it was). How to push: DEPLOYMENT_GUIDE.md section 9.
- Decision D2 ("local git, no remote") is marked changed in the engineering memory; PROJECT_ARCHITECTURE.md updated.

**Not changed.** Deploys still go from this PC to Vercel and Cloudflare through their CLIs. GitHub is not connected
to either.

**Every commit pushed** (owner: "push every commit to github from now on").
- `tools/install_hooks.py` now also installs a post-commit hook. It pushes the current branch to `origin` as
  Jatinsingh212, using `gh auth token --user` for that command only, with a 120 s limit.
- It never forces, and it skips a detached HEAD (rebase). A failed push is reported and the commit is kept;
  the next push carries it.
- The commit that recorded this was the first one pushed by the hook.

---

## 2026-12-05 (afternoon): CPPP's maintenance named; GeM's dropped connections retried

**Owner's instruction.** "fix the CPPP 404 and GeM connection failures". The owner approved a capped live check:
CPPP at most 10 public page loads (no CAPTCHA, no search), GeM one normal run of its 38 searches, timed, saved to a
throwaway database. Used: CPPP 3 loads, GeM 1 run.

**What the checks showed.**
- **CPPP is down for emergency maintenance.** Every eprocure.gov.in address, the CPPP home page included, forwards to
  `eprocure.gov.in/Announcement.html` ("Due to an emergency situation, the portal is currently under maintenance").
  The search page itself answers a bare 404, which is why runs reported "HTTP 404" for every keyword. The address
  is right; nothing on our side can bring results back until CPPP returns.
- **GeM closes connections we try to reuse.** 75 requests in 56 s, 34 of them "Remote end closed connection without
  response" (20 searches, 14 token pages), each failing within 0.4 s, so GeM was never asked. GeM closes an idle
  connection in under 2 s, sometimes right after an answer. Every search after the 2 s pause went out on a dead
  connection, and its retry fetched a new token at once. Result: 18 of 38 searches failed, and 156 bids were read.

**Fix** (`63c56a2`, `tender_dashboard/tenders.py`).
- **CPPP:** when the search form is missing, the page is checked for a maintenance notice. If the page is an HTTP
  error, CPPP's home page is loaded once per run to tell maintenance from a moved page. Maintenance is reported as
  ACCESS_RESTRICTED / maintenance, with the notice's own words. The other keywords are recorded as "not searched",
  and the run leaves CPPP after 2 requests instead of 404 on every keyword. A 404 with a healthy home page is still
  reported as `http_404`. Each run tries again.
- **GeM:**
  - Every request opens its own connection (`Connection: close`).
  - A dropped connection is retried after 1.5 s and then 4 s, with the same token, because the request never reached
    GeM. Only an error answer fetches a new token.
  - The token page is retried the same way.
  - `[gem] search_attempts` sets the tries per search: 3 on the PC by default, 2 on the cloud, whose run has a time
    budget.
- **Tests:** `tests/test_portal_fixes_20261205.py`, 10 tests. The CPPP tests use the real maintenance and 404 pages,
  saved in `tests/fixtures/cppp/2026-12-05/` (no tokens). The GeM tests replay the timed run's pattern: every first
  try drops, every search still succeeds, and the token is fetched once. 480 passed.

**Deployed.**
- Vercel `tender-radar-j45zcop2m`, production alias.
- Smoke tests passed: health 200 on both sites, with `last_refresh_at` 1796458587 unchanged; `/api/data` 401; NIC
  PDF 200; headers present; no log errors.
- Cloudflare was not redeployed, because no page file changed; its API forwards to Vercel.

**The PC app stopped.**
- It was found not running at 14:00. Its refresh had begun at 13:37:15, and the database was last written at 13:38.
  That run saved nothing: source health and `last_refresh` still date from 2026-11-30 18:02.
- No Python crash was recorded in Windows' Application log, and its console window was gone. The cause is unknown;
  closing the window is the likeliest.
- Nothing from this session stopped it.
- The PC sources (CPPP, GeP, and GeM's longer run) need the app running, now with this fix.

**PC app started again, and its first run on the fix.**
- The owner said "Yes, start it". The database was backed up first (`backups/local/tenders-…-restart2`, with its
  WAL; quick_check ok, 5,618 rows). The app was then started at 14:05 through the one-off scheduled task.
- The app's own retry would have waited until 14:37, because the 13:37 run was interrupted. The owner said "start the
  refresh now", so it was started at 14:10 through `/api/refresh`. A run started by hand sends no new-bid alerts.
- The run finished at 14:28:49, in 1,074 s:
  - 379 new tenders and 20 updated. 22 of the new ones score 25 or more: 16 GeM consultancy bids, plus EXIM Bank,
    NTPC, AIIB and ITC.
  - Pushed to the live site at 14:28:35: 577 rows sent, no error.
- **GeM:** 35 of 38 searches worked, against 18 to 19 failing before. It read 272 bids, 207 of them new. The 3
  failures were still dropped connections after 3 tries.
- **CPPP:** ACCESS_RESTRICTED / maintenance, with the notice quoted. All 15 keywords are marked not searched.
- **Other failures:** GeP 7 of 7 (6 NIC maintenance, Goa blank CAPTCHA); static portals rec (timeout) and npc
  (http_404).

**Rollback.** `git revert 63c56a2`, then redeploy Vercel, or promote `tender-radar-8rbykiy4v`.

---

## 2026-12-05: Latest tenders first; only relevant bids at the top and in alerts

**Owner's instruction.** "fresh tenders are still not coming at first and now i'm getting unnecessary bids and all
which shouldn't be the case, my initial project purpose was not this, try to understand and fix these changes".
(On 2026-11-26 the owner had already asked for the latest bids at the top.)

**What was wrong** (from a copy of the PC's database, last run 2026-11-30 18:02):
1. **Order.** The feed sorted by "Best match" by default, so high-scoring older tenders came before new ones. The
   Open view and "View all" also fell back to best match.
2. **Unwanted bids at the top.** The "Latest bids" and "Closing soon" strips, the inbox and the bell showed every
   open tender, goods and works included (FE-7 had made relevance there opt-in, off).
3. **The score itself.** v1 rated goods as relevant: "Study Table, Study Chair" (Studies theme), "ECG Machine with Raw
   Data Export" (Exports), tents, furniture, gloves. Of 397 open tenders scoring 25 or more, v2 keeps 142.
4. **Alerts.** P1 was in force: every open tender. The last PC run would have sent 126 new-bid lines and 350
   reminders due.
5. **GeM dates.** GeM gives a scheduled start date, up to a day ahead, as `published`, which put those bids above
   today's.
6. **Not code:** the PC app has not run since 2026-11-30 18:02 (no process, no refresh after that). The PC-only
   sources (static portals, CPPP, GeP, documents) bring nothing new until it is started again. The cloud refreshed
   at 08:41 today.

**Changed** (commit `e964c97` on `main`):
- Page: "Latest → oldest" is the default and the first option; the Open view and "View all" keep the person's own
  order. "Relevant only" applies to the strips, inbox and bell by default. Each device moves to these defaults once
  (`prefs_v` 2); later choices stick.
- Posting day: the portal's date, but never later than the day the radar first saw the tender.
- `[relevance] scorer` defaults to v2; `"v1"` brings v1 back. v1 stays in `score_detail["v1"]`, and the comparison
  panel now reads it from there.
- `[notify] policy` defaults to P5; `"P1"` brings P1 back. With v2 scores, the last PC run's new-bid lines go from
  126 to 8 and reminders due from 350 to 55.
- Settings texts say what is in force and how to go back.

**Evidence.**
- Tests: 470 passed. New: four goods titles v1 passed and v2 leaves out, the latest-first order under node (a GeM
  start date a day ahead, an old notice found today), the page defaults and the one-time move.
- Safe preview: "Latest → oldest" selected, `prefs_v` 2 stored, the strips relevant only, the new rule texts in
  Settings, no console errors.

**Deployed.**
- Vercel `tender-radar-8rbykiy4v` (Ready, aliased), then Cloudflare `f4bdb3d2`.
- Smoke test: health 200 on both sites with `last_refresh_at` 1796440306 unchanged; `//example.com/` 404; page 200 on
  both with the new defaults; `/api/data` 401; NIC PDF 200; CSP hashes match the served page on both; no errors in
  the deployment log.
- Production scores change at the next cloud refresh (cron 14:30 UTC), which rescores every row once because the
  rules hash includes the scorer. Until then the stored scores are v1's.

**PC app restarted** (owner: "Yes, restart it").
- Backup first: `backups/local/tenders-20261205-133705-restart.db` (quick_check ok, 5,582 rows). The app was not
  running and the WAL was empty, so the main file was complete; `tools/backup_local.py` refuses while `-wal`/`-shm`
  exist, so it was copied by hand.
- Started at 13:37 through a one-off scheduled task (`TenderRadarStartOnce`: interactive, no time limit, deleted
  right after the start; the app kept running). It listens on 127.0.0.1:8090 and began its refresh about a minute
  later, on the new code (v2 scores, P5 alerts).

**Cloud refresh** (owner: "press refresh on the site now"; the owner signed in to the browser pane, I pressed
Refresh at 13:44, after checking that the PC run was still on the static portals, far from its push).
- Finished at 13:46:27 in 148 s, saved, nothing left out. 47 new tenders, 2 updated. The full v2 rescore fitted in
  that one run.
- Open tenders scoring 25 or more: 539 before, 144 after (2,333 open).
- The top strip before: scalpel handles, an edge AI computer, election tents, a server rack, a thermal analyser.
  After: eight consultancy notices (EXIM Bank, NTPC, SAIL, GeM consultancy hiring).
- The page reads the alert rule as P5.
- Failures, unchanged from before: GeM 19 of 38 searches (connection), DEA (tls), CPPP (HTTP 404), DNHDD GeP
  (maintenance), Ladakh GeP (blank CAPTCHA).

**Rollback.**
- One behaviour: `[relevance] scorer = "v1"` or `[notify] policy = "P1"` in `config.toml`, then a Vercel redeploy.
- All of it: `git revert e964c97`, or promote Vercel `tender-radar-hhjb47q3e` and Cloudflare `4d46a75a`. Devices keep
  the moved preferences; the person can change them in the sort menu and Settings.

---

## 2026-11-30 (evening): Why the portals fail, from the PC's 17:38 run

**Owner's instruction.** "first fix the issues and problems".

**Done.**
1. **PC app.** It had died again about 12:05: my starts were cleaned up together with my shell. It now starts
   through a one-off Windows scheduled task, which is deleted once it has run. The app then runs under Task Scheduler,
   outside the tools.
2. **Evidence from normal runs only** (no extra requests to any portal), commit `6bb4b12`:
   - certificate errors keep their reason;
   - HTTP errors name the address and page title;
   - a GeP page without a CAPTCHA is described, and saved to `diagnostics/` on the PC.

   Also in `6bb4b12`: a cloud step that took longer last time than the time left waits for the next run.
3. **What the 17:38 run showed** (25 minutes, against 48 in the morning; 135 new tenders):
   - **GeP:** all 7 portals served the identical "Portal Under Maintenance - SERVICE TEMPORARILY UNAVAILABLE" page.
   - **CPPP:** answers 404 "Not Found" at its search page. It runs on the same eProcurement platform as GeP, so this
     is most likely the same maintenance; its address was not changed.
   - **DEA, NIRDPR and DC-MSME:** "unable to get local issuer certificate", meaning an incomplete certificate chain.
4. **Fixes** (`51242be`):
   - A maintenance page is reported as ACCESS_RESTRICTED / maintenance, and the portal is left after one try.
   - On Windows, a certificate refused only for an incomplete chain is retried once with the OS trust store, which
     fetches the missing intermediate as browsers do. Verification stays on, and an expired or wrong certificate is
     never retried.
5. **Tests:** 467 passed.

**Deployed.**
- Vercel `tender-radar-821ydqfro`, then `tender-radar-hhjb47q3e`.
- Cloudflare `4d46a75a`.
- The PC app restarted on the new code at 18:11; its next run is at 00:02.

**Still outside our control.** The NIC portals' maintenance, the ONGC and REC connection failures, and NPC's moved
page. Finding NPC's new address needs a look at its site, which waits for D8.

---

## 2026-11-30: After the plan: the PC restarted, failing portals stop early, the cloud run fits 300 s

**Owner's instructions.** In order: restart the PC app; check its refresh; make CPPP give up early; do the same for
GeP; test on Cloudflare directly (a cloud refresh started from the live page, which the owner signed in to).

**What happened.**
1. **PC app.**
   - It was not running.
   - Started at 10:49, it migrated `tenders.db` from version 0 to 7 (integrity ok, two backups).
   - Its first run (48 min) found 310 new tenders and pushed the full book to production (5,447 rows, accepted).
   - CPPP failed: every connection was reset, which cost 21 min.
   - All 7 GeP portals failed: no CAPTCHA image, timeouts, a reset.
   - The old code had reported both as "OK, 0 results" on 26 November.
   - The app also stopped at about 11:50. It had been started inside the tools' process group, and closed when that
     ended. It now runs from Explorer (`RUN_TENDER_RADAR.cmd`), outside the tools.
2. **CPPP early stop** (`93af1c0`).
   - After `[cppp] unreachable_after` (default 3) connection failures in a row with no page loaded in between, the
     remaining keywords are recorded as not searched.
3. **GeP early stop** (`b6278d7`).
   - After `[stategep] stop_after` (default 3) tries in a row without a CAPTCHA image or a connection, the portal is
     left for that run.
   - A CAPTCHA that appears resets the count.
4. **Cloud run past 300 s** (`995a1c2`, found by the test the owner asked for).
   - The refresh started from Cloudflare at 12:03 ended with "Task timed out after 300 seconds", and its results were
     never saved. Production stayed at its 08:44 copy, with nothing corrupted.
   - The causes:
     - the step budget (220 s) only stopped new steps from starting, and the last step overran it;
     - the first full rescore after Phases 9-11 came on top.
   - Every later cloud run would have failed the same way, because the full-rescore marker is saved only when the
     rescore completes.
   - Fixed:
     - a step budget of 190 s;
     - CPPP and the cloud GeP pass, and each GeP request, stop by the run's end;
     - the rescore works in slices that continue next run;
     - the notice links wait for the next run when the wrap-up is late (by 250 s);
     - the cloud "Refresh now" no longer waits for the answer. Cloudflare returns 524 after about 100 s while the run
       goes on; the page now watches for the results.
5. **Step order** (`6de8689`, test `c62c8b0`).
   - With a budget, the steps the last run left out go first (late steps stay last). A slow GeM or static pass can
     then no longer starve CPPP and GeP.

**Evidence.**

| Cloud run | Took | Saved | Notes |
|---|---|---|---|
| 12:03 | timed out at 300 s | no | |
| 12:18 | 211 s | yes | 39 new tenders; CPPP and GeP left out by the budget |
| 12:27 | 212 s | yes | CPPP first (HTTP 404 from the cloud, 15 keywords in 2.7 s); GeP capped (UP timeout, 47 s, stopped) |

- Document enrichment and money fields did not fit the cloud's budget. The PC runs them and pushes the rows.
- Tests: 462 passed.

**Deployed.**
- Vercel: `tender-radar-93z87f8yq` (CPPP), `tender-radar-2ac9kluwd` (GeP), `tender-radar-fbydlsqlj` (300 s, with
  Cloudflare `a92ac313`), `tender-radar-i80wvzfu1` (step order).
- The PC app restarted on each.

---

## 2026-11-30: Phase 12, dashboard (deployed to Vercel and Cloudflare)

**Owner's instruction.** Continue through all phases without stopping. The mobile PWA is preserved, and nothing
changes on the page unless someone asks for it.

**Changed** (commit `958317f` on `main`):
1. **Offline copy (FE-3).**
   - Service worker v9: the saved `/api/data` copy carries `X-Cached-At`.
   - It also answers when the server fails (5xx), not only when the network does.
   - The page says "Offline copy from <time>: changes may be missing".
   - The copy is keyed by URL, so polls carrying `If-None-Match` share it.
2. **Relevance for the top of the page (FE-7).** The Settings switch "Also for the top strips, inbox and bell" applies
   "Relevant only" there too. It is off by default.
3. **NIC showcase (FE-16).** It is matched by its exact id, still shown, and kept out of every count (stat cards,
   strips, inbox, bell, sources, states) and out of the exports.
4. **Search (FE-18).**
   - Words match word starts.
   - "Quoted phrases" match as written.
   - `source:` and `ref:` match those fields only.
   - Themes, kind, eligibility and notice type are searched too.
5. **CSP (FE-14), report-only for now.**
   - `Content-Security-Policy-Report-Only` is sent on both sites, with the same policy.
   - Inline scripts are allowed by sha256 hash: `app.page_csp` builds it on Vercel, and `cloudflare/build.mjs` writes
     it into the worker.
   - Everything else comes from the site, plus Google Fonts.

**Evidence.**
- Tests: 452 passed, 6 of them new.
  - The search is run under node on 13 cases.
  - The Cloudflare build is run in a temporary folder, and its CSP equals Vercel's.
  - The stat cards were found still counting the NIC row and were fixed.
- Safe preview:
  - no CSP report-only violations in the console;
  - the search and the switch work;
  - the offline banner shows at 375 px with no horizontal scroll.
- Asset check: none changed.

**Deployed.**
- Vercel `tender-radar-14wnagks5` (first try), then Cloudflare `ce043ffa`.
- Smoke test on both sites:
  - health 200;
  - the CSP header is present, and its hashes match the page actually served on both sites;
  - `sw.js` v9;
  - `/api/data` 401 without sign-in;
  - NIC PDF 200;
  - `//example.com/` returns 404 on Cloudflare and Vercel's own 308 to `/example.com/` on the same host;
  - no runtime errors.

**Next.**
- Turn the CSP from report-only into enforcement once the manager's devices show no reports.
- Check on the manager's phone, with approval.
- Rendering only the visible tab is still open.

**Rollback.**
- `git revert 958317f`, or promote Vercel `tender-radar-a3md8pc6h` and the previous Cloudflare deployment.
- The cache bump to v9 clears the offline copy once on each device.

---

## 2026-11-30: Phase 11, scheduling and performance (deployed to Vercel and Cloudflare)

**Owner's instruction.** Continue through all phases without stopping. Who is alerted and what is scored do not
change.

**Changed** (commit `e4054b9` on `main`):
1. **Serverless time budget (SYNC-4, SRC-14).**
   - The default is 220 s; `[refresh] budget_secs` overrides it.
   - A step that would start after the budget is not run.
   - The late steps (document enrichment, money fields) are left out first, when less than 60 s is left.
   - Skipped steps are listed in `last_refresh.not_run` with `partial: true`. They show as "Not run" and keep their
     source health.
   - The wrap-up and the save always happen. A run stopped at Vercel's 300 s used to lose everything.
2. **Scheduler backoff (SYNC-13).**
   - `meta.last_refresh_attempt` is written at the start of each run.
   - After runs that did not finish, the PC scheduler waits an hour, doubling, up to `refresh_hours`. It used to retry
     every minute.
3. **Refresh lease (SYNC-12).**
   - The lease is a create-only Blob object that expires after 330 s.
   - The cron and the cloud "Refresh now" run one at a time across instances; a second caller gets `started: false`.
   - A store problem never blocks a run.
4. **304 polling (SYNC-9, FE-5).**
   - `/api/data` carries a version ETag made from the database file, the config, today's date in India, the refresh
     progress and the process.
   - An unchanged poll gets 304, and the page keeps what it shows.
   - When the file changes while the response is built, the tag never matches, so the next poll fetches in full.
5. **Compiled scorer (REL-12, SYNC-16).**
   - The v1 word test uses one compiled pattern per list.
   - Scores are identical on all 5,137 rows, and the time fell from 23 s to 2.8 s on the PC.
   - A refresh rescores every row only when the rules hash changes.
6. **`net.py` for the static fetchers.**
   - Per-host pacing (0.5 s).
   - One retry with backoff and `Retry-After` for GETs on the PC: none on Vercel, never for a POST.
   - A per-host circuit breaker after 3 failures in a row.
7. **Page and fixes.**
   - The NIC PDF preview loads only on request (FE-6).
   - `rows()` no longer fails when the Phase 7 and 8 queries do.

**Evidence.**
- Tests: 446 passed, 15 of them new.
- One full run took 87 minutes. Timing each file found the CAPTCHA model tests alone at about 1.5 minutes, and a rerun
  took 2.4 minutes, so the long run was the machine, not the code.
- Real-data copy: v1 scores are identical with the compiled test.
- Safe preview: three polls in a row got 304, and the NIC PDF loaded only on request.
- Asset check: none changed.

**Deployed.**
- Vercel `tender-radar-a3md8pc6h` (first try), then Cloudflare `17cabaaf`.
- Smoke test on both sites:
  - health 200;
  - `/api/data` and `/api/cron` 401 without credentials;
  - NIC PDF 200;
  - no runtime errors.
- `last_refresh_at` on production now reads 2026-11-30 03:14 UTC. That run was not started by this work, and health
  reports `ok`.

**Not done.**

| Item | Why |
|---|---|
| The cloud "Refresh now" without waiting (FE-13) | Vercel runs nothing after the response. The budget now caps the wait at about 4 minutes |
| Payload slimming | Waits for D26 |
| Rendering only the visible tab | Phase 12 |

**Rollback.**
- `git revert e4054b9`, or promote Vercel `tender-radar-i0txh1l4e`.
- `[refresh] budget_secs = 0` removes the budget.

---

## 2026-11-30: Phase 10, database and sync integrity (deployed to Vercel and Cloudflare)

**Owner's instruction.** Continue through all phases without stopping. Three parts of this phase wait for decisions
and were left out:
- user state with the cloud as the system of record (D13);
- backup access and retention (D25);
- the gzip dual write: like D23's conditional writes, it needs a check on a separate Blob store before production.

**Changed** (commit `aa7b701` on `main`):
1. **Unchanged saves are skipped (SYNC-10).** `cloudsync.upload` skips the 5 MB PUT when the database file is
   byte-identical to the copy last downloaded or uploaded on this instance. Create-only uploads are never skipped.
2. **Write gate (SYNC-15).**
   - Every signed-in `/api` request holds the gate shared.
   - A download takes it exclusively to swap the file. It waits up to 20 s; if the gate is still held, it raises
     `Busy` and the request treats that as a failed check.
   - A running request therefore never has its file replaced underneath it. Its writes used to go to the unlinked
     old file.
3. **One PC push path (SYNC-19).** `push_rows()` replaces the per-run changed-items push and the full mirror on every
   run.
   - It sends the rows new or changed since the last acknowledged push, plus the ids seen again unchanged. The live
     app only moves their `last_seen`, and re-opens a stale row.
   - The full open book goes every `[push] mirror_every_days`, by default 7.
   - Requests carry 500 rows and retry with backoff on network errors, 5xx and 429.
   - The acknowledgement moves only when every request succeeded.
   - `/api/push_tenders` accepts `seen[]`.
   - This takes effect on the PC when its app restarts.
4. **Migration 7 (SYNC-18).** Two indexes: `(status, deadline)` and the page order.
5. **Batched "seen" marks.** The page sends them in one request, 3 s after the last opened tender, and on page hide.

**Evidence.**
- Index timings on the real-data copy:

  | Query | Before | After |
  |---|---|---|
  | Reminders and close sweep | 3.3-3.6 ms (full scan) | 0.1-0.3 ms (index search) |
  | Open count | 3.3 ms | 0.03 ms |
  | Page list | 58 ms | 42 ms |

- Tests: 431 passed, 9 of them new. They cover:
  - the skipped PUT;
  - the gate making a download wait or give up without touching the file;
  - mirror weekly and changes in between;
  - a failed push keeping the acknowledgement;
  - retries only for failures that can pass;
  - `seen` ids re-opening a stale row;
  - the indexes being used;
  - the page batching.
- Safe preview: three opened tenders produced one request with three ids, after 3 s.
- Asset check: none changed.

**Deployed.**
- Vercel `tender-radar-i0txh1l4e` (first try), then Cloudflare `15e67bab`.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data` and `/api/review` 401 without sign-in;
  - `/api/push_tenders` 401 without the key;
  - NIC PDF 200;
  - no runtime errors.

**Rollback.**
- `git revert aa7b701`, or promote Vercel `tender-radar-qg6ez2qhu`. The indexes stay; they are harmless.
- `[push] mirror_every_days = 0` restores the full mirror on every run.

---

## 2026-11-30: Phase 9, relevance v2 in shadow (deployed to Vercel and Cloudflare)

**Owner's instruction.** Continue through all phases without stopping. Scores and alerts do not change:
- v2 runs in shadow;
- `[relevance] scorer` stays `"v1"` until the manager signs off after the comparison (plan item 3);
- D12 (the manager's labels) is still open.

**Changed** (commit `548f3ed` on `main`):
1. **`relevance_v2.py`.** The frozen v2 prototype, ported unchanged.
   - Its output is identical to the frozen file on all 5,137 rows.
   - Cached patterns and a one-pass check per word list cut the time from 13 s to 1.9 s.
2. **Shadow mode.** Every write and every rescore stores, next to v1:
   - `score_v2`;
   - `score_detail`: version, drivers, gate, ptype and the v1 score;
   - `ptype`: a derived procurement type that never overwrites `kind`.

   `scorer_version()` reads `[relevance] scorer`; anything but "v2" means today's rules.
3. **`rescore`** keeps a stored location (CHG-18) and writes only rows that change.
4. **GeM keyword.** Rows keep the first search keyword that found them (`matched_kw`) (REL-13).
5. **Migration 6** adds the four columns, with no data change.
6. **API.**
   - `GET /api/opp/{id}/score`: why a tender scores what it does.
   - `GET /api/relevance/shadow`: v1 against v2, counts by source, the open rows that would be added or dropped, and
     GeM keyword yield.
7. **Page.** "Explain the score" in the drawer, and the Settings "Relevance rules: review" panel.

**Evidence.**
- Real data: a copy of the phase-8 backup at version 6.
  - **v1 unchanged.** After the rescore, v1 relevance, themes and locations are hash-identical, except 24 CPPP rows
    that Phase 3.4 had already changed but that were not yet rescored locally.
  - **v2 shadow,** rows scoring 25 or more:

    | Rows | v1 | v2 |
    |---|---|---|
    | All | 1,396 | 511 |
    | Open | 313 | 110 |

    These are the baseline's figures.
  - **Write load.** A second rescore writes 0 rows.
- Blind holdout: 90 rows, 83 labelled, AI labels until D12.
  - v2 reaches precision 0.906 and recall 1.0.
  - It is now a test fixture (`tests/fixtures/relevance/holdout_ai_labelled.jsonl`). The guard: v2 precision at least
    0.8, recall at least 0.9, and recall not below v1's.
- Tests: 422 passed, 14 of them new.
- Safe preview: the score explanation and the Settings comparison work.
- Asset check: none changed.
- Backup: `backups/local/tenders-20261130-082831-phase9.db`.

**Deployed.**
- Vercel `tender-radar-qg6ez2qhu`.
  - The first CLI run uploaded the files but created no deployment ("fetch failed").
  - The retry was Ready and aliased.
  - Cloudflare had already served the new page for those few minutes, so its new buttons returned 404 until then.
- Cloudflare `060bb372`.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data`, `/api/opp/x/score` and `/api/relevance/shadow` 401 without sign-in;
  - NIC PDF 200;
  - the Phase 9 page served;
  - no runtime errors.

**Waiting for sign-off.**
- The switch to v2 (`[relevance] scorer = "v2"`). Ship local and Vercel together.
- SRC-10, the reference cleaning, which moves with the switch.
- The manager's labels (D12), which replace the AI labels in the fixture.

**Rollback.**
- `git revert 548f3ed`, or promote Vercel `tender-radar-q5xqs6odn`. The new columns stay unused.
- After a switch to v2, setting `scorer = "v1"` restores today's scores at the next refresh.

---

## 2026-11-30: Phase 8, notices and tender identity (deployed to Vercel and Cloudflare)

**Owner's instruction.** "Start Phase 8", then "complete all phases automatically, don't stop in between". Who is
alerted does not change: the three event switches are built and stay off.

**Changed** (commit `c9a2238` on `main`):
1. **Notice classifier** (`identity.py`, CHG-4).
   - It is title-led and word-bounded, and removes BHEL's standing note first.
   - Types: corrigendum, extension, cancellation, prebid, result.
   - Not notices: "Extension of hostel building", PGCIL's "Pre-bid tie-up", and a GeM scope with "bond
     cancellation".
2. **Flags (CHG-6).**
   - Text flags are recomputed from the title on every write.
   - Events stay in `event_flags`: extension, reduced, cancelled, reissued, cancel_notice.
   - A deadline moved earlier is flagged `reduced` (CHG-19).
3. **Identity without merging (CHG-7, CHG-8, SRC-16).**
   - Strong identifiers only:
     - GeM bid number and bid document;
     - World Bank reference;
     - UNDP reference without ",N";
     - NIC tender id;
     - a validated tender number.
   - Links:
     - a notice to its tender (number or canon);
     - GeM B/R and World Bank stages;
     - the same bid on two portals;
     - UNDP re-issues;
     - works of one NIT ("sibling").
   - Ids never change.
4. **Suggestions.** Title similarity only suggests a tender. A person links it or rejects it; a rejected one is not
   offered again.
5. **Cancellations.** A linked cancellation notice flags the tender. A person confirms it (a manual status, in the
   audit trail) or keeps the tender open.
6. **Events.** The append-only `opp_change` records extended, reduced, docs_replaced, cancelled, reissued, linked
   and kept_open.
7. **Alert switches** in `[notify.events]`: `exclude_notices`, `suppress_reissue` and `urgent_reduction`.
   - All are off.
   - Each run's shadow log records what they would change (`events` in `notify_shadow`).
8. **Migration 5 and its reverse.**
   - New columns and tables.
   - `event_flags` rebuilt from the history.
   - Old flags in `migration_log`.
   - `tools/reverse_migration_5.py` restores them.
9. **API and page.**
   - Endpoints: `GET /api/opp/{id}/related`, `POST /api/opp/{id}/link`, `POST /api/opp/{id}/cancellation`.
   - A notice badge, the "Corrigenda & notices" filter, a notice box, a Related section and the cancellation box.
   - "Sales & notices" is renamed "Sales & plans".

**Evidence.**
- Real data: a copy of the phase-8 backup, migrated to version 4 and then to 5, then relinked.
  - **Notices:** 133 (121 open): 63 corrigendum, 31 pre-bid, 18 result, 12 cancellation, 9 extension.
  - **Links:**

    | Rule | Count |
    |---|---|
    | Stages | 109 |
    | Works of one NIT | 19 |
    | Same bid on two portals | 6 |
    | Re-issues | 5 |
    | Notices by number | 4 |

  - **NIC suffixes:** first treated as re-issues; the data showed they are different works, so they became
    "sibling".
  - **Flags:** 60 rows' flags corrected, for example the GeM "Custom House Agent" bid lost its false "Cancelled".
  - **Unchanged:** every other `opp` column, including notes, stars, documents, scores and deadlines.
  - **Integrity:** ok.
  - **Relink:** about 2.5 s for 5,137 rows, and idempotent.
- Tests: 408 passed.
  - 31 are new (`tests/test_phase8.py`), including a node parse check of the page's scripts.
  - The CHG-19 expected failure is now a passing test.
- Safe preview, on a throwaway database:
  - a notice shows its badge and is linked through the Related section;
  - **Mark cancelled** set the status by hand with the reason "cancellation notice ...";
  - a page syntax error introduced during the work was caught there and fixed.
- Asset check: none changed.

**Deployed.**
- Vercel `tender-radar-q5xqs6odn` and Cloudflare `129841a5`.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data`, `/related`, `/link` and `/cancellation` 401 without sign-in;
  - NIC PDF 200;
  - the Phase 8 page served;
  - no runtime errors.
- Backup: `backups/local/tenders-20261130-075746-phase8.db`.

**Not done.**

| Item | Why |
|---|---|
| New id functions (UNDP `nego_id`, ADB, DGFT, EEPC, KVIC) | Re-issues are linked instead. Changing ids without page fixtures risks duplicates (D22) |
| Reference cleaning for UNIDO, AIIB and Oil India (SRC-10) | Moving the type into `kind` changes scores, so it goes with Phase 9's shadow scorer |
| Classifier precision against person labels | Waits for D12 |

**Rollback.**
- `git revert c9a2238`, or promote Vercel `tender-radar-oftdgr8r4`.
- `tools/reverse_migration_5.py <db> --apply` restores the old flags.

---

## 2026-11-30: Phase 7, document versioning (deployed to Vercel and Cloudflare)

**Owner's instruction.** "Start Phase 7", then "continue" after the usage limit. No decision was needed:
- nothing changes who is alerted;
- no score changes;
- no portal is contacted for diagnostics.

Byte storage (D16), the classifier fixtures (D22) and the role-based RFP boost (the Phase 6 preview gate) were left
out. See `DOCUMENT_VERSIONING.md`.

**Changed** (commits `97d9eb0` and `247d085` on `main`):
1. **Per-slot merge in `upsert` (DOC-2).**
   - A slot the scrape leaves empty keeps its stored URL.
   - `opp.docs` stays the exact `{"bid","rfp"}` JSON string, byte-identical when nothing changed.
2. **Migration 4.** Tables `doc`, `doc_version` (append-only), `doc_check` and `deadline_candidate`. The backfill adds
   one `doc` row per stored URL; it is metadata only and idempotent.
3. **History (CHG-12).** Document changes record the role and the real URLs. The GeM pass writes through `set_docs()`
   and the history.
4. **GeM targeting (DOC-3, SRC-19).**
   - Never-checked bids first, then the nearest deadline first.
   - Every look is recorded in `doc_check` and backs off: 7 days if documents were found, 1 day if not.
   - The weekly recheck uses a stable crc32 day slot.
5. **Enrichment.**
   - Downloads go through `docfetch.fetch`: the `/api/doc` host, redirect, size and magic-byte checks. It used to
     call `requests.get` directly.
   - Each download is recorded as a version.
   - A file read in the last 7 days is skipped (DOC-8).
   - Tenders without a deadline are included.
6. **Deadlines from documents (plan item 8).**
   - `dates.find_deadline` over the RFP pages stores an `unconfirmed` candidate with its page and evidence.
   - The drawer offers **Use this date** and **Not right**.
   - Confirming is a Phase 5 override; the audit reason is "found in the document, page N".
   - Nothing sets a deadline by itself.
7. **API.**
   - `GET /api/opp/{id}/docs`;
   - `POST /api/opp/{id}/deadline_candidate`;
   - `/api/data` rows carry `doc_replaced` and `deadline_candidate`.
8. **Drawer (FE-11, in part).**
   - "Document replaced <date>";
   - a **Versions** list;
   - history lines such as "Bid document replaced by a new file".
9. **Fix during testing.** A candidate was not committed when no eligibility or scope field changed; it is now
   committed at once.

**Evidence.**
- Real data: migration 4 on a copy of the phase-7 backup.
  - It moved the copy from version 3 to 4.
  - Every `opp` row was unchanged.
  - It added 996 bid and 716 rfp `doc` rows across 1,672 tenders.
  - A second backfill added nothing (1,712 rows).
  - The integrity check passed.
- Tests: 376 passed, 1 expected xfail (CHG-19). The 11 tests in `tests/test_phase7.py` are new, with every download
  faked.
- Safe preview, on a throwaway database with a seeded replacement and candidate:
  - the replaced note, the history lines and the Versions table appear;
  - **Use this date** set the deadline with the audit reason "found in the document, page 2" and removed the box;
  - the table fits a 375 px screen;
  - no console errors.
- Asset check: 319 recorded, none changed.

**Deployed.**
- Vercel `tender-radar-oftdgr8r4`.
  - The first CLI attempt said "Not authorized" and created nothing.
  - The second printed "fetch failed".
  - `vercel ls` and `vercel inspect` showed it Ready and aliased to `tender-radar-tau.vercel.app`.
- Cloudflare `ec9b28a4`.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data`, `/api/opp/x/docs` and `POST /api/opp/x/deadline_candidate` 401 without sign-in;
  - `/openapi.json` 404;
  - the NIC PDF 200;
  - the Phase 7 page served;
  - no runtime errors in the Vercel log.
- Backup: `backups/local/tenders-20261129-225156-phase7.db`.

**Not done** (see `DOCUMENT_VERSIONING.md`):

| Item | Waits for |
|---|---|
| Byte capture into `doc_store/` with conditional GETs | D16 |
| Extra roles and one classifier | D22 |
| `_rfp_boost` by role | Item 6 and the Phase 6 preview gate |
| A keyed push of document metadata from the PC | D23 |
| `/api/doc` serving stored versions | Byte capture |

Until the keyed push exists, versions and candidates found on the PC stay on the PC. The cloud reads its own, 4 files
per run.

**Rollback.**
- `git revert 247d085 97d9eb0`, or promote Vercel `tender-radar-pth3nyz0a`.
- The new tables stay unused: older code leaves a version-4 file as it is.

---

## 2026-11-29: Phase 6, notification relevance (deployed to Vercel and Cloudflare)

**Owner's instruction.** "Start Phase 6". Who is alerted did not change, so no decision was needed now:
- D9: the rule stays P1. P5 runs only in shadow, and the switch needs the manager's sign-off after a week of
  comparison.
- D10: `/api/notify/channels` reports which channels the server can use; which one the manager receives is the
  owner's check.

**Changed** (commit `3887874` on `main`):
1. **Policies** P1-P5, as defined in the baseline preview:
   - `policy_eligible()`;
   - `alert_policy()` with `[notify] policy`, default P1. The `include_all` switches still mean P2 when false.
2. **Shared selectors.** `select_deadline_due()` and `select_new_bids()` serve the real alerts, the preview and the
   shadow log. The preview no longer crashes (CHG-10, REL-11, TD-7).
3. **Shadow log.** Each refresh stores how many lines every policy would send (`meta` `notify_shadow`, last 60 runs).
4. **Preview.**
   - `GET /api/notify/preview?today=&compare=&fresh=` gives counts per policy and per bucket, plus the lines the
     compared policy would drop or add.
   - Settings > Alert preview shows it, with the last runs side by side.
5. **Channels.** `GET /api/notify/channels`: yes/no per channel and the device count, never a token.
6. **The real rule.** Settings states the rule in force instead of a hard-coded "25+" (REL-10, FE-8).
7. **Behind switches that stay off until sign-off** (they change what is sent):
   - `[notify] deliver_all`: every line is delivered, in chunks within the push limit, and only delivered tenders
     count as reminded (CHG-1);
   - `[notify] reminders_first`: reminders go out before the portals are read (CHG-11).
8. **Phone alerts open the tender** (`/#opp=<id>`) or the inbox (`/#inbox`) (FE-17). The inbox keeps 8,000
   characters of a digest; it kept 500.

**Evidence.**
- Real-data preview on a copy of the phase-6 backup:

  | Batch | P1 | P2 | P3 | P4 | P5 |
  |---|---|---|---|---|---|
  | Reminders, 26 Nov | 200 | 69 | 61 | 68 | 73 |
  | Plan's figures | 218 | 76 | 68 | 75 | 80 |
  | New bids, 26 Nov | 578 | 155 | 143 | 154 | 161 |
  | Next run, today | 132 | 55 | 48 | 55 | 58 |

  The plan's reminder figures predate Phase 5. That phase keeps overseas notices, sales and AIIB's false deadlines
  out of alerts: 40 open dated tenders.
- Tests: 365 passed, 1 expected xfail (CHG-19). 14 tests are new; the TD-7 xfail became a passing test.
- Safe preview: the Alert preview panel, the rule text and an alert link that opens the tender all work, with no
  console errors.

**Deployed.**
- Vercel `tender-radar-pth3nyz0a`. The CLI printed "fetch failed"; `vercel ls` and `vercel inspect` showed it Ready
  and aliased.
- Cloudflare `6b0c8aa8`.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data`, `/api/notify/preview` and `/api/notify/channels` 401 without sign-in;
  - the Phase 6 page and service worker are served;
  - no runtime errors.
- Backup: `backups/local/tenders-20261129-223722-phase6.db`.

**Waiting for sign-off.**
- The policy switch (P5 recommended, after a week of shadow counts).
- `deliver_all` and `reminders_first`.
- A separate reminders cron, which depends on the plan tier (D23).

**Rollback.** `git revert 3887874`, or promote Vercel `tender-radar-g3o3z9d9a`. The shadow entries in `meta` are
harmless.

---

## 2026-11-29: Phase 5, deadlines and the tender lifecycle (deployed to Vercel and Cloudflare)

**Owner's decisions** (asked at the start of the phase):
- D11, `stale` after 21 days unseen: approved as planned.
- D17, Overseas tag and filter, out of alerts: approved as planned.
- Manual edits ship on today's sync. Conditional cloud writes (item 1, D23) come later.

**Changed** (commits `e186fd6` and `3170277` on `main`):
1. **Migration 3.**
   - New `opp.deadline_at`, `deadline_source` and `deadline_reason` columns.
   - New `opp_override` table and append-only `opp_audit` table.
   - New `migration_log` table. The data fixes write their old values there, and
     `tools/reverse_migration_3.py` restores them:
     - AIIB's listing date moves from deadline to published (SRC-6);
     - sales and auctions get kind `sale`; procurement plans and general, award or outreach notices get kind `intel`.
2. **`lifecycle.py`:**
   - today's date in India;
   - effective status: an open tender past its deadline reads as closed at once;
   - the non-tender kinds;
   - overseas notices: AIIB, UNIDO, ITC and ADB with no Indian location (D17);
   - why a deadline is missing, per source;
   - the stale rule (D11).
3. **`upsert`:**
   - expired tenders are stored closed and never re-open; a later deadline re-opens a tender as an extension;
   - deadline provenance and the closing time (CPPP and GeP, IST);
   - manual values win until cleared, and scraped changes are still recorded in the audit trail.
4. **Refresh:**
   - the close sweep uses the date in India;
   - stale sweep: open, no deadline, unseen for 21 days while the portal was read in the last 7, and only where the
     last run returned fewer rows than the fetcher's cap;
   - alerts skip sales and notices, and overseas notices unless `[notify] include_overseas` is on.
5. **Dates:** `_dflex` and `_sail_dt` use `dates.parse_date` (SRC-8).
6. **API:**
   - `PATCH /api/opp/<id>`: a reason is required, and the changes and their audit rows are written in one
     transaction;
   - `GET /api/opp/<id>/audit`;
   - `POST /api/opp` adds tenders by hand, and returns 409 for portal rows;
   - rows carry effective status, overseas, non-tender, the missing-deadline note and the fields set by hand;
   - exports gain the same columns;
   - `stale` is accepted in pushes;
   - the audit actor is a fixed label. It is never the sign-in ID, which on this deployment equals the password.
7. **Page:**
   - open counts leave out sales, notices and overseas notices, which have their own filters (Overseas, Sales &
     notices, Not seen lately);
   - badges;
   - "Deadline not captured: <why>" and the closing time in IST;
   - the drawer can correct the deadline (with a reason) and shows the audit trail;
   - Settings can add a tender by hand;
   - days-left counts from the device's date.

**Evidence.**
- Tests: 350 passed, 2 expected xfails (21 new).
- Replay on a copy of the Phase 5 backup:

  | | Before | After |
  |---|---|---|
  | Effective open | 1,234 | 1,170 |
  | Open with a deadline | 392 | 392 |
  | Stale | 0 | 65 (GIZ India 29, ONGC 18, APEDA 8, IIFT 5, Coffee Board 4, HPCL 1) |
  | Sales and notices in the open count | 37 | 0 (own filter) |

  All 84 AIIB rows were fixed, and the integrity check is ok.
- Safe preview checked: correcting a deadline, the audit trail, clearing, adding a tender, and phone width. There
  were no console errors.

**Deployed.**
- Vercel `tender-radar-mcoj55u2s`, then `tender-radar-g3o3z9d9a`, with the FE-15 fix.
- Cloudflare `fd072911`, then `37fc241b`.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data` and `PATCH /api/opp` 401 without sign-in;
  - the new page is served;
  - no runtime errors.
- Backup: `backups/local/tenders-20261129-221656-phase5.db`.

**Not done, with reasons.**
- Conditional cloud writes (item 1): D23.
- Per-source deadline extraction (item 2, parts): needs the D22 captures.
- Deadlines read from documents: Phase 7.

**Watch.**
- The manager will see 65 or so tenders move to "Not seen lately", and sales and notices leave the Open count.
- Production migrates to schema version 3 on first use, and the Blob copy at its next save.
- The PC needs a restart to run Phases 2-5.

**Rollback.**
- `git revert 3170277 e186fd6`, or promote Vercel `tender-radar-kvz6owagh`.
- To restore the AIIB and kind values: `python -B tools/reverse_migration_3.py <db> --apply` on a backup-protected
  copy.

---

## 2026-11-29: Faster bundled CAPTCHA models shipped (owner-approved)

**Owner's instruction.** "Yes, ship them" (the Conv-preserving int8 models from the Phase 4 experiment).

**Changed** (commit `789fdbb`):
- New files `tender_dashboard/models_quant/rescrnn_{cppp,gep}_int8_noconv.onnx`, 37 MB each, copied from
  `experiments/quant-2026-11-29/` (sha256 checked after the copy).
- `solver_inline` (CPPP) and `fetch_stategep` (GeP) use them, and fall back to the previous all-int8 files if
  they are missing.
- The previous files stay in the repository and on disk, unchanged. They are left out of the Vercel bundle
  (`.vercelignore`).
- The asset manifest records the two new files. Its diff is exactly those two lines; every existing entry is
  unchanged (`check`: 319 recorded, 0 changed).

**Evidence.**
- Same answers as fp32 on 120 CPPP and 8 GeP images (`experiments/quant-2026-11-29/report.json`).
- Same answers as the previous int8 models on the 7 real NIC fixtures (new parity test).
- About 0.11 s per image at one thread, against about 2 s.
- Tests: 329 passed, 2 expected xfails.

**Deployed.**
- Vercel `tender-radar-kvz6owagh`, function 109 MB.
- The CLI reported a 307 MB bundle before Vercel's dependency optimisation, then lost its connection twice ("fetch
  failed"). The second attempt had created the deployment, and `vercel inspect` showed it Ready and aliased to
  production.
- Smoke test on both sites:
  - health 200, `last_refresh_at` unchanged;
  - `/api/data` and `/api/push_health` 401 without credentials;
  - page 200;
  - no runtime errors.
- The models first run in production at the next cloud refresh (02:30 UTC). The PC uses them after a restart.

**Rollback.**
- `git revert 789fdbb` and redeploy: that restores the old file names and `.vercelignore`.
- Or promote Vercel `tender-radar-50mn8suw5`.

---

## 2026-11-29: Phase 4, CAPTCHA integration quality, offline part (deployed to Vercel)

**Owner's instruction.** "Start Phase 4". Built in this session with no workflows or subagents. No model was
retrained, replaced or deleted. `thresholds.json` and the model JSON files were not changed. The asset check
reports 317 recorded, 0 changed.

**Changed** (commit `1ef49da` on `main`):
1. **Answer check (item 7; CML-3, CPPP-6, STATEGEP-8).**
   - `captcha_image.answer_problem()`: an empty answer, odd characters, or a length other than 6 is not submitted.
     A new CAPTCHA is fetched, and the attempt counts as `low_confidence`.
   - `[cppp]`/`[stategep] min_confidence` exists but is off until a threshold is calibrated on independently
     labelled CAPTCHAs.
   - The solvers now return (text, confidence).
2. **Labels with provenance (items 2 and 8; CML-6, SEC-12).**
   - CPPP and GeP send a CAPTCHA to the solver's `/feedback` only with its API key, and only for a portal verdict
     (`portal_accepted` or `portal_rejected`), with source, mode, confidence and keyword or portal.
   - `server.py`:
     - `/feedback` is off without `API_KEY` and needs a verdict;
     - negatives go to `rejected/`;
     - each label gets a JSON sidecar with model hashes;
     - `/recent` is guarded;
     - images over 4 MP and decompression bombs are refused.
   - `engineering/feedback_manifest.json` lists the 210 October labels as `unverified_self_label` (not moved).
3. **Evaluation (item 3; CML-9).** `tools/captcha_eval.py` reports every figure with its set's provenance. Results and
   the provenance corrections are in `engineering/captcha_evaluation.md`. The one portal-verified GeP label is in
   `tests/fixtures/stategep/captchas/labels.json`.
4. **Re-quantisation experiment (item 6; CML-4).** `tools/quantize_experiment.py` built Conv-preserving int8
   candidates from copies, in `experiments/` (git-ignored). They gave the same answers as fp32 on 120 CPPP and 8 GeP
   images. They take about 110 ms per image against about 2 s for the production int8 models, and are 37 MB each
   (11.7 MB today). **Not shipped: that replaces two production models and needs the owner's approval.**
5. **Reviews (items 4 and 5).** CTC greedy decoding is correct. The voting rule caps confidence at 0.667 with one
   dissenter, and character voting can produce an answer no voter read (confidence 0). Changing the rule or adding
   a character mask needs an independently labelled set (`engineering/captcha_evaluation.md`).

**Evidence.**
- Tests: 326 passed, 2 expected xfails (28 new).
- Asset check: 317 recorded, 0 changed, 0 missing, 0 new.
- No `-inferred.onnx` file was written in `models/`.

**Deployed.**
- Vercel `tender-radar-50mn8suw5`. Cloudflare was not redeployed: the page did not change.
- Smoke test on both sites:
  - `/api/health` 200, `last_refresh_at` unchanged;
  - `/api/data` and `/api/push_health` 401 without credentials;
  - page 200;
  - no runtime errors.

**Not done, with reasons.**
- Calibration (item 9), the real labelled sets (item 10), the ensemble rule and the character mask: all need about
  100 CPPP and 200 GeP CAPTCHAs labelled by a person (per-session approval).
- TD-4 and CPPP-7 wait for D24.
- Shipping the faster models waits for the owner's approval.

**Operator steps** (not done here; credentials stay with the owner):
- To keep CAPTCHA labels, set `API_KEY` on the solver server, and the same value as `CAPTCHA_API_KEY` (or
  `config.local.toml` `[captcha] api_key`) for the app.
- Without a key, the solver still answers, and no labels are saved.

**Rollback.** `git revert 1ef49da`, or promote Vercel `tender-radar-8a0xwagbz`.

---

## 2026-11-29: Phase 3, CPPP and NIC-GeP, offline part (deployed to Vercel and Cloudflare)

**Owner's instruction.** "Start Phase 3". Built in this session with no workflows or subagents. Portal contact (D8)
is not approved, so only what can be fixed and tested offline was done.

**Changed** (commit `7350849` on `main`):
1. **GeP CAPTCHA images (item 5; STATEGEP-1, -2, CML-1).**
   - New `captcha_image.py`: an image counts when it decodes, is at least 100 px wide, and is 2-50 % dark once
     composited on white. This replaces both 1,500-byte rules. The 7 real NIC CAPTCHAs (736-854 bytes, ink about 0.23)
     pass; blanks and noise fail.
   - Images are composited before solving. The old conversion turned them black: the model read "wwwww", against
     plausible strings now.
2. **GeP solving (B-auto, the owner's D7 revision; STATEGEP-3, CML-7).**
   - Only the GeP model is used: the solver server's `stategep` mode when it answers, else the bundled GeP model
     in-process.
   - Empty answers are not submitted.
3. **GeP budget and options (items 7 and 6; STATEGEP-10, -11).**
   - `[stategep] budget_secs` (900, PC) and `serverless_budget` (45, cloud). Portals left out are "not run"
     (`budget`) and come first next time.
   - `solver_url`, `captcha_attempts`, `max_docs` and `serverless_per_run` are honoured.
   - The pass no longer pushes by itself.
4. **GeP data (item 6; STATEGEP-6, -7, -12).**
   - Stable link (the Active Tenders page) plus the Tender ID. The decoded DirectLink is used only inside the visit.
   - The site's own files and URLs shared by 3 or more tenders are not documents.
   - The value is read from the listing's Tender Value column.
5. **CPPP parsing (item 2; CPPP-1, CPPP-2).**
   - An HTML parser reads the form with any attribute order or quoting, takes the fields of the form that holds the
     CAPTCHA (not a site search box), and accepts only an `eprocure.gov.in` image.
   - The results table is found by its header and read even with unclosed rows.
   - Runs whose rows contain none of their keywords are flagged `unfiltered`.
6. **CPPP data (items 3 and 4; CPPP-3, -5, -8, -11, -13, REL-7).**
   - New `dates.py`: unreadable dates are stored as "".
   - The keyword is no longer stored in scope or scored; old "Matched keyword:" scopes are ignored by scoring.
   - `/feedback` gets a label only after a results table or a "no records" page.
   - Detail pages are off by default.
   - The inline solver composites transparency.
   - The PC keeps the last unexpected page and the last results page in `tender_dashboard/diagnostics/`, which is
     git- and Vercel-ignored and never sent anywhere.
7. **Other.** `enrich_money` skips NIC session links. `rotation.rotate_slice` rotates a whole pool, so a budget cut
   continues. The new reason `unfiltered` is shown on the page.

**Evidence.**
- Tests: 302 passed, 2 expected xfails (46 new in `tests/test_phase3.py`, on the real NIC CAPTCHAs and pages).
- Rescoring a copy of the Phase 3 backup changes only 23 closed CPPP rows (CPPP rows scoring 25+: 24 to 1).
- Safe preview: the page renders with no console errors.
- Before the deploy, the 14:30 UTC cron ran on the Phase 2 code (`last_refresh_at` 1795965559) with no errors logged.

**Deployed.**
- Vercel `tender-radar-8a0xwagbz` and Cloudflare `568472b6`.
- Smoke test on both sites:
  - `/api/health` 200, with `last_refresh_at` 1795965559 unchanged;
  - `/api/data` 401 and `/api/push_health` 401 without credentials;
  - the Phase 3 page is served;
  - no errors in the runtime log.
- Backup before the phase: `backups/local/tenders-20261129-205154-phase3.db`.

**Not done, with reasons.**
- D8 live diagnostics and captures (item 1). Coverage beyond the newest 10 GeP rows (item 9, STATEGEP-4).
- The CPPP keyword field, pagination and ids for non-NIC rows (CPPP-2, CPPP-10). These need a captured results page;
  the PC now saves one to `diagnostics/` on every run.
- Solver confidence and validation on real labels (CPPP-6, STATEGEP-8, CML-2), and the solver server (CPPP-7,
  TD-4): Phase 4.
- The scheduled worker and human verification (items 8 and B-human). These were written for D7(b), which the owner
  replaced.
- E-mail fallback (CPPP-12).

**Watch.**
- The next cloud runs (02:30 and 14:30 UTC) and the next PC refresh will show whether CPPP gets past its form, and
  whether GeP CAPTCHAs are now accepted. Settings → Source health shows the reasons.
- The PC must be restarted to run Phase 2 and 3 code.

**Rollback.** `git revert 7350849`, or promote Vercel `tender-radar-etdbxz5fx`, and redeploy Cloudflare from
`3168b94`. There is no schema change.

---

## 2026-11-29: Phase 2, source diagnostics and honest health (deployed to Vercel and Cloudflare)

**Owner's instructions.** "Yes, start Phase 2", then "stop, and use only opus 5.5 extra not ultracode". The design
workflow was stopped after six of its eight unit specs were written. The rest was designed and built in this session,
with no further workflows or subagents.

**Changed** (commit `71feb74` on `main`):
1. **Schema migrations (item 0; CHG-13, SYNC-17).** New `migrations.py`:
   - The version lives in `PRAGMA user_version`.
   - Migration 1 is the old `db()` DDL. Migration 2 adds `source_health.reason` and `ran`, and moves the Phase 1
     `"[reason] "` prefix out of `error`.
   - All steps run in one `BEGIN IMMEDIATE` transaction.
   - The PC writes a pre-migration copy to `db_backups/` first, and does not migrate without it.
   - `db()` runs no DDL on a current file.
   - The cold-start restore runs under a lock and off the event loop.
   - New `DATABASE_SCHEMA.md`.
2. **Outcome model (items 1, 3, 4).** New `outcomes.py`: the eight outcomes, reasons, `ran`, `OutcomeError`,
   `ParseFailure`, `Partial`, `run_result()`, `classify_exception()`, `next_health(ran=)`, `aggregate_outcome()` and
   `health_view()`. In `refresh()`:
   - each enabled step and portal gets one outcome;
   - a step made of portals follows its portals, and a stale `LAST_RUN` is cleared first;
   - `save_health()` is an UPSERT of its own columns only;
   - reason `partial` goes to the banner, `budget` does not;
   - the GeM login pass keeps its count, and a missing pypdf is "not run".
3. **Fetchers stop reporting a failure as "OK, 0 rows".**
   - World Bank: partial pages and the page cap are reported (SRC-18).
   - UNDP raises (SRC-1).
   - GeM: raises when no search worked, keeps partial bids, checks the status and the answer's shape, and reads the
     token whatever the attribute order (SRC-13).
   - CPPP:
     - raises with the dominant failure;
     - stops after three empty solver answers instead of fetching more CAPTCHAs from the portal;
     - an HTTP error answer is a failure, and its CAPTCHA is no longer posted to `/feedback` as a verified label;
     - it honours the automation switch on a direct call.
   - Static portals: PARSE_FAILURE when the page shows rows none of which parse (REC, NTPC, BPCL, SAIL, EEPC). The
     four browser portals are "not run" where there is no Playwright, and are left out of the serverless pool.
4. **GeP per portal (item 2.2; STATEGEP-5).**
   - Each visit notes why its attempts failed: `captcha_blank` with the image size, `captcha_rejected`,
     `solver_unavailable`, `unexpected_answer`, `missing_dependency`, or PARSE_FAILURE.
   - `refresh()` writes `GeP: <portal>` rows.
   - A call without a cfg reads the app config (TD-12).
5. **Rotation (item 6; SRC-4, SYNC-5).** New `rotation.py`. Static portals, GeP portals and CPPP keywords continue
   where the last serverless run stopped (`meta` key `rotation`). Before, both cron runs of a day fetched the same
   slice.
6. **Health on the dashboard (item 5).** New `sourcehealth.py`:
   - `/api/data` gains a `health` block.
   - Settings gains a "Source health" panel (problems first; "Show all").
   - The step table shows outcome and reason. An empty run is "No results", never green.
   - The sync dot turns amber after 13 h without a refresh.
   - Health is shown on the dashboard only; nothing is sent.
7. **PC health reaches production (item 12; REV-4).**
   - New `POST /api/push_health` (X-Push-Key). The rows are validated and stored in `meta` `pc_health`.
   - The PC pushes after each refresh.
   - The cloud shows those rows as "PC", stale after 36 h.
8. **Records.** `TENDER_SOURCE_REGISTRY.md` (item 11). `preview_safe.py` shows sample health.

**Evidence.**
- Tests: 256 passed, 2 expected xfails. That is 68 new tests in `tests/test_phase2.py`, and the TD-12 strict xfail
  became a passing test.
- Migration on copies of the Phase 2 backup of `tenders.db` and of `seed.db`: v0 to v2, 5,137 rows, `opp` content hash
  unchanged, integrity ok, a backup written first. Older code's DDL and 11-column insert still work on the migrated
  file; a second `ensure()` is a no-op.
- Safe preview (throwaway database, network blocked): both tables render, with no console errors and no horizontal
  scroll at 375 px.

**Deployed.**
- Vercel `tender-radar-etdbxz5fx`. The first `vercel --prod` answered "Not authorized" although the CLI was signed in
  (`vercel whoami`, `project ls` both worked); an immediate retry with `vercel deploy --prod` succeeded.
- Cloudflare `10d8093b`.
- Smoke test on both sites:
  - `/api/health` 200, with `last_refresh_at` 1795921968 unchanged (no seed fallback);
  - `/api/data` 401 without a session;
  - `/api/push_health` 401 without the key;
  - the new page is served;
  - no errors in the runtime log.

**Not done in Phase 2, with reasons.**
- Live checks (item 8; D8 not approved).
- Impersonation removal (item 9; D19 waits for the owner's OK).
- Fixtures (item 10; D22 not approved).
- SRC-20 fetcher fixes (NSIC charset, DGFT id, SRTEPC HEAD), not started.
- The portal-checklist badges ("Automated", "Fetched every refresh") are not yet driven by health (CPPP-4, FE-1,
  STATEGEP-13).
- `make_seed.py` does not migrate the seed. It does not need to: the seed is migrated on first use.

**Watch.**
- The PC app keeps the old code until it is restarted. On restart it migrates `tenders.db`, after a copy in
  `tender_dashboard/db_backups/`, and starts pushing health.
- From the next refreshes on, CPPP and GeP will show as failed (CAPTCHA_UNAVAILABLE and others) instead of "OK, 0":
  that is the honest state until Phase 3. The manager should hear about this beforehand.

**Rollback.** `git revert 71feb74`, or promote the previous Vercel deployment `tender-radar-l2oz5cwai`, and redeploy
Cloudflare from the previous commit. The migration is additive, and older code runs on a migrated file (tested).

---

## 2026-11-29: Sessions revoked; CAPTCHA automation kept on (the owner's decisions)

**Owner's instructions.** "revoke and start with next phases", and "don't off the automation that's the sole purpose of
this app".

**Done.**
1. **Session revocation (D20).** `TENDER_SESSION_EPOCH` was added to Vercel Production and deployed as
   `tender-radar-bzrlqmb9p` (from `ea73af1`). Every device signs in again. Health was unchanged afterwards
   (`last_refresh_at` 1795921968), and the variable is listed for Production.
2. **CAPTCHA automation on by default (D7 revised).** `captcha_automation()` is on unless `[captcha] automation = "off"`
   (commit `521105f`, deployment `tender-radar-l2oz5cwai`). Tests: 187 passed, 3 expected xfails. CPPP and NIC-GeP
   are searched again from the next refresh; they have produced no rows since October, and Phase 3 repairs them.
3. **Sign-in details** offered in chat were not stored or used: passwords for live sites are not handled. Recommended:
   a stronger password (the ID and the password are identical), set in Vercel together with the manager.

**Found.** CPPP (`tenders.py` `solve_captcha`) and GeP (`fetch_stategep._solve`) submit the solver's answer without
checking its `accepted` confidence flag. The brief forbids submitting unaccepted predictions; this is a Phase 4 item.

**Process note.** The deploy script's test check matched the word "xfailed" as a failure, so the automation change
was stashed while the revocation deployed, then committed and deployed on its own.

**Rollback.** Automation: `[captcha] automation = "off"` and a Vercel redeploy, or `git revert 521105f`. The
revocation is not meant to be undone.

---

## 2026-11-29: Phase 1, security (deployed to Vercel and Cloudflare)

**Approval.** The section 5.1 defaults (D4, D6, D7 b, D15, D20, D27) cover the content. Mid-phase, the owner said
"don't make any new branch and all, direct deployements": commit on `main` and deploy each phase directly after the
tests, reporting afterwards. D5 and D8 (portal contact) remain unapproved, and no portal was contacted.

**Done** (commits `b3def83`, `8bac8a8`, `07aba0f`, `3a81615`; details in `SECURITY_AUDIT.md`):
1. **Worker (SEC-1).** The live open forward was confirmed and fixed the same day. Only `/api/*` and `/favicon.ico`
   are forwarded, always to the Vercel origin.
2. **Documents.** `docfetch.py` provides the host allowlist (D4), a public-address check on every redirect hop, a
   real-document check, size limits, RFC 6266 names and write-side validation. The page shows why a document failed
   and offers the notice page (FE-2); attributes are fixed (DOC-10).
3. **TLS.** `tls.py` checks every request per host and per hop; the Playwright pages follow the same list; failures
   are recorded per portal as `NETWORK_FAILURE`/`tls`; `pushp.py` is fixed; an AST lint guards it.
4. **Outcome model and per-portal recording** (Phase 2 items 2.1-2.2, co-shipped). `last_successful` survives empty
   runs (CPPP-9).
5. **CAPTCHA automation off** (`[captcha] automation`, D7 b). CPPP and GeP are not searched and say so.
6. **Data safety (D6).** Copy-origin tracking, the seed guard, create-only first upload, retry-then-fail uploads, a
   daily gzip backup, and no download swap during a write.
7. **Sessions and access.** 45-day sliding sessions (old cookies re-issued), `TENDER_SESSION_EPOCH`, fail-closed
   without sign-in, a limiter keyed on the Vercel-set address, Blob traffic only for trusted callers, push-key
   compare in constant time with a status whitelist and audit trail, known push services only, security headers,
   no API docs on serverless, and PC hardening (trusted hosts, cross-site cron refused, LAN bind refused without
   sign-in).
8. **Exports.** Illegal characters stripped, formula injection neutralised, linear writes, correct hyperlinks.
9. **Page.** Offline copy dropped on 401 and alerts turned off at sign-out (FE-4); `safeUrl()` for scraped links
   (FE-14).
10. **Secrets, env-first.** `T.push_settings()` and `crontrig.py`; `.vercelignore` deny-list. No value was changed.
11. **Docs and tools.** `SECURITY_AUDIT.md`, `DEPLOYMENT_GUIDE.md` (with a deployment record), README corrections
    (TD-10, SYNC-20), and `tools/preview_safe.py`.

**Evidence.**
- Tests: 186 passed, 3 expected xfails (later-phase defects). That includes 9 Node worker tests.
- Replay of every stored document URL: 1,710 of 1,710 pass the host policy.
- Browser check on a throwaway database with the network blocked: a refused document shows the reason and the
  notice link; a served one is saved under the server's file name; a `javascript:` link renders nothing; the purge
  removes the offline list; the phone layout fits.
- Cookie-free smoke tests after each deploy (`DEPLOYMENT_GUIDE.md` section 10). `last_refresh_at` stayed at
  1795921968 through both Vercel deploys, so there was no seed fallback. Both sites serve the new page and service
  worker `v8`, protected routes return 401, `/docs` returns 404, and the runtime log has no errors.

**Deployed.**

| Site | Deployment | Commit | Previous (rollback target) |
|---|---|---|---|
| Cloudflare | `2417d427`, then `e4337061` | `b3def83`, then `3a81615` | the deployment before `2417d427` |
| Vercel | `tender-radar-iu7omjd08`, then `tender-radar-5z4h62xkn` | `07aba0f`, then `3a81615` | `tender-radar-24q7bwbqn` |

**Not done and why.**
- **SEC-12 / TD-14** (solver API) moved to Phase 4. The solver is idle while automation is off.
- **TD-8** (dependency pinning) needs D24.
- **The page CSP** is Phase 12.
- **SEC-17** (limiter behind Cloudflare) is Phase 2.
- **Backup retention** (SYNC-22) needs D25.
- **D20 session revocation** needs a moment agreed with the manager (`DEPLOYMENT_GUIDE.md` section 8).
- **Not verified in production, because these need a signed-in session:** the default Excel export, the phone
  staying signed in, a document download through `/api/doc`, and the first daily backup. The backup is written by the
  first signed-in save, cron or push of a day; the 14:30 UTC cron is the next one.
- **Watch the next PC refresh.** Browser pages now check certificates, so a portal with a broken chain will show
  `NETWORK_FAILURE`/`tls` instead of an empty result. The fix is `[tls] insecure_hosts` or `certs/extra-ca.pem`.

**Rollback.** `DEPLOYMENT_GUIDE.md` section 5: promote `tender-radar-24q7bwbqn` on Vercel, roll back the Cloudflare
deployment, or `git revert` the commits. Behaviour switches are in section 7.

---

## 2026-11-29: Phase 0, the safety net (local only; nothing deployed, no production contact)

**Approval.** The owner replied "Yes, start Phase 0" to "Start Phase 0 (local only) with the section 5.1 defaults?".
That approves the defaults for D1-D4, D6, D7 (b: human verification), D15, D19, D20 and D27.
- **D5 and D8 were not approved** (portal contact needs an explicit, per-session yes); Phase 0 needed neither.
- **D1 provenance is still unknown:** nobody has said who made the 11-28 edits.

**Done.**
1. **Backups** (`tools/backup_local.py`), all verified:
   - `tender_dashboard/tenders.db` → `backups/local/tenders-20261129-111543-phase0.db`: integrity ok, 5,137 rows,
     SHA-256 match. It is a byte copy, so the original was never opened by SQLite.
   - A dated `config.toml` copy and the original audit report → `backups/` (git-ignored).
   - A first version of the tool left two empty WAL side files next to the backup copy (not the original). They were
     removed, and the tool now verifies with `immutable=1`.
2. **D3 redaction** (`tools/redact_secrets.py`, value-blind). In `TENDER_RADAR_COMPREHENSIVE_AUDIT.md` it replaced:
   - `CRON_SECRET` ×1 and `push_key` ×1;
   - the quoted start of the OIDC token ×1, which is only the generic JWT header.
   A scan afterwards finds 0 known values. Credential files were not touched.
3. **Asset manifest** (`tools/asset_manifest.py`).
   - 317 files hashed (1,255 MB): `models/`, `models_quant/`, `feedback/`, `results/`, kaggle weights, notebooks and
     logs, `improve_progress.json`, the training logs, and `data/cppp_real/labels.json`.
   - Counted: 207,851 files in `data/`, 9,156 broken symlinks, and 97,075 synthetic PNGs.
   - Re-check after the phase: 0 changed, 0 missing, 0 new.
4. **Local git** with no remote. Repository-local `core.autocrlf=false`.
   - `.gitignore` covers credentials (including `config.toml` while it holds `push_key`, and `.vercel_deploy_token`),
     databases, backups, data, weights, archives, logs, caches and raw portal captures.
   - The pre-commit hook (`tools/install_hooks.py` → `tools/secret_scan.py`) scans staged content for the three known
     values and 7 token patterns, printing counts only. It blocked two commits, both correctly:
     - a too-loose pattern matched `vapid_private_key=VAPID_PRIVATE`; the pattern was tightened, with tests;
     - the synthetic positive cases in `tests/test_tools.py`, which are now assembled at run time.
   - Commits:
     - `c4adc0c`: baseline, 197 files, byte-exact including the CRLF files and the unreviewed edits;
     - `503225a`: the planning documents;
     - `c59c0ab`: `.gitattributes` with line endings normalised in the index only;
     - `e6efc91` on `phase-0-safety-net`: the Phase 0 tools, tests, fixtures, manifest, `config.example.toml` and
       `PROJECT_ARCHITECTURE.md`.
5. **Offline test harness** (`pytest.ini`, `tests/`). Run with `python -B -m pytest`: **60 passed, 9 strict xfail, in
   about 6 s.**
   - What it does:
     - scrubs the environment;
     - uses a temporary `TENDER_DB` outside the project, and a fixture config without `[push]` and with CPPP, GeP
       and desktop alerts off;
     - blocks sockets except the process's own loopback ports, DNS except localhost, and `requests`, `urllib`,
       `curl_cffi` and Playwright;
     - records toasts and Web Push instead of sending them;
     - fails any test that attempts the network.
   - Each xfail was run with `--runxfail` and fails for the documented reason: TD-12 (×2), CHG-19, SEC-5/TD-5, TD-7,
     SEC-2, SEC-5/DOC-12, SYNC-8 (confirmed as `openpyxl IllegalCharacterError`) and DOC-14.
   - The run writes nothing into the project, as a modified-time scan after the run shows.
6. **Fixtures** (`tools/make_fixtures.py`), each checked for secrets before it was written:
   - the test config;
   - 4 Tamil Nadu GeP pages with `tokenSecret` ×4 and session `sp=` link parameters ×10 scrubbed;
   - 3 real CAPTCHA images;
   - 119 rows from the public `seed.db`.
7. **Docs.**
   - `PROJECT_ARCHITECTURE.md`, written from the code: the environment-variable list is the complete set the code reads.
   - `tender_dashboard/config.example.toml`, with only `push_key` blanked.
   - Register statuses updated: TD-2 and TD-3 fixed; TD-11, REV-3 and SYNC-7 in progress.

**Not done and why.** The production backup needs the owner's download from the Vercel dashboard. I do not access
production.

**Deployed.** Nothing. `config.example.toml` lands in the Vercel bundle only with the next approved deploy, and it
contains no secret.

**Rollback.** Delete `pytest.ini`, `tests/` and `tools/`. With the owner's approval, also delete `.git/`,
`.gitignore` and `.gitattributes`. Keep `backups/` and the manifest. To restore the original audit report, copy it back
from `backups/files/20261129-111543-phase0/`.

---

## 2026-11-28 / 29: Baseline inspection and execution plan (no code changes)

**Scope.** I read the audit, the code, config, schema, tests and deployment files, measured a read-only baseline, and
wrote the plan. No application code, configuration, credential, database or deployment was changed.
No production system and no third-party portal was contacted.

**Method.**
- Ran a read-only metrics script against a copy of `tender_dashboard/tenders.db`. The copy's hash matched the original.
- Ran eleven parallel read-only inspections: security, CPPP, NIC-GeP, static sources, change tracking and alerts,
  relevance, documents, sync and performance, CAPTCHA models, front end, and tests and dependencies.
  - They ran with sockets blocked, bytecode writing off (`python -B`), and isolated imports.
  - Experiments worked on scratch copies of the DB and models.
- Then ran adversarial re-checks of up to 4 new or audit-corrected P0/P1 findings per area, a completeness critic, and
  gap reviews.
- Spot-checked the key findings myself:
  - worker URL handling, reproduced in Node;
  - `/api/doc` allowlist impact: 850 of 876 open document rows blocked, recounted;
  - the `source_health` bookkeeping;
  - the `notify_preview` binding error;
  - the GeP 1,500-byte gate;
  - the seed fallback in `get_db_path`;
  - the Excel control character in row `oil:d53c736f2c45`.
- Credential values were checked against all outputs in memory, without printing them: **no leaks**.
- **Plan review (2026-11-29).** Three independent reviewers checked plan v1 for factual accuracy, compliance with the
  brief and completeness. They raised 70 points, including three high-severity safety gaps:
  - a "safe to run locally" advisory that was wrong;
  - a CPPP parser fix that would have re-enabled unauthorised CAPTCHA automation;
  - unmentioned browser-fingerprint impersonation used to get past bot protection.
  Plan v2 fixes every point I could verify. The new problems are recorded as REV-1 to REV-3 in the register.
- **Re-checks.** All 34 adversarial re-checks completed (12 of them after a usage-limit interruption, through a resumed
  run). No P0 remains: SEC-1, SEC-3, CPPP-1 and CML-1/STATEGEP-1 went to P1; SYNC-4, DOC-3, TD-3 and TD-4 to P2; CML-2
  to P3.
- A final scan of the 53 new files found no credential value or fragment.

**Created.**
- `TENDER_RADAR_EXECUTION_PLAN.md` (v2), `TENDER_RADAR_REMAINING_ISSUES.md` (178 entries, generated from the inspection
  data), `TENDER_RADAR_ENGINEERING_MEMORY.md` and this log.
- `engineering/baseline-2026-11-28/`, containing:
  - `findings_full.txt` and the inspection notes in `notes/`;
  - the baseline script and its output;
  - the relevance evaluation sets and the prototype scorer;
  - the offline test-harness prototype, zipped so pytest cannot collect it.

**Disclosure.** One inspection's quantisation test made onnxruntime create
`models/rescrnn_cppp-inferred.onnx` for a few seconds. The library deleted it again. The model file's SHA-256 is
unchanged and `models/` still has the same 25 entries, but the folder's modified time moved to
2026-11-28 21:25:25. A modified-time scan of the project (excluding `data/`, `kaggle*`, `.venv`, `third_party`,
`feedback`) found no other change after 17:58. Phase 4 forbids in-place quantisation.

**Pre-existing state found (not changed).** Five files were edited on 2026-11-28 between 17:50 and 17:57 by an unknown
author: `server.py`, `app.py`, `tenders.py`, `fetch_static.py` and `fetch_stategep.py`. Their verdicts are in plan
§4.2, and the owner is asked to confirm their provenance (D1).

**Deployed.** Nothing.

**Next.** Phase 0, once approved: local git baseline, backups, offline test harness and model checksums.
