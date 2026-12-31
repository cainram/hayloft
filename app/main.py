"""Hayloft's web pages."""

import html
from datetime import date
import io
import json
import logging
import shutil
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import (
    albums,
    cookies,
    covers,
    download_all,
    downloader,
    finder,
    following,
    library,
    links,
    logs,
    musicbrainz,
    store,
    time_zone,
    trash,
    updates,
    welcome,
)
from .config import DOWNLOADS, VERSION
from .links import LinkError

log = logging.getLogger("uvicorn.error")

HERE = Path(__file__).parent
EXTENSION = HERE.parent / "extension"

# Far more than YouTube's cookies ever need.
COOKIES_LIMIT = 1_000_000

CHOICE_NAMES = {
    "m4a": "M4A",
    "mp3": "MP3",
    "best": "Best",
    "1080": "1080p",
    "720": "720p",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    new = store.prepare()
    time_zone.apply()
    logs.start()
    if new:
        welcome.begin()
    welcome.offer_later_cards()
    downloader.prepare()
    log.info(
        "Hayloft %s started with yt-dlp %s. Cookies: %s. Free disk space: %s",
        VERSION,
        updates.current(),
        "yes" if cookies.status()["present"] else "none",
        file_size(shutil.disk_usage(DOWNLOADS).free),
    )
    # yt-dlp's update restarts Hayloft, so not in the middle of the nightly check,
    # nor of Download all.
    updates.start(
        wake=downloader.wake,
        idle=lambda: store.idle() and not following.checking() and not download_all.running(),
    )
    following.start()
    download_all.begin()
    yield


app = FastAPI(title="Hayloft", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.add_middleware(updates.Activity)
templates = Jinja2Templates(directory=HERE / "templates")


@app.middleware("http")
async def only_from_hayloft(request: Request, answer):
    """Stops other websites from pressing Hayloft's buttons behind your back.

    Hayloft's pages add this header; a browser won't let another site add it.
    The extension's door, /api/, has the secret key instead. The Loft's zip is
    sent as a plain form, which can't add it, and changes nothing.
    """
    if (
        request.method not in ("GET", "HEAD")
        and not request.url.path.startswith("/api/")
        and request.url.path != "/library/zip"
        and "hx-request" not in request.headers
    ):
        return Response("This must be sent from Hayloft's own pages.", 403)
    return await answer(request)


def file_size(size: int) -> str:
    if size >= 1_000_000_000_000:
        return f"{size / 1_000_000_000_000:.1f} TB"
    if size >= 1_000_000_000:
        return f"{size / 1_000_000_000:.1f} GB"
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    return f"{max(size // 1000, 1)} KB"


def asset(name: str) -> str:
    """A link that changes with the file, so browsers never show an old copy."""
    return f"/static/{name}?v={int((HERE / 'static' / name).stat().st_mtime)}"


def clock(seconds: int | None) -> str:
    """A length such as 3:58 or 1:02:03."""
    if not seconds:
        return ""
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


templates.env.filters["file_size"] = file_size
templates.env.filters["clock"] = clock


def long_date(when: str, always_year: bool = False) -> str:
    """Such as "14 February", with the year if it isn't this one."""
    try:
        day = date.fromisoformat(when)
    except ValueError:
        if len(when) == 7:  # only the month is known
            return f"{date.fromisoformat(when + '-01'):%B %Y}"
        return when  # only the year
    shown = f"{day.day} {day:%B}"
    return shown if day.year == date.today().year and not always_year else f"{shown} {day.year}"


templates.env.filters["long_date"] = long_date
templates.env.globals["asset"] = asset
templates.env.globals["welcome_progress"] = welcome.progress
templates.env.globals["choice_names"] = CHOICE_NAMES
templates.env.globals["following_count"] = following.count
templates.env.globals["followed_bands"] = following.followed
templates.env.globals["saved_covers"] = covers.saved
templates.env.globals["run_albums"] = download_all.albums_of
templates.env.globals["run_running"] = download_all.running
templates.env.globals["run_to_do"] = download_all.to_do
templates.env.globals["review_count"] = download_all.count
templates.env.globals["reviews"] = download_all.reviews


def list_context() -> dict:
    items = downloader.listed()
    return {
        "items": items,
        "recent": library.recent(),
        "progress": downloader.progress,
        "cookies_expired": cookies.status()["expired"],
        "busy": any(downloader.pending(item) for item in items),
    }


@app.get("/")
def home():
    """Hayloft opens on Find, unless the Welcome page comes first."""
    return RedirectResponse("/welcome" if welcome.comes_first() else "/find", 303)


@app.get("/download")
def download_page(request: Request):
    return templates.TemplateResponse(request, "downloads.html", list_context())


@app.get("/welcome")
def welcome_page(request: Request):
    welcome.opened()
    if not welcome.cards():
        return RedirectResponse("/", 303)
    return templates.TemplateResponse(
        request,
        "welcome.html",
        {"cards": welcome.cards()},
        headers={"Cache-Control": "no-store"},  # cleared cards stay gone on Back
    )


@app.post("/welcome/{card}")
def clear_card(request: Request, card: str):
    """Removes one card and updates the number in the menu."""
    welcome.clear(card)
    if not (cleared := welcome.progress()):
        return Response(headers={"HX-Redirect": "/"})
    return templates.TemplateResponse(
        request, "_welcome_count.html", {"cleared": cleared, "swap": True}
    )


@app.get("/downloads")
def downloads(request: Request):
    return templates.TemplateResponse(request, "_list.html", list_context())


@app.post("/downloads")
def add_download(
    request: Request,
    kind: Annotated[Literal["audio", "video"], Form()],
    audio_format: Annotated[Literal["m4a", "mp3"], Form()] = "m4a",
    quality: Annotated[Literal["best", "1080", "720"], Form()] = "1080",
    link: Annotated[str, Form()] = "",
):
    message, headers = "", {}
    try:
        choice = audio_format if kind == "audio" else quality
        found = links.read(link)
        if found.kind == "playlist":
            preview = albums.read(found.id, kind, choice)
            return Response(headers={"HX-Redirect": f"/preview/{preview.token}"})
    except LinkError as error:
        message = str(error)
        log.warning("Link refused: %s", message)
    else:
        number = store.add(found.id, kind, choice)
        log.info("Download %s added: %s %s, video %s", number, kind, choice, found.id)
        downloader.wake()
        headers["HX-Trigger"] = "added"
    return templates.TemplateResponse(
        request, "_added.html", list_context() | {"message": message}, headers=headers
    )


@app.post("/downloads/{download_id}/stop")
def stop_download(request: Request, download_id: int):
    downloader.stop(download_id)
    return downloads(request)


@app.post("/downloads/{download_id}/retry")
def retry_download(request: Request, download_id: int):
    store.retry(download_id)
    downloader.wake()
    return downloads(request)


@app.delete("/downloads/{download_id}")
def remove_download(request: Request, download_id: int):
    row = store.get(download_id)
    if row and row["status"] != "done":
        store.remove(download_id)
    return downloads(request)


@app.get("/following")
def following_page(request: Request):
    return templates.TemplateResponse(
        request,
        "following.html",
        {
            "bands": following.bands(),
            "notifications": following.notifications(),
            "silent": following.silent(),
        },
    )


@app.get("/following/covers/{album_id}")
def following_cover(album_id: str):
    """A cover saved for the Following page. The browser keeps it for a week."""
    found = covers.picture(album_id)
    if not found:
        raise HTTPException(404, "That cover isn't saved.")
    picture, kind = found
    return Response(picture, media_type=kind, headers={"Cache-Control": "max-age=604800"})


@app.delete("/following/{band_id}/{album_id}")
def dismiss_album(request: Request, band_id: str, album_id: str):
    following.dismiss(band_id, album_id)
    return templates.TemplateResponse(
        request,
        "_notifications.html",
        {"notifications": following.notifications(), "swap": True},
    )


@app.post("/following/{band_id}/{album_id}/find")
def find_new_album(band_id: str, album_id: str):
    """Looks for a new album on YouTube, as Find does."""
    for one in following.notifications():
        if (one.band, one.album.id) == (band_id, album_id):
            finder.start(one.band_name, one.album.title, album_id, band_id, notification=True)
            break
    return Response(headers={"HX-Redirect": "/find"})


@app.post("/following/search")
def look_for_band(request: Request, name: Annotated[str, Form(max_length=200)] = ""):
    """Lists the artists MusicBrainz knows by that name, to follow one."""
    found, problem = [], ""
    if name.strip():
        try:
            found = following.look_up(name)
        except musicbrainz.Unreachable:
            problem = "MusicBrainz is too busy to answer. Try again in a minute."
        if not found and not problem:
            problem = "MusicBrainz doesn't know that name. Check the spelling."
    return templates.TemplateResponse(
        request,
        "_band_search.html",
        {"found": found, "problem": problem, "followed": following.followed()},
    )


@app.post("/following")
def follow_band(
    band_id: Annotated[str, Form(max_length=36)],
    name: Annotated[str, Form(max_length=500)],
    about: Annotated[str, Form(max_length=500)] = "",
    stay: Annotated[str, Form()] = "",
):
    """Follows a band. From Find, the page stays as it is, saying "Following"."""
    try:
        following.follow(musicbrainz.Artist(band_id, name, about))
    except musicbrainz.Unreachable:
        problem = "MusicBrainz is too busy to answer. Try again in a minute."
        return Response(f'<span class="problem">{problem}</span>' if stay else problem)
    if stay:
        return HTMLResponse('<span class="detail following">Following</span>')
    return Response(headers={"HX-Redirect": "/following"})


@app.delete("/following/{band_id}")
def unfollow_band(request: Request, band_id: str):
    following.unfollow(band_id)
    return HTMLResponse(
        templates.get_template("_bands.html").render(bands=following.bands(), long_date=long_date)
        + templates.get_template("_notifications.html").render(
            notifications=following.notifications(), swap=True
        )
    )


@app.get("/find")
def find_page(request: Request):
    return templates.TemplateResponse(
        request,
        "find.html",
        {
            "search": finder.current(),
            "held": finder.held(),
            "choice": finder.choice(),
            "added": finder.just_added(),
        },
    )


@app.get("/find/results")
def find_results(request: Request):
    # While Download all runs, the page says what it showed, so that buttons
    # which haven't changed aren't swapped under the mouse.
    shown = request.query_params.get("running")
    return templates.TemplateResponse(
        request,
        "_found.html",
        {"search": finder.current(), "held": finder.held(), "was_running": shown, "swap": True},
    )


@app.post("/find")
def find_album_on_youtube(
    request: Request,
    artist: Annotated[str, Form(max_length=200)] = "",
    album: Annotated[str, Form(max_length=200)] = "",
    artist_id: Annotated[str, Form(max_length=36)] = "",
    album_id: Annotated[str, Form(max_length=36)] = "",
    audio_format: Annotated[Literal["m4a", "mp3"], Form()] = "m4a",
):
    """Searches for an album, or with only an artist, lists their albums."""
    finder.remember_choice(audio_format)
    if artist.strip() and album.strip():
        if album_id and (known := download_all.kept(album_id)):
            finder.show(known)  # Download all read it already
        else:
            finder.start(artist, album, album_id, artist_id)
    elif artist.strip():
        finder.start_artist(artist, artist_id)
    if artist_id:  # picked from a list, so the boxes above it change too
        return Response(headers={"HX-Redirect": "/find"})
    return find_results(request)


@app.post("/find/all")
def download_all_albums(
    request: Request,
    artist_id: Annotated[str, Form(max_length=36)],
    audio_format: Annotated[Literal["m4a", "mp3"], Form()] = "m4a",
):
    """Goes through the artist's albums on the page, and queues the sure ones."""
    finder.remember_choice(audio_format)
    search = finder.current()
    if isinstance(search, finder.Artist) and search.known and search.known.id == artist_id:
        download_all.start(search.known, search.albums, audio_format)
    return find_results(request)


@app.post("/find/all/stop")
def stop_download_all(request: Request, artist_id: Annotated[str, Form(max_length=36)]):
    download_all.stop(artist_id)
    return find_results(request)


@app.post("/find/all/{album_id}/again")
def check_album_again(request: Request, album_id: str):
    download_all.try_again(album_id)
    return find_results(request)


@app.delete("/find/all/{album_id}")
def dismiss_album_review(request: Request, album_id: str):
    download_all.dismiss(album_id)
    return find_results(request)


@app.post("/find/clear")
def clear_find():
    """Empties the Find page: its boxes and its results. The format stays."""
    finder.clear()
    return Response(headers={"HX-Redirect": "/find"})


@app.post("/find/preview")
def preview_found(
    source: Annotated[str, Form()],
    audio_format: Annotated[Literal["m4a", "mp3"], Form()] = "m4a",
):
    finder.remember_choice(audio_format)
    try:
        link = links.read(f"https://www.youtube.com/playlist?list={quote(source)}")
        preview = finder.open_result(link.id, audio_format)
    except LinkError as error:
        return Response(html.escape(str(error)), media_type="text/html")
    return Response(headers={"HX-Redirect": f"/preview/{preview.token}"})


@app.get("/preview/{token}")
def preview_page(request: Request, token: str):
    preview = albums.preview(token)
    if preview is None:
        return RedirectResponse("/", 303)  # already used, or Hayloft restarted
    return templates.TemplateResponse(request, "preview.html", {"preview": preview})


@app.get("/preview/{token}/cover")
def preview_cover(token: str):
    preview = albums.preview(token)
    cover = albums.cover_of(preview) if preview else None
    if not cover:
        raise HTTPException(404, "There is no cover.")
    return Response(cover, media_type="image/jpeg")


@app.post("/preview/{token}/check")
def check_album(
    request: Request,
    token: str,
    title: Annotated[str, Form()] = "",
    artist: Annotated[str, Form()] = "",
    year: Annotated[str, Form()] = "",
):
    """Compares the album with MusicBrainz, once its preview is showing."""
    preview = albums.preview(token)
    if preview is None or preview.kind != "audio":
        return Response()
    answered = True
    if not preview.matches:
        try:
            albums.check(preview, title, artist, year)
        except musicbrainz.Unreachable:
            answered = False
    if preview.matches:
        # The names, tracks and cover changed too, so replace the whole page.
        page = preview_page(request, token)
        page.headers["HX-Retarget"] = page.headers["HX-Reselect"] = "main"
        page.headers["HX-Reswap"] = "outerHTML"
        return page
    return templates.TemplateResponse(
        request, "_check.html", {"preview": preview, "answered": answered}
    )


@app.post("/preview/{token}/skip")
def skip_check(request: Request, token: str):
    preview = albums.preview(token)
    if preview is None:
        return Response()
    albums.skip_check(preview)
    return templates.TemplateResponse(
        request, "_check.html", {"preview": preview, "answered": False, "skipped": True}
    )


@app.post("/preview/{token}/details")
def choose_details(
    request: Request,
    token: str,
    details: Annotated[int, Form()],
    title: Annotated[str, Form()] = "",
    artist: Annotated[str, Form()] = "",
    year: Annotated[str, Form()] = "",
):
    """Switches between YouTube's details (-1) and MusicBrainz's."""
    preview = albums.preview(token)
    if preview is None:
        return Response(headers={"HX-Redirect": "/"})
    if details < len(preview.matches):
        if preview.chosen is None:
            preview.title, preview.artist, preview.year = title, artist, year
        albums.use(preview, details if details >= 0 else None)
    return preview_page(request, token)


@app.post("/preview/{token}")
def add_album(
    token: str,
    title: Annotated[str, Form()] = "",
    artist: Annotated[str, Form()] = "",
    year: Annotated[str, Form()] = "",
):
    preview = albums.preview(token)
    if preview:
        try:
            albums.add(preview, title, artist, year)
        except LinkError as error:
            return Response(html.escape(str(error)), media_type="text/html")
        downloader.wake()
        following.queued(preview.search)
        following.downloaded(preview)
        if preview.group:
            download_all.queued_by_hand(preview.group)
        if preview.back == "/find":  # there may be more to pick there
            finder.added(preview, title.strip() or preview.title)
            return Response(headers={"HX-Redirect": "/find"})
    return Response(headers={"HX-Redirect": "/download"})


@app.post("/albums/{album_id}/stop")
def stop_album(request: Request, album_id: int):
    downloader.stop_album(album_id)
    return downloads(request)


@app.post("/albums/{album_id}/retry")
def retry_album(request: Request, album_id: int):
    store.retry_album(album_id)
    downloader.wake()
    if request.headers.get("hx-target") == "list":
        return downloads(request)
    return Response(headers={"HX-Redirect": "/download"})


@app.delete("/albums/{album_id}/notice")
def dismiss_album(request: Request, album_id: int):
    """Takes an incomplete album off the Download page.

    What did download stays in the Loft, still marked incomplete.
    """
    album = albums.get(album_id)
    if album and not album.pending:
        if album.done:
            store.dismiss_album(album_id)
        else:
            albums.delete(album)
    return downloads(request)


def find_album(album_id: int) -> albums.Album:
    album = albums.get(album_id)
    if album is None:
        raise HTTPException(404, "There is no such album.")
    return album


@app.get("/library/albums/{album_id}")
def album_page(request: Request, album_id: int, back: str = ""):
    album = find_album(album_id)
    if album.pending and not album.done:
        return RedirectResponse("/download", 303)  # still in the queue, so nothing to show here
    back = "/find" if back == "find" else "/library"
    return templates.TemplateResponse(
        request, "album.html", {"album": album, "back": back}
    )


@app.get("/library/albums/{album_id}/cover")
def album_cover(album_id: int):
    cover = find_album(album_id).cover
    if cover is None:
        raise HTTPException(404, "This album has no cover.")
    return FileResponse(cover)


@app.get("/library/albums/{album_id}/zip")
def album_zip(album_id: int):
    album = find_album(album_id)
    name = albums.zip_name(album)
    return send_zip(name, albums.files(album, name.removesuffix(".zip")))


@app.get("/library/zip")
def picked_zip(item: Annotated[list[str], Query()] = []):
    """Everything that was checked in the Loft, as one zip."""
    return send_picked(item)


@app.post("/library/zip")
async def posted_zip(request: Request):
    """The same, sent as a form: a whole Loft is too long for a web address,
    and can have more than the 1000 fields a form may usually hold."""
    async with request.form(max_fields=100_000) as form:
        item = [str(value) for value in form.getlist("item")]
    return await run_in_threadpool(send_picked, item)


def send_picked(item: list[str]) -> StreamingResponse:
    name, files = library.bundle(item)
    if not files:
        raise HTTPException(404, "None of those are in the Loft anymore.")
    log.info("Sending %s with %s files from %s downloads", name, len(files), len(item))
    return send_zip(name, files)


def send_zip(name: str, files: list[tuple[Path, str]]) -> StreamingResponse:
    return StreamingResponse(
        albums.zipped(files),
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=utf-8''{quote(name)}"},
    )


@app.delete("/library/albums/{album_id}")
def delete_album(album_id: int):
    downloader.stop_album(album_id)
    if album := albums.get(album_id):
        trash.add_album(album)
    return Response(headers={"HX-Redirect": "/library"})


@app.get("/library")
def library_page(request: Request, q: str = ""):
    return templates.TemplateResponse(
        request, "library.html", {"items": library.search(q), "q": q}
    )


@app.get("/library/list")
def library_list(
    request: Request, q: str = "", review: str = "", only: Annotated[list[str], Query()] = []
):
    """The Loft's list: what the search finds, or with review, only the incomplete
    albums among those checked (only), until "Back"."""
    items = library.incomplete(only) if review else library.search(q)
    return templates.TemplateResponse(
        request, "_library_list.html", {"items": items, "q": q, "review": bool(review), "only": only}
    )


@app.delete("/library")
def delete_picked(
    request: Request,
    item: Annotated[list[str], Query()] = [],
    q: str = "",
    review: str = "",
    only: Annotated[list[str], Query()] = [],
):
    """Moves everything that was checked in the Loft to the Trash."""
    whole, singles = library.chosen(item)
    for album in whole:
        downloader.stop_album(album.id)
        trash.add_album(albums.get(album.id) or album)
    for row in singles:
        trash.add_download(row["id"])
    return library_list(request, q, review, only)


@app.delete("/library/{download_id}")
def delete_from_library(request: Request, download_id: int, q: str = ""):
    trash.add_download(download_id)
    return library_list(request, q)


@app.get("/library/{download_id}/file")
def library_file(download_id: int):
    row = store.get(download_id)
    if row is None or row["status"] != "done":
        raise HTTPException(404, "There is no such file.")
    path = DOWNLOADS / row["path"]
    if not path.is_file():
        raise HTTPException(404, "This file is no longer in the downloads folder.")
    # Python doesn't know M4A everywhere, and browsers want to before playing it.
    kind = "audio/mp4" if path.suffix == ".m4a" else None
    return FileResponse(path, filename=path.name, media_type=kind)


def settings_context(message: str = "", problem: str = "") -> dict:
    return {"cookies": cookies.status(), "message": message, "problem": problem}


@app.get("/settings")
def settings_page(request: Request):
    return templates.TemplateResponse(
        request,
        "settings.html",
        settings_context()
        | {
            "address": str(request.base_url).rstrip("/"),
            "secret_key": cookies.secret_key(),
            "yt_dlp": updates.status(),
            "trash_count": len(store.trash()),
            "follow_on_download": following.automatic(),
            "time_zone": time_zone,
            "version": VERSION,
        },
        headers={"Cache-Control": "no-store"},
    )


@app.get("/settings/cookies")
def cookies_status(request: Request):
    return templates.TemplateResponse(request, "_cookies.html", settings_context())


@app.post("/settings/cookies")
def upload_cookies(request: Request, file: UploadFile):
    try:
        text = file.file.read(COOKIES_LIMIT).decode()
        cookies.save_from_file(text)
        context = settings_context(message="Cookies updated")
    except UnicodeDecodeError:
        context = settings_context(problem="That isn't a cookies.txt file.")
    except cookies.CookieError as error:
        log.warning("Cookies refused: %s", error)
        context = settings_context(problem=str(error))
    return templates.TemplateResponse(request, "_cookies.html", context)


@app.delete("/settings/cookies")
def forget_cookies(request: Request):
    cookies.forget()
    return cookies_status(request)


@app.get("/settings/hayloft-extension.zip")
def extension_zip():
    """The Chrome extension, packed for downloading."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(EXTENSION.iterdir()):
            bundle.write(path, f"hayloft-extension/{path.name}")
    return Response(
        packed.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="hayloft-extension.zip"'},
    )


@app.get("/settings/yt-dlp")
def yt_dlp_status(request: Request):
    return templates.TemplateResponse(request, "_yt_dlp.html", {"yt_dlp": updates.status()})


@app.post("/settings/yt-dlp")
def update_yt_dlp(request: Request):
    updates.update_now()
    return yt_dlp_status(request)


def trash_context() -> dict:
    entries = trash.entries()
    size = sum(entry.size for entry in entries)
    return {
        "entries": entries,
        "size": size,
        "limit": trash.limit(size),
        "share": trash.SHARE,
    }


@app.get("/settings/trash")
def trash_page(request: Request):
    return templates.TemplateResponse(request, "trash.html", trash_context())


@app.post("/settings/trash/{entry_id}/put-back")
def put_back(request: Request, entry_id: int):
    trash.put_back(entry_id)
    return templates.TemplateResponse(request, "_trash.html", trash_context())


@app.delete("/settings/trash/{entry_id}")
def erase_from_trash(request: Request, entry_id: int):
    trash.erase(entry_id)
    return templates.TemplateResponse(request, "_trash.html", trash_context())


@app.delete("/settings/trash")
def empty_trash(request: Request):
    trash.empty()
    return templates.TemplateResponse(request, "_trash.html", trash_context())


@app.post("/settings/following")
def follow_on_download(request: Request, on: Annotated[str, Form()] = ""):
    following.set_automatic(bool(on))
    return Response()


@app.post("/settings/time-zone")
def choose_time_zone(request: Request, zone: Annotated[str, Form(max_length=64)]):
    time_zone.choose(zone)
    return templates.TemplateResponse(request, "_time_zone.html", {"time_zone": time_zone})


@app.post("/settings/welcome")
def show_welcome_again():
    welcome.begin()
    return Response(headers={"HX-Redirect": "/welcome"})


@app.post("/api/cookies")
async def receive_cookies(request: Request):
    """Where the extension sends cookies. Opens only with the secret key."""
    offered = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not cookies.is_secret_key(offered):
        return JSONResponse({"message": "The secret key isn't right."}, 401)

    body = b""
    async for piece in request.stream():
        body += piece
        if len(body) > COOKIES_LIMIT:
            return JSONResponse({"message": "That's too much to be cookies."}, 413)
    try:
        sent = json.loads(body)
        if not isinstance(sent, list):
            raise ValueError
        cookies.save_from_extension(sent)
    except cookies.CookieError as error:
        log.warning("Cookies refused: %s", error)
        return JSONResponse({"message": str(error)}, 422)
    except ValueError:
        return JSONResponse({"message": "Those cookies couldn't be read."}, 422)
    return {"message": "Cookies updated"}
