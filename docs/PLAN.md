# Hayloft: the plan

What Hayloft is, what has been decided, and how each part should work. It is
updated whenever a decision changes.

## What Hayloft is

A self-hosted web app that uses yt-dlp to download YouTube videos and
playlists, as video or as audio only. Finished files wait in the Loft until
they are taken to their real home: single files one by one, whole albums and
playlists as one zip. It should be calm, simple and
predictable, and handle full albums especially well.

Hayloft is a tool for fetching files, not an archive. It has no features for
browsing, organizing or enjoying a collection; that is the other place's job.
Playing is for checking a download, not for listening to a collection.
Files are named and tagged in the standard way, so any media program can read
them. Hayloft isn't built around any particular one.

## Settled decisions

Changed only with the owner's agreement.

| Topic | Decision |
| --- | --- |
| Who uses it | One server, one person, with their own cookies. Others install their own copy. No logins, no accounts, no sharing a server. |
| What it downloads | Both music (audio only) and video. Full albums must work very well and predictably. |
| Screen | Made for desktop browsers. Phones are not a goal: no time goes into phone layouts or testing. |
| Look | Black, white and gray. Red only for problems and delete. The marks on the Find page are the one exception, in green and yellow. A light and a dark theme, switched in the menu bar, where the switch shows a moon or a sun: it follows the computer's setting until clicked, then remembers the choice in that browser. |
| Pages | A menu bar on every page, which stays in view when scrolling. Welcome explains the basics after a new install, and leaves the menu once its cards are cleared. Find looks for an album on YouTube by its name, or lists an artist's albums, with a number in the menu that counts the albums "Download all" left for review. Find is the opening page, and the name Hayloft in the menu bar leads there. Following lists the bands followed and their new albums, with a badge in the menu that counts those. Download starts downloads and shows current, waiting, stopped and failed ones, then the last eight that finished. The Loft holds everything that succeeded, and is searchable; the code calls it the library. Settings is a cog in the menu bar, beside the Trash. |
| Deleting | The Trash button moves things to the Trash, with no "are you sure?", except when trashing several at once from the Loft. The Trash is opened from its icon in the menu bar, or from Settings. It may fill 60% of the space that would be free if it were empty; beyond that, the oldest are erased for good, also when the disk fills up for another reason. Put Back returns a download to the Loft. A button is called Trash when things can be put back, and Delete when they are gone for good, as in the Trash itself. There, Delete erases one download, and Empty Trash erases everything. |
| Audio format | Chosen for each download: M4A (preselected; YouTube's own sound, no quality loss) or MP3 (converted, plays everywhere). |
| Video quality | Best, 1080p (preselected) or 720p. If a video doesn't come in the chosen quality, the next best below it is used. 1080p and 720p use H.264, which plays anywhere. Best saves YouTube's best copy, which may need a player such as VLC or IINA. The picture is never re-encoded, because that loses quality. The list shows the quality a video really came in. |
| Tools to build with | Python, FastAPI, Jinja2 pages with htmx, and SQLite, with a light front end. |
| Server size | 2 processor cores, 2 to 4 GB of memory, a small system disk, and room for downloads. |
| Where it runs | A Linux server at home, in Docker Compose. Never reachable from the internet. |
| The code | Public on GitHub, shared as it is, without support. Free of personal details. |
| License | GPL v3. |
| Port | Chosen when installing. A new install suggests 80, so that the server's address is enough, or 8080 if 80 is taken. Changed by running the install script again, not on a Settings page. Settings shows the app's address, read-only. |
| Checking albums | MusicBrainz (free, no key; at most 1 request per second, shared by Find and the nightly check of followed bands, never more between them; the app identifies itself by name and GitHub page, never an email). Covers from the Cover Art Archive. Sound fingerprinting (AcoustID) is a possible later extra. |
| Versions | Year.month.fix, the way Ubuntu does it. 26.12.0 is the first release of December 2026, and the last number counts the later ones in that month. The first release in a later month starts over at .0, such as 27.02.0. Tags are written `v26.12.0`. A release is made only when the owner asks for one, with its notes on GitHub. The number is in `app/config.py`, and shown at the bottom of Settings, above the owner's credit. |
| Cookies | A small Chrome extension sends YouTube's cookies to the app, automatically and by button. |
| Updating yt-dlp | Automatic every day, and a button on the Settings page. A JavaScript runtime such as Deno is installed alongside it, because YouTube now needs one. |
| Time zone | Chosen in Settings, from a list of the world's time zones. Central Time (America/Chicago) until then. It sets the log's times and the small hours of the nightly check. |
| Logs | Kept in `data/logs`, so they survive updates: at most 50 MB, the oldest dropped first. They record downloads, albums, MusicBrainz, cookies arriving or expiring, the Trash, updates and every error, but never the cookies themselves, the secret key or anyone's network address. |
| Unavailable videos | Deleted, private or blocked videos are skipped. The rest of the job finishes, and the skipped ones are listed. |

## How it works

### One link in, one file out

- Paste a video link and choose audio or video.
- The finished file appears in a list and can be downloaded.

### The queue

- Downloads run in the background, one at a time, with progress.
- Stop and Retry. A stopped download stays in the list as "Stopped".
- The oldest waiting download goes first. The list shows the current one at the
  top, then the waiting ones in their order, then what stopped or failed.
- After a restart, the queue carries on by itself.

### Pages and theme

- The black, white and gray look, and the menu bar with its dark theme switch.
- Download page: the link box, and everything not finished, under "In
  progress". Stopped and failed entries can be retried or removed.
- Loft page: finished downloads move here by themselves. Search by title,
  Save and Trash.
- **Download and Save:** "Download" always means from YouTube to Hayloft: the
  Download page and the button in a preview. "Save" always means from Hayloft to
  your computer: in the Loft and on an album's page. The one exception is "Get
  extension" in Settings.

### Cookies

- The app receives cookies only with a secret key, shown on the Settings page.
- The Chrome extension sends them when they change, or by the "Send YouTube
  cookies" button. The app replies "Cookies updated".
- Only youtube.com cookies are sent, never other Google cookies. These are all
  yt-dlp needs.
- The extension is downloaded from the Settings page as a zip.
- Each download uses a copy of the cookies, so yt-dlp never changes the originals.
- The extension's options hold the app's address (including the port) and the
  secret key.
- It is loaded through Chrome's Developer mode, with numbered steps; Edge and
  Brave work too.
- Cookies travel only over the home network or Tailscale.
- A cookies.txt upload on the Settings page is the backup.
- Expired cookies show one message: "Your YouTube cookies have expired".

### Albums

- **Preview before downloading:** album, artist, cover, numbered tracks and any
  unavailable ones. The album and artist names can be corrected first.
- YouTube Music album playlists are preferred; they carry the real names.
- Track numbers follow the album order.
- File names are always `Artist/Album/01 - Title`. The year is in the tags,
  not in the folder's name.
- Every file is tagged with artist, album, title, track number, year and a
  square cover.
- **Final check:** for example "12 of 12 tracks". If anything failed, the album
  says which track and offers "Retry missing". An incomplete album is never
  passed off as complete.
- An incomplete album stays on the Download page until it is retried or
  removed. What did download is in the Loft, marked incomplete.
- "Save" on the album's page sends the album folder as one zip, named
  `Artist - Album.zip`, with "incomplete" in the name if it is. A zip of several
  things from the Loft never says so in its name: the Loft says it first.
- **Checking the sound:** each track of an audio album has a play icon. A bar at
  the bottom shows the track, with a pause icon, a slider and a cross to close it.
  It goes on to the next track by itself and stops when the page is left. Nothing more: no
  playlists, shuffle or playing in the background.
- **Several at once:** check the boxes in the Loft and click "Save" in the bar
  that appears, to get one zip laid out as `Artist/Album/01 - Title`. The box on
  the line that counts the items checks everything shown: the whole Loft, or what
  a search found. The zip is named after the bands: `Band.zip` for one,
  `Band A, Band B.zip` for two (in alphabetical order), and for more the two
  shortest names and "more", such as `Low, Wire, more.zip`. Singles count for
  nothing, and capitals don't make a band different. With no band at all it is
  "Hayloft.zip", and it never says "incomplete". "Trash" in the same bar moves
  them all to the Trash, after the browser asks "are you sure?".
- **Incomplete albums among them:** as soon as one is checked, a red line after
  the count of checked items says so: "Incomplete: Album, 9 of 12 tracks" for one,
  "3 incomplete albums" for more. The bar reads: count, that line, Review, Clear,
  Trash, Save. Save still takes one click, with no question. "Review" shows only
  the incomplete albums checked, with "← Back" to the list as it was; every check
  stays as it was meanwhile. Trash keeps the review list.
- **Music videos:** YouTube sometimes puts music videos in an album's playlist.
  Their sound isn't the album's and can include intros and talking. The preview
  of an audio download warns about them, marks each one and offers Cancel, so
  another playlist can be found.
- A link to one video inside a playlist downloads only that video.
- Video playlists work the same way without the music tags: choose a quality,
  and the playlist becomes a folder of numbered videos.

### MusicBrainz

- Find the closest release, using track count and track lengths.
- Show one line, such as "Matches MusicBrainz: 12 of 12 tracks", or list the
  differences: missing tracks, a different order, bonus tracks.
- If several editions fit equally well, offer a short choice.
- Use MusicBrainz's names, titles, order, year and cover when there is a match.
  One click switches back to YouTube's. The names can still be corrected.
- If nothing is found, say so in one line and use the playlist's own details.
- In a playlist made by a fan, the artist comes from the titles ("Artist - Song"),
  not from the fan's channel, with or without a match.
- The check runs once the preview is showing. Download waits for it, so the
  result never depends on how fast it is clicked; "Skip" ends the wait. It runs
  again when the album or artist is corrected. If MusicBrainz is too busy, the
  preview says so and offers "Check again".
- The year is when the album first came out, not when the edition did.
- With MusicBrainz's details, a song that YouTube's playlist lacks counts as
  missing, so the album is marked incomplete.
- A track with a very different length is pointed out: YouTube sometimes puts a
  music video in place of the album's own recording.

### Find

- Two boxes, Artist and Album. Nothing is searched until "Find" is clicked.
  "Clear" beside it empties both boxes and forgets the results, for a clean page;
  a search still running stops asking. The format stays as it was.
- With only an artist, it lists their studio albums with the year, oldest first:
  no live albums, compilations or singles. "Find" beside one searches for that
  album, and "All albums by …" goes back. Others with a similar name are offered
  in one line. "Download all" queues the sure ones, as below.
- Gentle: that list takes two requests to MusicBrainz and none to YouTube. The
  answers are remembered until a restart, and a picked album isn't looked up by
  name again.
- YouTube Music's albums come first, then playlists whose title holds the album's
  name. At most seven are read, one at a time, and at most five are shown. The
  search itself doesn't use the cookies.
- MusicBrainz is asked once what the album should hold, while YouTube is being
  searched. Each candidate is compared with that answer, such as "12 of 12
  tracks" or "11 of 12 tracks · 1 music video".
- Results show at once and are marked "Checking…" until they are compared. Then
  the best goes first, and what isn't the album is left out.
- A result that isn't the standard edition says so, such as "24 of 24 tracks ·
  Deluxe edition, 14 more than the original", or a longer or shorter edition. It
  isn't a flaw, so the mark stays green, and of two that fit as well the standard
  goes first. The standard edition is any that came out in the album's first
  year, unless it says deluxe, anniversary or such; a later one is standard too if
  it has as many tracks as one of those.
- A mark to the left of each cover says how it fits: a spinner while checking, a
  green circle with a check mark when every track matches, a yellow triangle with
  an exclamation point when something differs, and a gray question mark when there
  is nothing to compare it with.
- If MusicBrainz doesn't know the name, it is asked again by the songs of the
  first candidate, because YouTube sees through spelling mistakes.
- "Preview" opens the usual preview, so an album is always checked before it is
  downloaded: by the owner, or by a perfect match of the standard edition on
  YouTube Music.
- What the search learned isn't asked again: the preview opens with
  MusicBrainz's details in place, and only the cover is still fetched. YouTube's
  own artist and year are looked up only if "YouTube" is chosen.
- "Download" in a preview opened from Find goes back to Find, to pick the next
  one: to the artist's list if the album came from there, or else to the results.
  A line at the top says that it was added to the queue, with a button to the
  Download page. Pasted links still go to the Download page.
- What Hayloft already has is marked: "In the queue", "Downloading…" or "In the
  Loft", with the count if it is incomplete. In an artist's list, such an album
  has "Open" in place of "Find". It opens the album in the Loft, or the Download
  page while it is in the queue. To get it again, type its name.
- The format stays as it was last chosen there, until a restart.
- One search at a time. It goes on when the page is left, and its results stay
  until the next search or a restart.

### Download all

The whole brief is in [`briefs/download-all.md`](briefs/download-all.md).

- **The button,** "Download all", is beside Follow on an artist's list of albums,
  where the artist MusicBrainz found is in view. It uses the format chosen above,
  and isn't there when nothing is left to do. While it runs, "Stop" takes its
  place: what is queued stays queued, and albums not checked yet go back to a
  plain "Find". No new page, no "are you sure?" and no new setting.
- **Albums go oldest first,** one at a time. Left out: those in the queue or the
  Loft, also when incomplete; those not out yet; and those already gone through,
  until dismissed. Starting another artist meanwhile puts theirs after these. It
  goes on when the page is left, when "Clear" is clicked, and after a restart.
- **Each album:** MusicBrainz is asked for its editions by the album's own id,
  then YouTube Music is searched and its albums are read. Fans' playlists are
  searched only when nothing can be queued, so most albums need fewer requests
  than a Find. One request to YouTube at a time, with Find's pause, and while Find
  is searching the run waits.
- **Queued by itself only** when one of YouTube Music's own albums has Find's
  green check, every length is known on both sides, YouTube hides no track, and
  it matches an official standard edition. It is queued as the Download button
  would, with MusicBrainz's details and cover, and its band is followed as usual.
  Of two editions found, the standard is queued, and its card says "A deluxe
  edition is also available: 24 tracks".
- **The others wait for review,** with Find's yellow triangle, "Needs your review"
  and the first reason that applies: only a deluxe, longer or shorter edition was
  found (with both track counts), only a fan's playlist matches, the closest has a
  flaw (as Find words it), nothing found on YouTube, or MusicBrainz has no track
  list. Find works as normal, and Dismiss clears the note. Queuing the album from
  its search clears it too.
- **No answer is not "nothing":** when MusicBrainz is too busy or YouTube can't be
  searched or read, the album says "Couldn't check", with Find's gray question
  mark and "Try again". It is tried once more at the end of the run. If YouTube
  can't be searched for two albums running, the run stops there, and the rest say
  "Couldn't check".
- **The list updates itself** while a run goes on, only where something changed,
  so no button moves or goes dead under the mouse.
- yt-dlp's update waits for a run, as for the nightly check.
- **Getting back to the reviews:** a number beside Find in the menu counts the
  albums waiting for review, like Following's, and is gone at zero. "Couldn't
  check" and a note about a deluxe edition don't count. When Find isn't showing
  that artist's list, a line above the results says "2 albums by The Band need
  your review", with "Show albums".
- **Find on a reviewed album** shows what the run already read, without asking
  YouTube again. Only the last five are kept; for the others, and after a
  restart, it searches as normal.

### Following

The whole brief is in [`briefs/following.md`](briefs/following.md).

- **The page,** top to bottom: a search box to follow a band; one card per new
  album, newest first, with its cover, a one-line note, Find and Dismiss; then the
  bands followed, in alphabetical order. A band's card shows its MusicBrainz
  description, its latest studio album with the year and cover, any album held
  until its release day ("Coming 14 February"), and when it was last checked. One
  button: Unfollow.
- A band is followed by its MusicBrainz ID, never by name. Unfollow forgets the
  band, its albums and its notifications, with no "are you sure?".
- **On download:** a band is followed when one of its albums goes in the queue
  with MusicBrainz's details, never Various Artists, and never a band that was
  unfollowed. On by default, and turned off on a Following card in Settings. The
  bands of the albums already in the Loft are followed once, after the update.
  Following one by hand still works, also after an unfollow.
- **From Find:** a Follow button beside the artist's name in their list of
  albums, or "Following" as plain text. It asks MusicBrainz nothing more. The page
  stays as it is.
- **The nightly check,** once a night at a random minute between 1 and 5 in the
  morning, in the time zone chosen in Settings: one
  request per band, for the same studio albums as Find's artist list, every page
  of it. In the same line as Find's requests.
- The albums a band already has when it is followed are known, and never
  notified, except one that isn't out yet: it is held until its day, like any
  other. An album not seen before becomes a notification, unless it is dated
  in the future (held until that day) or has the name of one already known
  (MusicBrainz merging two entries).
- **When MusicBrainz is busy:** asked again, more slowly each time, as long as
  MusicBrainz says to wait. A band without an answer is tried again an hour later,
  up to three times a night. A failed check changes nothing, and no album is ever
  treated as gone. One quiet line says so only if no band could be checked three
  nights running.
- **Notifications** say "New album, out 3 March 2027." when it came out in the
  last 12 months, "Released in 1994. It was only just added to MusicBrainz…" when
  older, and "Release date unknown." without a date. New albums go first.
- Find opens the Find page with the band and album searched, as usual. A
  notification clears itself when that album is queued from its search, or with
  Dismiss. The Loft and queue don't matter.
- **Covers are kept on the server,** small copies in `data/covers`, so the page
  loads quickly and asks no outside server each time. Each is fetched once, in
  the background, one at a time; until then it comes from the Cover Art Archive.
  An album with no cover is asked about again after a month. Covers no longer
  shown are removed. The archive isn't MusicBrainz's own service, so this doesn't
  take turns in its line.
- The badge is black and gray like the Welcome badge, and gone at zero. No "Check
  now" buttons and no band photos. One line explains that MusicBrainz is kept by
  volunteers, so new albums can appear a few days late.
- A fourth Welcome card explains it, and appears once on installs that already
  cleared the others.

### Installing and updating

- A one-command install script, `install.sh`. It installs Docker if needed and
  asks for the port and the folder for finished downloads. Running it again
  changes the port or finishes an update; the folder is asked only once.
- An install guide, [`INSTALL.md`](INSTALL.md), written for anyone installing
  their own copy.
- Easy yt-dlp updates: once a day, when nobody is using Hayloft, or at once with
  "Update now" on the Settings page. A new version is tried out first, and only
  used if Hayloft works with it. Hayloft then restarts itself, never in the
  middle of a download.
- **Welcome page:** a new install opens on it the first time. The first card says
  what Hayloft does and asks to go through the others. Those explain
  the YouTube cookies, MusicBrainz, the Download and Loft pages, and Following.
  A card added in an update shows once on installs that cleared the others. "Got it"
  clears a card, and a badge in the menu counts them, such as "1/3". When all are
  cleared, the page leaves the menu. A card at the bottom of Settings brings it
  back from the start.
