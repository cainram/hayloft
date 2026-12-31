# Hayloft — brief: Download all

Dec 31, 2026

A "Download all" button on an artist's list of studio albums, on the Find page.
Hayloft goes through the albums one by one, searches YouTube for each, and queues
those with a perfect match on YouTube Music. The others wait for the owner's
review, each saying why.

The behaviour under "Agreed with the owner" was settled in planning: ask before
changing it. The rest was filled in while writing this from reading the code,
without running it: check it against the code, and raise anything that doesn't
hold up.

## Why

Most artists' albums are on YouTube Music and match MusicBrainz perfectly. For
those, clicking Find, Preview and Download for each album is a formality.

## Agreed with the owner

1. **The button** is called "Download all". It is on the artist's list of albums,
   not on the card with the search boxes: the list shows which artist
   MusicBrainz found, so a namesake's albums aren't queued by mistake.
2. **No new page.** The list itself shows the progress, album by album.
3. **Only a perfect match on YouTube Music is queued by itself,** and only of the
   standard edition.
4. **A fan's playlist is never queued by itself,** however well it matches. The
   album waits for review.
5. **A deluxe edition is never queued by itself.** If it is the only one found,
   the album waits for review, and the card clearly gives that as the reason.
6. **Both editions found:** the standard one is queued, and its card says that a
   deluxe edition is also available.
7. **An album waiting for review** has the yellow triangle, "Needs your review",
   the reason, and the usual Find button, which works as normal.
8. **MusicBrainz too busy** is not the same as "no good playlist". It says
   "Couldn't check" and offers "Try again".
9. **A number beside Find** in the menu counts the albums waiting for review, like
   the one beside Following. It is gone at zero.

## What each album's card says

| What happened | Mark | Words | Buttons |
| --- | --- | --- | --- |
| Not its turn yet | none | Waiting to be checked… | none |
| Being checked | spinner | Checking… | none |
| Standard edition queued | green check | In the queue, then as today | Open |
| The same, and a deluxe exists | green check | In the queue · A deluxe edition is also available: 24 tracks | Open, Find, Dismiss |
| Only a deluxe on YouTube Music | yellow triangle | Needs your review · Only a deluxe edition was found: 24 tracks, and the original has 10 | Find, Dismiss |
| Only a fan's playlist matches | yellow triangle | Needs your review · Only a fan's playlist matches | Find, Dismiss |
| The closest has a flaw | yellow triangle | Needs your review · Closest has 11 of 12 tracks (or the flaw, as Find words it) | Find, Dismiss |
| Nothing on YouTube | yellow triangle | Needs your review · Nothing found on YouTube | Find, Dismiss |
| Not on MusicBrainz in enough detail to compare | yellow triangle | Needs your review · MusicBrainz has no track list to compare | Find, Dismiss |
| MusicBrainz or YouTube gave no answer | gray question mark | Couldn't check · MusicBrainz was too busy (or: YouTube couldn't be searched) | Try again |

- If several reasons fit, give the first that applies, in the order of the table.
- Dismiss clears the note, and the album is back to a plain "Find". Queuing the
  album from its search clears it too.
- Yellow, not red: nothing has failed. The marks are the ones in `_found.html`;
  share them rather than copying them.
- Only "Needs your review" counts in the menu's number. "Couldn't check" and "A
  deluxe edition is also available" don't.

## When an album may be queued by itself

All of these:

- It is one of YouTube Music's own albums (`Result.maker` is empty).
- It has Find's green check: `match.perfect and not result.flaws`. That means
  every track is there, in order, with nothing extra, no music videos, nothing
  unavailable, and no length more than 15 seconds off.
- **Every length is known,** on both sides. `Match.other_lengths` passes a pair
  whose length is missing, which is fine with a person looking, but not here.
- **YouTube hides nothing:** `listing.total` equals the number of tracks listed.
  The green check doesn't look at that today, and such an album would end up
  incomplete.
- The edition matched is official (`Edition.official`).
- It is the standard edition, as below.

If a match passes Find's check but not these, the card says which one it was, in a
few words. Find's own green check stays as it is.

## Standard or deluxe

`Match` accepts any edition in MusicBrainz, so a 24-track deluxe gets the same
green check as the original 10 tracks. MusicBrainz has no dependable "deluxe"
label, so compare track counts:

- **The standard edition** is any official edition that came out in the album's
  first year, unless its title or MusicBrainz's note calls it deluxe, expanded,
  anniversary, bonus or such. A first day often has several: one CD lists a hidden
  track on its own, another has a bonus track. Only the year counts, since many
  dates are only a year. The album's first year is MusicBrainz's own, so the
  original doesn't need to be among the editions read. Without an edition of that
  year, the earliest year with one counts.
