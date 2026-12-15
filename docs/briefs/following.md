# Hayloft — brief: Following bands

Dec 15, 2026

Build a Following page: I follow bands, Hayloft checks MusicBrainz every night for
studio albums that appear after I followed them, and a badge in the menu bar
counts what's new. Everything here was agreed in planning; build it in small pull
requests as usual, and ask me before changing any of it.

## Before building: plan changes

Add the feature to `docs/PLAN.md` first, in the same pull request as the first
piece of work.

- Pages row: add Following, with its menu badge.
- A new "Following" section under "How it works": this brief, condensed.
- Gentle on MusicBrainz: the nightly check and Find share the same limit of at
  most 1 request per second, never more between them.

## The Following page

The page is called Following, with Follow and Unfollow buttons. It is in the menu
bar, and the page has three parts, top to bottom.

1. **Follow a band:** a card with a search box. Typing a band's name and
   searching lists matching artists from MusicBrainz, each with MusicBrainz's
   short description (such as "UK rock band") so the right one can be picked, and
   a Follow button.
2. **Notifications:** one card per new album, newest first. Each shows the cover
   (from the Cover Art Archive, when there is one), the album, the band, a
   one-line note (see Notifications) and two buttons: Find and Dismiss. When there
   are none, this part doesn't show.
3. **Bands I follow:** one card per band, in alphabetical order. Each shows the
   band's name and MusicBrainz description, the latest studio album it knows with
   its year and cover, any album held until its release day ("Coming 14
   February"), and when it was last checked ("Checked last night"). One button:
   Unfollow.

- Follow by MusicBrainz ID, never by name, so bands with the same name are never
  mixed up.
- Unfollow forgets the band, its known albums and its notifications, with no "are
  you sure?". It is easy to follow again.

## Following from Find

When the Find page lists an artist's studio albums, a Follow button sits beside
the artist's name. If I already follow that band, it shows "Following" instead,
as plain text, not a button. Unfollowing is done on the Following page.

Following from Find needs no extra MusicBrainz request: Find already knows the
band's ID and studio albums.

## The nightly check

Once a night, Hayloft asks MusicBrainz for each followed band's official studio
albums (the same question Find's artist list asks: one request per band). It
compares the answer with the albums it already knows for that band.

1. When a band is followed, every studio album already listed is recorded as
   known, with no notifications. Only albums that appear afterwards count.
2. An album not seen before becomes a notification, unless it is held or is a
   merged duplicate (below).
3. **Held until release day:** an album dated in the future is held quietly and
   shown on the band's card ("Coming 14 February"). It becomes a notification on
   its release date, because YouTube won't have it before then. If MusicBrainz
   changes the date, the new one is used.
4. **Merged duplicates stay quiet:** if an "extra" album has the same name as one
   already known for that band, it is MusicBrainz tidying two entries into one.
   Hayloft updates its record and notifies nothing.
5. **Pace:** every request waits its turn in the same line as Find's, at most 1
   per second, as Hayloft does now. Fifty bands take about a minute. The check
   runs once a night, starting at a random minute in the small hours rather than
   on the hour, when many programs ask MusicBrainz at once.
6. **When MusicBrainz is busy or slow:** a "too busy" answer or a timeout is tried
   again, waiting longer each time, and as long as MusicBrainz asks when it says.
   Unlike Find, the night check is never in a hurry. A band that still gets no
   answer is skipped and tried again an hour later, up to three times that night,
   then the next night. A failed check changes nothing: no album is ever treated
   as gone, and nothing is notified from a partial answer. The band's card simply
   shows when it was last checked. Problems go in the logs. Only if no band could
   be checked for three nights running does one quiet line on the page say so.
   Long lists: if a band has more than 100 studio albums, every page of the answer
   is read, so none look new by mistake.
7. **Logs:** what the check found goes in the logs, like everything else
   MusicBrainz does.

## Notifications

Every album that appears in a followed band's list after I followed it gets a
notification. Hayloft never tries to guess what I already have: downloads are
taken elsewhere and deleted regularly, so the Loft and queue say nothing about it.

| Kind | When | The card's note |
| --- | --- | --- |
| New album | First released in the last 12 months (or held until today) | "New album, out 3 March 2027." |
| Newly listed | First released more than 12 months ago | "Released in 1994. It was only just added to MusicBrainz, so it probably wasn't in this band's list when you looked before." |
| Date unknown | MusicBrainz gives no release date | "Release date unknown. It was only just added to MusicBrainz." |

- The year is when the album first came out, not when an edition did, as
  elsewhere in Hayloft.
- New albums are listed first, then the others, newest first.
- Find opens the Find page with the band and album filled in and searched, so the
  album goes through the usual check, marks and Preview before it is downloaded.
- A notification clears itself when its album is added to the queue from a search
  it started. Dismiss clears it at once. Neither depends on what is in the Loft.
- The badge on Following in the menu bar counts the notifications, and disappears
  at zero.

## Design notes

- Badge colour: the same quiet black-and-gray style as the Welcome badge, not
  red. Red stays for problems and delete.
- Calm: one button per band card (Unfollow), and no "Check now" buttons. Once a
  night is enough; for anything sooner, I can look a band up on Find myself.
- No band photos: MusicBrainz has none, and fetching them from elsewhere isn't
  worth it. Album covers are enough.
- One quiet line on the page explains that MusicBrainz is kept by volunteers, so
  a small band's new album may appear there a few days late.
- Stays a list of bands and new albums, never a catalogue of everything a band has
  made: Hayloft fetches files, it doesn't organize a collection.
- Welcome page: add a card about Following (see "The Welcome card" below).
- No real music in tests, examples, screenshots or pull requests: invented bands
  and albums only, as the rules say. Take README pictures in both themes if this
  page is shown there.

## The Welcome card

Add a fourth card to the Welcome page, after "Find, Download and Loft", with a Got
it button like the others. The menu badge then counts four cards, such as "1/4".

It also appears on installs that already cleared the Welcome page: after the
update, the page comes back to the menu with only this card waiting ("3/4"), then
leaves again once it's cleared. That way an existing user learns about the
feature too.

Suggested wording, in the same tone as the other cards:

> **Follow your favorite bands**
>
> Follow a band, and Hayloft checks MusicBrainz once a night for new studio
> albums.
>
> - Click Follow on the Following page, or beside an artist's albums on Find.
> - When a new album comes out, it appears on the Following page, and a number
>   beside Following in the menu counts them.
> - Click Find to look for it on YouTube, as usual, or Dismiss if you don't want
>   it.
> - Only albums that appear after you follow a band are shown, not the ones it
>   already had.
>
> MusicBrainz is kept by volunteers, so a small band's new album may show up a
> few days late. An older album that has only just been added to MusicBrainz is
> shown too, with a note saying so.

The last paragraph is the card's gray hint line, like the other cards' hints.

## Agreed afterwards

Dec 15, 2026:

- An album that is announced but not out yet when a band is followed is held
  until its release day, like one announced later, so it isn't missed.
- Hayloft uses the server's own time zone, so "the small hours" are the server's.
  The log shows local time too.
- Later the same day: the time zone is chosen on a card in Settings instead,
  Central Time (America/Chicago) until then.
- Later still: a band is followed by itself when one of its albums is downloaded
  with MusicBrainz's details, on by default, with a switch in Settings. Various
  Artists and bands unfollowed on purpose are left out. The Follow button on Find
  stays, for bands not downloaded from yet.

