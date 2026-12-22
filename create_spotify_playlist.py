#!/usr/bin/env python3

import argparse
import base64
import hashlib
import http.server
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
ENV_FILE = SCRIPT_DIR / ".env.spotify"
TOKEN_FILE = SCRIPT_DIR / ".spotify_token.json"

REDIRECT_URI = "http://127.0.0.1:8888/callback"
REQUEST_TIMEOUT_SECONDS = 20
AUTHORIZATION_TIMEOUT_SECONDS = 300
MAX_REQUEST_RETRIES = 3

SCOPES = [
    "playlist-modify-private",
    "playlist-modify-public",
    "playlist-read-private",
]


class OAuthHandler(http.server.BaseHTTPRequestHandler):
    authorization_code = None
    error = None
    received_state = None

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return

        params = urllib.parse.parse_qs(parsed.query)

        OAuthHandler.authorization_code = params.get(
            "code", [None]
        )[0]

        OAuthHandler.error = params.get(
            "error", [None]
        )[0]

        OAuthHandler.received_state = params.get(
            "state", [None]
        )[0]

        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/html; charset=utf-8",
        )
        self.end_headers()

        if OAuthHandler.error:
            message = f"""
            <html>
            <body>
            <h2>Spotify authorization failed</h2>
            <p>{OAuthHandler.error}</p>
            <p>You can close this tab.</p>
            </body>
            </html>
            """
        else:
            message = """
            <html>
            <body>
            <h2>Spotify authorization successful</h2>
            <p>You can close this tab and return to the terminal.</p>
            </body>
            </html>
            """

        self.wfile.write(message.encode())

    def log_message(self, format, *args):
        pass


def load_env_file():
    if not ENV_FILE.exists():
        raise RuntimeError(
            f"Environment file not found: {ENV_FILE}\n\n"
            "Create it with:\n\n"
            'CLIENT_ID="your_spotify_client_id"\n'
        )

    values = {}

    for line in ENV_FILE.read_text(
        encoding="utf-8"
    ).splitlines():
        line = line.strip()

        if not line or line.startswith("#"):
            continue

        if "=" not in line:
            continue

        key, value = line.split("=", 1)

        key = key.strip()
        value = value.strip()

        if (
            len(value) >= 2
            and value[0] == value[-1]
            and value[0] in ('"', "'")
        ):
            value = value[1:-1]

        values[key] = value

    client_id = values.get("CLIENT_ID")

    if not client_id:
        raise RuntimeError(
            f"CLIENT_ID not found in {ENV_FILE}"
        )

    return client_id


def load_playlist_file(filename):
    path = Path(filename)

    if not path.exists():
        raise RuntimeError(
            f"Playlist file not found: {path}"
        )

    tracks = []

    for line_number, raw_line in enumerate(
        path.read_text(
            encoding="utf-8"
        ).splitlines(),
        start=1,
    ):
        line = raw_line.strip()

        if not line:
            continue

        if line.startswith("#"):
            continue

        if " - " not in line:
            print(
                f"WARNING: Ignoring invalid line "
                f"{line_number}: {raw_line}"
            )
            continue

        artist, title = line.split(
            " - ",
            1,
        )

        artist = artist.strip()
        title = title.strip()

        if not artist or not title:
            print(
                f"WARNING: Ignoring invalid line "
                f"{line_number}: {raw_line}"
            )
            continue

        tracks.append(
            (artist, title)
        )

    if not tracks:
        raise RuntimeError(
            f"No valid tracks found in {path}"
        )

    return tracks


def save_token(token_data):
    TOKEN_FILE.write_text(
        json.dumps(
            token_data,
            indent=2,
        ),
        encoding="utf-8",
    )

    try:
        TOKEN_FILE.chmod(0o600)
    except OSError:
        pass


def load_token():
    if not TOKEN_FILE.exists():
        return None

    try:
        return json.loads(
            TOKEN_FILE.read_text(
                encoding="utf-8"
            )
        )
    except (
        json.JSONDecodeError,
        OSError,
    ):
        return None


def refresh_access_token(
    client_id,
    refresh_token,
):
    data = urllib.parse.urlencode({
        "client_id": client_id,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }).encode()

    request = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        method="POST",
        headers={
            "Content-Type":
                "application/x-www-form-urlencoded",
        },
        data=data,
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=REQUEST_TIMEOUT_SECONDS,
        ) as response:
            token_data = json.loads(
                response.read()
            )

    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
    ):
        return None

    token_data["refresh_token"] = (
        token_data.get("refresh_token")
        or refresh_token
    )

    token_data["expires_at"] = (
        int(time.time())
        + token_data["expires_in"]
        - 60
    )

    save_token(token_data)

    return token_data