- **A later edition** is standard too if it has as many tracks as one of those,
  such as a remaster. YouTube Music's album often matches a later digital edition
  rather than the first CD, whose hidden track may be listed at another length.
- **More tracks than any edition of the first year,** in a later edition or one
  that says so, means it isn't the standard edition, and the message compares it
  with the longest of them. Call it "a deluxe edition" when its MusicBrainz
  title or note, or YouTube's title, says deluxe, beyond the album's own name (an
  album may be called Deluxe). Otherwise say "a longer edition".
- **Fewer tracks than every edition of the first year** isn't queued by itself
  either: "Only a shorter edition was found: 9 tracks, and the original has 10",
  compared with the shortest of them.
- Without a date on any edition, it can't be told: the album waits for review.

To know about both editions, read all the YouTube Music results (at most
`OFFICIAL`, 3) instead of stopping at the first good one.

**On Find as well:** an ordinary result that isn't the standard edition says so,
such as "24 of 24 tracks · Deluxe edition, 14 more than the original". Otherwise
the owner would click Find to choose, and see only a green check. It isn't a flaw:
the mark stays green.

### Measure this first

The rule could send many older, popular albums to review, if YouTube Music mostly
has their expanded reissues. Then the feature loses its point. So before building
the rest:

1. Ask the owner for about five artists to try, popular and less so.
2. For each studio album, count what would happen: queued, deluxe or longer only,
   fan only, flawed, nothing, no answer. Download nothing, and keep Find's pauses.
3. Tell the owner the counts in the conversation. If more than about a quarter
   wait for review because of the edition, stop and discuss the rule.

Real names of artists and albums never go in the repository, in commits or in
pull requests.

## How a run goes

- The button is beside Follow. It uses the format chosen on the card above. It
  isn't there when every album is already in the queue or the Loft.
- Albums go oldest first, as listed. Left out: those already in the queue or the
  Loft, also when incomplete, since those have their own "Retry missing"; and
  those not out yet.
- Per album: search YouTube Music and read its results; ask MusicBrainz for the
  editions by the album's own id; compare. **Search for fans' playlists only if
  nothing can be queued,** so most albums need fewer requests than a normal Find.
- A good match is queued exactly as the Download button would do it: with
  MusicBrainz's details and cover, and its band is followed as usual.
- While it runs, "Stop" takes the button's place. It ends the checking; what is
  queued stays queued, and albums not checked yet go back to a plain "Find".
- It goes on when the page is left, or when "Clear" is clicked.
- Starting another artist meanwhile puts their albums after these.
- An album that got no answer is tried once more at the end of the run.
- If YouTube can't be searched for two albums running, stop there and mark the
  rest "Couldn't check". Don't keep knocking.
- No "are you sure?" and no new setting.

### Gentle on YouTube

One run at a time, one request at a time, with Find's `PAUSE` between them. While
the owner uses Find, the run waits, so there are never two searches at once.
Downloads still go through the one queue. Requests to MusicBrainz already share
one line.

## Suggested way to build it

- **Its own file,** such as `app/download_all.py`, with one background thread, like
  `following.py`. `finder` holds a single `_search`, and a new one ends the old,
  so a run can't simply call `finder.start()`. Move what both need into
  functions that don't look at `_search`: `_candidates` (split into YouTube
  Music and fans), `_read` and `_compare` nearly are already.
- **Telling "nothing" from "no answer":** `_candidates` carries on when one of its
  two searches fails, and `_read` drops a playlist that can't be read, whatever
  the reason. A run must not report either as "Nothing found".
- **Kept in the database,** as a new table in `store.py`: the artist's id and name,
  the album's id, title and date, the format, its place in the run, its state and
  its reason. A restart carries on with what was waiting, and reviews aren't
  lost. Take the album's row and the queue in an order that can't queue an
  album twice if Hayloft stops in between.
- **Queuing:** `albums.open_matched()`, then `albums.add()`, `downloader.wake()`
  and `following.downloaded()`, as `add_album` in `main.py` does. Set the
  preview's `group` to the album's id, so the list recognises it. Don't call
  `finder.added()`: its line at the top of Find is for a click.
- **yt-dlp's update** restarts Hayloft when idle. Add the run to the `idle` check
  in `main.py`, beside `following.checking()`. "Update now" may still restart
  between downloads, which is why the run must survive that.
- **Find on a reviewed album** shows what the run already read, without asking
  YouTube again. After a restart it searches as normal. A `Listing` holds a whole
  YouTube Music page, so don't keep those for a long discography: drop what isn't
  needed, or keep only the last few.
- **Getting back to the reviews:** the number in the menu leads to Find, which may
  be showing something else, or nothing after a restart. When it isn't showing an
  artist with reviews, one line above the results says "2 albums by The Band need
  your review", with a button "Show albums".
