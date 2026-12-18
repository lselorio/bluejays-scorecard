"""Historical MLB uniform/jersey number store and fetchers (MLB Stats API + Chadwick + Wikipedia)."""

from __future__ import annotations

import csv
import gzip
import io
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from scorecard.config import Settings
from scorecard.models.game import PlayerRef, TeamInfo
from scorecard.sources.retrosheet.downloader import RetrosheetDownloader
from scorecard.sources.retrosheet.raw_parser import load_rosters, load_teams

BUNDLED_UNIFORMS_PATH = Path(__file__).resolve().parent.parent / "data" / "uniform_numbers.csv.gz"

CHADWICK_REGISTER_URL = "https://raw.githubusercontent.com/chadwickbureau/register/master/data/people-{hex_char}.csv"
MLB_TEAMS_URL = "https://statsapi.mlb.com/api/v1/teams"
MLB_ROSTER_URL = "https://statsapi.mlb.com/api/v1/teams/{team_id}/roster"
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"

# Map MLB Stats API teamId -> function/rules yielding Retrosheet team_id for a given season
_MLB_ID_TO_RETRO: dict[int, tuple[str, ...]] = {
    108: ("CAL", "ANA"),  # Angels: CAL <=1996, ANA 1997+
    109: ("ARI",),
    110: ("BAL",),
    111: ("BOS",),
    112: ("CHN",),
    113: ("CIN",),
    114: ("CLE",),
    115: ("COL",),
    116: ("DET",),
    117: ("HOU",),
    118: ("KCA",),
    119: ("LAN",),
    120: ("MON", "WAS"),  # Expos <=2004, Nationals 2005+
    121: ("NYN",),
    133: ("OAK", "ATH"),  # Oakland <=2024, Athletics 2025+
    134: ("PIT",),
    135: ("SDN",),
    136: ("SEA",),
    137: ("SFN",),
    138: ("SLN",),
    139: ("TBA",),
    140: ("TEX",),
    141: ("TOR",),
    142: ("MIN",),
    143: ("PHI",),
    144: ("ATL",),
    145: ("CHA",),
    146: ("FLO", "MIA"),  # Florida <=2011, Miami 2012+
    147: ("NYA",),
    158: ("MIL",),
}


def mlb_team_id_to_retro(mlb_team_id: int, season: int) -> str | None:
    if mlb_team_id == 108:
        return "CAL" if season <= 1996 else "ANA"
    if mlb_team_id == 120:
        return "MON" if season <= 2004 else "WAS"
    if mlb_team_id == 133:
        return "OAK" if season <= 2024 else "ATH"
    if mlb_team_id == 146:
        return "FLO" if season <= 2011 else "MIA"
    entry = _MLB_ID_TO_RETRO.get(mlb_team_id)
    return entry[0] if entry else None