def generate_pkce():
    verifier = secrets.token_urlsafe(64)

    challenge = (
        base64.urlsafe_b64encode(
            hashlib.sha256(
                verifier.encode()
            ).digest()
        )
        .decode()
        .rstrip("=")
    )

    return verifier, challenge


def authorize(client_id):
    verifier, challenge = generate_pkce()

    state = secrets.token_urlsafe(32)

    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": " ".join(SCOPES),
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "state": state,
    }

    auth_url = (
        "https://accounts.spotify.com/authorize?"
        + urllib.parse.urlencode(params)
    )

    OAuthHandler.authorization_code = None
    OAuthHandler.error = None
    OAuthHandler.received_state = None

    try:
        server = http.server.HTTPServer(
            ("127.0.0.1", 8888),
            OAuthHandler,
        )
    except OSError as error:
        raise RuntimeError(
            "Could not start the local authorization server on "
            "127.0.0.1:8888. Is another instance running?"
        ) from error

    server.timeout = 0.2

    print()
    print(
        "Opening Spotify authorization..."
    )
    print()

    browser_opened = webbrowser.open(auth_url)

    if not browser_opened:
        print("Could not open a browser. Open this URL manually:")
        print(auth_url)
        print()

    deadline = time.monotonic() + AUTHORIZATION_TIMEOUT_SECONDS

    try:
        while (
            OAuthHandler.authorization_code is None
            and OAuthHandler.error is None
            and time.monotonic() < deadline
        ):
            server.handle_request()
    finally:
        server.server_close()

    if (
        OAuthHandler.authorization_code is None
        and OAuthHandler.error is None
    ):
        raise RuntimeError(
            "Spotify authorization timed out after "
            f"{AUTHORIZATION_TIMEOUT_SECONDS // 60} minutes. "
            "Run the script again to retry."
        )

    if OAuthHandler.error:
        raise RuntimeError(
            "Spotify authorization failed: "
            f"{OAuthHandler.error}"
        )

    if OAuthHandler.received_state != state:
        raise RuntimeError(
            "OAuth state mismatch. "
            "Authorization was rejected."
        )

    code = OAuthHandler.authorization_code

    token_data = urllib.parse.urlencode({
        "client_id": client_id,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "code_verifier": verifier,
    }).encode()

    request = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        method="POST",
        headers={
            "Content-Type":
                "application/x-www-form-urlencoded",
        },
        data=token_data,
    )

    with urllib.request.urlopen(
        request,
        timeout=REQUEST_TIMEOUT_SECONDS,
    ) as response:
        token = json.loads(
            response.read()
        )

    token["expires_at"] = (
        int(time.time())
        + token["expires_in"]
        - 60
    )

    save_token(token)

    return token


def get_access_token(client_id):
    token = load_token()

    if token:
        expires_at = token.get(
            "expires_at",
            0,
        )

        if (
            token.get("access_token")
            and time.time() < expires_at
        ):
            return token["access_token"]

        refresh_token = token.get(
            "refresh_token"
        )

        if refresh_token:
            print(
                "Refreshing Spotify access token..."
            )

            refreshed = refresh_access_token(
                client_id,
                refresh_token,
            )

            if refreshed:
                return refreshed[
                    "access_token"
                ]

    print(
        "Spotify authorization required."
    )

    token = authorize(client_id)

    return token["access_token"]


