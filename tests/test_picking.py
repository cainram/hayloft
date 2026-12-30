"""Checks downloading several things as one zip. Run in Docker."""

import io
import zipfile
from urllib.parse import unquote

from app import store, trash

from .test_albums import Pretend


class Picking(Pretend):
    def single(self, name):
        download = store.add("x", "video", "1080")
        store.take_next()
        (self.folder / "Video").mkdir(exist_ok=True)
        (self.folder / "Video" / name).write_text(name)
        store.set_done(download, f"Video/{name}", len(name))
        return f"single-{download}"

    def album(self, **names):
        number = self.add(**names)
        self.work()
        return f"album-{number}"

    def get(self, *picked, post=False):
        if post:
            answer = self.web.post("/library/zip", data={"item": list(picked)})
        else:
            answer = self.web.get("/library/zip", params={"item": picked})
        if answer.status_code != 200:
            return answer.status_code, []
        name = unquote(answer.headers["content-disposition"].partition("''")[2])
        bundle = zipfile.ZipFile(io.BytesIO(answer.content))
        self.assertIsNone(bundle.testzip())
        return name, bundle.namelist()

    def test_albums_by_one_artist(self):
        first, second = self.album(title="One"), self.album(title="Two")
        self.album(title="Not picked")
        name, files = self.get(first, second)
        self.assertEqual(name, "The Band.zip")
        self.assertEqual(len(files), 8)
        self.assertIn("The Band/One/01 - First.m4a", files)
        self.assertIn("The Band/Two/cover.jpg", files)
        self.assertFalse(any("Not picked" in file for file in files))

    def test_a_mixture(self):
        name, files = self.get(
            self.album(title="One"), self.album(title="One", artist="AC/DC"), self.single("Clip.mp4")
        )
        self.assertEqual(name, "AC⧸DC, The Band.zip")
        self.assertIn("AC⧸DC/One/01 - First.m4a", files)
        self.assertIn("Clip.mp4", files)

    def test_named_after_the_bands(self):
        two = [self.album(title="One"), self.album(title="Two", artist="ABBA")]
        self.assertEqual(self.get(*two)[0], "ABBA, The Band.zip")
        more = [*two, self.album(title="Three", artist="Wire"), self.album(title="Four", artist="Low")]
        self.assertEqual(self.get(*more)[0], "Low, ABBA, more.zip")
        tie = [self.album(title="Five", artist="Yes"), self.album(title="Six", artist="Can")]
        self.assertEqual(self.get(*more, *tie)[0], "Can, Low, more.zip")
        spelled = [*two, self.album(title="Seven", artist="the band")]
        self.assertEqual(self.get(*spelled)[0].casefold(), "abba, the band.zip")
        self.assertEqual(self.get(self.single("Clip.mp4"))[0], "Hayloft.zip")

    def test_sent_as_a_form(self):
        many = [self.album(title="One"), self.album(title="Two", artist="Wire")]
        many += [f"album-{number}" for number in range(1000, 3000)]
        name, files = self.get(*many, post=True)
        self.assertEqual(name, "The Band, Wire.zip")
        self.assertEqual(len(files), 8)
        self.assertEqual(self.get(post=True)[0], 404)
        self.assertEqual(self.web.post("/library").status_code, 403)

    def test_select_all_box(self):
        self.album(title="One")
        self.assertIn('class="pick-all"', self.web.get("/library").text)
        self.assertNotIn('class="pick-all"', self.web.get("/library/list", params={"q": "zzz"}).text)

    def test_the_same_name_twice(self):
        name, files = self.get(self.album(title="Same"), self.album(title="SAME"))
        self.assertEqual(len({file.casefold() for file in files}), 8)
        self.assertEqual(sum(" (2)/" in file for file in files), 4)

    def test_incomplete_albums_are_named_as_usual(self):
        whole = self.album(title="Whole")
        self.broken = {"Second"}
        part = self.album(title="Part")
        self.assertEqual(self.get(whole, part)[0], "The Band.zip")  # the Loft says so instead
        self.assertEqual(self.get(whole, part, post=True)[0], "The Band.zip")
        self.assertEqual(self.get(part)[0], "The Band.zip")
        album_page = self.web.get(f"/library/albums/{part.removeprefix('album-')}/zip")
        self.assertIn("incomplete.zip", album_page.headers["content-disposition"])

    def test_the_boxes_say_which_are_incomplete(self):
        whole = self.album(title="Whole")
        self.broken = {"Second"}
        part = self.album(title="Part")
        page = self.web.get("/library").text
        self.assertIn(f'value="{part}" aria-label="Select Part" autocomplete="off" data-incomplete="Part, 2 of 3 tracks"', page)
        self.assertNotIn(f'value="{whole}" aria-label="Select Whole" autocomplete="off" data-incomplete', page)
        self.assertIn('class="button review" type="button" hidden', page)
        bar = page[page.index('id="picked"'):]
        order = ['role="status"', 'class="problem incomplete"', 'class="button review"', 'class="button clear"',
                 'class="button danger"', ">Download<"]
        self.assertEqual([bar.index(part) for part in order], sorted(bar.index(part) for part in order))

    def test_review(self):
        whole, clip = self.album(title="Whole"), self.single("Clip.mp4")
        self.broken = {"Second"}
        part, other, unpicked = (self.album(title=name) for name in ("Part", "Other", "Not picked"))
        picked = [whole, clip, part, other]
        page = self.web.get("/library/list", params={"review": "yes", "only": picked, "q": "zzz"}).text
        for value in (part, other):
            self.assertIn(f'type="checkbox" value="{value}"', page)
        for value in (whole, clip, unpicked):
            self.assertNotIn(f'type="checkbox" value="{value}"', page)
        self.assertIn("2 incomplete albums", page)
        self.assertIn("← Back", page)
        self.assertNotIn("pick-all", page)
        for value in picked:
            self.assertIn(f'name="only" value="{value}"', page)

        # Trash keeps the review, from a row or from the bar.
        params = {"item": [part], "q": "", "review": "yes", "only": picked}
        page = self.web.delete("/library", params=params, headers={"HX-Request": "true"}).text
        self.assertIn("1 incomplete album<", page)
        self.assertIn(f'type="checkbox" value="{other}"', page)
        self.assertNotIn(f'type="checkbox" value="{part}"', page)
        params["item"] = [other]
        page = self.web.delete("/library", params=params, headers={"HX-Request": "true"}).text
        self.assertIn("None of the albums you checked are incomplete now.", page)
        self.assertNotIn("Nothing here yet", page)

        # Back, or a search, is the usual list again.
        page = self.web.get("/library/list", params={"q": ""}).text
        self.assertNotIn('id="reviewing"', page)
        self.assertIn(f'type="checkbox" value="{whole}"', page)

    def test_what_is_gone_is_left_out(self):
        self.assertEqual(self.get("album-99", "single-99", "nonsense")[0], 404)
        self.assertEqual(self.get()[0], 404)
        clip = self.single("Clip.mp4")
        self.assertEqual(self.get("album-99", clip), ("Hayloft.zip", ["Clip.mp4"]))
        (self.folder / "Video/Clip.mp4").unlink()
        self.assertEqual(self.get(clip)[0], 404)

    def test_deleting_what_is_checked(self):
        first, second, kept = (self.album(title=name) for name in ("One", "Two", "Kept"))
        clip, other = self.single("Clip.mp4"), self.single("Other.mp4")
        picked = {"item": [first, second, clip, "album-99", "single-99", "nonsense"], "q": ""}
        self.assertEqual(self.web.delete("/library", params=picked).status_code, 403)
        page = self.web.delete("/library", params=picked, headers={"HX-Request": "true"}).text
        for value in (first, second, clip):
            self.assertNotIn(f'value="{value}"', page)
        for value in (kept, other):
            self.assertIn(f'value="{value}"', page)
        self.assertEqual(len(trash.entries()), 3)
        self.assertFalse((self.folder / "Video/Clip.mp4").exists())
        self.assertTrue((self.folder / "Video/Other.mp4").exists())

        for entry in trash.entries():
            trash.put_back(entry.id)
        self.assertEqual(self.get(first, second, clip)[1].count("Clip.mp4"), 1)

    def test_deleting_nothing(self):
        clip = self.single("Clip.mp4")
        page = self.web.delete("/library", headers={"HX-Request": "true"}).text
        self.assertIn(clip, page)
        self.assertEqual(trash.entries(), [])

    def test_every_item_has_its_own_trash_button(self):
        album, clip = self.album(title="One"), self.single("Clip.mp4")
        page = self.web.get("/library").text
        self.assertIn(f'hx-delete="/library?item={album}"', page)
        self.assertIn(f'hx-delete="/library/{clip.removeprefix("single-")}"', page)
        page = self.web.delete(f"/library?item={album}&q=", headers={"HX-Request": "true"}).text
        self.assertNotIn(album, page)
        self.assertIn(clip, page)
