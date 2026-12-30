# Hayloft — brief: Saving the covers on the Following page

Dec 30, 2026

Keep a small copy of each cover shown on the Following page on the server, so the
page loads quickly with a long list of bands. Built: see the end. These notes were
written from reading the code, without running it: check them against the code
before relying on them, and measure the page before and after.

## The problem

With many bands followed, the covers take a while to appear.

- Nothing is saved. The `cover` macro in `app/templates/_bands.html` points the
  browser straight at the Cover Art Archive:
  `https://coverartarchive.org/release-group/<album id>/front-250`.
  `_notifications.html` shows covers too.
- The archive answers with redirects to other servers before the picture comes,
  so every cover costs several slow requests. How long the browser keeps them
  isn't up to Hayloft.
- MusicBrainz itself isn't asked when the page loads. Bands, albums and dates come
  from Hayloft's own records. Only the pictures are slow.
- Covers in the Loft are already served from the server. They need no change.

## What it should do

1. The page loads its covers from Hayloft, from small copies in the data folder.
2. Covers not saved yet are fetched quietly in the background. The page never
   waits for them.
3. When a band's latest album changes, or a notification appears, only that cover
   is fetched.
4. An album without a cover is remembered as having none, and asked about again
   about once a month.
5. Covers nobody needs any more are removed, such as after unfollowing.

No new buttons, settings or notices. The page looks the same, only faster.

## Suggested way to build it

A small new file, `app/covers.py`, used by `following.py`:

- **Where:** `DATA / "covers"`, one file per album, named by MusicBrainz's id for
  it, such as `<album id>.jpg`. The data folder is already kept through updates
  and ignored by git. No change to the database is needed.
- **Which covers are needed:** the `latest` album of every band in
  `following.bands()`, and every album in `following.notifications()`. Work this
  list out afresh each time: fetch what is missing from it, and delete saved
  files that aren't on it. That handles unfollowing, dismissing and albums
  MusicBrainz merged, with no special cases.
- **When:** at start (which also fills in the bands already followed), after a
  band is followed or unfollowed, and after the nightly check. One background
  thread, woken when there is something to do, like the ones `following.start()`
  already starts.
- **Pace:** one cover at a time with a short pause, never many at once. The
  archive isn't MusicBrainz's own service, so this shouldn't take turns in
  `musicbrainz._ask`'s line and hold up Find. Identify Hayloft with
  `musicbrainz.NAME`, as `_open` does.
- **Size:** `front-250`, as now.
- **"No cover" and "no answer" are different.** Only a 404 means there is no
  cover: remember it, for example with an empty `<album id>.none` file whose date
  says when to ask again. After a timeout, a busy answer or no network, remember
  nothing and try again later. `musicbrainz.cover()` treats them all the same, so
  it can't be used as it is.
- **Whole files only:** check that what came is a picture, write it under a
  temporary name, then rename it. yt-dlp's update restarts Hayloft, which may cut
  a fetch short; it should simply carry on at the next start.
- **Serving:** an address such as `/following/covers/<album id>`. Accept only ids
  that look like MusicBrainz's, so the address can't reach other files. Let the
  browser keep the picture for about a week. Mind the order of the routes that
  already start with `/following/`.
- **The template:** a saved cover uses Hayloft's address. An album known to have
  none gets no `<img>`, only the gray square. One not fetched yet keeps using the
  archive's address, as today, so nothing looks worse while the first covers are
  saved. Look in the covers folder once per page, not once per band.

## Tests

In `tests/`, with invented bands and albums, and never the real internet:

- A missing cover is fetched and saved, and one already saved isn't fetched again.
- A 404 is remembered, and asked about again only after the month.
- A timeout is not remembered as "no cover", and one failure doesn't stop the rest.
- A new latest album gets its cover, and the old one's file is removed.
- Unfollowing removes the cover, unless something else on the page needs it.
- The page uses the saved, missing and not-yet-fetched cases as described.
- The address refuses ids that aren't MusicBrainz's, and paths such as `../`.

Existing tests that follow bands must not start fetching covers.

## Working safely

The owner has one server, and the Hayloft running on it is the one they really
use. So:

- Work on a branch, with a pull request, as `CLAUDE.md` says.
- Run the tests in Docker with the commands in `CLAUDE.md`.
- Try it in a temporary copy: another folder, another container name, another
  port, and its own empty data and downloads folders. Never stop, rebuild or
  replace the running one, or use its data, until the owner says so.
- Before the owner updates, remind them to copy the `data` folder somewhere safe.
  It holds their cookies, so the copy must stay private.
- Going back must stay easy: the older version simply ignores the covers folder.

## Also update

- `docs/PLAN.md`: a line in its Following section saying covers are kept on the
  server.
- This brief: anything agreed or found out while building, at the end.

## How the owner can tell it worked

1. Open Following and give the first covers some minutes to be saved. A long list
   takes longer.
2. Reload the page. The covers should appear almost at once.
3. Follow a band. Its cover appears, and is quick on the next visit.
4. Unfollow it. The page works as before.

## What was found and agreed while building

- The notes matched the code. Built as suggested, in `app/covers.py`.
- Covers that got no answer are tried again after an hour. Dismissing a
  notification also wakes the covers, so one no longer needed goes at once.
- The archive sometimes sends PNG. Only JPEG and PNG are kept, under `<id>.jpg`
  either way, and served with their real type.
- A fetch cut short by a restart leaves an `<id>.part` file, removed at the next
  look.
- The page reads the covers folder once for the bands and once for the
  notifications.
- Measured in a temporary copy following six bands: a cover took about 2 seconds
  from the archive, through 2 redirects, and about 4 milliseconds from Hayloft.