def spotify_request(
    method,
    url,
    access_token,
    data=None,
):
    headers = {
        "Authorization":
            f"Bearer {access_token}",
    }

    if data is not None:
        headers["Content-Type"] = (
            "application/json"
        )

    request = urllib.request.Request(
        url,
        method=method,
        headers=headers,
        data=(
            json.dumps(data).encode()
            if data is not None
            else None
        ),
    )

    for attempt in range(MAX_REQUEST_RETRIES + 1):
        try:
            with urllib.request.urlopen(
                request,
                timeout=REQUEST_TIMEOUT_SECONDS,
            ) as response:
                body = response.read()

                if not body:
                    return {}

                return json.loads(body)

        except urllib.error.HTTPError as error:
            retryable = (
                method == "GET"
                and (error.code == 429 or 500 <= error.code < 600)
            )

            if retryable and attempt < MAX_REQUEST_RETRIES:
                retry_after = error.headers.get("Retry-After")

                try:
                    delay = max(float(retry_after), 0)
                except (TypeError, ValueError):
                    delay = 2 ** attempt

                print(
                    "Spotify temporarily rejected the request "
                    f"(HTTP {error.code}). Retrying in {delay:g}s..."
                )
                time.sleep(delay)
                continue

            body = error.read().decode(errors="replace")

            print()
            print(
                f"Spotify API error: "
                f"HTTP {error.code}"
            )
            print(body)
            print()

            raise

        except (urllib.error.URLError, TimeoutError) as error:
            if method == "GET" and attempt < MAX_REQUEST_RETRIES:
                delay = 2 ** attempt
                print(
                    "Network error while contacting Spotify. "
                    f"Retrying in {delay}s..."
                )
                time.sleep(delay)
                continue

            raise RuntimeError(
                "Could not reach Spotify after "
                f"{attempt + 1} attempt(s): {error}"
            ) from error


def extract_playlist_id(value):
    value = value.strip()

    # Spotify playlist IDs are currently 22 base-62 characters. Keeping
    # this strict lets plain text passed to --playlist be a playlist name.
    if re.fullmatch(r"[A-Za-z0-9]{22}", value):
        return value

    parsed = urllib.parse.urlparse(value)

    if parsed.path:
        parts = [
            part
            for part in parsed.path.split("/")
            if part
        ]

        if (
            len(parts) >= 2
            and parts[-2] == "playlist"
        ):
            return parts[-1]

    # Spotify URI:
    # spotify:playlist:<id>
    if value.startswith(
        "spotify:playlist:"
    ):
        return value.split(
            ":"
        )[-1]

    raise ValueError(
        "Could not extract playlist ID from: "
        f"{value}"
    )


def get_playlist(
    access_token,
    playlist_id,
):
    return spotify_request(
        "GET",
        (
            "https://api.spotify.com/v1/"
            f"playlists/{playlist_id}"
        ),
        access_token,
    )


def get_playlist_items(
    access_token,
    playlist_id,
):
    items = []
    url = (
        "https://api.spotify.com/v1/"
        f"playlists/{playlist_id}/items"
        "?limit=50"
    )

    while url:
        result = spotify_request(
            "GET",
            url,
            access_token,
        )

        items.extend(
            result.get(
                "items",
                [],
            )
        )

        url = result.get("next")

    return items


def export_playlist_tracks(
    access_token,
    playlist_reference,
    output_filename,
):
    """Export a Spotify playlist to the input format used by this script."""
    print("Resolving playlist...")

    playlist_id = resolve_playlist_id(
        access_token,
        playlist_reference,
    )
    playlist = get_playlist(
        access_token,
        playlist_id,
    )

    print(f"Playlist: {playlist.get('name')}")
    print("Reading playlist tracks...")

    items = get_playlist_items(
        access_token,
        playlist_id,
    )
    lines = []
    skipped = 0

    for item in items:
        track = item.get("item")

        if not track or track.get("type") != "track":
            skipped += 1
            continue

        artists = ", ".join(
            artist.get("name", "Unknown artist")
            for artist in track.get("artists", [])
        )
        title = track.get("name", "Unknown title")

        # A track name or artist with a line break would corrupt the
        # one-track-per-line format understood by load_playlist_file().
        artists = " ".join(artists.splitlines())
        title = " ".join(title.splitlines())

        if not artists or not title:
            skipped += 1
            continue

        lines.append(f"{artists} - {title}")

    output_path = Path(output_filename)
    output_path.write_text(
        "\n".join(lines) + ("\n" if lines else ""),
        encoding="utf-8",
    )

    print()
    print(f"Exported tracks: {len(lines)}")

    if skipped:
        print(f"Skipped non-track items: {skipped}")

    print(f"File created: {output_path}")


def get_current_user_playlists(access_token):
    """Return every playlist visible in the current user's library."""
    playlists = []
    url = (
        "https://api.spotify.com/v1/me/playlists"
        "?limit=50"
    )

    while url:
        result = spotify_request(
            "GET",
            url,
            access_token,
        )
        playlists.extend(result.get("items", []))
        url = result.get("next")

    return playlists


