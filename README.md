# Hayloft

A web app for your own server that downloads whole music albums from YouTube.
Type an artist and an album, and Hayloft finds a complete copy, checks it track
by track with MusicBrainz, and saves it named, numbered and tagged in the
standard way, ready to move to wherever you keep your music. It can also follow
your favorite bands and tell you when a new album comes out.

It is made for one person, on a home network, using a desktop browser.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/find-results-dark.png">
  <img src="docs/images/find-results-light.png" alt="The Find page with three playlists of one album: one has all 10 tracks, one includes a music video, and one lacks a track">
</picture>

## What it does

- **Finds albums.** Type an artist and an album, or only the artist to pick from
  their studio albums. Hayloft searches YouTube and compares what it finds with
  MusicBrainz, a free encyclopedia of music, track by track. "Download all" goes
  through an artist's albums and queues those that match perfectly, leaving the
  rest for you to look at, each saying why.
- **Shows what's wrong before you download:** missing tracks, extra ones, or music
  videos in place of the album's own recordings.
- **Takes care of YouTube's cookies.** YouTube often stops downloaders with
  "confirm you're not a bot", and the usual fix is exporting your cookies by hand,
  again and again. Hayloft's small Chrome extension sends them by itself and keeps
  them fresh. If they ever expire, Hayloft says so in one line. They stay on your
  server and go only to YouTube.
- **Names and tags albums properly,** with MusicBrainz's artist, album, titles,
  track order, year and cover, in files like `Artist/Album/01 - Title.m4a`, as M4A
  or MP3.
- **Never calls an incomplete album complete.** It says which tracks are missing
  and can try them again.
- **Follows bands.** Every night, Hayloft checks MusicBrainz for new studio albums
  by the bands you follow, and counts them in the menu. Downloading an album
  follows its band, unless you turn that off.
- **Takes links too.** Paste one to an album or a playlist.
- **Hands over the files** one by one, as a zip, or straight from their folder.
- **Keeps yt-dlp up to date** by itself. That is the part that downloads from
  YouTube.

It isn't a media library or a player. It fetches albums, and what you do with them
next is up to you.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/album-preview-dark.png">
  <img src="docs/images/album-preview-light.png" alt="The preview of an album, with its cover, names, year and tracks, and a line saying it matches MusicBrainz: 10 of 10 tracks">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/following-dark.png">
  <img src="docs/images/following-light.png" alt="The Following page: two new albums by followed bands, with Find and Dismiss, and four bands followed, one with an album coming in February">
</picture>

<sub>The bands in these pictures are invented.</sub>

### Videos too

Hayloft also downloads single videos and video playlists from a link, as MP4 in
the best quality, 1080p or 720p. A playlist becomes a folder of numbered videos.

## Install

You need a server running Ubuntu 22.04 or newer, or Debian 12 or newer, with at
least 2 GB of memory. A virtual machine is fine. Run this on it:

```
curl -fsSL https://raw.githubusercontent.com/cainram/hayloft/main/install.sh | bash
```

It installs Docker if it's missing, asks two questions, and ends with the address
to open. The **[install guide](docs/INSTALL.md)** explains each step, and how to
add your YouTube cookies, update and uninstall.

To read the script before you run it:

```
git clone https://github.com/cainram/hayloft.git ~/hayloft
cd ~/hayloft
less install.sh
./install.sh
```

> [!WARNING]
> **Never make Hayloft reachable from the internet.** It has no login: anyone who
> can open its address can use it. Keep it on your home network, or on a private
> network such as [Tailscale](https://tailscale.com).

## Good to know

- **Shared as it is.** There is no support, and no promise of updates or fixes.
- **Use it responsibly.** Download only what you have the right to. YouTube's
  terms and your country's laws are yours to follow. Hayloft isn't connected to
  YouTube or Google.
- **Your cookies are optional.** If you give Hayloft your YouTube cookies, it uses
  your account, and YouTube may limit accounts that download a lot.
- **Built with AI.** The code was written by Claude, Anthropic's AI model, and
  directed and tested by a person.

Hayloft is free software under the [GPL v3](LICENSE). It relies on
[yt-dlp](https://github.com/yt-dlp/yt-dlp), [ffmpeg](https://ffmpeg.org),
[htmx](https://htmx.org) and [MusicBrainz](https://musicbrainz.org).