- **The list updates itself** while a run goes on. Follow `_held.html`'s way, so
  that no button moves or goes dead under the mouse.
- A notification on the Following page still clears only from its own search or
  with Dismiss, as the plan says.

## Changes to the plan

Update `docs/PLAN.md` in the same pull request as the work it describes.

- Find: "There is no button to download them all" is replaced by this feature.
- Find: "so an album is always checked before it is downloaded" becomes: checked by
  the owner, or by a perfect match of the standard edition on YouTube Music.
- Pages row: Find has a number in the menu too.
- A condensed version of this brief in the Find section.
- The README's "Finds albums" gets a sentence, and new pictures if a page shown
  there changes. No new Welcome card.

## Pull requests

1. The measuring above, then the editions: the date, the rule, and the line on
   Find's results. Useful by itself.
2. The button, the run, Stop, and the cards with their reasons, Dismiss and "Try
   again". Kept through a restart.
3. The number in the menu, the line leading back to the reviews, and Find opening
   what was already read.

## Tests

In `tests/`, with invented artists and albums, and never the real internet:

- A perfect standard match on YouTube Music is queued, with its band followed.
- Each row of the table: the right reason, and nothing queued by mistake.
- Only a deluxe: not queued, and the reason names both counts. Both editions: the
  standard is queued whichever comes first on YouTube, with the note.
- A fan's perfect playlist is never queued, and fans aren't searched when YouTube
  Music has the album.
- An unknown length, a hidden track or an unofficial edition isn't queued.
- A busy MusicBrainz, and a failed YouTube search, say "Couldn't check", never
  "Nothing found".
- Albums in the queue, in the Loft or not out yet are left out.
- Stop, a second artist, "Clear", and a Find search during a run.
- A restart in the middle carries on, and queues nothing twice.
- The number counts only reviews, and goes down with Dismiss and with queuing.
- yt-dlp's update waits for a run.

## Working safely

The owner has one server, and the Hayloft running on it is the one they really
use.

- Run the tests in Docker with the commands in `CLAUDE.md`.
- Try it in a temporary copy: another folder, container name and port, with its
  own empty data and downloads folders. Never stop, rebuild or replace the
  running one, or use its data or cookies, until the owner says so.
- Before the owner updates, remind them to copy the `data` folder somewhere safe.
  It holds their cookies, so the copy must stay private.
- Going back must stay easy: only add a table, and change none, so that the older
  version simply ignores it.

## How the owner can tell it worked

1. On Find, type only an artist. The list has "Download all" beside Follow.
2. Click it. The albums are checked one by one, and good ones say "In the queue".
3. Go to another page and come back. It carried on.
4. An album that wasn't queued says why. Click Find on it: the results are there,
   and a deluxe edition is named as one.
5. Download it from there, or dismiss it. The number beside Find goes down.

## Agreed afterwards

Anything agreed or found out while building goes here.

- **Measured** on five artists the owner chose, 39 studio albums, before building.
  With the first rule ("the earliest edition, the fewest tracks that day"), 10
  would have waited because of the edition. In 7 of those, YouTube Music had the
  real original: a date of only "1994" sorts before "1994-07-05", and the first
  day's editions often list a hidden or bonus track. The owner agreed to the rule
  above instead. Measured again with the code, 34 are queued (one with a note that a deluxe edition
  is also available), 3 wait as true reissues with more or fewer tracks, and 2
  aren't on YouTube. None was a fan's playlist only, flawed, or unanswered, and
  the checks of lengths, hidden tracks and official editions stopped none.
- **The editions' limit** of three pages never came near: the most any album had
  was 18 editions. The new rule doesn't need every edition anyway.
- **Accepted:** a bonus-track edition from the album's first year, such as a
  Japanese one, counts as standard. YouTube Music rarely has those.
- **On Find,** of two results that fit as well, the standard edition goes first.
- **MusicBrainz is asked first,** before YouTube, so that when it is too busy no
  request to YouTube is spent. An album with no track list on MusicBrainz says so
  without searching YouTube, though "Nothing found on YouTube" comes first in the
  table: that would take a search to tell, for an album that can't be queued
  anyway.
- **Matches with the green check that aren't sure enough** say why, in the place
  of a flaw: "It matches only an unofficial edition", "MusicBrainz doesn't say
  when its editions came out", "YouTube hides 1 of its tracks", or "A track's
  length is unknown, so it can't be compared".
- **A playlist YouTube couldn't read,** with nothing else to go on, is "Couldn't
  check · YouTube couldn't be read", never "Nothing found".
- **"Download all" again** leaves out albums the run already went through, until
  they are dismissed. "Try again" is for those that couldn't be checked.