def choose_playlist_by_name(access_token, playlist_name):
    """Find an exact playlist-name match and disambiguate duplicates."""
    requested_name = normalize(playlist_name)
    matches = [
        playlist
        for playlist in get_current_user_playlists(access_token)
        if normalize(playlist.get("name", "")) == requested_name
    ]

    if not matches:
        raise RuntimeError(
            "No playlist with this exact name was found in your "
            f"Spotify library: {playlist_name!r}"
        )

    if len(matches) == 1:
        return matches[0]["id"]

    print()
    print("More than one playlist has that name:")

    for index, playlist in enumerate(matches, start=1):
        owner = playlist.get("owner", {}).get(
            "display_name",
            "unknown owner",
        )
        print(
            f"  {index}. {playlist.get('name')} "
            f"(owner: {owner}, ID: {playlist.get('id')})"
        )

    while True:
        answer = input(
            "Choose a playlist number, or press Enter to cancel: "
        ).strip()

        if not answer:
            raise RuntimeError("Playlist selection cancelled.")

        if answer.isdigit():
            selected = int(answer)

            if 1 <= selected <= len(matches):
                return matches[selected - 1]["id"]

        print("Invalid selection. Try again.")


def resolve_playlist_id(access_token, value):
    """Resolve a playlist ID, URL, URI, or an exact playlist name."""
    try:
        return extract_playlist_id(value)
    except ValueError:
        return choose_playlist_by_name(access_token, value.strip())


def normalize(value):
    return value.casefold().strip()


def playlist_track_keys(items):
    keys = set()

    for item in items:
        track = item.get("item")

        if not track:
            continue

        if track.get("type") != "track":
            continue

        track_id = track.get("id")

        if track_id:
            keys.add(
                f"id:{track_id}"
            )

        title = normalize(
            track.get("name", "")
        )

        artists = tuple(
            sorted(
                normalize(
                    artist.get(
                        "name",
                        "",
                    )
                )
                for artist in track.get(
                    "artists",
                    []
                )
            )
        )

        if title and artists:
            keys.add(
                f"meta:{title}|{'|'.join(artists)}"
            )

    return keys


def track_keys(track):
    keys = set()

    track_id = track.get("id")

    if track_id:
        keys.add(
            f"id:{track_id}"
        )

    title = normalize(
        track.get("name", "")
    )

    artists = tuple(
        sorted(
            normalize(
                artist.get(
                    "name",
                    "",
                )
            )
            for artist in track.get(
                "artists",
                []
            )
        )
    )

    if title and artists:
        keys.add(
            f"meta:{title}|{'|'.join(artists)}"
        )

    return keys


def search_track(
    access_token,
    artist,
    title,
):
    query = (
        f'track:"{title}" '
        f'artist:"{artist}"'
    )

    params = urllib.parse.urlencode({
        "q": query,
        "type": "track",
        "limit": 10,
    })

    url = (
        "https://api.spotify.com/v1/search?"
        + params
    )

    result = spotify_request(
        "GET",
        url,
        access_token,
    )

    tracks = (
        result
        .get("tracks", {})
        .get("items", [])
    )

    if not tracks:
        return None

    normalized_artist = normalize(
        artist
    )

    normalized_title = normalize(
        title
    )

    # Exact artist + exact title.
    for track in tracks:
        track_title = normalize(
            track.get("name", "")
        )

        artists = [
            normalize(
                a.get("name", "")
            )
            for a in track.get(
                "artists",
                []
            )
        ]

        if (
            track_title == normalized_title
            and normalized_artist in artists
        ):
            return track, True

    # A result from Spotify's search is only a suggestion unless both the
    # requested artist and title matched exactly.
    return tracks[0], False


def confirm_suggested_track(artist, title, track):
    spotify_artists = ", ".join(
        item.get("name", "Unknown artist")
        for item in track.get("artists", [])
    )
    spotify_title = track.get("name", "Unknown title")
    album = track.get("album", {}).get("name")

    print(f"      ? No exact match for: {artist} - {title}")
    print(
        f"      ? Spotify suggests: {spotify_artists} - {spotify_title}"
    )

    if album:
        print(f"      ? Album: {album}")

    answer = input("      Add this suggestion? [y/N] ").strip().casefold()
    return answer in {"y", "yes", "s", "si", "sí"}


def create_playlist(
    access_token,
    playlist_name,
):
    data = {
        "name": playlist_name,
        "public": False,
        "collaborative": False,
        "description": (
            "Created with "
            "playlistCreatorSpoty"
        ),
    }

    return spotify_request(
        "POST",
        "https://api.spotify.com/v1/me/playlists",
        access_token,
        data,
    )


