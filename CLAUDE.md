# CLAUDE.md: working on Hayloft

Hayloft is a self-hosted web app that uses yt-dlp to download YouTube videos
and playlists, to be taken elsewhere. It is a tool for fetching files, not an
archive: no features for browsing or organizing a collection. Files are named
and tagged in the standard way, never for one particular media program. One
server, one person.

Read [`docs/PLAN.md`](docs/PLAN.md) next. It holds the decisions and how each
part should work. Don't change anything in its "Settled decisions" without
asking.

## How we build

- Claude builds in small pieces, each on its own branch with its own pull
  request. Never commit straight to `main`.
- Each pull request says in plain words what changed and how to try it, with
  numbered steps.
- The owner tests it and merges it. Claude never merges.
- Claude tests what it can first, and says plainly what it couldn't test.

## Releases

Versions are year.month.fix, such as 26.12.0; the plan has the rule. Make one only
when the owner asks:

1. Set `VERSION` in `app/config.py`, in a pull request.
2. Once it is merged, tag `main` as `v26.12.0` and publish a GitHub release with
   notes in plain words: what is new, and how to update.

## Testing

The computer itself only has Docker, so run the checks in there:

```
docker build -t hayloft-next .
docker run --rm -v ./tests:/hayloft/tests:ro hayloft-next sh -c "pip install -q --root-user-action=ignore httpx && python -m unittest"
```

Click-test pages in a temporary copy, never in the owner's running Hayloft:
its library and cookies are real.

## Design rules

- **Calm.** Fewer buttons, notices and settings. The app quietly does the right
  thing rather than asking.
- **Desktop first.** This is a desktop web app. Don't spend time on phone
  layouts or phone testing.
- **Black, white and gray,** in a light and a dark theme. Red is only for
  problems and delete. The marks on the Find page are green and yellow. Check
  both themes when changing how a page looks.
- **Assume the owner is competent.** No "are you sure?": the Trash is the
  safety net. The one exception is trashing several things at once in the Loft.
- Maintenance and diagnostics go on the Settings page, not the everyday pages.
- Navigation links such as "← Back" are drawn as buttons.
- A button says Trash when things can be put back, and Delete when they are
  gone for good.
- Actions are plain buttons, with those two in red. Use a drop-down menu only when
  there are too many to show.
- Download means from YouTube to Hayloft. Save means from Hayloft to the owner's
  computer. The one exception is "Get extension" in Settings.
- Problems are reported in one clear sentence, not a wall of errors.
- Never present an incomplete album or download as complete.

## Ground rules

- **No personal details, ever.** Never put anyone's name, email, addresses or
  machine names in any file, commit or pull request. This repository is public.
  The one exception is the owner's credit at the bottom of Settings.
- **Cookies are secrets.** They open the owner's YouTube account. Never commit,
  log or display them, and accept them only with the secret key.
- **Gentle on YouTube.** Download one thing at a time, never like bulk
  scraping.
- **Gentle on MusicBrainz.** At most 1 request per second. Identify the app by
  name and its GitHub page, never an email.
- **No community scaffolding.** No contribution guides, issue templates, codes
  of conduct, badges or changelogs. What is new goes in the notes of each GitHub
  release.
- **No real music.** Tests, examples, screenshots and pull requests use invented
  artists, albums and links. The README's pictures are in `docs/images`, in both
  themes; take new ones when those pages change.

## Keeping this up to date

When a working rule changes, update this file. When a decision changes, update
`docs/PLAN.md`. Do it in the same commit as the work.
