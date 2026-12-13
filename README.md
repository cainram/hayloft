# Hayloft

A web app for your own server that downloads YouTube videos, albums and
playlists, as video or as audio only. It finds albums by their name and checks
them with MusicBrainz. Then it names, numbers and tags them in the standard way,
ready to be moved to wherever you keep your media.

It is made for one person, on a home network, using a desktop browser.

## Install

On a server running Ubuntu or Debian:

```
curl -fsSL https://raw.githubusercontent.com/cainram/hayloft/main/install.sh | bash
```

It installs Docker if it's missing, asks two questions, and ends with the address
to open. The **[install guide](docs/INSTALL.md)** explains each step, and how to
add your YouTube cookies, update and uninstall.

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
