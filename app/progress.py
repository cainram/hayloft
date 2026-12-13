"""Turns yt-dlp's reports into one percentage.

A video arrives as two files, the picture and then the sound, so their sizes
are added together. Otherwise the bar would fill up twice.
"""


def _size(part: dict) -> float:
    return part.get("filesize") or part.get("filesize_approx") or 0


class Progress:
    def __init__(self):
        self.percent: int | None = None  # None until there is something to show
        self.finishing = False
        self._expected: dict[str, float] = {}
        self._received: dict[str, float] = {}

    def expect(self, parts: list[dict]) -> None:
        self._expected = {part.get("format_id", ""): _size(part) for part in parts}

    def update(self, report: dict) -> None:
        """Takes one report from yt-dlp while it downloads."""
        part = report.get("info_dict", {}).get("format_id", "")
        received = report.get("downloaded_bytes") or 0
        total = report.get("total_bytes") or report.get("total_bytes_estimate")
        if report.get("status") == "finished":
            total = received = total or received
        self._received[part] = received
        if total:
            self._expected[part] = total

        if not self._expected or not all(self._expected.values()):
            return
        share = sum(self._received.values()) / sum(self._expected.values())
        # Sizes can be estimates, so never go backwards or claim to be done.
        self.percent = max(self.percent or 0, min(99, int(share * 100)))
