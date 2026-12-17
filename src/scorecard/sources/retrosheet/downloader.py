"""Download, extract, and cache Retrosheet event archives, postseason files, game logs, and parks."""

from __future__ import annotations

import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from scorecard.config import (
    RETROSHEET_ALLPOST_URL,
    RETROSHEET_GAMELOG_URL,
    RETROSHEET_PARKCODE_URL,
    RETROSHEET_POSTSEASON_URL,
    RETROSHEET_REGULAR_URL,
    Settings,
)


@dataclass
class FetchResult:
    season: int
    regular_dir: Path | None = None
    postseason_dir: Path | None = None
    gamelog_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


class RetrosheetDownloader:
    """Idempotent HTTP downloader and zip extractor for Retrosheet archives."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._client = client

    def _get_client(self) -> httpx.Client:
        if self._client is not None:
            return self._client
        return httpx.Client(
            timeout=self.settings.http_timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": self.settings.user_agent},
        )

    def _download_file(self, url: str, dest: Path, *, force: bool = False, retries: int = 3) -> bool:
        """Download a URL to dest atomically. Returns True if file exists/downloaded, False on 404."""
        if dest.exists() and not force and dest.stat().st_size > 0:
            return True

        dest.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest.with_suffix(dest.suffix + ".part")

        own_client = self._client is None
        client = self._get_client()
        try:
            last_exc: Exception | None = None
            for attempt in range(retries):
                try:
                    with client.stream("GET", url) as resp:
                        if resp.status_code == 404:
                            return False
                        resp.raise_for_status()
                        with part_path.open("wb") as fh:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                fh.write(chunk)
                    part_path.replace(dest)
                    return True
                except (httpx.HTTPError, OSError) as exc:
                    last_exc = exc
                    if part_path.exists():
                        part_path.unlink(missing_ok=True)
                    if attempt + 1 < retries:
                        time.sleep(1.0 * (attempt + 1))
            if last_exc is not None:
                raise last_exc
            return False
        finally:
            if own_client:
                client.close()

    def _extract_zip(self, zip_path: Path, dest_dir: Path, *, force: bool = False) -> Path:
        marker = dest_dir / ".extracted"
        if marker.exists() and not force:
            return dest_dir

        dest_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                # Prevent zip-slip directory traversal
                target = (dest_dir / Path(member.filename).name) if "/" not in member.filename else (dest_dir / member.filename)
                resolved = target.resolve()
                if not str(resolved).startswith(str(dest_dir.resolve())):
                    continue
                if member.is_dir():
                    resolved.mkdir(parents=True, exist_ok=True)
                else:
                    resolved.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member, "r") as src, resolved.open("wb") as dst:
                        dst.write(src.read())
        marker.write_text(zip_path.name, encoding="utf-8")
        return dest_dir

    def fetch_parkcodes(self, *, force: bool = False) -> Path | None:
        ok = self._download_file(RETROSHEET_PARKCODE_URL, self.settings.parkcode_path, force=force)
        return self.settings.parkcode_path if ok else None

    def fetch_all_postseason(self, *, force: bool = False) -> Path | None:
        zip_path = self.settings.zips_dir / "allpost.zip"
        ok = self._download_file(RETROSHEET_ALLPOST_URL, zip_path, force=force)
        if not ok:
            return None
        dest_dir = self.settings.extracted_dir / "post" / "all"
        return self._extract_zip(zip_path, dest_dir, force=force)

    def fetch_season(
        self,
        season: int,
        *,
        include_postseason: bool = True,
        include_gamelogs: bool = False,
        force: bool = False,
    ) -> FetchResult:
        result = FetchResult(season=season)

        # Ensure parkcode.txt is available
        try:
            self.fetch_parkcodes(force=False)
        except Exception as exc:
            result.warnings.append(f"Could not download parkcode.txt: {exc}")

        # 1. Regular season events
        reg_zip = self.settings.zips_dir / f"{season}eve.zip"
        reg_url = RETROSHEET_REGULAR_URL.format(year=season)
        if self._download_file(reg_url, reg_zip, force=force):
            reg_dir = self.settings.extracted_dir / str(season)
            result.regular_dir = self._extract_zip(reg_zip, reg_dir, force=force)
        else:
            result.warnings.append(f"Regular season archive not found at {reg_url}")

        # 2. Postseason events
        if include_postseason:
            post_zip = self.settings.zips_dir / f"{season}post.zip"
            post_url = RETROSHEET_POSTSEASON_URL.format(year=season)
            if self._download_file(post_url, post_zip, force=force):
                post_dir = self.settings.extracted_dir / "post" / str(season)
                result.postseason_dir = self._extract_zip(post_zip, post_dir, force=force)
            else:
                # Try allpost.zip fallback (contains historical postseason .EVE files)
                allpost_dir = self.settings.extracted_dir / "post" / "all"
                if (allpost_dir / ".extracted").exists() or self.fetch_all_postseason(force=False):
                    result.postseason_dir = allpost_dir
                else:
                    result.warnings.append(f"Postseason archive not found for {season}")

        # 3. Game logs (for verification oracle)
        if include_gamelogs:
            gl_zip = self.settings.zips_dir / f"gl{season}.zip"
            gl_url = RETROSHEET_GAMELOG_URL.format(year=season)
            if self._download_file(gl_url, gl_zip, force=force):
                gl_dir = self.settings.gamelogs_dir / str(season)
                self._extract_zip(gl_zip, gl_dir, force=force)
                candidates = list(gl_dir.glob(f"GL{season}.TXT")) + list(gl_dir.glob(f"gl{season}.txt"))
                if candidates:
                    result.gamelog_path = candidates[0]
            else:
                result.warnings.append(f"Game log archive not found at {gl_url}")

        return result

    def discover_event_files(self, season: int | None = None) -> list[Path]:
        """Find all extracted .EVA, .EVN, and .EVE files on disk."""
        root = self.settings.extracted_dir
        if not root.exists():
            return []

        files: list[Path] = []
        if season is not None:
            reg_dir = root / str(season)
            if reg_dir.exists():
                files.extend(
                    p for p in sorted(reg_dir.rglob("*")) if p.suffix.upper() in {".EVA", ".EVN", ".EVE"}
                )
            post_dir = root / "post" / str(season)
            if post_dir.exists():
                files.extend(
                    p for p in sorted(post_dir.rglob("*")) if p.suffix.upper() in {".EVA", ".EVN", ".EVE"}
                )
            else:
                allpost_dir = root / "post" / "all"
                if allpost_dir.exists():
                    files.extend(
                        p
                        for p in sorted(allpost_dir.rglob("*"))
                        if p.suffix.upper() == ".EVE" and p.name.startswith(str(season))
                    )
        else:
            files.extend(
                p for p in sorted(root.rglob("*")) if p.suffix.upper() in {".EVA", ".EVN", ".EVE"}
            )
        return files

    def discover_roster_dirs(self, season: int) -> list[Path]:
        dirs: list[Path] = []
        for candidate in [
            self.settings.extracted_dir / str(season),
            self.settings.extracted_dir / "post" / str(season),
            self.settings.extracted_dir / "post" / "all",
        ]:
            if candidate.exists():
                dirs.append(candidate)
        return dirs

    def find_gamelog_path(self, season: int) -> Path | None:
        gl_dir = self.settings.gamelogs_dir / str(season)
        if not gl_dir.exists():
            return None
        for pattern in (f"GL{season}.TXT", f"gl{season}.txt", "*.TXT", "*.txt"):
            matches = list(gl_dir.glob(pattern))
            if matches:
                return matches[0]
        return None
