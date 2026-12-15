# Installing Hayloft

This guide takes you from an empty server to your first download. It takes
about 20 minutes, most of it waiting.

## What you need

- **A server that stays on,** running Ubuntu 22.04 or newer, or Debian 12 or
  newer. It can be a real computer or a virtual machine (a computer inside a
  computer, such as a VM on Proxmox).
- **2 processor cores and 2 to 4 GB of memory.**
- **20 GB of disk for the system,** plus room for your downloads. An album takes
  about 100 MB, and an hour of 1080p video 1 to 2 GB.
- **An account on the server that may use `sudo`,** which runs a command as the
  administrator.

> [!WARNING]
> **Never make Hayloft reachable from the internet.** It has no login. Anyone who
> can open its address can use it, delete your files and read its secret key.
> Keep it on your home network, and don't forward a port to it on your router. To
> use it away from home, use a private network such as
> [Tailscale](https://tailscale.com).

## 1. Install

1. Open a terminal on the server. From another computer, that is usually
   `ssh yourname@your-server`.
2. Start the installer. It puts Hayloft in a folder called `hayloft` in your home
   folder:

   ```
   curl -fsSL https://raw.githubusercontent.com/cainram/hayloft/main/install.sh | bash
   ```

   If it says `curl: command not found`, run `sudo apt update && sudo apt install -y curl`
   first.

3. Answer two questions. Pressing Enter accepts the answer in brackets.
   - **Port for Hayloft's address.** A port is like an apartment number: it
     tells apart the programs on one server. Browsers use 80 by themselves, so
     with 80 the server's address is all you type. If something else on the
     server uses it, the installer suggests another, such as 8080, which you
     then type after the address: `http://192.168.1.20:8080`.
   - **Folder for finished downloads.** Accept the suggestion, or give a folder
     on a bigger disk, such as `/mnt/media/hayloft`. Use a folder just for
     Hayloft. You are asked this only once.

The installer also installs Docker if it's missing. Docker runs Hayloft in its
own sealed box, with everything it needs inside.

**It worked if** the last lines say "Hayloft is running", followed by an address
such as `http://192.168.1.20`.

## 2. Try it

1. Open that address in a browser on your computer. The first time, you see a
   few cards that explain how Hayloft works. Click **Got it** on each one.
2. Click **Download** in the menu, paste a link to a YouTube video and click
   **Download**.
3. When it's done, it moves to the **Loft**. Click **Download** there to save it
   to your computer.

For an album, open the **Find** page and type the artist and the album, or only
the artist to choose from their studio albums. Hayloft
searches YouTube and shows which playlists have every track. Or paste the link of
its playlist on the **Download** page. YouTube Music's album pages give
the best results. Hayloft shows a preview first, so you can check it.

## 3. Add your YouTube cookies (optional)

Cookies are what keeps you signed in to a website. With yours, Hayloft can also
download private playlists and age-restricted videos. Public videos usually work
without them, but if YouTube asks to "confirm you're not a bot", cookies help.

Treat cookies like a password: they open your YouTube account. Hayloft keeps
them on your server and sends them only to YouTube.

1. In Hayloft, open **Settings**: the cog at the top right.
2. Follow the steps under **Chrome extension**. They also work in Edge and
   Brave.

**It worked if** the **YouTube cookies** card says "Last updated" and a time.

## Taking your files elsewhere

In Hayloft's **Loft**, click **Download** for a single file, or open an album or
playlist and click **Download** at the top to get it all as one zip file. To
get several at once, check their boxes and click **Download** in the bar that
appears.

To check how an album sounds first, open it and click the play icon beside a track.

You can also copy files straight from the downloads folder, which is laid out
like this:

```
Audio/Artist/Album/01 - Title.m4a
Video/Title.mp4
```

Albums are tagged with the artist, album, title, track number, year and cover,
so music programs recognize them.

Once the files are in their new home, click **Trash** beside them in the
Loft, or check several boxes to do it all at once. They move to the Trash,
the bin icon in the menu bar. It fills at most 60% of the free disk space and
erases the oldest first, or everything when you empty it.

## Looking after Hayloft

Run these commands in Hayloft's folder, which is `hayloft` in your home folder:

```
cd ~/hayloft
```

### Update Hayloft

```
git pull && ./install.sh
```

Press Enter to keep the port. Your downloads, cookies and settings stay.

yt-dlp, the part that downloads from YouTube, updates itself every day. If
downloads suddenly stop working, open **Settings** and click **Update now**.

### Change the port

```
./install.sh
```

Type the new port when asked. Then enter the new address in the Chrome
extension: right-click its icon and choose **Options**.

### Back up

Everything Hayloft remembers is in the `data` folder, and your files are in the
downloads folder. Keep copies of `data` private: your cookies are in it.

### Remove Hayloft

1. Stop it and remove its box:

   ```
   sudo docker compose down --rmi local
   ```

2. Move any downloads you want to keep out of the `downloads` folder.
3. Delete Hayloft, with everything in its folder:

   ```
   cd ~ && sudo rm -r hayloft
   ```

If you chose another folder for your downloads, it's still there.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| The address doesn't open | Use `http://`, not `https://`, and include the port if it isn't 80. Your computer must be on the same network as the server. |
| "Another program is using port …" | Choose another number, such as 8080. |
| "Hayloft isn't allowed to save files in …" | Run the command the installer shows, then `./install.sh` again. On a network drive, allow it in the drive's own settings. |
| "Your YouTube cookies have expired" | Open YouTube in the browser that has the extension. It sends fresh ones. |
| Downloads fail | Open **Settings** and click **Update now** in the yt-dlp card. |
| Anything else | The log says what Hayloft was doing: `tail -n 50 data/logs/hayloft.log`. If Hayloft doesn't start at all, use `sudo docker compose logs --tail 50`. |