def add_tracks(
    access_token,
    playlist_id,
    uris,
):
    for start in range(
        0,
        len(uris),
        100,
    ):
        batch = uris[
            start:start + 100
        ]

        spotify_request(
            "POST",
            (
                "https://api.spotify.com/v1/"
                f"playlists/{playlist_id}/items"
            ),
            access_token,
            {
                "uris": batch,
            },
        )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Create or update Spotify playlists "
            "from a text file."
        )
    )

    parser.add_argument(
        "playlist_name",
        nargs="?",
        help=(
            "Name for a new playlist. "
            "Not required when using --playlist."
        ),
    )

    parser.add_argument(
        "tracks_file",
        nargs="?",
        help=(
            "Text file containing tracks in "
            "'Artist - Song' format."
        ),
    )

    parser.add_argument(
        "--playlist",
        help=(
            "Existing Spotify playlist name, ID, URL, "
            "or spotify:playlist URI. Names must match exactly."
        ),
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Search tracks and show what would "
            "happen without modifying Spotify."
        ),
    )

    parser.add_argument(
        "--export",
        "--export-playlist",
        dest="export_playlist",
        metavar="PLAYLIST",
        help=(
            "Export a Spotify playlist (name, ID, URL, or URI) "
            "to a text file."
        ),
    )

    parser.add_argument(
        "--output",
        default="playlist-export.txt",
        help=(
            "Output file for --export "
            "(default: playlist-export.txt)."
        ),
    )

    args = parser.parse_args()

    # Keep the existing convenient form:
    #   script.py tracks.txt --playlist "Existing playlist"
    # With both positional arguments optional (so --export needs neither),
    # argparse assigns a lone positional argument to playlist_name first.
    if (
        args.playlist
        and args.tracks_file is None
        and args.playlist_name
    ):
        args.tracks_file = args.playlist_name
        args.playlist_name = None

    if args.export_playlist:
        if args.playlist_name or args.tracks_file or args.playlist:
            parser.error(
                "--export cannot be combined with playlist_name, "
                "tracks_file, or --playlist."
            )

        client_id = load_env_file()
        access_token = get_access_token(client_id)

        print()
        print("======================================")
        print(f"  Exporting playlist: {args.export_playlist}")
        print("======================================")
        print()

        export_playlist_tracks(
            access_token,
            args.export_playlist,
            args.output,
        )
        return

    if args.tracks_file is None:
        parser.error(
            "tracks_file is required unless --export is specified."
        )

    # An existing playlist does not need a name.
    if args.playlist is None and not args.playlist_name:
        parser.error(
            "playlist_name is required when "
            "--playlist is not specified."
        )

    client_id = load_env_file()

    tracks = load_playlist_file(
        args.tracks_file
    )

    print()
    print("======================================")

    if args.playlist:
        print(
            f"  Existing playlist reference: "
            f"{args.playlist}"
        )
    else:
        print(
            f"  New playlist: "
            f"{args.playlist_name}"
        )

    print("======================================")
    print()
    print(
        f"Tracks in file: {len(tracks)}"
    )
    print(
        f"File:            {args.tracks_file}"
    )
    print()

    access_token = get_access_token(
        client_id
    )

    playlist_id = None
    existing_keys = set()
    existing_playlist = None

    if args.playlist:
        print(
            "Resolving existing playlist..."
        )

        playlist_id = resolve_playlist_id(
            access_token,
            args.playlist,
        )

        print(f"Playlist ID: {playlist_id}")
        print("Reading existing playlist...")

        existing_playlist = get_playlist(
            access_token,
            playlist_id,
        )

        print(
            f"Playlist: "
            f"{existing_playlist.get('name')}"
        )

        print(
            f"Owner: "
            f"{existing_playlist.get('owner', {}).get('display_name')}"
        )

        print()

        existing_items = get_playlist_items(
            access_token,
            playlist_id,
        )

        existing_keys = playlist_track_keys(
            existing_items
        )

        print(
            f"Existing items: "
            f"{len(existing_items)}"
        )
        print()

    print(
        "Searching Spotify..."
    )
    print()

    found_uris = []
    missing = []
    suggestions_not_added = []
    already_present = []
    seen_in_input = set()

    for index, (
        artist,
        title,
    ) in enumerate(
        tracks,
        start=1,
    ):
        search_result = search_track(
            access_token,
            artist,
            title,
        )

        if not search_result:
            missing.append(
                (artist, title)
            )

            print(
                f"{index:03d}. ✗ "
                f"{artist} - {title}"
            )

            continue

        track, is_exact_match = search_result

        if not is_exact_match:
            print(
                f"{index:03d}. ? "
                f"{artist} - {title}"
            )

            if args.dry_run:
                suggestions_not_added.append((artist, title))
                print(
                    "      → Suggestion requires confirmation; "
                    "not included in dry run"
                )
                continue

            if not confirm_suggested_track(artist, title, track):
                suggestions_not_added.append((artist, title))
                print("      → Suggestion not added")
                continue

        uri = track["uri"]

        # Avoid duplicates inside the input file.
        if uri in seen_in_input:
            already_present.append(
                (artist, title, "input")
            )

            print(
                f"{index:03d}. ↻ "
                f"{artist} - {title}"
            )
            print(
                "      → Duplicate in input "
                "file, skipping"
            )

            continue

        seen_in_input.add(uri)

        # Avoid duplicates already in playlist.
        if (
            existing_keys
            and (
                track_keys(track)
                & existing_keys
            )
        ):
            already_present.append(
                (artist, title, "playlist")
            )

            print(
                f"{index:03d}. ↻ "
                f"{artist} - {title}"
            )
            print(
                "      → Already in playlist, "
                "skipping"
            )

            continue

        found_uris.append(uri)

        print(
            f"{index:03d}. ✓ "
            f"{artist} - {title}"
        )

        spotify_artist = (
            track["artists"][0]["name"]
        )

        spotify_title = track["name"]

        if (
            spotify_artist.casefold()
            != artist.casefold()
            or spotify_title.casefold()
            != title.casefold()
        ):
            print(
                f"      → Spotify matched: "
                f"{spotify_artist} - "
                f"{spotify_title}"
            )

    print()
    print("--------------------------------------")

    if args.playlist:
        print(
            f"Already present: "
            f"{len(already_present)}"
        )

        print(
            f"To add:          "
            f"{len(found_uris)}"
        )
    else:
        print(
            f"Found:            "
            f"{len(found_uris)}"
        )

    print(
        f"Missing:          "
        f"{len(missing)}"
    )
    print(
        f"Suggestions skipped: "
        f"{len(suggestions_not_added)}"
    )

    print("--------------------------------------")

    if missing:
        print()
        print(
            "Could not find:"
        )

        for artist, title in missing:
            print(
                f"  - {artist} - {title}"
            )

    if args.dry_run:
        print()

        if args.playlist:
            print(
                "DRY RUN: "
                "playlist was NOT modified."
            )
        else:
            print(
                "DRY RUN: "
                "playlist was NOT created."
            )

        print()
        return

    if not found_uris:
        print()

        if args.playlist:
            print(
                "Nothing to add. "
                "Playlist was not modified."
            )
        else:
            print(
                "No tracks available to create "
                "the playlist."
            )

        print()
        return

    if missing:
        print()

        answer = input(
            "Some tracks were not found. "
            "Continue without them? [y/N] "
        ).strip().lower()

        if answer != "y":
            print(
                "Cancelled."
            )
            return

    if args.playlist:
        print()
        print(
            f"Adding {len(found_uris)} "
            f"new track(s)..."
        )

        add_tracks(
            access_token,
            playlist_id,
            found_uris,
        )

        playlist_url = (
            existing_playlist
            .get("external_urls", {})
            .get("spotify")
        )

        print()
        print(
            "======================================"
        )
        print(
            "Playlist updated successfully!"
        )
        print(
            "======================================"
        )
        print()

        if playlist_url:
            print(playlist_url)

    else:
        print()
        print(
            "Creating playlist..."
        )

        playlist = create_playlist(
            access_token,
            args.playlist_name,
        )

        playlist_id = playlist["id"]

        playlist_url = (
            playlist
            .get("external_urls", {})
            .get("spotify")
        )

        print(
            f"Playlist created: "
            f"{playlist_url}"
        )

        print(
            "Adding tracks..."
        )

        add_tracks(
            access_token,
            playlist_id,
            found_uris,
        )

        print()
        print(
            "======================================"
        )
        print(
            "Playlist created successfully!"
        )
        print(
            "======================================"
        )
        print()

        if playlist_url:
            print(playlist_url)

    print()


if __name__ == "__main__":
    main()