def normalize_name(name: str) -> str:
    """Normalize accents, punctuation, suffixes, and whitespace for robust roster matching."""
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_only = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    cleaned = ascii_only.lower()
    cleaned = re.sub(r"\([^)]*\)", " ", cleaned)  # Strip disambiguation like "(baseball)"
    cleaned = re.sub(r"[.,'’`\"-]", " ", cleaned)
    cleaned = re.sub(r"\b(jr|sr|ii|iii|iv)\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _clean_jersey_number(raw: str) -> str | None:
    """Extract clean jersey number (e.g. '29', '00', '0', '4' from '{{0}}4' or '24/14')."""
    s = raw.strip()
    s = re.sub(r"\{\{0\}\}", "", s)
    s = re.sub(r"'{2,}", "", s)
    s = s.strip()
    # If player wore multiple numbers in a season (e.g. '24, 14' or '24/14'), take first valid number
    m = re.search(r"\b(\d{1,2})\b", s)
    if not m:
        return None
    return m.group(1)


def _wiki_season_title(season: int, team: TeamInfo) -> str:
    """Build standard English Wikipedia title like '1993_Toronto_Blue_Jays_season'."""
    tid = team.team_id.upper()
    if tid == "ANA":
        if 2005 <= season <= 2015:
            full = "Los Angeles Angels of Anaheim"
        elif season >= 2016:
            full = "Los Angeles Angels"
        else:
            full = "Anaheim Angels"
    elif tid == "CAL":
        full = "California Angels"
    elif tid == "TBA":
        full = "Tampa Bay Devil Rays" if season <= 2007 else "Tampa Bay Rays"
    elif tid == "FLO":
        full = "Florida Marlins"
    elif tid == "MIA":
        full = "Miami Marlins"
    elif tid == "MON":
        full = "Montreal Expos"
    elif tid == "WAS":
        full = "Washington Nationals"
    elif tid == "CLE":
        full = "Cleveland Indians" if season <= 2021 else "Cleveland Guardians"
    elif tid == "ATH":
        full = "Athletics"
    else:
        full = team.full_name.strip() or tid
    return f"{season}_{full.replace(' ', '_')}_season"


def parse_wikipedia_roster_wikitext(wikitext: str) -> list[tuple[str, str]]:
    """Extract (jersey_number, player_name) pairs from a Wikipedia MLB season article's wikitext."""
    # Focus on the Roster section if present (avoid coaches/retirements where possible)
    m_sec = re.search(r"==\s*Roster\s*==(.+?)(?:\n==[^=]|\Z)", wikitext, flags=re.S | re.I)
    text = m_sec.group(1) if m_sec else wikitext

    # Stop before Managers / Coaches subsections inside the roster box
    m_coach = re.search(r"'''(?:Manager|Coach|Managers|Coaches)[^']*'''", text, flags=re.I)
    if m_coach:
        text = text[: m_coach.start()]

    # Strip Wikipedia {{0}} alignment-padding macros before parsing {{MLBplayer|num|name}}
    text = re.sub(r"\{\{0\}\}", "", text)

    results: list[tuple[str, str]] = []
    seen_names: set[str] = set()

    # Pattern 1: {{MLBplayer|21|[[Jim Clancy (baseball)|Jim Clancy]]}} or {{MLBplayer|{{0}}4|[[Lenny Dykstra]]}}
    for m in re.finditer(r"\{\{\s*MLBplayer\s*\|([^|}]+)\|([^}]+)\}\}", text, flags=re.I):
        raw_num, raw_name = m.group(1), m.group(2)
        num = _clean_jersey_number(raw_num)
        if not num:
            continue
        # Extract display text from [[Page|Display]] or [[Name]]
        link_m = re.search(r"\[\[([^|\]]+)(?:\|([^\]]+))?\]\]", raw_name)
        name = (link_m.group(2) or link_m.group(1)) if link_m else raw_name
        name = re.sub(r"<[^>]+>", "", name).strip()
        key = normalize_name(name)
        if key and key not in seen_names:
            seen_names.add(key)
            results.append((num, name))

    # Pattern 2: Fallback bullet rows like "* 44 [[Scott Brow]]" or "* {{0}}4 [[Lenny Dykstra]]"
    if not results:
        for m in re.finditer(
            r"^\*\s*(?:\{\{nowrap\|)?\s*(\{\{0\}\}\d{1,2}|\d{1,2}(?:[/,]\s*\d{1,2})?)\s+\[\[([^|\]]+)(?:\|([^\]]+))?\]\]",
            text,
            flags=re.M,
        ):
            num = _clean_jersey_number(m.group(1))
            if not num:
                continue
            name = (m.group(3) or m.group(2)).strip()
            key = normalize_name(name)
            if key and key not in seen_names:
                seen_names.add(key)
                results.append((num, name))

    return results


def _match_name_to_roster(
    raw_name: str,
    roster: dict[str, PlayerRef],
    *,
    by_full: dict[str, list[str]],
    by_last_initial: dict[tuple[str, str], list[str]],
    by_last: dict[str, list[str]],
) -> str | None:
    norm = normalize_name(raw_name)
    if not norm:
        return None
    # 1. Exact full name match
    hits = by_full.get(norm)
    if hits and len(hits) == 1:
        return hits[0]
    # 2. Last name + first initial match (handles "Ken" vs "Kenneth", "Dave" vs "David", etc.)
    parts = norm.split()
    if len(parts) >= 2:
        first_init = parts[0][0]
        # Try last token, and last two tokens for compound surnames (e.g. "de la cruz", "van slyke")
        for last_candidate in (parts[-1], " ".join(parts[-2:])):
            li_hits = by_last_initial.get((last_candidate, first_init))
            if li_hits and len(li_hits) == 1:
                return li_hits[0]
        # 3. Unique last name in this single ~40-man team-season roster
        l_hits = by_last.get(parts[-1])
        if l_hits and len(l_hits) == 1:
            return l_hits[0]
    return None


def _index_roster_names(
    roster: dict[str, PlayerRef],
) -> tuple[dict[str, list[str]], dict[tuple[str, str], list[str]], dict[str, list[str]]]:
    by_full: dict[str, list[str]] = {}
    by_last_initial: dict[tuple[str, str], list[str]] = {}
    by_last: dict[str, list[str]] = {}
    for pid, pref in roster.items():
        full_norm = normalize_name(f"{pref.first_name} {pref.last_name}")
        if full_norm:
            by_full.setdefault(full_norm, []).append(pid)
        last_norm = normalize_name(pref.last_name)
        first_norm = normalize_name(pref.first_name)
        if last_norm:
            by_last.setdefault(last_norm, []).append(pid)
            if first_norm:
                by_last_initial.setdefault((last_norm, first_norm[0]), []).append(pid)
    return by_full, by_last_initial, by_last


def load_team_roster_for_season(roster_dirs: list[Path], team_id: str, season: int) -> dict[str, PlayerRef]:
    """Load just one team's .ROS file for a given season (e.g. TOR1993.ROS)."""
    target_upper = f"{team_id.upper()}{season}.ROS"
    for d in roster_dirs:
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.name.upper() == target_upper:
                # Reuse load_rosters on just this file's directory? Parse single file directly
                players: dict[str, PlayerRef] = {}
                with p.open("r", encoding="latin-1", newline="") as fh:
                    for row in csv.reader(fh):
                        if len(row) < 5 or not row[0].strip():
                            continue
                        pid = row[0].strip()
                        players[pid] = PlayerRef(
                            player_id=pid,
                            last_name=row[1].strip(),
                            first_name=row[2].strip(),
                        )
                return players
    return {}


class UniformStore:
    """In-memory lookup for (season, team_id, player_id) -> uniform_number backed by CSV.GZ."""

    def __init__(self, entries: dict[tuple[int, str, str], str] | None = None) -> None:
        self._entries: dict[tuple[int, str, str], str] = entries or {}
        # Pre-index by season for fast per-game lookup
        self._by_season: dict[int, dict[tuple[str, str], str]] = {}
        self._by_season_player: dict[int, dict[str, str]] = {}
        for (season, team_id, player_id), num in self._entries.items():
            self._by_season.setdefault(season, {})[(team_id, player_id)] = num
            self._by_season_player.setdefault(season, {}).setdefault(player_id, num)

    def __len__(self) -> int:
        return len(self._entries)

    def get_season_map(self, season: int) -> dict[tuple[str, str], str]:
        return self._by_season.get(season, {})

    def get_season_fallback_map(self, season: int) -> dict[str, str]:
        return self._by_season_player.get(season, {})

    @classmethod
    def load(cls, path: Path | None = None) -> UniformStore:
        target = path if path is not None else BUNDLED_UNIFORMS_PATH
        if not target.exists():
            return cls({})
        entries: dict[tuple[int, str, str], str] = {}
        opener = gzip.open if target.suffix == ".gz" else open
        with opener(target, "rt", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            for row in reader:
                if len(row) < 4 or row[0] == "season":
                    continue
                try:
                    season = int(row[0])
                except ValueError:
                    continue
                team_id = row[1].strip().upper()
                player_id = row[2].strip()
                number = row[3].strip()
                if team_id and player_id and number:
                    entries[(season, team_id, player_id)] = number
        return cls(entries)

    def save(self, path: Path | None = None) -> Path:
        target = path if path is not None else BUNDLED_UNIFORMS_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["season", "team_id", "player_id", "number"])
        for (season, team_id, player_id), num in sorted(self._entries.items()):
            writer.writerow([season, team_id, player_id, num])
        raw = buf.getvalue().encode("utf-8")
        if target.suffix == ".gz":
            target.write_bytes(gzip.compress(raw, compresslevel=9))
        else:
            target.write_bytes(raw)
        return target


@dataclass
class UniformFetchStats:
    total_entries: int = 0
    mlb_api_entries: int = 0
    wikipedia_entries: int = 0
    warnings: list[str] = field(default_factory=list)


def _fetch_chadwick_mlbam_map(cache_dir: Path, client: httpx.Client) -> dict[int, str]:
    """Download/cache Chadwick Bureau Register people-*.csv -> {mlbam_id: retro_id}."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    mlbam_to_retro: dict[int, str] = {}
    hex_chars = "0123456789abcdef"

    def fetch_one(hx: str) -> list[tuple[int, str]]:
        dest = cache_dir / f"people-{hx}.csv"
        if not dest.exists() or dest.stat().st_size == 0:
            url = CHADWICK_REGISTER_URL.format(hex_char=hx)
            resp = client.get(url)
            resp.raise_for_status()
            dest.write_bytes(resp.content)
        pairs: list[tuple[int, str]] = []
        with dest.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                retro = (row.get("key_retro") or "").strip()
                mlbam = (row.get("key_mlbam") or "").strip()
                if retro and mlbam.isdigit():
                    pairs.append((int(mlbam), retro))
        return pairs

    with ThreadPoolExecutor(max_workers=8) as pool:
        for pairs in pool.map(fetch_one, hex_chars):
            for mlbam_id, retro_id in pairs:
                mlbam_to_retro[mlbam_id] = retro_id
    return mlbam_to_retro


def fetch_all_uniform_numbers(
    settings: Settings,
    *,
    seasons: list[int],
    output_path: Path | None = None,
) -> UniformFetchStats:
    """Fetch 1977-2026 uniform numbers via MLB Stats API + Chadwick (2000+) & Wikipedia (1977-1999 + gaps)."""
    stats = UniformFetchStats()
    downloader = RetrosheetDownloader(settings)

    # Start from existing bundled entries so partial season refreshes preserve other seasons
    existing = UniformStore.load(output_path)
    entries: dict[tuple[int, str, str], str] = dict(existing._entries)

    headers = {"User-Agent": settings.user_agent}
    with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
        # 1. MLB Stats API + Chadwick Register for seasons >= 1998 (excellent coverage 2000+)
        modern_seasons = [yr for yr in seasons if yr >= 1998]
        if modern_seasons:
            chadwick_dir = settings.data_dir / "uniforms" / "chadwick"
            mlbam_to_retro = _fetch_chadwick_mlbam_map(chadwick_dir, client)

            # Build (season, mlb_team_id, retro_team_id) tasks
            tasks: list[tuple[int, int, str]] = []
            for yr in modern_seasons:
                try:
                    t_resp = client.get(MLB_TEAMS_URL, params={"sportId": 1, "season": yr})
                    t_resp.raise_for_status()
                    for t_obj in t_resp.json().get("teams", []):
                        mid = int(t_obj["id"])
                        rtid = mlb_team_id_to_retro(mid, yr)
                        if rtid:
                            tasks.append((yr, mid, rtid))
                except Exception as exc:
                    stats.warnings.append(f"MLB teams list failed for {yr}: {exc}")

            # Cache season rosters for name fallback on brand-new rookies not yet in Chadwick
            season_rosters_cache: dict[int, tuple[dict[str, PlayerRef], dict[str, list[str]], dict[tuple[str, str], list[str]], dict[str, list[str]]]] = {}
            for yr in modern_seasons:
                ros = load_rosters(downloader.discover_roster_dirs(yr))
                bf, bli, bl = _index_roster_names(ros)
                season_rosters_cache[yr] = (ros, bf, bli, bl)

            def fetch_mlb_roster(task: tuple[int, int, str]) -> list[tuple[int, str, str, str]]:
                yr, mid, rtid = task
                found: list[tuple[int, str, str, str]] = []
                resp = client.get(
                    MLB_ROSTER_URL.format(team_id=mid),
                    params={"rosterType": "fullSeason", "season": yr},
                )
                if resp.status_code != 200:
                    return found
                ros, bf, bli, bl = season_rosters_cache[yr]
                for item in resp.json().get("roster", []):
                    jnum = _clean_jersey_number(str(item.get("jerseyNumber") or ""))
                    if not jnum:
                        continue
                    person = item.get("person") or {}
                    pid_int = person.get("id")
                    retro_id = mlbam_to_retro.get(int(pid_int)) if pid_int else None
                    if not retro_id:
                        retro_id = _match_name_to_roster(
                            str(person.get("fullName") or ""),
                            ros,
                            by_full=bf,
                            by_last_initial=bli,
                            by_last=bl,
                        )
                    if retro_id:
                        found.append((yr, rtid, retro_id, jnum))
                return found

            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(fetch_mlb_roster, t) for t in tasks]
                for fut in as_completed(futures):
                    try:
                        for yr, rtid, retro_id, jnum in fut.result():
                            entries[(yr, rtid, retro_id)] = jnum
                            stats.mlb_api_entries += 1
                    except Exception as exc:
                        stats.warnings.append(f"MLB roster fetch error: {exc}")

        # 2. Wikipedia MediaWiki batch API for 1977-1999 (and gap-fill for any season missing players!)
        wiki_seasons = [yr for yr in seasons if yr <= 2001]
        if wiki_seasons:
            # Build list of (season, TeamInfo, wiki_title)
            wiki_requests: list[tuple[int, TeamInfo, str]] = []
            for yr in wiki_seasons:
                dirs = downloader.discover_roster_dirs(yr)
                teams_map = load_teams(dirs)
                for team_info in teams_map.values():
                    wiki_requests.append((yr, team_info, _wiki_season_title(yr, team_info)))

            # Query Wikipedia in polite batches of 25 titles per MediaWiki API call
            batch_size = 25
            for start in range(0, len(wiki_requests), batch_size):
                batch = wiki_requests[start : start + batch_size]
                title_to_item: dict[str, tuple[int, TeamInfo]] = {
                    title.replace("_", " "): (yr, tinfo) for yr, tinfo, title in batch
                }
                titles_param = "|".join(title for _, _, title in batch)
                try:
                    resp = client.get(
                        WIKIPEDIA_API_URL,
                        params={
                            "action": "query",
                            "prop": "revisions",
                            "rvprop": "content",
                            "rvslots": "main",
                            "redirects": "1",
                            "format": "json",
                            "formatversion": "2",
                            "titles": titles_param,
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                except Exception as exc:
                    stats.warnings.append(f"Wikipedia batch {start} failed: {exc}")
                    continue

                query = payload.get("query") or {}
                # Map redirected/normalized titles back to original requested titles
                redir_map: dict[str, str] = {}
                for norm in query.get("normalized", []):
                    redir_map[norm["to"]] = norm["from"]
                for red in query.get("redirects", []):
                    orig = redir_map.get(red["from"], red["from"])
                    redir_map[red["to"]] = orig

                for page in query.get("pages", []):
                    if page.get("missing"):
                        continue
                    ptitle = page.get("title", "")
                    orig_title = redir_map.get(ptitle, ptitle).replace("_", " ")
                    item = title_to_item.get(orig_title) or title_to_item.get(ptitle.replace("_", " "))
                    if item is None:
                        continue
                    yr, tinfo = item
                    revs = page.get("revisions") or []
                    if not revs:
                        continue
                    wikitext = (revs[0].get("slots") or {}).get("main", {}).get("content", "")
                    if not wikitext:
                        continue

                    pairs = parse_wikipedia_roster_wikitext(wikitext)
                    if not pairs:
                        continue

                    dirs = downloader.discover_roster_dirs(yr)
                    team_ros = load_team_roster_for_season(dirs, tinfo.team_id, yr)
                    if not team_ros:
                        team_ros = load_rosters(dirs)
                    bf, bli, bl = _index_roster_names(team_ros)

                    for jnum, raw_name in pairs:
                        matched_id = _match_name_to_roster(
                            raw_name,
                            team_ros,
                            by_full=bf,
                            by_last_initial=bli,
                            by_last=bl,
                        )
                        if matched_id and (yr, tinfo.team_id.upper(), matched_id) not in entries:
                            entries[(yr, tinfo.team_id.upper(), matched_id)] = jnum
                            stats.wikipedia_entries += 1

    store = UniformStore(entries)
    store.save(output_path)
    stats.total_entries = len(store)
    return stats
